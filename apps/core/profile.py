"""Vordefinierte Berechtigungsprofile (Django-Gruppen) und ihre Standardrechte je Modul.

Anlage idempotent über ``profile_anlegen()`` (aufgerufen von ``erp_grunddaten`` und ``erp_profile``):
* Fehlende Profile werden mit allen Standardrechten angelegt.
* Bestehende Profile erhalten Standardrechte nur für Module, die für sie noch nie konfiguriert wurden
  (``GruppenProfil.bekannte_module``) – vom Administrator angepasste Rechte bleiben unangetastet.
* ``zuruecksetzen=True`` setzt die Rechte der Standardprofile vollständig auf die Vorgabe zurück
  (Mitglieder bleiben erhalten).
"""
from django.db import transaction

from .models import AKTION_CODES, GruppenProfil, Modul, Rolle
from .rechte import modulrechte_setzen, modulrechte_von, permissions_sicherstellen

L, A, AE, F, D = AKTION_CODES  # lesen, anlegen, aendern, freigeben, loeschen
ALLE = AKTION_CODES

# Sonderschlüssel: "*" = alle Module, "*-verwaltung" = alle außer Verwaltung, Lohndaten (akkord) und
# personenbezogenen Zeitdaten (zeitdaten), Umsatzsteuer-Meldungen (ustva, nur Buchhaltung/Leitung) und
# KI-Anbindung (ki: Einrichtung und Übermittlungsprotokoll mit Benutzernamen – Administrator, Leitung lesend).
# Der lesende KI-Assistent (assistent, P6 B2) ist in „Nur Lesen" enthalten (Recht „lesen" = Assistent nutzen);
# das Anfrageprotokoll aller Benutzer (assistent: freigeben) haben nur Administrator und Leitung.
# Personal (P6 C1): personal, personal_entgelt und personal_unterlagen sind ebenfalls nicht in „*-verwaltung“
# enthalten. Vollzugriff hat das Profil „Personalverwaltung“; Leitung liest Akten und Entgelt, aber keine
# Personalunterlagen (Datensparsamkeit, gesondert vergeben).
# Qualifikationen (P6 C2): personenbezogen, daher ebenfalls nicht in „*-verwaltung". Personalverwaltung pflegt alles,
# Fertigungsleitung plant Schulungen und schließt sie ab, Qualitätsbeauftragter erfasst Nachweise, Leitung liest und
# gibt frei. Produktion, Terminal und Hallenmonitor erhalten kein Recht: sie sehen nur den eigenen Hinweis am Terminal
# bzw. die anonyme Abdeckung im Monitor-Widget.
# Schichtplanung (P6 C3): Pläne enthalten personenbezogene Einsatzdaten, Abwesenheiten (Urlaub, Arbeitsunfähigkeit)
# sind besonders vertraulich und haben ein eigenes Recht „schichtplanung_abwesenheit". Beides nicht in „*-verwaltung".
# Fertigungsleitung plant, prüft und gibt frei, sieht aber keine Abwesenheitsarten (im Plan nur „abwesend");
# Personalverwaltung pflegt Abwesenheiten und hat Vollzugriff; Leitung liest und gibt frei. Alle Mitarbeitenden sehen
# ihren eigenen Dienstplan über „Mein Dienstplan" ohne Modulrecht.
# Lohnvorbereitung (P6 C4): Entgelt-, Stunden- und Fehlzeitdaten je Person, daher nicht in „*-verwaltung".
# Personalverwaltung bereitet vor und gibt frei (Vier-Augen-Prinzip innerhalb des Profils), Leitung liest und kann
# als zweite Person freigeben, Buchhaltung liest (Abstimmung mit dem Lohnbüro).
# MCP-Schnittstelle (P6 B3): externe KI-Clients lesen ERP-Daten mit den Rechten des gebundenen Benutzers, daher nicht
# in „*-verwaltung". Administrator verwaltet Zugänge (lesen + freigeben), Leitung sieht ihre eigenen Zugänge; das Recht
# „lesen" erhalten Client-Benutzer gezielt durch die Administration.
# Materialbereitstellung (P6 A5): Lagerist kommissioniert und hat Vollzugriff; Produktion und Fertigungsleitung legen
# Listen an, buchen Verbrauch/Rücklagerung und quittieren den Erhalt; Leitung liest und quittiert, Arbeitsvorbereitung
# und Einkauf lesen (Fehlteile). Über „*-verwaltung" lesen auch „Nur Lesen" und Leitung.
# Ausschussanalyse (P6 D1): Qualitätsbeauftragter hat Vollzugriff (Befunde abschließen, 8D anlegen, Fehlerkatalog);
# Fertigungsleitung erfasst, bearbeitet und schließt Befunde ab; Produktion erfasst und bearbeitet Befunde;
# Leitung liest und schließt ab, Arbeitsvorbereitung liest. Es gibt keine Auswertung je Person – Terminal,
# Hallenmonitor und Betriebsrat erhalten kein Recht. Über „*-verwaltung" liest auch „Nur Lesen".
# Werkzeugverwaltung (P6 D2): Fertigungsleitung und Instandhaltung haben Vollzugriff (inkl. Sperren/Ausmustern);
# Produktion und Lagerist reservieren, geben aus, setzen um und nehmen zurück; Arbeitsvorbereitung reserviert für
# Aufträge; Qualitätsbeauftragter liest, Leitung liest und sperrt/mustert aus. Terminal, Hallenmonitor und
# Betriebsrat erhalten kein Recht. Über „*-verwaltung" liest auch „Nur Lesen".
# Benachrichtigungen (P6 D3): Jeder sieht nur die eigene Zentrale; welche Hinweise erscheinen, bestimmen allein die
# Rechte in den Quellmodulen. Alle Fachprofile lesen und pflegen ihren persönlichen Status (gelesen, ausblenden,
# Einstellungen); Leitung und Administrator starten zusätzlich den Abgleich aller Benutzer. Terminal, Hallenmonitor
# (Kiosk-Benutzer) und Betriebsrat erhalten kein Recht; „Nur Lesen" liest über „*-verwaltung".
# Datenqualität (P6 D4): Befunde sieht nur, wer im Quellmodul (Stammdaten, Verwaltung, Postfach, Jobs, Fibu …) lesen
# darf; Integritätsbefunde (GoBD-Trigger, Hash-Ketten) zusätzlich nur mit Verwaltung-Leserecht oder „freigeben".
# Einkauf, Vertrieb, Fertigungsleitung, Qualität, Arbeitsvorbereitung, Lager, Buchhaltung und Personalverwaltung
# übernehmen, weisen zu und bearbeiten Befunde; Leitung und Administrator akzeptieren zusätzlich bewusste Ausnahmen.
# Terminal, Hallenmonitor und Betriebsrat erhalten kein Recht; „Nur Lesen" liest über „*-verwaltung".
# Szenarioplanung (P6 D5): Leitung rechnet, schließt ab und verwirft Szenarien (lesen/ändern/freigeben);
# Fertigungsleitung und Arbeitsvorbereitung legen Szenarien an und rechnen sie (lesen/ändern); Einkauf, Vertrieb,
# Qualität, Lager und Buchhaltung lesen Ergebnisse. Produktion, Terminal, Hallenmonitor und Betriebsrat erhalten kein
# Recht; „Nur Lesen" liest über „*-verwaltung".
# Energie & Medien (P6 D6): Leitung und Fertigungsleitung erfassen, teilen auf, pflegen Medien/Messstellen und
# stornieren; Instandhaltung erfasst (Zählerablesungen) und pflegt Messstellen; Produktion erfasst und teilt auf;
# Arbeitsvorbereitung, Qualität und Buchhaltung lesen (Kalkulation, Nachweise). Einkauf, Vertrieb, Lager, Terminal,
# Hallenmonitor und Betriebsrat erhalten kein Recht (keine personenbezogenen Daten); „Nur Lesen" liest über
# „*-verwaltung".
# KI-Entwürfe & Aktionen (P6 B4): Leitung und Fertigungsleitung erzeugen Vorschläge und geben frei
# (lesen/anlegen/freigeben – freigeben zusätzlich nur mit dem Fachrecht im Zielmodul); Produktion, Instandhaltung,
# Qualität und Arbeitsvorbereitung erzeugen und reichen Vorschläge ein (lesen/anlegen). „Nur Lesen", Terminal,
# Hallenmonitor und Betriebsrat erhalten kein Recht (Modul bewusst nicht über „*-verwaltung").
PROFILE = {
    "Administrator": ("Vollzugriff auf alle Module inkl. Verwaltung von Benutzern, Gruppen und Rechten",
                      {"*": ALLE}),
    "Leitung": ("Geschäfts-/Bereichsleitung: liest alle Module inkl. Lohndaten, gibt Belege, Bestellungen, "
                "Zahlläufe und Fertigungsaufträge frei, voller Zugriff auf Berichte",
                {"*": [L], "reporting": ALLE, "belege": [L, F], "einkauf": [L, F], "vertrieb": [L, F],
                 "produktion": [L, F], "fibu_sepa": [L, F], "dms": [L, F], "verwaltung": [L], "qualitaet": [L, F],
                 "anlagen": [L, F], "projekte": ALLE, "workflows": ALLE, "zeiterfassung": ALLE,
                 "intercompany": [L, F], "druck": [L, A], "etiketten": [L, A], "rma": [L, AE, F],
                 "intrastat": [L, F], "paketversand": [L], "ustva": [L, F], "instandhaltung": [L, F],
                 "gefahrgut": [L, F], "preise": ALLE, "pruefmittel": [L, F],
                 "aenderungswesen": [L, F], "portale": [L], "vertraege": [L, F], "kalkulation": [L, F],
                 "hallenmonitor": [L, F], "schichtbuch": [L, F], "assistent": [L, F], "materialbereitstellung": [L, F],
                 "ausschuss": [L, F], "werkzeuge": [L, F],
                 "personal": [L], "personal_entgelt": [L], "personal_unterlagen": [], "qualifikationen": [L, F],
                 "schichtplanung": [L, F], "schichtplanung_abwesenheit": [L], "lohnvorbereitung": [L, F],
                 "mcp": [L], "benachrichtigungen": [L, AE, F], "datenqualitaet": [L, AE, F], "szenarioplanung": [L, AE, F],
                 "energie": [L, A, AE, D],
                 "ki_aktionen": [L, A, F]}),
    "Sachbearbeiter Einkauf": ("Einkauf, Lieferanten- und Artikelpflege, Bestellungen",
                               {"stammdaten": [L, A, AE], "einkauf": ALLE, "wareneingang": [L, A], "lager": [L],
                                "belege": [L, A, AE, F], "reporting": [L], "dms": [L, A], "postfach": [L, A],
                                "qualitaet": ALLE, "projekte": [L], "workflows": [L], "druck": [L, A], "etiketten": [L, A],
                                "rma": [L], "intrastat": [L], "pruefmittel": ALLE,
                                "portale": [L, A, AE, F], "vertraege": [L, A, AE], "kalkulation": [L],
                                "engpassradar": [L], "materialbereitstellung": [L], "assistent": [L], "benachrichtigungen": [L, AE], "datenqualitaet": [L, AE], "szenarioplanung": [L]}),
    "Vertrieb": ("Kundenbetreuung, Angebote, Aufträge, Rechnungen",
                 {"stammdaten": [L, A, AE], "vertrieb": ALLE, "belege": [L, A, AE, F, D], "versand": [L],
                  "edi": ALLE, "shopapi": [L, A, AE], "lager": [L], "produktion": [L, A], "reporting": [L],
                  "dms": [L], "postfach": [L, A], "projekte": [L, A, AE], "workflows": [L], "druck": [L, A], "etiketten": [L, A],
                  "rma": [L, A, D], "intrastat": [L], "paketversand": [L, A], "gefahrgut": [L], "preise": [L],
                  "portale": [L, A, AE], "vertraege": [L, A, AE], "kalkulation": [L, A], "engpassradar": [L],
                  "assistent": [L], "benachrichtigungen": [L, AE], "datenqualitaet": [L, AE], "szenarioplanung": [L]}),
    "Produktion": ("Fertigungsaufträge, Rückmeldungen, Stücklisten, Arbeitspläne, Stempel-Terminal",
                   {"stammdaten": [L, A, AE], "produktion": ALLE, "bde": [L, A], "wareneingang": [L],
                    "lager": [L, A], "druck": [L, A], "etiketten": [L, A], "instandhaltung": [L, A],
                    "pruefmittel": [L, A], "aenderungswesen": [L, A], "kalkulation": [L],
                    "kennzahlen": [L], "hallenmonitor": [L], "schichtbuch": [L, A, AE], "engpassradar": [L],
                    "materialbereitstellung": [L, A, AE, F], "ausschuss": [L, A, AE], "werkzeuge": [L, A, AE],
                    "assistent": [L], "benachrichtigungen": [L, AE], "energie": [L, A],
                    "ki_aktionen": [L, A]}),
    "Fertigungsleitung": ("Meister/Fertigungsleitung: Produktion, Stempelkorrektur und Akkordauswertung",
                          {"stammdaten": [L, A, AE], "produktion": ALLE, "bde": ALLE, "akkord": ALLE,
                           "lager": [L, A], "wareneingang": [L], "einkauf": [L], "reporting": [L], "qualitaet": [L],
                           "zeiterfassung": [L, A, AE], "zeitdaten": [L], "druck": [L, A], "etiketten": [L, A],
                           "instandhaltung": ALLE, "pruefmittel": [L, A, AE],
                           "aenderungswesen": [L, F], "kennzahlen": [L], "hallenmonitor": ALLE,
                           "schichtbuch": ALLE, "engpassradar": [L], "materialbereitstellung": ALLE, "assistent": [L],
                           "ausschuss": [L, A, AE, F], "qualifikationen": [L, A, AE, F], "schichtplanung": ALLE,
                           "werkzeuge": [L, A, AE, F], "benachrichtigungen": [L, AE], "datenqualitaet": [L, AE], "szenarioplanung": [L, AE],
                           "energie": [L, A, AE, D],
                           "ki_aktionen": [L, A, F]}),
    "Instandhaltung": ("Instandhalter/Wartungsplanung: Wartungspläne, Wartungsaufträge, Störmeldungen, Zähler, "
                       "Ersatzteilentnahme, Werkzeuge und Vorrichtungen",
                       {"instandhaltung": ALLE, "werkzeuge": [L, A, AE, F], "stammdaten": [L], "lager": [L, A], "produktion": [L],
                        "anlagen": [L], "druck": [L, A], "etiketten": [L, A], "dms": [L, A],
                        "hallenmonitor": [L], "schichtbuch": [L, A, AE], "assistent": [L], "benachrichtigungen": [L, AE],
                         "energie": [L, A, AE],
                         "ki_aktionen": [L, A]}),
    "Gefahrgutbeauftragter": ("Gefahrgut/Gefahrstoffe: UN-Nummern und Gefahrgutdaten pflegen, Sicherheitsdatenblätter, "
                              "1000-Punkte-Prüfung, Beförderungspapiere, Gefahrgut-Freigaben der Dienstleister",
                              {"gefahrgut": ALLE, "stammdaten": [L], "lager": [L], "vertrieb": [L], "versand": [L],
                               "paketversand": [L], "dms": [L, A], "druck": [L, A], "etiketten": [L, A],
                               "reporting": [L], "benachrichtigungen": [L, AE]}),
    "Preisverantwortlicher": ("Verkaufspreise pflegen: Preislisten mit Gültigkeit und Staffeln, Rabattmatrix, "
                              "Kunden-/Artikelgruppen und Kundenpreise; liest Vertrieb und Belege",
                              {"preise": ALLE, "stammdaten": [L], "vertrieb": [L], "belege": [L], "reporting": [L], "benachrichtigungen": [L, AE]}),
    "Qualitätsbeauftragter": ("Qualitätsmanagement: Prüfmittel und Kalibrierung, 8D-Reports, Erstmusterprüfberichte, "
                              "Lieferanten- und Kundenreklamationen",
                              {"pruefmittel": ALLE, "qualitaet": ALLE, "rma": [L, AE], "stammdaten": [L],
                               "einkauf": [L], "wareneingang": [L], "lager": [L], "produktion": [L], "vertrieb": [L],
                               "dms": [L, A], "druck": [L, A], "etiketten": [L, A], "reporting": [L],
                               "aenderungswesen": [L, A], "kennzahlen": [L], "hallenmonitor": [L],
                               "schichtbuch": [L, A, AE], "assistent": [L], "qualifikationen": [L, A, AE],
                               "ausschuss": ALLE, "werkzeuge": [L], "benachrichtigungen": [L, AE], "datenqualitaet": [L, AE], "szenarioplanung": [L],
                               "energie": [L],
                               "ki_aktionen": [L, A]}),
    "Arbeitsvorbereitung": ("Arbeitsvorbereitung/Konstruktion: Stücklisten- und Arbeitsplanrevisionen über "
                            "Änderungsanträge (ECO) beantragen; Freigabe durch Fertigungsleitung bzw. Leitung",
                            {"aenderungswesen": [L, A, AE], "stammdaten": [L, A, AE], "produktion": [L],
                             "einkauf": [L], "lager": [L], "reporting": [L], "druck": [L, A], "dms": [L, A],
                             "kennzahlen": [L], "hallenmonitor": [L, A, AE], "engpassradar": [L], "materialbereitstellung": [L],
                             "ausschuss": [L], "werkzeuge": [L, A], "assistent": [L], "benachrichtigungen": [L, AE], "datenqualitaet": [L, AE], "szenarioplanung": [L, AE],
                             "energie": [L],
                             "ki_aktionen": [L, A]}),
    "Portalverwaltung": ("Kunden-/Lieferantenportal: Portalbenutzer anlegen, einladen, sperren, "
                         "Lieferantenbestätigungen übernehmen, Zugriffsprotokoll",
                         {"portale": ALLE, "stammdaten": [L], "vertrieb": [L], "einkauf": [L], "belege": [L],
                          "reporting": [L], "benachrichtigungen": [L, AE]}),
    "Vertragsverwaltung": ("Vertragsmanagement: Kunden-, Lieferanten- und sonstige Verträge anlegen, freigeben, "
                           "kündigen und verlängern, Fristenkalender, Vertragsdokumente im DMS",
                           {"vertraege": ALLE, "stammdaten": [L], "einkauf": [L], "vertrieb": [L], "dms": [L, A],
                            "workflows": [L], "reporting": [L], "benachrichtigungen": [L, AE]}),
    "Personalverwaltung": ("Personalabteilung: Personalakten, historisierte Vertrags- und Entgeltstände mit Freigabe, "
                           "Personalunterlagen und Fristen, Änderungsprotokoll, Abgleich mit dem Mitarbeiterstamm",
                           {"personal": ALLE, "personal_entgelt": ALLE, "personal_unterlagen": ALLE, "qualifikationen": ALLE,
                            "schichtplanung": ALLE, "schichtplanung_abwesenheit": ALLE, "lohnvorbereitung": ALLE,
                            "stammdaten": [L, A, AE], "kalkulation": [L], "zeiterfassung": [L], "reporting": [L], "benachrichtigungen": [L, AE], "datenqualitaet": [L, AE]}),
    "Terminal": ("Stempel-Terminal (Kiosk-Benutzer an der Fertigungsstation) und Störmeldung",
                 {"bde": [L, A], "instandhaltung": [L, A]}),
    "Hallenmonitor": ("Anzeige-Benutzer für Hallenmonitore (Kiosk-Bildschirm in der Fertigung): nur lesend, "
                      "ausschließlich die Quellmodule der Monitor-Widgets",
                      {"hallenmonitor": [L], "produktion": [L], "kennzahlen": [L], "lager": [L],
                       "instandhaltung": [L], "pruefmittel": [L]}),
    "Lagerist": ("Lagerbestand, Wareneingang inkl. Qualitätsprüfung und Versand",
                 {"stammdaten": [L], "lager": ALLE, "wareneingang": ALLE, "versand": ALLE, "einkauf": [L],
                  "belege": [L], "vertrieb": [L], "reporting": [L], "dms": [L, A], "qualitaet": [L, A],
                  "druck": [L, A], "etiketten": [L, A], "rma": [L, A], "paketversand": [L, A, D],
                  "instandhaltung": [L], "gefahrgut": [L, A], "pruefmittel": [L, A], "assistent": [L],
                  "materialbereitstellung": ALLE, "werkzeuge": [L, A, AE], "benachrichtigungen": [L, AE], "datenqualitaet": [L, AE], "szenarioplanung": [L]}),
    "Buchhaltung": ("Finanzbuchhaltung, Belegprüfung und Festschreibung",
                    {"stammdaten": [L, AE], "fibu": ALLE, "fibu_bank": ALLE, "fibu_mahnwesen": ALLE,
                     "fibu_sepa": ALLE, "fibu_abschluss": ALLE, "belege": [L, F], "reporting": [L], "lager": [L],
                     "einkauf": [L], "wareneingang": [L], "produktion": [L], "akkord": [L], "dms": ALLE, "qualitaet": [L],
                     "postfach": [L, A, AE], "anlagen": ALLE, "projekte": [L],
                     "workflows": [L], "intercompany": ALLE, "druck": [L, A], "etiketten": [L, A], "rma": [L],
                     "intrastat": ALLE, "ustva": ALLE, "portale": [L], "vertraege": [L], "kalkulation": ALLE,
                     "kennzahlen": [L], "assistent": [L], "lohnvorbereitung": [L], "benachrichtigungen": [L, AE], "datenqualitaet": [L, AE], "szenarioplanung": [L],
                     "energie": [L]}),
    "Nur Lesen": ("Lesezugriff auf alle Fachmodule (ohne Verwaltung, Lohndaten, personenbezogene Zeitdaten und "
                  "Personaldaten)",
                  {"*-verwaltung": [L]}),
    "Betriebsrat": ("Mitbestimmung (§ 80, § 87 BetrVG): anonymisierte Arbeitszeit-Auswertung, Betriebsvereinbarungen, "
                    "Zugriffs- und Löschprotokoll, Export – keine personenbezogenen Einzelauswertungen",
                    {"zeiterfassung": [L]}),
}


# nicht in „*-verwaltung“ enthalten (s. o.)
AUSGENOMMEN = ("verwaltung", "akkord", "zeitdaten", "ustva", "ki", "personal", "personal_entgelt",
               "personal_unterlagen", "qualifikationen", "schichtplanung", "schichtplanung_abwesenheit",
               "lohnvorbereitung", "mcp", "ki_aktionen")


def standardrechte(name, modul_codes):
    """Löst die Sonderschlüssel eines Profils gegen die vorhandenen Module auf → {modul: [aktionen]}."""
    vorgabe = PROFILE[name][1]
    rechte = {}
    if "*" in vorgabe:
        rechte = {code: list(vorgabe["*"]) for code in modul_codes}
    elif "*-verwaltung" in vorgabe:
        rechte = {code: list(vorgabe["*-verwaltung"]) for code in modul_codes if code not in AUSGENOMMEN}
    rechte.update({code: list(akt) for code, akt in vorgabe.items() if not code.startswith("*")})
    return {code: akt for code, akt in rechte.items() if code in modul_codes}


@transaction.atomic
def profile_anlegen(zuruecksetzen=False):
    """Legt die Standardprofile an bzw. ergänzt sie. Liefert (neu, ergänzt) als Zähler."""
    module = list(Modul.objects.all())
    permissions_sicherstellen(module)
    codes = [m.code for m in module]
    neu = ergaenzt = 0
    for name, (beschreibung, _) in PROFILE.items():
        gruppe, angelegt = Rolle.objects.get_or_create(name=name)
        profil, _ = GruppenProfil.objects.get_or_create(gruppe=gruppe, defaults={"beschreibung": beschreibung})
        vorgabe = standardrechte(name, codes)
        if angelegt or zuruecksetzen:
            modulrechte_setzen(gruppe, vorgabe)
            profil.bekannte_module = sorted(codes)
            neu += angelegt
            ergaenzt += not angelegt
        else:
            fehlend = [c for c in codes if c not in set(profil.bekannte_module)]
            if fehlend:
                aktuell = modulrechte_von(gruppe)
                for c in fehlend:
                    if c in vorgabe:
                        aktuell[c] = set(aktuell.get(c, set())) | set(vorgabe[c])
                modulrechte_setzen(gruppe, aktuell)
                profil.bekannte_module = sorted(set(profil.bekannte_module) | set(fehlend))
                ergaenzt += 1
        profil.standard = True
        profil.beschreibung = profil.beschreibung or beschreibung
        profil.save()
        if angelegt:  # neue Gruppe → Dashboard-Vorschlag gleich mit anlegen (Feature 14)
            dashboard_standards_anlegen(namen=[name])
    return neu, ergaenzt


# ------------------------------------------------------------------ Dashboard-Standards (Feature 14)
# Vorschlag je Profil: (Widget-Code, Größe). Jeder Benutzer sieht davon nur, wofür er Rechte hat.
PROFIL_DASHBOARDS = {
    "Administrator": [("kennzahlen", "gross"), ("op_ueberfaellig", "mittel"), ("umsatz_monat", "mittel"),
                      ("postfach_fehler", "klein"), ("dms_eingang", "mittel"), ("sepa_offen", "klein"),
                      ("hinweise", "gross"), ("favoriten", "gross"), ("module", "gross")],
    "Leitung": [("benachrichtigungen", "mittel"), ("umsatz_monat", "mittel"), ("op_ueberfaellig", "mittel"), ("umsatz_diagramm", "mittel"),
                ("op_altersstruktur", "mittel"), ("offene_bestellungen", "klein"), ("produktion", "mittel"),
                ("lager_unterschreitungen", "mittel"), ("lieferantenqualitaet", "mittel"), ("anlagen", "mittel"),
                ("projekte", "mittel"), ("meine_freigaben", "mittel"), ("arbzg_befunde", "mittel"),
                ("intercompany_salden", "mittel"), ("favoriten", "gross"), ("hinweise", "gross")],
    "Sachbearbeiter Einkauf": [("offene_bestellungen", "klein"), ("wareneingaenge_heute", "klein"),
                               ("schnellzugriff", "klein"), ("bestellvorschlaege", "mittel"),
                               ("lager_unterschreitungen", "mittel"), ("lieferantenqualitaet", "mittel"),
                               ("meine_freigaben", "mittel"), ("favoriten", "gross"), ("module", "gross")],
    "Vertrieb": [("umsatz_monat", "mittel"), ("schnellzugriff", "mittel"), ("umsatz_diagramm", "mittel"),
                 ("projekte", "mittel"), ("favoriten", "mittel"), ("letzte_belege", "gross"), ("module", "gross")],
    "Produktion": [("benachrichtigungen", "mittel"), ("produktion", "gross"), ("schnellzugriff", "mittel"), ("module", "gross")],
    "Fertigungsleitung": [("benachrichtigungen", "mittel"), ("produktion", "gross"), ("kapazitaetsauslastung", "mittel"),
                          ("lager_unterschreitungen", "mittel"), ("arbzg_befunde", "mittel"), ("hinweise", "mittel"), ("module", "gross")],
    "Qualitätsbeauftragter": [("benachrichtigungen", "mittel"), ("lieferantenqualitaet", "mittel"), ("hinweise", "gross"), ("favoriten", "mittel"),
                              ("module", "gross")],
    "Arbeitsvorbereitung": [("benachrichtigungen", "mittel"), ("produktion", "mittel"), ("hinweise", "gross"), ("favoriten", "mittel"),
                            ("module", "gross")],
    "Portalverwaltung": [("hinweise", "gross"), ("favoriten", "mittel"), ("module", "gross")],
    "Vertragsverwaltung": [("benachrichtigungen", "mittel"), ("hinweise", "gross"), ("meine_freigaben", "mittel"), ("favoriten", "mittel"),
                           ("module", "gross")],
    "Personalverwaltung": [("benachrichtigungen", "mittel"), ("hinweise", "gross"), ("favoriten", "mittel"), ("module", "gross")],
    "Terminal": [("module", "gross")],
    "Hallenmonitor": [("module", "gross")],
    "Lagerist": [("benachrichtigungen", "mittel"), ("wareneingaenge_heute", "klein"), ("offene_bestellungen", "klein"), ("schnellzugriff", "klein"),
                 ("lager_unterschreitungen", "gross"), ("lieferantenqualitaet", "mittel"), ("hinweise", "gross"),
                 ("module", "gross")],
    "Buchhaltung": [("op_ueberfaellig", "mittel"), ("op_altersstruktur", "mittel"), ("sepa_offen", "klein"),
                    ("dms_eingang", "mittel"), ("postfach_fehler", "klein"), ("anlagen", "mittel"),
                    ("intercompany_salden", "mittel"), ("meine_freigaben", "mittel"), ("hinweise", "gross"), ("favoriten", "gross"), ("letzte_belege", "gross")],
    "Nur Lesen": [("kennzahlen", "gross"), ("favoriten", "gross"), ("module", "gross")],
    "Betriebsrat": [("arbzg_befunde", "mittel"), ("favoriten", "mittel"), ("module", "gross")],
}


def dashboard_standards_anlegen(zuruecksetzen=False, namen=None):
    """Legt Rollen-Standard-Dashboards für die Profile an. Bestehende Standards bleiben unverändert, außer bei
    ``zuruecksetzen=True``. Liefert die Anzahl angelegter bzw. ersetzter Layouts."""
    from django.contrib.auth.models import Group

    from .models import DashboardLayout
    from .widgets import normalisieren

    anzahl = 0
    for gruppe in Group.objects.filter(name__in=namen or list(PROFIL_DASHBOARDS)):
        widgets = normalisieren(PROFIL_DASHBOARDS.get(gruppe.name, []))
        if zuruecksetzen:
            DashboardLayout.objects.update_or_create(gruppe=gruppe, defaults={"widgets": widgets})
            anzahl += 1
        elif not DashboardLayout.objects.filter(gruppe=gruppe).exists():
            DashboardLayout.objects.create(gruppe=gruppe, widgets=widgets)
            anzahl += 1
    return anzahl
