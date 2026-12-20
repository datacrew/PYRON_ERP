"""Einheitlicher Filter aller Kennzahlen.

Ein ``KennzahlFilter`` ist unveränderlich und vollständig bestimmt: Ohne Angabe gilt als Stichtag „heute“, als
Zeitraum die letzten 30 Tage bis zum Stichtag. Alle zeitabhängigen Regeln (Zeitraumende, „veraltet“) verwenden den
Stichtag und nie die aktuelle Uhrzeit – gleiche Filter und gleicher Datenbestand liefern so identische Ergebnisse.

Parameter (Web-Formular und REST-API, gleiche Namen):

* ``von``, ``bis``  – Zeitraum (JJJJ-MM-TT), beide einschließlich
* ``stichtag``      – Bezugstag (JJJJ-MM-TT), Standard heute
* ``arbeitsplatz``  – ID eines Arbeitsplatzes (Produktionslinie/Arbeitsplatz der Arbeitsgänge)
* ``artikel``       – ID des Erzeugnisses
* ``auftrag``       – ID eines Fertigungsauftrags
"""
from dataclasses import asdict, dataclass
from datetime import date, timedelta

from django.utils import timezone

STANDARD_TAGE = 30
MAX_TAGE = 731

#: Filterarten, die eine Kennzahl unterstützen kann (Reihenfolge = Anzeige)
FILTERARTEN = {
    "zeitraum": "Zeitraum",
    "arbeitsplatz": "Produktionslinie / Arbeitsplatz",
    "artikel": "Artikel",
    "auftrag": "Fertigungsauftrag",
}
ID_PARAMETER = ("arbeitsplatz", "artikel", "auftrag")


class FilterFehler(ValueError):
    """Ungültige Filterparameter; ``fehler`` = {parameter: [deutsche Meldung]}."""

    def __init__(self, fehler):
        super().__init__("; ".join(f"{k}: {' '.join(v)}" for k, v in fehler.items()))
        self.fehler = fehler


@dataclass(frozen=True)
class KennzahlFilter:
    von: date
    bis: date
    stichtag: date
    arbeitsplatz: int | None = None
    artikel: int | None = None
    auftrag: int | None = None

    @property
    def ende(self):
        """Letzter ausgewerteter Tag: Zeitraumende, höchstens der Stichtag."""
        return min(self.bis, self.stichtag)

    def gesetzt(self):
        """Gesetzte Filterarten (für den Hinweis auf nicht unterstützte Filter)."""
        arten = {"zeitraum"}
        arten.update(n for n in ID_PARAMETER if getattr(self, n))
        return arten

    def als_dict(self):
        d = asdict(self)
        for k in ("von", "bis", "stichtag"):
            d[k] = d[k].isoformat()
        return d

    def schluessel(self):
        """Eindeutige Textform (z. B. für Cache-Schlüssel)."""
        d = self.als_dict()
        return ";".join(f"{k}={d[k] or ''}" for k in ("von", "bis", "stichtag", *ID_PARAMETER))

    @classmethod
    def standard(cls, heute=None, tage=STANDARD_TAGE, **ids):
        stichtag = heute or timezone.localdate()
        return cls(von=stichtag - timedelta(days=tage - 1), bis=stichtag, stichtag=stichtag, **ids)

    @classmethod
    def aus_parametern(cls, params, heute=None):
        """Aus Query-/Formularparametern (Mapping) erzeugen; wirft ``FilterFehler`` mit deutschen Meldungen."""
        fehler = {}

        def text(name):
            wert = params.get(name)
            return "" if wert is None else str(wert).strip()

        def datum(name):
            roh = text(name)
            if not roh:
                return None
            try:
                return date.fromisoformat(roh)
            except ValueError:
                fehler[name] = [f"Ungültiges Datum „{roh}“ – erwartet JJJJ-MM-TT."]
                return None

        def kennung(name):
            roh = text(name)
            if not roh:
                return None
            if not roh.isdigit() or int(roh) < 1:
                fehler[name] = [f"Ungültiger Wert „{roh}“ – erwartet eine ganze Zahl (ID)."]
                return None
            return int(roh)

        stichtag = datum("stichtag") or heute or timezone.localdate()
        bis = datum("bis")
        von = datum("von")
        bis = bis or stichtag
        von = von or bis - timedelta(days=STANDARD_TAGE - 1)
        ids = {n: kennung(n) for n in ID_PARAMETER}
        if not fehler:
            if bis < von:
                fehler["bis"] = ["„bis“ darf nicht vor „von“ liegen."]
            elif (bis - von).days >= MAX_TAGE:
                fehler["bis"] = [f"Höchstens {MAX_TAGE} Tage je Abfrage."]
        if fehler:
            raise FilterFehler(fehler)
        return cls(von=von, bis=bis, stichtag=stichtag, **ids)
