"""Zentrale Kennzahlen-Registry (P6 / Feature A1).

Jede Kennzahl wird mit dem Decorator ``@kennzahl(...)`` im Code registriert (Muster wie die Berichts-Registry
``apps/reporting/registry.py``) – es gibt keine Datenbanktabellen. Die registrierte Funktion bekommt einen
``KennzahlFilter`` und liefert ein ``Roh``-Objekt (ungerundeter Wert, Datenbasis, Datenstand). Status, Rundung,
Fehlerbehandlung und optionaler Cache sind hier zentral geregelt, damit alle Kennzahlen gleich behandelt werden:

* **zu wenig Daten** – Datenbasis unter der Mindestdatenbasis oder kein Wert berechenbar → ``wert = None``
* **veraltet**       – jüngster Datensatz älter als ``veraltet_nach_tagen`` vor dem Bezugstag → Wert markiert
* **Fehler**         – Ausnahme in der Berechnung → ``wert = None``, Fehler wird protokolliert
* **gültig**         – sonst

Fehlende Daten werden nie als 0 ausgegeben.
"""
import logging
from dataclasses import dataclass, field
from datetime import timedelta

from django.utils import timezone

from . import formeln
from .ergebnis import Ergebnis, Status
from .filter import FILTERARTEN

logger = logging.getLogger(__name__)

_REGISTRY = {}

#: Bezug für „veraltet“: Zeitraumende (min(bis, Stichtag)) bzw. Stichtag
BEZUG_ZEITRAUM = "zeitraum"
BEZUG_STICHTAG = "stichtag"


@dataclass
class Roh:
    """Rohergebnis einer Kennzahlfunktion (vor Statusermittlung und Rundung)."""

    wert: object = None
    basis: int = 0
    datenstand: object = None
    details: dict = field(default_factory=dict)
    hinweise: list = field(default_factory=list)


@dataclass(frozen=True)
class Kennzahl:
    schluessel: str
    name: str
    beschreibung: str
    formel: str
    datenquelle: str
    einheit: str
    funktion: object
    filter: tuple = ("zeitraum",)
    mindestdatenbasis: int = 1
    basis_einheit: str = "Datensätze"
    aktualitaet: str = ""
    veraltet_nach_tagen: int | None = None
    bezug: str = BEZUG_ZEITRAUM
    nachkommastellen: int = 1
    modul: str = "kennzahlen"
    bereich: str = "Produktion"

    @property
    def filter_namen(self):
        return [FILTERARTEN[f] for f in self.filter]

    def definition(self):
        """Dokumentierte Definition (Oberfläche, REST-API, Entwicklerdoku)."""
        return {
            "schluessel": self.schluessel, "name": self.name, "bereich": self.bereich,
            "beschreibung": self.beschreibung, "formel": self.formel, "datenquelle": self.datenquelle,
            "einheit": self.einheit, "filter": list(self.filter), "mindestdatenbasis": self.mindestdatenbasis,
            "basis_einheit": self.basis_einheit, "aktualitaet": self.aktualitaet,
            "veraltet_nach_tagen": self.veraltet_nach_tagen, "nachkommastellen": self.nachkommastellen,
        }


def kennzahl(schluessel, name, *, beschreibung, formel, datenquelle, einheit, **optionen):
    """Decorator: registriert eine Kennzahlfunktion ``f(KennzahlFilter) -> Roh``."""
    unbekannt = set(optionen.get("filter", ())) - set(FILTERARTEN)
    if unbekannt:
        raise ValueError(f"Unbekannte Filterart(en) für Kennzahl {schluessel}: {', '.join(sorted(unbekannt))}")

    def deco(fn):
        if schluessel in _REGISTRY and _REGISTRY[schluessel].funktion is not fn:
            raise ValueError(f"Kennzahl {schluessel} ist bereits registriert")
        _REGISTRY[schluessel] = Kennzahl(schluessel, name, beschreibung, formel, datenquelle, einheit, fn,
                                         **{**optionen, "filter": tuple(optionen.get("filter", ("zeitraum",)))})
        return fn

    return deco


def _laden():
    # Kennzahl-Definitionen sind Modul-Code; der Import registriert sie (einmalig, idempotent).
    from . import produktion  # noqa: F401


def alle():
    """Alle Kennzahlen in stabiler Reihenfolge (Registrierungsreihenfolge)."""
    _laden()
    return list(_REGISTRY.values())


def holen(schluessel):
    """Kennzahl zum Schlüssel; ``KeyError`` wenn unbekannt."""
    _laden()
    return _REGISTRY[schluessel]


def sichtbar(user):
    """Kennzahlen, die der Benutzer sehen darf: Leserecht auf ``kennzahlen`` und auf das Modul der Kennzahl."""
    from apps.core.permissions import hat_recht

    if not hat_recht(user, "kennzahlen"):
        return []
    return [k for k in alle() if k.modul == "kennzahlen" or hat_recht(user, k.modul)]


# ------------------------------------------------------------------ Berechnung

def _status(k, f, roh):
    hinweise = []
    if roh.wert is None or roh.basis < k.mindestdatenbasis:
        hinweise.append(f"Zu wenig Daten: {roh.basis} {k.basis_einheit}, mindestens {k.mindestdatenbasis} "
                        "erforderlich.")
        return Status.ZU_WENIG_DATEN, None, hinweise
    wert = formeln.runden(roh.wert, k.nachkommastellen)
    if k.veraltet_nach_tagen is not None:
        bezugstag = f.stichtag if k.bezug == BEZUG_STICHTAG else f.ende
        grenze = bezugstag - timedelta(days=k.veraltet_nach_tagen)
        stand = timezone.localtime(roh.datenstand).date() if roh.datenstand else None
        if stand is None or stand < grenze:
            hinweise.append(f"Veraltet: jüngster Datensatz vom {stand:%d.%m.%Y}, älter als "
                            f"{k.veraltet_nach_tagen} Tage vor dem {bezugstag:%d.%m.%Y}." if stand else
                            "Veraltet: kein Datenstand ermittelbar.")
            return Status.VERALTET, wert, hinweise
    return Status.GUELTIG, wert, hinweise


def _rechnen(k, f):
    # Der Zeitraum ist immer belegt (Standard 30 Tage); Momentaufnahmen erklären das in „aktualitaet“.
    hinweise = [f"Filter „{FILTERARTEN[a]}“ wird von dieser Kennzahl nicht unterstützt und nicht angewendet."
                for a in FILTERARTEN if a != "zeitraum" and a in f.gesetzt() - set(k.filter)]
    try:
        roh = k.funktion(f)
    except Exception as exc:  # jede Ausnahme wird als Status „Fehler“ sichtbar, nie als 0
        logger.exception("Kennzahl %s: Berechnung fehlgeschlagen", k.schluessel)
        return Ergebnis(k.schluessel, k.name, k.einheit, None, Status.FEHLER, None, 0, k.mindestdatenbasis,
                        f.als_dict(), tuple(hinweise + [f"Berechnung fehlgeschlagen ({type(exc).__name__})."]),
                        {}, timezone.now())
    status, wert, status_hinweise = _status(k, f, roh)
    return Ergebnis(k.schluessel, k.name, k.einheit, wert, status, roh.datenstand, roh.basis, k.mindestdatenbasis,
                    f.als_dict(), tuple(hinweise + list(roh.hinweise) + status_hinweise), dict(roh.details),
                    timezone.now())


def berechnen(schluessel, f, cache=False, neu=False):
    """Berechnet eine Kennzahl → ``Ergebnis``.

    ``cache=True`` legt das Ergebnis über den zentralen Kennzahlen-Cache (``apps.core.cache.kennzahl``) ab;
    der Schlüssel enthält einen Versionszähler, der bei jeder Änderung an Produktionsdaten erhöht wird
    (``apps/kennzahlen/signals.py``). Standard ist die Live-Berechnung (Kennzahlenseite, REST-API).
    """
    k = holen(schluessel)
    if not cache:
        return _rechnen(k, f)
    from apps.core.cache import kennzahl as cache_kennzahl

    from .signals import cache_version

    wert, _ = cache_kennzahl(f"kennzahlen:v{cache_version()}:{k.schluessel}:{f.schluessel()}",
                             lambda: _rechnen(k, f), neu=neu)
    return wert


def berechnen_alle(f, cache=False):
    """Alle Kennzahlen mit demselben Filter (Reihenfolge wie ``alle()``)."""
    return [berechnen(k.schluessel, f, cache=cache) for k in alle()]
