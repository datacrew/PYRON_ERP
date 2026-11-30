"""Anmelde-Backend für LDAP/Active Directory (Feature 4) auf Basis von ``django-auth-ldap``.

Wird nur verwendet, wenn ``ERP_LDAP_AKTIV=1`` gesetzt ist (siehe ``config/ldap_konfig.py``); es steht dann
**hinter** dem lokalen ``ModelBackend``. Das festgelegte Synchronisationsverhalten (Attribute, Sperre, Gruppen)
ist in ``apps.core.ldap_sync`` dokumentiert. Passwörter werden nie protokolliert.
"""
import logging
import threading
import time

from django.conf import settings
from django.dispatch import receiver
from django_auth_ldap.backend import LDAPBackend, _LDAPUser, ldap_error

from .ldap_sync import (entsperren_falls_ldap, gruppen_aus_attributen, ist_ldap_benutzer, konto_gesperrt,
                        pflichtgruppe_fehlt, sperren, synchronisieren)

logger = logging.getLogger("apps.core.ldap")
_lokal = threading.local()


@receiver(ldap_error, dispatch_uid="erp_ldap_fehler")
def _ldap_fehler_merken(sender, context, exception, **kwargs):
    """Technische LDAP-Fehler (Server nicht erreichbar, Timeout …) für die eigene Protokollzeile merken."""
    _lokal.fehler = f"{type(exception).__name__} bei „{context}“"


def _ip(request):
    return (request.META.get("REMOTE_ADDR") if request is not None else None) or "–"


class ErpLdapBackend(LDAPBackend):
    """LDAP-Anmeldung mit Gruppenmapping auf ERP-Berechtigungsprofile."""

    # ------------------------------------------------------------------ Django-API

    def authenticate(self, request, username=None, password=None, **kwargs):
        if not getattr(settings, "ERP_LDAP_AKTIV", False):
            return None
        username = kwargs.get(self.get_user_model().USERNAME_FIELD, username)
        if not username or not password:
            return None
        username = username.strip()
        if getattr(settings, "ERP_LDAP_BENUTZERNAME_KLEIN", True):
            username = username.lower()
        self._grund = None
        _lokal.fehler = None
        beginn = time.monotonic()
        try:
            user = super().authenticate(request, username=username, password=password)
        except Exception as e:  # eine LDAP-Störung darf die Anmeldeseite nie mit Fehler 500 abbrechen
            logger.error("LDAP-Anmeldung %s (IP %s): technischer Fehler %s", username, _ip(request),
                         type(e).__name__)
            return None
        dauer = time.monotonic() - beginn
        if user is not None:
            logger.info("LDAP-Anmeldung erfolgreich: %s (IP %s, %.2f s)", username, _ip(request), dauer)
        else:
            grund = self._grund or getattr(_lokal, "fehler", None) or "unbekannter Benutzer oder falsches Passwort"
            logger.warning("LDAP-Anmeldung abgelehnt: %s (IP %s, %.2f s) – %s", username, _ip(request), dauer, grund)
        return user

    def get_user(self, user_id):
        user = super().get_user(user_id)
        return user if user is not None and user.is_active else None

    # ------------------------------------------------------------------ Hooks von django-auth-ldap

    def gruppen_dns(self, ldap_user):
        """LDAP-Gruppen-DNs des Benutzers – je nach ``ERP_LDAP_GRUPPEN_TYP`` aus memberOf oder per Gruppensuche."""
        if getattr(settings, "ERP_LDAP_GRUPPEN_TYP", "memberof") == "memberof":
            return gruppen_aus_attributen(ldap_user.attrs)
        return sorted(ldap_user.group_dns)

    def _ablehnen(self, ldap_user, grund):
        self._grund = grund
        raise ldap_user.AuthenticationFailed(grund)

    def get_or_build_user(self, username, ldap_user):
        attrs = ldap_user.attrs
        gesperrt = konto_gesperrt(attrs)
        gruppen = self.gruppen_dns(ldap_user)
        ldap_user._erp_gruppen = gruppen
        user, neu = super().get_or_build_user(username, ldap_user)
        if gesperrt:
            if not neu:
                sperren(user, gesperrt)
            self._ablehnen(ldap_user, gesperrt)
        if pflichtgruppe_fehlt(gruppen):
            self._ablehnen(ldap_user, "nicht Mitglied der Pflichtgruppe (ERP_LDAP_PFLICHTGRUPPE)")
        if not neu and not ist_ldap_benutzer(user) and user.has_usable_password() \
                and not getattr(settings, "ERP_LDAP_LOKALE_UEBERNEHMEN", False):
            self._ablehnen(ldap_user, "lokales Konto gleichen Namens – Übernahme durch LDAP ist nicht erlaubt "
                                      "(ERP_LDAP_LOKALE_UEBERNEHMEN)")
        if not neu and not entsperren_falls_ldap(user):
            self._ablehnen(ldap_user, "Benutzer ist im ERP deaktiviert")
        return user, neu

    def authenticate_ldap_user(self, ldap_user, password):
        user = super().authenticate_ldap_user(ldap_user, password)
        if user is None:
            return None
        if user.has_usable_password():  # übernommenes lokales Konto: lokales Passwort verwerfen
            user.set_unusable_password()
            user.save(update_fields=["password"])
        synchronisieren(user, ldap_user.dn, ldap_user.attrs, getattr(ldap_user, "_erp_gruppen", []))
        return user

    # ------------------------------------------------------------------ Für Management-Commands

    def verbindung_testen(self):
        """Bindet mit dem Dienstkonto (bzw. anonym). → Dauer in Sekunden; wirft ``ldap.LDAPError``."""
        beginn = time.monotonic()
        _LDAPUser(self, username="verbindungstest")._bind()
        return time.monotonic() - beginn

    def verzeichnis_lesen(self, username):
        """Sucht einen Benutzer ohne Passwort. → dict(dn, attrs, gruppen) oder ``None`` (nicht gefunden)."""
        if getattr(settings, "ERP_LDAP_BENUTZERNAME_KLEIN", True):
            username = username.lower()
        ldap_user = _LDAPUser(self, username=username)
        if ldap_user.dn is None or ldap_user.attrs is None:
            return None
        return {"dn": ldap_user.dn, "attrs": ldap_user.attrs, "gruppen": self.gruppen_dns(ldap_user),
                "ldap_user": ldap_user}
