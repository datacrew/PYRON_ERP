"""Fachlogik Energie & Medien (P6 D6): Verbrauch erfassen, auf Fertigungsaufträge aufteilen, stornieren, auswerten.

Mess- und Zuordnungsregeln (ohne Rückfrage festgelegt, dokumentiert in ``docs/Energieverbrauch.md``):

* **Einheit** kommt immer vom Medium und wird in jeder Erfassung mitgespeichert; Code und Einheit eines Mediums sind
  nach der ersten Erfassung fest (Trigger ``en_medium_schutz``).
* **Datenquelle** je Erfassung: Zählerablesung (Verbrauch = (neuer − alter Stand) × Faktor der Messstelle),
  mobiles Messgerät, Versorgerrechnung, Berechnung (Nennleistung × Laufzeit × Lastfaktor, nur kWh/MWh) oder
  Schätzung. Berechnung und Schätzung sind **immer** als Schätzung gekennzeichnet; jede Schätzung braucht eine
  Grundlage (Datenbank-Constraint). „Automatische Messung" ist für eine spätere Schnittstelle reserviert.
* **Zuordnung**: direkt am Bezugsobjekt (Auftrag, Arbeitsplatz und/oder Anlage) oder pauschal/per Schlüssel.
  Eine Erfassung an Arbeitsplatz/Anlage lässt sich auf Fertigungsaufträge **aufteilen** – nach Vorgabezeit
  (Rüstzeit + te × Gutmenge der Rückmeldungen im Zeitraum), nach Gutmenge oder manuell. Aufteilungen verweisen auf
  ihre Quelle, übernehmen deren Datenquelle und Schätzkennzeichen und zählen in Gesamtsummen nicht doppelt.
* **Zeitraum**: Eine Erfassung zählt in der Auswertung zu dem Zeitraum, in dem ihr Ende („bis") liegt (keine
  taggenaue Aufteilung).
* **Korrektur**: Erfassungen sind unveränderlich (Trigger ``en_erfassung_schutz``); Korrektur = Storno mit Grund
  und Neuerfassung. Das Storno einer Quelle storniert ihre Aufteilungen mit.
"""
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.core.nummernkreise import naechste_nummer
from apps.kennzahlen.formeln import quote, runden

from .models import NUMMERNKREIS, EnergieFehler, Erfassung, Medium, Messstelle, Protokoll

MODUL = "energie"
E = Erfassung
Q4 = Decimal("0.0001")
NULL = Decimal(0)
P = Protokoll.Aktion


def max_tage():
    return int(getattr(settings, "ERP_ENERGIE_MAX_TAGE", 366))


def max_aufteilung():
    return int(getattr(settings, "ERP_ENERGIE_MAX_AUFTEILUNG", 200))


def _wer(benutzer):
    return benutzer if getattr(benutzer, "is_authenticated", False) else None


def _k(text, laenge=500):
    text = str(text or "")
    return text if len(text) <= laenge else text[:laenge - 3] + "..."


def _zahl(wert):
    """Zahl für Texte im deutschen Format ohne überflüssige Nullen."""
    if wert is None:
        return "–"
    d = Decimal(wert).normalize()
    text = f"{d:f}"
    return text.replace(".", ",")


def protokollieren(aktion, benutzer=None, text="", erfassung=None, bezug=""):
    Protokoll.objects.create(aktion=aktion, benutzer=_wer(benutzer), text=_k(text), erfassung=erfassung,
                             bezug=_k(bezug or (erfassung.nummer if erfassung else ""), 60))


# ---------------------------------------------------------------------------------------------- Stammdaten

@transaction.atomic
def medium_speichern(medium, benutzer=None):
    neu = medium.pk is None
    if not neu:
        alt = Medium.objects.select_for_update().get(pk=medium.pk)
        if (alt.einheit != medium.einheit or alt.code != medium.code) and alt.erfassungen.exists():
            raise EnergieFehler("Code und Einheit eines Mediums lassen sich nach der ersten Erfassung nicht mehr "
                                "ändern – bei Bedarf ein neues Medium anlegen und das alte deaktivieren.")
    medium.code = medium.code.strip().upper()
    medium.save()
    preis = f", Preis {_zahl(medium.preis_je_einheit)} €/{medium.einheit}" if medium.preis_je_einheit is not None else ""
    protokollieren(P.MEDIUM, benutzer, f"{'Angelegt' if neu else 'Geändert'}: {medium.code} {medium.bezeichnung} "
                                       f"({medium.einheit}){preis}{'' if medium.aktiv else ', inaktiv'}",
                   bezug=medium.code)
    return medium


@transaction.atomic
def messstelle_speichern(messstelle, benutzer=None):
    neu = messstelle.pk is None
    if not neu:
        alt = Messstelle.objects.select_for_update().get(pk=messstelle.pk)
        if alt.erfassungen.exists() and (alt.medium_id != messstelle.medium_id or alt.faktor != messstelle.faktor):
            raise EnergieFehler("Medium und Umrechnungsfaktor einer Messstelle sind nach der ersten Ablesung fest "
                                "(Nachvollziehbarkeit) – für einen Zählertausch eine neue Messstelle anlegen.")
    messstelle.code = messstelle.code.strip().upper()
    messstelle.save()
    protokollieren(P.MESSSTELLE, benutzer,
                   f"{'Angelegt' if neu else 'Geändert'}: {messstelle.code} {messstelle.bezeichnung}, Medium "
                   f"{messstelle.medium.code}, Faktor {_zahl(messstelle.faktor)}"
                   f"{'' if messstelle.aktiv else ', inaktiv'}", bezug=messstelle.code)
    return messstelle


def letzte_ablesung(messstelle):
    """Jüngste gültige Zählerablesung einer Messstelle (Vorstand für die nächste Ablesung) oder ``None``."""
    return (Erfassung.objects.filter(messstelle=messstelle, status=E.Status.GUELTIG, stand_neu__isnull=False)
            .order_by("-bis", "-erfasst_am", "-pk").first())


# ---------------------------------------------------------------------------------------------- Erfassen

def _ueberschneidungen(erf):
    """Gültige Erfassungen gleichen Mediums für dasselbe Bezugsobjekt mit überlappendem Zeitraum (keine Aufteilungen)
    – Hinweis auf mögliche Doppelerfassung, keine Sperre (z. B. Haupt- und Unterzähler sind zulässig)."""
    bezug = Q()
    for feld in ("auftrag_id", "arbeitsplatz_id", "anlage_id"):
        wert = getattr(erf, feld)
        if wert:
            bezug |= Q(**{feld: wert})
    if not bezug:
        return Erfassung.objects.none()
    return (Erfassung.objects.filter(bezug, medium_id=erf.medium_id, status=E.Status.GUELTIG, quelle__isnull=True,
                                     von__lte=erf.bis, bis__gte=erf.von)
            .exclude(pk=erf.pk).order_by("-bis", "-pk"))


def ueberschneidungen(erf):
    return list(_ueberschneidungen(erf).only("pk", "nummer", "von", "bis", "menge", "einheit")[:10])


def _pruefen_basis(medium, von, bis, auftrag, arbeitsplatz, anlage):
    if medium is None:
        raise EnergieFehler("Bitte ein Medium wählen.")
    if not medium.aktiv:
        raise EnergieFehler(f"Medium {medium.code} ist inaktiv.")
    if not von or not bis:
        raise EnergieFehler("Bitte den Verbrauchszeitraum angeben.")
    if bis < von:
        raise EnergieFehler("Das Zeitraumende darf nicht vor dem Beginn liegen.")
    if (bis - von).days + 1 > max_tage():
        raise EnergieFehler(f"Der Verbrauchszeitraum darf höchstens {max_tage()} Tage umfassen.")
    if bis > timezone.localdate():
        raise EnergieFehler("Verbrauch kann nicht für die Zukunft erfasst werden.")
    if not (auftrag or arbeitsplatz or anlage):
        raise EnergieFehler("Bitte mindestens einen Bezug angeben: Fertigungsauftrag, Arbeitsplatz oder Anlage.")
    if auftrag is not None and auftrag.status in ("ENTWURF", "STORNIERT"):
        raise EnergieFehler(f"Fertigungsauftrag {auftrag.nummer} ist {auftrag.get_status_display()} – "
                            "Verbrauch nur für freigegebene, laufende oder abgeschlossene Aufträge.")


def berechnen_menge(medium, leistung_kw, laufzeit_h, lastfaktor):
    """Berechnung aus Nennleistung: kW × h × Lastfaktor/100 → kWh (bzw. MWh). Gibt (Menge, Grundlage) zurück."""
    if medium.einheit not in ("kWh", "MWh"):
        raise EnergieFehler(f"Die Berechnung aus Nennleistung ist nur für Medien in kWh oder MWh möglich "
                            f"({medium.code}: {medium.einheit}).")
    if not leistung_kw or leistung_kw <= 0 or not laufzeit_h or laufzeit_h <= 0:
        raise EnergieFehler("Für die Berechnung Nennleistung (kW) und Laufzeit (h) größer 0 angeben.")
    lastfaktor = Decimal(100) if lastfaktor in (None, "") else Decimal(lastfaktor)
    if lastfaktor <= 0 or lastfaktor > 100:
        raise EnergieFehler("Der Lastfaktor muss zwischen 0 und 100 % liegen.")
    kwh = Decimal(leistung_kw) * Decimal(laufzeit_h) * lastfaktor / Decimal(100)
    menge = kwh / Decimal(1000) if medium.einheit == "MWh" else kwh
    grundlage = (f"Berechnet: Nennleistung {_zahl(leistung_kw)} kW × Laufzeit {_zahl(laufzeit_h)} h × "
                 f"Lastfaktor {_zahl(lastfaktor)} %")
    return menge.quantize(Q4, ROUND_HALF_UP), grundlage, {"leistung_kw": str(leistung_kw),
                                                         "laufzeit_h": str(laufzeit_h),
                                                         "lastfaktor": str(lastfaktor)}


@transaction.atomic
def erfassen(benutzer=None, *, medium, datenquelle, bis, von=None, menge=None, auftrag=None, arbeitsplatz=None,
             anlage=None, messstelle=None, zuordnung=E.Zuordnung.DIREKT, geschaetzt=False, schaetzgrundlage="",
             stand_alt=None, stand_neu=None, leistung_kw=None, laufzeit_h=None, lastfaktor=None, bemerkung=""):
    """Legt eine Verbrauchserfassung an → (Erfassung, Hinweise). Wirft ``EnergieFehler`` mit deutscher Meldung."""
    if datenquelle not in E.Datenquelle.values:
        raise EnergieFehler("Unbekannte Datenquelle.")
    if datenquelle == E.Datenquelle.AUTOMATISCH:
        raise EnergieFehler("Automatische Messwerte sind für eine spätere Schnittstelle vorgesehen und können nicht "
                            "manuell erfasst werden.")
    if zuordnung not in (E.Zuordnung.DIREKT, E.Zuordnung.PAUSCHAL):
        raise EnergieFehler("Aufteilungen entstehen nur über „Auf Aufträge aufteilen“.")
    schaetzgrundlage = (schaetzgrundlage or "").strip()
    berechnung = {}
    hinweise = []

    if messstelle is not None:
        if not messstelle.aktiv:
            raise EnergieFehler(f"Messstelle {messstelle.code} ist inaktiv.")
        if medium is None:
            medium = messstelle.medium
        if messstelle.medium_id != medium.pk:
            raise EnergieFehler(f"Messstelle {messstelle.code} misst {messstelle.medium.bezeichnung}, nicht "
                                f"{medium.bezeichnung}.")
        if not (auftrag or arbeitsplatz or anlage):  # Bezug der Messstelle übernehmen
            arbeitsplatz, anlage = messstelle.arbeitsplatz, messstelle.anlage

    if datenquelle == E.Datenquelle.ZAEHLER:
        if messstelle is None:
            raise EnergieFehler("Für eine Zählerablesung bitte die Messstelle wählen.")
        if stand_neu is None:
            raise EnergieFehler("Bitte den neuen Zählerstand angeben.")
        Messstelle.objects.select_for_update().get(pk=messstelle.pk)  # parallele Ablesungen serialisieren
        vorher = letzte_ablesung(messstelle)
        if stand_alt is None:
            if vorher is None:
                raise EnergieFehler("Erste Ablesung dieser Messstelle: bitte auch den alten Zählerstand (Stand zu "
                                    "Beginn des Zeitraums) angeben.")
            stand_alt = vorher.stand_neu
        elif vorher is not None and stand_alt != vorher.stand_neu:
            hinweise.append(f"Alter Zählerstand {_zahl(stand_alt)} weicht von der letzten Ablesung "
                            f"{vorher.nummer} ({_zahl(vorher.stand_neu)}) ab – z. B. Zählertausch in der Bemerkung "
                            "begründen.")
        if von is None:
            von = (vorher.bis + timedelta(days=1)) if vorher is not None and vorher.bis < bis else bis
        if stand_neu <= stand_alt:
            raise EnergieFehler(f"Der neue Zählerstand ({_zahl(stand_neu)}) muss größer als der alte "
                                f"({_zahl(stand_alt)}) sein.")
        menge = ((stand_neu - stand_alt) * messstelle.faktor).quantize(Q4, ROUND_HALF_UP)
    else:
        stand_alt = stand_neu = None
        if datenquelle == E.Datenquelle.BERECHNUNG:
            if medium is None:
                raise EnergieFehler("Bitte ein Medium wählen.")
            menge, grundlage, berechnung = berechnen_menge(medium, leistung_kw, laufzeit_h, lastfaktor)
            schaetzgrundlage = f"{grundlage}. {schaetzgrundlage}".strip() if schaetzgrundlage else grundlage
        if von is None:
            von = bis
    if datenquelle in E.SCHAETZQUELLEN:
        geschaetzt = True
    if geschaetzt and not schaetzgrundlage:
        raise EnergieFehler("Bitte die Grundlage der Schätzung angeben (z. B. Vorjahreswert, Typenschild, "
                            "Vergleichsmaschine).")
    _pruefen_basis(medium, von, bis, auftrag, arbeitsplatz, anlage)
    if menge is None or Decimal(menge) <= 0:
        raise EnergieFehler("Der Verbrauch muss größer als 0 sein.")

    erf = Erfassung.objects.create(
        nummer=naechste_nummer(NUMMERNKREIS), medium=medium, menge=Decimal(menge).quantize(Q4, ROUND_HALF_UP),
        einheit=medium.einheit, von=von, bis=bis, auftrag=auftrag, arbeitsplatz=arbeitsplatz, anlage=anlage,
        messstelle=messstelle, datenquelle=datenquelle, zuordnung=zuordnung, geschaetzt=bool(geschaetzt),
        schaetzgrundlage=_k(schaetzgrundlage if geschaetzt else "", 300), stand_alt=stand_alt, stand_neu=stand_neu,
        berechnung=berechnung, bemerkung=_k(bemerkung, 300), erfasst_von=_wer(benutzer))
    doppelt = ueberschneidungen(erf)
    if doppelt:
        hinweise.append("Mögliche Doppelerfassung – überlappende Erfassungen gleichen Mediums für denselben Bezug: "
                        + ", ".join(d.nummer for d in doppelt) + ". Falls falsch, eine davon stornieren.")
    protokollieren(P.ERFASST, benutzer, f"{_zahl(erf.menge)} {erf.einheit} {medium.bezeichnung}, "
                                        f"{erf.von:%d.%m.%Y}–{erf.bis:%d.%m.%Y}, {erf.get_datenquelle_display()}"
                                        f"{', Schätzung' if erf.geschaetzt else ''}", erfassung=erf)
    veroeffentlichen("energie.erfasst", erfassung=erf.pk, nummer=erf.nummer, medium=medium.code,
                     menge=str(erf.menge), einheit=erf.einheit, geschaetzt=erf.geschaetzt)
    return erf, hinweise


# ---------------------------------------------------------------------------------------------- Aufteilen

def aufgeteilt(erf):
    """Summe der gültigen Aufteilungen einer Quellerfassung."""
    return erf.aufteilungen.filter(status=E.Status.GUELTIG).aggregate(s=Sum("menge"))["s"] or NULL


def aufteilbar(erf):
    """Grund, warum nicht aufteilbar, oder ``""``."""
    if erf.status != E.Status.GUELTIG:
        return "Nur gültige Erfassungen lassen sich aufteilen."
    if erf.quelle_id:
        return "Eine Aufteilung lässt sich nicht weiter aufteilen."
    if erf.auftrag_id:
        return "Die Erfassung ist bereits einem Fertigungsauftrag zugeordnet."
    if not (erf.arbeitsplatz_id or erf.anlage_id):
        return "Aufteilen ist nur für Erfassungen an Arbeitsplatz oder Anlage möglich."
    return ""


def aufteilungsvorschlag(erf):
    """Fertigungsaufträge mit Rückmeldungen am Arbeitsplatz der Erfassung im Verbrauchszeitraum – mit Gutmenge und
    Vorgabezeit (Rüstzeit je Arbeitsgang einmal + te × Gutmenge, in Stunden). Konstant zwei Abfragen; ohne
    Arbeitsplatz (nur Anlage) leer – dann manuell aufteilen."""
    from apps.produktion.models import Rueckmeldung
    from apps.produktion.services import _zeitraum

    if not erf.arbeitsplatz_id:
        return []
    anfang, ende = _zeitraum(erf.von, erf.bis)
    zeilen = (Rueckmeldung.objects.filter(arbeitsgang__arbeitsplatz_id=erf.arbeitsplatz_id, zeitpunkt__gte=anfang,
                                          zeitpunkt__lt=ende)
              .values("arbeitsgang_id", "arbeitsgang__auftrag_id", "arbeitsgang__auftrag__nummer",
                      "arbeitsgang__auftrag__artikel__artikelnummer", "arbeitsgang__ruestzeit_min",
                      "arbeitsgang__stueckzeit_min")
              .annotate(gut=Sum("gut_menge")).order_by("arbeitsgang__auftrag__nummer")[:max_aufteilung() * 5])
    je_auftrag = {}
    for z in zeilen:
        a = je_auftrag.setdefault(z["arbeitsgang__auftrag_id"], {
            "auftrag_id": z["arbeitsgang__auftrag_id"], "nummer": z["arbeitsgang__auftrag__nummer"],
            "artikel": z["arbeitsgang__auftrag__artikel__artikelnummer"], "gut": NULL, "minuten": NULL})
        gut = z["gut"] or NULL
        a["gut"] += gut
        a["minuten"] += (z["arbeitsgang__ruestzeit_min"] or NULL) + (z["arbeitsgang__stueckzeit_min"] or NULL) * gut
    vorschlag = []
    for a in list(je_auftrag.values())[:max_aufteilung()]:
        a["stunden"] = (a.pop("minuten") / Decimal(60)).quantize(Q4, ROUND_HALF_UP)
        vorschlag.append(a)
    return vorschlag


def _verteilen(gesamt, basen):
    """Verteilt ``gesamt`` proportional auf ``basen`` (Liste Decimal > 0), auf 4 Stellen; der Rundungsrest geht an den
    größten Anteil, damit die Summe exakt stimmt."""
    summe = sum(basen)
    anteile = [(gesamt * b / summe).quantize(Q4, ROUND_HALF_UP) for b in basen]
    rest = gesamt - sum(anteile)
    if rest:
        i = max(range(len(anteile)), key=lambda j: anteile[j])
        anteile[i] += rest
    return anteile


@transaction.atomic
def aufteilen(erf, methode, zeilen, benutzer=None):
    """Teilt eine Erfassung (Arbeitsplatz/Anlage) auf Fertigungsaufträge auf.

    ``zeilen`` = Liste (Fertigungsauftrag, Schlüsselwert). Bei ``LAUFZEIT``/``MENGE`` wird die **gesamte** Menge
    proportional zum Schlüsselwert verteilt (nur, solange noch nichts aufgeteilt ist); bei ``MANUELL`` ist der
    Schlüsselwert die Verbrauchsmenge selbst und die Summe darf den noch nicht aufgeteilten Rest nicht übersteigen.
    """
    from apps.produktion.models import Fertigungsauftrag

    erf = Erfassung.objects.select_for_update().select_related("medium").get(pk=erf.pk)
    grund = aufteilbar(erf)
    if grund:
        raise EnergieFehler(grund)
    if methode not in E.AUFTEILUNGEN:
        raise EnergieFehler("Bitte eine Aufteilungsmethode wählen.")
    zeilen = [(fa, Decimal(w)) for fa, w in zeilen if fa is not None and w not in (None, "") and Decimal(w) > 0]
    if not zeilen:
        raise EnergieFehler("Bitte mindestens einen Fertigungsauftrag mit Schlüsselwert größer 0 angeben.")
    if len(zeilen) > max_aufteilung():
        raise EnergieFehler(f"Höchstens {max_aufteilung()} Aufträge je Aufteilung.")
    ids = [fa.pk for fa, _ in zeilen]
    if len(set(ids)) != len(ids):
        raise EnergieFehler("Jeder Fertigungsauftrag darf in einer Aufteilung nur einmal vorkommen.")
    for fa, _ in zeilen:
        if fa.status in (Fertigungsauftrag.Status.ENTWURF, Fertigungsauftrag.Status.STORNIERT):
            raise EnergieFehler(f"Fertigungsauftrag {fa.nummer} ist {fa.get_status_display()}.")
    schon = aufgeteilt(erf)
    rest = erf.menge - schon
    basen = [w for _, w in zeilen]
    if methode == E.Zuordnung.MANUELL:
        mengen = [w.quantize(Q4, ROUND_HALF_UP) for w in basen]
        if sum(mengen) > rest:
            raise EnergieFehler(f"Die Summe der Mengen ({_zahl(sum(mengen))} {erf.einheit}) übersteigt den noch "
                                f"nicht aufgeteilten Rest ({_zahl(rest)} {erf.einheit}).")
    else:
        if schon:
            raise EnergieFehler("Ein Teil ist bereits aufgeteilt – Schlüsselaufteilungen verteilen immer die gesamte "
                                "Menge. Bisherige Aufteilungen stornieren oder den Rest manuell aufteilen.")
        mengen = _verteilen(erf.menge, basen)
    methode_text = E.Zuordnung(methode).label
    neu = []
    for (fa, basis), menge in zip(zeilen, mengen):
        if menge <= 0:
            continue
        neu.append(Erfassung.objects.create(
            nummer=naechste_nummer(NUMMERNKREIS), medium=erf.medium, menge=menge, einheit=erf.einheit, von=erf.von,
            bis=erf.bis, auftrag=fa, arbeitsplatz=erf.arbeitsplatz, anlage=erf.anlage, datenquelle=erf.datenquelle,
            zuordnung=methode, geschaetzt=erf.geschaetzt, schaetzgrundlage=erf.schaetzgrundlage, quelle=erf,
            basiswert=basis.quantize(Q4, ROUND_HALF_UP), bemerkung=_k(f"Aufteilung von {erf.nummer}", 300),
            erfasst_von=_wer(benutzer)))
    if not neu:
        raise EnergieFehler("Die Aufteilung ergibt keine Mengen größer 0.")
    protokollieren(P.AUFGETEILT, benutzer, f"{methode_text}: {_zahl(sum(e.menge for e in neu))} {erf.einheit} auf "
                                           f"{len(neu)} Aufträge (" + ", ".join(
                                               f"{e.auftrag.nummer} {_zahl(e.menge)}" for e in neu[:20]) + ")",
                   erfassung=erf)
    return neu


# ---------------------------------------------------------------------------------------------- Storno

@transaction.atomic
def stornieren(erf, grund, benutzer=None):
    """Storniert eine Erfassung (mit Grund) samt ihrer gültigen Aufteilungen → Anzahl stornierter Erfassungen."""
    grund = (grund or "").strip()
    if not grund:
        raise EnergieFehler("Bitte einen Stornogrund angeben.")
    erf = Erfassung.objects.select_for_update().get(pk=erf.pk)
    if erf.status != E.Status.GUELTIG:
        raise EnergieFehler(f"Erfassung {erf.nummer} ist bereits storniert.")
    jetzt = timezone.now()
    betroffen = [erf] + list(erf.aufteilungen.select_for_update().filter(status=E.Status.GUELTIG))
    for e in betroffen:
        e.status, e.storno_grund, e.storniert_am, e.storniert_von = (E.Status.STORNIERT, _k(grund, 300), jetzt,
                                                                    _wer(benutzer))
        e.save(update_fields=["status", "storno_grund", "storniert_am", "storniert_von"])
    mit = f" (mit {len(betroffen) - 1} Aufteilungen)" if len(betroffen) > 1 else ""
    protokollieren(P.STORNIERT, benutzer, f"Storno{mit}: {grund}", erfassung=erf)
    return len(betroffen)


# ---------------------------------------------------------------------------------------------- Auswertung

def auswertung(von, bis, medium=None):
    """Summen im Zeitraum (Erfassungen mit Ende „bis" in [von, bis], nur gültige) – konstant wenige Abfragen.

    * ``medien``: je Medium Gesamt (ohne Aufteilungen, damit nichts doppelt zählt), davon gemessen/geschätzt,
      Schätzanteil (%), Kosten zum Verrechnungspreis (Richtwert), aufgeteilt auf Aufträge
    * ``arbeitsplaetze``/``anlagen``: Verbrauch je Objekt und Medium (ohne Aufteilungen)
    * ``auftraege``: Verbrauch je Fertigungsauftrag und Medium (direkt + Aufteilungen) mit Verbrauch je Gutstück
    Die Sichten sind nicht addierbar: eine Erfassung mit Auftrag und Arbeitsplatz erscheint in beiden.
    """
    qs = Erfassung.objects.filter(status=E.Status.GUELTIG, bis__gte=von, bis__lte=bis)
    if medium is not None:
        qs = qs.filter(medium=medium)
    medien = {m.pk: m for m in Medium.objects.all()}
    geschaetzt = Sum("menge", filter=Q(geschaetzt=True))

    zeilen_medien = []
    roh = (qs.filter(quelle__isnull=True).values("medium_id")
           .annotate(gesamt=Sum("menge"), sum_geschaetzt=geschaetzt, anzahl=Count("pk"), stand=Max("erfasst_am")))
    aufgeteilt_je = dict(qs.filter(quelle__isnull=False).values("medium_id").annotate(s=Sum("menge"))
                         .values_list("medium_id", "s"))
    for r in roh:
        m = medien[r["medium_id"]]
        gesamt, gesch = r["gesamt"] or NULL, r["sum_geschaetzt"] or NULL
        zeilen_medien.append({
            "medium": m, "einheit": m.einheit, "gesamt": gesamt, "gemessen": gesamt - gesch, "geschaetzt": gesch,
            "schaetzanteil": runden(quote(gesch, gesamt), 1), "anzahl": r["anzahl"], "stand": r["stand"],
            "kosten": runden(gesamt * m.preis_je_einheit, 2) if m.preis_je_einheit is not None else None,
            "aufgeteilt": aufgeteilt_je.get(m.pk) or NULL})
    zeilen_medien.sort(key=lambda z: (z["medium"].reihenfolge, z["medium"].code))

    def _objekte(feld, *werte):
        daten = (qs.filter(quelle__isnull=True, **{f"{feld}__isnull": False})
                 .values(f"{feld}_id", *werte, "medium_id")
                 .annotate(summe=Sum("menge"), sum_geschaetzt=geschaetzt, anzahl=Count("pk"))
                 .order_by(*werte, "medium_id"))
        return [{**d, "medium": medien[d["medium_id"]], "menge": d["summe"] or NULL,
                 "geschaetzt": d["sum_geschaetzt"] or NULL} for d in daten]

    arbeitsplaetze = _objekte("arbeitsplatz", "arbeitsplatz__code", "arbeitsplatz__bezeichnung")
    anlagen = _objekte("anlage", "anlage__inventarnummer", "anlage__bezeichnung")
    auftraege = []
    daten = (qs.filter(auftrag__isnull=False)
             .values("auftrag_id", "auftrag__nummer", "auftrag__artikel__artikelnummer", "auftrag__gut_menge",
                     "medium_id")
             .annotate(summe=Sum("menge"), sum_geschaetzt=geschaetzt, anzahl=Count("pk"))
             .order_by("-summe")[:200])
    daten = list(daten)
    for d in daten:
        gut = d["auftrag__gut_menge"] or NULL
        menge = d["summe"] or NULL
        auftraege.append({**d, "medium": medien[d["medium_id"]], "menge": menge,
                          "geschaetzt": d["sum_geschaetzt"] or NULL,
                          "je_stueck": (menge / gut).quantize(Q4, ROUND_HALF_UP) if gut else None})
    auftraege.sort(key=lambda d: (d["auftrag__nummer"], d["medium"].reihenfolge))
    return {"medien": zeilen_medien, "arbeitsplaetze": arbeitsplaetze, "anlagen": anlagen, "auftraege": auftraege,
            "auftraege_begrenzt": len(daten) >= 200}

