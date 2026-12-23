#!/usr/bin/env python3
"""Mobile Sichtprüfung (Feature 15): kritische Seiten bei 360 px und 768 px Breite auf horizontales Überlaufen,
Touch-Ziele unter 44 px und die mobile Navigationsleiste prüfen. Screenshots nach tests_ui/screenshots/mobil_*.png.

Aufruf (Server läuft, Demodaten geladen):
    python3 tests_ui/mobil_check.py [--basis http://127.0.0.1:8001] [--benutzer admin] [--passwort 'Admin!2026']
Rückgabe 0 = keine Überläufe, 1 = mindestens eine Seite läuft über.
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

from playwright.sync_api import sync_playwright

SCREENSHOTS = Path(__file__).resolve().parent / "screenshots"
BREITEN = (360, 768)

# Prüft Überlauf der Seite sowie sichtbare Bedienelemente unter 44 px (nur im Hauptbereich und in der Leiste)
PRUEFUNG = """() => {
  const doc = document.documentElement;
  const zuKlein = [];
  document.querySelectorAll("main a.btn, main button, main .form-control, main .form-select, .mobil-leiste a, .mobil-leiste button")
    .forEach(el => {
      const r = el.getBoundingClientRect(), st = getComputedStyle(el);
      if (!r.width || !r.height || st.visibility === "hidden" || el.closest("[hidden], .d-none, .collapse:not(.show), .modal")) return;
      if (r.height < 43.5) zuKlein.push((el.innerText || el.name || el.className).trim().slice(0, 40) + " (" + Math.round(r.height) + " px)");
    });
  const breit = [];
  if (doc.scrollWidth > doc.clientWidth + 1) {
    document.querySelectorAll("main *").forEach(el => {
      const r = el.getBoundingClientRect();
      if (r.right > doc.clientWidth + 1 && !el.closest(".table-responsive, .tabelle-scroll")) breit.push(el.tagName.toLowerCase() + "." + [...el.classList].slice(0, 3).join("."));
    });
  }
  const leiste = document.querySelector(".mobil-leiste");
  return {scrollWidth: doc.scrollWidth, clientWidth: doc.clientWidth, ueberlauf: doc.scrollWidth > doc.clientWidth + 1,
          breit: [...new Set(breit)].slice(0, 8), zuKlein: zuKlein.slice(0, 8),
          leiste: leiste ? getComputedStyle(leiste).display !== "none" : false};
}"""


def seiten(page, basis):
    """Kritische Pfade; IDs werden aus der Oberfläche gelesen, damit das Skript mit beliebigen Demodaten läuft."""
    liste = ["/", "/suche/?scan=1", "/suche/?q=TO-2026", "/freigaben/", "/produktion/terminal/", "/produktion/",
             "/produktion/rueckmeldungen/", "/produktion/akkord/", "/wareneingang/", "/versand/", "/versand/lvs/",
             "/fibu/bank/", "/reporting/cockpit/", "/offline/", "/produktion/kapazitaet/",
             "/produktion/kapazitaet/?raster=kw", "/produktion/kapazitaet/plantafel/",
             "/produktion/kapazitaet/kalender/", "/einkauf/disposition/", "/einkauf/prognosen/",
             "/qualitaet/", "/qualitaet/abweichungen/", "/qualitaet/abweichungen/neu/", "/qualitaet/bewertungen/",
             "/anlagen/", "/anlagen/neu/", "/anlagen/afa/", "/anlagen/spiegel/", "/anlagen/investitionen/",
             "/anlagen/investitionen/neu/", "/anlagen/klassen/", "/projekte/", "/projekte/?status=alle",
             "/projekte/gantt/", "/projekte/neu/", "/zeiterfassung/", "/zeiterfassung/befunde/",
             "/zeiterfassung/befunde/?zweck=ARBZG", "/zeiterfassung/korrekturen/?zweck=KLAERUNG&kette=1",
             "/zeiterfassung/meine-zeiten/", "/zeiterfassung/vereinbarungen/", "/zeiterfassung/vereinbarungen/neu/",
             "/zeiterfassung/protokoll/zugriffe/", "/zeiterfassung/protokoll/loeschlaeufe/",
             "/intercompany/", "/intercompany/gesellschaften/", "/intercompany/gesellschaften/neu/",
             "/intercompany/verrechnungen/", "/intercompany/verrechnungen/neu/", "/intercompany/austausch/",
             "/intercompany/abstimmungen/", "/intercompany/eliminierung/", "/intercompany/protokoll/",
             "/druck/", "/druck/drucker/", "/druck/drucker/neu/", "/druck/regeln/", "/druck/regeln/neu/",
             "/druck/auftraege/", "/druck/protokoll/",
             "/etiketten/", "/etiketten/formate/", "/etiketten/formate/neu/", "/etiketten/vorlagen/",
             "/etiketten/vorlagen/neu/", "/etiketten/protokoll/"]
    page.goto(basis + "/etiketten/vorlagen/")
    vorlagen = [h for h in page.locator('main a[href^="/etiketten/vorlagen/"]').evaluate_all(
        "els => els.map(e => e.getAttribute('href'))") if h.rstrip("/").split("/")[-1].isdigit()]
    liste += vorlagen[:1]  # Standardvorlage (schreibgeschützt)
    designer = page.locator('main a[href$="/designer/"]').first  # nur bei eigenen Vorlagen vorhanden
    if designer.count():
        href = designer.get_attribute("href")
        liste += [href.rsplit("designer/", 1)[0], href]
    page.goto(basis + "/stammdaten/artikel/")
    for href in page.locator('main a[href^="/stammdaten/artikel/"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
        teile = href.rstrip("/").split("/")
        nummer = next((t for t in teile if t.isdigit()), None)
        if nummer:
            liste.append(f"/etiketten/drucken/?kontext=ARTIKEL&ids={nummer}")
            break
    for start, muster in (("/einkauf/disposition/", "/einkauf/disposition/"), ("/einkauf/prognosen/", "/einkauf/prognosen/")):
        page.goto(basis + start)
        for href in page.locator(f'main a[href^="{muster}"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            href = href.split("?")[0]
            if href.rstrip("/").split("/")[-1].isdigit():
                liste.append(href)
                break
    page.goto(basis + "/qualitaet/")
    link = page.locator('main a[href^="/qualitaet/lieferant/"]').first
    if link.count():
        liste.append(link.get_attribute("href").split("?")[0])
    page.goto(basis + "/qualitaet/abweichungen/")
    for href in page.locator('main a[href^="/qualitaet/abweichungen/"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
        if href.rstrip("/").split("/")[-1].isdigit():
            liste += [href, href + "bearbeiten/"]
            break
    liste += ["/rma/", "/rma/neu/", "/rma/auswertung/"]
    page.goto(basis + "/rma/")
    for href in page.locator('main a[href^="/rma/"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
        if href.split("?")[0].rstrip("/").split("/")[-1].isdigit():
            liste.append(href.split("?")[0])  # Retouren-Detail mit Ablaufformularen
            break
    page.goto(basis + "/vertrieb/lieferscheine/")
    for href in page.locator('main a[href^="/vertrieb/lieferscheine/"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
        teil = href.split("?")[0].rstrip("/").split("/")[-1]
        if teil.isdigit():
            liste.append(f"/rma/neu/?lieferung={teil}")  # Antrag mit Lieferscheinpositionen
            break
    liste.append("/lager/inventur/")  # Inventur-Ausbau (B2): Liste, Detail, mobile Zählung, Bewertung, Protokoll
    page.goto(basis + "/lager/inventur/")
    for href in page.locator('main a[href^="/lager/inventur/"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
        teil = href.split("?")[0].rstrip("/").split("/")[-1]
        if teil.isdigit():
            basis_inv = f"/lager/inventur/{teil}/"
            liste += [basis_inv, basis_inv + "zaehlen/", basis_inv + "bewertung/", basis_inv + "protokoll/"]
            pos = page.goto(basis + basis_inv + "zaehlen/") and page.locator('main a[href*="?position="]')
            if pos and pos.count():
                liste.append(basis_inv + "zaehlen/" + pos.first.get_attribute("href"))  # Zählkarte mit Mengenfeld
            break
    # Zoll (C1): Sätze, CSV-Import, Kalkulationen inkl. Detail
    liste += ["/zoll/", "/zoll/saetze/", "/zoll/saetze/neu/", "/zoll/saetze/import/", "/zoll/kalkulationen/",
              "/zoll/kalkulationen/neu/"]
    for start in ("/zoll/saetze/", "/zoll/kalkulationen/"):
        page.goto(basis + start)
        for href in page.locator(f'main a[href^="{start}"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            if href.split("?")[0].rstrip("/").split("/")[-1].isdigit():
                liste.append(href.split("?")[0])
                break
    # Intrastat (C2): Übersicht, Meldungen inkl. Detail und Position, Einstellungen
    liste += ["/intrastat/", "/intrastat/meldungen/", "/intrastat/meldungen/neu/", "/intrastat/einstellungen/"]
    page.goto(basis + "/intrastat/meldungen/")
    for href in page.locator('main a[href^="/intrastat/meldungen/"]').evaluate_all(
            "els => els.map(e => e.getAttribute('href'))"):
        if href.rstrip("/").split("/")[-1].isdigit():
            liste.append(href)
            page.goto(basis + href)
            pos = page.locator('main a[href^="/intrastat/positionen/"]')
            if pos.count():
                liste.append(pos.first.get_attribute("href"))
            break
    # Paketversand (E1): Sendungen inkl. Detail, Erfassung aus dem Lieferschein, Dienstleister, Protokoll
    liste += ["/paketversand/", "/paketversand/?status=STORNIERT", "/paketversand/neu/",
              "/paketversand/dienstleister/", "/paketversand/protokoll/"]
    for start in ("/paketversand/", "/paketversand/?status=STORNIERT", "/paketversand/dienstleister/"):
        page.goto(basis + start)
        for href in page.locator('main a[href^="/paketversand/"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            href = href.split("?")[0]
            if href.rstrip("/").split("/")[-1].isdigit() and href not in liste:
                liste.append(href)  # Sendungs- bzw. Dienstleister-Detail
                break
    page.goto(basis + "/vertrieb/lieferscheine/")
    for href in page.locator('main a[href^="/vertrieb/lieferscheine/"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
        teil = href.split("?")[0].rstrip("/").split("/")[-1]
        if teil.isdigit():
            liste.append(f"/paketversand/neu/?lieferung={teil}")  # Erfassung mit Packstücken
            break
    # Umsatzsteuer-Meldungen (E2): Übersicht, Meldungen inkl. Detail, Zuordnungen, Protokoll, Einstellungen
    liste += ["/ustva/", "/ustva/meldungen/", "/ustva/meldungen/neu/", "/ustva/zuordnungen/", "/ustva/protokoll/",
              "/ustva/einstellungen/"]
    page.goto(basis + "/ustva/meldungen/")
    for href in page.locator('main a[href^="/ustva/meldungen/"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
        if href.split("?")[0].rstrip("/").split("/")[-1].isdigit():
            liste.append(href.split("?")[0])
            break
    # Instandhaltung (E3): Übersicht, mobile Störmeldung, Listen inkl. Auftrags-/Plandetail, Formulare, Protokoll
    liste += ["/instandhaltung/", "/instandhaltung/melden/", "/instandhaltung/stoermeldungen/",
              "/instandhaltung/auftraege/", "/instandhaltung/auftraege/neu/", "/instandhaltung/plaene/",
              "/instandhaltung/plaene/neu/", "/instandhaltung/zaehler/", "/instandhaltung/zaehler/neu/",
              "/instandhaltung/protokoll/"]
    for start, abfrage in (("/instandhaltung/auftraege/", "?status=offen"), ("/instandhaltung/auftraege/", "?status=ERLEDIGT"),
                           ("/instandhaltung/plaene/", "")):
        page.goto(basis + start + abfrage)
        for href in page.locator(f'main a[href^="{start}"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            href = href.split("?")[0]
            if href.rstrip("/").split("/")[-1].isdigit() and href not in liste:
                liste.append(href)
                break
    # Gefahrgut (E4): Übersicht, Stammdaten, SDB, Prüfung, Papiere, Freigaben, Protokoll
    liste += ["/gefahrgut/", "/gefahrgut/un/", "/gefahrgut/un/neu/", "/gefahrgut/un/import/", "/gefahrgut/artikel/",
              "/gefahrgut/artikel/neu/", "/gefahrgut/sdb/", "/gefahrgut/sdb/neu/", "/gefahrgut/lieferscheine/",
              "/gefahrgut/papiere/", "/gefahrgut/freigaben/", "/gefahrgut/protokoll/"]
    for start in ("/gefahrgut/papiere/", "/gefahrgut/lieferscheine/", "/gefahrgut/sdb/"):
        page.goto(basis + start)
        for href in page.locator('main a[href^="/gefahrgut/"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            href = href.split("?")[0]
            if href.rstrip("/").split("/")[-1].isdigit() and href not in liste and not href.endswith("pdf/"):
                liste.append(href)
                break
    # Preise (E5): Preisauskunft, Preislisten mit Staffeln, Rabattmatrix, Gruppen, Zuordnungen, Protokoll
    liste += ["/preise/", "/preise/listen/", "/preise/listen/neu/", "/preise/rabatte/", "/preise/rabatte/neu/",
              "/preise/gruppen/", "/preise/gruppen/kunde/neu/", "/preise/gruppen/kunde/zuordnungen/",
              "/preise/gruppen/artikel/zuordnungen/", "/preise/protokoll/"]
    page.goto(basis + "/preise/listen/")
    for href in page.locator('main a[href^="/preise/listen/"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
        href = href.split("?")[0]
        if href.rstrip("/").split("/")[-1].isdigit() and href not in liste:
            liste.append(href)
            break
    # Prüfmittel & Qualitätsdokumentation (E6): Übersicht, Prüfmittel, Kalibrierungen, 8D, Erstmuster, Protokoll
    liste += ["/pruefmittel/", "/pruefmittel/pruefmittel/", "/pruefmittel/pruefmittel/neu/",
              "/pruefmittel/kalibrierungen/", "/pruefmittel/8d/", "/pruefmittel/8d/neu/", "/pruefmittel/erstmuster/",
              "/pruefmittel/erstmuster/neu/", "/pruefmittel/protokoll/"]
    for start in ("/pruefmittel/pruefmittel/", "/pruefmittel/8d/", "/pruefmittel/erstmuster/"):
        page.goto(basis + start)
        for href in page.locator(f'main a[href^="{start}"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            href = href.split("?")[0]
            if href.rstrip("/").split("/")[-1].isdigit() and href not in liste:
                liste.append(href)
                break
    # Änderungswesen / ECO (E7): Übersicht, Anträge, Formular, Detail, Revisionen, Vergleich, Protokoll
    liste += ["/aenderungswesen/", "/aenderungswesen/antraege/", "/aenderungswesen/antraege/neu/",
              "/aenderungswesen/revisionen/", "/aenderungswesen/vergleich/", "/aenderungswesen/protokoll/"]
    for start in ("/aenderungswesen/antraege/", "/aenderungswesen/revisionen/"):
        page.goto(basis + start)
        for href in page.locator(f'main a[href^="{start}"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            href = href.split("?")[0]
            if href.rstrip("/").split("/")[-1].isdigit() and href not in liste:
                liste.append(href)
                if start == "/aenderungswesen/revisionen/":
                    page.goto(basis + href)  # Vergleich mit den vorbelegten Revisionen aus dem Vergleichsformular
                    liste += page.locator('main form[action="/aenderungswesen/vergleich/"]').evaluate_all(
                        "els => els.slice(0, 1).map(f => f.getAttribute('action') + '?' +"
                        " new URLSearchParams(new FormData(f)).toString())")
                break
    # Vertragsverwaltung (E9): Übersicht, Liste, Kalender, Formulare und – falls vorhanden – ein Vertrag
    liste += ["/vertraege/", "/vertraege/liste/", "/vertraege/kalender/", "/vertraege/kalender/?ansicht=faellig",
              "/vertraege/neu/", "/vertraege/arten/", "/vertraege/protokoll/"]
    page.goto(basis + "/vertraege/liste/")
    for href in page.locator('main a[href^="/vertraege/"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
        if href.rstrip("/").split("/")[-1].isdigit():
            liste += [href, href + "bearbeiten/", href + "version/1/"]
            break
    # Kunden-/Lieferantenportal (E8): interne Verwaltung …
    liste += ["/portale/", "/portale/benutzer/", "/portale/benutzer/neu/", "/portale/bestaetigungen/?status=",
              "/portale/protokoll/"]
    for start in ("/portale/benutzer/", "/portale/bestaetigungen/"):
        page.goto(basis + start + ("?status=" if start.endswith("bestaetigungen/") else ""))
        for href in page.locator(f'main a[href^="{start}"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            href = href.split("?")[0]
            if href.rstrip("/").split("/")[-1].isdigit() and href not in liste:
                liste += [href, href + "bearbeiten/"] if start == "/portale/benutzer/" else [href]
                break
    # … und das Portal selbst (eigene Sitzung, Cookie nur für /portal/): Anmeldeseiten ohne Anmeldung, danach als
    # Demo-Kunde aus portale_demodaten (Rolle „Kunde mit Buchhaltung“) die Kundenseiten
    liste += ["/portal/passwort-vergessen/"]
    page.goto(basis + "/portal/anmelden/")
    liste.append("/portal/anmelden/")
    page.fill("#id_email", "einkauf@mueller.example")
    page.fill("#id_passwort", "Portal!Demo2026")
    page.click("main form button.btn-primary")
    page.wait_for_load_state("load")
    if page.url.rstrip("/").endswith("/portal"):
        liste += ["/portal/", "/portal/belege/", "/portal/auftraege/", "/portal/offene-posten/"]
        for start in ("/portal/belege/", "/portal/auftraege/"):
            page.goto(basis + start)
            for href in page.locator(f'main a[href^="{start}"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
                href = href.split("?")[0]
                if href.rstrip("/").split("/")[-1].isdigit() and href not in liste:
                    liste.append(href)
                    break
    # Kalkulation (D1): Übersicht, Grundlagen, BAB inkl. Detail, Sätze, Kalkulationen inkl. Detail
    liste += ["/kalkulation/", "/kalkulation/grundlagen/", "/kalkulation/bab/", "/kalkulation/bab/neu/",
              "/kalkulation/saetze/", "/kalkulation/kalkulationen/", "/kalkulation/kalkulationen/neu/"]
    for start in ("/kalkulation/bab/", "/kalkulation/kalkulationen/"):
        page.goto(basis + start)
        for href in page.locator(f'main a[href^="{start}"]').evaluate_all(
                "els => els.map(e => e.getAttribute('href'))"):
            href = href.split("?")[0]
            if href.rstrip("/").split("/")[-1].isdigit():
                liste.append(href)
                break
    # Kennzahlen (A1): Übersicht mit Definitionen und Probeberechnung
    liste += ["/kennzahlen/", "/kennzahlen/?von=2026-01-01&bis=2026-12-31"]
    # Produktions-Dashboards (A2): Übersicht, Linien, Arbeitsanweisungen (Vollbild-Monitor hat eigenes Layout)
    liste += ["/hallenmonitor/", "/hallenmonitor/linien/", "/hallenmonitor/anweisungen/"]
    # Schichtübergabebuch (A3): Übersicht, Erfassung, Übergaben
    liste += ["/schichtbuch/", "/schichtbuch/eintraege/neu/", "/schichtbuch/uebergaben/",
              "/schichtbuch/uebergaben/neu/"]
    # Produktions-Engpassradar (A4): Übersicht (Standardzeitraum und mit Aufträgen ohne Befund)
    liste += ["/engpassradar/", "/engpassradar/?alle=on"]
    # Materialbereitstellung (A5): Bereitstelllisten, Fehlteilübersicht, Anlage
    liste += ["/materialbereitstellung/", "/materialbereitstellung/fehlteile/", "/materialbereitstellung/listen/neu/"]
    # Ausschuss- und Nacharbeitsanalyse (D1): Analyse, Rückmeldungen ohne Befund, Befunde, Fehlerkatalog
    liste += ["/ausschuss/", "/ausschuss/rueckmeldungen/?ohne_befund=on", "/ausschuss/befunde/",
              "/ausschuss/fehlerarten/"]
    # Werkzeugverwaltung (D2): Liste, Verfügbarkeit, Reservierungen, Protokoll, Anlage
    liste += ["/werkzeuge/", "/werkzeuge/verfuegbarkeit/", "/werkzeuge/reservierungen/", "/werkzeuge/protokoll/",
              "/werkzeuge/neu/"]
    # Benachrichtigungszentrale (D3): Hinweise, Einstellungen, Protokoll
    liste += ["/benachrichtigungen/", "/benachrichtigungen/einstellungen/", "/benachrichtigungen/protokoll/"]
    # Datenqualitäts-Cockpit (D4): Befunde, Prüfregeln, Prüfläufe, Protokoll
    liste += ["/datenqualitaet/", "/datenqualitaet/regeln/", "/datenqualitaet/laeufe/", "/datenqualitaet/protokoll/"]
    # Szenarioplanung (D5): Szenarien, Anlage, Protokoll
    liste += ["/szenarioplanung/", "/szenarioplanung/neu/", "/szenarioplanung/protokoll/"]
    # Energie & Medien (D6): Erfassungen, Erfassen, Auswertung, Medien, Messstellen, Protokoll
    liste += ["/energie/", "/energie/neu/", "/energie/neu/?art=ablesung", "/energie/auswertung/", "/energie/medien/",
              "/energie/messstellen/", "/energie/protokoll/"]
    # KI-Entwürfe & Aktionen (B4): Vorschläge, Protokoll, Erzeugen
    liste += ["/ki-aktionen/", "/ki-aktionen/protokoll/", "/ki-aktionen/neu/SCHICHTBUCH_EINTRAG/"]
    # KI-Anbindung (B1): Anbieterliste mit Kategorienmatrix, Erfassung, Übermittlungsprotokoll
    liste += ["/ki/", "/ki/anbieter/neu/", "/ki/protokoll/"]
    jahr = date.today().year  # Investitionen werden oft für das Folgejahr geplant
    for start, abfrage in (("/anlagen/", ""), ("/anlagen/investitionen/", f"?jahr={jahr}"),
                           ("/anlagen/investitionen/", f"?jahr={jahr + 1}"), ("/anlagen/afa/", "")):
        if start == "/anlagen/investitionen/" and any(p.startswith(start) and p[len(start):][:1].isdigit() for p in liste):
            continue
        page.goto(basis + start + abfrage)
        for href in page.locator(f'main a[href^="{start}"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            href = href.split("?")[0]
            if href.rstrip("/").split("/")[-1].isdigit():
                liste += [href, href + "bearbeiten/"] if start != "/anlagen/afa/" else [href]
                break
    page.goto(basis + "/projekte/?status=alle")
    for href in page.locator('main a[href^="/projekte/"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
        href = href.split("?")[0]
        if href.rstrip("/").split("/")[-1].isdigit():
            liste += [href, href + "bearbeiten/", href + "phasen/neu/", href + "buchungen/neu/"]
            break
    page.goto(basis + "/zeiterfassung/befunde/?zweck=ARBZG")
    link = page.locator('main a[href^="/zeiterfassung/mitarbeiter/"]').first
    if link.count():
        href = link.get_attribute("href").split("?")[0]
        liste += [href + "?zweck=KLAERUNG", href + "nachtragen/"]
    page.goto(basis + "/zeiterfassung/vereinbarungen/")
    for href in page.locator('main a[href^="/zeiterfassung/vereinbarungen/"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
        if href.rstrip("/").split("/")[-1].isdigit():
            liste.append(href)
            break
    for start in ("/intercompany/verrechnungen/", "/intercompany/abstimmungen/"):
        page.goto(basis + start)
        for href in page.locator(f'main a[href^="{start}"]').evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            if href.rstrip("/").split("/")[-1].isdigit():
                liste.append(href)
                break
    page.goto(basis + "/freigaben/")
    for muster in ("/versand/touren/", "/einkauf/bestellungen/"):
        link = page.locator(f'main a[href^="{muster}"]').first
        if link.count():
            liste.append(link.get_attribute("href"))
    page.goto(basis + "/wareneingang/")
    link = page.locator('main a[href*="/wareneingang/bestellung/"], main a[href*="/buchen/"]').first
    if link.count():
        liste.append(link.get_attribute("href"))
    page.goto(basis + "/produktion/kapazitaet/plantafel/")
    link = page.locator('main a[href*="/umplanen/"]').first
    if link.count():
        liste.append(link.get_attribute("href").split("?")[0])
    return liste


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--basis", default="http://127.0.0.1:8001")
    ap.add_argument("--benutzer", default="admin")
    ap.add_argument("--passwort", default="Admin!2026")
    a = ap.parse_args()
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    ergebnisse, fehler = [], 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for breite in BREITEN:
            ctx = browser.new_context(viewport={"width": breite, "height": 800}, is_mobile=breite < 768,
                                      has_touch=True, device_scale_factor=1, locale="de-DE")
            page = ctx.new_page()
            page.goto(a.basis + "/anmelden/")
            page.fill("#id_username", a.benutzer)
            page.fill("#id_password", a.passwort)
            page.click("main form button")
            page.wait_for_load_state("load")
            for pfad in seiten(page, a.basis):
                antwort = page.goto(a.basis + pfad)
                page.wait_for_timeout(400)  # Diagramme und erp-mobil.js
                r = page.evaluate(PRUEFUNG)
                r.update(pfad=pfad, breite=breite, status=antwort.status if antwort else None)
                name = "mobil_%d_%s.png" % (breite, pfad.strip("/").replace("/", "_").replace("?", "_").replace("=", "-") or "dashboard")
                page.screenshot(path=str(SCREENSHOTS / name), full_page=True)
                if r["ueberlauf"] or (r["status"] or 500) >= 400:
                    fehler += 1
                ergebnisse.append(r)
                print(f"{breite:>4} px {r['status']} {'ÜBERLAUF' if r['ueberlauf'] else 'ok':8} "
                      f"Leiste={'ja' if r['leiste'] else 'nein'} {pfad}"
                      + (f"  breit: {r['breit']}" if r["breit"] else "")
                      + (f"  <44px: {r['zuKlein']}" if r["zuKlein"] else ""))
            ctx.close()
        browser.close()
    (SCREENSHOTS / "mobil_ergebnis.json").write_text(json.dumps(ergebnisse, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{len(ergebnisse)} Seitenaufrufe, {fehler} mit Überlauf oder Fehlerstatus")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
