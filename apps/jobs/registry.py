"""Registry der Auftragsarten.

Jede Auftragsart ist eine Funktion ``fn(kontext) -> dict | None``, registriert mit ``@jobtyp(...)`` in einer Datei
``<app>/jobtypen.py`` (wird automatisch gefunden). Der Rückgabewert landet als Ergebnis (JSON) am Job.

    @jobtyp("reporting.export", "Berichtsexport", max_versuche=1)
    def export(k):
        k.fortschritt(10, "Daten werden gelesen")
        ...
        k.datei_speichern("umsatz.xlsx", inhalt)
        return {"zeilen": 120}
"""
from dataclasses import dataclass
from typing import Callable


class JobFehler(Exception):
    """Fachlicher Fehler, der NICHT wiederholt wird (z. B. fehlende Rechte, ungültige Parameter)."""


class JobAbgebrochen(Exception):
    """Wird von ``kontext.abbruch_pruefen()`` geworfen, wenn ein Abbruch angefordert wurde."""


@dataclass
class Jobtyp:
    code: str
    name: str
    fn: Callable
    max_versuche: int = 3
    sperre: str = ""            # Advisory-Lock-Name: höchstens eine Ausführung gleichzeitig (auch mit Timern)
    zeitplanbar: bool = False   # darf als Zeitplan eingerichtet werden
    beschreibung: str = ""


_REGISTRY = {}
_GELADEN = False


def jobtyp(code, name, **kwargs):
    def deko(fn):
        _REGISTRY[code] = Jobtyp(code=code, name=name, fn=fn, **kwargs)
        return fn
    return deko


def _laden():
    global _GELADEN
    if not _GELADEN:
        from django.utils.module_loading import autodiscover_modules

        _GELADEN = True
        autodiscover_modules("jobtypen")


def alle():
    _laden()
    return dict(_REGISTRY)


def holen(code):
    return alle().get(code)


def name(code):
    t = holen(code)
    return t.name if t else code


def zeitplanbare():
    return [(t.code, t.name) for t in alle().values() if t.zeitplanbar]
