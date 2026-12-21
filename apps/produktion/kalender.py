"""Betriebskalender und Kapazität je Arbeitsplatz und Tag (Kapazitätsplanung, Feature 8).

* Feiertage werden ohne Zusatzpaket berechnet (Osterformel nach Gauß/Spencer), Vorlage je Bundesland
  (``ERP_FEIERTAGE_LAND``, Standard Bayern) und als Einträge im Betriebskalender gespeichert – dort lassen sie sich
  ergänzen (Betriebsruhe, Sonderschichten) oder löschen (z. B. Mariä Himmelfahrt in evangelischen Gemeinden).
* Kapazität (Minuten) = Schichtstunden des Wochentags − Ausfallzeit, × Anzahl × Effizienz.
  Betriebskalender: Feiertag/Betriebsruhe → 0; zusätzlicher Arbeitstag → Stunden des Eintrags (Standard 8 h).
* ``Kalender`` lädt Schichtmodelle, Betriebskalender und Ausfallzeiten mit konstant wenigen Abfragen und rechnet
  danach nur noch im Speicher (Performance-Budget: unabhängig von der Datenmenge).
"""
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.stammdaten.models import Arbeitsplatz, Schichtmodell

from .models import Ausfallzeit, Betriebskalender

NULL = Decimal(0)
SECHZIG = Decimal(60)
HUNDERT = Decimal(100)

LAENDER = {
    "BW": "Baden-Württemberg", "BY": "Bayern", "BY-EV": "Bayern (evangelisch geprägte Gemeinde)",
    "BY-A": "Bayern (Stadt Augsburg)", "BE": "Berlin", "BB": "Brandenburg", "HB": "Bremen", "HH": "Hamburg",
    "HE": "Hessen", "MV": "Mecklenburg-Vorpommern", "NI": "Niedersachsen", "NW": "Nordrhein-Westfalen",
    "RP": "Rheinland-Pfalz", "SL": "Saarland", "SN": "Sachsen", "ST": "Sachsen-Anhalt", "SH": "Schleswig-Holstein",
    "TH": "Thüringen",
}
_BY = {"BY", "BY-EV", "BY-A"}


def ostersonntag(jahr):
    """Gregorianischer Ostersonntag (anonymer Gregorianischer Algorithmus / Meeus-Jones-Butcher)."""
    a, b, c = jahr % 19, jahr // 100, jahr % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    lz = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * lz) // 451
    monat, tag = divmod(h + lz - 7 * m + 114, 31)
    return date(jahr, monat, tag + 1)


def feiertage(jahr, land=None):
    """Gesetzliche Feiertage {datum: name} für das Bundesland (Standard: ``ERP_FEIERTAGE_LAND``)."""
    land = (land or getattr(settings, "ERP_FEIERTAGE_LAND", "BY") or "BY").upper()
    if land not in LAENDER:
        raise ValueError(f"Unbekanntes Bundesland „{land}“ (erlaubt: {', '.join(LAENDER)}).")
    o = ostersonntag(jahr)
    t = {date(jahr, 1, 1): "Neujahr", o - timedelta(days=2): "Karfreitag", o + timedelta(days=1): "Ostermontag",
         date(jahr, 5, 1): "Tag der Arbeit", o + timedelta(days=39): "Christi Himmelfahrt",
         o + timedelta(days=50): "Pfingstmontag", date(jahr, 10, 3): "Tag der Deutschen Einheit",
         date(jahr, 12, 25): "1. Weihnachtstag", date(jahr, 12, 26): "2. Weihnachtstag"}
    if land in _BY | {"BW", "ST"}:
        t[date(jahr, 1, 6)] = "Heilige Drei Könige"
    if (land == "BE" and jahr >= 2019) or (land == "MV" and jahr >= 2023):
        t[date(jahr, 3, 8)] = "Internationaler Frauentag"
    if land in _BY | {"BW", "HE", "NW", "RP", "SL"}:
        t[o + timedelta(days=60)] = "Fronleichnam"
    if land == "BY-A":
        t[date(jahr, 8, 8)] = "Augsburger Hohes Friedensfest"
    if land in {"BY", "BY-A", "SL"}:
        t[date(jahr, 8, 15)] = "Mariä Himmelfahrt"
    if land == "TH" and jahr >= 2019:
        t[date(jahr, 9, 20)] = "Weltkindertag"
    if land in {"BB", "MV", "SN", "ST", "TH"} or (land in {"HB", "HH", "NI", "SH"} and jahr >= 2018):
        t[date(jahr, 10, 31)] = "Reformationstag"
    if land in _BY | {"BW", "NW", "RP", "SL"}:
        t[date(jahr, 11, 1)] = "Allerheiligen"
    if land == "SN":
        buss = date(jahr, 11, 22)
        while buss.weekday() != 2:
            buss -= timedelta(days=1)
        t[buss] = "Buß- und Bettag"
    return dict(sorted(t.items()))


@transaction.atomic
def feiertage_uebernehmen(jahr, land=None):
    """Legt die Feiertage des Jahres im Betriebskalender an (vorhandene Tage bleiben unverändert) → Anzahl neu."""
    vorhanden = set(Betriebskalender.objects.filter(datum__year=jahr).values_list("datum", flat=True))
    neu = [Betriebskalender(datum=d, art=Betriebskalender.Art.FEIERTAG, bezeichnung=n)
           for d, n in feiertage(jahr, land).items() if d not in vorhanden]
    Betriebskalender.objects.bulk_create(neu)
    return len(neu)


def standard_schichtmodell():
    sm = Schichtmodell.objects.filter(standard=True).first()
    if sm is None:  # Fallback ohne Datenbankeintrag: bisherige Pauschale Mo–Fr
        std = Decimal(str(getattr(settings, "ERP_KAPAZITAET_STUNDEN_TAG", 8)))
        sm = Schichtmodell(code="STANDARD", bezeichnung="Standard", mo=std, di=std, mi=std, do=std, fr=std, sa=0, so=0)
    return sm


class Kalender:
    """Kapazitäten im Speicher. ``ap=None`` steht für „ohne Arbeitsplatz“ (Standardschicht, unbegrenzt)."""

    FENSTER_TAGE = 400

    def __init__(self, arbeitsplaetze=None):
        self.standard = standard_schichtmodell()
        if arbeitsplaetze is None:
            arbeitsplaetze = Arbeitsplatz.objects.select_related("schichtmodell")
        self.arbeitsplaetze = {ap.pk: ap for ap in arbeitsplaetze}
        self._von = self._bis = None
        self._kalender, self._ausfall = {}, {}
        self._cache = {}

    def arbeitsplatz(self, ap_id):
        if ap_id is None:
            return None
        ap = self.arbeitsplaetze.get(ap_id)
        if ap is None:
            ap = Arbeitsplatz.objects.select_related("schichtmodell").get(pk=ap_id)
            self.arbeitsplaetze[ap_id] = ap
        return ap

    def _laden(self, tag):
        if self._von is not None and self._von <= tag <= self._bis:
            return
        von, bis = tag - timedelta(days=self.FENSTER_TAGE), tag + timedelta(days=self.FENSTER_TAGE)
        if self._von is not None:
            von, bis = min(von, self._von), max(bis, self._bis)
        self._von, self._bis = von, bis
        self._kalender = {e.datum: e for e in Betriebskalender.objects.filter(datum__range=(von, bis))}
        self._ausfall = {}
        for a in Ausfallzeit.objects.filter(von__lte=bis, bis__gte=von):
            self._ausfall.setdefault(a.arbeitsplatz_id, []).append(a)
        self._cache = {}

    def eintrag(self, tag):
        self._laden(tag)
        return self._kalender.get(tag)

    def schicht(self, ap, tag):
        """(Wanduhr-Beginn, verfügbare Stunden nach Kalender und Ausfall) für einen Arbeitsplatz."""
        schluessel = (ap.pk if ap else None, tag)
        if schluessel in self._cache:
            return self._cache[schluessel]
        self._laden(tag)
        sm = (ap.schichtmodell if ap and ap.schichtmodell_id else None) or self.standard
        stunden = sm.stunden(tag.weekday())
        e = self._kalender.get(tag)
        if e is not None:
            if e.art == Betriebskalender.Art.ARBEITSTAG:
                stunden = e.stunden if e.stunden is not None else (stunden or Decimal(8))
            else:
                stunden = NULL
        if ap is not None and stunden > 0:
            for a in self._ausfall.get(ap.pk, ()):
                if a.von <= tag <= a.bis:
                    stunden = NULL if a.stunden_je_tag is None else max(stunden - a.stunden_je_tag, NULL)
        beginn = timezone.make_aware(datetime.combine(tag, sm.beginn), timezone.get_current_timezone())
        self._cache[schluessel] = (beginn, Decimal(stunden))
        return self._cache[schluessel]

    def ausfaelle(self, ap, tag):
        """Ausfallzeiten eines Arbeitsplatzes an einem Tag (aus dem bereits geladenen Fenster, ohne Abfrage)."""
        if ap is None:
            return []
        self._laden(tag)
        return [a for a in self._ausfall.get(ap.pk, ()) if a.von <= tag <= a.bis]

    def minuten(self, ap, tag):
        """Effektive Kapazität in Minuten (Schichtzeit × Anzahl × Effizienz)."""
        _, stunden = self.schicht(ap, tag)
        if ap is None:
            return stunden * SECHZIG
        return stunden * SECHZIG * ap.anzahl * ap.effizienz / HUNDERT

    def uhrzeit(self, ap, tag, anteil):
        """Wanduhrzeit an einem Tag: Schichtbeginn + Anteil (0…1) der Schichtdauer."""
        beginn, stunden = self.schicht(ap, tag)
        anteil = min(max(Decimal(anteil), NULL), Decimal(1))
        return beginn + timedelta(minutes=float(stunden * SECHZIG * anteil))

    def anteil(self, ap, zeitpunkt):
        """Umkehrung von ``uhrzeit``: (Tag, Anteil der Schicht) für einen Zeitpunkt."""
        lokal = timezone.localtime(zeitpunkt)
        tag = lokal.date()
        beginn, stunden = self.schicht(ap, tag)
        if stunden <= 0:
            return tag, NULL
        vergangen = Decimal((lokal - beginn).total_seconds()) / SECHZIG / (stunden * SECHZIG)
        return tag, min(max(vergangen, NULL), Decimal(1))

    def summe(self, ap, von, bis):
        return sum((self.minuten(ap, von + timedelta(days=i)) for i in range((bis - von).days + 1)), NULL)
