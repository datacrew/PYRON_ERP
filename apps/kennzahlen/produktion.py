"""Produktionskennzahlen: Auftragsfortschritt, Ausschussquote, Termintreue, Durchlaufzeit.

Jede Funktion arbeitet mit einer festen, kleinen Zahl von Aggregat-Abfragen (unabhängig von der Datenmenge).
Personenbezogene Felder (``Rueckmeldung.mitarbeiter``, Stempelungen) werden nie gelesen.
"""
from decimal import Decimal

from django.db.models import (Avg, Case, Count, DecimalField, DurationField, ExpressionWrapper, F, Max, Min, Q, Sum,
                              When)
from django.db.models.functions import Least, TruncDate

from apps.produktion.models import FAArbeitsgang, Fertigmeldung, Fertigungsauftrag, Rueckmeldung
from apps.produktion.services import _zeitraum

from . import formeln
from .registry import BEZUG_STICHTAG, Roh, kennzahl

ALLE_FILTER = ("zeitraum", "arbeitsplatz", "artikel", "auftrag")
NULL = Decimal(0)
SEKUNDEN_TAG = Decimal(86400)


# ------------------------------------------------------------------ gemeinsame Abfragen

def rueckmeldungen(f):
    """Rückmeldungen im Zeitraum [von, Zeitraumende] mit Arbeitsplatz-/Artikel-/Auftragsfilter."""
    anfang, ende = _zeitraum(f.von, f.ende)
    qs = Rueckmeldung.objects.filter(zeitpunkt__gte=anfang, zeitpunkt__lt=ende)
    if f.arbeitsplatz:
        qs = qs.filter(arbeitsgang__arbeitsplatz_id=f.arbeitsplatz)
    if f.artikel:
        qs = qs.filter(arbeitsgang__auftrag__artikel_id=f.artikel)
    if f.auftrag:
        qs = qs.filter(arbeitsgang__auftrag_id=f.auftrag)
    return qs


def ausschuss_aggregat(qs):
    """Eine Abfrage: Summen Gut/Ausschuss/Nacharbeit, Anzahl Rückmeldungen mit Menge, jüngster Zeitpunkt."""
    return qs.aggregate(gut=Sum("gut_menge"), ausschuss=Sum("ausschuss_menge"), nacharbeit=Sum("nacharbeit_menge"),
                        anzahl=Count("pk", filter=Q(gut_menge__gt=0) | Q(ausschuss_menge__gt=0)),
                        stand=Max("zeitpunkt"))


def _auftraege(f, qs):
    if f.artikel:
        qs = qs.filter(artikel_id=f.artikel)
    if f.auftrag:
        qs = qs.filter(pk=f.auftrag)
    if f.arbeitsplatz:  # Unterabfrage statt Join: jeder Auftrag zählt genau einmal
        qs = qs.filter(pk__in=FAArbeitsgang.objects.filter(arbeitsplatz_id=f.arbeitsplatz).values("auftrag_id"))
    return qs


def abgeschlossene_auftraege(f):
    """Im Zeitraum abgeschlossene Fertigungsaufträge (``abgeschlossen_am``)."""
    anfang, ende = _zeitraum(f.von, f.ende)
    return _auftraege(f, Fertigungsauftrag.objects.filter(
        status=Fertigungsauftrag.Status.ABGESCHLOSSEN, abgeschlossen_am__gte=anfang, abgeschlossen_am__lt=ende))


# ------------------------------------------------------------------ Kennzahlen

@kennzahl(
    "auftragsfortschritt", "Auftragsfortschritt",
    beschreibung="Durchschnittlicher Mengenfortschritt der offenen Fertigungsaufträge (Momentaufnahme). Mit "
                 "Auftragsfilter: Fortschritt genau dieses Auftrags (auch wenn bereits abgeschlossen).",
    formel="Mittelwert über die Aufträge von min(Gutmenge ÷ Auftragsmenge × 100; 100) – dieselbe Formel wie der "
           "Fortschrittsbalken am Fertigungsauftrag; Aufträge mit Menge 0 zählen nicht",
    datenquelle="Fertigungsauftrag (Status freigegeben / in Arbeit / teilgefertigt; menge, gut_menge = fertig "
                "gemeldet), Datenstand aus Fertigmeldung.zeitpunkt bzw. Freigabe",
    einheit="%", filter=("arbeitsplatz", "artikel", "auftrag"), mindestdatenbasis=1, basis_einheit="Aufträge",
    aktualitaet="Live-Momentaufnahme des aktuellen Auftragsbestands; Zeitraum und Stichtag wirken nicht.",
    bezug=BEZUG_STICHTAG,
)
def auftragsfortschritt(f):
    if f.auftrag:
        qs = Fertigungsauftrag.objects.exclude(status__in=[Fertigungsauftrag.Status.ENTWURF,
                                                          Fertigungsauftrag.Status.STORNIERT])
    else:
        qs = Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI)
    qs = _auftraege(f, qs)
    anteil = ExpressionWrapper(Least(F("gut_menge"), F("menge")) * 100 / F("menge"),
                               output_field=DecimalField(max_digits=20, decimal_places=6))
    a = qs.aggregate(wert=Avg(Case(When(menge__gt=0, then=anteil), output_field=DecimalField())),
                     anzahl=Count("pk", filter=Q(menge__gt=0)),
                     abgeschlossen=Count("pk", filter=Q(gut_menge__gte=F("menge"), menge__gt=0)),
                     freigabe=Max("freigegeben_am"))
    gemeldet = Fertigmeldung.objects.filter(auftrag__in=qs).aggregate(stand=Max("zeitpunkt"))["stand"]
    stand = max((s for s in (gemeldet, a["freigabe"]) if s), default=None)
    wert = None if a["wert"] is None else min(Decimal(a["wert"]), formeln.HUNDERT)
    return Roh(wert=wert, basis=a["anzahl"], datenstand=stand,
               details={"auftraege": a["anzahl"], "mengenmaessig_fertig": a["abgeschlossen"]})


@kennzahl(
    "ausschussquote", "Ausschussquote",
    beschreibung="Anteil des Ausschusses an der rückgemeldeten Menge im Zeitraum. Nacharbeit zählt nicht als "
                 "Ausschuss.",
    formel="Summe Ausschuss ÷ (Summe Gutmenge + Summe Ausschuss) × 100",
    datenquelle="Rückmeldungen (Rueckmeldung.zeitpunkt im Zeitraum; gut_menge, ausschuss_menge) über alle "
                "Arbeitsgänge – wie Standardbericht „Ausschussquote“ und Management-Cockpit",
    einheit="%", filter=ALLE_FILTER, mindestdatenbasis=1, basis_einheit="Rückmeldungen mit Menge",
    aktualitaet="Live; veraltet, wenn die jüngste Rückmeldung mehr als 7 Tage vor dem Zeitraumende liegt.",
    veraltet_nach_tagen=7,
)
def ausschussquote(f):
    a = ausschuss_aggregat(rueckmeldungen(f))
    gut, ausschuss = a["gut"] or NULL, a["ausschuss"] or NULL
    return Roh(wert=formeln.ausschussquote(gut, ausschuss), basis=a["anzahl"], datenstand=a["stand"],
               details={"gut": gut, "ausschuss": ausschuss, "nacharbeit": a["nacharbeit"] or NULL})


@kennzahl(
    "termintreue", "Termintreue",
    beschreibung="Anteil der im Zeitraum abgeschlossenen Fertigungsaufträge, die spätestens am Endtermin "
                 "abgeschlossen wurden. Aufträge ohne Endtermin werden nicht bewertet.",
    formel="Anzahl Aufträge mit Abschlussdatum ≤ Endtermin ÷ Anzahl abgeschlossener Aufträge mit Endtermin × 100",
    datenquelle="Fertigungsauftrag (Status abgeschlossen; abgeschlossen_am im Zeitraum, termin = Endtermin)",
    einheit="%", filter=ALLE_FILTER, mindestdatenbasis=3, basis_einheit="abgeschlossene Aufträge mit Endtermin",
    aktualitaet="Live; veraltet, wenn der jüngste Abschluss mehr als 30 Tage vor dem Zeitraumende liegt.",
    veraltet_nach_tagen=30,
)
def termintreue(f):
    a = abgeschlossene_auftraege(f).annotate(abschluss=TruncDate("abgeschlossen_am")).aggregate(
        bewertet=Count("pk", filter=Q(termin__isnull=False)),
        puenktlich=Count("pk", filter=Q(termin__isnull=False, abschluss__lte=F("termin"))),
        ohne_termin=Count("pk", filter=Q(termin__isnull=True)), stand=Max("abgeschlossen_am"))
    hinweise = [f"{a['ohne_termin']} abgeschlossene Aufträge ohne Endtermin nicht bewertet."] if a["ohne_termin"] else []
    return Roh(wert=formeln.quote(a["puenktlich"], a["bewertet"]), basis=a["bewertet"], datenstand=a["stand"],
               details={"puenktlich": a["puenktlich"], "verspaetet": a["bewertet"] - a["puenktlich"],
                        "ohne_termin": a["ohne_termin"]}, hinweise=hinweise)


def _tage(dauer):
    """timedelta → Tage als Decimal (exakt bis auf Mikrosekunden, ohne Gleitkomma)."""
    sekunden = Decimal(dauer.days) * SEKUNDEN_TAG + Decimal(dauer.seconds) + Decimal(dauer.microseconds) / 1000000
    return sekunden / SEKUNDEN_TAG


@kennzahl(
    "durchlaufzeit", "Durchlaufzeit",
    beschreibung="Durchschnittliche Dauer von der Freigabe bis zum Abschluss der im Zeitraum abgeschlossenen "
                 "Fertigungsaufträge, in Kalendertagen.",
    formel="Mittelwert von (abgeschlossen_am − freigegeben_am) in Tagen",
    datenquelle="Fertigungsauftrag (Status abgeschlossen; freigegeben_am, abgeschlossen_am im Zeitraum)",
    einheit="Tage", filter=ALLE_FILTER, mindestdatenbasis=3, basis_einheit="abgeschlossene Aufträge mit Freigabe",
    aktualitaet="Live; veraltet, wenn der jüngste Abschluss mehr als 30 Tage vor dem Zeitraumende liegt.",
    veraltet_nach_tagen=30,
)
def durchlaufzeit(f):
    dauer = ExpressionWrapper(F("abgeschlossen_am") - F("freigegeben_am"), output_field=DurationField())
    mit_freigabe = Q(freigegeben_am__isnull=False)
    a = abgeschlossene_auftraege(f).aggregate(
        mittel=Avg(dauer, filter=mit_freigabe), minimum=Min(dauer, filter=mit_freigabe),
        maximum=Max(dauer, filter=mit_freigabe),
        anzahl=Count("pk", filter=mit_freigabe), stand=Max("abgeschlossen_am"))
    details = {}
    if a["mittel"] is not None:
        details = {"minimum_tage": formeln.runden(_tage(a["minimum"])),
                   "maximum_tage": formeln.runden(_tage(a["maximum"]))}
    return Roh(wert=None if a["mittel"] is None else _tage(a["mittel"]), basis=a["anzahl"], datenstand=a["stand"],
               details=details)

