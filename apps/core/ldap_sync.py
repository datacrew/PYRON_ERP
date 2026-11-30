"""LDAP/AD-Synchronisation (Feature 4) – reine Django-Logik ohne Abhängigkeit zu python-ldap.

Festgelegtes Verhalten bei jeder Anmeldung (und bei ``erp_ldap_sync``)
=====================================================================
* **Attribute:** Vorname, Nachname und E-Mail werden aus dem Verzeichnis übernommen (überschreiben lokale Werte).
* **Kein lokales Passwort:** LDAP-Benutzer erhalten ein unbenutzbares Passwort (``set_unusable_password``);
  die Anmeldung läuft ausschließlich über das Verzeichnis.
* **Gesperrte Konten:** AD ``userAccountControl`` mit Bit 2 (ACCOUNTDISABLE), OpenLDAP ``pwdAccountLockedTime``
  oder ``nsAccountLock=TRUE`` → keine Anmeldung; ein bereits vorhandener ERP-Benutzer wird deaktiviert
  (``LdapKonto.gesperrt_durch_ldap``). Wird das Konto im Verzeichnis wieder freigegeben, aktiviert die nächste
  Anmeldung den Benutzer wieder – ein **manuell** im ERP deaktivierter Benutzer bleibt dagegen gesperrt.
* **Gruppen (Rollen):** Zielgruppen = ERP-Gruppen aller aktiven Zuordnungen, deren LDAP-DN der Benutzer hat.
    - Modus ``ergaenzen`` (Standard): fehlende Zielgruppen werden hinzugefügt; entfernt werden nur Gruppen, die
      die Synchronisation früher selbst vergeben hat (``LdapKonto.sync_gruppen``) und die nicht mehr Ziel sind.
      Manuell im ERP vergebene Gruppen bleiben immer erhalten – auch wenn sie zusätzlich gemappt sind.
    - Modus ``strikt``: Jede Gruppe, die in einer aktiven Zuordnung vorkommt, folgt ausschließlich LDAP
      (manuelle Zuordnung solcher Gruppen wird entfernt). Nicht gemappte Gruppen bleiben unberührt.
* **Cache:** Gruppenänderungen lösen über ``m2m_changed`` die Invalidierung des Rechte-/Menü-Caches aus
  (Feature 17); zusätzlich wird bei einer Änderung ausdrücklich ``rechte_invalidieren()`` aufgerufen.
* Lokale Benutzer mit eigenem Passwort werden nicht automatisch von LDAP übernommen
  (Schutz der Notfall-Admins), außer ``ERP_LDAP_LOKALE_UEBERNEHMEN=1``.
"""
import logging

from django.conf import settings
from django.contrib.auth.models import Group
from django.db import transaction
from django.utils import timezone

from .models import LdapGruppenZuordnung, LdapKonto, dn_normalisieren

logger = logging.getLogger("apps.core.ldap")

UAC_ACCOUNTDISABLE = 0x2


def _werte(attrs, name):
    """Attributwerte case-insensitiv lesen (python-ldap liefert Listen von str/bytes)."""
    if not attrs:
        return []
    for schluessel, werte in attrs.items():
        if schluessel.lower() == name.lower():
            werte = werte if isinstance(werte, (list, tuple)) else [werte]
            return [w.decode("utf-8", "replace") if isinstance(w, bytes) else str(w) for w in werte]
    return []


def konto_gesperrt(attrs):
    """Liefert einen Grund (str), wenn das Verzeichniskonto gesperrt/deaktiviert ist, sonst ``None``."""
    for wert in _werte(attrs, "userAccountControl"):
        try:
            if int(wert) & UAC_ACCOUNTDISABLE:
                return "Konto im Active Directory deaktiviert (userAccountControl)"
        except ValueError:
            pass
    if any(w.strip() for w in _werte(attrs, "pwdAccountLockedTime")):
        return "Konto im Verzeichnis gesperrt (pwdAccountLockedTime)"
    if any(w.strip().upper() == "TRUE" for w in _werte(attrs, "nsAccountLock")):
        return "Konto im Verzeichnis gesperrt (nsAccountLock)"
    return None


def gruppen_aus_attributen(attrs):
    """Gruppen-DNs aus dem Attribut ``memberOf`` (Gruppentyp ``memberof``)."""
    return _werte(attrs, "memberOf")


def ziel_gruppen(gruppen_dns):
    """Ermittelt die ERP-Gruppen-IDs für die LDAP-Gruppen eines Benutzers (nur aktive Zuordnungen)."""
    normal = {dn_normalisieren(dn) for dn in gruppen_dns or []}
    if not normal:
        return set()
    return set(LdapGruppenZuordnung.objects.filter(aktiv=True, ldap_gruppe__in=normal)
               .values_list("gruppe_id", flat=True))


def pflichtgruppe_fehlt(gruppen_dns):
    pflicht = getattr(settings, "ERP_LDAP_PFLICHTGRUPPE", "")
    return bool(pflicht) and dn_normalisieren(pflicht) not in {dn_normalisieren(d) for d in gruppen_dns or []}


def ist_ldap_benutzer(user):
    if user is None or not user.pk:
        return False
    try:
        return user.ldap_konto is not None
    except LdapKonto.DoesNotExist:
        return False


def gruppen_plan(user, gruppen_dns, konto=None):
    """Berechnet die Gruppenänderungen ohne zu speichern → (dazu_ids, weg_ids, ziel_ids)."""
    ziel = ziel_gruppen(gruppen_dns)
    aktuell = set(user.groups.values_list("pk", flat=True)) if user.pk else set()
    if getattr(settings, "ERP_LDAP_GRUPPEN_MODUS", "ergaenzen") == "strikt":
        verwaltet = set(LdapGruppenZuordnung.objects.filter(aktiv=True).values_list("gruppe_id", flat=True))
    else:
        verwaltet = set(konto.sync_gruppen) if konto else set()
    dazu = ziel - aktuell
    weg = (aktuell & verwaltet) - ziel
    return dazu, weg, ziel


def _namen(ids):
    return sorted(Group.objects.filter(pk__in=ids).values_list("name", flat=True))


@transaction.atomic
def synchronisieren(user, dn, attrs, gruppen_dns, trocken=False):
    """Übernimmt Kennzeichnung, Sperrstatus und Gruppen. Liefert ein Protokoll-Dict (auch im Trockenlauf).

    ``user`` muss gespeichert sein (außer im Trockenlauf für noch nicht angelegte Benutzer).
    """
    konto = None
    if user.pk:
        konto = LdapKonto.objects.select_for_update().filter(benutzer=user).first() if not trocken else \
            LdapKonto.objects.filter(benutzer=user).first()
    dazu, weg, ziel = gruppen_plan(user, gruppen_dns, konto)
    ergebnis = {"benutzer": user.get_username(), "dazu": _namen(dazu), "weg": _namen(weg),
                "gesperrt": konto_gesperrt(attrs), "neu": konto is None}
    if trocken:
        return ergebnis

    konto = konto or LdapKonto(benutzer=user)
    konto.dn = (dn or "")[:500]
    konto.ldap_gruppen = sorted({dn_normalisieren(d) for d in gruppen_dns or []})
    konto.letzte_synchronisation = timezone.now()
    if getattr(settings, "ERP_LDAP_GRUPPEN_MODUS", "ergaenzen") == "strikt":
        sync = ziel
    else:
        # selbst vergebene Gruppen merken: bisherige, die weiterhin Ziel sind, plus neu hinzugefügte
        sync = (set(konto.sync_gruppen) & ziel) | dazu
    konto.sync_gruppen = sorted(sync)
    konto.save()
    if weg:
        user.groups.remove(*weg)
    if dazu:
        user.groups.add(*dazu)
    if dazu or weg:
        from .cache import rechte_invalidieren

        rechte_invalidieren()
        logger.info("LDAP-Gruppen für %s synchronisiert: hinzugefügt=%s, entfernt=%s",
                    user.get_username(), ergebnis["dazu"], ergebnis["weg"])
    return ergebnis


def sperren(user, grund):
    """Deaktiviert einen vorhandenen LDAP-Benutzer, weil das Verzeichniskonto gesperrt/entfernt ist."""
    if not user.pk or not ist_ldap_benutzer(user):
        return False
    geaendert = user.is_active
    if user.is_active:
        user.is_active = False
        user.save(update_fields=["is_active"])
    LdapKonto.objects.filter(benutzer=user).update(gesperrt_durch_ldap=True)
    logger.warning("LDAP-Benutzer %s deaktiviert: %s", user.get_username(), grund)
    return geaendert


def entsperren_falls_ldap(user):
    """Gibt einen Benutzer frei, der nur wegen einer Verzeichnissperre deaktiviert war. → True, wenn erlaubt."""
    if user.is_active:
        return True
    konto = LdapKonto.objects.filter(benutzer=user).first() if user.pk else None
    if konto and konto.gesperrt_durch_ldap:
        user.is_active = True
        user.save(update_fields=["is_active"])
        LdapKonto.objects.filter(benutzer=user).update(gesperrt_durch_ldap=False)
        logger.info("LDAP-Benutzer %s wieder aktiviert (Konto im Verzeichnis freigegeben)", user.get_username())
        return True
    return False
