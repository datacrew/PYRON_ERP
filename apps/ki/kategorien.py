"""Datenkategorien, die an einen KI-Anbieter übermittelt werden dürfen.

Jeder Aufruf von ``dienste.anfragen`` nennt die Kategorien der enthaltenen Daten. Übermittelt wird nur, wenn der
Anbieter **alle** genannten Kategorien freigegeben hat; sonst wird die Anfrage abgelehnt und protokolliert.

Standard bei neuen Anbietern: keine Kategorie freigegeben (nur der Verbindungstest ohne ERP-Daten ist möglich).

Regeln (Datenschutz-Standard, im PR dokumentiert):
* Kategorien mit Personenbezug dürfen an Anbieter außerhalb des eigenen Netzes (Verarbeitungsort EU/Drittland) nur
  freigegeben werden, wenn „Auftragsverarbeitung/Datenschutz geprüft" bestätigt ist.
* „Personal" (Beschäftigtendaten) ist ausschließlich für lokal betriebene Anbieter freigebbar.
* „Dokumente & E-Mails" sind externe, **nicht vertrauenswürdige** Inhalte: Aufrufer müssen sie als Daten (nie als
  Anweisung) kennzeichnen – siehe docs/KI.md.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Datenkategorie:
    code: str
    name: str
    beschreibung: str
    personenbezogen: bool = False
    nur_lokal: bool = False
    nicht_vertrauenswuerdig: bool = False


# Interne Kategorie des Verbindungstests: feste Prüfanfrage ohne ERP-Daten, immer erlaubt, nicht konfigurierbar.
TEST = "TEST"

# Codes als Konstanten für Aufrufer (z. B. ``kategorien=[K.HILFE]``)
HILFE, ARTIKEL, PRODUKTION, LAGER = "HILFE", "ARTIKEL", "PRODUKTION", "LAGER"
BELEGE, PARTNER, FINANZEN, PERSONAL, DOKUMENTE = "BELEGE", "PARTNER", "FINANZEN", "PERSONAL", "DOKUMENTE"

KATEGORIEN = [
    Datenkategorie("HILFE", "Hilfetexte & Dokumentation",
                   "Inhalte der ERP-Hilfe und Bedienungsanleitungen – keine Geschäftsdaten."),
    Datenkategorie("ARTIKEL", "Artikel, Stücklisten & Arbeitspläne",
                   "Artikelstamm, Stücklisten, Arbeitspläne und technische Stammdaten."),
    Datenkategorie("PRODUKTION", "Produktion & Kapazität",
                   "Fertigungsaufträge, Arbeitsplätze, Linien, Kapazitäten und Produktionskennzahlen ohne "
                   "Personenbezug."),
    Datenkategorie("LAGER", "Lager & Bestände", "Bestände, Lagerorte, Lagerbewegungen und Chargen."),
    Datenkategorie("BELEGE", "Aufträge, Bestellungen & Belege",
                   "Verkaufs- und Einkaufsbelege mit Positionen; enthalten Namen von Kunden/Lieferanten und ggf. "
                   "Ansprechpartnern.", personenbezogen=True),
    Datenkategorie("PARTNER", "Kunden, Lieferanten & Ansprechpartner",
                   "Geschäftspartnerstamm mit Adressen und Kontaktdaten.", personenbezogen=True),
    Datenkategorie("FINANZEN", "Finanzbuchhaltung & Zahlungen",
                   "Buchungen, offene Posten, Bankverbindungen und Zahlungsdaten.", personenbezogen=True),
    Datenkategorie("PERSONAL", "Personal, Zeiten & Lohndaten",
                   "Beschäftigtendaten, Zeiterfassung, Akkord und Lohnvorbereitung – nur an lokal betriebene "
                   "Anbieter.", personenbezogen=True, nur_lokal=True),
    Datenkategorie("DOKUMENTE", "Dokumente & E-Mails",
                   "Inhalte aus DMS und Postfach (externe, nicht vertrauenswürdige Eingaben).",
                   personenbezogen=True, nicht_vertrauenswuerdig=True),
]

NACH_CODE = {k.code: k for k in KATEGORIEN}
AUSWAHL = [(k.code, k.name) for k in KATEGORIEN]


def name(code):
    if code == TEST:
        return "Verbindungstest (keine ERP-Daten)"
    k = NACH_CODE.get(code)
    return k.name if k else code


def pruefen(codes):
    """Wirft ValueError bei unbekannten Kategorien (Programmierfehler des Aufrufers)."""
    unbekannt = [c for c in codes if c not in NACH_CODE and c != TEST]
    if unbekannt:
        raise ValueError(f"Unbekannte KI-Datenkategorie(n): {', '.join(unbekannt)}")
    return list(dict.fromkeys(codes))
