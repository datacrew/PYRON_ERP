"""Eigene Sitzungsbehandlung des Portals (P5 E8).

Das Portal nutzt eine vom internen ERP vollständig getrennte Sitzung:

* eigenes Cookie (``ERP_PORTAL_COOKIE``, Standard ``pyron_portal``) nur für den Pfad ``/portal/`` – das interne
  Sitzungscookie wird dort ignoriert, das Portal-Cookie wird an interne URLs gar nicht erst gesendet;
* auf Portal-URLs ist ``request.user`` immer anonym: interne Anmeldungen wirken im Portal nicht, Portal-
  anmeldungen wirken (mangels Django-Benutzer) nie im internen ERP;
* Leerlauf-Timeout (``ERP_PORTAL_SITZUNG_MINUTEN``) und absolute Höchstdauer (``ERP_PORTAL_SITZUNG_MAX_STUNDEN``);
* Sitzungsversion: Sperre, Deaktivierung oder Passwortwechsel beenden alle bestehenden Sitzungen des Benutzers.
"""
import time
from functools import wraps
from importlib import import_module

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.cache import patch_cache_control

SCHLUESSEL_ID = "portal_benutzer_id"
SCHLUESSEL_VERSION = "portal_sitzungs_version"
SCHLUESSEL_START = "portal_start"
SCHLUESSEL_AKTIV = "portal_letzte_aktivitaet"


def portal_pfad():
    return getattr(settings, "ERP_PORTAL_PFAD", "/portal/")


def _store_klasse():
    return import_module(settings.SESSION_ENGINE).SessionStore


class PortalSitzungMiddleware:
    """Lädt/speichert die Portal-Sitzung (``request.portal_sitzung``) für Portal-URLs. Muss nach der
    ``AuthenticationMiddleware`` stehen."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith(portal_pfad()):
            return self.get_response(request)
        request.user = AnonymousUser()  # interne Anmeldung gilt im Portal nicht
        request.portal_sitzung = _store_klasse()(request.COOKIES.get(settings.ERP_PORTAL_COOKIE))
        request.portal_benutzer = None
        antwort = self.get_response(request)
        s = request.portal_sitzung
        if getattr(s, "_portal_beendet", False) or (s.is_empty() and settings.ERP_PORTAL_COOKIE in request.COOKIES):
            antwort.delete_cookie(settings.ERP_PORTAL_COOKIE, path=portal_pfad(),
                                  samesite=settings.SESSION_COOKIE_SAMESITE)
        elif s.modified and not s.is_empty():
            s.save()
            antwort.set_cookie(settings.ERP_PORTAL_COOKIE, s.session_key,
                               max_age=int(settings.ERP_PORTAL_SITZUNG_MAX_STUNDEN * 3600),
                               path=portal_pfad(), secure=settings.SESSION_COOKIE_SECURE, httponly=True,
                               samesite=settings.SESSION_COOKIE_SAMESITE)
        # Portalseiten enthalten Partnerdaten: nie in geteilten Caches/Proxys ablegen
        patch_cache_control(antwort, private=True, no_store=True)
        return antwort


def sitzung_beginnen(request, pb):
    """Neue Sitzung nach erfolgreicher Anmeldung (neuer Schlüssel gegen Session-Fixation)."""
    s = request.portal_sitzung
    s.flush()
    s.cycle_key()
    jetzt = int(time.time())
    s[SCHLUESSEL_ID] = pb.pk
    s[SCHLUESSEL_VERSION] = pb.sitzungs_version
    s[SCHLUESSEL_START] = jetzt
    s[SCHLUESSEL_AKTIV] = jetzt
    request.portal_benutzer = pb


def sitzung_beenden(request):
    s = request.portal_sitzung
    s.flush()
    s._portal_beendet = True
    request.portal_benutzer = None


def sitzung_pruefen(request):
    """Liefert (PortalBenutzer | None, Grund). Grund: "" (ok), "keine", "abgelaufen", "ungueltig"."""
    from .models import PortalBenutzer

    s = request.portal_sitzung
    pid = s.get(SCHLUESSEL_ID)
    if not pid:
        return None, "keine"
    jetzt = int(time.time())
    if (jetzt - s.get(SCHLUESSEL_AKTIV, 0) > settings.ERP_PORTAL_SITZUNG_MINUTEN * 60
            or jetzt - s.get(SCHLUESSEL_START, 0) > settings.ERP_PORTAL_SITZUNG_MAX_STUNDEN * 3600):
        return PortalBenutzer.objects.filter(pk=pid).first(), "abgelaufen"
    pb = PortalBenutzer.objects.select_related("partner").filter(pk=pid).first()
    if (pb is None or not pb.aktiv or pb.gesperrt or pb.sitzungs_version != s.get(SCHLUESSEL_VERSION)
            or not pb.hat_passwort):
        return pb, "ungueltig"
    # Aktivität höchstens alle 60 s schreiben (spart Sitzungs-Schreibzugriffe)
    if jetzt - s.get(SCHLUESSEL_AKTIV, 0) >= 60:
        s[SCHLUESSEL_AKTIV] = jetzt
    return pb, ""


def portal_login_erforderlich(art=None):
    """Decorator für Portal-Views. ``art`` = "kunde" | "lieferant" | "op" (Kunde mit Recht auf offene Posten)
    | None (jeder Portalbenutzer). Falsche Portalrolle → 404 (die Seite existiert für diese Rolle nicht)."""

    def deco(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            from . import services
            from .models import PortalProtokoll

            pb, grund = sitzung_pruefen(request)
            if grund:
                if grund in ("abgelaufen", "ungueltig") and pb is not None:
                    services.protokollieren(PortalProtokoll.Aktion.ABGELAUFEN, request=request, pb=pb,
                                            text="Leerlauf/Höchstdauer überschritten" if grund == "abgelaufen"
                                            else "Sitzung ungültig (gesperrt, deaktiviert oder Passwort geändert)")
                    sitzung_beenden(request)
                ziel = reverse("portal:anmelden") + f"?weiter={request.path}"
                if grund == "abgelaufen":
                    ziel += "&abgelaufen=1"
                return redirect(ziel)
            erlaubt = (art is None or (art == "kunde" and pb.ist_kunde) or (art == "lieferant" and pb.ist_lieferant)
                       or (art == "op" and pb.darf_offene_posten))
            if not erlaubt:
                services.protokollieren(PortalProtokoll.Aktion.VERWEIGERT, request=request, pb=pb,
                                        text=f"Seite für Portalrolle „{pb.get_rolle_display()}“ nicht verfügbar")
                raise Http404("Seite nicht gefunden.")
            request.portal_benutzer = pb
            return view(request, *args, **kwargs)

        return wrapper

    return deco
