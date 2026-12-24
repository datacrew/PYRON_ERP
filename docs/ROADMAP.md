# Roadmap – Phasen 2 bis 6 und Dokumentenmanagement (erledigt)

Die Aufwände sind **grobe Schätzungen** in Personentagen (PT) für eine erfahrene Django-Entwicklerin bzw.
einen erfahrenen Django-Entwickler. Enthalten sind Umsetzung, Tests und Doku, **nicht** enthalten sind
Fachkonzeption mit den Abteilungen, Datenübernahme aus Altsystemen, Schulung und Abstimmung mit
Steuerberatung. Realistisch sind ±30 %, je nach Tiefe der Anforderungen.

| Phase | Inhalt | Aufwand (grob) |
|---|---|---|
| 1 | Fundament (abgeschlossen): core, Stammdaten, Belege/GoBD/PDF, UI, API | – |
| 2 | Einkauf + Wareneingang + Lagerbestand (**abgeschlossen**) | – |
| 3 | Produktion mit Zeiterfassung und Akkord (**abgeschlossen**, vorgezogen) | – |
| 4 | Finanzbuchhaltung (**abgeschlossen**) | – |
| 5 | Vertrieb, CRM, E-Rechnung, EDIFACT, Versand (**abgeschlossen**) | – |
| 6 | Reporting und Feinschliff (**abgeschlossen**) | – |
| DMS | Dokumentenmanagement mit OCR, Stapelverarbeitung, Belegerkennung ER (**abgeschlossen**) | – |
| E-Mail | Belegversand und Belegempfang über SMTP/IMAP und Microsoft 365 (Graph) (**umgesetzt**) | – |
| P0/5 | Benutzergruppen & Berechtigungsprofile (**umgesetzt** auf Branch `feature/rollen-profile`) | – |
| | DMS-Ausbau (Validierung an echten Belegen, Tabellenerkennung, Hintergrundverarbeitung) | 10–20 PT |
| | Betrieb/Härtung für den Produktivbetrieb (siehe unten) | 15–25 PT |
| | Produktion-Ausbau (Reservierung, Lohnexport-Formate; Kapazitätsplanung umgesetzt in P2/8) | 5–15 PT |

Die Reihenfolge ist ein Vorschlag: Einkauf/Lager zuerst, weil Produktion und Versand Bestände brauchen;
Die Produktion wurde auf Wunsch vor Fibu und Vertrieb gezogen und ist als **Phase 3** umgesetzt. Die bisherigen
Abschnitte „Phase 3 – Vertrieb …“ und „Phase 5 – Produktion“ sind entsprechend umnummeriert.

---

## Phase 2 – Einkauf, Wareneingang, Lager ✅ abgeschlossen
Umgesetzt (Details im README, Abschnitt „Phase 2: Warenfluss“):
- [x] Lagerorte/Lagerplätze, Bestand je Artikel × Ort × Platz × Charge × Bestandsart (frei/gesperrt)
- [x] Bewegungsjournal (Zugang, Abgang, Umbuchung, Inventurkorrektur), unveränderlich per Code und DB-Trigger
- [x] Gleitender Durchschnittspreis, Bestandswert, Mindest-/Meldebestand mit Hinweis und Event `bestand.unterschritten`
- [x] Chargenverwaltung (Pflicht bei `chargenpflicht`, Lieferant, Lieferantencharge, MHD, Herstelldatum)
- [x] Einfache Inventur (Zählliste je Lagerort, Differenzbuchung) – ausgebaut in P5 / B2 (siehe unten)
- [x] Einkauf: Bestellanforderung, Anfrage → Bestellung, Nummernkreise, Status, Storno, Bestell-PDF,
      Liefertermin-Übersicht, Bestellvorschlag aus Meldebestand
- [x] Wareneingang gegen Bestellung (Teil-/Rest-/Überlieferung, Preisdifferenzen), Chargenerfassung,
      Qualitätsprüfung mit Sperrbestand, Freigabe/Reklamation/Rücksendung, WE-PDF
- [x] Events `wareneingang.gebucht`, `wareneingang.qs_entschieden`, `bestellung.*`, `lager.bewegung`, `inventur.gebucht`
- [x] Web-UI, Rechte je Modul/Aktion, Dashboard-Kennzahlen, REST-API, Demodaten, 23 neue Tests

Bewusst verschoben:
- Eingangsrechnungsprüfung (Bestellung ↔ Wareneingang ↔ Rechnung) und WE/RE-Verrechnung → **Phase 4** (Fibu
  abonniert `wareneingang.gebucht`)
- Lieferanten-Preislisten/-Artikelnummern als Stammdaten → **erledigt** mit P1 / Punkt 6 (Lieferantenkatalog);
  Bestellvorschlag aus Stücklisten-Rohstoffbedarf → **erledigt** mit P2 / Punkt 12 (Forecasting & Bestellvorschläge)
- Rückverfolgbarkeit Charge → Verwendung in Fertigungsaufträgen → **erledigt** mit P2 / Punkt 7
  (Chargen-Detailseite mit Rückverfolgung vorwärts/rückwärts und Rückrufliste)

## Phase 3 – Produktion mit Betriebsdatenerfassung und Akkord ✅ abgeschlossen
Umgesetzt (Details im README, Abschnitt „Phase 3: Produktion“):
- [x] Stammdaten: Arbeitsplätze mit Stundensatz/Kostenstelle, Mitarbeiter (Personal-/Ausweisnummer, Lohngruppe,
      Stundenlohn, Akkordrichtsatz, Benutzer), Arbeitsgang mit Arbeitsplatz und Lohnart Akkord/Zeitlohn
- [x] Fertigungsaufträge (Nummernkreis `FA-`), Statusmodell, Freigabe mit Kopie von Material und Arbeitsgängen,
      Fehlteilliste gegen freien Bestand, optional Unteraufträge für Halbzeuge, Storno mit Grund
- [x] Laufkarte/Arbeitsbegleitschein als PDF mit Code-128-Barcodes und Klartext
- [x] BDE: Kommen/Gehen, Auftragsstempelung (Rüsten/Fertigen, Unterbrechung, Ende), keine Überlappung
      (Code + Partial-Unique-Constraint), Stempel-Terminal für Tastatur/Scanner, Korrektur/Nachtrag mit Recht
      und Audit-Log
- [x] Rückmeldungen Gut/Ausschuss (mit Grund)/Nacharbeit
- [x] Zeitakkord: Vorgabezeit, Leistungsgrad, Akkordverdienst, Garantie (Stundenlohn/Mindestlohn), Zeitlohn
      separat; Auswertung je Mitarbeiter/Auftrag/Zeitraum als Liste, PDF und CSV
- [x] Materialentnahme chargengenau, Fertigmeldung mit Fertigungscharge zu Herstellkosten, Nachkalkulation
- [x] Events `produktion.*`, Dashboard/Kacheln, Rechte `produktion`/`bde`/`akkord`, REST-API, Demodaten,
      18 neue Tests (gesamt 66)

Offen / bewusst verschoben:
- ~~Kapazitätsplanung je Arbeitsplatz (Plantafel)~~ → umgesetzt (P2 / Punkt 8); Materialreservierung bei Freigabe
- Geld- und Gruppenakkord, Prämienlohn; Exportformate für konkrete Lohnprogramme (z. B. DATEV LODAS)
- RFID-Terminals (heute: Tastatur/Barcodescanner bzw. REST-API für externe Terminals)
- Fibu-Buchung von Materialverbrauch/Fertigmeldung → **Phase 4** (Events sind vorhanden)
- Hinweis: Zeiterfassung und Akkord sind mitbestimmungspflichtig (Betriebsrat, Betriebsvereinbarung) und
  datenschutzrelevant.

## Phase 4 – Finanzbuchhaltung (**erledigt**, siehe README „Phase 4: Finanzbuchhaltung“, 20 neue Tests, gesamt 86)
Offen/Ausbau: Anlagenbuchhaltung, Kostenrechnung, ELSTER, Steuerberater-Abnahme (E-Mail-Mahnversand: erledigt, siehe Abschnitt „E-Mail“).

Ursprünglicher Umfang:
- Doppelte Buchführung: Buchungsjournal (unveränderbar, Festschreibung je Periode), Soll/Haben,
  Debitoren/Kreditoren (OP-Verwaltung), Steuerschlüssel, Buchungsperioden und Jahresabschluss-Sperre
- Automatische Buchung festgeschriebener Belege über das bestehende Event `beleg.festgeschrieben`
  (Abonnent `apps/fibu/ereignisse.py` existiert bereits)
- Eingangsrechnungsprüfung (Bestellung ↔ Wareneingang ↔ Rechnung) und WE/RE-Verrechnung über das Event
  `wareneingang.gebucht` (aus Phase 2 verschoben), Bestandsbuchung zum gleitenden Durchschnittspreis
- Buchung von Materialverbrauch und Fertigmeldungen (Bestandsveränderung/Herstellkosten) über die Events
  `produktion.material_entnommen` und `produktion.fertiggemeldet` (aus Phase 3)
- Vollständiger Kontenrahmen SKR03/SKR04 (Import), Kontenzuordnung je Artikel/Partner
- Bankimport **CAMT.053/CAMT.054** und **MT940**, automatischer Zahlungsabgleich (Betrag, Referenz,
  Belegnummer) mit manueller Nachbearbeitung, SEPA-Zahlungs-/Lastschriftdateien (pain.001/pain.008)
- **Mahnwesen**: Mahnstufen, Mahngebühren/-zinsen, Mahnbriefe als PDF-Belege, Mahnsperren
- Auswertungen: Summen-/Saldenliste, BWA, **Bilanz und GuV**, Umsatzsteuer-Voranmeldung (Werte),
  DATEV-Export (Buchungsstapel)
- GoBD: Verfahrensdokumentation (Vorlage), Datenexport für Betriebsprüfung (GDPdU/IDEA-Beschreibungsstandard)

## Phase 5 – Vertrieb, CRM, E-Rechnung, EDIFACT, Versand (**erledigt**, siehe README „Phase 5: Vertrieb und Versand“, 21 neue Tests, gesamt 107)
Offen/Ausbau: KoSIT-/Schematron- und veraPDF-Validierung, E-Rechnungs-Empfang im Einkauf, EDI-Übertragung (AS2/Clearingstelle), Routenoptimierung/Kartenansicht, Versanddienstleister-Etiketten.

Ursprünglicher Umfang:
- CRM: Kontakthistorie, Aktivitäten/Wiedervorlagen, Verkaufschancen
- Belegfluss Angebot → Auftrag → Lieferschein → Rechnung (Übernahme von Positionen, Teilmengen),
  Preislisten, Kundenrabatte, Verfügbarkeitsprüfung
- **E-Rechnung**: ZUGFeRD 2.x / Factur-X (PDF/A-3 mit eingebettetem XML) und XRechnung (UBL/CII) inkl.
  Validierung (KoSIT-Validator); Leitweg-ID ist im Partnerstamm bereits vorhanden. Empfang von E-Rechnungen
  im Einkauf. (Pflicht zum Empfang seit 2025, Ausstellungspflicht B2B gestaffelt ab 2027/2028.)
- **EDIFACT** (ORDERS, DESADV, INVOIC) über Konverter/Clearingstelle; Mapping-Schicht, Protokoll der
  Nachrichten
- REST-API für Kunden-/Shopanbindung (Aufträge anlegen, Status abfragen) – Basis besteht bereits
- **Versand**: Versandaufträge, Packstücke, Tourenplanung (Touren/Fahrzeuge/Reihenfolge, zunächst manuell
  mit Kartenansicht, optional Routenoptimierung über externen Dienst), Etiketten/Versanddienstleister
- **LVS-Schnittstelle** (Lagerverwaltungssystem): Auftrags- und Rückmeldeschnittstelle (Datei/REST),
  Spezifikation abhängig vom eingesetzten LVS

## Phase 6 – Reporting und Feinschliff (**erledigt**, siehe README „Phase 6: Reporting", 12 neue Tests, gesamt 119)
- ✅ Bericht-Registry (`berichte.py` je Modul), 28 Standardberichte aus Vertrieb, Einkauf, Lager, Produktion,
  Fibu und Versand, Rechte: `reporting.lesen` + Leserecht Quellmodul
- ✅ Management-Cockpit mit KPI-Kacheln und Chart.js-Diagrammen (rechteabhängig)
- ✅ Export Excel (Summenformeln, deutsche Formate, Filterkopf), CSV (Semikolon, UTF-8 BOM), PDF (Querformat)
- ✅ Berichtsvarianten je Benutzer mit Favoriten im Dashboard, REST-API `/api/v1/berichte/`
- ✅ Feinschliff: Reporting-Platzhalter ersetzt, globale Suche in der Kopfzeile, Rolle Lager/Fertigungsleitung mit Reporting-Leserecht
- offen: geplante Berichte per E-Mail, Berichtsdesigner

## Dokumentenmanagement (DMS) mit OCR und Belegerkennung (**umgesetzt** auf Branch `feature/dokumentenmanagement`, siehe README „Dokumentenmanagement“, Testsuite siehe README)
- ✅ Ablage mit Dokumentarten, Metadaten, Schlagwörtern, Versionierung, Verknüpfung Partner/Beleg/Buchung/Eingangsrechnung
- ✅ GoBD: SHA-256 je Datei, Protokoll nur INSERT, Archivierung per PG-Trigger unveränderbar/nicht löschbar, Aufbewahrungsfristen
- ✅ Volltextsuche (PostgreSQL-FTS `german`, GIN) inkl. globaler Suche
- ✅ Stapelverarbeitung: Mehrfach-Upload mit Fortschritt, Eingangsordner (`dms_eingang`, systemd-Timer/Docker-Dienst), Trennblätter/manuelle Trennung
- ✅ OCR: Textlayer, OCRmyPDF/Tesseract `deu` mit PDF/A, ZUGFeRD/XRechnung direkt aus XML
- ✅ Belegerkennung ER mit Konfidenzen, Lieferantenzuordnung, Plausibilität, Dubletten, Lernregeln für die Kontierung
- ✅ Prüfmaske (Split-Ansicht) und Verbuchung über `fibu.er_buchen` mit Rückverweis
- ✅ E-Mail-Rechnungseingang `dms_mailabruf` (IMAP/SSL, Dubletten per Message-ID, Ziel-/Fehlerordner, systemd-Timer/Docker-Dienst) – seit dem E-Mail-Ausbau über das gemeinsame Provider-Interface (IMAP oder Microsoft 365/Graph), nur gemockt getestet
- ✅ REST-API `/api/v1/dms/` (Upload/Stapel, Suche, Detail, Status, Download, Tags, Verbuchen, Protokoll), Schema `docs/schema.yml`
- ✅ Dreifach-Abgleich Bestellung ↔ Wareneingang ↔ Rechnung in Prüfmaske und vor der Verbuchung (Bestellnummer aus
  Text/BT-13 oder manuelle Auswahl, Toleranzen, Freigabe nur mit Begründung + Recht, Verknüpfung ER ↔ Bestellung)
- ✅ Skonto automatisch übernehmen: Zahlungsbedingungen („14 Tage 2 % Skonto, 30 Tage netto“, „bis TT.MM.JJJJ
  abzüglich 2 % Skonto“, XRechnung `#SKONTO#TAGE=..#PROZENT=..#`) aus Text bzw. ZUGFeRD/XRechnung (BT-20,
  `SpecifiedTradePaymentTerms`/`ApplicableTradePaymentDiscountTerms`, UBL `PaymentTerms`) erkennen, Skontosatz/-frist/
  -betrag in Eingangsrechnung und offenem Posten, Zahlungsvorschlag/SEPA-Lauf mit Skontoabzug in der Frist,
  Skontobuchung SKR03 (3736/3731) bzw. SKR04 (5736/5731) mit Vorsteuerberichtigung
- ✅ WORM-Speicher: Content-Adressierung (SHA-256), Append-only-Manifest mit Hash-Kette, Modi aus/logisch/os,
  `dms_worm_pruefen`, optional S3 Object Lock (COMPLIANCE, Retain until = Aufbewahrungsfrist)
- offen: Validierung an einer größeren Zahl echter Lieferantenrechnungen (bisher nur synthetische Testrechnungen),
  bessere Tabellenerkennung für Positionen (ggf. Layout-Analyse/ML), Test des Mailabrufs gegen ein echtes
  Postfach (IMAP bzw. Microsoft 365 per OAuth2), Positionszuordnung im Dreifach-Abgleich an echten
  Lieferantenrechnungen (Artikelnummern/Mengeneinheiten der Lieferanten) prüfen, Skonto aus
  Zahlungsbedingungen automatisch übernehmen, WORM-/Objektspeicher mit Object-Lock, Hintergrundverarbeitung
  für große Stapel (derzeit Browser-Schleife bzw. Timer)

## E-Mail: Belegversand und Belegempfang (**umgesetzt** auf Branch `feature/email-belege`, siehe README „E-Mail“)
- ✅ Postfächer je Mandant mit zwei Anbindungsarten: SMTP (Versand) + IMAP (Empfang) mit SSL/STARTTLS sowie
  Microsoft 365 (Exchange Online) über Microsoft Graph mit OAuth2-Client-Credentials (Tenant-ID, Client-ID, Secret)
- ✅ Gemeinsames Provider-Interface (`apps/postfach/provider/`), weitere Anbieter per Registrierung ergänzbar
- ✅ Zugangsdaten verschlüsselt in der Datenbank (Fernet, Schlüsselrotation über `ERP_MAIL_SCHLUESSEL`) oder aus
  Umgebungsvariablen; keine Geheimnisse in Logs, Protokollen oder Formularen; Verbindungstest in der Oberfläche
- ✅ Belegversand für alle Belegarten mit PDF-Anhang (Rechnungen als ZUGFeRD-PDF), Vorlagen je Belegart mit
  Platzhaltern, Empfängervorschlag aus Stammdaten (An/CC/BCC)
- ✅ Unveränderbares Versandprotokoll (wer, wann, an wen, Status, Fehlermeldung, Message-ID), Wiederholversuch
  (manuell und per Timer `mail_versand_wiederholen`), Versandstatus am Beleg
- ✅ Sammelversand (z. B. Mahnlauf) mit Ergebnisübersicht; Rechte über das bestehende Rechtesystem (Modul `postfach`)
- ✅ Belegempfang: `dms_mailabruf` refaktoriert, ruft Empfangspostfächer (IMAP oder Graph) ab, Anhänge in den
  DMS-Eingang mit Belegerkennung/Lieferantenzuordnung, Dubletten per Message-ID (ersatzweise SHA-256 der Mail), systemd-Timer/Docker-Dienst
- offen: Test gegen ein echtes Microsoft-365-Postfach und einen echten Mailserver (bisher nur gemockt), HTML-Mails
  (derzeit Text), Auswertung von Unzustellbarkeitsmeldungen (Bounces), delegierter OAuth-Fluss, weitere Anbieter
  (z. B. Gmail-API), Versand über Hintergrundwarteschlange statt synchron

## Feature-Agenda P0–P4

Reihenfolge laut freigegebener Agenda (`Feature_Agenda_P0-P4.md`): P0 = 5 Rollen/Profile → 17 DB-Performance →
4 LDAP → 14 Dashboard-Widgets → 16 Hilfe/Onboarding.

### P0 / Punkt 5 – Benutzergruppen & Berechtigungsprofile (**umgesetzt** auf Branch `feature/rollen-profile`)
- ✅ Rechtemodell vollständig auf Django **Group/Permission** umgestellt (Permission `core.modul_<modul>_<aktion>`),
  kein zweites Rechtemodell; die bisherigen Tabellen `core_rolle`/`core_recht` entfallen, `Rolle` ist ein
  Proxy auf `auth.Group`, Zusatzangaben im `GruppenProfil`
- ✅ Standardprofile Administrator, Leitung, Sachbearbeiter Einkauf, Vertrieb, Produktion, Fertigungsleitung,
  Terminal, Lagerist, Buchhaltung, Nur Lesen – idempotent per `erp_grunddaten` bzw. `erp_profile`
  (ergänzt nur neue Module, `--zuruecksetzen` setzt auf Vorgabe zurück)
- ✅ Mehrere Gruppen je Benutzer plus Direktrechte; wirksam ist die Vereinigung
- ✅ Verlustfreie Datenmigration (`core 0003`/`0004`): bisherige Rollen → Gruppen, Rechte → Permissions;
  per Test und per Vorher/Nachher-Abgleich auf der Entwicklungsdatenbank geprüft (identisch)
- ✅ ERP-Oberfläche **Verwaltung → Gruppen & Rechte** und **Verwaltung → Benutzer** (Gruppenzuordnung,
  Direktrechte, „Wirksame Rechte“), abgesichert über Modulrecht `verwaltung`; Menü zeigt nur berechtigte Module
- ✅ Tests für Vererbung/Addition, Modulausschluss, Standardprofile, Oberfläche und Migration
  (`apps/core/tests_rollen.py`); Gesamtstand 311 Tests grün
- offen/Grenzen: Rückmigration (`migrate core 0002`) übernimmt nur Gruppenrechte, Direktrechte von Benutzern
  gehen dabei verloren; Caching der Rechteauflösung mit Punkt 17 umgesetzt; Gruppenmapping aus LDAP/AD mit Punkt 4 umgesetzt;
  Dashboard-Vorgaben je Profil mit Punkt 14 umgesetzt; Onboarding je Profil mit Punkt 16 umgesetzt; keine Feld-/Datensatzrechte und keine Verbote
  (Rechte sind rein additiv)

### P0 / Punkt 17 – Datenbank-Performance (**umgesetzt** auf Branch `feature/db-performance`)
- ✅ Messbasis: `erzeuge_lastdaten` (100.000 Belege, 20.000 Artikel, 5.000 Partner, 500.000 Lagerbewegungen,
  200.000 Buchungen; idempotent, `--aufraeumen`, nur bei `DEBUG`), `erp_performance_messen` (p50/p95 + Queries),
  `erp_pg_statistik` (Top-20 aus `pg_stat_statements`), django-debug-toolbar nur in der Entwicklung
  (`requirements-dev.txt`, bedingt geladen); Vorher-/Nachher-Werte in `docs/PERFORMANCE.md`
- ✅ N+1 beseitigt (Buchungsjournal 58 → 8 Queries), Berichte/Cockpit per DB-Aggregation statt Python-Schleifen,
  große Filter-Auswahllisten als Texteingabe; Paginierung 50 in allen Listen und der REST-API
- ✅ Query-Budget-Tests (`assertNumQueries`-Prinzip: konstant bei 20 und 125 Datensätzen, ≤ 15 je Liste)
- ✅ Indizes nach `EXPLAIN (ANALYZE, BUFFERS)`: `pg_trgm` + GIN-Trigramm-Indizes für Suchfelder, zusammengesetzte
  und partielle Indizes für Belege, Buchungen, offene Posten; alle per `AddIndexConcurrently` (`atomic = False`)
- ✅ Caching ohne neue Abhängigkeit (Dateicache im Betrieb, LocMem in der Entwicklung, Redis optional):
  Rechte/Menü, Oberflächen-Stammdaten, Dashboard-/Cockpit-Kennzahlen (10 min, „Stand“-Anzeige); Invalidierung
  per Signal; GoBD-relevante Daten nie gecacht (per Test abgesichert)
- offen/Grenzen: Stempelzeiten und DMS ohne Lastdaten (nicht indiziert/gemessen), Messung prozessintern ohne
  Netzwerk/Gunicorn, kein Mehrbenutzer-Lasttest, Redis-Pfad nicht gegen einen Redis-Server getestet,
  DMS-Tests sind mit `--parallel` nicht lauffähig (gemeinsames Temp-Verzeichnis, vorbestehend)

### P0 / Punkt 4 – LDAP / Active Directory (**erledigt** auf Branch `feature/ldap-anbindung`)
- ✅ Anmeldung über `django-auth-ldap` (Systempakete `libldap2-dev`/`libsasl2-dev` in Dockerfile, `install.sh`,
  INSTALLATION), komplett optional per `ERP_LDAP_*`; ohne `ERP_LDAP_AKTIV=1` unverändertes Verhalten
- ✅ Lokale Anmeldung zuerst (Service-/Notfall-Admins, unabhängig von LDAP), LDAP mit Timeout 5 s, LDAPS/StartTLS,
  Zertifikatsprüfung, eigene CA
- ✅ Gruppenmapping DN → Berechtigungsprofil in **Verwaltung → LDAP / Active Directory** (nur Verwaltungs-
  Änderungsrecht), Abgleich bei jeder Anmeldung (Modus `ergaenzen`: lokal vergebene Gruppen bleiben; `strikt`),
  Übernahme Vorname/Nachname/E-Mail, gesperrte AD-/OpenLDAP-Konten abgelehnt, Rechte-Cache-Invalidierung
- ✅ Kennzeichnung LDAP/lokal in der Benutzerverwaltung, unbrauchbares lokales Passwort für LDAP-Benutzer
- ✅ `erp_ldap_test` und `erp_ldap_sync --trocken`, Anmeldeprotokoll ohne Passwörter
- ✅ 37 Tests mit simuliertem Verzeichnis (`apps/core/tests_ldap.py`), Abfragebudget der Benutzerliste eingehalten;
  Gesamtstand 366 Tests grün
- offen/Grenzen: nicht gegen einen echten AD-/OpenLDAP-Server getestet; kein Single Sign-on (Kerberos/SAML);
  `erp_ldap_sync` legt keine neuen Benutzer an (entstehen bei der ersten Anmeldung); Gruppentypen `ad`,
  `groupofnames`, `groupofuniquenames`, `posix` nur über die Konfiguration geprüft

### P0 / Punkt 14 – Dashboard-Personalisierung & Widgets (**erledigt** auf Branch `feature/dashboard-widgets`)
- ✅ Widget-Registry (`apps/core/widgets.py`, je App `dashboard_widgets.py`) mit den Typen Kennzahl, Diagramm, Liste
  und Schnellzugriff. Jedes Widget verlangt ein Modulrecht (Rechtesystem aus Punkt 5). 17 Widgets im Startumfang
- ✅ Persönliches Layout je Benutzer (`core_dashboardlayout`, JSON-Liste): hinzufügen, entfernen, Auf/Ab, HTML5-Drag&Drop
  ohne neue Bibliothek, Größe klein/mittel/groß, Zurücksetzen mit Bestätigung
- ✅ Rollen-Standards je Gruppe/Profil unter **Verwaltung → Dashboard-Standards**, Vorschläge für alle 10
  Standardprofile (`erp_dashboard_standards`, automatisch in `erp_grunddaten`)
- ✅ Startseite = persönliches Dashboard, Reporting-Cockpit unverändert
- ✅ Chart.js 4.4.4 lokal (`static/vendor/chartjs/`, MIT, SHA-256 dokumentiert), kein CDN mehr für Chart.js
- ✅ Kennzahlen über den Cache aus Punkt 17 (`erp:kz:widget:<code>`, 10 min, Signal-Invalidierung), GoBD-nahe
  Listen live. Query-Anzahl konstant (`assertNumQueries`), Diagramme/Hinweise einzeln nachgeladen, Fehlerkarte statt
  Seitenabbruch
- ✅ 23 Tests (`apps/core/tests_dashboard.py`); Gesamtstand 389 Tests grün
- offen/Grenzen: Bootstrap und Bootstrap-Icons weiter per CDN. Tablet-Breite 768 px über das Raster und Tests
  geprüft, ohne Browsertest. Drag&Drop nur mit der Maus, auf Touch-Geräten Auf/Ab. Kein Mehrbenutzer-Lasttest.
  Kennzahlen sind bis zu 10 min alt („Neu laden“ aktualisiert sofort)

### P0 / Punkt 16 – Kontextuelle Hilfe & Onboarding (**erledigt** auf Branch `feature/hilfe-onboarding`)
- ✅ Hilfeartikel als Markdown im Repository (`hilfe/*.md`, 25 Artikel), eigener sicherer Markdown-Umsetzer ohne
  neue Abhängigkeit und ohne CDN, Prozess-Cache ohne Datenbankabfragen
- ✅ Hilfe-Panel (Fragezeichen in der Kopfzeile, Offcanvas in `base.html`) mit dem Artikel zur aktuellen Seite
  (Zuordnung über URL-Namen mit Platzhaltern), durchsuchbare Übersicht `/hilfe/` mit Paginierung 50
- ✅ Rechtefilter: nur Artikel zu Modulen mit Leserecht, inaktive Module ausgeblendet, direkter Aufruf → 403
- ✅ Feldhilfen (Hinweistext + Tooltip) für zentrale Formulare über `feldhilfen` bzw. `crud_urls(feldhilfen=…)`
- ✅ Rollenbasierte Einführung: Checkliste je Standardprofil aus Punkt 5, nur berechtigte Schritte, Fortschritt je
  Benutzer (`core_einfuehrung`), automatisch erste Karte der Startseite, überspringen und neu starten,
  Widget „Einführung“ (Punkt 14)
- ✅ Zurücksetzen durch Administratoren (Benutzermaske, Audit-Log) und `erp_einfuehrung_zuruecksetzen`
- ✅ 26 Tests (`apps/core/tests_hilfe.py`); Gesamtstand 415 Tests grün
- offen/Grenzen: keine geführte Tour mit Hervorhebung einzelner Bedienelemente (bewusst Checkliste); Hilfetexte nur
  auf Deutsch; Panel-Öffnen braucht Bootstrap-JS, das weiter per CDN kommt (Übersicht und Artikel funktionieren auch
  ohne JS); Änderungen an `hilfe/*.md` werden im Betrieb erst nach einem Neustart sichtbar; 768 px über das
  Bootstrap-Raster gebaut, ohne Browsertest

**P0 ist damit vollständig umgesetzt.**

### P1 / Punkt 18 – Asynchrone Verarbeitung / Job-Queue (**erledigt** auf Branch `feature/async-jobs`)
- ✅ Architektur: schlanke Job-Queue auf PostgreSQL (`SELECT … FOR UPDATE SKIP LOCKED`) statt Celery/Redis, ohne
  neue Abhängigkeit und ohne neuen Dienst außer dem Worker. Celery bleibt eine Option für sehr hohes Volumen.
- ✅ App `apps/jobs`: Tabellen `jobs_job`, `jobs_zeitplan`, `jobs_worker`; Registry für Auftragsarten (`@jobtyp`),
  Wiederholversuche mit Backoff, Eindeutigkeitsschlüssel gegen doppeltes Einreihen, Fortschritt, Abbruch, verwaiste
  Aufträge werden nach `ERP_JOBS_VERWAIST_MINUTEN` erneut eingereiht
- ✅ Worker `python manage.py erp_worker` (systemd `erp-worker.service`, Docker-Dienst `worker`), mehrere Worker
  parallel möglich, sauberes Beenden bei SIGTERM, `--einmal` und `--job` für Cron und Fehlersuche
- ✅ Zeitpläne (Intervall in Minuten) für Belegempfang, Versandwiederholung, DMS-Eingang und Aufräumen. Die
  bisherigen Timer bleiben lauffähig; Timer und Worker schließen sich über PostgreSQL-Advisory-Locks gegenseitig aus
  (`apps/core/sperre.py`)
- ✅ Reporting: Export „Im Hintergrund“; Berichte mit gemessener Laufzeit über `ERP_REPORTING_ASYNC_SEKUNDEN`
  (Standard 2 s) werden automatisch asynchron exportiert, Datei nur für den Ersteller
- ✅ Oberfläche „Meine Aufträge“ (alle Benutzer), Übersicht und Zeitpläne (Modul `jobs`, nur mit Recht), Detail mit
  Live-Fortschritt, REST-API `/api/v1/jobs/` (nur lesend), Dashboard-Widget „Hintergrundaufträge“,
  Gesundheitsprüfung meldet den Worker, Hilfeartikel `hilfe/jobs.md`
- ✅ 38 Tests (`apps/jobs/tests.py`, inkl. zwei parallel konkurrierender Worker)
- offen/Grenzen: Zeitpläne nur als Intervall (kein Cron-Ausdruck, keine festen Uhrzeiten); verpasste Läufe werden
  nicht nachgeholt, sondern einmal ausgeführt; die automatische Asynchronität greift erst, nachdem ein Bericht einmal
  langsam gemessen wurde (Laufzeiten im Cache, nach Neustart ohne Redis vergessen); keine Benachrichtigung per
  E-Mail bei Fertigstellung; die Timer werden nicht automatisch abgeschaltet

### P1 / Punkt 19 – API-Pagination & Filter, standardisiert (**erledigt** auf Branch `feature/api-pagination`)
- ✅ Modul `apps/core/api_standard.py` ohne neue Abhängigkeit (django-filter nicht nötig): `StandardPagination`
  (`seite`, `seitengroesse` Standard 50/max. 500, Aliase `page`/`page_size`, Antwort zusätzlich `seite`, `seiten`,
  `seitengroesse`), `StandardFilterBackend` mit deklarativen `filter_felder` (Typen text, ganzzahl, datum, bool,
  auswahl; Mehrfachwerte mit Komma; Sonderlogik per Methode), Suche `q` über `suche_felder`, Sortierung
  `sortierung` über eine Whitelist `sortier_felder` mit stabilem Primärschlüssel als Abschluss
- ✅ Prüfung aller Werte mit HTTP 400 und deutscher Meldung je Parameter; ungültige Seite 404 mit deutscher Meldung
- ✅ Alle List-Endpunkte (Stammdaten, Belege, Einkauf, Wareneingang, Lager, Produktion/BDE, Fibu, Vertrieb, EDI,
  Versand, DMS, Jobs) umgestellt; Ad-hoc-Filter aus `get_queryset` entfernt, bisherige Parameternamen bleiben gültig
- ✅ OpenAPI: Filter, Suche, Sortierung und Seitenparameter erscheinen automatisch je Endpunkt (Schema-Version 1.1)
- ✅ 17 Tests (`apps/core/tests_api_standard.py`): Antwortformat, Seitengröße/Aliase/Maximum, ungültige Werte,
  stabile Seiten ohne Doppelte, Filtertypen, alte Parameternamen, Sortierung inkl. Whitelist, alle Listen
  paginiert, OpenAPI-Parameter, Query-Budget mit Filter und Sortierung
- offen/Grenzen: Shop-API `shop/bestellungen` und `shop/bestaende` bewusst unverändert (Kompatibilität angebundener
  Shops); keine Cursor-Paginierung (bei sehr großen Tabellen und hohen Seitennummern langsamer, `count` kostet eine
  Zählabfrage); keine Oder-Verknüpfung zwischen verschiedenen Filtern; Suche `q` ist eine einfache Enthält-Suche
  (außer DMS-Volltext)

### P1 / Punkt 6 – Lieferanten-Artikelstamm mit Übernahme in Bestellmaske (**erledigt** auf Branch `feature/lieferantenkatalog`)
- ✅ Modelle `Lieferantenartikel` (Lief.-Art.-Nr., Bezeichnung, Preis, Währung, Preiseinheit, Bestelleinheit mit
  Umrechnungsfaktor, Mindestmenge, Verpackungseinheit, Lieferzeit, gültig ab/bis, Hauptlieferant, aktiv) und
  `Lieferantenpreisstaffel`; Migrationen `einkauf 0003`/`0004` mit verlustfreier Übernahme aus Lagerdaten
  (bevorzugter Lieferant) und bisherigen Bestellungen
- ✅ Verwaltung im Einkauf: Liste mit Suche, Filtern und Seiten, Anlage/Bearbeitung mit Staffeln, Löschen mit
  Bestätigung; Absprung vom Artikel und vom Lieferanten; mobile Darstellung (weniger wichtige Spalten unter 768 px
  ausgeblendet, Tabellen scrollen innerhalb ihres Rahmens)
- ✅ CSV-Import der Lieferantenpreisliste mit Vorschau und deutschem Fehlerbericht, große Dateien über die Job-Queue
  (`einkauf.katalogimport`)
- ✅ Bestellmaske: Katalogsuche des gewählten Lieferanten, Übernahme von Artikel, Lief.-Art.-Nr., Bezeichnung,
  Einheit, Staffelpreis zur Menge, Liefertermin-Vorschlag (heute + Lieferzeit) und Mindestmengen-Hinweis;
  Staffelpreis bei Mengenänderung neu; manuelle Werte und freigegebene Bestellungen bleiben unverändert (GoBD)
- ✅ Bestellvorschlag nutzt den Hauptlieferanten, wenn in den Lagerdaten kein bevorzugter Lieferant gepflegt ist
- ✅ REST-API `/api/v1/einkauf/lieferantenartikel/` nach den Standardkonventionen inkl. Aktion `preis`
- ✅ Rechte über das Modul Einkauf, Hilfeseite `hilfe/lieferantenkatalog.md`, Tests in
  `apps/einkauf/tests_katalog.py`
- offen/Grenzen: keine Fremdwährungsumrechnung (nur EUR-Preise werden übernommen); Mindestmenge und
  Verpackungseinheit nur als Hinweis; kein automatischer Preisabgleich bestehender Entwürfe bei Katalogänderung;
  Import je Lieferant ohne Löschen fehlender Artikel; abgebrochene Importvorschauen werden nicht automatisch
  aufgeräumt; Bestellmaske weiterhin mit festen Leerzeilen (kein dynamisches Hinzufügen), Katalogsuche ohne
  Tastaturnavigation; die schmale Darstellung (768 px) ist nicht per Browsertest abgesichert

### P1 / Punkt 1 – Externe Shops (Shopify, Amazon, eBay …) (**erledigt** auf Branch `feature/shop-anbindung`)
- ✅ Modelle `Verkaufskanal`, `KanalArtikel`, `KanalBestellung`, `Versandmeldung`, `SyncLauf`, `Klaerfall`
  (Migration `shopapi 0001`), Auftragsquelle `MARKTPLATZ` (`vertrieb 0002`); Zugangsdaten verschlüsselt oder per
  Umgebungsvariable, überall maskiert
- ✅ Adapter-Framework mit einheitlicher Schnittstelle (Bestellungen abrufen, Bestand melden, Versand melden,
  Verbindung testen), Wiederholung bei 429/5xx mit Retry-After, deutsche Fehlermeldungen; Adapter für Shopify
  (Admin-REST 2024-10 + GraphQL), Amazon SP-API (LWA), eBay (Sell Fulfillment/Inventory) und generisch REST
- ✅ Artikel-Zuordnung je Kanal mit automatischer Zuordnung über die Artikelnummer, Klärfall-Liste mit
  Zuordnen/Erledigen und erneuter Verarbeitung
- ✅ Idempotenter Bestellimport → Kundenauftrag inkl. Kundenzuordnung/Gastkunde, Adressen, Brutto/Netto je
  Steuersatz, Rabatte, Versandkosten, dokumentierten Marktplatzgebühren
- ✅ Bestandsabgleich (verfügbar − Reservierungen − Puffer) und Versandmeldung mit Trackingnummer
- ✅ Synchronisation über die Job-Queue (Zeitplan alle 5 min, Intervalle je Kanal, Backoff), Protokoll je Lauf,
  manueller Anstoß; Shopify-Webhook mit HMAC-Prüfung
- ✅ Verwaltungsoberfläche unter **Vertrieb → Marktplätze**, REST-API `/api/v1/marktplaetze/…`, Dashboard-Widget
  „Shop-Sync-Status“, Hilfeseite `hilfe/marktplaetze.md`, Tests in `apps/shopapi/tests.py`
- ✅ Bestehende Shop-API (`/api/v1/shop/…`) unverändert
- offen/Grenzen: nicht gegen echte Marktplätze getestet (nur gemockte HTTP-Antworten); kein Preis-/Artikel-Upload;
  Webhooks nur für Shopify; Stornos nach Import werden nicht automatisch storniert (Klärfall); Fremdwährungen
  werden nicht umgerechnet (Klärfall); Gebühren werden nicht gebucht; Amazon ohne RDT/PII (Lieferadressen ggf.
  unvollständig) und ohne FBA; eBay-Bestand nur für Angebote aus der Inventory-API; Shopify-REST gilt bei Shopify
  als Legacy (spätere Umstellung auf GraphQL nötig); die schmale Darstellung (768 px) ist nicht per Browsertest
  abgesichert

### P1 / Punkt 15 – Mobile-Optimierung kritischer Pfade (**erledigt** auf Branch `feature/mobile-ui`)
- ✅ Mobile Grundlage ohne neue Abhängigkeit: Touch-Ziele ≥ 44 px (Touch-Geräte und < 768 px), Eingaben 16 px,
  Textumbruch, Tabellen scrollen im eigenen Rahmen, Kartenlayout `.tabelle-karten` und feste erste Spalte
  `.tabelle-spalte-fix` für breite Auswertungen
- ✅ Untere Navigationsleiste unter 768 px (Übersicht, Scannen, Terminal, Freigaben, Menü) nach Rechten
- ✅ Scan-Komponente: Handscanner/Tastatur und Kamera über die BarcodeDetector-API (nur HTTPS, unterstützende
  Browser); Scan-Modus der Suche mit Direktsprung bei eindeutigem Treffer, Suche um Lieferscheine, Touren,
  Wareneingänge und Chargen erweitert
- ✅ Freigaben-Übersicht `/freigaben/` als Sprungliste für alle Bereiche mit Recht „freigeben“ (keine neue
  Buchungslogik)
- ✅ Produktion: Stempel-Terminal mit Scan-Knöpfen und Smartphone-Größen, laufende Stempelungen und Rückmeldungen
  als Karten, Akkordauswertung mit fester erster Spalte
- ✅ Wareneingang und Versand: Scan-Feld im Wareneingang, Listen/Buchen/Tour/Versandlager als Karten, Tourstopps mit
  Kartenlink (OpenStreetMap)
- ✅ Bekannte Mängel behoben: Überlauf `/fibu/bank/`, enge Top-10-Chartlabels (Cockpit/Dashboard)
- ✅ PWA-Basis: Manifest, Icons, Service Worker nur für statische Dateien plus Offline-Hinweisseite; Caddy erlaubt
  die Kamera für die eigene Seite (`Permissions-Policy camera=(self)`)
- ✅ Hilfeseite `hilfe/mobil.md`, Tests `apps/core/tests_mobil.py`, Sichtprüfung `tests_ui/mobil_check.py`
  (Playwright, 17 Seiten bei 360/768 px ohne Überlauf)
- offen/Grenzen: kein Kamera-Scan unter iOS Safari und Firefox (dort Handscanner/Tastatur); Kamera und
  PWA-Installation nur über HTTPS; Bootstrap und Icons weiter per CDN, daher keine offline nutzbare App-Oberfläche;
  keine Offline-Erfassung (GoBD); nicht alle Seiten im Kartenlayout (übrige Tabellen scrollen im Rahmen);
  Sichtprüfung nur mit Headless-Chromium, nicht auf echten Geräten

### P2 / Punkt 7 – Chargen- und Seriennummernverfolgung (**erledigt** auf Branch `feature/chargen-seriennummern`)
- ✅ Bestehende Lager-Chargen erweitert (kein Parallelmodell): Art `CHARGE`/`SERIENNUMMER`, Qualitätssperre mit
  Grund/Zeit/Benutzer, unveränderliches Chargenprotokoll (Code + PL/pgSQL-Trigger); verlustfreie Migration
  (`stammdaten/0006`, `lager/0003`: vorhandene Chargen bleiben Chargen, Seriennummernartikel gibt es vorher nicht)
- ✅ Artikelkennzeichen Seriennummernpflicht, MHD-Pflicht und Mindestrestlaufzeit (beide Pflichten implizieren
  Chargenpflicht), Feldhilfen im Artikelstamm, Filter in der Artikel-API
- ✅ Seriennummernregeln in `buchen()`: je Bewegung genau 1 Einheit, kein zweiter Zugang einer vorhandenen Nummer
- ✅ Erfassung im Wareneingang (Mehrfachnummern, Anzahl = Menge, MHD-Pflicht), in der Fertigmeldung (Seriennummern,
  sonst Nummernkreis; MHD), bei Lagerbuchung/Umbuchung (Scan-Knopf), Lieferschein und Materialentnahme
- ✅ FEFO bei Auslieferung und Materialentnahme; gesperrte, abgelaufene und Chargen unter Mindestrestlaufzeit werden
  bei der Auslieferung nicht zugeteilt, vorgegebene gesperrte/abgelaufene Chargen abgelehnt
- ✅ Sperre blockiert Abgang aus freiem Bestand und Umbuchung Sperr- → Freibestand; Sperren/Entsperren mit Recht
  Lager „freigeben“, Events `charge.gesperrt`/`charge.entsperrt`
- ✅ Chargen-Detailseite mit Beständen, Bewegungen, Protokoll, Rückverfolgung rückwärts (Wareneingang/Lieferant,
  Fertigung, Materialchargen mehrstufig) und vorwärts (Fertigung, Lieferschein/Kunde, Bestand)
- ✅ Rückrufliste als Seite, PDF und CSV inkl. Folgeprodukte; Bericht „Gesperrte Chargen / Seriennummern“
- ✅ Suche/Scan springt auf die Chargen-Detailseite; Chargenlinks und Sperr-Badge auf der Artikel-Lagerseite
- ✅ REST-API `/api/v1/chargen/` nach Standardkonventionen (Filter `art`, `gesperrt`, `abgelaufen`), Aktionen
  `sperren`, `entsperren`, `rueckverfolgung`, `rueckruf` (JSON/CSV); Admin mit schreibgeschützten Sperrfeldern
- ✅ Hilfeseite `hilfe/chargen.md`, 10 Tests `apps/lager/tests_chargen.py`
- offen/Grenzen: keine Seriennummernerfassung im Kommissionier-Dialog des Versands (Charge je Lieferposition
  vorgebbar, sonst FEFO); LVS-Rückmeldungen prüfen die Sperre erst beim Warenausgang über `buchen()`; Inventur zählt
  je Charge ohne Seriennummern-Sonderlogik; Marktplatz-Bestellungen erscheinen in der Rückverfolgung nur über
  ihre Lieferscheine; Etikettendruck für Chargen/Seriennummern seit P5 / A2; Sperre setzt den Bestand
  nicht automatisch in den Sperrbestand um

### P2 / Punkt 8 – Kapazitäts- & Ressourcenplanung (**erledigt**, PR #16, Branch `feature/kapazitaet`)
- ✅ Vorhandene Arbeitsplätze erweitert (keine zweite Ressourcentabelle): Art *Personalgruppe*, Schichtmodell,
  Anzahl, Effizienz, „Kapazität begrenzt“; neues Stammdatum **Schichtmodell** (Stunden je Wochentag, Schichtbeginn,
  genau ein Standardmodell); verlustfreie Migration (`stammdaten/0007` legt das Standardmodell aus
  `ERP_KAPAZITAET_STUNDEN_TAG` an, bestehende Arbeitsplätze nutzen es; `produktion/0002` nur neue Felder/Tabellen)
- ✅ Betriebskalender mit Feiertagsberechnung je Bundesland ohne Zusatzpaket (Standard Bayern,
  `ERP_FEIERTAGE_LAND`), Betriebsruhe, Sonderschichten; Ausfallzeiten je Arbeitsplatz; Befehl `erp_feiertage`
- ✅ Terminierung vorwärts/rückwärts gegen begrenzte bzw. unbegrenzte Kapazität im Tagesraster (Rüst- und Stückzeit
  aus dem Arbeitsgang, Rest bei laufenden Arbeitsgängen), Ausweich auf vorwärts, „Termin gefährdet“, Planungshorizont
- ✅ Neuplanung aller offenen Aufträge nach Endtermin, ab 30 Aufträgen als Job `produktion.neuplanung`
- ✅ Kapazitätsübersicht je Arbeitsplatz und Tag/KW als Heatmap (> 85 % / > 100 %) mit lokalem Chart.js
- ✅ Plantafel (Liste + Gantt-Balken, paginiert, Kartenansicht) und Umplanen per Formular mit Pflichtgrund,
  Fixierung, Umsetzen auf anderen Arbeitsplatz; unveränderliches Umplanungsprotokoll (GoBD-konform)
- ✅ Plan/Ist je Arbeitsgang aus den Stempelzeiten im Auftrag; Bericht `produktion.auslastung` mit Kapazität aus
  Kalender/Schichtmodell und Spalten Geplant, Ist/Plan
- ✅ Dashboard-Widget „Kapazitätsauslastung“ (Profil Fertigungsleitung), Events `produktion.terminiert`/`umgeplant`
- ✅ REST-API nach Standardkonventionen (Schichtmodelle, Kalender, Ausfallzeiten, Auslastung, Arbeitsgänge mit
  Umplanen, Terminieren/Plan-Ist/Neuplanung am Fertigungsauftrag), Rechte über das Modul Produktion
- ✅ Hilfeseite `hilfe/kapazitaet.md`, 31 Tests `apps/produktion/tests_kapazitaet.py`, Mobil-Prüfung 360/768 px
- offen/Grenzen: Tagesraster (Uhrzeiten auf geteilt belegten Tagen sind Richtwerte); Arbeitsgänge strikt
  nacheinander (kein Splitting, keine Überlappung/Transportzeiten), keine Reihenfolge- oder Rüstoptimierung, keine
  Personalqualifikationen oder Schichtpläne je Mitarbeiter; kein Drag & Drop; keine automatische Terminierung bei
  Freigabe (Knopf im Auftrag bzw. Neuplanung); Umplanung plant den verschobenen Arbeitsgang ohne Kapazitätsprüfung
  (Überlast wird sichtbar); regionale Feiertage (z. B. Mariä Himmelfahrt) im Kalender manuell anpassen

### P2 / Punkt 12 – Forecasting & Bestellvorschläge (**umgesetzt** in PR #17, Branch `feature/forecasting`)
- ✅ Verbrauchsprognose je Artikel aus 24 Monaten Lagerabgängen (Lieferschein, Produktion, abzüglich
  Lieferschein-Storno): gleitender Durchschnitt, exponentielle Glättung, Saisonfaktor, automatische Wahl nach
  kleinstem MAPE; Verfahren/Perioden/α je Artikel einstellbar, Prognosegüte (MAPE je Verfahren) und Diagramm
- ✅ Disposition: freier Bestand, Reservierungen, offene Bestellungen (inkl. Entwürfe), FA-Materialbedarf,
  Stücklistenauflösung offener Auftragsmengen von Eigenfertigungsartikeln, Sicherheits-/Meldebestand,
  Wiederbeschaffungszeit, Reichweite, Mindestbestellmenge, Losgröße und Verpackungseinheit
- ✅ Bestellvorschläge mit Begründung, Lieferant (bevorzugt bzw. Hauptlieferant aus dem Katalog) und Staffelpreis;
  Filter, Paginierung 50, Kartenansicht; Aktionen ändern, verwerfen (Pflichtgrund, Sperrfrist) und übernehmen in
  Bestellentwürfe je Lieferant (Nummer erst bei Freigabe, GoBD); unveränderliches Vorschlagsprotokoll und Audit-Log
  (schließt den in Phase 2 verschobenen Punkt „Bestellvorschlag aus Stücklisten-Rohstoffbedarf“)
- ✅ Prognoselauf über Oberfläche, Job `einkauf.prognoselauf` (Zeitplan täglich, standardmäßig inaktiv) und
  Befehl `erp_forecast`; Dashboard-Widget „Bestellvorschläge“ (Profil Sachbearbeiter Einkauf)
- ✅ REST-API `einkauf/bestellvorschlaege`, `einkauf/prognosen`, `einkauf/prognoselaeufe` mit Schema; Rechte über
  das Modul Einkauf (lesen/anlegen/ändern)
- ✅ Hilfeseite `hilfe/forecasting.md`, Einführungsschritt, 40 Tests `apps/einkauf/tests_forecasting.py`
  (inkl. Query-Budget ≤ 15 und konstant), Mobil-Check um Disposition und Prognosen ergänzt
- offen/Grenzen: Nettobedarf zum Stichtag, keine zeitphasige Mehrstufen-MRP; Bedarfstermine in Kalendertagen ohne
  Betriebskalender; kein automatischer Lieferanten- oder Preisvergleich; Fremdwährungspreise aus dem Katalog werden
  nicht umgerechnet (Fallback Artikel-Einkaufspreis); neue Artikel ohne Historie nur über Melde-/Sicherheitsbestand;
  keine Ausreißerbereinigung oder Trendverfahren (z. B. Holt-Winters)

### P2 / Punkt 9 – Lieferantenqualität & Abweichungsmanagement (**umgesetzt** auf Branch `feature/lieferantenqualitaet`)
Die Agenda enthält zu Punkt 9 nur den Titel; Umfang und Standardwerte sind im README dokumentiert.
- ✅ Neues Modul `apps/qualitaet` (Rechte lesen/anlegen/ändern/freigeben/löschen, Menü „Lieferantenqualität“)
- ✅ Scorecard je Lieferant aus Wareneingängen: Termin-, Mengen-, Qualitäts- und Preistreue, ppm, gewichtete Punkte
  (30/20/40/10) mit Abzug für Abweichungen, Klassen A/B/C; Toleranzen, Gewichte und Grenzen über `ERP_LQ_*`;
  konstant vier Abfragen; Lieferantenseite mit 12-Monats-Verlauf
- ✅ Abweichungen/Lieferantenreklamationen mit 8D-Feldern, Workflow Offen → Gemeldet → Maßnahmen → Abgeschlossen,
  Pflichtfelder nach Schwere, Wiedereröffnen/Stornieren mit Begründung, Antwortfrist, Reklamations-PDF,
  Erfassung aus dem Wareneingang, Nummernkreis `QA-`
- ✅ Automatische Abweichung bei QS-Sperre; Lieferantenstatus freigegeben/bedingt/gesperrt mit Bestellsperre
  (Anfragen erlaubt) und verschärfter Eingangsprüfung; Klasse C beim Festschreiben → bedingt + verschärft
- ✅ Festschreiben der Bewertung (Snapshot), unveränderliches Qualitätsprotokoll; GoBD-Trigger für beide Tabellen
  (in `erp_pruefen` aufgenommen)
- ✅ Dashboard-Widget, Offene Freigaben, globale Suche, 2 Berichte, Einführungsschritt, Hilfeseite
  `hilfe/lieferantenqualitaet.md`
- ✅ REST-API `qualitaet/abweichungen`, `qualitaet/lieferantenkennzahlen`, `qualitaet/lieferantenbewertungen`,
  `qualitaet/lieferantenstatus` nach Feature-19-Konventionen; `docs/schema.yml` neu erzeugt
- ✅ 31 Tests `apps/qualitaet/tests.py` (inkl. Query-Budget ≤ 15 und konstant); Mobil-Check um die Qualitätsseiten
  ergänzt und für die Forecasting-Seiten (Liste und Detail) nachgeholt – 64 Aufrufe bei 360/768 px ohne Überlauf
- offen/Grenzen: Kennzahlen werden live berechnet, ein Snapshot entsteht nur beim Festschreiben; Reklamation nur
  als PDF (kein Lieferantenportal, kein automatischer Mailversand); Bewertung je Lieferposition ohne
  Mengengewichtung; Abweichungen ohne Wareneingang wirken nur über den Punktabzug; kein Audit-/Zertifikatsmanagement
  (z. B. ISO-Zertifikate mit Ablaufdatum) und keine Lieferantenselbstauskunft

### P3 / Punkt 2 – Investitionsplanung (Anlagen, AfA) (**umgesetzt** auf Branch `feature/investitionsplanung`)
Die Agenda enthält zu Punkt 2 nur den Titel; Umfang und Standardwerte sind im README dokumentiert.
- ✅ Neues Modul `apps/anlagen` (Rechte lesen/anlegen/ändern/freigeben/löschen, Menü „Anlagen & Investitionen“);
  acht Standard-Anlagenklassen mit Konten (SKR03/SKR04) und Nutzungsdauer nach AfA-Tabelle, neue Konten für
  Sammelposten, Anlagenabgänge und Abschreibungen; Nummernkreise `ANL-` und `IP-`
- ✅ Anlagenstamm mit Aktivierung aus der Eingangsrechnung, automatische GWG-Erkennung (≤ 800 €), Sammelposten,
  Altdatenübernahme, Sperre der Bewertungsfelder nach gebuchter AfA
- ✅ AfA linear (monatsgenau), degressiv mit Wechsel zu linear in den steuerlichen Zeitfenstern (u. a. 07/2025–12/2027
  3-fach/max. 30 %), GWG, Sammelposten 5 Jahre; AfA-Plan je Anlage
- ✅ Monatlicher AfA-Lauf als Sammelbuchung in die Fibu (je Kontenpaar, mit Nachholung, Storno des letzten Laufs);
  Abgang mit AfA bis Abgangsmonat und Restbuchwert auf 2310/6895, Storno
- ✅ Anlagenspiegel je Klasse auf Basis der gebuchten AfA
- ✅ Investitionsplan mit Ablauf Geplant → Genehmigt → Bestellt → Aktiviert (Zurückstellen, Verwerfen,
  Wiederaufnehmen), Vier-Augen-Genehmigung, Budget je Kostenstelle mit Plan/Ist, Plan-AfA für fünf Jahre
- ✅ GoBD-Trigger für AfA-Positionen, Anlagenprotokoll und AfA-Läufe (in `erp_pruefen` aufgenommen)
- ✅ Dashboard-Widget, Offene Freigaben, globale Suche, 3 Berichte, Einführungsschritt, Ereignisse, Demodaten,
  Hilfeseite `hilfe/anlagen.md`
- ✅ REST-API `anlagen/anlagen`, `anlagen/klassen`, `anlagen/afa-laeufe`, `anlagen/investitionen` nach
  Feature-19-Konventionen; `docs/schema.yml` neu erzeugt
- ✅ 41 Tests `apps/anlagen/tests.py` (inkl. Query-Budget ≤ 15 und konstant); Mobil-Check um die Anlagenseiten
  ergänzt – 80 Aufrufe bei 360/768 px ohne Überlauf
- offen/Grenzen: keine Teilabgänge/Zuschreibungen, außerplanmäßige AfA ohne eigenen Ablauf, kein Leasing/IFRS,
  keine Anlagen im Bau mit Teilaktivierung, Investitions-Ist nur aus aktivierten Anlagen (kein Obligo),
  Kostenstelle als Freitext, Veräußerungserlös ohne Fakturierung

### P3 / Punkt 3 – Projektplanung (Meilensteine, Gantt, Budget) (**umgesetzt** auf Branch `feature/projektplanung`)
Die Agenda enthält zu Punkt 3 nur den Titel; Umfang und Standardwerte sind im README dokumentiert.
- ✅ Neues Modul `apps/projekte` (Rechte lesen/anlegen/ändern/freigeben/löschen, Menü „Projekte“), Nummernkreis
  `PRJ-`; Standardprofile Leitung (alle), Vertrieb (lesen/anlegen/ändern), Einkauf/Buchhaltung (lesen)
- ✅ Projekte mit Kunde, Kundenauftrag, Kostenstelle, Projektleitung, Budget je Kostenart; Ablauf Geplant → Aktiv ⇄
  Pausiert → Abgeschlossen/Abgebrochen mit Wiederaufnahme, Budgetänderung nach Start nur mit Freigaberecht
- ✅ Phasen mit Fortschritt und Vorgänger (Ende-Anfang, zyklenfrei), Meilensteine mit Erreicht/Zurücksetzen,
  Verschieben des ganzen Projekts, gewichteter Ist- und zeitlicher Plan-Fortschritt
- ✅ Server-gerendertes Gantt (Projekt und Portfolio) ohne JavaScript, prozentual skaliert – mobil ohne
  horizontales Scrollen
- ✅ Budget vs. Ist je Kostenart aus Bestellungen (Ist/Obligo), Eingangsrechnungen, Fertigungsaufträgen (Material,
  Stempelzeiten; auch automatisch über den Kundenauftrag) und Projektbuchungen (Kosten/Stunden mit Storno);
  Prognose, Rest, Verbrauch, Deckungsbeitrag; Budget- und Terminampel
- ✅ GoBD-Trigger für Projektbuchungen und Projektprotokoll (in `erp_pruefen` aufgenommen); Kennzahlen werden beim
  Abschluss festgeschrieben
- ✅ Dashboard-Widget, globale Suche, Bericht „Projekte Budget vs. Ist“, Einführungsschritt, Ereignisse, Demodaten,
  Hilfeseite `hilfe/projektplanung.md`
- ✅ REST-API `projekte/projekte`, `projekte/phasen`, `projekte/meilensteine`, `projekte/zuordnungen`,
  `projekte/buchungen` nach Feature-19-Konventionen; `docs/schema.yml` neu erzeugt
- ✅ 27 Tests `apps/projekte/tests.py` (inkl. Query-Budget ≤ 15 und konstant); Performance- und Mobil-Check um die
  Projektseiten ergänzt
- offen/Grenzen: kein Ressourcen-/Kapazitätsabgleich und keine Mitarbeiter-Zeiterfassung auf Projekte, kein
  kritischer Pfad, Gantt ohne Drag & Drop, keine Aufteilung eines Belegs auf mehrere Projekte, FA-Kosten ohne
  Gemeinkosten, keine Projektfakturierung/Abschlagsrechnungen, Kostenstelle als Freitext

### P3 / Punkt 10 – Workflows / Freigabeketten (BPM) (**umgesetzt** auf Branch `feature/workflows`)
Die Agenda enthält zu Punkt 10 nur den Titel; Umfang und Standardwerte sind im README dokumentiert.
- ✅ Neues Modul `apps/workflows` (Rechte lesen/anlegen/ändern/freigeben/löschen, Menü „Workflows"), Nummernkreis
  `WF-`; Standardprofile Leitung (alle), Einkauf/Vertrieb/Buchhaltung (lesen)
- ✅ Konfigurierbare Freigabeketten je Prozess (Bestellung, Eingangsrechnung Fibu, DMS-Rechnung, Investition) mit
  Betrags- und Kostenstellenfilter, sequenziellen Stufen (Benutzer, Profil/Gruppe oder Modulrecht), Stufen-Schwellwert,
  Frist und Eskalationsempfänger
- ✅ Freigabesperre in den Fachmodulen (nur bei aktiver Definition), Antrag mit Begründung, automatische Ausführung
  nach letzter Genehmigung, Ablehnung mit Pflichtkommentar, Abbruch durch Antragsteller/Freigeber
- ✅ „Meine Freigaben" (auch in der zentralen Freigabeliste), Vertretungen (Urlaub), Eskalation/Erinnerung nach
  Frist per Hintergrundauftrag (Zeitplan alle 15 Minuten), Vier-Augen-Prinzip
- ✅ Unveränderliches Audit-Protokoll (GoBD-Trigger, in `erp_pruefen`), Statusanzeige auf den Detailseiten
- ✅ Benachrichtigung per E-Mail (Versandpostfach) und Dashboard-Widget „Meine Freigaben", Ereignisse, globale
  Suche, Einführungsschritt, Demodaten, Hilfeseite `hilfe/workflows.md`
- ✅ REST-API `workflows/definitionen`, `workflows/vorgaenge`, `workflows/aufgaben` (inkl. genehmigen/ablehnen),
  `workflows/vertretungen`; `docs/schema.yml` neu erzeugt
- ✅ 30 Tests `apps/workflows/tests.py` (inkl. Rechte- und Query-Budget-Tests ≤ 15 und konstant)
- offen/Grenzen: kein grafischer BPMN-Editor, keine parallelen Stufen oder bedingten Verzweigungen außer Betrag und
  Kostenstelle, Fristen in Kalenderstunden (ohne Arbeitszeitkalender), Vertriebsbelege und Urlaubsanträge nicht im
  Umfang (kein HR-Modul), die Sammelseite `/freigaben/` liegt weiterhin außerhalb des 15-Query-Budgets

### P4 / Punkt 11 – Betriebsrat & Zeiterfassungs-Compliance (**umgesetzt** auf Branch `feature/zeiterfassung-compliance`)
Die Agenda enthält zu Punkt 11 nur den Titel; Umfang und Standardwerte sind im README dokumentiert.
- ✅ Neues Modul `apps/zeiterfassung` (Menü „Zeiterfassung & Compliance", Rechte lesen/anlegen/ändern/freigeben/
  löschen) und getrenntes Rechte-Modul `zeitdaten` für personenbezogene Einzelauswertungen; neues Standardprofil
  „Betriebsrat"; Leitung alle Rechte, Fertigungsleitung lesen/anlegen/ändern + `zeitdaten`
- ✅ ArbZG-Prüfung der Anwesenheiten: > 8 h (Warnung), > 10 h, Ruhezeit < 11 h, Pausen § 4 (30/45 min), > 6 h ohne
  Pause, Sonn- und Feiertagsarbeit (Bundesland + Betriebskalender); Befundliste mit Bewertung (begründet/erledigt),
  täglicher Prüflauf als Hintergrundauftrag, `erp_arbzg_pruefen`
- ✅ Hinweise am Stempel-Terminal (Ruhezeit, nahende/überschrittene 10 h), abschaltbar in der Betriebsvereinbarung
- ✅ Zweckbindung: Einzelauswertungen nur mit Recht `zeitdaten` und gewähltem Zweck, unveränderliches
  Zugriffsprotokoll (auch API); Übersicht nur aggregiert je Lohngruppe ab Mindestgruppengröße (Standard 5)
- ✅ Leistungsprofile nur bei aktiver Betriebsvereinbarung mit dieser Funktion
- ✅ Betriebsvereinbarung mit Gültigkeit, Funktionen, Mindestgruppe und Aufbewahrungsfristen (Entwurf → In Kraft →
  Beendet, unveränderlich nach Inkrafttreten)
- ✅ Löschfristen per täglichem Hintergrundauftrag/`erp_zeit_loeschfristen` mit Vorschau und unveränderlichem
  Löschprotokoll; ohne Vereinbarung keine Löschung
- ✅ Korrekturprotokoll für Anwesenheiten (neu: Korrigieren/Nachtragen) und Auftragsstempelungen mit Hash-Kette und
  DB-Triggern (GoBD, in `erp_pruefen`); „Meine Arbeitszeiten" für jeden Mitarbeiter
- ✅ CSV-Export für den Betriebsrat (nur Gruppenwerte), Dashboard-Widget „ArbZG-Befunde", Einführungsschritt,
  Hilfeseite `hilfe/zeiterfassung.md`, Demodaten inkl. Benutzer `betriebsrat`
- ✅ REST-API `zeiterfassung/vereinbarungen`, `auswertung`, `pruefungslaeufe`, `befunde`, `korrekturen`,
  `zugriffe`, `meine-zeiten`; `docs/schema.yml` neu erzeugt
- ✅ 26 Tests `apps/zeiterfassung/tests.py` (inkl. Rechte-, Trigger- und Query-Budget-Tests ≤ 15 und konstant),
  Mobil-Check 360/768 px ohne Überlauf
- offen/Grenzen: kein Durchschnitt über den Ausgleichszeitraum (8-h-Überschreitungen nur Warnung), kein JArbSchG/
  MuSchG, keine tariflichen Abweichungen nach § 7 ArbZG, Bereitschaftsdienst und Ersatzruhetage (§ 11) nicht
  abgebildet; Auftragsstempelungen werden weder geprüft noch gelöscht; Gruppenbildung nur nach Lohngruppe; keine
  Überstunden-/Arbeitszeitkonten (kein HR-Modul); keine Rechtsberatung

### P4 / Punkt 13 – Intercompany-Buchhaltung (**umgesetzt** auf Branch `feature/intercompany`)
Die Agenda enthält zu Punkt 13 nur den Titel; Umfang und Standardwerte sind im README dokumentiert. Grundannahme:
eine PYRON-Installation je Konzerngesellschaft, Austausch per Datei.
- ✅ Neues Modul `apps/intercompany` (Menü „Intercompany", Rechte lesen/anlegen/ändern/freigeben/löschen);
  Buchhaltung alle Rechte, Leitung lesen + freigeben
- ✅ Gesellschaften mit Kürzel, Geschäftspartner, Land, Beteiligungsquote, Konsolidierungsart und Organschaft;
  eigene Gesellschaft aus den Firmendaten; automatische IC-Forderungs-/Verbindlichkeitskonten je Gesellschaft
  (SKR03/SKR04)
- ✅ IC-Verrechnungen (Leistung, Umlage, Ware, Lizenz, Miete, Darlehen, Zinsen) mit Konto- und
  Steuerschlüssel-Vorschlag (Inland, EU, Drittland, Organschaft), Buchen in die Fibu (IC-JJJJ-nnnnn), Storno mit
  Gegenbuchung
- ✅ Belegaustausch per JSON-Datei mit SHA-256-Prüfsumme; Import legt gespiegelte Entwürfe an (Dublettenschutz)
- ✅ Saldenabstimmung zum Stichtag (ICA-JJJJ-nnnn) mit Partnersaldo manuell oder per Saldenbestätigung,
  Differenzanalyse auf Belegebene, Abschluss mit Begründungspflicht und SHA-256-Siegel
- ✅ Eliminierungsliste (Schulden- sowie Aufwands-/Ertragskonsolidierung, gewichtet nach Konsolidierungsart)
- ✅ GoBD: DB-Trigger für gebuchte Verrechnungen, abgeschlossene Abstimmungen und das Protokoll (in `erp_pruefen`)
- ✅ Dashboard-Widget „Intercompany", drei Standardberichte, Einführungsschritt, Hilfeseite
  `hilfe/intercompany.md`, Demodaten (zwei verbundene Gesellschaften, Verrechnungen, Abstimmungen)
- ✅ REST-API `intercompany/gesellschaften`, `verrechnungen`, `abstimmungen`, `protokoll`, `salden`,
  `eliminierung`; `docs/schema.yml` neu erzeugt
- ✅ 27 Tests `apps/intercompany/tests.py` (inkl. Rechte-, Trigger- und Query-Budget-Tests ≤ 15), Mobil-Check
  360/768 px ohne Überlauf (auch Altlast `/einkauf/prognosen` geprüft – kein Überlauf)
- offen/Grenzen: kein Mehrmandanten-Konzern in einer Datenbank, keine Live-Schnittstelle zwischen Installationen,
  nur EUR, vereinfachte Steuervorschläge, keine Konsolidierungsbuchungen, keine Kapitalkonsolidierung und keine
  Zwischenergebniseliminierung, Darlehen ohne Tilgungs-/Zinsplan

### P5 / A1 – Druckerverwaltung & Druckaufträge über CUPS (**umgesetzt** auf Branch `feature/druckverwaltung`)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt A1.
- ✅ Neues Modul `apps/druck` (Menü „Druck", Recht `druck` lesen/anlegen/ändern/löschen); Fachprofile lesen +
  anlegen, Druckerverwaltung nur Administrator
- ✅ Adapter-Schicht pycups bzw. `lp`/`lpstat` (cups-client), CUPS-Server per `ERP_DRUCK_CUPS_SERVER`; ohne CUPS
  unverändert PDF-Download
- ✅ Drucker mit Papierformat, Schacht, Duplex, Raw-Modus und Status; Testseite; Übernahme der CUPS-Warteschlangen
- ✅ Standarddrucker je Belegart (Lieferschein, Rechnung, Mahnung, Etikett, Sonstige) mit Überschreibung je Benutzer
- ✅ Druckaufträge mit Status, Kopien, Wiederholen/Abbrechen; Versand über `apps/jobs` (`druck.senden`),
  Statusabgleich alle 2 min (`druck.status`)
- ✅ Drucken-Schaltflächen an Beleg, Lieferschein und Mahnung; Raw-/ZPL-Druck vorbereitet (API `quelle=raw`)
- ✅ GoBD: Druck aus dem Archiv-PDF ohne Änderung, Druckdatei mit SHA-256, unveränderliches Druckprotokoll (Trigger,
  in `erp_pruefen`)
- ✅ Hilfeseite `hilfe/druck.md`, REST-API `druck/drucker`, `regeln`, `auftraege`, `protokoll`; `docs/schema.yml`
  neu erzeugt
- ✅ 44 Tests `apps/druck/tests.py` (CUPS gemockt, Rechte, Trigger, Query-Budget ≤ 15), Druck-Seiten im Mobil-Check
- offen/Grenzen: keine Treiberverwaltung, keine Druckkostenabrechnung, kein Sammeldruck, Etikettenlayouts erst mit
  A2; Abnahme am echten Drucker durch den Owner

### P5 / A2 – Etiketten-Designer & Etikettendruck (**umgesetzt** auf Branch `feature/etiketten`)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt A2.
- ✅ Neues Modul `apps/etiketten` (Recht `etiketten`: lesen/drucken) und Rechte-Modul `etiketten_vorlagen`
  (Vorlagen pflegen, nur Administrator) – Pflegen getrennt von Drucken
- ✅ Formate in mm (Rolle/Bogen, Spalten × Zeilen, Ränder, Abstände); Standardformate 100 × 50, 62 × 29 und A4 3 × 7
  per Datenmigration – nicht löschbar, kopierbar; sieben Standardvorlagen
- ✅ Vorlageninhalt als JSON mit Schema-Version, unveränderliche Versionshistorie (SHA-256, Wiederherstellen als neue
  Version); Vorschau als PDF und SVG
- ✅ WYSIWYG-Designer offline (Vanilla-JS, ohne CDN): Text, Variablen, Linie, Rahmen, Bild/Logo, Code-128, EAN-13,
  Code-39, DataMatrix (ppf-datamatrix), QR (segno)
- ✅ Druck über A1: PDF oder ZPL (Raw-Drucker), Anzahl, Startposition auf dem Bogen; Download ebenfalls protokolliert
- ✅ Etikett-Schaltflächen an Artikel, Lagerort/Lagerplatz, Charge/Seriennummer, Wareneingang und Lieferschein
  (Packstücke); Datenquellen-Resolver je Kontext mit Leserecht-Prüfung
- ✅ GoBD: Trigger für Versionen und Etikettenprotokoll (in `erp_pruefen`)
- ✅ Hilfeseite `hilfe/etiketten.md`, REST-API `etiketten/formate`, `vorlagen`, `protokoll`; `docs/schema.yml`
  neu erzeugt
- ✅ 41 Tests `apps/etiketten/tests.py` (Rendering je Barcode, EAN-Prüfziffer, Variablen, ZPL, Versionierung, Rechte,
  API, Query-Budget ≤ 15), Etiketten-Seiten im Mobil-Check
- offen/Grenzen: keine Bedingungslogik in Vorlagen (v1), ZPL ohne Bilder, keine Drehung, `{seriennummer}` nur bei
  Seriennummern-Chargen; Abnahme am echten Etikettendrucker durch den Owner

### P5 / B1 – Retouren/RMA (Kundenreklamationen) (**umgesetzt** auf Branch `feature/rma`)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt B1.
- ✅ Neues Modul `apps/rma` (Recht `rma`: lesen/anlegen/freigeben/ändern/löschen) – Anlegen, Genehmigen und
  Entscheiden getrennt; Nummernkreis RMA-JJJJ-NNNNN, Gründe-Katalog
- ✅ Ablauf Antrag → Genehmigung (optional Freigabekette „rma.genehmigung“) → Wareneingang in den Sperrbestand →
  Befund/Prüfung → Entscheidung je Position → Erledigung; Gewährleistungsprüfung mit Kulanz-Kennzeichen
- ✅ Antrag aus dem Lieferschein mit Mengenprüfung, Charge/Seriennummer und Preisübernahme; freie Retouren
- ✅ Lagerbewegung „Retoure“ (Quelle `rma`): Sperrbestand, Wiedereinlagerung, Sperrlager, Verschrottung, Reparatur,
  Rücksendung an Lieferant mit Lieferantenreklamation (`apps/qualitaet`)
- ✅ Gutschrift über den bestehenden Belegweg inkl. Fibu-Buchung und Hashketten, Ersatzauftrag, Reparatur, Ablehnung
- ✅ RMA-Beleg und Retourenschein (Code-128 + QR) als PDF, Druck über A1
- ✅ Auswertung (Quote je Artikel/Kunde, Gründe, Kosten), drei Berichte, Dashboard-Kachel
- ✅ GoBD: unveränderliches Protokoll (Trigger, in `erp_pruefen`), nie löschen
- ✅ Hilfeseite `hilfe/rma.md`, REST-API `rma/rueckgaben`, `gruende`, `protokoll`, `statistik`; `docs/schema.yml`
  neu erzeugt
- ✅ 16 Tests `apps/rma/tests.py` (Status, Beträge, Lager, Charge, Statistik, Rechte, API, Query-Budget ≤ 15,
  GoBD-Trigger), RMA-Seiten im Mobil-Check
- offen/Grenzen: Rücksendeetikett-Kontext im Etiketten-Designer (A2) als Folgepunkt, E-Mail des Retourenscheins
  über `apps/postfach` als Folgepunkt, kein Kunden-Selbstservice (E8), Gutschrift nur mit Rechnungsbezug

### P5 / B2 – Inventur-Ausbau (**umgesetzt** auf Branch `feature/inventur-ausbau`, PR #28)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt B2. Aufbauend auf der bestehenden Inventur in
`apps/lager` (keine neue App).
- ✅ Stichtags- und permanente Inventur je Lagerort, optional Zone (`Lagerplatz.zone`) und Artikelbereich; keine
  überlappenden laufenden Inventuren
- ✅ Zählaufträge je Zone mit Zählperson, Blindzählung, Zweitzählung mit Toleranz (optional andere Person),
  Zurückweisen zur Nachzählung, Freigabe
- ✅ Mobile Zählung mit Barcode-Scan (Zähletikett, Lagerplatz, Artikel/EAN, Charge, Seriennummer), Nachtrag,
  Chargen-/SN-Zählung, Touch-Ziele ≥ 44 px
- ✅ Zähletiketten über A2 (Datenkontext „Zähletikett (Inventur)" mit Standardvorlage)
- ✅ Bewertung zum Bestandspreis (gleitender Ø, ersatzweise EK), Inventurwert/Differenzwert, CSV
- ✅ Buchungssperre oder Fortschreibung je Inventur einstellbar
- ✅ Rechte: Zählen (*aendern*) getrennt von Freigeben (*freigeben*), Storno (*loeschen*)
- ✅ GoBD: unveränderliches Inventurprotokoll, Festschreibung gebuchter Inventuren per DB-Trigger (alle drei in
  `erp_pruefen`), Differenzen nur als Inventurkorrektur im Lagerjournal
- ✅ Hilfeseite `hilfe/inventur.md`, REST-API `inventuren` (mit Aktionen), `inventurpositionen`,
  `inventurprotokoll`; `docs/schema.yml` neu erzeugt
- ✅ 19 Tests `apps/lager/tests_inventur.py` (Differenzbuchung, Zweitzählungsauslöser, Sperre/Fortschreibung,
  Bewertung, Rechte, GoBD, Scan, API, Query-Budget ≤ 15), Inventur-Seiten im Mobil-Check
- offen/Grenzen: keine Kamera-Barcode-Erkennung im Browser (Hardware-Scanner), keine Offline-Zählung, Bewertung nur
  gleitender Ø (kein Niederstwertprinzip/FIFO), keine automatische Fibu-Buchung der Inventurdifferenzen, Zonen
  manuell am Lagerplatz pflegen

### P5 / C1 – Zoll-Stammdaten & Referenzkalkulation (**umgesetzt** auf Branch `feature/zoll-kalkulation`, PR #29)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt C1. Neue App `apps/zoll`.
- ✅ Artikel: Zolltarifnummer mit Formatprüfung (8/10-stellig, Normalisierung), Ursprungsland, Netto-/Bruttogewicht,
  Präferenzkennzeichen (Migration `stammdaten 0008`)
- ✅ Zollsätze je Warennummer (Präfix)/Land mit Gültigkeitszeitraum, Satzprüfung, CSV-Import mit Fehlerzeilen und
  Prüfmodus
- ✅ Einfuhr-Referenzkalkulation (Zollwert, Zoll, EUSt, Nebenkosten, Einstandspreis) aus Bestellung, Artikel oder
  frei; Aufteilung nach Wert/Gewicht, Fremdwährung, Präferenz- und manueller Satz
- ✅ Artikelbewertung: Referenz-Einstandspreis am Artikel, Bericht `zoll.einstandspreise`
- ✅ Rechte: Zollsätze pflegen nur mit *stammdaten/aendern*; Kalkulation mit *einkauf/anlegen*
- ✅ GoBD: Kalkulationen als Referenzwert gekennzeichnet und unveränderbar, Sätze ohne Rückwirkung (drei Trigger in
  `erp_pruefen`)
- ✅ Hilfeseite `hilfe/zoll.md`, REST-API `zoll/saetze` (`finden`, `beenden`) und `zoll/kalkulationen`
  (`berechnen`); `docs/schema.yml` neu erzeugt
- ✅ 31 Tests `apps/zoll/tests.py` (Rechenbeispiele mit festen Werten, CSV-Fehlerzeilen, Formatprüfung, Rechte, API,
  Query-Budget ≤ 15, GoBD-Trigger), Zoll-Seiten im Mobil-Check
- offen/Grenzen: keine EZT-Online-Abfrage, keine ATLAS-Anmeldung, kein Zollbescheid; keine Antidumping-/
  Ausgleichszölle, Kontingente, Verbrauchsteuern oder Zollwert-Hinzurechnungen; Nebenkosten nicht in der
  EUSt-Bemessung; Referenz-Einstandspreis ohne Auswirkung auf Lagerbewertung

### P5 / C2 – Intrastat-Meldungen (**umgesetzt** auf Branch `feature/intrastat`, PR #30)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt C2. Neue App `apps/intrastat`.
- ✅ Erfassung Eingang (Wareneingang, EU-Lieferant) und Versendung (gebuchte Lieferscheine, EU-Lieferland) mit
  Warennummer, Partner-/Ursprungsland, Eigenmasse, Rechnungsbetrag, Art des Geschäfts, Verkehrszweig, Bundesland,
  USt-IdNr. und Lieferbedingung (Info); Einzelvorgänge je Position nachvollziehbar
- ✅ Aggregation je Warennummer/Land/Merkmalen, Schwellenprüfung (Vorjahr, kumuliert im laufenden Jahr, manuell),
  12-Monats-Übersicht mit Abgabefrist
- ✅ Plausibilitätsprüfung (Fehler sperren den Abschluss), Positionskorrektur im Entwurf
- ✅ Export INSTAT/XML 6.2 und CSV für IDEV, Beispieldateien `docs/beispiele/intrastat_*`
- ✅ Rechte-Modul `intrastat` (anlegen/aendern/freigeben/loeschen), Profile Buchhaltung, Leitung, Einkauf, Vertrieb
- ✅ GoBD: Abschluss mit SHA-256, drei Trigger in `erp_pruefen`, Korrektur nur als Berichtigungsmeldung
- ✅ Hilfeseite `hilfe/intrastat.md`, REST-API `intrastat/meldungen` und `intrastat/positionen`;
  `docs/schema.yml` neu erzeugt
- ✅ 28 Tests `apps/intrastat/tests.py` (Aggregation, Schwellen, Plausibilität, Export gegen Beispieldateien, GoBD,
  Berichtigung, Rechte, API, Query-Budget ≤ 15), Intrastat-Seiten im Mobil-Check
- offen/Grenzen: keine direkte Übermittlung (manueller Upload in IDEV); Formate und Schwellen vor Produktivbetrieb
  mit Steuerberater/Destatis abgleichen; Retouren, Gutschriften, Lohnveredelung, Dreiecksgeschäfte nicht automatisch;
  Feiertage in der Abgabefrist nicht berücksichtigt

### P5 / E1 – Versanddienstleister & Versandetiketten (**umgesetzt** auf Branch `feature/versanddienstleister`, PR #32)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt E1. Neue App `apps/paketversand`
(`apps/versand` mit Touren und Versandlager bleibt unverändert).
- ✅ Adapter-Schicht `paketversand.adapter` mit Mock (Default, ohne Netz), DHL, DPD, UPS und GLS:
  Sendungsanlage, Etikett (PDF/ZPL), Sendungsverfolgung und Storno; Sandbox je Dienstleister
- ✅ Sendung aus dem Lieferschein mit 1..n Packstücken (Vorschlag nach Gewicht und Höchstgewicht),
  Versandetikett vom Dienstleister oder aus der A2-Vorlage (neuer Kontext „Versand“), Druck über A1
  (Belegart „Etikett“), Sendungen und Packstücke auf dem Lieferschein sichtbar
- ✅ Fehlerfälle „Adresse ungültig“, „Zeitüberschreitung“ und Dienstleisterfehler mit verständlicher Meldung
  und Eintrag im Protokoll
- ✅ Rechte-Modul `paketversand` (lesen/anlegen/aendern/loeschen), Profile Lagerist, Vertrieb, Leitung;
  Zugangsdaten verschlüsselt (`enc1:`, Schlüssel `ERP_MAIL_SCHLUESSEL`) oder per Env `ERP_VERSAND_<CODE>_<FELD>`
- ✅ GoBD: Lieferschein unverändert, unveränderbares Versandprotokoll (Sendungsnummer, Etikett-SHA-256,
  Druck, Tracking, Storno, Fehler), vier Trigger in `erp_pruefen`
- ✅ Hilfeseite `hilfe/paketversand.md`, REST-API `paketversand/sendungen`, `paketversand/dienstleister`,
  `paketversand/protokoll`; `docs/schema.yml` neu erzeugt; Kommando `paketversand_verfolgen`
- ✅ 28 Tests `apps/paketversand/tests.py` (DHL, DPD, UPS vollständig gemockt, Fehlerfälle, GoBD-Trigger,
  Verschlüsselung, Rechte, API, Query-Budget ≤ 15) und Versand-Fall in `apps/etiketten/tests.py`;
  Paketversand-Seiten im Mobil-Check
- offen/Grenzen: HTTP-Adapter nur gegen gemockte Antworten getestet, Abnahme mit Sandbox-Zugang vor
  Produktivbetrieb; DHL legt je Packstück eine eigene Sendung an; keine Zoll-/Exportdokumente, keine
  Abholaufträge, keine Tracking-Webhooks (nur Abfrage); GLS-Etikett vereinfacht. Vom Owner für später
  vorgemerkte RMA-Folgepunkte (hier nicht umgesetzt): Rücksendeetikett im Etiketten-Modul und E-Mail-Versand des
  Retourenscheins über das Postfach

### P5 / E2 – Umsatzsteuer-Voranmeldung, ZM, OSS (ELSTER-Export) (**umgesetzt** auf Branch `feature/ustva`, PR #33)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt E2. Neue App `apps/ustva`.
- ✅ UStVA-Kennzahlen aus der Fibu je Steuerschlüssel (Kz 81, 86, 41, 43, 89/61, 84/85/67, 66 …, Kz 83),
  Zusammenfassende Meldung je USt-IdNr. und Art L/S/D, OSS-Meldung je Mitgliedstaat und Steuersatz;
  Zuordnung von Steuerschlüsseln zu ZM-Art bzw. OSS-Land; Zeiträume monatlich/vierteljährlich mit Fristen
  (Dauerfristverlängerung) und Übersicht überfälliger Meldungen
- ✅ Export als Datei, keine Direktübermittlung: UStVA als ELSTER-XML „Anmeldungssteuern" (Testmerker) und CSV,
  ZM als CSV im BZStOnline-Importformat und XML, OSS als CSV/XML; Vorschau vor der Abgabe
- ✅ Tests: Kennzahlenzuordnung je Steuerschlüssel, Rundung (Bemessungsgrundlage abgerundet, Steuer aus gerundeter
  Bemessungsgrundlage, negative Werte), Korrekturmeldung (Kz 10), ZM, OSS, Fristen
- ✅ Rechte-Modul `ustva`: nur Buchhaltung (alle Rechte) und Leitung (lesen/freigeben)
- ✅ GoBD: Freigabe durch den Steuerberater dokumentiert (Name, Datum, Vermerk, Werte-SHA-256), abgegebene Meldungen
  mit archivierten Exportdateien (SHA-256) festgeschrieben; drei Trigger in `erp_pruefen`; unveränderliches Protokoll
- ✅ Hilfeseite `hilfe/ustva.md`, REST-API `ustva/meldungen`, `ustva/zeilen`, `ustva/protokoll`;
  `docs/schema.yml` neu erzeugt
- ✅ 19 Tests `apps/ustva/tests.py` (inkl. Rechte, API, GoBD-Trigger, Query-Budget ≤ 15); USt-Seiten im Mobil-Check
- offen/Grenzen: keine Direktübermittlung über ERiC; ELSTER-XML nicht gegen das offizielle Schema validiert
  (Abstimmung mit dem Steuerberater vor Produktivbetrieb); Feiertage in Fristen nicht berücksichtigt; keine
  Sondervorauszahlung (Kz 39), keine Umsatzsteuer-Jahreserklärung

### P5 / E3 – Instandhaltung / Wartungsplanung (**umgesetzt** auf Branch `feature/instandhaltung`, PR #34)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt E3. Neue App `apps/instandhaltung`.
- ✅ Wartungspläne je Arbeitsplatz und/oder Anlage, zeitbasiert, zählerbasiert oder beides („was zuerst eintritt"),
  mit Vorlauf, Checkliste, Ersatzteilen und optional automatischer Einplanung; Zähler mit unveränderbaren
  Ablesungen; Wartungsaufträge (planmäßig, Störung, sonstig); Störmeldungen mit Übernahme oder Ablehnung
- ✅ Einplanung als genau eine Ausfallzeit (Grund Wartung/Störung) in der Kapazitätsplanung, Umplanen/Kürzen/Storno
  pflegen sie mit; Ersatzteilentnahme und -rückgabe als Lagerbewegung (Beleg = Auftragsnummer, Charge)
- ✅ Täglicher Standard-Zeitplan „Instandhaltung: Wartungsfälligkeiten" (Job `instandhaltung.faelligkeit`)
- ✅ Rechte-Modul `instandhaltung`: Melden (anlegen) getrennt von Planen (aendern), Erledigen (freigeben),
  Stornieren (loeschen); neues Profil **Instandhaltung**; Produktion/Terminal melden, Fertigungsleitung alles
- ✅ GoBD: Wartungsnachweis mit SHA-256 beim Erledigen; vier Trigger (`ih_auftrag_gobd`,
  `ih_entnahme_unveraenderlich`, `ih_zaehlerstand_unveraenderlich`, `ih_protokoll_unveraenderlich`) in `erp_pruefen`
- ✅ Mobile Seite „Störung melden" (≥ 44 px), Hilfeseite `hilfe/instandhaltung.md`, REST-API unter
  `/api/v1/instandhaltung/`, `docs/schema.yml` neu erzeugt
- ✅ 22 Tests `apps/instandhaltung/tests.py` (Fälligkeit, Job/Zeitplan, Kapazitätswirkung, Ersatzteile,
  Nachweis/GoBD-Trigger, Rechte, API, Hilfe, Query-Budget ≤ 15); Instandhaltungsseiten im Mobil-Check
- offen/Grenzen: keine automatische Zählerübernahme aus BDE/Maschinensteuerung; keine Fremdfirmen-Bestellung aus
  dem Auftrag; keine Kostenauswertung je Anlage; Wartungen nur an einer Anlage (ohne Arbeitsplatz) wirken nicht in
  der Kapazitätsplanung

### P5 / E4 – Gefahrgut / Gefahrstoffe (ADR, SDB) (**umgesetzt** auf Branch `feature/gefahrgut`, PR #35)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt E4. Neue App `apps/gefahrgut`.
- ✅ Gefahrgutdaten am Artikel, pflegbare UN-Stammtabelle mit CSV-Import und Demo-Grunddaten
- ✅ SDB im DMS mit Versionsstand, unveränderbar (Trigger), Warnung bei veraltetem SDB (Übersicht, Lieferschein, Job)
- ✅ Prüfung und Beförderungspapier nach ADR 5.4.1 (PDF, archiviert mit Prüfsumme, Nummernkreis)
- ✅ 1000-Punkte-Berechnung inkl. LQ, Freistellungsanzeige
- ✅ Gefahrgutetiketten über A2/A1, Sperre/Warnung im Paketversand ohne Dienstleister-Freigabe
- ✅ Eigenes Recht „Gefahrgutdaten pflegen", Profil Gefahrgutbeauftragter; Tests, REST-API, Hilfe
- **Rechtlicher Hinweis:** Die Umsetzung orientiert sich am ADR 2025 (Beförderungspapier 5.4.1, Freistellung 1.1.3.6, LQ 3.4, EQ 3.5). Die Software ersetzt keinen Gefahrgutbeauftragten: Stammdaten, Vorlagen und Abläufe sind vor dem Produktivbetrieb durch den Gefahrgutbeauftragten zu prüfen; die UN-Grunddaten sind nur ein Auszug und keine amtliche Tabelle A.

### P5 / E5 – Preislisten, Staffeln & Rabattmatrix (**umgesetzt** auf Branch `feature/preisfindung`)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt E5. Neue App `apps/preise`.
- ✅ Preislisten (Kunde/Kundengruppe/alle) mit Gültigkeit, Priorität, Mengenstaffeln, Nettopreisliste
- ✅ Rabattmatrix Kunde/Kundengruppe × Artikel/Artikelgruppe, Preisfindungsreihenfolge dokumentiert (`hilfe/preise.md`)
- ✅ Preisherkunft je Position in Angebot, Auftrag und Beleg; Preisauskunft (Oberfläche und API)
- ✅ Tests für alle Ebenen, Prioritäten, Matrix-Zellen und Gültigkeitsgrenzen
- ✅ Recht „Preise pflegen“ getrennt von der Belegerfassung, Profil Preisverantwortlicher
- ✅ GoBD: Preise in Positionen kopiert (festgeschriebene Belege unverändert), Preisprotokoll mit Trigger
- offen/Grenzen: keine Währungspreislisten, keine Rabattkumulation, keine Einkaufspreislisten

### P5 / E6 – Prüfmittel & Qualitätsdokumentation (8D, Erstmuster) (**umgesetzt** auf Branch `feature/pruefmittel`)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt E6. Neue App `apps/pruefmittel`.
- ✅ Prüfmittelverwaltung mit Kalibrierintervall, Warnfrist, Ampel; täglicher Job sperrt überfällige Prüfmittel
- ✅ Kalibriernachweise (PDF), Sperre bei „n. i. O.“, Entsperren erst nach Kalibrierung „i. O.“
- ✅ 8D-Workflow D1–D8 mit Pflichtfeldern je Stufe, Anlage aus Abweichung (Lieferant) oder RMA (Kunde)
- ✅ Erstmusterprüfbericht mit messenden/attributiven Merkmalen, Prüfmittelprüfung, Entscheidung, PDF
- ✅ Rechte-Modul `pruefmittel`, Profil Qualitätsbeauftragter
- ✅ GoBD: Kalibriernachweise sowie abgeschlossene 8D-Reports/EMPB per Trigger unveränderbar, QS-Protokoll
- offen/Grenzen: keine MSA/GR&R, keine Prüfmittel-Ausleihe, kein PPAP-Paket, Anhänge nur über das DMS

### P5 / E7 – Stücklistenrevisionen / Änderungswesen (ECO) (**umgesetzt** auf Branch `feature/aenderungswesen`)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt E7. Neue App `apps/aenderungswesen`.
- ✅ Revisionen für Stücklisten und Arbeitspläne mit Gültigkeit ab Datum oder Charge
- ✅ Änderungsantrag mit Freigabe-Workflow und Vier-Augen-Prinzip, PDF mit Freigabenachweis
- ✅ Fertigungsaufträge verwenden die gültige Revision; laufende FA bleiben unverändert
- ✅ Vergleich zweier Revisionen (Oberfläche, API, PDF)
- ✅ Rechte-Modul `aenderungswesen` (Beantragen getrennt von Freigeben), Profil Arbeitsvorbereitung
- ✅ GoBD: freigegebene Revisionen und entschiedene Anträge per Trigger unveränderbar, Änderungsprotokoll
- offen/Grenzen: keine mehrstufige Änderung über Baugruppen, ein offener Antrag je Erzeugnis

### P5 / E8 – Kunden-/Lieferantenportal (**umgesetzt** auf Branch `feature/portale`)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt E8. Neue App `apps/portale`.
- ✅ Getrenntes Portal `/portal/` mit eigenen Portalbenutzern (kein Django-Benutzer), eigener Sitzung und Cookie,
  Einladung/Passwort-Reset per Einmal-Link, Sperren/Deaktivieren
- ✅ Kundenportal: Belege mit Download des archivierten PDFs, Auftragsstatus, offene Posten (Rolle Kunde mit Buchhaltung)
- ✅ Lieferantenportal: eigene Bestellungen, Lieferantenbestätigungen (Bestätigung/Termin/Ablehnung), interne Übernahme
- ✅ Datensatztrennung, Sitzungs-Timeout und Rate-Limit/Lockout durch Tests nachgewiesen
- ✅ Rechte-Modul `portale`, Profil Portalverwaltung; Portalrollen ohne Zugriff auf das interne ERP
- ✅ GoBD: nur archivierte PDFs, keine Belegänderung, Zugriffsprotokoll und Bestätigungen per Trigger unveränderbar
- offen/Grenzen: keine Zwei-Faktor-Anmeldung, keine Selbstregistrierung, ein Partner je Portalbenutzer, keine
  Portal-REST-API für Externe, kein Dokument-Upload durch Lieferanten

### P5 / E9 – Vertragsverwaltung mit Fristen (**umgesetzt** auf Branch `feature/vertraege`)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt E9. Neue App `apps/vertraege`.
- ✅ Kunden-, Lieferanten- und sonstige Verträge mit Laufzeit, Mindestlaufzeit, Kündigungsfrist, Verlängerungsautomatik
- ✅ Fristenberechnung inkl. Monatsende, Fristenkalender, täglicher Job mit Verlängerung/Beendigung und Erinnerung
- ✅ Freigabe mit SHA-256-Nachweis, optional über Workflow `vertraege.freigabe`
- ✅ Dokumente im DMS (Upload/Verknüpfung, versioniert), Vertragsblatt-PDF
- ✅ Rechte-Modul `vertraege`, Profil Vertragsverwaltung, vertrauliche Verträge nur für berechtigte Gruppen
- ✅ GoBD: Versionshistorie mit Hashkette, Verträge nicht löschbar, Protokoll per Trigger unveränderbar
- offen/Grenzen: keine Währungsumrechnung in Kennzahlen, kein iCal-Export, keine Vertragsvorlagen

### P5 / E10 – Zwei-Faktor-Anmeldung & Passwortrichtlinie (**umgesetzt** auf Branch `feature/2fa`)
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt E10. Erweiterung des Moduls Core.
- ✅ TOTP-2FA (pyotp, QR-Code per segno + Einrichtungsschlüssel), Replay-Schutz, mehrere Geräte je Benutzer
- ✅ Wiederherstellungscodes (10, gehasht, einmalig), Login-Zwischenschritt, Kontoseite „Mein Konto → Sicherheit"
- ✅ Pflicht je Profil/Superuser (Standard Administrator, Buchhaltung, Leitung) mit Übergangsfrist (14 Tage)
- ✅ Passwortrichtlinie: Länge 12, 3 Zeichenklassen, Historie 5, optionaler Ablauf mit Zwangswechsel, Sperre nach
  5 Fehlversuchen (15 Minuten) – als Django-Password-Validators und Sperr-Backend vor LDAP
- ✅ Admin: 2FA zurücksetzen, entsperren, Passwortwechsel erzwingen – nur mit Recht Verwaltung „ändern"
- ✅ Sicherheitsprotokoll append-only (Trigger + SHA-256-Kette, `erp_pruefen`), TOTP-Geheimnisse Fernet-verschlüsselt
- ✅ Verträglich mit LDAP (Sperre ohne Bind, 2FA auch für LDAP) und API-Token (Code beim Token-Abruf,
  Basic-Auth bei 2FA abgelehnt); REST-API `/api/v1/sicherheit/...`
- offen/Grenzen: kein WebAuthn/FIDO2, keine SMS-/E-Mail-Codes, kein „Gerät merken", Portal-Login ohne 2FA
### P5 / D1 – Kalkulation: BAB, Zuschlagssätze, Vor-/Angebotskalkulation (**umgesetzt** auf Branch `feature/kalkulation-bab`, PR #31)
> Hinweis: PR #31 wurde versehentlich in `feature/intrastat` statt in `main` gemergt. Nachgeholt über Branch
> `feature/kalkulation-bab-main` (Commits per Cherry-Pick, Konflikte mit E1–E10 aufgelöst, Arbeitsplan über die
> gültige ECO-Revision aus E7).
Umfang und Abnahmekriterien laut `docs/Feature_Agenda_P5.md`, Abschnitt D1. Neue App `apps/kalkulation`.
- ✅ Grundlagen: Kostenstellen (Vorkosten-, Material-, Fertigungs-, Verwaltungs-, Vertriebsstellen), Kostenarten mit
  Kontenbereich aus der Fibu, Verteilungsschlüssel, innerbetriebliche Leistungsbeziehungen
- ✅ BAB je Monat (Kostenarten × Kostenstellen) aus Fibu-Salden plus manuellen Kostenzeilen; Umlage nach
  Stufenleiter- oder Gleichungsverfahren; Zuschlagsbasen (Material-/Lohneinzelkosten, Herstellkosten des Umsatzes)
- ✅ Zuschlagssätze (MGK, FGK, VwGK, VtGK) und Stundensätze je Arbeitsplatz mit Gültigkeitszeitraum; Übernahme aus
  abgeschlossenem BAB; neuer Satz beendet den Vorgänger am Vortag
- ✅ Vorkalkulation für Artikel (Stückliste erste Ebene + Arbeitsplan) und Fertigungsauftrag, Angebotskalkulation mit
  Gewinnaufschlag, Kundenskonto und -rabatt (bis Listenverkaufspreis), Soll/Ist-Vergleich mit Nachkalkulation des FA
- ✅ Rechte-Modul `kalkulation`: *lesen* getrennt von *aendern* (Sätze/Grundlagen pflegen) und *freigeben*
  (BAB abschließen, Sätze übernehmen, festschreiben); Profile Buchhaltung, Leitung, Vertrieb, Einkauf, Produktion
- ✅ GoBD: abgeschlossene BAB-Perioden und festgeschriebene Kalkulationen mit SHA-256 unveränderbar (drei Trigger in
  `erp_pruefen`); Kalkulationen speichern eine Momentaufnahme, verwendete Sätze sind gesperrt (keine Rückwirkung)
- ✅ Hilfeseite `hilfe/kalkulation.md`, REST-API `kalkulation/*` (8 Endpunkte, Aktionen `berechnen`, `abschliessen`,
  `uebernehmen`, `festschreiben`, `kopieren`, `soll-ist`); `docs/schema.yml` neu erzeugt
- ✅ 24 Tests `apps/kalkulation/tests.py` (Lehrbuchbeispiele Stufenleiter/Gleichung, Zuschlagsrechnung,
  Periodenabgrenzung, GoBD-Trigger, Rechte, API, Query-Budget ≤ 15), Kalkulations-Seiten im Mobil-Check
- offen/Grenzen: Kostenstellenstruktur und Umlageverfahren mit Steuerberater/Controlling abstimmen; Stücklisten nur
  erste Ebene; Ist-Platzkosten im Soll/Ist mit dem Platzkostensatz aus dem Stamm; keine Deckungsbeitrags- oder
  Prozesskostenrechnung; keine automatische Übernahme des Angebotspreises in Angebote

### P6 / A1 – Kennzahlenbibliothek (**umgesetzt** auf Branch `feature/kennzahlen-bibliothek`)

Neue App `apps/kennzahlen`; Details, Bestandsanalyse und Entwickleranleitung in [Kennzahlen.md](Kennzahlen.md).

- ✅ Bestandsanalyse (Cockpit, Bericht Ausschussquote, FA-Fortschritt, Leistungsgrad, Kapazität, Kalkulation,
  Dashboard-Widgets); doppelte Ausschussquoten-Berechnung von Cockpit und Bericht in die Bibliothek überführt,
  `Fertigungsauftrag.fortschritt_prozent` nutzt die Bibliotheksformel
- ✅ Registry im Code (`@kennzahl`) mit Schlüssel, Name, Beschreibung, Formel, Datenquelle, Einheit, Filtern
  (Zeitraum, Arbeitsplatz/Produktionslinie, Artikel, Auftrag), Mindestdatenbasis und Aktualität
- ✅ Kennzahlen Auftragsfortschritt, Ausschussquote, Termintreue, Durchlaufzeit; Ergebnis mit Wert, Datenstand und
  Status (gültig / zu wenig Daten / veraltet / Fehler) – fehlende Daten nie als 0
- ✅ Deterministisch (Stichtag statt Uhrzeit, Tests), Seite **Kennzahlen** mit Definitionen und Probeberechnung,
  REST-API `GET /api/v1/kennzahlen/` (paginiert, gefiltert), Rechte-Modul `kennzahlen` (lesen)
- ✅ ≤ 15 Abfragen konstant zur Datenmenge (Seite 10, API 7), p95 ≈ 12 ms; optionaler Cache über
  `apps.core.cache.kennzahl` mit Versions-Invalidierung; keine personenbezogenen Kennzahlen
- ✅ Hilfeseite `hilfe/kennzahlen.md`, `docs/schema.yml` neu erzeugt, Mobil-Check (768 px)
- offen/Grenzen: Leistungsgrad bewusst nicht aufgenommen (personenbezogen, bleibt bei Akkord); Durchlaufzeit in
  Kalendertagen (nicht Betriebskalender); Termintreue nur für Aufträge mit Endtermin; Auftragsfortschritt ist eine
  Momentaufnahme (kein historischer Stichtag); Kapazitätsauslastung und Dashboard-Zähler folgen mit A2

### P6 / A2 – Konfigurierbare Produktions-Dashboards (**umgesetzt**, PR #45 in `main`)

Neue App `apps/hallenmonitor` (Menü **Produktions-Dashboards**); Details und Entwickleranleitung in
[Dashboards.md](Dashboards.md), Betrieb in `deploy/INSTALLATION.md` Abschnitt 49.

- ✅ Produktionslinien mit Arbeitsplätzen; beliebig viele Monitore je Linie, Linien unabhängig konfigurierbar
- ✅ Standard-Widgets: laufender und nächster FA (Soll/Ist, Fortschritt), Material, Kennzahlen aus der
  Kennzahlenbibliothek (keine Parallelberechnung), Arbeitsanweisungen, fällige Prüfmittel, Wartung/Störungen
- ✅ Konfiguration im Browser (Widgets, Layout, Filter, Schwellen, Intervall), Entwurf → Vorschau → Freigabe,
  unveränderliche Versionen mit Wiederherstellung, Vorlagen je Linie oder für alle Linien
- ✅ Vollbild-Anzeige mit Polling, Datenstand je Widget, sichtbarer Aktualisierungsfehler, „keine Daten“ statt 0,
  Fehlerisolation je Widget; ohne Maschinenanbindung nutzbar
- ✅ Keine personenbezogenen Daten; Rechte-Modul `hallenmonitor` (lesen/anlegen/aendern/freigeben/loeschen),
  Widgets nur mit Leserecht des Quellmoduls, Profil „Hallenmonitor“ für Kiosk-Benutzer
- ✅ Abfragebudget ≤ 15: 12 Abfragen je Anzeige/Datenabruf bei warmem Kennzahlen-Cache, p95 ≈ 22 ms; Widget-Registry erweiterbar
  per Doku; Hilfeseite `hilfe/hallenmonitor.md`
- offen/Grenzen: Polling statt Push (WebSocket); Prüfmittel-Zuordnung über Standorttext (kein Fremdschlüssel);
  keine Maschinen-/BDE-Daten, keine Taktzeit- oder OEE-Anzeige; Kiosk-Anmeldung über normale Sitzung
  (siehe INSTALLATION §49); kalter Cache bis ca. 31 Abfragen beim ersten Abruf

### P6 / A3 – Schichtübergabebuch (**umgesetzt**, PR #46 in `main`)

Neue App `apps/schichtbuch` (Menü **Schichtübergabebuch**); Details und Entwickleranleitung in
[Schichtbuch.md](Schichtbuch.md), Betrieb in `deploy/INSTALLATION.md` Abschnitt 50, Hilfe
`hilfe/schichtuebergabebuch.md`. Baut auf den Produktionslinien aus A2 auf.

- ✅ Einträge je Produktionslinie, Arbeitsplatz oder Schicht; Kategorien Störung, Material, Qualität, offene
  Aufgabe, Information
- ✅ Zuständigkeit, Bearbeitungsstatus (offen/in Bearbeitung/erledigt), optionale Lesebestätigung je Version
- ✅ Verknüpfung zu Fertigungsaufträgen, Wartungsaufträgen und Störmeldungen
- ✅ Entwurf → Freigabe (Nummer SB-), danach unveränderlich per Trigger mit SHA-256-Prüfsumme; Korrektur als neue
  Version mit Vorgängerverweis und Korrekturgrund
- ✅ Unveränderlicher Verlauf für Freigabe, Korrektur, Status, Zuständigkeit, Kommentar und Lesebestätigung
- ✅ Schichtübergabe (Nummer SU-) mit offenen und erledigten Punkten, festgeschrieben mit Prüfsumme;
  Folgeschicht automatisch, Übernahmebestätigung durch die Folgeschicht
- ✅ Sichtbarkeit nach Linienzuordnung (Schichtleitung sieht alle Linien), 404 für fremde Datensätze; keine
  Auswertungen je Person
- ✅ Standardschichten Früh/Spät/Nacht, `erp_pruefen` um Trigger und Prüfsummen erweitert, 27 Tests
- offen/Grenzen: keine Benachrichtigung (E-Mail/Push), kein Druck/PDF der Übergabe, keine REST-API; Schichten
  unabhängig vom Schichtmodell der Kapazitätsplanung; keine Personalplanung (C3); Status und Zuständigkeit
  protokolliert, nicht versioniert; Störmeldungen ohne Detailseite; Trigger nur für PostgreSQL

### P6 / A4 – Produktions-Engpassradar (**umgesetzt** auf Branch `feature/engpassradar`)

Neue App `apps/engpassradar` (Menü **Engpassradar**); Details und Entwickleranleitung in
[Engpassradar.md](Engpassradar.md), Betrieb in `deploy/INSTALLATION.md` Abschnitt 51, Hilfe
`hilfe/engpassradar.md`. Nutzt Produktionslinien (A2) als Filter; keine eigenen Tabellen.

- ✅ Prüfregeln Material (Bestand, Bestellungen, Unteraufträge), Kapazität (Überlast, Ausfallzeiten,
  Störmeldungen), Freigabe (Entwurf, Änderungsanträge), Termin (Endtermin, Plan, Kundenliefertermin, Puffer,
  Planrückstand)
- ✅ Ursache im Klartext mit Datenquelle, Verweis (nur bei Zielrecht) und Datenstand je Befund
- ✅ Filter Linie, Zeitraum, Auftrag/Erzeugnis, Verantwortlichkeit („Nur meine Aufträge“), Ursache, Schwere
- ✅ Kennzeichnung unvollständiger und veralteter Daten, fehlende Werte nie als 0
- ✅ nur lesend (per Test geprüft), keine Personendaten, konstante Abfragezahl ≤ 15, Ergebnis-Cache 120 s, 30 Tests
- offen/Grenzen: Tagesraster (keine Uhrzeitprüfung), Material ohne Reservierungen/Chargen/Lagerort/Sperrbestand,
  Entwürfe nur mit Freigabeprüfung, Verantwortlichkeit nur über Ersteller/Freigebende/Vertriebszuständige,
  Schichtbuch und Prüfmittel nicht ausgewertet, max. 500 Aufträge, keine Benachrichtigung/Export/REST-API

### P6 / A5 – Materialbereitstellung für die Fertigung (**umgesetzt** auf Branch `feature/materialbereitstellung`, PR #55)

Neue App `apps/materialbereitstellung` (Menü **Materialbereitstellung**); Details und Entwickleranleitung in
[Materialbereitstellung.md](Materialbereitstellung.md), Betrieb in `deploy/INSTALLATION.md` Abschnitt 59, Hilfe
`hilfe/materialbereitstellung.md`. Baut auf Lager (Umbuchung, Chargen, Inventursperre), Produktion
(Auftragsmaterial, Materialentnahme) und Produktionslinien (A2) auf; A4 unverändert.

- ✅ Bereitstelllisten je Fertigungsauftrag aus dem offenen Auftragsmaterial, Nummernkreis `BEREITSTELLUNG`,
  Bedarfstermin, Status-Workflow, Vorschlag Bereitstellort über Arbeitsplatz/Linie
- ✅ Kommissionierung als Lager-Umbuchung (FEFO, Barcode-Scan der Charge, gesperrte/abgelaufene Chargen
  ausgeschlossen), Verbrauch über die Materialentnahme, Rücklagerung – kein Bestandszugriff am Lager vorbei
- ✅ Fehlteilübersicht je Auftrag (Fehlmenge, frei im Lager, Fehlbestand), Aufträge ohne Bereitstellung
- ✅ Quittierung durch Produktion oder Lager mit Abweichungen, Bemerkungspflicht, Prüfsumme; PDF mit Barcodes
- ✅ GoBD-Trigger (3), Abgleich Bereitstell- ↔ Lagerjournal in `erp_pruefen`, keine Personenauswertung, Tests
- offen/Grenzen: keine Reservierung (Engpassradar rechnet weiter ohne Bereitstellung), keine automatische Anlage bei
  Freigabe, keine Nachschub-/Kanban-Steuerung, nur erste Stücklistenebene, Verbrauch je Position/Charge einzeln,
  kein Etikettendruck über den Druckdienst, keine REST-API, Trigger nur für PostgreSQL

### P6 / B1 – KI-Anbieteranbindung (**umgesetzt** auf Branch `feature/ki-anbieter`, PR #48)

Neue App `apps/ki` (Menü **KI-Anbindung**); Details und Entwickleranleitung in [KI.md](KI.md), Betrieb in
`deploy/INSTALLATION.md` Abschnitt 52, Hilfe `hilfe/ki.md`. Grundlage für B2 (Assistent), B3 (Belegextraktion)
und B4 (Prognose-Erklärungen).

- ✅ Adapter Ollama (lokal), OpenAI/OpenAI-kompatibel und Azure OpenAI hinter gemeinsamer Schnittstelle
  (`apps.ki.dienste`)
- ✅ Auswahl, Verbindungstest, Freigabe (nur nach erfolgreichem Test) und Deaktivierung durch die Administration;
  geänderte Verbindungsdaten heben die Freigabe auf
- ✅ API-Schlüssel verschlüsselt in der DB (`ERP_KI_SCHLUESSEL`, Rotation) bzw. aus Umgebungsvariable, im Audit-Log
  maskiert
- ✅ Je Anbieter freigegebene Datenkategorien; personenbezogen extern nur mit AVV-Bestätigung, Personal nur lokal;
  Ablehnungen protokolliert
- ✅ Unveränderliches Übermittlungsprotokoll (Trigger, `erp_pruefen`), nur Metadaten und SHA-256
- ✅ Ausfall blockiert das ERP nicht (Zeitlimits, Störungssperre, Notschalter `ERP_KI_AKTIV`), 45 Tests
- offen/Grenzen: keine Anwenderfunktion (B2–B4), kein Streaming, keine Embeddings/RAG, keine REST-API, nur gegen
  Attrappen getestet, keine Kostenerfassung, Azure nur per API-Schlüssel, keine Löschfrist für das Protokoll

### P6 / B2 – Lesender ERP-KI-Assistent (**umgesetzt** auf Branch `feature/b2-ki-assistent`, PR #49)

Neue App `apps/assistent` (Menü **KI-Assistent**); Umfang laut `docs/Feature_Agenda_P6.md`, Abschnitt B2. Details in
[KI.md](KI.md) („KI-Assistent (B2)“), Betrieb in `deploy/INSTALLATION.md` Abschnitt 53, Hilfe `hilfe/assistent.md`.
Baut auf B1 (KI-Anbindung), A1 (Kennzahlen) und A4 (Engpassradar) auf.

- ✅ Fragen zu Hilfe und berechtigten ERP-Daten (Artikel/Bestand, Fertigungs-, Kunden- und Bestellaufträge,
  Retouren, Kalkulation mit Soll/Ist, Engpassradar je Linie/Ursache, Produktionskennzahlen)
- ✅ Rechte respektiert: Quellen nur aus Modulen mit Leserecht, keine Übermittlung fremder Daten, Verweise nur bei
  Zielrecht; Übermittlung nur in freigegebenen Datenkategorien (sonst Teilmenge bzw. nur Quellenanzeige)
- ✅ Datenstand und Quellen erkennbar: Verweise [Qn] mit Link, Abfragezeitpunkt und ältester Datenstand; nicht
  belegte Absätze und ungültige Verweise gekennzeichnet
- ✅ Keine eigenständigen Schreiboperationen: keine Aktionen/Tool-Calls, keine freie SQL, schreibgeschützte
  Transaktion (PostgreSQL), per Test nur Protokoll-INSERTs
- ✅ Unveränderliches Anfrageprotokoll (Trigger, `erp_pruefen`), Rate-Limit je Benutzer, Datenschutz-Hinweis,
  Schutz gegen Prompt-Injection; 40 Tests (KI gemockt)
- offen/Grenzen: kein Chatverlauf/Streaming, keine Embeddings/RAG (Stichwort-/Nummernsuche), keine DMS-/E-Mail-,
  Finanz- oder Personaldaten, keine REST-API/MCP, nur gegen gemockte KI getestet, keine Löschfrist fürs Protokoll

### P6 / B3 – MCP-Schnittstelle (**umgesetzt** auf Branch `feature/b3-mcp-schnittstelle`, PR #54)

Neue App `apps/mcp` (Menü **MCP-Schnittstelle**, Endpunkt `POST /mcp/api/`); Umfang laut
`docs/Feature_Agenda_P6.md`, Abschnitt B3. Details in [MCP.md](MCP.md), Datenmodell in [DATENMODELL.md](DATENMODELL.md),
Betrieb in `deploy/INSTALLATION.md` Abschnitt 58, Hilfe `hilfe/mcp.md`. Baut auf B1 (Datenkategorien) und B2 (feste
Quellen, schreibgeschützte Transaktion) auf.

- ✅ Nur lesende Abfragen: 7 feste Werkzeuge (Hilfe, Artikel/Bestand, Fertigungsauftrag, Kundenauftrag, Bestellung,
  Engpassradar, Kennzahlen), strenges Eingabeschema, keine freie SQL, Schreibversuch scheitert an der DB (Test)
- ✅ Authentifizierung per Bearer-Token je Zugang (nur SHA-256 gespeichert, einmalige Anzeige, Ablaufdatum,
  erlaubte Netze, Origin-Prüfung, Fehlanmelde-Sperre je IP, Client-IP hinter dem Proxy)
- ✅ Benutzerrechte durchgesetzt: Zugang gehört einem ERP-Benutzer (kein Superuser), Recht *MCP lesen* plus
  Modul-Leserecht je Werkzeug bei jeder Anfrage – über MCP nicht mehr sichtbar als regulär
- ✅ Administrative Freigabe einzelner Funktionen und Datenbereiche; Personal, Finanzen, Dokumente/E-Mail und
  Geschäftspartnerstamm nicht freigebbar; *Belege* nur mit Datenschutzprüfung; `tools/list` zeigt nur Freigegebenes
- ✅ Zugriff widerrufen: pausieren, Token erneuern, endgültig widerrufen (Trigger, kein Löschen)
- ✅ Sicherheitsrelevante Ereignisse im unveränderlichen MCP-Protokoll (Trigger, `erp_pruefen`: 101), Limits je
  Benutzer, Notschalter `ERP_MCP_AKTIV` (Standard aus); 47 Tests
- offen/Grenzen: keine Schreibfunktionen (B4), kein SSE/GET-Strom, keine Stapelanfragen, keine Ressourcen/Prompts,
  kein OAuth 2.1, nur Abfragen über exakte Nummern bzw. feste Filter, nur mit dem Django-Testclient getestet, keine
  Löschfrist fürs Protokoll

### P6 / B4 – KI-gestützte Entwürfe und freigabepflichtige Aktionen (**umgesetzt** auf Branch `feature/ki-aktionen`, PR #62)

Neue App `apps/ki_aktionen` (Menü **KI-Entwürfe & Aktionen**); Umfang laut `docs/Feature_Agenda_P6.md`, Abschnitt
B4. Details in [KI_Aktionen.md](KI_Aktionen.md), Datenmodell in [DATENMODELL.md](DATENMODELL.md), Betrieb in
`deploy/INSTALLATION.md` Abschnitt 66, Hilfe `hilfe/ki_aktionen.md`. Baut auf B1 (Anbieter, Datenkategorien,
Übermittlungsprotokoll), B2 (Daten als „keine Anweisungen“, Limits je Benutzer) und dem Workflow-Modul
(Freigabeketten) auf; ausgeführt wird über die Fachservices von Schichtbuch (A3) und Änderungswesen (P5 E7).

- ✅ Vier Vorschlagsarten (E-Mail-Entwurf, Zusammenfassung Schichtübergabe, Schichtbuch-Eintrag, Änderungsantrag)
  als feste Allowlist; ausgeschlossene Zielmodule (Buchung, Zahlung, Bestellung, Personal, Löschung) werden schon
  bei der Registrierung abgewiesen
- ✅ Auswirkungen vor der Ausführung vollständig angezeigt; Ausführung nur mit den eingefrorenen Werten (SHA-256)
- ✅ Ausdrückliche Freigabe durch eine berechtigte Person (Recht *freigeben* + Fachrecht im Zielmodul, erneute
  Prüfung bei der Ausführung, Bestätigungshäkchen, Vier-Augen-Prinzip, optional Freigabekette im Workflow-Modul)
- ✅ Keine Schreiboperation ohne Freigabe; im Zielmodul entstehen nur Entwürfe; E-Mails werden nie versendet
- ✅ Inhalte aus Dokumenten/E-Mails erweitern keine Rechte (Bezüge wählt der Mensch, KI füllt nur definierte Felder,
  Prompt-Injection-Schutz, unbekannte Felder/Werte verworfen)
- ✅ Revisionssicheres, hash-verkettetes Aktionsprotokoll; 2 neue Pflicht-Trigger (`erp_pruefen`: 124), Nummernkreis
  `KIVORSCHLAG`, Recht `ki_aktionen`, Schalter `ERP_KI_AKTIONEN_AKTIV` (Standard aus); 38 Tests
- offen/Grenzen: nur vier Arten; kein E-Mail-Versand und kein Postfach-Entwurf; keine Schreibwerkzeuge über MCP;
  fachliche Freigabe im Zielmodul bleibt manuell; nur gegen gemockte KI getestet; Limit über den Django-Cache;
  Trigger nur für PostgreSQL

### P6 / C1 – Personalstammdaten und Vertragsverläufe (**umgesetzt** auf Branch `feature/personalstammdaten`, PR #50)

Neue App `apps/personal` (Menü **Personal**, Mitarbeiterbereich **Meine Personaldaten**); Umfang laut
`docs/Feature_Agenda_P6.md`, Abschnitt C1. Datenmodell in [DATENMODELL.md](DATENMODELL.md), Betrieb in
`deploy/INSTALLATION.md` Abschnitt 54, Hilfe `hilfe/personal.md`. Grundlage für C2 (Qualifikationen), C3
(Schichtplanung) und C4 (Lohnvorbereitung).

- ✅ Beschäftigungszeiträume (Eintritt, Austritt, Befristung, Probezeit), Teams, Kostenstellen (Kalkulation),
  Arbeitszeitmodelle (optional mit Schichtmodell) und Lohngruppen
- ✅ Historisierte Vertrags- und Entgeltstände mit „gültig ab“, Art und Quelle; Entwurf → Freigabe (Nummernkreis
  PV-) → unveränderlich; Korrektur nur als neuer Stand mit Verweis
- ✅ Stichtagsstand und Wissensstand („wie am … bekannt“) in Akte und Übersicht nachvollziehbar
- ✅ Gesonderte Rechte `personal`, `personal_entgelt` (Entgelt ohne Recht ausgeblendet/maskiert),
  `personal_unterlagen`; neues Profil *Personalverwaltung*; nicht in *Nur Lesen*
- ✅ Personalunterlagen (SHA-256, unveränderlich, Downloads protokolliert) mit Fristen und Aufbewahrungsfrist
  (Löschen erst nach Ablauf, Trigger); Fristenübersicht und Startseiten-Hinweis
- ✅ Unveränderliches Personalprotokoll mit Hash-Kette, 3 neue Pflicht-Trigger (`erp_pruefen`: 86)
- ✅ Mindestlohnprüfung gegen `ERP_MINDESTLOHN` (13,90 €/h; Monatsgehalt umgerechnet), Freigabe nur mit Begründung
- ✅ Abgleich mit dem Mitarbeiterstamm (Lohngruppe, Stundenlohn, Aktiv) für Akkord/Zeiterfassung
- ✅ Optionaler Mitarbeiterbereich (eigene Stammdaten, Vertragsverlauf, freigegebene Unterlagen); KI-Kategorie
  *Personal* nur lokal, keine Personalquelle im KI-Assistenten; 35 Tests
- offen/Grenzen: Datenschutzkonzept, Betriebsvereinbarung und verbindliche Aufbewahrungsfristen sind vom Betreiber
  festzulegen (Vorschlag in INSTALLATION §54); keine Anonymisierung/Löschung ganzer Akten, keine Anträge im
  Mitarbeiterbereich, kein Nachtlauf für den Abgleich künftiger Stände, keine REST-API, keine Lohnabrechnung

### P6 / C2 – Qualifikationsmatrix und Unterweisungen (**umgesetzt** auf Branch `feature/qualifikationen`, PR #51)

Neue App `apps/qualifikationen` (Menü **Qualifikationen**, Mitarbeiterbereich **Meine Qualifikationen**);
Umfang laut `docs/Feature_Agenda_P6.md`, Abschnitt C2. Datenmodell in [DATENMODELL.md](DATENMODELL.md), Betrieb in
`deploy/INSTALLATION.md` Abschnitt 55, Hilfe `hilfe/qualifikationen.md`. Baut nur auf dem Mitarbeiter- und
Arbeitsplatzstamm auf (nicht auf `apps/personal`).

- ✅ Qualifikationskatalog (Qualifikation, Unterweisung, Berechtigung) mit Standard-Gültigkeit und Vorlauf;
  Beispielkatalog (Arbeitsschutz-Unterweisung, Ersthelfer, Stapler, Brandschutzhelfer) als Richtwerte
- ✅ Anforderungen je Arbeitsplatz (Pflicht/empfohlen, Mindestanzahl) und Matrix Person × Qualifikation mit Ampel
  (gültig, läuft ab, abgelaufen, fehlt) zu einem Stichtag
- ✅ Nachweise je Person mit Gültigkeit, Quelle und optionaler Datei (SHA-256); Entwurf → Freigabe (Nummernkreis
  QN-) → unveränderlich; Korrektur und Widerruf nur als neuer Nachweis mit Verweis
- ✅ Verlängerungsplanung (Ablauf im Vorlauf, abgelaufen, fehlend bei Pflichtanforderung) und Startseiten-Hinweis
- ✅ Schulungen und Pflichtunterweisungen (Nummernkreis SCH-) mit Teilnehmern; Abschluss erzeugt die Nachweise
- ✅ Hinweise für Produktion: Terminal-Hinweis bei fehlender/abgelaufener Pflichtqualifikation (ohne Sperre),
  Hallenmonitor-Widget *Qualifikationsabdeckung* nur mit Anzahlen, ohne Namen
- ✅ Unveränderliches Qualifikationsprotokoll mit Hash-Kette, 4 neue Pflicht-Trigger (`erp_pruefen`: 90);
  Recht `qualifikationen`; Personaldaten nur für lokale KI-Anbieter; 26 Tests
- offen/Grenzen: Übergabe an die Schichtplanung erst mit C3; keine Sperre am Terminal, keine automatischen
  E-Mails, kein E-Learning und keine Wirksamkeitskontrolle, keine REST-API, keine Löschung nach Austritt;
  Katalogfristen sind Richtwerte ohne Rechtsverbindlichkeit; Betriebsrat/Datenschutz vor Produktivbetrieb abstimmen

### P6 / C3 – Schicht- und Personalplanung (**umgesetzt** auf Branch `feature/schichtplanung`, PR #52)

Neue App `apps/schichtplanung` (Menü **Schichtplanung**, Mitarbeiterbereich **Mein Dienstplan**) plus
Rechte-App `apps/schichtplanung_abwesenheit`; Umfang laut `docs/Feature_Agenda_P6.md`, Abschnitt C3. Datenmodell in
[DATENMODELL.md](DATENMODELL.md), Betrieb in `deploy/INSTALLATION.md` Abschnitt 56, Hilfe `hilfe/schichtplanung.md`.
Nutzt Schichten aus `apps/schichtbuch`, Linien aus `apps/hallenmonitor`, Paragraphen/Pausenregeln und Stempelzeiten
aus `apps/zeiterfassung` und – falls installiert – Pflichtqualifikationen aus `apps/qualifikationen` (C2).

- ✅ Besetzungsbedarf (Mindestbesetzung je Linie/Schicht, optional Arbeitsplatz, Wochentage, Feiertage)
- ✅ Schichtmodelle (wiederkehrende Folgen; Beispiele F5, WS2, 3S) und Zuordnungen je Person; Erzeugen der Einsätze
  unter Beachtung von Feiertagen, Betriebsruhe und genehmigten Abwesenheiten
- ✅ Schichtplan je Linie und Zeitraum (Nummernkreis SP-) mit Ablauf erstellen → prüfen → freigeben;
  SHA-256-Prüfsumme und DB-Trigger nach Freigabe; Änderungen über neue Version (ersetzt den Vorgänger)
- ✅ Warnungen mit Regel/Paragraph: Mindestbesetzung, § 3/§ 3 S. 2/§ 4/§ 5/§ 9 ArbZG, Abwesenheit, Doppeleinsatz,
  Pflichtqualifikation (C2) – keine Sperre, Freigabe mit Bestätigung; Hinweis „ersetzt keine rechtliche Prüfung"
- ✅ Abwesenheiten mit Antrag/Genehmigung; Art und Grund nur mit eigenem Recht `schichtplanung_abwesenheit`
- ✅ Schichttausch mit Prüfung der übernehmenden Person und Freigabe
- ✅ Soll/Ist gegen die Zeiterfassung, nur aggregiert je Tag und Schicht; Druckansicht für den Aushang
- ✅ Mein Dienstplan (nur lesend); unveränderliches Schichtplanprotokoll mit Hash-Kette; 3 neue Pflicht-Trigger
  (`erp_pruefen`: 93); Personaldaten nur für lokale KI-Anbieter; 42 Tests
- offen/Grenzen: keine automatische Optimierung, kein Self-Service-Urlaubsantrag, kein Ausgleichszeitraum, keine
  Tarifabweichungen und Ausnahmen §§ 10–15 ArbZG, kein Jugend-/Mutterschutz, ein Tausch je Einsatz, Plan höchstens
  62 Tage, keine Zuschlags-/Lohnberechnung (C4), keine REST-API; Betriebsrat/DSFA vor Produktivbetrieb

### P6 / C4 – Lohnvorbereitung und externe Übergabe (**umgesetzt** auf Branch `feature/lohnvorbereitung`, PR #53)

Neue App `apps/lohnvorbereitung` (Menü **Lohnvorbereitung**); Umfang laut `docs/Feature_Agenda_P6.md`, Abschnitt C4.
Datenmodell in [DATENMODELL.md](DATENMODELL.md), Betrieb in `deploy/INSTALLATION.md` Abschnitt 57, Hilfe
`hilfe/lohnvorbereitung.md`. Nutzt Vertragsstände aus `apps/personal` (C1), Anwesenheiten/Betriebsvereinbarung/Feiertage
aus `apps/zeiterfassung` bzw. `apps/produktion`, die Akkordauswertung der Produktion und genehmigte Abwesenheiten aus
`apps/schichtplanung` (C3). **Keine Lohnabrechnung** (keine Lohnsteuer, keine Sozialversicherung, kein Netto).

- ✅ Lohnperiode je Monat (Nummernkreis LP-) mit Ablauf anlegen → ermitteln → Prüfung abschließen → freigeben;
  Vier-Augen-Prinzip (Freigebende ≠ Ermittelnde/Prüfende); SHA-256-Prüfsumme und DB-Trigger nach Freigabe
- ✅ Bewegungen je Person und Lohnart: Arbeitsstunden (abgeschlossene Anwesenheiten), Nacht- (23–6 Uhr), Sonntags- und
  Feiertagszuschläge minutengenau, Akkordmehrverdienst, Monatsgehalt anteilig, Fehlzeiten in Tagen, manuelle
  Prämien/Zulagen; je Person nachvollziehbar mit Quelle, Satz, Erläuterung und Stunden je Tag
- ✅ Mindestlohnprüfung mit zeitlich gültigen, freigegebenen Regelständen (tageweise; 13 gesetzliche Sätze 2015–2027,
  Quelle BMAS/MiLoV5, BGBl. 2025 I Nr. 268); neue Sätze als Entwurf mit Vier-Augen-Freigabe, rückwirkende Sätze für
  freigegebene Perioden gesperrt; Akkord-Stundenverdienst gegen tatsächliche Akkordstunden mit sichtbarer Differenz
- ✅ Lohnarten mit fachlich freigegebener Anrechenbarkeitsregel je Zulagenart (Nachtzuschlag nie anrechenbar,
  DB-Constraint); Regeländerung hebt die Freigabe auf; Positionen speichern die Regel als Momentaufnahme
- ✅ Korrekturen über Korrekturversionen (V2, V3 …) mit Begründung und Differenzanzeige; Vorversion bleibt erhalten und
  wird erst bei Freigabe der Korrektur „ersetzt"; Abgleich freigegebener Perioden mit aktuellen Quelldaten
- ✅ Konfigurierbare Exportprofile (CSV, DATEV-LODAS-ähnlich, nicht zertifiziert); Übergabedaten werden vor dem Export
  angezeigt und explizit freigegeben; Exportdatei unveränderlich archiviert (Nummernkreis LU-, SHA-256)
- ✅ Unveränderliches Lohnprotokoll mit Hash-Kette; 6 neue Pflicht-Trigger (`erp_pruefen`: 99, inkl. Prüfung der
  Exportdateien); Recht `lohnvorbereitung` nicht in „Nur Lesen", kein Audit-Log-Klartext, nur lokale KI; 31 Tests
- offen/Grenzen: keine Lohnabrechnung, keine Meldungen, keine Steuerfreiheit § 3b EStG, keine Branchen-/Tarifmindestlöhne
  und Arbeitszeitkonten (§ 2 Abs. 2 MiLoG); Zeiterfassung ohne eigene Freigabe (abgeschlossene Anwesenheiten gelten als
  freigegeben); LODAS-Format und Lohnartennummern mit dem Lohnbüro abzustimmen; keine direkte Übermittlung, keine
  REST-API; fachliche Abnahme durch Lohnbüro/Fachberatung vor Produktivbetrieb

### P6 / D1 – Ausschuss- und Nacharbeitsanalyse (**umgesetzt** auf Branch `feature/ausschuss-analyse`, PR #56)

Neue App `apps/ausschuss` (Menü **Ausschussanalyse**); Details und Entwickleranleitung in
[Ausschussanalyse.md](Ausschussanalyse.md), Betrieb in `deploy/INSTALLATION.md` Abschnitt 60, Hilfe
`hilfe/ausschuss.md`. Baut auf den Rückmeldungen der Produktion, der Kennzahlenbibliothek (A1), den Produktionslinien
(A2), den 8D-Reports (E6) und den Lieferantenreklamationen auf – ohne eigene Mengenerfassung.

- ✅ Auswertung nach Artikel, Produktionslinie, Arbeitsplatz, Fertigungsauftrag, Ausschussgrund, Fehlerart und
  Tag/Woche/Monat mit Ausschuss-/Nacharbeitsquote (Formel wie Kennzahl „Ausschussquote", per Test abgeglichen),
  Pareto, Drilldown bis zur Rückmeldung, CSV-Export; konstante Abfragezahl
- ✅ Fehlerkatalog unter den festen Ausschussgründen (15 Standard-Fehlerarten), Befund je Rückmeldung mit Fehlerart,
  Ursache, Maßnahme; Abschluss mit Pflichtfeldern, Wiedereröffnen mit Grund, Befundprotokoll mit Vorher/Nachher
- ✅ Verknüpfung mit 8D-Report (bestehender oder neuer interner 8D aus dem Befund, Nummernkreis `ACHTD`) und
  Lieferantenreklamation; Arbeitsvorrat „ohne Befund"
- ✅ 3 neue Pflicht-Trigger (`erp_pruefen`: 107), Recht `ausschuss`, keine Auswertung je Person (per Test geprüft)
- offen/Grenzen: ein Befund je Rückmeldung, reine Nacharbeit bis zum Befund „ungeklärt", Linie nur über
  Arbeitsplatz-Zuordnung (Mehrfachanzeige), keine Kostenbewertung, keine Diagramme/Benachrichtigung, keine REST-API,
  Trigger nur für PostgreSQL

### P6 / D2 – Werkzeug- und Vorrichtungsverwaltung (**umgesetzt** auf Branch `feature/werkzeugverwaltung`, PR #57)

Neue App `apps/werkzeuge` (Menü **Werkzeugverwaltung**); Details und Entwickleranleitung in
[Werkzeugverwaltung.md](Werkzeugverwaltung.md), Betrieb in `deploy/INSTALLATION.md` Abschnitt 61, Hilfe
`hilfe/werkzeuge.md`. Abgrenzung vorab geklärt: Prüffristen, Wartung und Standzeitzähler bleiben in der
Instandhaltung (P5 E3, Werkzeug als zusätzliches Objekt), messende Prüfmittel im Modul Prüfmittel (E6),
Verbrauchswerkzeuge mit Mengenbestand im Lager.

- ✅ Bestand mit Kennzahlen, Filtern und Scan-Suche; Nummernkreis `WERKZEUG` (WZ-, nicht jahresbezogen) oder eigene
  Nummer; Stammplatz, Werkzeugtyp (Artikel), Erzeugnis, Eigentümer (Kundenwerkzeug), Anlage, Standmenge
- ✅ Einsatzort (Lager/Arbeitsplatz/extern) und Zustand nur über Aktionen (Ausgabe, Umsetzung, Übergabe extern,
  Rückgabe mit Nutzung und Störmeldung, Zustand, Sperren/Entsperren, Ausmustern); unveränderliches Werkzeugprotokoll
  mit Vorher/Nachher
- ✅ Verfügbarkeitsübersicht je Zeitraum, Reservierung für Fertigungsaufträge (optional Arbeitsgang/Arbeitsplatz)
  ohne Überschneidung (Geschäftslogik und Trigger), Anzeige im Fertigungsauftrag
- ✅ Prüffristen, Ampel und Standzeit aus Wartungsplänen/Zählern der Instandhaltung; Nutzung als Zählerstand
  (Quelle „Werkzeugrückgabe"); überschrittene Frist oder Standmenge sperrt die Ausgabe
- ✅ 3 neue Pflicht-Trigger (`erp_pruefen`: 110), Recht `werkzeuge`, konstante Abfragezahl, 39 neue Tests
- offen/Grenzen: Reservierung tagesgenau, keine automatische Reservierung aus Arbeitsplan/Kapazitätsplanung, keine
  Mengenführung, kein Etikettendruck, Nutzung nur manuell bei Rückgabe, keine Kosten, keine eigene REST-API/MCP,
  Trigger nur für PostgreSQL

### P6 / D3 – Benachrichtigungszentrale (**umgesetzt** auf Branch `feature/benachrichtigungszentrale`, PR #58)

Neue App `apps/benachrichtigungen` (Menü **Benachrichtigungen**, Glocke in der Kopfzeile); Details und
Entwickleranleitung in [Benachrichtigungen.md](Benachrichtigungen.md), Betrieb in `deploy/INSTALLATION.md`
Abschnitt 62, Hilfe `hilfe/benachrichtigungen.md`. Vorhandene Funktionen werden wiederverwendet: Freigaben aus der
Workflow-Engine („Meine Freigaben“), Zeitplan aus der Job-Queue, E-Mail über das Versandpostfach, Event-Bus,
Dashboard-Registry.

- ✅ 12 Quellen (Fehlteile FA/Bereitstellung/Mindestbestand, Freigaben, Wartungsaufträge, Störmeldungen, Werkzeuge,
  Prüfmittel, Qualifikationen, eigene Qualifikationen, Vertragsfristen, Schichtbuch), jeweils nur mit Recht im
  Quellmodul; persönliche Quellen nur für den Zuständigen
- ✅ Zuständigkeit je Hinweis, „Ihnen zugewiesen“, automatische Erledigt-Erkennung mit Art und Zeitpunkt,
  Wiederöffnen, persönliches Ausblenden; Fehler oder Abschneiden einer Quelle erledigen nichts fälschlich
- ✅ Glocke, Dashboard-Widget, Filter, Einstellungen (abbestellen, nur zugewiesene, E-Mail-Zusammenfassung)
- ✅ Abgleich beim Öffnen und per Zeitplan (15 Min.), „Alle abgleichen“ als Job, Ereignis `benachrichtigungen.neu`
- ✅ 2 neue Pflicht-Trigger (`erp_pruefen`: 112), Recht `benachrichtigungen`, konstante Abfragezahl, keine
  Lesezeit-Auswertung
- offen/Grenzen: kein Echtzeit-Push, keine frei formulierten Nachrichten/Gruppenzustellung, höchstens 100 Hinweise je
  Quelle, Fehlteile nur für 100 FA je Lauf, Zuständigkeit bei Fehlteilen = Ersteller, keine REST-API/MCP, Trigger nur
  für PostgreSQL

### P6 / D4 – Audit- und Datenqualitäts-Cockpit (**umgesetzt** auf Branch `feature/audit-datenqualitaet`, PR #59)

Neue App `apps/datenqualitaet` (Menü **Datenqualität**); Details und Entwickleranleitung in
[Datenqualitaet.md](Datenqualitaet.md), Betrieb in `deploy/INSTALLATION.md` Abschnitt 63, Hilfe
`hilfe/datenqualitaet.md`. Vorhandene Funktionen werden wiederverwendet: Pflicht-Trigger-Liste und Prüffunktionen
aus `erp_pruefen` (Hash-Ketten, Prüfsummen), Nummernkreis-Referenz aus `erp_grunddaten`, Job-Queue, Event-Bus.

- ✅ 28 Prüfregeln: 13 Stammdaten, 4 Einstellungen, 11 Integrität; jeder Befund mit Ursache und Verweis
  (Abnahmetest über alle Regeln)
- ✅ Abgleich je Prüflauf (neu, wieder offen, automatisch behoben), Fehlerisolation je Regel, „Erneut prüfen“ je Regel
- ✅ Zuständigkeit (übernehmen, zuweisen nur an Berechtigte), Status offen/in Bearbeitung/akzeptiert (mit
  Begründung, Recht freigeben)/behoben, Notiz, unveränderlicher Verlauf
- ✅ Sichtbarkeit nach Recht im Quellmodul, Integritätsbefunde nur Verwaltung/freigeben; täglicher Zeitplan,
  Ereignis `datenqualitaet.pruefung_abgeschlossen`
- ✅ 3 neue Pflicht-Trigger (`erp_pruefen`: 115), Recht `datenqualitaet`, konstante Abfragezahl
- offen/Grenzen: keine automatische Korrektur, keine Prüfung von Archiv-PDFs/DMS-/Lohndateien, Dubletten nur bei
  exakt gleichem Namen, USt-IdNr. nur auf Vorhandensein, keine E-Mail zu neuen Befunden, Trigger nur für PostgreSQL

### P6 / D5 – Szenarioplanung (**umgesetzt** auf Branch `feature/szenarioplanung`, PR #60)

Neue App `apps/szenarioplanung` (Menü **Szenarioplanung**); Details und Entwickleranleitung in
[Szenarioplanung.md](Szenarioplanung.md), Betrieb in `deploy/INSTALLATION.md` Abschnitt 64, Hilfe
`hilfe/szenarioplanung.md`. Vorhandene Funktionen werden wiederverwendet: Planer und Kalender der Kapazitätsplanung
(`produktion.planung`, `produktion.kalender`), Kennzahlenbibliothek A1 (Quote, Rundung), Nummernkreise, Event-Bus.

- ✅ Szenarien mit Annahmen Materialverspätung, Zusatzschicht und Maschinenausfall (kombinierbar, geprüft je Art)
- ✅ Simulationslauf Basis ↔ Szenario über alle offenen Fertigungsaufträge: Verschiebung je Auftrag mit Grund, neu
  gefährdete/entlastete Endtermine, Auslastung je Arbeitsplatz, Datenhinweise
- ✅ Klar als Simulation gekennzeichnet (Banner auf jeder Seite); nur lesend gegenüber Fertigung, Einkauf, Lager,
  Stammdaten und Fibu (Test: nur `SELECT`, Belegungen und Planfelder unverändert)
- ✅ Statusmodell Entwurf → abgeschlossen (Entscheidung + aktueller Lauf als Grundlage) bzw. verworfen → wieder
  geöffnet, Kopieren für Varianten, unveränderliche Läufe und Protokoll, Ereignis `szenarioplanung.gerechnet`
- ✅ 4 neue Pflicht-Trigger (`erp_pruefen`: 119), Nummernkreis `SZENARIO`, Recht `szenarioplanung`
- offen/Grenzen: nur Vorwärtsplanung in Neuplanungsreihenfolge; Material ohne Unteraufträge/Reservierungen;
  Zusatzschicht ohne Uhrzeitlage und Personalprüfung; keine Übernahme in produktive Daten (bewusst); keine
  Kostenbewertung; synchron (max. 2000 offene Aufträge); Trigger nur für PostgreSQL

### P6 / D6 – Energie- und Medienverbrauch (**umgesetzt** auf Branch `feature/energieverbrauch`, PR #61)

Neue App `apps/energie` (Menü **Energie & Medien**); Mess- und Zuordnungsregeln, Details und Entwickleranleitung in
[Energieverbrauch.md](Energieverbrauch.md), Betrieb in `deploy/INSTALLATION.md` Abschnitt 65, Hilfe
`hilfe/energie.md`. Vorhandene Funktionen werden wiederverwendet: Arbeitsplätze, Anlagen, Fertigungsaufträge und
Rückmeldungen (nur lesend), Kennzahlenbibliothek A1 (Quote, Rundung), Nummernkreise, Event-Bus.

- ✅ Manuelle Erfassung je Fertigungsauftrag, Arbeitsplatz und/oder Anlage: Menge, Zählerablesung (Messstelle,
  Vorstand, Faktor), Berechnung aus Nennleistung × Laufzeit × Lastfaktor
- ✅ Einheit (fest je Medium, in jeder Erfassung gespeichert), Datenquelle und Zuordnungsmethode je Erfassung
  dokumentiert; Mess- und Zuordnungsregeln als Standardwerte festgelegt und dokumentiert
- ✅ Schätzungen gekennzeichnet (Pflicht bei Schätzung/Berechnung, Grundlage Pflicht, DB-Constraints) und in Liste,
  Detail und Auswertung (Schätzanteil) sichtbar
- ✅ Nachvollziehbar: Erfassungen unveränderlich, Storno mit Grund, unveränderliches Protokoll, Hinweis auf
  mögliche Doppelerfassungen, Ereignis `energie.erfasst`
- ✅ Aufteilung auf Fertigungsaufträge nach Vorgabezeit, Gutmenge oder manuell (ohne Doppelzählung); Auswertung je
  Medium, Arbeitsplatz, Anlage und Auftrag (Verbrauch je Gutstück, Kosten zum Verrechnungspreis als Richtwert)
- ✅ Automatische Messwerte vorgesehen (Datenquelle `AUTOMATISCH`, `externe_kennung` je Messstelle), noch nicht
  angebunden
- ✅ 3 neue Pflicht-Trigger (`erp_pruefen`: 122), Nummernkreis `ENERGIE`, Recht `energie`
- offen/Grenzen: keine automatische Messwertübernahme (MES/OPC UA, Agenda E1/E2); keine Buchung in Fibu oder
  Kostenrechnung; Zeitraumzuordnung nur nach Enddatum (keine anteilige Abgrenzung über Monatsgrenzen); keine
  CO₂-Bilanz; Aufteilungsvorschlag nur über Rückmeldungen am Arbeitsplatz; keine Registry-Kennzahl; Trigger nur für
  PostgreSQL

### P6 / C5 – Eigene Lohn- und Gehaltsabrechnung (**Machbarkeitsstudie** auf Branch `feature/c5-machbarkeitsstudie`, PR #63; **nicht umgesetzt**)

Vorbedingung laut `docs/Feature_Agenda_P6.md`, Abschnitt C5. Studie in [C5_Machbarkeitsstudie.md](C5_Machbarkeitsstudie.md);
reine Dokumentation, kein Code, keine App.

- ✅ Rechts- und Parameterstand 2026/2027 (PAP inkl. BMF-Übergangsregelung ab Januar 2027, SV-Rechengrößen 2027,
  Mindestlohn, Pfändung, § 3b EStG, U1/U2), Verfahrensmatrix der Steuer-, SV-, Bescheinigungs-, Prüf- und
  Zahlstellenverfahren, erforderliche Prüfungen/Zertifikate, Regelpflege, Jahreswechsel und Korrekturen
- ✅ Varianten mit Aufwand (einmalig / jährlich in PT): A Übergabe an bestehendes Lohnsystem 32–56 / 7–15,
  B geprüftes Drittmodul 82–148 / 17–32, C Simulation 35–64 / 11–23, D eigene Abrechnung 250–460 / 45–90
- ✅ Empfehlung: **A** (Ausbau von C4: abgestimmtes Zielformat, Quittung/Wiederholschutz, Rückabgleich, ggf.
  § 3b-Zeitsegmente); B nur nach eigener Freigabe und Ende-zu-Ende-Nachweis; C nur gekennzeichnet ohne produktive
  Wirkung; D No-Go
- offen: **Umsetzung jeder Variante nur nach ausdrücklicher Freigabe durch den Owner**; Zielsystem/Format und
  fachliche Abnahme mit dem Lohnbüro; Rückkanal des Lohnsystems; C4-Nachtfenster 23–6 Uhr vs. § 3b-Fenster ab 20 Uhr;
  finaler PAP 2027; für B Anbieter, Modulumfang, Vertrag und Lizenzverträglichkeit (AGPL v3, ERiC)

## Empfohlene nächste Schritte für den Produktivbetrieb
1. **Eigener Server mit fester PostgreSQL-Datenbank und Backups** (tägliche Sicherung + regelmäßiger
   Wiederherstellungstest); die Demo-Umgebung ist flüchtig.
2. **Docker-Test**: `docker compose` wurde bisher nicht ausgeführt – auf dem Zielsystem testen.
3. **E-Rechnung validieren**: KoSIT-Validator (XRechnung-Schematron) und veraPDF (PDF/A-3) in die Prüfung aufnehmen.
4. **Steuerberater-Abnahme** der Fibu (Kontierung, USt-VA, DATEV-Export, Verfahrensdokumentation GoBD).
5. **Echte EDI-/LVS-Übertragungswege** (AS2/SFTP, Abstimmung mit Kunden und LVS-Anbieter).
6. **Betriebsrat und Datenschutz** für Zeiterfassung/Akkord (Betriebsvereinbarung, DSFA, Löschfristen).
7. **Lasttest** mit realistischen Datenmengen und Benutzerzahlen; danach Produktiv-Setup (Gunicorn + Nginx, HTTPS,
   Monitoring, Hintergrundjobs).

## Weitere Härtung (optional)
- Mehrmandantenfähigkeit (falls benötigt), Feld-/Datensatzrechte, Hardware-Schlüssel (WebAuthn/FIDO2) als
  zweiter Faktor (TOTP-2FA und Passwortrichtlinie: erledigt, P5 E10)
- Betrieb: Produktiv-Setup (Gunicorn + Nginx, HTTPS), Backups mit Wiederherstellungstest, Monitoring/Logging,
  Hintergrundjobs (z. B. Celery/RQ für Importe, E-Mails, PDF-Massendruck)
- Lasttests, Sicherheitsprüfung (OWASP), Revisionsfestigkeit der Archivablage (WORM-Speicher o. Ä.)

---

## Querschnitt (in jeder Phase)
- Tests für jede neue Funktion; die bestehende Testsuite muss grün bleiben
- Neue Module registrieren sich über `erp_modul` in `apps.py` und nutzen Rechte, Nummernkreise, Audit-Log,
  Belege und Events aus Phase 1
- Migrationen abwärtskompatibel, Doku (`README.md`, `docs/DATENMODELL.md`) fortschreiben

## SEPA-Schnittstelle (Branch `feature/sepa-schnittstelle`)

Umgesetzt:
- Prüfung von IBAN (mod 97, Länderlänge), BIC und Gläubiger-ID (`apps/core/bankdaten.py`) an Geschäftspartner, Bankkonto und Mandant.
- Datenmodell `apps/fibu_sepa`: SEPA-Mandate (CORE/B2B, Sequenz FRST/RCUR/OOFF/FNAL automatisch, Verfall nach 36 Monaten), Zahlungsläufe mit Posten, Rücklastschriften.
- XML pain.001.001.09 (Überweisung) und pain.008.001.08 (Lastschrift) mit XSD-Prüfung gegen die gebündelten ISO-20022-Schemata.
- Workflow: Überweisungsvorschlag (Fälligkeit, Skonto), Lastschriftvorschlag (gültiges Mandat, Vorlaufzeit in TARGET2-Bankarbeitstagen), Freigabe, Export mit Buchung gegen Geldtransit, Storno per Gegenbuchung.
- Sperre exportierter Läufe in ORM und per PostgreSQL-Trigger (`erp_pruefen` prüft 7/7 Trigger).
- Oberfläche `/fibu/sepa/` mit eigenem Recht „freigeben“ (Freigabe/Export/Storno), Rolle Buchhaltung.
- CAMT-Import füllt Sammlerreferenz und Rückgabegrund; Abgleich der Sammelbuchung (automatisch oder per Button) bucht Bank gegen Geldtransit.
- Rücklastschriften: OP per Gegenausgleich wieder offen (erscheint im Mahnlauf), Gebühr auf Nebenkosten des Geldverkehrs (4970 SKR03 / 6855 SKR04), Mandat sperren (z. B. AC04, MD01) bzw. vermerken (MD06), Übersicht `/fibu/sepa/ruecklastschriften/`.
- Vorabankündigung (Pre-Notification) auf dem Rechnungs-PDF bei gültigem Mandat; ZUGFeRD/XRechnung mit Zahlungsart 59, Mandatsreferenz (BT-89), Gläubiger-ID (BT-90) und IBAN des Zahlers (BT-91).
- Demodaten: Gläubiger-ID DE98ZZZ09999999999, Mandate für Müller Maschinenbau (CORE) und Autoteile Weber (B2B).

Bewusste Grenzen / offen:
- Keine EBICS/FinTS-Direktübertragung: Die XML-Datei wird ins Online-Banking hochgeladen, Kontoauszüge kommen per CAMT/MT940-Import.
- Das DK-spezifische XSD (ebics.de) ist nicht gebündelt; DK-Regeln (Anlage 3) werden im Code geprüft.
- Noch kein Test mit einer echten Bank – vor dem Produktivstart einen Testlauf mit der Hausbank einplanen.
- Geldtransit ist je Kontenrahmen ein Konto: 1360 (SKR03) bzw. 1460 (SKR04).
- Eigene DB-Belegvorlagen (Verwaltung → Belegvorlagen) zeigen die Vorabankündigung nur, wenn sie den Block `{% if lastschrift %}` aus der Standardvorlage übernehmen.

## Oberflächenmodernisierung (Branch `feature/ui-modernisierung`)

- [x] Seitennavigation nach Fachbereichen (aufklappbar, Zustand gemerkt, Menüfilter, Tastatur, mobil)
- [x] Live-Signale per WebSocket (optionaler ASGI-Prozess, PostgreSQL LISTEN/NOTIFY, Rückfall auf Abruf); fetch für Filter/Suche/Aktionen
- [x] CSS mit Custom Properties, eigenes CSS durch Administratoren (mit Prüfung und Notabschaltung)
- [x] Browser-Schnittstellen: Zwischenablage, Druckansicht, Teilen, Desktop-Hinweise (opt-in), Wake Lock/Vollbild am Hallenmonitor
- [x] Fotos zu Vertriebs- und Fertigungsaufträgen (eigenes löschbares Anhangmodell, EXIF/GPS entfernt)
- [x] Schutz vor Mehrfachabsendung (Sperre + Warte-Hinweis + Einmal-Token-Middleware)
- [ ] Später: Fotos für weitere Objekte (Wartung, RMA), Desktop-Hinweise über Service Worker (Android), Bootstrap lokal statt CDN
