"""Lieferantenbewertung (Scorecard) – Berechnung aus Wareneingängen und Abweichungen.

Bewertet wird je **Lieferposition** = Wareneingang × Bestellposition (Seriennummern-Teilpositionen werden
zusammengefasst). Kriterien und Defaults (Einstellungen ``ERP_LQ_*``):

* Termintreue  – Eingangsdatum im Fenster [Soll − ERP_LQ_TERMIN_FRUEH_TAGE, Soll + ERP_LQ_TERMIN_SPAET_TAGE];
                 Soll = Liefertermin der Bestellposition, sonst der Bestellung. Ohne Solltermin nicht bewertet.
* Mengentreue  – |Mengendifferenz| ≤ ERP_LQ_MENGE_TOLERANZ_PROZENT % der offenen Menge (Teillieferungen außerhalb
                 der Toleranz zählen als Mengenabweichung).
* Qualität     – keine QS-Sperre und keine Qualitäts-/Papier-/Verpackungsabweichung zur Lieferposition.
* Preistreue   – Lieferscheinpreis nicht über dem Bestellpreis.
* ppm          – fehlerhafte Menge (gesperrt bzw. laut Abweichung betroffen) / gelieferte Menge × 1.000.000.

Gesamtpunkte = gewichteter Mittelwert der vorhandenen Kriterien (ERP_LQ_GEWICHTE, normiert) − Abzug für
Abweichungen im Zeitraum (gering 0, mittel 2, kritisch 5 Punkte, höchstens 20). Klasse A ≥ ERP_LQ_KLASSE_A,
B ≥ ERP_LQ_KLASSE_B, sonst C; ohne Lieferungen „-".

Alle Lieferanten werden mit konstant vier Abfragen berechnet (unabhängig von der Datenmenge).
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.stammdaten.models import Geschaeftspartner
from apps.wareneingang.models import WEPosition

from .models import Abweichung, Lieferantenbewertung, Lieferantenstatus, QualitaetFehler, Qualitaetsprotokoll

ABZUG = {Abweichung.Schwere.GERING: 0, Abweichung.Schwere.MITTEL: 2, Abweichung.Schwere.KRITISCH: 5}
ABZUG_MAX = 20
KRITERIEN = ("termin", "menge", "qualitaet", "preis")


def gewichte():
    g = {k: max(float(settings.ERP_LQ_GEWICHTE.get(k, 0) or 0), 0.0) for k in KRITERIEN}
    return g if sum(g.values()) > 0 else {k: 25.0 for k in KRITERIEN}


def parameter():
    """Berechnungsgrundlage (wird beim Festschreiben im Snapshot gespeichert)."""
    return {"gewichte": gewichte(), "termin_frueh_tage": settings.ERP_LQ_TERMIN_FRUEH_TAGE,
            "termin_spaet_tage": settings.ERP_LQ_TERMIN_SPAET_TAGE,
            "menge_toleranz_prozent": settings.ERP_LQ_MENGE_TOLERANZ_PROZENT,
            "klasse_a": settings.ERP_LQ_KLASSE_A, "klasse_b": settings.ERP_LQ_KLASSE_B,
            "abzug": {k: v for k, v in ABZUG.items()}, "abzug_max": ABZUG_MAX}


def klasse_fuer(punkte, lieferungen):
    if not lieferungen or punkte is None:
        return Lieferantenbewertung.Klasse.KEINE
    if punkte >= settings.ERP_LQ_KLASSE_A:
        return Lieferantenbewertung.Klasse.A
    if punkte >= settings.ERP_LQ_KLASSE_B:
        return Lieferantenbewertung.Klasse.B
    return Lieferantenbewertung.Klasse.C


def _quote(gut, basis):
    if not basis:
        return None
    return (Decimal(gut) * 100 / Decimal(basis)).quantize(Decimal("0.1"), ROUND_HALF_UP)


@dataclass
class Kennzahlen:
    lieferant_id: int
    lieferant: str = ""
    lieferant_nummer: str = ""
    status: str = Lieferantenstatus.Status.FREIGEGEBEN
    verschaerft: bool = False
    lieferungen: int = 0
    termin_basis: int = 0
    termin_ok: int = 0
    menge_ok: int = 0
    qualitaet_ok: int = 0
    preis_ok: int = 0
    menge_geliefert: Decimal = Decimal(0)
    menge_fehlerhaft: Decimal = Decimal(0)
    verspaetet_tage: int = 0
    abweichungen: int = 0
    abweichungen_offen: int = 0
    abweichungen_schwere: dict = field(default_factory=lambda: {"GERING": 0, "MITTEL": 0, "KRITISCH": 0})

    @property
    def termintreue(self):
        return _quote(self.termin_ok, self.termin_basis)

    @property
    def mengentreue(self):
        return _quote(self.menge_ok, self.lieferungen)

    @property
    def qualitaet(self):
        return _quote(self.qualitaet_ok, self.lieferungen)

    @property
    def preistreue(self):
        return _quote(self.preis_ok, self.lieferungen)

    @property
    def ppm(self):
        if not self.menge_geliefert:
            return None
        return int((self.menge_fehlerhaft * 1_000_000 / self.menge_geliefert).quantize(Decimal(1), ROUND_HALF_UP))

    @property
    def abzug(self):
        roh = sum(ABZUG[s] * n for s, n in self.abweichungen_schwere.items())
        return Decimal(min(roh, ABZUG_MAX)).quantize(Decimal("0.1"))

    @property
    def punkte(self):
        if not self.lieferungen:
            return None
        g = gewichte()
        werte = {"termin": self.termintreue, "menge": self.mengentreue, "qualitaet": self.qualitaet,
                 "preis": self.preistreue}
        summe_g = sum(g[k] for k, v in werte.items() if v is not None and g[k] > 0)
        if not summe_g:
            return None
        roh = sum(Decimal(str(g[k])) * v for k, v in werte.items() if v is not None and g[k] > 0)
        wert = roh / Decimal(str(summe_g)) - self.abzug
        return max(wert, Decimal(0)).quantize(Decimal("0.1"), ROUND_HALF_UP)

    @property
    def klasse(self):
        return klasse_fuer(self.punkte, self.lieferungen)

    @property
    def klasse_farbe(self):
        return {"A": "success", "B": "warning", "C": "danger"}.get(self.klasse, "secondary")

    @property
    def status_farbe(self):
        return {"FREIGEGEBEN": "success", "BEDINGT": "warning", "GESPERRT": "danger"}[self.status]

    @property
    def status_anzeige(self):
        return dict(Lieferantenstatus.Status.choices)[self.status]

    def als_dict(self):
        return {"lieferant_id": self.lieferant_id, "lieferant": self.lieferant, "lieferant_nummer": self.lieferant_nummer,
                "status": self.status, "verschaerfte_pruefung": self.verschaerft, "lieferungen": self.lieferungen,
                "termintreue": self.termintreue, "mengentreue": self.mengentreue, "qualitaet": self.qualitaet,
                "preistreue": self.preistreue, "ppm": self.ppm, "abweichungen": self.abweichungen,
                "abweichungen_offen": self.abweichungen_offen, "abzug": self.abzug, "punkte": self.punkte,
                "klasse": self.klasse}


def _gruppen(von, bis, lieferant_ids=None):
    """Lieferpositionen (Wareneingang × Bestellposition) im Zeitraum – eine Abfrage."""
    qs = WEPosition.objects.filter(wareneingang__datum__gte=von, wareneingang__datum__lte=bis)
    if lieferant_ids is not None:
        qs = qs.filter(wareneingang__lieferant_id__in=lieferant_ids)
    gesperrt = Q(qs_status=WEPosition.QS.GESPERRT)
    return (qs.values("wareneingang__lieferant_id", "wareneingang_id", "bestellposition_id", "wareneingang__datum")
            .annotate(summe=Sum("menge"), diff=Sum("mengendifferenz"), offen=Max("offen_vorher"),
                      preisdiff=Max("preisdifferenz"), gesperrt=Count("pk", filter=gesperrt),
                      gesperrt_menge=Coalesce(Sum("menge", filter=gesperrt), Decimal(0)),
                      soll=Max(Coalesce("bestellposition__liefertermin", "bestellposition__bestellung__liefertermin")),
                      art_id=Max("artikel_id"))
            .order_by())


def _abweichungen(von, bis, lieferant_ids=None):
    """Nicht stornierte Abweichungen: im Zeitraum festgestellt ODER zu einem Wareneingang des Zeitraums."""
    qs = Abweichung.objects.exclude(status=Abweichung.Status.STORNIERT).filter(
        Q(erkannt_am__gte=von, erkannt_am__lte=bis)
        | Q(wareneingang__datum__gte=von, wareneingang__datum__lte=bis))
    if lieferant_ids is not None:
        qs = qs.filter(lieferant_id__in=lieferant_ids)
    return qs.values("lieferant_id", "art", "schwere", "status", "erkannt_am", "wareneingang_id",
                     "we_position__bestellposition_id", "artikel_id", "menge_betroffen").order_by()


def berechnen(von, bis, lieferant_ids=None, schluessel=None, nur_aktive=True):
    """Berechnet Kennzahlen je Lieferant (oder je ``schluessel(lieferant_id, datum)``, z. B. Monat).

    Liefert ein Dict ``{schlüssel: Kennzahlen}``. Mit ``nur_aktive`` nur Lieferanten mit Lieferungen oder
    Abweichungen, sonst alle Geschäftspartner mit Lieferantenkennzeichen.
    """
    if von > bis:
        raise QualitaetFehler("Der Zeitraum ist ungültig („von“ liegt nach „bis“).")
    schluessel = schluessel or (lambda lief, _datum: lief)
    frueh = timedelta(days=settings.ERP_LQ_TERMIN_FRUEH_TAGE)
    spaet = timedelta(days=settings.ERP_LQ_TERMIN_SPAET_TAGE)
    toleranz = Decimal(str(settings.ERP_LQ_MENGE_TOLERANZ_PROZENT)) / 100
    ergebnis = {}

    def kz(lief, datum):
        k = schluessel(lief, datum)
        if k not in ergebnis:
            ergebnis[k] = Kennzahlen(lieferant_id=lief)
        return ergebnis[k]

    gruppen = list(_gruppen(von, bis, lieferant_ids))
    abweichungen = list(_abweichungen(von, bis, lieferant_ids))

    # Qualitätsabweichungen den Lieferpositionen zuordnen (Position genau, sonst Wareneingang + ggf. Artikel)
    fehler_pos, fehler_we = defaultdict(Decimal), defaultdict(list)
    for a in abweichungen:
        if a["art"] not in Abweichung.QUALITAETS_ARTEN or not a["wareneingang_id"]:
            continue
        menge = a["menge_betroffen"] or Decimal(0)
        if a["we_position__bestellposition_id"]:
            fehler_pos[(a["wareneingang_id"], a["we_position__bestellposition_id"])] += menge
        else:
            fehler_we[a["wareneingang_id"]].append((a["artikel_id"], menge))

    for g in gruppen:
        k = kz(g["wareneingang__lieferant_id"], g["wareneingang__datum"])
        k.lieferungen += 1
        menge = g["summe"] or Decimal(0)
        k.menge_geliefert += menge
        if g["soll"]:
            k.termin_basis += 1
            if g["soll"] - frueh <= g["wareneingang__datum"] <= g["soll"] + spaet:
                k.termin_ok += 1
            elif g["wareneingang__datum"] > g["soll"]:
                k.verspaetet_tage += (g["wareneingang__datum"] - g["soll"]).days
        if abs(g["diff"] or 0) <= (g["offen"] or 0) * toleranz:
            k.menge_ok += 1
        if (g["preisdiff"] or 0) <= 0:
            k.preis_ok += 1
        betroffen = None
        if (g["wareneingang_id"], g["bestellposition_id"]) in fehler_pos:
            betroffen = fehler_pos[(g["wareneingang_id"], g["bestellposition_id"])]
        for artikel_id, m in fehler_we.get(g["wareneingang_id"], ()):
            if artikel_id in (None, g["art_id"]):
                betroffen = (betroffen or Decimal(0)) + (m if artikel_id else Decimal(0))
        if g["gesperrt"] or betroffen is not None:
            fehlerhaft = max(g["gesperrt_menge"], betroffen or Decimal(0))
            k.menge_fehlerhaft += min(fehlerhaft or menge, menge)  # ohne Mengenangabe: ganze Lieferposition
        else:
            k.qualitaet_ok += 1

    for a in abweichungen:
        if not (von <= a["erkannt_am"] <= bis):
            continue  # nur zur Fehlerzuordnung eines WE im Zeitraum herangezogen
        k = kz(a["lieferant_id"], a["erkannt_am"])
        k.abweichungen += 1
        k.abweichungen_schwere[a["schwere"]] += 1
        if a["status"] in Abweichung.OFFENE_STATI:
            k.abweichungen_offen += 1

    # Stammdaten und Qualitätsstatus ergänzen (zwei Abfragen)
    partner = Geschaeftspartner.objects.filter(ist_lieferant=True) if not nur_aktive else \
        Geschaeftspartner.objects.filter(pk__in={k.lieferant_id for k in ergebnis.values()})
    if lieferant_ids is not None:
        partner = partner.filter(pk__in=lieferant_ids)
    namen = {p["pk"]: p for p in partner.values("pk", "name", "nummer")}
    stati = {s["lieferant_id"]: s for s in Lieferantenstatus.objects.filter(lieferant_id__in=list(namen))
             .values("lieferant_id", "status", "verschaerfte_pruefung")}
    if not nur_aktive:
        for pk in namen:
            kz(pk, von)
    for k in ergebnis.values():
        p = namen.get(k.lieferant_id, {})
        k.lieferant, k.lieferant_nummer = p.get("name", ""), p.get("nummer", "")
        s = stati.get(k.lieferant_id)
        if s:
            k.status, k.verschaerft = s["status"], s["verschaerfte_pruefung"]
    return ergebnis


def scorecard(von, bis, *, klasse=None, lieferant_ids=None, nur_aktive=True):
    """Sortierte Liste der Kennzahlen je Lieferant (schlechteste Punkte zuerst, unbewertete zuletzt)."""
    zeilen = list(berechnen(von, bis, lieferant_ids, nur_aktive=nur_aktive).values())
    if klasse:
        zeilen = [z for z in zeilen if z.klasse == klasse]
    zeilen.sort(key=lambda z: (z.punkte is None, z.punkte if z.punkte is not None else 0, z.lieferant))
    return zeilen


def verlauf(lieferant, bis=None, monate=12):
    """Monatsverlauf eines Lieferanten (konstante Abfrageanzahl): Liste (Monatsbeginn, Kennzahlen|None)."""
    bis = bis or timezone.localdate()
    start = date(bis.year, bis.month, 1)
    for _ in range(monate - 1):
        start = date(start.year - (start.month == 1), (start.month - 2) % 12 + 1, 1)
    daten = berechnen(start, bis, [lieferant.pk], schluessel=lambda _l, d: date(d.year, d.month, 1))
    ergebnis, m = [], start
    while m <= bis:
        ergebnis.append((m, daten.get(m)))
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    return ergebnis


def standard_zeitraum(heute=None):
    """Default-Zeitraum der Scorecard: die letzten 12 Monate bis heute."""
    heute = heute or timezone.localdate()
    try:
        von = heute.replace(year=heute.year - 1) + timedelta(days=1)
    except ValueError:  # 29.02.
        von = heute.replace(year=heute.year - 1, day=28) + timedelta(days=1)
    return von, heute


def festschreiben(von, bis, *, benutzer=None, lieferant_ids=None, bemerkung=""):
    """Schreibt die Bewertung aller (bzw. der gewählten) Lieferanten mit Lieferungen im Zeitraum fest.

    Bereits festgeschriebene Kombinationen (Lieferant, Zeitraum) werden übersprungen. Bei Klasse C wird – sofern
    ERP_LQ_C_VERSCHAERFT aktiv ist – der Lieferant „bedingt freigegeben" und unter verschärfte Eingangsprüfung
    gestellt (gesperrte Lieferanten bleiben gesperrt). Rückgabe: (angelegt, übersprungen).
    """
    if bis > timezone.localdate():
        raise QualitaetFehler("Bewertungen können nur für abgeschlossene Zeiträume (bis heute) festgeschrieben werden.")
    benutzer = benutzer if getattr(benutzer, "pk", None) else None
    angelegt, uebersprungen = [], []
    params = parameter()
    zeilen = [z for z in scorecard(von, bis, lieferant_ids=lieferant_ids) if z.lieferungen]
    vorhanden = set(Lieferantenbewertung.objects.filter(von=von, bis=bis, lieferant_id__in=[z.lieferant_id for z in zeilen])
                    .values_list("lieferant_id", flat=True))
    with transaction.atomic():
        for z in zeilen:
            if z.lieferant_id in vorhanden:
                uebersprungen.append(z)
                continue
            try:
                with transaction.atomic():
                    b = Lieferantenbewertung.objects.create(
                        lieferant_id=z.lieferant_id, von=von, bis=bis, lieferungen=z.lieferungen,
                        termintreue=z.termintreue, mengentreue=z.mengentreue, qualitaet=z.qualitaet,
                        preistreue=z.preistreue, ppm=z.ppm, abweichungen=z.abweichungen, abzug=z.abzug,
                        punkte=z.punkte, klasse=z.klasse, bemerkung=bemerkung[:300], erstellt_von=benutzer,
                        details={**params, "termin_basis": z.termin_basis, "termin_ok": z.termin_ok,
                                 "menge_ok": z.menge_ok, "qualitaet_ok": z.qualitaet_ok, "preis_ok": z.preis_ok,
                                 "menge_geliefert": str(z.menge_geliefert),
                                 "menge_fehlerhaft": str(z.menge_fehlerhaft),
                                 "abweichungen_schwere": z.abweichungen_schwere})
            except IntegrityError:
                uebersprungen.append(z)
                continue
            Qualitaetsprotokoll.objects.create(
                lieferant_id=z.lieferant_id, benutzer=benutzer, aktion=Qualitaetsprotokoll.Aktion.BEWERTUNG,
                nachher={"bewertung": b.pk, "punkte": str(z.punkte), "klasse": z.klasse},
                text=f"Bewertung {von:%d.%m.%Y}–{bis:%d.%m.%Y} festgeschrieben: {z.punkte} Punkte, Klasse {z.klasse}")
            angelegt.append(b)
            if z.klasse == Lieferantenbewertung.Klasse.C and settings.ERP_LQ_C_VERSCHAERFT \
                    and z.status != Lieferantenstatus.Status.GESPERRT:
                from .services import lieferantenstatus_setzen
                lieferantenstatus_setzen(
                    Geschaeftspartner(pk=z.lieferant_id, name=z.lieferant), Lieferantenstatus.Status.BEDINGT,
                    verschaerfte_pruefung=True, benutzer=benutzer,
                    grund=f"Klasse C in der Bewertung {von:%d.%m.%Y}–{bis:%d.%m.%Y} ({z.punkte} Punkte)")
    return angelegt, uebersprungen
