"""Verbrauchsprognose je Artikel (Feature 12).

Datengrundlage ist der monatliche Verbrauch aus den unveränderlichen Lagerbewegungen: Abgänge aus Lieferscheinen
(Verkauf) und Materialentnahmen der Produktion, abzüglich Lieferschein-Stornos. Der laufende Monat ist unvollständig
und wird nicht ausgewertet.

Verfahren (bewusst einfach und nachvollziehbar):

* **Gleitender Durchschnitt (GD):** Prognose = Mittelwert der letzten *n* Monate.
* **Exponentielle Glättung (ES):** Glättungswert s_t = α·x_t + (1−α)·s_{t−1}; Prognose = letzter Glättungswert.
* **Saison (SAISON):** wie ES auf saisonbereinigten Werten; Saisonfaktor je Kalendermonat = Ø des Monats / Ø
  gesamt. Benötigt mindestens 24 Monate Historie mit Verbrauch.
* **Automatik (AUTO):** wählt das Verfahren mit der kleinsten Prognosegüte (MAPE).

Prognosegüte: MAPE = Ø |Ist − Prognose| / Ist × 100 über die Ex-post-Prognosen der letzten 12 Monate (nur Monate
mit Verbrauch > 0). Jede Ex-post-Prognose nutzt nur Werte vor dem jeweiligen Monat (Ausnahme: Saisonfaktoren werden
aus der gesamten Historie bestimmt).
"""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db.models import Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from .models import Prognoseeinstellung

M = Prognoseeinstellung.Methode
VERBRAUCH_QUELLEN = ("lieferschein", "produktion")
STORNO_QUELLEN = ("lieferschein_storno",)
STANDARD_PERIODEN, STANDARD_ALPHA = 3, 0.3
MAPE_FENSTER = 12
SAISON_MIN_MONATE = 24
TAGE_JE_MONAT = 365 / 12
REIHENFOLGE = (M.GD, M.ES, M.SAISON)  # bei gleicher Güte gewinnt das einfachere Verfahren


# ---------------------------------------------------------------- Zeitachse und Historie

def _monat_plus(d, n):
    m = d.year * 12 + d.month - 1 + n
    return date(m // 12, m % 12 + 1, 1)


def monate(stichtag=None, anzahl=None):
    """Erste Tage der letzten ``anzahl`` vollständigen Monate vor dem Stichtag (älteste zuerst)."""
    stichtag = stichtag or timezone.localdate()
    anzahl = anzahl or settings.ERP_FORECAST_HISTORIE_MONATE
    aktuell = stichtag.replace(day=1)
    return [_monat_plus(aktuell, -i) for i in range(anzahl, 0, -1)]


def verbrauch(artikel_ids, achse):
    """Monatsverbrauch {artikel_id: [Menge je Monat der Achse]} – zwei Abfragen unabhängig von der Artikelzahl."""
    from apps.lager.models import Lagerbewegung

    index = {m: i for i, m in enumerate(achse)}
    reihen = {a: [0.0] * len(achse) for a in artikel_ids}
    if not achse or not reihen:
        return reihen
    basis = Lagerbewegung.objects.filter(artikel_id__in=list(reihen), buchungsdatum__gte=achse[0],
                                         buchungsdatum__lt=_monat_plus(achse[-1], 1))
    for qs, vorzeichen in (
            (basis.filter(art=Lagerbewegung.Art.ABGANG, quelle__in=VERBRAUCH_QUELLEN), 1),
            (basis.filter(art=Lagerbewegung.Art.ZUGANG, quelle__in=STORNO_QUELLEN), -1)):
        for z in (qs.annotate(monat=TruncMonth("buchungsdatum")).values("artikel_id", "monat")
                  .annotate(s=Sum("menge")).order_by()):
            monat = z["monat"].date() if hasattr(z["monat"], "date") else z["monat"]
            i = index.get(monat)
            if i is not None:
                reihen[z["artikel_id"]][i] += vorzeichen * float(z["s"] or 0)
    return {a: [max(w, 0.0) for w in r] for a, r in reihen.items()}


# ---------------------------------------------------------------- Verfahren (reine Funktionen)

def _mittel(werte):
    return sum(werte) / len(werte) if werte else 0.0


def gleitender_durchschnitt(reihe, perioden=STANDARD_PERIODEN):
    """Liefert (Ex-post-Prognosen je Monat oder None, nächster Prognosewert)."""
    n = max(int(perioden), 1)
    ex_post = [_mittel(reihe[t - n:t]) if t >= n else None for t in range(len(reihe))]
    return ex_post, _mittel(reihe[-n:])


def exponentielle_glaettung(reihe, alpha=STANDARD_ALPHA):
    """Liefert (Ex-post-Prognosen, letzter Glättungswert). Startwert = erster Monatswert."""
    if not reihe:
        return [], 0.0
    a = float(alpha)
    s, ex_post = reihe[0], [None]
    for x in reihe[1:]:
        ex_post.append(s)
        s = a * x + (1 - a) * s
    return ex_post, s


def saisonfaktoren(reihe, achse):
    """Faktor je Kalendermonat (1–12) oder ``None`` bei zu kurzer Historie / ohne Verbrauch."""
    if len(reihe) < SAISON_MIN_MONATE:
        return None
    gesamt = _mittel(reihe)
    if gesamt <= 0:
        return None
    je_monat = {}
    for wert, m in zip(reihe, achse):
        je_monat.setdefault(m.month, []).append(wert)
    return {m: (_mittel(w) / gesamt) or 1.0 for m, w in je_monat.items()}


def saison_glaettung(reihe, achse, alpha=STANDARD_ALPHA):
    """Liefert (Ex-post-Prognosen, Glättungswert, Faktoren) oder ``None`` ohne Saisonfaktoren."""
    faktoren = saisonfaktoren(reihe, achse)
    if faktoren is None:
        return None
    bereinigt = [w / faktoren[m.month] for w, m in zip(reihe, achse)]
    ex_post, s = exponentielle_glaettung(bereinigt, alpha)
    ex_post = [None if f is None else f * faktoren[m.month] for f, m in zip(ex_post, achse)]
    return ex_post, s, faktoren


def mape(reihe, ex_post, fenster=MAPE_FENSTER):
    """Mittlerer absoluter prozentualer Fehler in % über die letzten ``fenster`` Monate (None ohne Messpunkte)."""
    paare = [(ist, f) for ist, f in list(zip(reihe, ex_post))[-fenster:] if f is not None and ist > 0]
    if not paare:
        return None
    return sum(abs(ist - f) / ist for ist, f in paare) / len(paare) * 100


# ---------------------------------------------------------------- Prognose je Artikel

def berechnen(reihe, achse, methode=M.AUTO, perioden=STANDARD_PERIODEN, alpha=STANDARD_ALPHA, horizont=None):
    """Prognose für eine Verbrauchsreihe. Liefert ein Dict mit verwendetem Verfahren, MAPE, Vergleich je Verfahren,
    Prognosewerten je künftigem Monat, Bedarf des nächsten Monats und Tagesbedarf."""
    horizont = horizont or settings.ERP_FORECAST_HORIZONT_MONATE
    zukunft = [_monat_plus(achse[-1], i) for i in range(1, horizont + 1)] if achse else []
    ergebnisse = {}
    ex, naechster = gleitender_durchschnitt(reihe, perioden)
    ergebnisse[M.GD] = (mape(reihe, ex), [naechster] * horizont)
    ex, s = exponentielle_glaettung(reihe, alpha)
    ergebnisse[M.ES] = (mape(reihe, ex), [s] * horizont)
    saison = saison_glaettung(reihe, achse, alpha)
    if saison:
        ex, s, faktoren = saison
        ergebnisse[M.SAISON] = (mape(reihe, ex), [s * faktoren.get(m.month, 1.0) for m in zukunft])
    hinweis = ""
    if methode == M.AUTO:
        bewertet = [m for m in REIHENFOLGE if m in ergebnisse and ergebnisse[m][0] is not None]
        gewaehlt = min(bewertet, key=lambda m: (round(ergebnisse[m][0], 6), REIHENFOLGE.index(m))) if bewertet \
            else M.GD
    elif methode == M.SAISON and M.SAISON not in ergebnisse:
        gewaehlt = M.ES
        hinweis = f"Saisonfaktor benötigt mindestens {SAISON_MIN_MONATE} Monate mit Verbrauch – ohne Saison gerechnet."
    else:
        gewaehlt = methode
    guete, werte = ergebnisse[gewaehlt]
    werte = [max(w, 0.0) for w in werte]
    nah = werte[:3]
    tagesbedarf = _mittel(nah) / TAGE_JE_MONAT if nah else 0.0
    return {
        "methode": str(gewaehlt), "mape": guete, "hinweis": hinweis,
        "vergleich": {str(m): (None if g is None else round(g, 1)) for m, (g, _) in ergebnisse.items()},
        "historie": [{"monat": m.strftime("%Y-%m"), "menge": round(w, 3)} for m, w in zip(achse, reihe)],
        "werte": [{"monat": m.strftime("%Y-%m"), "menge": round(w, 3)} for m, w in zip(zukunft, werte)],
        "monatsbedarf": werte[0] if werte else 0.0, "tagesbedarf": tagesbedarf,
    }


def einstellungen(artikel_ids):
    return {e.artikel_id: e for e in Prognoseeinstellung.objects.filter(artikel_id__in=list(artikel_ids))}


def fuer_artikel(artikel_ids, stichtag=None, methode=None):
    """Prognosen {artikel_id: Ergebnis} für mehrere Artikel; ``methode`` übersteuert die Einstellung (Vorschau)."""
    achse = monate(stichtag)
    reihen = verbrauch(artikel_ids, achse)
    eins = einstellungen(artikel_ids)
    ergebnis = {}
    for a, reihe in reihen.items():
        e = eins.get(a)
        ergebnis[a] = berechnen(reihe, achse, methode or (e.methode if e else M.AUTO),
                                e.perioden if e else STANDARD_PERIODEN, float(e.alpha) if e else STANDARD_ALPHA)
    return ergebnis


def dezimal(wert, stellen="0.001"):
    return Decimal(str(wert or 0)).quantize(Decimal(stellen), ROUND_HALF_UP)
