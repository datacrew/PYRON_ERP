"""AfA-Berechnung (rein rechnerisch, ohne Datenbankzugriff).

Grundsätze (Defaults, siehe README „Anlagen & Investitionsplanung"):
* Monatsgenau pro rata temporis (§ 7 Abs. 1 Satz 4 EStG): Der Anschaffungsmonat zählt voll, im Abgangsmonat
  wird ebenfalls noch abgeschrieben.
* Linear: Anschaffungskosten abzüglich Erinnerungswert gleichmäßig über die Nutzungsdauer in Monaten. Rundung
  kumuliert auf Cent, damit die Summe exakt aufgeht.
* Degressiv: Satz auf den Buchwert zu Jahresbeginn (im ersten Jahr zeitanteilig); Wechsel zur linearen AfA
  vom Restbuchwert über die Restnutzungsdauer, sobald diese mindestens gleich hoch ist (§ 7 Abs. 3 EStG).
  Höchstsätze nach Anschaffungsdatum (``degressiv_hoechstsatz``).
* GWG: Sofortabschreibung im Anschaffungsmonat (Grenze ERP_ANLAGEN_GWG_GRENZE, Standard 800 € netto).
* Sammelposten: je 1/5 in den Dezember-Läufen des Anschaffungsjahres und der vier Folgejahre (§ 6 Abs. 2a EStG,
  keine Zeitanteiligkeit, Abgang ohne Einfluss).
"""
import calendar
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings

CENT = Decimal("0.01")
NULL = Decimal("0.00")

# (von, bis, Faktor zum linearen Satz, Höchstsatz %) – § 7 Abs. 2 EStG in den jeweils geltenden Fassungen
DEGRESSIV_FENSTER = [
    (date(2009, 1, 1), date(2010, 12, 31), Decimal("2.5"), Decimal("25")),
    (date(2020, 1, 1), date(2022, 12, 31), Decimal("2.5"), Decimal("25")),
    (date(2024, 4, 1), date(2024, 12, 31), Decimal("2"), Decimal("20")),
    (date(2025, 7, 1), date(2027, 12, 31), Decimal("3"), Decimal("30")),
]


def q(wert):
    return Decimal(wert or 0).quantize(CENT, rounding=ROUND_HALF_UP)


def mi(d):
    """Monatsindex eines Datums (fortlaufend über Jahre)."""
    return d.year * 12 + d.month - 1


def jm(index):
    return index // 12, index % 12 + 1


def monatsende(jahr, monat):
    return date(jahr, monat, calendar.monthrange(jahr, monat)[1])


def monatsende_von(d):
    return monatsende(d.year, d.month)


@dataclass(frozen=True)
class Rate:
    jahr: int
    monat: int
    betrag: Decimal

    @property
    def index(self):
        return self.jahr * 12 + self.monat - 1

    @property
    def von(self):
        return date(self.jahr, self.monat, 1)

    @property
    def bis(self):
        return monatsende(self.jahr, self.monat)


def gwg_grenze():
    return Decimal(str(settings.ERP_ANLAGEN_GWG_GRENZE))


def erinnerungswert(ak):
    return min(Decimal(str(settings.ERP_ANLAGEN_ERINNERUNGSWERT)), q(ak))


def linearer_satz(nd_monate):
    return (Decimal(1200) / Decimal(nd_monate)).quantize(CENT) if nd_monate else NULL


def degressiv_hoechstsatz(datum, nd_monate):
    """Höchster zulässiger degressiver Satz in % für ein Anschaffungsdatum – ``None``, wenn die degressive AfA
    steuerlich nicht zulässig ist."""
    if not nd_monate:
        return None
    for von, bis, faktor, hoechst in DEGRESSIV_FENSTER:
        if von <= datum <= bis:
            return min(q(Decimal(1200) / nd_monate * faktor), hoechst)  # ungerundeter linearer Satz
    return None


def verteilen(betrag, anzahl):
    """Betrag auf n Monate verteilen – kumulative Rundung, Summe exakt."""
    betrag = q(betrag)
    if anzahl <= 0:
        return []
    raten, bisher = [], NULL
    for i in range(1, anzahl + 1):
        kumuliert = q(betrag * i / anzahl)
        raten.append(kumuliert - bisher)
        bisher = kumuliert
    return raten


def _raten(start_index, betraege):
    return [Rate(*jm(start_index + i), b) for i, b in enumerate(betraege) if b]


def plan(a):
    """Vollständiger AfA-Plan ab Systemstart (nach einer evtl. Übernahme) bis Ende der Nutzungsdauer bzw. Abgang.

    ``a`` braucht: anschaffungskosten, anschaffungsdatum, methode, nutzungsdauer_monate, degressiv_satz,
    uebernahme_bis, afa_uebernahme, abgangsdatum (optional).
    """
    ak = q(a.anschaffungskosten)
    start = mi(a.anschaffungsdatum)
    uebernahme_bis = getattr(a, "uebernahme_bis", None)
    begin = max(start, mi(uebernahme_bis) + 1) if uebernahme_bis else start
    bw = ak - q(getattr(a, "afa_uebernahme", 0) or 0) if uebernahme_bis else ak
    methode = a.methode
    raten = []
    if methode == "GWG":
        if begin == start:
            raten = [Rate(*jm(start), ak)]
    elif methode == "SAMMELPOSTEN":
        jahr0 = a.anschaffungsdatum.year
        raten = [Rate(jahr0 + i, 12, b) for i, b in enumerate(verteilen(ak, 5)) if (jahr0 + i) * 12 + 11 >= begin]
    elif methode in ("LINEAR", "DEGRESSIV"):
        endwert = erinnerungswert(ak)
        rest = (a.nutzungsdauer_monate or 0) - (begin - start)
        if bw - endwert <= 0:
            raten = []
        elif rest <= 0:  # Nutzungsdauer bei Übernahme bereits abgelaufen → Restbuchwert sofort
            raten = [Rate(*jm(begin), bw - endwert)]
        elif methode == "LINEAR":
            raten = _raten(begin, verteilen(bw - endwert, rest))
        else:
            raten = _degressiv(begin, bw, endwert, rest, Decimal(a.degressiv_satz or 0))
    abgang = getattr(a, "abgangsdatum", None)
    if abgang:
        raten = [r for r in raten if r.index <= mi(abgang)]
    return raten


def _degressiv(i, bw, endwert, rest, satz):
    raten, linear = [], satz <= 0
    while rest > 0 and bw - endwert > 0:
        im_jahr = min(12 - i % 12, rest)
        if not linear:
            degr = q(bw * satz / 100 * im_jahr / 12)
            lin = q((bw - endwert) * im_jahr / rest)
            linear = lin >= degr
        if linear:
            return raten + _raten(i, verteilen(bw - endwert, rest))
        betrag = min(degr, bw - endwert)
        raten += _raten(i, verteilen(betrag, im_jahr))
        bw -= betrag
        rest -= im_jahr
        i += im_jahr
    return raten


def faellig(a, bis_index):
    """Noch nicht gebuchte Raten bis einschließlich Monatsindex ``bis_index``."""
    ab = mi(a.afa_bis) if a.afa_bis else -1
    return [r for r in plan(a) if ab < r.index <= bis_index]


def jahreswerte(a):
    """AfA je Kalenderjahr laut Plan → {jahr: betrag}."""
    werte = {}
    for r in plan(a):
        werte[r.jahr] = werte.get(r.jahr, NULL) + r.betrag
    return werte


def plan_tabelle(a):
    """AfA-Plan je Jahr mit Buchwert zum Jahresende (für die Detailseite)."""
    bw = q(a.anschaffungskosten) - (q(a.afa_uebernahme) if a.uebernahme_bis else NULL)
    gebucht_bis = mi(a.afa_bis) if a.afa_bis else -1
    zeilen = {}
    for r in plan(a):
        z = zeilen.setdefault(r.jahr, {"jahr": r.jahr, "afa": NULL, "gebucht": NULL, "monate": 0})
        z["afa"] += r.betrag
        z["monate"] += 1
        if r.index <= gebucht_bis:
            z["gebucht"] += r.betrag
    for jahr in sorted(zeilen):
        bw -= zeilen[jahr]["afa"]
        zeilen[jahr]["buchwert_ende"] = bw
    return [zeilen[j] for j in sorted(zeilen)]


def pruefen(a):
    """Plausibilitätsprüfung der AfA-Parameter → Liste von (Feld, Meldung)."""
    from .models import Methode

    fehler = []
    ak = q(a.anschaffungskosten)
    m = a.methode
    if ak <= 0:
        fehler.append(("anschaffungskosten", "Die Anschaffungskosten müssen größer als 0 sein."))
    if m in (Methode.LINEAR, Methode.DEGRESSIV) and not (1 <= (a.nutzungsdauer_monate or 0) <= 1200):
        fehler.append(("nutzungsdauer_monate", "Bitte eine Nutzungsdauer zwischen 1 und 1200 Monaten angeben."))
    if m == Methode.GWG and ak > gwg_grenze():
        fehler.append(("methode", f"Sofortabschreibung als GWG nur bis {gwg_grenze():.2f} € netto zulässig."))
    if m == Methode.SAMMELPOSTEN:
        unten = Decimal(str(settings.ERP_ANLAGEN_SAMMELPOSTEN_UNTERGRENZE))
        oben = Decimal(str(settings.ERP_ANLAGEN_SAMMELPOSTEN_OBERGRENZE))
        if not (unten < ak <= oben):
            fehler.append(("methode", f"Sammelposten nur für Anschaffungskosten über {unten:.2f} € bis "
                                      f"{oben:.2f} € netto."))
    if m == Methode.DEGRESSIV and not fehler:
        hoechst = degressiv_hoechstsatz(a.anschaffungsdatum, a.nutzungsdauer_monate)
        satz = Decimal(a.degressiv_satz or 0)
        if hoechst is None and not settings.ERP_ANLAGEN_DEGRESSIV_FREI:
            fehler.append(("methode", f"Degressive AfA ist für Anschaffungen am {a.anschaffungsdatum:%d.%m.%Y} "
                                      "steuerlich nicht zulässig (ERP_ANLAGEN_DEGRESSIV_FREI)."))
        elif satz <= 0:
            fehler.append(("degressiv_satz", "Bitte einen degressiven Satz angeben."))
        elif hoechst is not None and satz > hoechst and not settings.ERP_ANLAGEN_DEGRESSIV_FREI:
            fehler.append(("degressiv_satz", f"Höchstens {hoechst:.2f} % zulässig (Faktor zum linearen Satz "
                                             "bzw. Höchstsatz nach § 7 Abs. 2 EStG)."))
    if a.uebernahme_bis:
        if a.uebernahme_bis < monatsende_von(a.anschaffungsdatum):
            fehler.append(("uebernahme_bis", "„AfA außerhalb gebucht bis“ darf nicht vor dem Anschaffungsmonat "
                                             "liegen."))
        if not (NULL <= q(a.afa_uebernahme) <= ak):
            fehler.append(("afa_uebernahme", "Die übernommene AfA muss zwischen 0 und den Anschaffungskosten "
                                             "liegen."))
    elif q(getattr(a, "afa_uebernahme", 0)):
        fehler.append(("uebernahme_bis", "Zur übernommenen AfA bitte den Monat angeben, bis zu dem sie gebucht ist."))
    return fehler
