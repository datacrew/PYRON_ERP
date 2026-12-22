"""Widget-System der Startseite (Feature 14, Dashboard-Personalisierung).

Registrierung
=============
Ein Widget wird mit ``registrieren(Widget(...))`` bzw. dem Dekorator ``@widget(...)`` angemeldet. Die
mitgelieferten Widgets stehen in ``apps/core/dashboard_widgets.py``; jedes Fachmodul kann zusätzlich eine
eigene Datei ``<app>/dashboard_widgets.py`` mitbringen – sie wird beim ersten Zugriff automatisch geladen.

Jedes Widget verlangt ein Modulrecht (``modul`` + ``aktion``, Rechtesystem aus Feature 5). Benutzer sehen und
wählen nur Widgets, für die ``hat_recht()`` zutrifft – das gilt für die Startseite, den Einzel-Endpoint und die
Anpassen-Seite gleichermaßen.

Daten und Cache
===============
Die Datenfunktion bekommt einen ``WidgetKontext`` (Request, Benutzer, ``neu``) und liefert den Template-Kontext.
Zähler und Summen werden über ``cached()`` im Kennzahlen-Cache aus Feature 17 abgelegt (Präfix ``erp:kz:widget:``,
Standard 10 Minuten). Zusätzlich löscht ein Signal die Einträge, sobald sich ein Datensatz eines in
``abhaengig`` genannten Moduls ändert. GoBD-relevante Daten (Belege, Buchungen, Archiv) werden nie gecacht –
solche Widgets setzen ``live=True`` und lesen immer direkt aus der Datenbank.

Fehlerisolation
===============
``rendern()`` fängt jede Ausnahme eines Widgets ab, protokolliert sie und liefert stattdessen eine Fehlerkarte.
Ein defektes Widget bricht so nie die Startseite.
"""
import logging
from dataclasses import dataclass, field
from typing import Callable

from django.template.loader import render_to_string
from django.urls import reverse

from .permissions import hat_recht

logger = logging.getLogger("erp.dashboard")

TYPEN = {"kpi": "Kennzahl", "diagramm": "Diagramm", "liste": "Liste/Aufgaben", "schnellzugriff": "Schnellzugriff"}
GROESSEN = {"klein": "Klein", "mittel": "Mittel", "gross": "Groß"}
# Bootstrap-Raster: bei 768 px (md) höchstens zwei Spalten, damit nichts horizontal scrollt
SPALTEN = {"klein": "col-12 col-md-6 col-xl-4", "mittel": "col-12 col-xl-6", "gross": "col-12"}
# Mindestens so groß wie die Zahl registrierter Widgets (seit P6 D3: 31), damit jedes Widget platzierbar bleibt
MAX_WIDGETS = 40

# Eingebauter Standard für Benutzer ohne eigenes Layout und ohne Rollen-Standard (entspricht der bisherigen
# Startseite). Nicht berechtigte Widgets fallen bei der Anzeige automatisch heraus.
FALLBACK = [("kennzahlen", "gross"), ("hinweise", "gross"), ("favoriten", "gross"), ("module", "gross"),
            ("letzte_belege", "gross")]


@dataclass
class Widget:
    code: str
    titel: str
    modul: str
    daten: Callable
    typ: str = "kpi"
    beschreibung: str = ""
    icon: str = "bi-grid"
    aktion: str = "lesen"
    groesse: str = "mittel"
    template: str = ""
    nachladen: bool = False      # Inhalt erst nach dem Seitenaufbau per Einzel-Endpoint laden (z. B. Diagramme)
    live: bool = False           # nie gecacht (GoBD-relevant oder benutzerbezogen)
    abhaengig: tuple = ()        # App-Labels, deren Änderungen den Widget-Cache verwerfen
    link: str = ""               # URL-Name „Mehr anzeigen“
    oder_module: tuple = ()      # statt ``modul``: Recht auf mindestens eines dieser Module genügt

    def __post_init__(self):
        assert self.typ in TYPEN, f"Unbekannter Widget-Typ {self.typ}"
        assert self.groesse in GROESSEN, f"Unbekannte Widget-Größe {self.groesse}"
        standard = {"kpi": "core/widgets/_kpi.html", "diagramm": "core/widgets/_diagramm.html"}
        self.template = self.template or standard.get(self.typ, f"core/widgets/{self.code}.html")

    @property
    def typ_text(self):
        return TYPEN[self.typ]

    def erlaubt(self, user):
        if self.oder_module:
            return any(hat_recht(user, m, self.aktion) for m in self.oder_module)
        if not self.modul:  # nur für Widgets, deren Inhalt selbst nach Rechten gefiltert ist (z. B. Module)
            return True
        return hat_recht(user, self.modul, self.aktion)

    def link_url(self):
        if not self.link:
            return ""
        try:
            return reverse(self.link)
        except Exception:  # Modul nicht installiert
            return ""


@dataclass
class WidgetKontext:
    request: object
    user: object
    neu: bool = False
    extra: dict = field(default_factory=dict)


_REGISTRY = {}
_GELADEN = False


def registrieren(w):
    _REGISTRY[w.code] = w
    return w


def widget(**kwargs):
    """Dekorator: ``@widget(code=..., titel=..., modul=...)`` über der Datenfunktion."""
    def deko(fn):
        registrieren(Widget(daten=fn, **kwargs))
        return fn
    return deko


def _laden():
    global _GELADEN
    if not _GELADEN:
        from django.utils.module_loading import autodiscover_modules

        _GELADEN = True
        autodiscover_modules("dashboard_widgets")


def alle():
    _laden()
    return dict(_REGISTRY)


def holen(code):
    return alle().get(code)


def verfuegbare(user):
    """Alle Widgets, die der Benutzer sehen und wählen darf (sortiert nach Modul und Titel)."""
    return sorted((w for w in alle().values() if w.erlaubt(user)), key=lambda w: (w.modul, w.titel))


# ------------------------------------------------------------------ Cache

def cache_schluessel(code):
    return f"widget:{code}"


def cached(kontext, code, berechnen):
    """Wert über den Kennzahlen-Cache (Feature 17) holen → ``(wert, stand)``."""
    from .cache import kennzahl

    return kennzahl(cache_schluessel(code), berechnen, neu=kontext.neu)


def abhaengigkeiten():
    """{app_label: [Cache-Schlüssel]} für die Signal-Invalidierung."""
    from .cache import PRAEFIX_KENNZAHLEN

    karte = {}
    for w in alle().values():
        if not w.live:
            for label in w.abhaengig:
                karte.setdefault(label, []).append(PRAEFIX_KENNZAHLEN + cache_schluessel(w.code))
    return karte


# ------------------------------------------------------------------ Layout

def normalisieren(eintraege):
    """Bereinigt eine Widget-Liste: bekannte Codes, gültige Größen, keine Doppelten, höchstens MAX_WIDGETS."""
    registry, aus, gesehen = alle(), [], set()
    for e in eintraege or []:
        if isinstance(e, (list, tuple)):
            e = {"code": e[0], "groesse": e[1] if len(e) > 1 else ""}
        code = (e or {}).get("code")
        if code in registry and code not in gesehen:
            gesehen.add(code)
            groesse = e.get("groesse") if e.get("groesse") in GROESSEN else registry[code].groesse
            aus.append({"code": code, "groesse": groesse})
    return aus[:MAX_WIDGETS]


def layout_laden(user):
    """Ermittelt das wirksame Layout mit genau einer Datenbankabfrage.

    Reihenfolge: persönliches Layout → Rollen-Standards aller Gruppen des Benutzers (alphabetisch, ohne
    Doppelte) → eingebauter Standard. Liefert ``(eintraege, quelle, persoenliches_layout_oder_None)`` mit
    ``quelle`` in {"persoenlich", "rolle", "standard"}.
    """
    from django.db.models import Q

    from .models import DashboardLayout

    zeilen = list(DashboardLayout.objects.filter(Q(benutzer_id=user.pk) | Q(gruppe__user=user))
                  .order_by("gruppe__name", "pk"))
    eigenes = next((z for z in zeilen if z.benutzer_id == user.pk), None)
    if eigenes is not None:
        return normalisieren(eigenes.widgets), "persoenlich", eigenes
    rolle = [e for z in zeilen if z.gruppe_id for e in z.widgets]
    if rolle:
        return normalisieren(rolle), "rolle", None
    return normalisieren(FALLBACK), "standard", None


def rollen_standard(user):
    """Layout, das der Benutzer beim Zurücksetzen bekommt (Rollen-Standard bzw. eingebauter Standard)."""
    from .models import DashboardLayout

    rolle = [e for z in DashboardLayout.objects.filter(gruppe__user=user).order_by("gruppe__name", "pk")
             for e in z.widgets]
    return normalisieren(rolle or FALLBACK)


def sichtbar(user, eintraege):
    """Nur berechtigte Widgets – gemeinsam mit dem Widget-Objekt."""
    registry = alle()
    return [{**e, "widget": registry[e["code"]]} for e in eintraege
            if e["code"] in registry and registry[e["code"]].erlaubt(user)]


# ------------------------------------------------------------------ Darstellung

def daten(kontext, w):
    """Datenfunktion aufrufen (ohne Fehlerbehandlung – für Tests und das Rendern)."""
    return w.daten(kontext) or {}


def rendern(kontext, eintrag, inhalt=True):
    """Ein Widget als HTML-Karte. Fehler werden abgefangen und als Fehlerkarte angezeigt.

    ``inhalt=False`` liefert nur den Rahmen mit Platzhalter (Widgets mit ``nachladen=True``).
    Rückgabe: ``{"code", "groesse", "spalten", "widget", "html", "fehler", "daten"}``.
    """
    w = eintrag["widget"]
    ergebnis = {"code": w.code, "groesse": eintrag["groesse"], "spalten": SPALTEN[eintrag["groesse"]],
                "widget": w, "fehler": False, "daten": {}, "html": ""}
    if not inhalt:
        return ergebnis
    try:
        werte = daten(kontext, w)
        ergebnis["daten"] = werte
        ergebnis["html"] = render_to_string(w.template, {**werte, "w": w, "groesse": eintrag["groesse"],
                                                         "diagramm_id": f"diagramm-{w.code}"}, request=kontext.request)
    except Exception:  # Fehler eines Widgets dürfen die Startseite nicht brechen
        logger.exception("Dashboard-Widget %s konnte nicht dargestellt werden", w.code)
        ergebnis["fehler"] = True
        ergebnis["html"] = render_to_string("core/widgets/_fehler.html", {"w": w}, request=kontext.request)
    return ergebnis
