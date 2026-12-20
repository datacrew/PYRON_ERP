"""Fachlogik der Hallenmonitore: Anlegen, Entwurf, Vorschau, Freigabe, Versionen und Anzeige.

Ablauf: Konfiguration im **Entwurf** bearbeiten → in der **Vorschau** mit Live-Daten prüfen → **freigeben**
(neue, unveränderliche ``MonitorVersion``). Der Hallenmonitor zeigt immer die zuletzt freigegebene Fassung.
„Verwerfen“ setzt den Entwurf auf die freigegebene Fassung zurück, „Wiederherstellen“ gibt eine frühere Version
erneut (als neue Version) frei.
"""
from django.db import transaction
from django.utils import timezone

from . import konfiguration, widgets
from .models import HallenmonitorFehler, Monitor, MonitorVersion, Vorlage


def _pruefen(roh, linie):
    konf, fehler = konfiguration.normalisieren(roh, linie)
    if fehler:
        raise HallenmonitorFehler(" ".join(fehler))
    return konf


def monitor_anlegen(code, bezeichnung, linie, vorlage=None, user=None):
    """Neuer Monitor mit Entwurf aus Vorlage bzw. Standardkonfiguration (noch nicht freigegeben)."""
    if vorlage is not None and vorlage.linie_id not in (None, linie.pk):
        raise HallenmonitorFehler("Die Vorlage gehört zu einer anderen Produktionslinie.")
    roh = vorlage.konfiguration if vorlage is not None and vorlage.konfiguration else konfiguration.standard()
    konf, _ = konfiguration.normalisieren(roh, linie)   # veraltete Vorlagen werden still bereinigt
    return Monitor.objects.create(code=code, bezeichnung=bezeichnung, linie=linie, entwurf=konf,
                                  entwurf_geaendert_am=timezone.now(), entwurf_geaendert_von=user)


def entwurf_speichern(monitor, roh, user=None):
    """Entwurf prüfen und speichern; bei Fehlern ``HallenmonitorFehler`` (nichts wird gespeichert)."""
    monitor.entwurf = _pruefen(roh, monitor.linie)
    monitor.entwurf_geaendert_am = timezone.now()
    monitor.entwurf_geaendert_von = user
    monitor.save(update_fields=["entwurf", "entwurf_geaendert_am", "entwurf_geaendert_von"])
    return monitor


def _neue_version(monitor, konf, user, kommentar):
    m = Monitor.objects.select_for_update().get(pk=monitor.pk)
    m.version += 1
    m.konfiguration = konf
    m.entwurf = konf
    m.freigegeben_am = timezone.now()
    m.freigegeben_von = user
    m.save(update_fields=["version", "konfiguration", "entwurf", "freigegeben_am", "freigegeben_von"])
    MonitorVersion.objects.create(monitor=m, version=m.version, konfiguration=konf, freigegeben_am=m.freigegeben_am,
                                  freigegeben_von=user, kommentar=kommentar[:300])
    for feld in ("version", "konfiguration", "entwurf", "freigegeben_am", "freigegeben_von_id"):
        setattr(monitor, feld, getattr(m, feld))
    return monitor


@transaction.atomic
def freigeben(monitor, user=None, kommentar=""):
    """Entwurf als neue Version freigeben (ab der nächsten Aktualisierung auf dem Hallenmonitor sichtbar)."""
    if not monitor.entwurf:
        raise HallenmonitorFehler("Es gibt keinen Entwurf zum Freigeben.")
    if monitor.ist_freigegeben and not monitor.hat_entwurf:
        raise HallenmonitorFehler("Der Entwurf entspricht bereits der freigegebenen Version.")
    konf = _pruefen(monitor.entwurf, monitor.linie)
    return _neue_version(monitor, konf, user, kommentar or "Freigabe")


@transaction.atomic
def wiederherstellen(monitor, version, user=None):
    """Frühere Version erneut freigeben (als neue Version; Entwurf wird überschrieben)."""
    try:
        alt = monitor.versionen.get(version=version)
    except MonitorVersion.DoesNotExist:
        raise HallenmonitorFehler(f"Version {version} existiert nicht.") from None
    # Widgets, die es nicht mehr gibt, oder geänderte Arbeitsplätze der Linie werden still bereinigt
    konf, _ = konfiguration.normalisieren(alt.konfiguration, monitor.linie)
    return _neue_version(monitor, konf, user, f"Wiederhergestellt aus Version {version}")


def verwerfen(monitor, user=None):
    """Entwurf verwerfen – zurück zur zuletzt freigegebenen Konfiguration."""
    if not monitor.ist_freigegeben:
        raise HallenmonitorFehler("Es gibt noch keine freigegebene Konfiguration.")
    monitor.entwurf = monitor.konfiguration
    monitor.entwurf_geaendert_am = timezone.now()
    monitor.entwurf_geaendert_von = user
    monitor.save(update_fields=["entwurf", "entwurf_geaendert_am", "entwurf_geaendert_von"])
    return monitor


def als_vorlage_speichern(monitor, bezeichnung, nur_diese_linie=True, user=None):
    """Aktuellen Entwurf als Vorlage speichern. Der Arbeitsplatzfilter wird nur in linienbezogene Vorlagen übernommen."""
    konf = dict(_pruefen(monitor.entwurf or konfiguration.standard(), monitor.linie))
    if not nur_diese_linie:
        konf["arbeitsplaetze"] = []
    return Vorlage.objects.create(bezeichnung=bezeichnung, linie=monitor.linie if nur_diese_linie else None,
                                  konfiguration=konf, erstellt_von=user)


# ------------------------------------------------------------------ Anzeige

def kontext_bauen(monitor, konf, user=None, request=None, vorschau=False):
    plaetze = list(monitor.linie.arbeitsplaetze.filter(aktiv=True).order_by("code")
                   .values_list("pk", "code", "bezeichnung"))
    if konf.get("arbeitsplaetze"):
        filter_ids = set(konf["arbeitsplaetze"])
        plaetze = [p for p in plaetze if p[0] in filter_ids]
    return widgets.MonitorKontext(monitor=monitor, linie=monitor.linie, arbeitsplatz_ids=[p[0] for p in plaetze],
                                  horizont_tage=konf["horizont_tage"], user=user, request=request,
                                  vorschau=vorschau, arbeitsplaetze=plaetze)


def anzeigen(monitor, user=None, request=None, vorschau=False):
    """Alle Widgets eines Monitors rendern.

    ``vorschau=True`` zeigt den Entwurf, sonst die freigegebene Konfiguration. Widgets ohne Leserecht des
    Benutzers auf ihre Quellmodule werden ausgeblendet (``ausgeblendet`` zählt sie für den Hinweis).
    """
    roh = monitor.entwurf if vorschau else monitor.konfiguration
    konf, _ = konfiguration.normalisieren(roh or {}, None)
    k = kontext_bauen(monitor, konf, user, request, vorschau)
    karten, ausgeblendet = [], 0
    for eintrag in konf["widgets"]:
        w = widgets.holen(eintrag["code"])
        if not w.erlaubt(user):
            ausgeblendet += 1
            continue
        karten.append(widgets.rendern(k, eintrag))
    staende = [c["datenstand"] for c in karten if c["datenstand"]]
    return {"konf": konf, "karten": karten, "ausgeblendet": ausgeblendet, "abgefragt": k.jetzt,
            "datenstand": max(staende) if staende else None, "fehler": sum(c["fehler"] for c in karten),
            "ohne_arbeitsplaetze": not k.arbeitsplatz_ids, "kontext": k}
