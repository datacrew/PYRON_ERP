"""Fachlogik Lohnvorbereitung und externe Übergabe (P6 C4).

Ablauf je Monat: **Periode anlegen** → **ermitteln** (Bewegungen aus den Quelldaten sammeln, Mindestlohn prüfen) →
**Prüfung abschließen** (jede Unterschreitung braucht einen Klärungsvermerk) → **freigeben** (zweite Person,
Vier-Augen-Prinzip; danach unveränderlich mit Prüfsumme) → **Übergabe** (Übergabedaten anzeigen, explizit
freigeben, Exportdatei mit SHA-256 unveränderlich archivieren). Korrekturen nach der Freigabe laufen über eine neue
Periodenversion; die freigegebene Vorversion bleibt unverändert erhalten und wird erst bei der Freigabe der
Korrektur als „ersetzt“ gekennzeichnet.

Quelldaten (alle bereits im ERP vorhanden):

* Arbeitszeit: abgeschlossene Anwesenheiten (Kommen/Gehen) aus der Zeiterfassung; die Zeiterfassung kennt keine
  eigene Freigabe – abgeschlossene Anwesenheiten inkl. protokollierter Korrekturen gelten als freigegeben, offene
  Anwesenheiten werden nicht berücksichtigt und als Hinweis gemeldet. Bei fester Pausenregelung (Betriebsvereinbarung)
  wird die gesetzliche Mindestpause abgezogen. Ein Arbeitstag zählt zum Datum des Kommens.
* Zuschlagszeiten minutengenau aus den Anwesenheiten: Nacht 23–6 Uhr (§ 2 Abs. 3 ArbZG), Sonntag und Feiertag
  jeweils 0–24 Uhr; trifft Sonntag auf einen Feiertag, gilt nur der Feiertagszuschlag. Bei fester Pausenregelung
  werden die Zuschlagsminuten anteilig um die Pause gekürzt.
* Entgelt: Vertragsstände der Personalakte (je Tag der gültige Stand); ohne Personalakte der Stundenlohn aus dem
  Mitarbeiterstamm (mit Hinweis). Monatsgehälter anteilig nach Kalendertagen der Beschäftigung.
* Akkord: Akkordauswertung der Produktion (Stempelungen und Gutmengen). Übergeben wird der Akkordmehrverdienst über
  dem Grundlohn der Akkordstunden; der Akkord-Stundenverdienst wird zusätzlich dem Mindestlohn gegenübergestellt.
* Fehlzeiten: genehmigte Abwesenheiten der Schichtplanung (Tage Mo–Fr ohne Feiertage).
* Prämien und Zulagen: manuell erfasste Bewegungen des Monats.

Mindestlohnprüfung: Soll = Σ tatsächliche Arbeitsstunden je Tag × Mindestlohnsatz des jeweiligen Tages (freigegebener
Regelstand); Ist = Summe der Beträge aller auf den Mindestlohn anrechenbaren Lohnarten. Für Gehaltsempfänger ohne
Zeiterfassung gelten die vertraglichen Stunden (Wochenstunden × 13/3, anteilig). Das Ergebnis ist ein Hinweis zur
Klärung und ersetzt keine Lohnabrechnung oder rechtliche Prüfung.
"""
import csv
import hashlib
import io
import json
from calendar import monthrange
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.core.files.base import ContentFile
from django.db import connection, transaction
from django.utils import timezone

from apps.core.nummernkreise import naechste_nummer

from .models import (Erfassung, Exportprofil, LohnFehler, Lohnart, Lohnperiode, Lohnposition, Lohnprotokoll,
                     Mindestlohnsatz, Personenergebnis, Uebergabe)

MODUL = "lohnvorbereitung"
NK_PERIODE = "LOHNPERIODE"
NK_UEBERGABE = "LOHNUEBERGABE"
KETTEN_SPERRE = 470843  # pg_advisory_xact_lock-Schlüssel (Personal 470840, Qualifikationen 470841, Schicht 470842)
NACHT_BEGINN, NACHT_ENDE = 23, 6  # § 2 Abs. 3 ArbZG
TAG_HINWEIS_MIN = 10 * 60
NULL = Decimal("0")
CENT = Decimal("0.01")
HINWEIS_RECHT = ("Die Lohnvorbereitung erstellt keine Lohnabrechnung (keine Lohnsteuer, Sozialversicherung oder "
                 "Nettobeträge). Beträge dienen nur der Plausibilitäts- und Mindestlohnprüfung; maßgeblich ist die "
                 "Abrechnung des Lohnbüros. Die Mindestlohnprüfung ersetzt keine rechtliche Prüfung.")


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def _name(benutzer):
    return benutzer.get_username() if getattr(benutzer, "pk", None) else "System"


def _json(wert):
    if wert is None or isinstance(wert, (bool, int, str)):
        return wert
    if isinstance(wert, (list, tuple)):
        return [_json(w) for w in wert]
    if isinstance(wert, dict):
        return {str(k): _json(v) for k, v in wert.items()}
    if hasattr(wert, "isoformat"):
        return wert.isoformat()
    return str(wert)


def _geld(wert):
    return Decimal(wert).quantize(CENT, rounding=ROUND_HALF_UP)


def _std(minuten):
    return _geld(Decimal(str(minuten)) / 60)


def _de(wert, stellen=2):
    return "" if wert is None else f"{wert:.{stellen}f}".replace(".", ",")


def monatsanfang(tag):
    return tag.replace(day=1)


def monatsende(tag):
    return tag.replace(day=monthrange(tag.year, tag.month)[1])


# ------------------------------------------------------------------ Protokoll (Hash-Kette) und Prüfsummen

def pruefsumme_protokoll(p):
    daten = {"zeitpunkt": p.zeitpunkt.isoformat(), "periode": p.periode_id, "aktion": p.aktion, "objekt": p.objekt,
             "daten": p.daten, "grund": p.grund, "benutzer": p.benutzername, "vorgaenger": p.vorgaenger_pruefsumme}
    return hashlib.sha256(json.dumps(daten, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def protokollieren(aktion, *, periode=None, objekt="", daten=None, grund="", benutzer=None):
    """Hängt einen Eintrag an das Lohnprotokoll an (serialisiert per Advisory-Lock). Es werden keine Entgeltbeträge
    einzelner Personen protokolliert – nur Vorgänge, Nummern, Anzahlen und Prüfsummen."""
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", [KETTEN_SPERRE])
        vorgaenger = Lohnprotokoll.objects.order_by("-pk").values_list("pruefsumme", flat=True).first() or ""
        p = Lohnprotokoll(
            zeitpunkt=timezone.now().replace(microsecond=0), periode=periode, aktion=aktion, objekt=objekt[:60],
            daten=_json(daten or {}), grund=(grund or "")[:300], benutzer=_benutzer(benutzer),
            benutzername=_name(benutzer), vorgaenger_pruefsumme=vorgaenger)
        p.pruefsumme = pruefsumme_protokoll(p)
        p.save()
    return p


def kette_pruefen():
    fehler, vorher, anzahl = [], "", 0
    for p in Lohnprotokoll.objects.order_by("pk").iterator():
        anzahl += 1
        if p.vorgaenger_pruefsumme != vorher:
            fehler.append(f"Lohnprotokoll #{p.pk}: Verkettung unterbrochen.")
        if pruefsumme_protokoll(p) != p.pruefsumme:
            fehler.append(f"Lohnprotokoll #{p.pk}: Prüfsumme abweichend.")
        vorher = p.pruefsumme
    return anzahl, fehler


def pruefsumme_mindestlohn(s):
    daten = {"gueltig_ab": s.gueltig_ab.isoformat(), "betrag": f"{Decimal(s.betrag):.2f}", "quelle": s.quelle}
    return hashlib.sha256(json.dumps(daten, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def pruefsumme_periode(periode):
    """SHA-256 über Kopf, alle Positionen und alle Prüfergebnisse einer Periode."""
    positionen = sorted([m, la, s, k, e, a, f"{me:.2f}", "" if sa is None else f"{sa:.4f}",
                         "" if b is None else f"{b:.2f}", ks, q] for m, la, s, k, e, a, me, sa, b, ks, q in
                        periode.positionen.values_list("mitarbeiter_id", "lohnart_id", "lohnart_schluessel",
                                                       "kategorie", "einheit", "anrechenbar", "menge", "satz",
                                                       "betrag", "kostenstelle", "quelle"))
    ergebnisse = sorted([m, f"{st:.2f}", f"{an:.2f}", f"{so:.2f}", f"{d:.2f}", s, v] for m, st, an, so, d, s, v in
                        periode.ergebnisse.values_list("mitarbeiter_id", "stunden", "entgelt_anrechenbar",
                                                       "mindestlohn_soll", "differenz", "status", "vermerk"))
    daten = {"nummer": periode.nummer, "monat": periode.monat.isoformat(), "version": periode.version,
             "vorgaenger": periode.vorgaenger_id, "ermittelt_von": periode.ermittelt_von_id,
             "geprueft_von": periode.geprueft_von_id, "freigegeben_von": periode.freigegeben_von_id,
             "positionen": positionen, "ergebnisse": ergebnisse}
    return hashlib.sha256(json.dumps(daten, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def sha256_datei(datei):
    h = hashlib.sha256()
    datei.open("rb")
    try:
        for teil in datei.chunks():
            h.update(teil)
    finally:
        datei.close()
    return h.hexdigest()


def datei_pruefen(u):
    """True, wenn die archivierte Exportdatei vorhanden ist und ihr SHA-256 stimmt."""
    try:
        return sha256_datei(u.datei) == u.sha256
    except (FileNotFoundError, OSError, ValueError):
        return False


def integritaet_pruefen(mit_dateien=True):
    """Hash-Kette des Protokolls, Prüfsummen freigegebener Regelstände und Perioden sowie die SHA-256 der
    archivierten Exportdateien → (Anzahl, [Fehler])."""
    anzahl, fehler = kette_pruefen()
    for s in Mindestlohnsatz.objects.filter(status=Mindestlohnsatz.Status.FREIGEGEBEN).iterator():
        anzahl += 1
        if pruefsumme_mindestlohn(s) != s.pruefsumme:
            fehler.append(f"Mindestlohnsatz ab {s.gueltig_ab:%d.%m.%Y}: Prüfsumme abweichend.")
    for p in Lohnperiode.objects.filter(status__in=[Lohnperiode.Status.FREIGEGEBEN,
                                                   Lohnperiode.Status.ERSETZT]).iterator():
        anzahl += 1
        if pruefsumme_periode(p) != p.pruefsumme:
            fehler.append(f"Lohnperiode {p.nummer}: Prüfsumme abweichend.")
    if mit_dateien:
        for u in Uebergabe.objects.iterator():
            anzahl += 1
            if not datei_pruefen(u):
                fehler.append(f"Übergabe {u.nummer}: Exportdatei fehlt oder SHA-256 abweichend.")
    return anzahl, fehler


# ------------------------------------------------------------------ Mindestlohn-Regelstände

def mindestlohn_saetze():
    """Freigegebene Regelstände aufsteigend nach „gültig ab“."""
    return list(Mindestlohnsatz.objects.filter(status=Mindestlohnsatz.Status.FREIGEGEBEN).order_by("gueltig_ab"))


def satz_am(saetze, tag):
    gueltig = [s for s in saetze if s.gueltig_ab <= tag]
    return gueltig[-1] if gueltig else None


def mindestlohn_speichern(satz, benutzer):
    if satz.pk and Mindestlohnsatz.objects.filter(pk=satz.pk, status=Mindestlohnsatz.Status.FREIGEGEBEN).exists():
        raise LohnFehler("Freigegebene Regelstände sind unveränderlich.")
    neu = not satz.pk
    if neu:
        satz.erfasst_von = _benutzer(benutzer)
    satz.status = Mindestlohnsatz.Status.ENTWURF
    with transaction.atomic():
        satz.save()
        protokollieren(Lohnprotokoll.Aktion.MINDESTLOHN, objekt=f"ab {satz.gueltig_ab:%d.%m.%Y}",
                       daten={"vorgang": "erfasst" if neu else "geändert", "betrag": satz.betrag,
                              "quelle": satz.quelle}, benutzer=benutzer)
    return satz


def mindestlohn_freigeben(satz, benutzer):
    """Gibt einen Regelstand frei (Vier-Augen-Prinzip). Rückwirkende Regelstände für bereits freigegebene
    Lohnperioden sind ausgeschlossen – freigegebene Ergebnisse werden nie unbemerkt geändert."""
    if satz.status != Mindestlohnsatz.Status.ENTWURF:
        raise LohnFehler("Der Regelstand ist bereits freigegeben.")
    if satz.erfasst_von_id and satz.erfasst_von_id == getattr(benutzer, "pk", None):
        raise LohnFehler("Vier-Augen-Prinzip: Den Regelstand muss eine andere Person freigeben, als sie erfasst hat.")
    betroffen = list(Lohnperiode.objects.filter(
        status__in=[Lohnperiode.Status.FREIGEGEBEN, Lohnperiode.Status.ERSETZT],
        monat__gte=monatsanfang(satz.gueltig_ab)).values_list("nummer", flat=True)[:5])
    if betroffen:
        raise LohnFehler(f"Der Regelstand ab {satz.gueltig_ab:%d.%m.%Y} beträfe bereits freigegebene Lohnperioden "
                         f"({', '.join(betroffen)}). Neue Sätze müssen vor Beginn des Abrechnungszeitraums "
                         f"eingetragen sein; rückwirkende Änderungen bitte fachlich klären.")
    with transaction.atomic():
        satz.status = Mindestlohnsatz.Status.FREIGEGEBEN
        satz.freigegeben_am = timezone.now()
        satz.freigegeben_von = _benutzer(benutzer)
        satz.pruefsumme = pruefsumme_mindestlohn(satz)
        satz.save()
        protokollieren(Lohnprotokoll.Aktion.MINDESTLOHN, objekt=f"ab {satz.gueltig_ab:%d.%m.%Y}",
                       daten={"vorgang": "freigegeben", "betrag": satz.betrag, "pruefsumme": satz.pruefsumme},
                       benutzer=benutzer)
    return satz


def mindestlohn_loeschen(satz, benutzer):
    if satz.status != Mindestlohnsatz.Status.ENTWURF:
        raise LohnFehler("Freigegebene Regelstände können nicht gelöscht werden.")
    with transaction.atomic():
        protokollieren(Lohnprotokoll.Aktion.MINDESTLOHN, objekt=f"ab {satz.gueltig_ab:%d.%m.%Y}",
                       daten={"vorgang": "Entwurf gelöscht", "betrag": satz.betrag}, benutzer=benutzer)
        satz.delete()


def mindestlohn_hinweise(stichtag=None):
    """Hinweise zur Pflege der Regelstände (Startseite, Übersicht)."""
    stichtag = stichtag or timezone.localdate()
    h = []
    saetze = mindestlohn_saetze()
    aktuell = satz_am(saetze, stichtag)
    if not aktuell:
        h.append(f"Für den {stichtag:%d.%m.%Y} ist kein freigegebener Mindestlohnsatz hinterlegt.")
    entwuerfe = Mindestlohnsatz.objects.filter(status=Mindestlohnsatz.Status.ENTWURF).count()
    if entwuerfe:
        h.append(f"{entwuerfe} Regelstand/-stände im Entwurf – werden erst nach Freigabe verwendet.")
    return h


# ------------------------------------------------------------------ Lohnarten und manuelle Bewegungen

def lohnart_speichern(lohnart, benutzer):
    """Speichert eine Lohnart. Jede Änderung der Regel (Anrechenbarkeit, Prozentsatz, Lohnartennummer …) hebt die
    fachliche Freigabe auf; bereits ermittelte Perioden behalten ihre Momentaufnahme."""
    alt = Lohnart.objects.filter(pk=lohnart.pk).first() if lohnart.pk else None
    geaendert = [f for f in Lohnart.REGELFELDER if alt is None or getattr(alt, f) != getattr(lohnart, f)]
    if geaendert:
        lohnart.regel_freigegeben_am = None
        lohnart.regel_freigegeben_von = None
    with transaction.atomic():
        lohnart.save()
        if geaendert:
            protokollieren(Lohnprotokoll.Aktion.LOHNART, objekt=lohnart.code,
                           daten={"vorgang": "angelegt" if alt is None else "geändert",
                                  "felder": geaendert, "anrechenbar": lohnart.anrechenbar,
                                  "zuschlag_prozent": lohnart.zuschlag_prozent,
                                  "lohnartennummer": lohnart.export_schluessel}, benutzer=benutzer)
    return lohnart


def lohnart_freigeben(lohnart, benutzer):
    if lohnart.regel_freigegeben:
        raise LohnFehler("Die Regel dieser Lohnart ist bereits freigegeben.")
    lohnart.full_clean()
    with transaction.atomic():
        lohnart.regel_freigegeben_am = timezone.now()
        lohnart.regel_freigegeben_von = _benutzer(benutzer)
        lohnart.save(update_fields=["regel_freigegeben_am", "regel_freigegeben_von"])
        protokollieren(Lohnprotokoll.Aktion.LOHNART, objekt=lohnart.code,
                       daten={"vorgang": "Regel freigegeben", "anrechenbar": lohnart.anrechenbar,
                              "begruendung": lohnart.anrechenbar_begruendung,
                              "zuschlag_prozent": lohnart.zuschlag_prozent,
                              "lohnartennummer": lohnart.export_schluessel}, benutzer=benutzer)
    return lohnart


def erfassung_speichern(erfassung, benutzer):
    erfassung.monat = monatsanfang(erfassung.monat)
    if erfassung.lohnart.kategorie != Lohnart.Kategorie.PRAEMIE:
        raise LohnFehler("Manuell erfasst werden nur Lohnarten der Kategorie „Prämie / Zulage“.")
    if erfassung.lohnart.einheit == Lohnart.Einheit.EURO and erfassung.betrag is None:
        raise LohnFehler("Für diese Lohnart bitte einen Betrag angeben.")
    neu = not erfassung.pk
    if neu:
        erfassung.erfasst_von = _benutzer(benutzer)
    with transaction.atomic():
        erfassung.save()
        protokollieren(Lohnprotokoll.Aktion.ERFASSUNG, objekt=erfassung.mitarbeiter.personalnummer,
                       daten={"vorgang": "erfasst" if neu else "geändert", "monat": f"{erfassung.monat:%m/%Y}",
                              "lohnart": erfassung.lohnart.code}, benutzer=benutzer)
    return erfassung


def erfassung_loeschen(erfassung, benutzer):
    with transaction.atomic():
        protokollieren(Lohnprotokoll.Aktion.ERFASSUNG, objekt=erfassung.mitarbeiter.personalnummer,
                       daten={"vorgang": "gelöscht", "monat": f"{erfassung.monat:%m/%Y}",
                              "lohnart": erfassung.lohnart.code}, benutzer=benutzer)
        erfassung.delete()


def monat_freigegeben(monat):
    """Nummer der freigegebenen (wirksamen) Periode des Monats oder ''."""
    return Lohnperiode.objects.filter(monat=monatsanfang(monat), status=Lohnperiode.Status.FREIGEGEBEN) \
        .values_list("nummer", flat=True).first() or ""


# ------------------------------------------------------------------ Zuschlagszeiten

def zuschlagsminuten(kommen, gehen, feiertage):
    """Minuten in Nacht- (23–6 Uhr), Sonntags- und Feiertagszeit für einen Anwesenheitsblock (lokale Zeiten).
    Sonntag und Feiertag schließen sich aus (Feiertag hat Vorrang); Nacht kommt zusätzlich hinzu."""
    tz = kommen.tzinfo
    schnitte = set()
    tag = kommen.date()
    while tag <= gehen.date():
        for stunde in (0, NACHT_ENDE, NACHT_BEGINN):
            p = datetime.combine(tag, time(stunde))
            if tz is not None:
                p = timezone.make_aware(p, tz)
            if kommen < p < gehen:
                schnitte.add(p)
        tag += timedelta(days=1)
    punkte = [kommen] + sorted(schnitte) + [gehen]
    erg = {"NACHT": 0.0, "SONNTAG": 0.0, "FEIERTAG": 0.0}
    for a, b in zip(punkte, punkte[1:]):
        minuten = (b - a).total_seconds() / 60
        if minuten <= 0:
            continue
        lokal = timezone.localtime(a, tz) if tz is not None else a
        if lokal.hour >= NACHT_BEGINN or lokal.hour < NACHT_ENDE:
            erg["NACHT"] += minuten
        if lokal.date() in feiertage:
            erg["FEIERTAG"] += minuten
        elif lokal.weekday() == 6:
            erg["SONNTAG"] += minuten
    return erg


def _arbeitstage_mo_fr(von, bis, feiertage):
    n, tag = 0, von
    while tag <= bis:
        if tag.weekday() < 5 and tag not in feiertage:
            n += 1
        tag += timedelta(days=1)
    return n


# ------------------------------------------------------------------ Ermittlung

def benoetigte_lohnarten():
    """{Kategorie: Lohnart} der automatisch erzeugten Bewegungen; LohnFehler, wenn eine fehlt oder ihre Regel nicht
    fachlich freigegeben ist."""
    arten = {la.kategorie: la for la in Lohnart.objects.filter(aktiv=True, kategorie__in=Lohnart.AUTOMATISCH)}
    fehlen = [Lohnart.Kategorie(k).label for k in Lohnart.AUTOMATISCH if k not in arten]
    offen = [la.code for la in arten.values() if not la.regel_freigegeben]
    if fehlen:
        raise LohnFehler(f"Es fehlt je eine aktive Lohnart für: {', '.join(fehlen)}.")
    if offen:
        raise LohnFehler(f"Die Regeln folgender Lohnarten sind nicht fachlich freigegeben: {', '.join(offen)}.")
    return arten


def _personen(monat, bis):
    """IDs aller Mitarbeiter mit Beschäftigung (Vertragsstand) oder Bewegungsdaten im Monat."""
    from apps.personal.models import Vertragsstand
    from apps.produktion.models import Anwesenheit, Stempelung
    from apps.schichtplanung.models import Abwesenheit

    tz = timezone.get_current_timezone()
    anfang = timezone.make_aware(datetime.combine(monat, time.min), tz)
    ende = timezone.make_aware(datetime.combine(bis + timedelta(days=1), time.min), tz)
    ids = set(Vertragsstand.objects.filter(status=Vertragsstand.Status.FREIGEGEBEN, eintritt__lte=bis)
              .exclude(austritt__lt=monat).values_list("akte__mitarbeiter_id", flat=True))
    ids |= set(Anwesenheit.objects.filter(kommen__gte=anfang, kommen__lt=ende).values_list("mitarbeiter_id", flat=True))
    ids |= set(Stempelung.objects.filter(beginn__gte=anfang, beginn__lt=ende).values_list("mitarbeiter_id", flat=True))
    ids |= set(Abwesenheit.objects.filter(von__lte=bis, bis__gte=monat, status=Abwesenheit.Status.GENEHMIGT)
               .values_list("mitarbeiter_id", flat=True))
    ids |= set(Erfassung.objects.filter(monat=monat).values_list("mitarbeiter_id", flat=True))
    ids.discard(None)
    return ids


class _Sammler:
    """Sammelt die Bewegungen einer Person je Lohnart (Menge, Betrag, verwendete Sätze, Erläuterungen)."""

    def __init__(self):
        self.daten = {}

    def add(self, lohnart, quelle, menge=NULL, betrag=None, satz=None, erlaeuterung="", einzeln=False):
        schluessel = (lohnart.pk, quelle, len(self.daten)) if einzeln else (lohnart.pk, quelle)
        e = self.daten.setdefault(schluessel, {"lohnart": lohnart, "quelle": quelle, "menge": NULL, "betrag": None,
                                               "saetze": set(), "erlaeuterung": []})
        e["menge"] += Decimal(str(menge))
        if betrag is not None:
            e["betrag"] = (e["betrag"] or NULL) + Decimal(str(betrag))
        if satz is not None:
            e["saetze"].add(Decimal(str(satz)))
        if erlaeuterung and erlaeuterung not in e["erlaeuterung"]:
            e["erlaeuterung"].append(erlaeuterung)

    def positionen(self, kostenstelle):
        for e in self.daten.values():
            la = e["lohnart"]
            menge = _geld(e["menge"])
            betrag = _geld(e["betrag"]) if e["betrag"] is not None else None
            if not menge and not betrag:
                continue
            satz = next(iter(e["saetze"])) if len(e["saetze"]) == 1 else None
            erl = "; ".join(e["erlaeuterung"])
            if len(e["saetze"]) > 1:
                erl = (erl + "; " if erl else "") + "mehrere Sätze im Monat"
            yield {"lohnart": la, "lohnart_schluessel": la.export_schluessel, "lohnart_bezeichnung": la.bezeichnung,
                   "kategorie": la.kategorie, "einheit": la.einheit, "anrechenbar": la.anrechenbar, "menge": menge,
                   "satz": satz, "betrag": betrag, "kostenstelle": kostenstelle, "quelle": e["quelle"],
                   "erlaeuterung": erl[:300]}


def berechnen(monat):
    """Ermittelt Bewegungen und Prüfergebnis je Person für einen Monat, ohne zu speichern.

    → {mitarbeiter_id: {"mitarbeiter", "positionen": [dict], "ergebnis": dict}}"""
    from apps.personal import services as personal
    from apps.personal.models import Personalakte, Vertragsstand
    from apps.produktion.models import Anwesenheit
    from apps.produktion.services import akkord_auswertung
    from apps.schichtplanung.services import abwesenheiten
    from apps.stammdaten.models import Mitarbeiter
    from apps.zeiterfassung.arbzg import arbeitstage, feiertage
    from apps.zeiterfassung.services import aktive_bv

    monat = monatsanfang(monat)
    bis = monatsende(monat)
    arten = benoetigte_lohnarten()
    saetze = mindestlohn_saetze()
    feier = feiertage(monat, bis)
    bv = aktive_bv(bis)
    pauschal = bool(bv and bv.pausen_pauschal)
    tage_im_monat = Decimal(monthrange(monat.year, monat.month)[1])
    ids = _personen(monat, bis)
    mitarbeiter = Mitarbeiter.objects.in_bulk(list(ids))
    akten = {a.mitarbeiter_id: a for a in Personalakte.objects.filter(mitarbeiter_id__in=ids)}
    zeit = arbeitstage(monat, bis, ids)
    abw = abwesenheiten(monat, bis, ids)
    akkord = {z["mitarbeiter"].pk: z for z in akkord_auswertung(monat, bis)["zeilen"]}
    erfassungen = defaultdict(list)
    for e in Erfassung.objects.filter(monat=monat).select_related("lohnart"):
        erfassungen[e.mitarbeiter_id].append(e)
    tz = timezone.get_current_timezone()
    offene = defaultdict(int)
    for ma_id in Anwesenheit.objects.filter(
            kommen__gte=timezone.make_aware(datetime.combine(monat, time.min), tz),
            kommen__lt=timezone.make_aware(datetime.combine(bis + timedelta(days=1), time.min), tz),
            gehen__isnull=True, mitarbeiter_id__in=ids).values_list("mitarbeiter_id", flat=True):
        offene[ma_id] += 1

    ergebnis = {}
    for ma_id in sorted(ids, key=lambda i: mitarbeiter[i].personalnummer):
        ma = mitarbeiter[ma_id]
        akte = akten.get(ma_id)
        staende = personal.verlauf(akte) if akte else []
        hinweise, s = [], _Sammler()

        def stand(tag):
            gueltig = [x for x in staende if x.gueltig_ab <= tag]
            return gueltig[-1] if gueltig else None

        def stundensatz(st):
            if st is None:
                return Decimal(ma.stundenlohn or 0)
            return st.effektiver_stundenlohn

        if not akte:
            hinweise.append("Keine Personalakte – Stundenlohn aus dem Mitarbeiterstamm verwendet.")
        elif not staende:
            hinweise.append("Kein freigegebener Vertragsstand – Stundenlohn aus dem Mitarbeiterstamm verwendet.")
        letzter = stand(bis) or (staende[0] if staende else None)
        kostenstelle = letzter.kostenstelle.nummer if letzter and letzter.kostenstelle_id else ""

        # Arbeitszeit, Grundlohn und Zuschläge je Tag
        stunden_ist, soll, tage_json, regel = NULL, NULL, [], set()
        abw_tage = set()
        for a in abw.get(ma_id, []):
            tag = max(a.von, monat)
            while tag <= min(a.bis, bis):
                abw_tage.add(tag)
                tag += timedelta(days=1)
        for t in zeit.get(ma_id, []):
            st = stand(t.datum)
            if st is not None and not personal.beschaeftigt_am(st, t.datum):
                hinweise.append(f"Arbeitszeit am {t.datum:%d.%m.%Y} außerhalb des Beschäftigungszeitraums.")
            arbeit_min = t.arbeit_min(pauschal)
            if arbeit_min > TAG_HINWEIS_MIN:
                hinweise.append(f"{t.datum:%d.%m.%Y}: {_de(_std(arbeit_min))} h Arbeitszeit (über 10 h, § 3 ArbZG).")
            if t.datum in abw_tage:
                hinweise.append(f"{t.datum:%d.%m.%Y}: Anwesenheit trotz genehmigter Abwesenheit.")
            h = _std(arbeit_min)
            lohn = stundensatz(st)
            if lohn in (None, NULL):
                hinweise.append(f"{t.datum:%d.%m.%Y}: kein Stundenlohn hinterlegt.")
                lohn = NULL
            ml = satz_am(saetze, t.datum)
            if ml is None:
                hinweise.append(f"{t.datum:%d.%m.%Y}: kein freigegebener Mindestlohnsatz.")
            else:
                soll += h * ml.betrag
                regel.add(ml)
            stunden_ist += h
            tage_json.append({"datum": t.datum.isoformat(), "stunden": f"{h:.2f}", "stundenlohn": f"{lohn:.2f}",
                              "mindestlohn": f"{ml.betrag:.2f}" if ml else "", "feiertag": feier.get(t.datum, "")})
            gehalt = st is not None and st.entgeltart == Vertragsstand.Entgeltart.MONATSGEHALT
            if not gehalt:
                s.add(arten["STUNDEN"], Lohnposition.Quelle.ZEITERFASSUNG, h, h * lohn, lohn)
            faktor = (Decimal(str(arbeit_min)) / Decimal(str(t.anwesend_min))) if t.anwesend_min else NULL
            minuten = {"NACHT": 0.0, "SONNTAG": 0.0, "FEIERTAG": 0.0}
            for k, g in t.bloecke:
                for art, m in zuschlagsminuten(k, g, feier).items():
                    minuten[art] += m
            for art, m in minuten.items():
                if not m:
                    continue
                zh = _std(Decimal(str(m)) * faktor)
                la = arten[art]
                s.add(la, Lohnposition.Quelle.ZEITERFASSUNG, zh, zh * lohn * la.zuschlag_prozent / 100,
                      lohn * la.zuschlag_prozent / 100,
                      f"{_de(la.zuschlag_prozent)} % vom Stundenlohn" + (" (Pausen anteilig abgezogen)"
                                                                          if pauschal and faktor < 1 else ""))
        stunden_quelle = "Zeiterfassung (Anwesenheiten)" if zeit.get(ma_id) else ""

        # Monatsgehalt anteilig nach Kalendertagen; ohne Zeiterfassung vertragliche Stunden für die Prüfung
        gehalt_tage = defaultdict(int)
        vertrag_h, vertrag_soll = NULL, NULL
        tag = monat
        while tag <= bis:
            st = stand(tag)
            if st is not None and personal.beschaeftigt_am(st, tag) \
                    and st.entgeltart == Vertragsstand.Entgeltart.MONATSGEHALT:
                gehalt_tage[st.pk] += 1
                h_tag = (st.wochenstunden or NULL) * Decimal(13) / Decimal(3) / tage_im_monat
                vertrag_h += h_tag
                ml = satz_am(saetze, tag)
                if ml:
                    vertrag_soll += h_tag * ml.betrag
                    regel.add(ml)
            tag += timedelta(days=1)
        for st in staende:
            if st.pk in gehalt_tage:
                if st.monatsgehalt is None:
                    hinweise.append("Monatsgehalt im Vertragsstand nicht hinterlegt.")
                    continue
                anteil = Decimal(gehalt_tage[st.pk]) / tage_im_monat
                s.add(arten["GEHALT"], Lohnposition.Quelle.VERTRAG, anteil, st.monatsgehalt * anteil,
                      st.monatsgehalt, f"{gehalt_tage[st.pk]} von {tage_im_monat} Kalendertagen")
        if gehalt_tage and not zeit.get(ma_id):
            stunden_ist, soll = _geld(vertrag_h), vertrag_soll
            stunden_quelle = "Vertrag (Wochenstunden × 13/3, keine Zeiterfassung)"

        # Akkord
        akkord_h = NULL
        z = akkord.get(ma_id)
        if z and z["ist_akkord_min"]:
            akkord_h = _std(z["ist_akkord_min"])
            grund = stundensatz(stand(bis)) or NULL
            mehr = max(z["akkordverdienst"] - akkord_h * grund, NULL)
            lg = f", Leistungsgrad {_de(z['leistungsgrad'], 1)} %" if z["leistungsgrad"] is not None else ""
            s.add(arten["AKKORD"], Lohnposition.Quelle.AKKORD, akkord_h, mehr, None,
                  f"Vorgabe {_de(z['vorgabe_min'])} min, Akkordverdienst {_de(z['akkordverdienst'])} €{lg}")
            ml = satz_am(saetze, bis)
            je_h = _geld(z["akkordverdienst"] / akkord_h) if akkord_h else None
            if ml and je_h is not None and je_h < ml.betrag:
                hinweise.append(f"Akkord: Stundenverdienst {_de(je_h)} €/h liegt unter dem Mindestlohn "
                                f"{_de(ml.betrag)} €/h (Differenz {_de(_geld((ml.betrag - je_h) * akkord_h))} € für "
                                f"{_de(akkord_h)} Akkordstunden) – ausgeglichen nur über Grundlohn/Garantie.")
            if z["anwesend_min"] and z["ist_akkord_min"] + z["ist_zeit_min"] > z["anwesend_min"]:
                hinweise.append("Akkord: gestempelte Auftragszeit übersteigt die Anwesenheit.")
            if not zeit.get(ma_id):
                hinweise.append("Akkordzeiten ohne abgeschlossene Anwesenheit im Monat.")

        # Fehlzeiten
        for a in abw.get(ma_id, []):
            von, bis_a = max(a.von, monat), min(a.bis, bis)
            n = _arbeitstage_mo_fr(von, bis_a, feier)
            if n:
                s.add(arten[a.art], Lohnposition.Quelle.ABWESENHEIT, n, None, None,
                      f"{von:%d.%m.}–{bis_a:%d.%m.%Y}")

        # Manuelle Bewegungen (Prämien, Zulagen)
        for e in erfassungen.get(ma_id, []):
            if not e.lohnart.regel_freigegeben or not e.lohnart.aktiv:
                raise LohnFehler(f"Die Regel der Lohnart {e.lohnart.code} (manuelle Bewegung "
                                 f"{ma.personalnummer}) ist nicht fachlich freigegeben bzw. inaktiv.")
            s.add(e.lohnart, Lohnposition.Quelle.MANUELL, e.menge, e.betrag, None, e.bemerkung, einzeln=True)

        if offene.get(ma_id):
            hinweise.append(f"{offene[ma_id]} offene Anwesenheit(en) ohne „Gehen“ – nicht berücksichtigt.")

        positionen = list(s.positionen(kostenstelle))
        gesamt = sum((p["betrag"] for p in positionen if p["betrag"] is not None), NULL)
        anrechenbar = sum((p["betrag"] for p in positionen if p["betrag"] is not None and p["anrechenbar"]), NULL)
        soll = _geld(soll)
        differenz = _geld(anrechenbar - soll)
        effektiv = _geld(anrechenbar / stunden_ist) if stunden_ist else None
        if letzter is not None and letzter.beschaeftigungsart in Vertragsstand.OHNE_MINDESTLOHN:
            status = Personenergebnis.Status.AUSGENOMMEN
            hinweise.append(f"{letzter.get_beschaeftigungsart_display()}: Mindestlohn gilt ggf. nicht (§ 22 MiLoG).")
        elif stunden_ist and differenz < 0:
            status = Personenergebnis.Status.VERSTOSS
        elif hinweise:
            status = Personenergebnis.Status.HINWEIS
        else:
            status = Personenergebnis.Status.OK
        ergebnis[ma_id] = {
            "mitarbeiter": ma, "positionen": positionen,
            "ergebnis": {
                "beschaeftigungsart": letzter.get_beschaeftigungsart_display() if letzter else "",
                "entgeltart": letzter.get_entgeltart_display() if letzter else "Stundenlohn (Mitarbeiterstamm)",
                "stunden": _geld(stunden_ist), "stunden_quelle": stunden_quelle, "akkord_stunden": akkord_h,
                "entgelt_gesamt": _geld(gesamt), "entgelt_anrechenbar": _geld(anrechenbar),
                "mindestlohn_soll": soll,
                "mindestlohnsatz": ", ".join(f"{_de(r.betrag)} €/h ab {r.gueltig_ab:%d.%m.%Y}"
                                             for r in sorted(regel, key=lambda r: r.gueltig_ab))[:200],
                "stundenlohn_effektiv": effektiv, "differenz": differenz, "status": status,
                "hinweise": list(dict.fromkeys(hinweise))[:40], "tage": tage_json,
            }}
    return ergebnis


def periode_hinweise(periode):
    """Hinweise auf Periodenebene (nicht gespeichert)."""
    h = []
    if periode.bis >= timezone.localdate() and periode.bearbeitbar:
        h.append("Der Monat ist noch nicht abgeschlossen – die Ermittlung ist vorläufig.")
    entwurf = Mindestlohnsatz.objects.filter(status=Mindestlohnsatz.Status.ENTWURF,
                                             gueltig_ab__lte=periode.bis).first()
    if entwurf:
        h.append(f"Regelstand ab {entwurf.gueltig_ab:%d.%m.%Y} ist noch ein Entwurf und wird nicht verwendet.")
    spaet = [s for s in mindestlohn_saetze() if s.gueltig_ab <= periode.bis and s.freigegeben_am
             and timezone.localtime(s.freigegeben_am).date() > max(s.gueltig_ab, periode.monat)
             and s.gueltig_ab >= periode.monat]
    for s in spaet:
        h.append(f"Regelstand ab {s.gueltig_ab:%d.%m.%Y} wurde erst am "
                 f"{timezone.localtime(s.freigegeben_am):%d.%m.%Y} freigegeben (nach Beginn des Zeitraums).")
    return h


def periode_anlegen(monat, benutzer):
    monat = monatsanfang(monat)
    if monat > monatsanfang(timezone.localdate()):
        raise LohnFehler("Für zukünftige Monate kann keine Lohnperiode angelegt werden.")
    with transaction.atomic():
        if Lohnperiode.objects.filter(monat=monat).exists():
            raise LohnFehler(f"Für {monat:%m/%Y} besteht bereits eine Lohnperiode – Änderungen nach der Freigabe "
                             f"über eine Korrekturversion.")
        p = Lohnperiode.objects.create(nummer=naechste_nummer(NK_PERIODE, monat), monat=monat,
                                       erstellt_von=_benutzer(benutzer))
        protokollieren(Lohnprotokoll.Aktion.PERIODE_ANGELEGT, periode=p, objekt=p.nummer,
                       daten={"monat": f"{monat:%m/%Y}"}, benutzer=benutzer)
    return p


def _gesperrt(periode):
    """Lädt die Periode gesperrt neu und prüft, dass sie bearbeitbar ist."""
    p = Lohnperiode.objects.select_for_update().get(pk=periode.pk)
    if not p.bearbeitbar:
        raise LohnFehler("Freigegebene Lohnperioden sind unveränderlich – bitte eine Korrekturversion anlegen.")
    return p


def ermitteln(periode, benutzer):
    """Sammelt die Bewegungen und Prüfergebnisse neu (ersetzt eine frühere, noch nicht freigegebene Ermittlung)."""
    from apps.zeiterfassung.models import Zugriff
    from apps.zeiterfassung.services import zugriff_protokollieren

    with transaction.atomic():
        p = _gesperrt(periode)
        daten = berechnen(p.monat)
        p.positionen.all().delete()
        p.ergebnisse.all().delete()
        positionen, ergebnisse = [], []
        for ma_id, d in daten.items():
            for pos in d["positionen"]:
                positionen.append(Lohnposition(periode=p, mitarbeiter_id=ma_id,
                                               **{k: v for k, v in pos.items()}))
            ergebnisse.append(Personenergebnis(periode=p, mitarbeiter_id=ma_id, **d["ergebnis"]))
        Lohnposition.objects.bulk_create(positionen)
        Personenergebnis.objects.bulk_create(ergebnisse)
        p.status = Lohnperiode.Status.ERMITTELT
        p.ermittelt_am, p.ermittelt_von = timezone.now(), _benutzer(benutzer)
        p.geprueft_am = p.geprueft_von = None
        p.save()
        zugriff_protokollieren(benutzer, Zugriff.Bereich.AKKORD, Zugriff.Zweck.LOHN,
                               parameter={"lohnperiode": p.nummer, "monat": f"{p.monat:%m/%Y}"})
        zaehler = defaultdict(int)
        for e in ergebnisse:
            zaehler[e.status] += 1
        protokollieren(Lohnprotokoll.Aktion.ERMITTELT, periode=p, objekt=p.nummer,
                       daten={"personen": len(ergebnisse), "positionen": len(positionen), **zaehler},
                       benutzer=benutzer)
    periode.refresh_from_db()
    return periode


def vermerk_speichern(ergebnis, text, benutzer):
    with transaction.atomic():
        p = _gesperrt(ergebnis.periode)
        if p.status != Lohnperiode.Status.ERMITTELT:
            raise LohnFehler("Vermerke sind nur nach der Ermittlung und vor dem Abschluss der Prüfung möglich.")
        ergebnis.vermerk = (text or "").strip()[:500]
        ergebnis.save(update_fields=["vermerk"])
        protokollieren(Lohnprotokoll.Aktion.VERMERK, periode=p, objekt=ergebnis.mitarbeiter.personalnummer,
                       daten={"status": ergebnis.status}, grund=ergebnis.vermerk, benutzer=benutzer)
    return ergebnis


def pruefung_abschliessen(periode, benutzer):
    with transaction.atomic():
        p = _gesperrt(periode)
        if p.status != Lohnperiode.Status.ERMITTELT:
            raise LohnFehler("Die Prüfung kann nur für eine ermittelte Periode abgeschlossen werden.")
        offen = list(p.ergebnisse.filter(status=Personenergebnis.Status.VERSTOSS, vermerk="")
                     .values_list("mitarbeiter__personalnummer", flat=True))
        if offen:
            raise LohnFehler(f"Mindestlohnunterschreitung ohne Klärungsvermerk: {', '.join(offen)}.")
        p.status = Lohnperiode.Status.GEPRUEFT
        p.geprueft_am, p.geprueft_von = timezone.now(), _benutzer(benutzer)
        p.save()
        protokollieren(Lohnprotokoll.Aktion.GEPRUEFT, periode=p, objekt=p.nummer, benutzer=benutzer)
    periode.refresh_from_db()
    return periode


def freigeben(periode, benutzer):
    """Freigabe im Vier-Augen-Prinzip: Freigebende Person ≠ ermittelnde bzw. prüfende Person. Eine Korrekturversion
    ersetzt dabei ihre Vorversion (die unverändert erhalten bleibt)."""
    uid = getattr(benutzer, "pk", None)
    with transaction.atomic():
        p = _gesperrt(periode)
        if p.status != Lohnperiode.Status.GEPRUEFT:
            raise LohnFehler("Nur geprüfte Perioden können freigegeben werden.")
        if uid is None or uid in (p.ermittelt_von_id, p.geprueft_von_id):
            raise LohnFehler("Vier-Augen-Prinzip: Die Freigabe muss eine andere Person erteilen als die, die "
                             "ermittelt oder geprüft hat.")
        if p.vorgaenger_id:
            alt = Lohnperiode.objects.select_for_update().get(pk=p.vorgaenger_id)
            if alt.status != Lohnperiode.Status.FREIGEGEBEN:
                raise LohnFehler("Die Vorversion ist nicht mehr die wirksame freigegebene Periode.")
            alt.status, alt.ersetzt_am = Lohnperiode.Status.ERSETZT, timezone.now()
            alt.save(update_fields=["status", "ersetzt_am"])
            protokollieren(Lohnprotokoll.Aktion.ERSETZT, periode=alt, objekt=alt.nummer,
                           daten={"ersetzt_durch": p.nummer}, benutzer=benutzer)
        p.status = Lohnperiode.Status.FREIGEGEBEN
        p.freigegeben_am, p.freigegeben_von = timezone.now(), benutzer
        p.pruefsumme = pruefsumme_periode(p)
        p.save()
        protokollieren(Lohnprotokoll.Aktion.FREIGEGEBEN, periode=p, objekt=p.nummer,
                       daten={"version": p.version, "pruefsumme": p.pruefsumme}, benutzer=benutzer)
    periode.refresh_from_db()
    return periode


def korrektur_anlegen(periode, grund, benutzer):
    grund = (grund or "").strip()
    if not grund:
        raise LohnFehler("Bitte den Grund der Korrektur angeben.")
    with transaction.atomic():
        alt = Lohnperiode.objects.select_for_update().get(pk=periode.pk)
        if alt.status != Lohnperiode.Status.FREIGEGEBEN:
            raise LohnFehler("Korrekturen sind nur für die wirksame freigegebene Periode möglich.")
        if Lohnperiode.objects.filter(vorgaenger=alt).exists():
            raise LohnFehler("Für diese Periode besteht bereits eine Korrekturversion.")
        neu = Lohnperiode.objects.create(nummer=naechste_nummer(NK_PERIODE, alt.monat), monat=alt.monat,
                                         version=alt.version + 1, vorgaenger=alt, korrekturgrund=grund[:300],
                                         erstellt_von=_benutzer(benutzer))
        protokollieren(Lohnprotokoll.Aktion.KORREKTUR, periode=neu, objekt=neu.nummer,
                       daten={"korrigiert": alt.nummer, "version": neu.version}, grund=grund, benutzer=benutzer)
    return neu


def periode_loeschen(periode, benutzer):
    with transaction.atomic():
        p = _gesperrt(periode)
        protokollieren(Lohnprotokoll.Aktion.GELOESCHT, periode=None, objekt=p.nummer,
                       daten={"monat": f"{p.monat:%m/%Y}", "version": p.version, "status": p.status},
                       benutzer=benutzer)
        p.delete()


# ------------------------------------------------------------------ Vergleich (Korrektur, Quelldatenänderung)

def _schluessel(ma_id, kategorie, bezeichnung, quelle):
    return (ma_id, kategorie, bezeichnung, quelle)


def _karte_gespeichert(periode):
    karte = defaultdict(lambda: [NULL, NULL])
    for pos in periode.positionen.all():
        e = karte[_schluessel(pos.mitarbeiter_id, pos.kategorie, pos.lohnart_bezeichnung, pos.quelle)]
        e[0] += pos.menge
        e[1] += pos.betrag or NULL
    return karte


def _karte_berechnet(daten):
    karte = defaultdict(lambda: [NULL, NULL])
    for ma_id, d in daten.items():
        for pos in d["positionen"]:
            e = karte[_schluessel(ma_id, pos["kategorie"], pos["lohnart_bezeichnung"], pos["quelle"])]
            e[0] += pos["menge"]
            e[1] += pos["betrag"] or NULL
    return karte


def _differenzen(alt, neu):
    from apps.stammdaten.models import Mitarbeiter

    zeilen = []
    for k in set(alt) | set(neu):
        a, n = alt.get(k, [NULL, NULL]), neu.get(k, [NULL, NULL])
        if a[0] != n[0] or a[1] != n[1]:
            zeilen.append({"mitarbeiter_id": k[0], "kategorie": k[1], "lohnart": k[2], "quelle": k[3],
                           "menge_alt": a[0], "menge_neu": n[0], "menge_diff": n[0] - a[0],
                           "betrag_alt": a[1], "betrag_neu": n[1], "betrag_diff": n[1] - a[1]})
    ma = Mitarbeiter.objects.in_bulk({z["mitarbeiter_id"] for z in zeilen})
    for z in zeilen:
        z["mitarbeiter"] = ma.get(z["mitarbeiter_id"])
    zeilen.sort(key=lambda z: (z["mitarbeiter"].personalnummer if z["mitarbeiter"] else "", z["lohnart"]))
    return zeilen


def vergleich_vorversion(periode):
    """Differenzen einer Korrekturversion zu ihrer Vorversion (je Person und Lohnart)."""
    if not periode.vorgaenger_id:
        return []
    return _differenzen(_karte_gespeichert(periode.vorgaenger), _karte_gespeichert(periode))


def abweichungen(periode, benutzer=None):
    """Vergleicht eine ermittelte bzw. freigegebene Periode mit einer Neuberechnung aus den aktuellen Quelldaten –
    so werden rückwirkende Änderungen (Zeitkorrekturen, Abwesenheiten, Vertragsstände) sichtbar, ohne das
    freigegebene Ergebnis zu überschreiben."""
    zeilen = _differenzen(_karte_gespeichert(periode), _karte_berechnet(berechnen(periode.monat)))
    protokollieren(Lohnprotokoll.Aktion.ABWEICHUNG, periode=periode, objekt=periode.nummer,
                   daten={"abweichungen": len(zeilen)}, benutzer=benutzer)
    return zeilen


# ------------------------------------------------------------------ Übergabe (Export)

def uebergabe_daten(periode, profil):
    """(zu übergebende Zeilen, nicht übergebene Positionen) – Grundlage für Vorschau und Exportdatei."""
    zeilen, ohne = [], []
    for pos in periode.positionen.select_related("mitarbeiter").order_by("mitarbeiter__personalnummer",
                                                                         "lohnart_schluessel", "pk"):
        wert = pos.uebergabewert
        if not pos.lohnart_schluessel or wert in (None, NULL):
            ohne.append(pos)
            continue
        zeilen.append({"personalnummer": pos.mitarbeiter.personalnummer, "name": pos.mitarbeiter.name,
                       "schluessel": pos.lohnart_schluessel, "lohnart": pos.lohnart_bezeichnung,
                       "einheit": pos.einheit, "menge": pos.menge, "betrag": pos.betrag, "wert": wert,
                       "kostenstelle": pos.kostenstelle if profil.mit_kostenstelle else ""})
    return zeilen, ohne


def _zahl(wert, profil):
    text = f"{Decimal(wert):.2f}"
    return text.replace(".", ",") if profil.dezimalkomma else text


def exportinhalt(periode, profil, zeilen):
    """Erzeugt den Dateiinhalt (bytes) im Format des Profils."""
    trenner = profil.trennzeichen or ";"
    korrektur = "ja" if periode.version > 1 else "nein"
    if profil.format == Exportprofil.Format.LODAS:
        bs = {Lohnart.Einheit.STUNDEN: profil.bs_stunden, Lohnart.Einheit.TAGE: profil.bs_tage,
              Lohnart.Einheit.EURO: profil.bs_betrag}
        felder = ["abrechnung_zeitraum#bwd", "bs_nr#bwd", "bs_wert_butab#bwd", "la_eigene#bwd", "pnr#bwd"]
        if profil.mit_kostenstelle:
            felder.append("kostenstelle#bwd")
        z = ["[Allgemein]", "Ziel=LODAS", "Version_SST=1.0", f"BeraterNr={profil.beraternummer}",
             f"MandantenNr={profil.mandantennummer}", "Datumsformat=TT.MM.JJJJ", f"Feldtrennzeichen={trenner}",
             f"Zahlenkomma={',' if profil.dezimalkomma else '.'}", 'Stringbegrenzer="', "Kommentarzeichen=*",
             f"* PYRON ERP Lohnvorbereitung {periode.nummer} Monat {periode.monat:%m/%Y} Version {periode.version} "
             f"(Korrekturlieferung: {korrektur})",
             "* DATEV-LODAS-ähnliches Format, nicht zertifiziert - Aufbau mit dem Lohnbüro abstimmen.", "",
             "[Satzbeschreibung]", trenner.join(["10", "u_lod_bwd_buchung_standard"] + felder), "",
             "[Bewegungsdaten]"]
        for r in zeilen:
            werte = ["10", f"{periode.monat:%d.%m.%Y}", bs[r["einheit"]], _zahl(r["wert"], profil), r["schluessel"],
                     r["personalnummer"]]
            if profil.mit_kostenstelle:
                werte.append(r["kostenstelle"])
            z.append(trenner.join(werte))
        text = "\r\n".join(z) + "\r\n"
    else:
        puffer = io.StringIO()
        w = csv.writer(puffer, delimiter=trenner, lineterminator="\r\n")
        kopf = ["Periode", "Monat", "Version", "Korrektur", "Personalnummer", "Name", "Lohnartennummer", "Lohnart",
                "Einheit", "Menge", "Betrag"]
        if profil.mit_kostenstelle:
            kopf.append("Kostenstelle")
        w.writerow(kopf)
        for r in zeilen:
            werte = [periode.nummer, f"{periode.monat:%m/%Y}", periode.version, korrektur, r["personalnummer"],
                     r["name"], r["schluessel"], r["lohnart"], r["einheit"], _zahl(r["menge"], profil),
                     "" if r["betrag"] is None else _zahl(r["betrag"], profil)]
            if profil.mit_kostenstelle:
                werte.append(r["kostenstelle"])
            w.writerow(werte)
        text = puffer.getvalue()
    return text.encode(profil.kodierung, errors="replace")


def uebergabe_freigeben(periode, profil, benutzer, bestaetigt=False, bestaetigung=""):
    """Gibt die angezeigten Übergabedaten explizit frei und archiviert die Exportdatei unveränderlich (SHA-256)."""
    if not bestaetigt:
        raise LohnFehler("Bitte bestätigen, dass die angezeigten Übergabedaten geprüft wurden.")
    if not profil.aktiv:
        raise LohnFehler("Das Exportprofil ist nicht aktiv.")
    with transaction.atomic():
        p = Lohnperiode.objects.select_for_update().get(pk=periode.pk)
        if p.status != Lohnperiode.Status.FREIGEGEBEN:
            raise LohnFehler("Übergeben werden kann nur die wirksame freigegebene Periode.")
        if pruefsumme_periode(p) != p.pruefsumme:
            raise LohnFehler("Die Prüfsumme der Periode stimmt nicht – Übergabe gesperrt (erp_pruefen ausführen).")
        zeilen, ohne = uebergabe_daten(p, profil)
        if not zeilen:
            raise LohnFehler("Keine übergabefähigen Bewegungen (Lohnartennummern im Zielsystem fehlen?).")
        inhalt = exportinhalt(p, profil, zeilen)
        nummer = naechste_nummer(NK_UEBERGABE)
        endung = "txt" if profil.format == Exportprofil.Format.LODAS else "csv"
        dateiname = f"{nummer}_{p.monat:%Y-%m}_V{p.version}_{profil.format.lower()}.{endung}"
        u = Uebergabe(nummer=nummer, periode=p, profil=profil, format=profil.format,
                      profil_daten=_json({f: getattr(profil, f) for f in (
                          "bezeichnung", "empfaenger", "trennzeichen", "dezimalkomma", "kodierung", "beraternummer",
                          "mandantennummer", "bs_stunden", "bs_tage", "bs_betrag", "mit_kostenstelle")}),
                      dateiname=dateiname, sha256=hashlib.sha256(inhalt).hexdigest(), groesse=len(inhalt),
                      zeilen=len(zeilen), nicht_uebergeben=len(ohne),
                      bestaetigung=(bestaetigung or "Übergabedaten geprüft und zur Übermittlung freigegeben")[:300],
                      freigegeben_von=_benutzer(benutzer), freigegeben_von_name=_name(benutzer))
        u.datei.save(dateiname, ContentFile(inhalt), save=False)
        u.save()
        protokollieren(Lohnprotokoll.Aktion.UEBERGABE, periode=p, objekt=nummer,
                       daten={"profil": profil.bezeichnung, "format": profil.format, "zeilen": len(zeilen),
                              "nicht_uebergeben": len(ohne), "sha256": u.sha256}, benutzer=benutzer)
    return u


def download_protokollieren(u, benutzer):
    protokollieren(Lohnprotokoll.Aktion.DOWNLOAD, periode=u.periode, objekt=u.nummer,
                   daten={"sha256": u.sha256}, benutzer=benutzer)
