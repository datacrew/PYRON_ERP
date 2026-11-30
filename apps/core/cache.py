"""Zentrale Cache-Hilfen (Feature 17, Datenbank-Performance).

Grundsätze
==========
* Es wird ausschließlich der Django-Cache verwendet (``settings.CACHES``) – Standard ohne zusätzliche
  Abhängigkeit (LocMem in der Entwicklung, Dateicache im Betrieb), Redis nur optional per Umgebungsvariable.
* Alle Schlüssel beginnen mit einem der Präfixe aus ``ERLAUBTE_PRAEFIXE``. Ein Test prüft, dass nach dem
  Aufruf GoBD-relevanter Ansichten keine anderen Schlüssel im Cache stehen.
* **Niemals gecacht** werden GoBD-relevante Daten (siehe ``NIE_CACHEN``): Belege und Positionen,
  Buchungen/Buchungszeilen, Kontoblätter, Salden für Abschluss/Bilanz/GuV/SuSa/UStVA, das DMS-Archiv,
  Lagerbewegungen sowie alle Dokumente (PDF, E-Rechnung, DATEV-/SEPA-Exporte). Diese Ansichten lesen immer
  direkt aus der Datenbank – Änderungen sind sofort sichtbar.
* Gecacht werden nur abgeleitete, unkritische Werte:
    - Rechte und Menü je Benutzer (Invalidierung per Signal über einen Versionszähler),
    - Stammdaten-Lookups für die Oberfläche (aktive Module, Mandant für Kopfzeile; Invalidierung per Signal),
    - Dashboard-/Cockpit-Kennzahlen (nur Zeitablauf, Standard 10 Minuten, mit „Stand“-Angabe in der Oberfläche).
"""
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

PRAEFIX_RECHTE = "erp:rechte:"
PRAEFIX_STAMM = "erp:stamm:"
PRAEFIX_KENNZAHLEN = "erp:kz:"
ERLAUBTE_PRAEFIXE = (PRAEFIX_RECHTE, PRAEFIX_STAMM, PRAEFIX_KENNZAHLEN)

# Dokumentation + Prüfliste für Tests: diese Datenbereiche dürfen nie in den Cache.
NIE_CACHEN = (
    "belege (Beleg, Position, Belegnummern)",
    "fibu (Buchung, Buchungszeile, Kontoblatt, Salden für Abschluss/Bilanz/GuV/SuSa/UStVA, DATEV-Export)",
    "dms (Archivdokumente, Versionen, Prüfsummen)",
    "lager (Lagerbewegungen)",
    "Dokumente (PDF, E-Rechnung, SEPA-XML)",
)

VERSION_RECHTE = PRAEFIX_RECHTE + "version"


def _rechte_sekunden():
    return getattr(settings, "ERP_CACHE_RECHTE_SEKUNDEN", 300)


def kennzahlen_sekunden():
    return getattr(settings, "ERP_CACHE_KENNZAHLEN_SEKUNDEN", 600)


# ------------------------------------------------------------------ Rechte / Menü

def _rechte_version():
    v = cache.get(VERSION_RECHTE)
    if v is None:
        v = 1
        cache.add(VERSION_RECHTE, v, None)
    return v


def rechte_schluessel(user):
    """Schlüssel enthält Versionszähler sowie Aktiv-/Superuser-Status (deren Änderung wirkt so sofort)."""
    return f"{PRAEFIX_RECHTE}v{_rechte_version()}:{user.pk}:{int(user.is_active)}{int(user.is_superuser)}"


def rechte_laden(user):
    daten = cache.get(rechte_schluessel(user))
    return None if daten is None else {code: set(akt) for code, akt in daten.items()}


def rechte_speichern(user, rechte):
    cache.set(rechte_schluessel(user), {code: sorted(akt) for code, akt in rechte.items()}, _rechte_sekunden())


def _version_erhoehen():
    try:
        cache.incr(VERSION_RECHTE)
    except ValueError:  # Schlüssel (noch) nicht vorhanden oder verdrängt
        cache.set(VERSION_RECHTE, 2, None)


def rechte_invalidieren():
    """Alle Rechte-/Menü-Einträge ungültig machen – sofort und erneut nach dem Commit.

    Das zweite Erhöhen nach dem Commit verhindert, dass ein paralleler Request zwischen Signal und Commit
    noch den alten Datenbankstand unter der neuen Version ablegt.
    """
    _version_erhoehen()
    transaction.on_commit(_version_erhoehen)


# ------------------------------------------------------------------ Stammdaten-Lookups

def stamm(name, laden):
    """Kleiner Lookup-Cache für Oberflächen-Stammdaten (Invalidierung über ``stamm_invalidieren``)."""
    schluessel = PRAEFIX_STAMM + name
    wert = cache.get(schluessel)
    if wert is None:
        wert = laden()
        cache.set(schluessel, wert, _rechte_sekunden())
    return wert


def stamm_invalidieren(*namen):
    schluessel = [PRAEFIX_STAMM + n for n in namen]
    cache.delete_many(schluessel)
    transaction.on_commit(lambda: cache.delete_many(schluessel))


# ------------------------------------------------------------------ Kennzahlen

def kennzahl(name, berechnen, sekunden=None, neu=False):
    """Liefert ``(wert, stand)``; ``stand`` ist der Berechnungszeitpunkt (für die Anzeige „Stand: …“).

    ``neu=True`` (Schaltfläche „Aktualisieren“) berechnet sofort neu und ersetzt den Eintrag.
    Nur für Kennzahlen von Startseite/Cockpit verwenden – nie für Daten, die in Belege, Buchungen,
    Abschlüsse oder Exporte einfließen.
    """
    schluessel = PRAEFIX_KENNZAHLEN + name
    eintrag = None if neu else cache.get(schluessel)
    if eintrag is None:
        eintrag = {"wert": berechnen(), "stand": timezone.now()}
        cache.set(schluessel, eintrag, kennzahlen_sekunden() if sekunden is None else sekunden)
    return eintrag["wert"], eintrag["stand"]


def alles_leeren():
    """Gesamten ERP-Cache leeren (Befehl ``erp_cache_leeren``, Testläufer)."""
    cache.clear()
