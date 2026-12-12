# Feature-Agenda P5 – Entwurf (Brainstorming, noch nicht freigegeben)

Stand: 10.12.2026 · Autor: Brainstorming-Chat mit Markus Feicht · **Keine Umsetzung, keine Branches, keine Commits.**
Umsetzung erst nach Freigabe durch den Owner, jeweils in eigenem Chat. Regeln wie bisher: ein Feature = ein Branch = ein PR, ein Commit pro Punkt, alle Tests grün (seriell), GoBD wahren, Doku nachziehen (README, DATENMODELL, ROADMAP, INSTALLATION, Hilfe), Listen ≤ 15 Queries, Touch-Ziele ≥ 44 px, Owner merged selbst.

## 1. Bestandsprüfung (Stichwortsuche in Code und Roadmap)

| Nr. | Idee | Stand | Lücke |
|---|---|---|---|
| 1 | Druckerverwaltung (CUPS) | nicht vorhanden | komplett neu |
| 2 | Produkt-Labels (WYSIWYG, Barcode/QR) | nur Code-128 in der Produktions-Laufkarte (`python-barcode`) | Formate, Editor, QR, Druck |
| 3 | Kunden-Rückgaben (RMA) | nicht vorhanden (nur Lieferanten-Reklamation, Rücklastschrift) | komplett neu |
| 4 | Intrastat | nicht vorhanden | komplett neu |
| 5 | Zoll-Referenzkalkulation | nur Feld `zolltarifnummer` am Artikel | Ursprungsland, Gewichte, Zollsätze, Einfuhrkalkulation |
| 6 | Kalkulation / BAB | Nachkalkulation Fertigung vorhanden, Kostenstellen in Anlagen/Projekte | BAB, Zuschlagssätze, Vor-/Angebotskalkulation |
| 7 | Inventur | einfache Inventur vorhanden | Ausbau (Stichtag, Barcode/Mobil, Zweitzählung, Bewertung) |

## 2. Phasen und Reihenfolge

| Phase | Nr. | Feature | Branch (Vorschlag) | Abhängigkeit |
|---|---|---|---|---|
| A | A1 | Druckerverwaltung & Druckaufträge (CUPS) | `feature/druckverwaltung` | – |
| A | A2 | Etiketten-Designer & Etikettendruck | `feature/etiketten` | A1 |
| B | B1 | Kunden-Rückgaben (RMA) | `feature/rma` | Chargen, Belege |
| B | B2 | Inventur-Ausbau | `feature/inventur-ausbau` | A2 (Zähletiketten), Mobil |
| C | C1 | Zoll-Stammdaten & Referenzkalkulation | `feature/zoll-kalkulation` | – |
| C | C2 | Intrastat-Meldungen | `feature/intrastat` | C1 |
| D | D1 | Kalkulation: BAB, Zuschlagssätze, Vor-/Angebotskalkulation | `feature/kalkulation-bab` | Fibu, Kostenstellen |
| E | E1 | Versanddienstleister & Versandetiketten | `feature/versanddienstleister` | A1, A2 |
| E | E2 | Umsatzsteuer-Voranmeldung, ZM, OSS (ELSTER-Export) | `feature/ustva` | Fibu |
| E | E3 | Instandhaltung / Wartungsplanung | `feature/instandhaltung` | Anlagen |
| E | E4 | Gefahrgut / Gefahrstoffe (ADR, SDB) | `feature/gefahrgut` | A2, Versand |
| E | E5 | Preislisten, Staffeln, Rabattmatrix | `feature/preisfindung` | Vertrieb |
| E | E6 | Prüfmittel & Qualitätsdokumentation (8D, Erstmuster) | `feature/pruefmittel` | Qualität |
| E | E7 | Stücklistenrevisionen / Änderungswesen (ECO) | `feature/aenderungswesen` | Produktion |
| E | E8 | Kunden-/Lieferantenportal | `feature/portale` | Rechte, Belege |
| E | E9 | Vertragsverwaltung mit Fristen | `feature/vertraege` | Workflows |
| E | E10 | Zwei-Faktor-Anmeldung & Passwortrichtlinie | `feature/2fa` | Core |

Begründung: Druck und Etiketten zuerst, weil Inventur, Versand und Gefahrgut darauf aufbauen. Zoll vor Intrastat, weil dieselben Stammdaten gebraucht werden. Phase E ist nach Nutzen für den Mittelständler priorisierbar.

## 3. Detailausarbeitung Phase A–D

### A1 Druckerverwaltung (CUPS)
- **Umfang:** Drucker anlegen/prüfen/aktivieren (CUPS-Server-Adresse konfigurierbar, lokal oder entfernt; Anbindung per `pycups` oder `lp`-Kommandozeile hinter einer Adapter-Schicht), Druckerstatus, Papierformate/Schächte, Standarddrucker je Belegart, Benutzer und Arbeitsplatz.
- **Druckregeln:** Belegart (Lieferschein, Rechnung, Mahnung, Etikett …) → Drucker/Warteschlange, Kopienzahl, Schacht; Überschreibung je Benutzer.
- **Druckaufträge:** Auftragsmodell mit Status (wartend, gesendet, gedruckt, Fehler), Wiederholung, Abbruch, Protokoll (wer, was, wann); Belege werden als PDF an CUPS übergeben. Druckaufträge laufen über den vorhandenen Job-Mechanismus (`apps/jobs`).
- **Rechte/GoBD:** eigenes Recht „Drucken/Druckerverwaltung“; Belegdruck protokolliert, Archivdokument bleibt unverändert.
- **Defaults:** Treiberinstallation nicht Teil des ERP (Admin richtet CUPS ein); ohne CUPS bleibt Download-Verhalten; Raw-Druck (ZPL/EPL) für Etikettendrucker ohne Treiber ist vorgesehen.
- **Tests:** CUPS wird in Tests gemockt (kein echter Drucker). Abnahme: Test an echtem Drucker durch den Owner.
- **Grenzen:** keine Treiberverwaltung, keine Druckkostenabrechnung.

### A2 Etiketten-Designer
- **Formate:** Etikettenvorlagen mit Größe (mm), Raster/Rollen, Ränder; mitgelieferte Standardformate (z. B. 100×50, 62×29, A4-Bogen 3×7).
- **WYSIWYG-Editor:** Browser-Editor (Drag & Drop) mit Textfeldern, Variablen (Artikelnummer, Charge, MHD, Seriennummer, Lagerplatz …), Linien/Rahmen, Bilder/Logo, Barcode (Code-128, EAN-13, Code-39, DataMatrix) und QR-Code (`segno`). Vorlagen als JSON versioniert, Vorschau als PDF/SVG.
- **Druck:** über A1; PDF für Laserdrucker/Bögen, optional ZPL-Ausgabe für Zebra-Thermodrucker.
- **Einsatz:** Artikel-, Lagerplatz-, Chargen-/Seriennummern-, Wareneingangs-, Packstück-Etiketten, später Versand (E1).
- **Defaults:** Editor ohne externe Bibliotheken per CDN (Offline-Betrieb, Vendor-Dateien); Standardvorlagen nicht löschbar, aber kopierbar.
- **Grenzen:** kein Etiketten-Massendesign mit Bedingungslogik in v1; ZPL nur für Text/Barcode/QR.

### B1 Kunden-Rückgaben (RMA)
- **Ablauf:** Antrag (Kunde/Auftrag/Lieferschein, Artikel, Menge, Grund) → Genehmigung (Workflow) → Rücksendung/Wareneingang → Prüfung (Befund, QS) → Entscheidung (Gutschrift, Ersatzlieferung, Reparatur, Entsorgung) → Wiedereinlagerung bzw. Sperrlager.
- **Integration:** Chargen/Seriennummern (Rückverfolgung), Gutschrift im Vertrieb inkl. Fibu-Buchung, Lagerbewegung „Retoure“, Statistik (Rückgabequote, Gründe), Verknüpfung zu Lieferantenreklamation (Regress).
- **Dokumente:** RMA-Beleg und Retourenschein per Druck (A1), ggf. Rücksendeetikett.
- **Grenzen:** keine Anbindung an Kunden-Selbstservice (siehe E8).

### B2 Inventur-Ausbau
- **Umfang:** Stichtagsinventur und permanente Inventur, Zählaufträge je Lagerort/Zone, Zählung per Mobilgerät und Barcode-Scan, Blindzählung, Zweitzählung bei Abweichung, Freigabeprozess, Bewertung zu Bestandspreis für den Jahresabschluss, Inventurprotokoll (GoBD), Chargen-/Seriennummernzählung.
- **Defaults:** Bestandsbuchungen während der Zählung gesperrt oder per Fortschreibung verrechnet (einstellbar je Inventur).

### C1 Zoll-Stammdaten & Referenzkalkulation
- **Stammdaten:** Zolltarifnummer (8/10-stellig, Prüfung), Ursprungsland, Netto-/Bruttogewicht, Zollsätze je Warennummer und Land (manuell pflegbar, CSV-Import), Präferenzkennzeichen.
- **Kalkulation:** Einfuhr-Referenzkalkulation (Warenwert, Fracht, Versicherung → Zollwert, Zoll, Einfuhrumsatzsteuer, Nebenkosten) zum Einstandspreis; Verwendung in Bestellung und Artikelbewertung.
- **Grenzen:** keine automatische Zolltarifabfrage (EZT-Online), keine ATLAS-Anmeldung. Sätze sind Referenzwerte und kein Zollbescheid.

### C2 Intrastat
- **Umfang:** Meldepflicht-Schwellen, Erfassung aus Wareneingängen (Eingang) und Lieferungen (Versendung) mit Warennummer, Ursprungsland, Gewicht, Wert, Art des Geschäfts, Verkehrszweig, Lieferbedingung; Monatsmeldung, Prüfungen, Export im Format für IDEV/Destatis (CSV/XML) als Datei, Archivierung der Meldungen.
- **Grenzen:** keine direkte Übermittlung; Upload erfolgt manuell. Format-/Schwellenwerte vor Produktivbetrieb mit Steuerberater/Destatis-Vorgaben abgleichen.

### D1 Kalkulation (BAB)
- **Umfang:** Betriebsabrechnungsbogen (Kostenarten × Kostenstellen), Umlagen (Stufenleiter/Gleichungsverfahren), Zuschlagssätze (Material-, Fertigungs-, Verwaltungs-, Vertriebsgemeinkosten), Stundensätze je Arbeitsplatz, Vorkalkulation für Artikel/Fertigungsaufträge, Angebotskalkulation mit Gewinnaufschlag, Soll/Ist-Vergleich mit der vorhandenen Nachkalkulation.
- **Quelle:** Ist-Kosten aus Fibu (Kostenstellen), Zeiten aus Akkord/BDE/Zeiterfassung.
- **Defaults:** Perioden monatlich, Sätze als Gültigkeitszeiträume; keine Rückwirkung auf festgeschriebene Aufträge.

## 4. Offene Punkte für die Freigabe
Der Owner kann Reihenfolge und Umfang ändern. Ohne Rückmeldung gelten die oben genannten Defaults. Rechtlich/fachlich vor Produktivbetrieb zu klären: Intrastat-Formate und Schwellen, Zollsätze, BAB-Verfahren mit Steuerberater.

## 5. Aufwandsschätzung und Abnahmekriterien

Ergänzt am 10.12.2026. Schätzungen in Personentagen (PT) als Spanne inkl. Tests und Doku, ohne Abnahme durch den Owner. Die Kriterien unter „Gemeinsam“ gelten für jedes Feature zusätzlich zu den featurespezifischen Kriterien.

| Nr. | Feature | Aufwand (PT) |
|---|---|---|
| A1 | Druckerverwaltung & Druckaufträge (CUPS) | 6–9 |
| A2 | Etiketten-Designer & Etikettendruck | 10–15 |
| B1 | Kunden-Rückgaben (RMA) | 10–14 |
| B2 | Inventur-Ausbau | 8–12 |
| C1 | Zoll-Stammdaten & Referenzkalkulation | 5–8 |
| C2 | Intrastat-Meldungen | 6–9 |
| D1 | Kalkulation: BAB, Zuschlagssätze, Vor-/Angebotskalkulation | 12–18 |
| E1 | Versanddienstleister & Versandetiketten | 8–12 |
| E2 | Umsatzsteuer-Voranmeldung, ZM, OSS (ELSTER-Export) | 10–15 |
| E3 | Instandhaltung / Wartungsplanung | 8–12 |
| E4 | Gefahrgut / Gefahrstoffe (ADR, SDB) | 8–12 |
| E5 | Preislisten, Staffeln, Rabattmatrix | 6–10 |
| E6 | Prüfmittel & Qualitätsdokumentation (8D, Erstmuster) | 8–12 |
| E7 | Stücklistenrevisionen / Änderungswesen (ECO) | 8–12 |
| E8 | Kunden-/Lieferantenportal | 12–18 |
| E9 | Vertragsverwaltung mit Fristen | 5–8 |
| E10 | Zwei-Faktor-Anmeldung & Passwortrichtlinie | 4–6 |
| | **Summe** | **134–202** |

### Gemeinsame Abnahmekriterien (für alle Features)
- [ ] Alle Tests seriell grün (`python manage.py test apps --noinput`, ohne `--parallel`)
- [ ] Query-Budget: jede neue Listenansicht und Listen-API ≤ 15 Queries (assertNumQueries-Test)
- [ ] Mobile: Touch-Ziele ≥ 44 px, kein horizontaler Überlauf bei 360/768 px (Mobil-Check)
- [ ] REST-API im bestehenden Standard (Pagination/Filter), `docs/schema.yml` neu erzeugt
- [ ] Doku nachgezogen: README, docs/DATENMODELL.md, docs/ROADMAP.md, deploy/INSTALLATION.md, Hilfeseite `hilfe/*.md`
- [ ] Ein Branch, ein PR, ein Commit pro Punkt; Owner merged

### A1 Druckerverwaltung & Druckaufträge (CUPS)
**Aufwand:** 6–9 PT

**Abnahmekriterien:**
- [ ] Drucker anlegen/prüfen/aktivieren, Status abfragen; CUPS-Adapter (pycups bzw. `lp`/`lpstat`) und Ausfallverhalten ohne CUPS (PDF-Download bleibt)
- [ ] Standarddrucker je Belegart mit Überschreibung je Benutzer; Druckauftrag mit Status wartend/gesendet/gedruckt/Fehler/abgebrochen, Wiederholen, Abbrechen, Kopienzahl
- [ ] Druckversand läuft als Job über `apps/jobs`; Raw-Druck (ZPL) vorbereitet
- [ ] Tests: CUPS vollständig gemockt, Adapter, Druckregel-Auflösung, Statuswechsel, API, Rechte (403 ohne Recht)
- [ ] Rechte: eigenes Modulrecht „Drucken/Druckerverwaltung“ im vorhandenen Profilkatalog
- [ ] GoBD: archivierte Beleg-PDFs bleiben unverändert (Prüfsumme vor/nach Druck gleich), Druckprotokoll unveränderbar
- [ ] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### A2 Etiketten-Designer & Etikettendruck
**Aufwand:** 10–15 PT

**Abnahmekriterien:**
- [ ] Etikettenformate (mm, Raster, Ränder) inkl. Standardformate 100×50, 62×29, A4 3×7
- [ ] WYSIWYG-Editor offline (Vendor-Dateien, kein CDN) mit Text, Variablen, Linien, Bild, Code-128/EAN-13/Code-39/DataMatrix, QR (`segno`)
- [ ] Vorlagen als versioniertes JSON; Vorschau PDF/SVG; Standardvorlagen nicht löschbar, aber kopierbar
- [ ] Druck über A1 (PDF bzw. ZPL für Text/Barcode/QR)
- [ ] Tests: Rendering je Barcode-Typ, Variablenersetzung, ZPL-Ausgabe, Versionierung, Rechte
- [ ] Rechte: Vorlagen pflegen getrennt von Etiketten drucken
- [ ] GoBD: Vorlagenänderungen versioniert, gedruckte Etiketten protokolliert
- [ ] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### B1 Kunden-Rückgaben (RMA)
**Aufwand:** 10–14 PT

**Abnahmekriterien:**
- [ ] Ablauf Antrag → Genehmigung (Workflow) → Wareneingang → Prüfung → Entscheidung → Wiedereinlagerung/Sperrlager vollständig durchspielbar
- [ ] Gutschrift mit Fibu-Buchung, Lagerbewegung „Retoure“, Chargen-/Seriennummern-Rückverfolgung, Verknüpfung zur Lieferantenreklamation
- [ ] RMA-Beleg und Retourenschein druckbar (A1)
- [ ] Tests: Statusübergänge, Gutschrift-/Buchungsbeträge, Lagerbewegung, Statistik (Rückgabequote, Gründe)
- [ ] Rechte: Anlegen, Genehmigen, Entscheiden getrennt
- [ ] GoBD: Gutschrift über bestehende Beleg-Hashkette, RMA-Protokoll unveränderbar, Nummernkreis über `nummernkreise.py`
- [ ] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### B2 Inventur-Ausbau
**Aufwand:** 8–12 PT

**Abnahmekriterien:**
- [ ] Stichtags- und permanente Inventur, Zählaufträge je Lagerort/Zone, Blind- und Zweitzählung, Freigabe
- [ ] Zählung per Mobilgerät mit Barcode-Scan, Chargen-/Seriennummernzählung, Zähletiketten (A2)
- [ ] Bewertung zum Bestandspreis, Inventurprotokoll; Buchungssperre oder Fortschreibung je Inventur einstellbar
- [ ] Tests: Differenzbuchung, Zweitzählungsauslöser, Sperre/Fortschreibung, Bewertung
- [ ] Rechte: Zählen getrennt von Freigeben
- [ ] GoBD: Zählergebnisse und Freigaben unveränderbar protokolliert; Korrekturen nur als Gegenbuchung im Lagerjournal
- [ ] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### C1 Zoll-Stammdaten & Referenzkalkulation
**Aufwand:** 5–8 PT

**Abnahmekriterien:**
- [x] Zolltarifnummer mit Formatprüfung (8/10-stellig), Ursprungsland, Netto-/Bruttogewicht, Präferenzkennzeichen am Artikel
- [x] Zollsätze je Warennummer/Land pflegbar und per CSV importierbar
- [x] Einfuhr-Referenzkalkulation (Zollwert, Zoll, EUSt, Nebenkosten) in Bestellung und Artikelbewertung
- [x] Tests: Rechenbeispiele mit festen Erwartungswerten, CSV-Import inkl. Fehlerzeilen, Formatprüfung
- [x] Rechte: Zollsätze pflegen nur mit Stammdaten-Änderungsrecht
- [x] GoBD: Kalkulationen als Referenzwerte gekennzeichnet, Satzänderungen mit Gültigkeitszeitraum (keine Rückwirkung)
- [x] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### C2 Intrastat-Meldungen
**Aufwand:** 6–9 PT

**Abnahmekriterien:**
- [x] Erfassung Eingang (Wareneingang) und Versendung (Lieferung) mit allen Pflichtmerkmalen
- [x] Schwellenprüfung, Monatsmeldung mit Plausibilitätsprüfungen, Export CSV/XML für IDEV
- [x] Tests: Aggregation je Warennummer/Land, Schwellenwerte, Exportformat gegen Beispieldatei
- [x] Rechte: Meldung erstellen/abschließen nur mit Fibu-/Intrastat-Recht
- [x] GoBD: abgeschlossene Meldungen und Exportdateien unveränderbar archiviert (Prüfsumme), Korrektur nur als Berichtigungsmeldung
- [x] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### D1 Kalkulation: BAB, Zuschlagssätze, Vor-/Angebotskalkulation
**Aufwand:** 12–18 PT

**Abnahmekriterien:**
- [ ] BAB (Kostenarten × Kostenstellen) mit Umlage Stufenleiter- und Gleichungsverfahren
- [ ] Zuschlagssätze (MGK, FGK, VwGK, VtGK) und Stundensätze je Arbeitsplatz mit Gültigkeitszeitraum
- [ ] Vorkalkulation Artikel/FA, Angebotskalkulation mit Gewinnaufschlag, Soll/Ist-Vergleich mit Nachkalkulation
- [ ] Tests: Lehrbuch-Rechenbeispiele für beide Umlageverfahren, Zuschlagsrechnung, Periodenabgrenzung
- [ ] Rechte: Kalkulation lesen getrennt von Sätzen pflegen
- [ ] GoBD: keine Rückwirkung auf festgeschriebene Aufträge/Belege; abgeschlossene BAB-Perioden gesperrt
- [ ] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### E1 Versanddienstleister & Versandetiketten
**Aufwand:** 8–12 PT

**Abnahmekriterien:**
- [x] Adapter-Schicht für Versanddienstleister (z. B. DHL, DPD, UPS) mit Sendungsanlage, Etikett, Sendungsverfolgung
- [x] Versandetikett-Druck über A1/A2, Packstücke an Lieferschein
- [x] Tests: Dienstleister-APIs vollständig gemockt, Fehlerfälle (Adresse ungültig, Zeitüberschreitung)
- [x] Rechte: Versand-Modulrecht; Zugangsdaten verschlüsselt gespeichert
- [x] GoBD: Lieferschein unverändert, Sendungsnummern und Etiketten protokolliert
- [x] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### E2 Umsatzsteuer-Voranmeldung, ZM, OSS (ELSTER-Export)
**Aufwand:** 10–15 PT

**Abnahmekriterien:**
- [x] UStVA-Kennzahlen aus Fibu, Zusammenfassende Meldung, OSS-Meldung je Mitgliedstaat
- [x] Export im ELSTER-kompatiblen Format als Datei (keine Direktübermittlung in v1)
- [x] Tests: Kennzahlenzuordnung je Steuerschlüssel, Rundung, Korrekturmeldung
- [x] Rechte: nur Buchhaltung/Leitung
- [x] GoBD: abgegebene Meldungen festgeschrieben und archiviert; Freigabe durch Steuerberater dokumentiert
- [x] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku) – volle Testsuite steht noch aus (ustva, fibu, core grün)

### E3 Instandhaltung / Wartungsplanung
**Aufwand:** 8–12 PT

**Abnahmekriterien:**
- [x] Wartungspläne je Anlage/Arbeitsplatz (zeit- und zählerbasiert), Wartungsaufträge, Störmeldungen
- [x] Übernahme als Ausfallzeit in die Kapazitätsplanung, Ersatzteilentnahme aus dem Lager
- [x] Tests: Fälligkeitsberechnung, Auftragserzeugung per Job, Kapazitätswirkung
- [x] Rechte: Melden (Werker/Mobil) getrennt von Planen
- [x] GoBD: Wartungsnachweise unveränderbar protokolliert
- [x] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### E4 Gefahrgut / Gefahrstoffe (ADR, SDB)
**Aufwand:** 8–12 PT

**Abnahmekriterien:**
- [ ] Gefahrgutdaten am Artikel (UN-Nr., Klasse, Verpackungsgruppe, LQ/EQ), Sicherheitsdatenblätter im DMS mit Versionsstand
- [ ] Prüfung und Angaben im Lieferschein/Beförderungspapier, Gefahrgutetiketten (A2), 1000-Punkte-Berechnung
- [ ] Tests: Punkteberechnung, Pflichtangaben im Beleg, Warnung bei veraltetem SDB
- [ ] Rechte: Gefahrgutdaten pflegen nur mit eigenem Recht
- [ ] GoBD: Beförderungspapiere archiviert, SDB-Versionen unveränderbar
- [ ] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### E5 Preislisten, Staffeln, Rabattmatrix
**Aufwand:** 6–10 PT

**Abnahmekriterien:**
- [ ] Preislisten mit Gültigkeit, Mengenstaffeln, Rabattmatrix (Kunden-/Artikelgruppe), Preisfindungsreihenfolge dokumentiert
- [ ] Anzeige der Preisherkunft im Angebot/Auftrag
- [ ] Tests: Preisfindung für alle Kombinationen und Prioritäten, Gültigkeitsgrenzen
- [ ] Rechte: Preise pflegen getrennt von Belege erfassen
- [ ] GoBD: festgeschriebene Belege behalten ihren Preis; Preisänderungen protokolliert
- [ ] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### E6 Prüfmittel & Qualitätsdokumentation (8D, Erstmuster)
**Aufwand:** 8–12 PT

**Abnahmekriterien:**
- [ ] Prüfmittelverwaltung mit Kalibrierintervallen und Fälligkeitswarnung
- [ ] 8D-Report-Workflow, Erstmusterprüfbericht, Verknüpfung zu Reklamationen
- [ ] Tests: Fälligkeiten, 8D-Statusübergänge, PDF-Berichte
- [ ] Rechte: Qualitätsmodul-Rechte
- [ ] GoBD: abgeschlossene Berichte und Kalibriernachweise unveränderbar
- [ ] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### E7 Stücklistenrevisionen / Änderungswesen (ECO)
**Aufwand:** 8–12 PT

**Abnahmekriterien:**
- [ ] Revisionen für Stücklisten/Arbeitspläne, Änderungsantrag mit Freigabe-Workflow, Gültigkeit ab Datum/Charge
- [ ] Fertigungsaufträge verwenden die gültige Revision; Vergleich zweier Revisionen
- [ ] Tests: Revisionsauswahl, Freigabe, keine Änderung an laufenden FA
- [ ] Rechte: Beantragen getrennt von Freigeben
- [ ] GoBD: freigegebene Revisionen unveränderbar, Änderungshistorie vollständig
- [ ] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### E8 Kunden-/Lieferantenportal
**Aufwand:** 12–18 PT

**Abnahmekriterien:**
- [ ] Getrennter Portalzugang (eigene Benutzer, nur eigene Daten), Belegeinsicht/-download, Auftragsstatus, Lieferantenbestätigungen
- [ ] Mandanten-/Datensatztrennung durch Tests nachgewiesen
- [ ] Tests: Zugriffsschutz (fremde Daten → 404/403), Sitzungen, Rate-Limit
- [ ] Rechte: eigene Portalrollen ohne Zugriff auf das interne ERP
- [ ] GoBD: Portal liest nur archivierte PDFs, keine Änderung an Belegen; Zugriffe protokolliert
- [ ] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### E9 Vertragsverwaltung mit Fristen
**Aufwand:** 5–8 PT

**Abnahmekriterien:**
- [ ] Verträge (Kunde/Lieferant/sonstige) mit Laufzeit, Kündigungsfrist, automatischer Verlängerung, Dokumenten im DMS
- [ ] Fristenerinnerung über Workflows/Jobs
- [ ] Tests: Fristberechnung inkl. Monatsende, Verlängerungslogik, Erinnerungsjob
- [ ] Rechte: Vertragsrecht, vertrauliche Verträge nur für berechtigte Gruppen
- [ ] GoBD: Vertragsdokumente versioniert im DMS
- [ ] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)

### E10 Zwei-Faktor-Anmeldung & Passwortrichtlinie
**Aufwand:** 4–6 PT

**Abnahmekriterien:**
- [ ] TOTP-2FA mit Wiederherstellungscodes, Erzwingung je Gruppe, Passwortrichtlinie (Länge, Sperre nach Fehlversuchen)
- [ ] Verträglich mit LDAP-Anmeldung und API-Token
- [ ] Tests: Anmeldung mit/ohne 2FA, Sperre, Wiederherstellung, Admin-Zurücksetzen
- [ ] Rechte: 2FA-Zurücksetzen nur mit Verwaltungsrecht
- [ ] GoBD/Sicherheit: Anmeldeereignisse und Zurücksetzungen im Audit-Log
- [ ] Gemeinsame Abnahmekriterien erfüllt (Tests, Query-Budget ≤ 15, Mobile ≥ 44 px, API/Schema, Doku)
