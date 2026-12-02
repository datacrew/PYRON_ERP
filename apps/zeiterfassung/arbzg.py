"""Prüfregeln Arbeitszeitgesetz (ArbZG) auf Basis der Anwesenheiten (Kommen/Gehen) aus dem BDE-Terminal.

Grundsätze (Defaults, im README dokumentiert):
* Ein Arbeitstag ist das Datum des „Kommens" (Nachtschichten zählen zum Beginntag). Offene Anwesenheiten
  (noch kein „Gehen") werden nicht bewertet.
* Arbeitszeit = Summe der Anwesenheiten des Tages. Lücken zwischen zwei Anwesenheiten zählen als Ruhepause,
  wenn sie mindestens 15 Minuten dauern (§ 4 Satz 2 ArbZG); kürzere Lücken zählen weder als Pause noch als Arbeit.
* Feste Pausenregelung laut Betriebsvereinbarung: die gesetzliche Mindestpause wird abgezogen, Pausenregeln gelten
  als eingehalten.
* Regeln: über 8 h → Warnung (Ausgleich binnen 6 Monaten/24 Wochen nötig, § 3 Satz 2), über 10 h → Verstoß (§ 3),
  Ruhezeit unter 11 h zum vorherigen Arbeitstag → Verstoß (§ 5), Pause unter 30 min (> 6 h) bzw. 45 min (> 9 h)
  → Verstoß (§ 4), mehr als 6 h am Stück → Verstoß (§ 4 Satz 3), Arbeit an Sonn- und Feiertagen → Warnung
  (Ausnahme nach §§ 10, 13 prüfen, Ersatzruhetag § 11).
* Nicht abgedeckt: Ausgleichszeitraum-Durchschnitt, Jugendarbeitsschutz, Mutterschutz, tarifliche Abweichungen
  (§ 7) – siehe ROADMAP „Grenzen".
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from .models import Regel, Verstoss

PAUSE_MIN_ABSCHNITT = 15
W, V = Verstoss.Schwere.WARNUNG, Verstoss.Schwere.VERSTOSS
H = Decimal("0.01")


def pflichtpause_min(arbeit_min):
    """Gesetzliche Mindestpause in Minuten für eine Arbeitszeit (§ 4 ArbZG)."""
    if arbeit_min > 9 * 60:
        return 45
    if arbeit_min > 6 * 60:
        return 30
    return 0


def _std(minuten):
    return (Decimal(minuten) / 60).quantize(H)


@dataclass
class Arbeitstag:
    mitarbeiter_id: int
    datum: date
    bloecke: list = field(default_factory=list)  # [(kommen, gehen)] lokal, sortiert

    @property
    def beginn(self):
        return self.bloecke[0][0]

    @property
    def ende(self):
        return max(g for _, g in self.bloecke)

    @property
    def anwesend_min(self):
        return sum((g - k).total_seconds() for k, g in self.bloecke) / 60

    def pausen(self):
        """Lücken zwischen den Anwesenheiten (Minuten), sortiert nach Beginn."""
        luecken, bis = [], self.bloecke[0][1]
        for k, g in self.bloecke[1:]:
            if k > bis:
                luecken.append((bis, (k - bis).total_seconds() / 60))
            bis = max(bis, g)
        return luecken

    @property
    def pause_min(self):
        return sum(m for _, m in self.pausen() if m >= PAUSE_MIN_ABSCHNITT)

    def arbeit_min(self, pauschal=False):
        a = self.anwesend_min
        return max(a - pflichtpause_min(a), 0) if pauschal else a

    def laengster_block_min(self):
        """Längste Arbeitsphase ohne Pause von mindestens 15 Minuten."""
        laengste, start, bis = 0, self.bloecke[0][0], self.bloecke[0][1]
        for k, g in self.bloecke[1:]:
            if (k - bis).total_seconds() / 60 >= PAUSE_MIN_ABSCHNITT:
                laengste = max(laengste, (bis - start).total_seconds() / 60)
                start = k
            bis = max(bis, g)
        return max(laengste, (bis - start).total_seconds() / 60)


def arbeitstage(von, bis, mitarbeiter_ids=None):
    """{mitarbeiter_id: [Arbeitstag, …]} aus abgeschlossenen Anwesenheiten mit Kommen im Zeitraum (1 Query)."""
    from apps.produktion.models import Anwesenheit

    tz = timezone.get_current_timezone()
    anfang = timezone.make_aware(datetime.combine(von, datetime.min.time()), tz)
    ende = timezone.make_aware(datetime.combine(bis + timedelta(days=1), datetime.min.time()), tz)
    qs = Anwesenheit.objects.filter(kommen__gte=anfang, kommen__lt=ende, gehen__isnull=False)
    if mitarbeiter_ids is not None:
        qs = qs.filter(mitarbeiter_id__in=list(mitarbeiter_ids))
    tage = defaultdict(dict)
    for ma_id, kommen, gehen in qs.order_by("mitarbeiter_id", "kommen").values_list("mitarbeiter_id", "kommen", "gehen"):
        k, g = timezone.localtime(kommen, tz), timezone.localtime(gehen, tz)
        t = tage[ma_id].setdefault(k.date(), Arbeitstag(ma_id, k.date()))
        t.bloecke.append((k, g))
    return {ma: sorted(d.values(), key=lambda t: t.datum) for ma, d in tage.items()}


def feiertage(von, bis):
    """{datum: name} – Betriebskalender (Art Feiertag) ergänzt um die gesetzlichen Feiertage (ERP_FEIERTAGE_LAND)."""
    from apps.produktion.kalender import feiertage as gesetzlich
    from apps.produktion.models import Betriebskalender

    tage = {}
    for jahr in range(von.year, bis.year + 1):
        try:
            tage.update(gesetzlich(jahr, getattr(settings, "ERP_FEIERTAGE_LAND", "BY")))
        except ValueError:  # unbekanntes Bundesland → nur Betriebskalender
            pass
    tage.update(dict(Betriebskalender.objects.filter(datum__gte=von, datum__lte=bis,
                                                     art=Betriebskalender.Art.FEIERTAG)
                     .values_list("datum", "bezeichnung")))
    return {d: n for d, n in tage.items() if von <= d <= bis}


def befunde_tag(tag, vortag=None, pauschal=False, feiertag=None):
    """Befunde eines Arbeitstages → Liste von Dicts (regel, schwere, wert, grenzwert, text)."""
    erg = []
    arbeit = tag.arbeit_min(pauschal)

    def neu(regel, schwere, wert, grenze, text):
        erg.append({"regel": regel, "schwere": schwere, "wert": _std(wert), "grenzwert": _std(grenze), "text": text})

    if arbeit > 10 * 60:
        neu(Regel.TAG_10, V, arbeit, 600, f"Arbeitszeit {_std(arbeit)} h – mehr als 10 Stunden sind unzulässig.")
    elif arbeit > 8 * 60:
        neu(Regel.TAG_8, W, arbeit, 480, f"Arbeitszeit {_std(arbeit)} h – Ausgleich auf durchschnittlich 8 Stunden "
                                         f"innerhalb von 6 Monaten erforderlich.")
    if not pauschal:
        pflicht = pflichtpause_min(arbeit)
        if pflicht and tag.pause_min < pflicht:
            neu(Regel.PAUSE, V, tag.pause_min, pflicht,
                f"Ruhepause {int(tag.pause_min)} min bei {_std(arbeit)} h Arbeit – mindestens {pflicht} min "
                f"(Abschnitte ab 15 min) erforderlich.")
        block = tag.laengster_block_min()
        if block > 6 * 60:
            neu(Regel.BLOCK_6, V, block, 360, f"{_std(block)} h ohne Ruhepause – länger als 6 Stunden am Stück.")
    if vortag is not None:
        ruhe = (tag.beginn - vortag.ende).total_seconds() / 60
        if 0 <= ruhe < 11 * 60:
            neu(Regel.RUHEZEIT, V, ruhe, 660,
                f"Ruhezeit {_std(ruhe)} h seit {vortag.ende:%d.%m. %H:%M} – mindestens 11 Stunden erforderlich.")
    if tag.datum.weekday() == 6:
        neu(Regel.SONNTAG, W, arbeit, 0, "Arbeit an einem Sonntag – Ausnahme (§§ 10, 13 ArbZG) prüfen und "
                                         "Ersatzruhetag binnen 2 Wochen gewähren (§ 11).")
    if feiertag:
        neu(Regel.FEIERTAG, W, arbeit, 0, f"Arbeit am Feiertag „{feiertag}“ – Ausnahme prüfen und Ersatzruhetag "
                                          f"binnen 8 Wochen gewähren (§ 11).")
    return erg


def pruefen(von, bis, pauschal=False, mitarbeiter_ids=None):
    """Alle Befunde im Zeitraum → {(mitarbeiter_id, datum, regel): befund}. Der Vortag des Zeitraums wird für die
    Ruhezeitprüfung mitgelesen. Liefert zusätzlich die Anzahl geprüfter Arbeitstage."""
    tage = arbeitstage(von - timedelta(days=1), bis, mitarbeiter_ids)
    frei = feiertage(von, bis)
    erg, anzahl = {}, 0
    for ma_id, liste in tage.items():
        vortag = None
        for t in liste:
            if t.datum >= von:
                anzahl += 1
                davor = vortag if vortag and (t.datum - vortag.datum).days <= 1 else None
                for b in befunde_tag(t, davor, pauschal, frei.get(t.datum)):
                    erg[(ma_id, t.datum, b["regel"])] = b
            vortag = t
    return erg, anzahl


def hinweise_live(ma, jetzt=None, pauschal=False):
    """Hinweise am Terminal nach Kommen/Gehen: unterschrittene Ruhezeit und lange Tagesarbeitszeit (2 Queries)."""
    from apps.produktion.models import Anwesenheit

    jetzt = timezone.localtime(jetzt or timezone.now())
    hinweise = []
    letzte = list(Anwesenheit.objects.filter(mitarbeiter=ma, kommen__gte=jetzt - timedelta(days=2))
                  .order_by("kommen").values_list("kommen", "gehen"))
    heute = [(timezone.localtime(k), timezone.localtime(g) if g else jetzt) for k, g in letzte
             if timezone.localtime(k).date() == jetzt.date()]
    frueher = [timezone.localtime(g) for k, g in letzte if g and timezone.localtime(k).date() < jetzt.date()]
    if heute and frueher:
        ruhe = (heute[0][0] - max(frueher)).total_seconds() / 3600
        if 0 <= ruhe < 11:
            hinweise.append(f"Ruhezeit seit dem letzten Gehen nur {ruhe:.1f} h – gesetzlich mindestens 11 Stunden "
                            f"(§ 5 ArbZG).".replace(".", ",", 1))
    if heute:
        t = Arbeitstag(ma.pk, jetzt.date(), sorted(heute))
        arbeit = t.arbeit_min(pauschal) / 60
        if arbeit > 10:
            hinweise.append(f"Heute bereits {arbeit:.1f} h gearbeitet – mehr als 10 Stunden sind unzulässig "
                            f"(§ 3 ArbZG).".replace(".", ",", 1))
        elif arbeit > 9.5:
            hinweise.append(f"Heute bereits {arbeit:.1f} h gearbeitet – die Höchstgrenze von 10 Stunden ist bald "
                            f"erreicht.".replace(".", ",", 1))
    return hinweise
