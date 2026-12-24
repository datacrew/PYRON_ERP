"""Seitennavigation nach Fachbereichen (UI-Modernisierung, Punkt 1).

Die Module erscheinen im Seitenmenü in aufklappbaren Gruppen. Grundlage sind ausschließlich die Module, auf die der
Benutzer mindestens Leserecht hat (``erp_kontext`` filtert vorab); Gruppen ohne sichtbares Modul entfallen.

Zuordnung: zuerst ``BEREICH_JE_MODUL`` (zentral gepflegt), sonst ein optionaler Schlüssel ``"bereich"`` in der
``erp_modul``-Beschreibung der AppConfig, sonst die Gruppe „Weitere". Neue Module brauchen also keinen Eintrag hier,
um sichtbar zu sein – sie landen dann nur unter „Weitere".

Die Berechnung kommt ohne Datenbankabfrage aus (Module und Rechte liegen bereits im Kontext).
"""
from dataclasses import dataclass, field

from django.urls import NoReverseMatch, reverse

# (Schlüssel, Titel, Bootstrap-Icon) – Reihenfolge = Reihenfolge im Menü
BEREICHE = [
    ("stammdaten", "Stammdaten & Belege", "bi-database"),
    ("vertrieb", "Vertrieb & Versand", "bi-graph-up-arrow"),
    ("einkauf", "Einkauf & Lager", "bi-cart"),
    ("produktion", "Produktion", "bi-gear-wide-connected"),
    ("qualitaet", "Qualität", "bi-award"),
    ("personal", "Personal & Zeit", "bi-people"),
    ("finanzen", "Finanzen", "bi-bank"),
    ("auswertung", "Auswertung & Planung", "bi-bar-chart"),
    ("ki", "KI & Schnittstellen", "bi-robot"),
    ("system", "Administration", "bi-gear"),
    ("weitere", "Weitere", "bi-three-dots"),
]

BEREICH_JE_MODUL = {
    # Stammdaten & Belege
    "stammdaten": "stammdaten", "belege": "stammdaten", "dms": "stammdaten", "projekte": "stammdaten",
    "vertraege": "stammdaten", "workflows": "stammdaten",
    # Vertrieb & Versand
    "vertrieb": "vertrieb", "preise": "vertrieb", "rma": "vertrieb", "edi": "vertrieb", "shopapi": "vertrieb",
    "portale": "vertrieb", "versand": "vertrieb", "paketversand": "vertrieb", "gefahrgut": "vertrieb",
    # Einkauf & Lager
    "einkauf": "einkauf", "wareneingang": "einkauf", "lager": "einkauf", "materialbereitstellung": "einkauf",
    # Produktion
    "produktion": "produktion", "bde": "produktion", "akkord": "produktion", "hallenmonitor": "produktion",
    "schichtbuch": "produktion", "engpassradar": "produktion", "werkzeuge": "produktion",
    "instandhaltung": "produktion", "aenderungswesen": "produktion", "kalkulation": "produktion",
    "energie": "produktion",
    # Qualität
    "qualitaet": "qualitaet", "pruefmittel": "qualitaet", "ausschuss": "qualitaet",
    # Personal & Zeit
    "personal": "personal", "personal_entgelt": "personal", "personal_unterlagen": "personal",
    "zeiterfassung": "personal", "zeitdaten": "personal", "qualifikationen": "personal",
    "schichtplanung": "personal", "schichtplanung_abwesenheit": "personal", "lohnvorbereitung": "personal",
    # Finanzen
    "fibu": "finanzen", "fibu_bank": "finanzen", "fibu_mahnwesen": "finanzen", "fibu_sepa": "finanzen",
    "fibu_abschluss": "finanzen", "anlagen": "finanzen", "ustva": "finanzen", "intrastat": "finanzen",
    "intercompany": "finanzen",
    # Auswertung & Planung
    "kennzahlen": "auswertung", "reporting": "auswertung", "szenarioplanung": "auswertung",
    "datenqualitaet": "auswertung", "benachrichtigungen": "auswertung",
    # KI & Schnittstellen
    "ki": "ki", "assistent": "ki", "ki_aktionen": "ki", "mcp": "ki",
    # Administration
    "verwaltung": "system", "jobs": "system", "druck": "system", "etiketten": "system",
    "etiketten_vorlagen": "system", "postfach": "system",
}


@dataclass
class Eintrag:
    code: str
    name: str
    icon: str
    url: str
    aktiv: bool = False


@dataclass
class Gruppe:
    schluessel: str
    titel: str
    icon: str
    eintraege: list = field(default_factory=list)

    @property
    def aktiv(self):
        return any(e.aktiv for e in self.eintraege)


def _bereich_aus_registry():
    from .registry import erp_module

    return {m["code"]: m["bereich"] for m in erp_module() if m.get("bereich")}


def _url(modul):
    try:
        if modul.url_name:
            return reverse(modul.url_name)
        return reverse("core:platzhalter", args=[modul.code])
    except NoReverseMatch:
        return ""


def gruppen_bauen(request, module):
    """Liefert die nicht leeren Gruppen mit ihren Einträgen; genau ein Eintrag (der passendste) ist aktiv."""
    titel = {s: (t, i) for s, t, i in BEREICHE}
    registry = None
    eintraege = []
    for m in module:
        bereich = BEREICH_JE_MODUL.get(m.code)
        if bereich is None:
            if registry is None:
                registry = _bereich_aus_registry()
            bereich = registry.get(m.code, "weitere")
        if bereich not in titel:
            bereich = "weitere"
        url = _url(m)
        if url:
            eintraege.append((bereich, Eintrag(m.code, m.name, m.icon or "bi-circle", url)))

    # Aktiver Eintrag: exakter View-Name, sonst längstes passendes URL-Präfix (z. B. /produktion/akkord/ vor
    # /produktion/), damit nie zwei Module gleichzeitig markiert sind.
    pfad = getattr(request, "path", "") or ""
    view_name = getattr(getattr(request, "resolver_match", None), "view_name", "") or ""
    module_je_code = {m.code: m for m in module}
    treffer = None
    for _, e in eintraege:
        if view_name and module_je_code[e.code].url_name == view_name:
            treffer = e
            break
    if treffer is None:
        laenge = 1  # „/" (Übersicht) zählt nicht
        for _, e in eintraege:
            if pfad.startswith(e.url) and len(e.url) > laenge:
                treffer, laenge = e, len(e.url)
    if treffer is not None:
        treffer.aktiv = True

    gruppen = {s: Gruppe(s, t, i) for s, t, i in BEREICHE}
    for bereich, e in eintraege:
        gruppen[bereich].eintraege.append(e)
    return [g for g in gruppen.values() if g.eintraege]
