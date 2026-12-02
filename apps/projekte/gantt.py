"""Server-gerenderte Gantt-Ansicht ohne JavaScript: alle Positionen werden als Prozentwerte (``left``/``width``)
relativ zum dargestellten Zeitraum berechnet. Dadurch passt das Diagramm in jede Breite (kein horizontales
Scrollen auf Tablet/Smartphone); die Achse wählt die Rasterung (Wochen, Monate, Quartale) nach Zeitraum."""
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.utils import timezone

MONATE = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"]


@dataclass
class Balken:
    titel: str
    start: date
    ende: date
    left: float = 0
    width: float = 0
    fortschritt: int | None = None
    art: str = "phase"          # phase / projekt
    zustand: str = ""           # Farbe: gruen/gelb/rot/grau
    untertitel: str = ""
    url: str = ""
    marken: list = field(default_factory=list)  # Meilensteine: dict(titel, termin, left, zustand)
    ebene: int = 0


@dataclass
class Gantt:
    von: date
    bis: date
    zeilen: list
    achse: list            # dict(text, left, width)
    heute_left: float | None
    raster: str


def _monatsanfang(d):
    return d.replace(day=1)


def _naechster_monat(d):
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def achse(von, bis):
    """Achsenabschnitte als (Text, left %, width %); Rasterung je nach Zeitraum."""
    gesamt = (bis - von).days + 1
    abschnitte, raster = [], "monat"
    if gesamt <= 70:
        raster = "woche"
        d = von - timedelta(days=von.weekday())
        while d <= bis:
            abschnitte.append((f"KW {d.isocalendar()[1]}", max(d, von), min(d + timedelta(days=6), bis)))
            d += timedelta(days=7)
    elif gesamt <= 550:
        d = _monatsanfang(von)
        while d <= bis:
            ende = _naechster_monat(d) - timedelta(days=1)
            text = MONATE[d.month - 1] + (f" {d:%y}" if d.month == 1 or d == _monatsanfang(von) else "")
            abschnitte.append((text, max(d, von), min(ende, bis)))
            d = _naechster_monat(d)
    else:
        raster = "quartal"
        d = date(von.year, 3 * ((von.month - 1) // 3) + 1, 1)
        while d <= bis:
            n = date(d.year + (d.month == 10), (d.month + 2) % 12 + 1, 1)
            abschnitte.append((f"Q{(d.month - 1) // 3 + 1}/{d:%y}", max(d, von), min(n - timedelta(days=1), bis)))
            d = n
    return [{"text": t, "left": _p((a - von).days, gesamt), "width": _p((e - a).days + 1, gesamt)}
            for t, a, e in abschnitte], raster


def _p(tage, gesamt):
    return round(tage * 100 / gesamt, 2)


def erstellen(zeilen, von=None, bis=None, stichtag=None):
    """Berechnet Positionen für die übergebenen ``Balken`` (Zeitraum = Minimum/Maximum, auf Wochen gerundet)."""
    stichtag = stichtag or timezone.localdate()
    termine = [d for z in zeilen for d in (z.start, z.ende)] + [m["termin"] for z in zeilen for m in z.marken]
    if not termine:
        return None
    von = von or min(termine)
    bis = bis or max(termine)
    von -= timedelta(days=von.weekday())          # Montag
    bis += timedelta(days=6 - bis.weekday())      # Sonntag
    gesamt = (bis - von).days + 1
    for z in zeilen:
        a, e = max(z.start, von), min(z.ende, bis)
        z.left = _p((a - von).days, gesamt)
        z.width = max(_p((e - a).days + 1, gesamt), 0.8)
        for m in z.marken:
            m["left"] = _p((m["termin"] - von).days + 0.5, gesamt)
    achsen, raster = achse(von, bis)
    heute_left = _p((stichtag - von).days + 0.5, gesamt) if von <= stichtag <= bis else None
    return Gantt(von=von, bis=bis, zeilen=zeilen, achse=achsen, heute_left=heute_left, raster=raster)


def _marke(ms, stichtag):
    return {"titel": ms.name, "termin": ms.termin, "erreicht": ms.erreicht_am,
            "zustand": "erreicht" if ms.erreicht_am else ("ueberfaellig" if ms.termin < stichtag else "offen")}


def projekt_gantt(projekt, phasen, meilensteine, stichtag=None):
    """Gantt eines Projekts: Projektbalken, darunter die Phasen; Meilensteine als Raute in ihrer Phase bzw. im
    Projektbalken."""
    stichtag = stichtag or timezone.localdate()
    from .auswertung import fortschritt

    je_phase = {}
    ohne_phase = []
    for ms in meilensteine:
        (je_phase.setdefault(ms.phase_id, []) if ms.phase_id else ohne_phase).append(_marke(ms, stichtag))
    kopf = Balken(titel=projekt.titel, start=projekt.start, ende=projekt.ende, art="projekt",
                  fortschritt=fortschritt(phasen), marken=ohne_phase, untertitel=projekt.nummer)
    zeilen = [kopf]
    for ph in phasen:
        zustand = "gruen" if ph.fortschritt >= 100 else ("rot" if ph.ende < stichtag else "")
        zeilen.append(Balken(titel=ph.name, start=ph.start, ende=ph.ende, fortschritt=ph.fortschritt,
                             zustand=zustand, marken=je_phase.get(ph.pk, []), ebene=1,
                             untertitel=f"{ph.start:%d.%m.} – {ph.ende:%d.%m.%Y}"))
    return erstellen(zeilen, stichtag=stichtag)
