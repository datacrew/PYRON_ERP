"""Widget-Registry der Hallenmonitore (P6 A2).

Registrierung
=============
Ein Widget ist eine Datenfunktion ``f(kontext, einstellungen) -> dict`` mit dem Dekorator ``@monitor_widget(...)``.
Die mitgelieferten Widgets stehen in ``standard_widgets.py``; jedes Fachmodul kann eine eigene Datei
``<app>/hallenmonitor_widgets.py`` mitbringen – sie wird beim ersten Zugriff automatisch geladen.

* ``module``     – Leserechte, die der **anzeigende** Benutzer zusätzlich zu „Produktions-Dashboards – lesen"
  braucht (alle müssen zutreffen). Fehlt ein Recht, wird das Widget ausgeblendet, nicht leer angezeigt.
* ``parameter``  – einstellbare Werte (Schwellenwerte, Anzahl, Auswahl). Die Administrationsoberfläche erzeugt die
  Eingabefelder daraus; ``einstellungen_normalisieren()`` prüft und begrenzt die Werte.
* ``template``   – Django-Template; bekommt das Ergebnis der Datenfunktion sowie ``w`` (Widget), ``e``
  (Einstellungen) und ``k`` (Kontext).

Rückgabe der Datenfunktion: beliebiger Template-Kontext; optional ``datenstand`` (Zeitpunkt des jüngsten
angezeigten Datensatzes) und ``hinweise`` (Liste deutscher Texte). Fehlende Daten werden nie als 0 dargestellt –
die Funktion liefert ``None`` bzw. eine leere Liste, das Template zeigt „–" bzw. einen Hinweis.

Fehlerisolation: ``rendern()`` fängt jede Ausnahme ab, protokolliert sie und liefert eine Fehlerkarte; der
Hallenmonitor zeigt den Fehler sichtbar an, die übrigen Widgets bleiben aktuell.
"""
import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Callable

from django.template.loader import render_to_string
from django.utils import timezone

from apps.core.permissions import hat_recht

logger = logging.getLogger("erp.hallenmonitor")

MODUL = "hallenmonitor"
PARAMETER_TYPEN = ("ganzzahl", "dezimal", "janein", "auswahl", "mehrfach")


@dataclass(frozen=True)
class Parameter:
    """Einstellbarer Wert eines Widgets."""

    name: str
    titel: str
    typ: str = "ganzzahl"
    standard: object = None
    minimum: object = None
    maximum: object = None
    auswahl: tuple = ()          # ((wert, text), ...) für „auswahl“/„mehrfach“
    hilfe: str = ""

    def __post_init__(self):
        assert self.typ in PARAMETER_TYPEN, f"Unbekannter Parametertyp {self.typ}"

    def normalisieren(self, roh):
        """Wert prüfen → (wert, fehlertext_oder_None). Ungültig → Standardwert + Fehlertext."""
        if self.typ == "janein":
            if isinstance(roh, str):
                return roh.lower() in ("1", "true", "on", "ja"), None
            return bool(roh) if roh is not None else bool(self.standard), None
        if self.typ in ("auswahl", "mehrfach"):
            erlaubt = [str(w) for w, _ in self.auswahl]
            if self.typ == "auswahl":
                if roh in (None, ""):
                    return self.standard, None
                return (str(roh), None) if str(roh) in erlaubt else (self.standard, f"„{self.titel}“: ungültige Auswahl.")
            werte = roh if isinstance(roh, (list, tuple)) else ([] if roh in (None, "") else [roh])
            werte = [str(w) for w in werte]
            if any(w not in erlaubt for w in werte):
                return list(self.standard or []), f"„{self.titel}“: ungültige Auswahl."
            return [w for w in erlaubt if w in werte], None   # Reihenfolge wie in der Auswahl
        if roh in (None, ""):
            return self.standard, None
        try:
            wert = int(roh) if self.typ == "ganzzahl" else Decimal(str(roh).replace(",", "."))
        except (TypeError, ValueError, InvalidOperation):
            return self.standard, f"„{self.titel}“: „{roh}“ ist keine gültige Zahl."
        if self.minimum is not None and wert < self.minimum or self.maximum is not None and wert > self.maximum:
            return self.standard, f"„{self.titel}“ muss zwischen {self.minimum} und {self.maximum} liegen."
        return (wert if self.typ == "ganzzahl" else float(wert)), None


@dataclass(frozen=True)
class MonitorWidget:
    code: str
    titel: str
    daten: Callable
    template: str
    beschreibung: str = ""
    icon: str = "bi-grid"
    module: tuple = ("produktion",)
    parameter: tuple = ()
    breite: int = 1

    def erlaubt(self, user):
        return hat_recht(user, MODUL) and all(hat_recht(user, m) for m in self.module)

    def standard_einstellungen(self):
        return {p.name: p.standard for p in self.parameter}

    def einstellungen_normalisieren(self, roh):
        """→ (einstellungen, fehlerliste). Unbekannte Schlüssel werden verworfen."""
        roh = roh if isinstance(roh, dict) else {}
        werte, fehler = {}, []
        for p in self.parameter:
            wert, f = p.normalisieren(roh.get(p.name, p.standard))
            werte[p.name] = wert
            if f:
                fehler.append(f"{self.titel}: {f}")
        return werte, fehler


@dataclass
class MonitorKontext:
    """Gemeinsamer Kontext aller Widgets eines Monitoraufrufs (einmal je Aktualisierung aufgebaut)."""

    monitor: object
    linie: object
    arbeitsplatz_ids: list
    horizont_tage: int
    user: object = None
    request: object = None
    vorschau: bool = False
    heute: date = None
    jetzt: datetime = None
    arbeitsplaetze: list = field(default_factory=list)     # [(pk, code, bezeichnung)] der gefilterten Arbeitsplätze
    zwischenspeicher: dict = field(default_factory=dict)   # von mehreren Widgets genutzte Abfragen

    def __post_init__(self):
        self.jetzt = self.jetzt or timezone.now()
        self.heute = self.heute or timezone.localdate(self.jetzt)

    def einmal(self, schluessel, berechnen):
        """Ergebnis einer Abfrage je Aktualisierung nur einmal berechnen (z. B. laufende Arbeitsgänge)."""
        if schluessel not in self.zwischenspeicher:
            self.zwischenspeicher[schluessel] = berechnen()
        return self.zwischenspeicher[schluessel]


_REGISTRY = {}
_GELADEN = False


def registrieren(w):
    if w.code in _REGISTRY and _REGISTRY[w.code].daten is not w.daten:
        raise ValueError(f"Hallenmonitor-Widget {w.code} ist bereits registriert")
    _REGISTRY[w.code] = w
    return w


def monitor_widget(code, titel, *, template, **optionen):
    """Dekorator: ``@monitor_widget(code=..., titel=..., template=..., module=(...), parameter=(...))``."""
    def deko(fn):
        registrieren(MonitorWidget(code=code, titel=titel, daten=fn, template=template, **optionen))
        return fn
    return deko


def _laden():
    global _GELADEN
    if not _GELADEN:
        from django.utils.module_loading import autodiscover_modules

        from . import standard_widgets  # noqa: F401

        _GELADEN = True
        autodiscover_modules("hallenmonitor_widgets")


def alle():
    """Alle Widgets in Registrierungsreihenfolge."""
    _laden()
    return dict(_REGISTRY)


def holen(code):
    return alle().get(code)


# ------------------------------------------------------------------ Darstellung

def rendern(kontext, eintrag):
    """Ein Widget eines Monitors → ``{"code", "breite", "html", "fehler", "datenstand", "widget"}``.

    ``eintrag`` ist ein normalisierter Konfigurationseintrag ``{"code", "breite", "einstellungen"}``.
    """
    w = holen(eintrag["code"])
    ergebnis = {"code": eintrag["code"], "breite": eintrag["breite"], "widget": w, "fehler": False,
                "datenstand": None, "html": ""}
    try:
        werte = w.daten(kontext, eintrag["einstellungen"]) or {}
        ergebnis["datenstand"] = werte.get("datenstand")
        ergebnis["html"] = render_to_string(w.template, {**werte, "w": w, "e": eintrag["einstellungen"],
                                                         "k": kontext}, request=kontext.request)
    except Exception:  # ein defektes Widget darf den Hallenmonitor nicht brechen
        logger.exception("Hallenmonitor %s: Widget %s fehlgeschlagen", kontext.monitor.code, eintrag["code"])
        ergebnis["fehler"] = True
        ergebnis["html"] = render_to_string("hallenmonitor/widgets/_fehler.html",
                                            {"w": w, "k": kontext}, request=kontext.request)
    return ergebnis
