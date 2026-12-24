# ERP-System Mittelstand – Phasen 1 bis 6 (Fundament, Warenfluss, Produktion, Fibu, Vertrieb/Versand, Reporting) + Dokumentenmanagement

[![Lizenz: AGPL v3](https://img.shields.io/badge/Lizenz-AGPL%20v3-blue.svg)](LICENSE)
[![Kommerzielle Lizenz verfügbar](https://img.shields.io/badge/Kommerzielle%20Lizenz-verf%C3%BCgbar-green.svg)](COMMERCIAL_LICENSE.md)

Modulares ERP für einen mittelständischen Industriebetrieb – **Django 5.2 · Django REST Framework · PostgreSQL ·
WeasyPrint**. Phase 1 liefert das Fundament: Mandant, Modul-Registry, Rechte, Nummernkreise, Audit-Log,
Events, Stammdaten, Belegwesen mit GoBD-Festschreibung und PDF-Erzeugung, deutsche Weboberfläche, REST-API.
Phase 2 ergänzt den **Warenfluss**: Lager (Bestände, Chargen, Journal, Inventur, gleitender Durchschnittspreis),
Einkauf (Bestellanforderung, Anfrage, Bestellung, Bestellvorschlag, Bestell-PDF) und Wareneingang (gegen Bestellung,
Qualitätsprüfung mit Sperrbestand, WE-Beleg-PDF). Phase 3 bringt die **Produktion**: Fertigungsaufträge aus
Stückliste und Arbeitsplan, Fehlteilliste, Laufkarte mit Barcode, Betriebsdatenerfassung (Kommen/Gehen,
Auftragsstempelung am Terminal), Rückmeldungen, Zeitakkord mit Mindestlohngarantie, Materialentnahme,
Fertigmeldung zu Herstellkosten und Nachkalkulation. Phase 4 ergänzt die **Finanzbuchhaltung**, Phase 5
**Vertrieb und Versand** (CRM, ZUGFeRD/XRechnung, Shop-API, EDIFACT, Touren, LVS-Adapter) und Phase 6 das
**Reporting** (Bericht-Registry mit 34 Standardberichten, Management-Cockpit, Excel/CSV/PDF-Export,
Berichtsvarianten, Berichts-API) sowie eine globale Suche (siehe [docs/ROADMAP.md](docs/ROADMAP.md)). Dazu kommt
das **Dokumentenmanagement (DMS)** mit OCR, Stapelverarbeitung und automatischer Belegerkennung für
Eingangsrechnungen bis zur Buchung in der Fibu (Abschnitt „Dokumentenmanagement“).

---

## Schnellstart

### Variante A: lokal (Python 3.11+, PostgreSQL 14+)

```bash
# 1. Datenbank anlegen (einmalig, als PostgreSQL-Superuser)
sudo -u postgres psql -c "CREATE USER erp WITH PASSWORD 'erp' CREATEDB;"
sudo -u postgres psql -c "CREATE DATABASE erp OWNER erp;"

# 2. Abhängigkeiten
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # WeasyPrint braucht Pango (Debian/Ubuntu: apt install libpango-1.0-0 libpangoft2-1.0-0)

# 3. Konfiguration
cp .env.example .env                     # Werte anpassen (DB, SECRET_KEY, DEBUG …)

# 4. Datenbank + Daten
python3 manage.py migrate
python3 manage.py erp_grunddaten         # Module, Kontenrahmen, Steuersätze, Nummernkreise, Profile, Vorlage
python3 manage.py erp_demodaten          # optional: Demo-Benutzer, Artikel, Partner, Stücklisten, Belege,
                                         #   Lagerorte, Anfangsbestände, Bestellungen, Teil-Wareneingang
python3 manage.py dms_demodaten          # optional: Beispielrechnungen im DMS (braucht Tesseract, siehe unten)

# 5. Starten
python3 manage.py runserver 0.0.0.0:8000
```

Danach: <http://localhost:8000> (Web-UI) · <http://localhost:8000/admin/> (Django-Admin) ·
<http://localhost:8000/api/v1/> (REST-API).

Die Einstellungen werden aus Umgebungsvariablen gelesen (siehe `.env.example`):
`POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`, `DJANGO_SECRET_KEY`,
`DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `ERP_MEDIA_ROOT`, `ERP_LOG_LEVEL`.

### Variante B: Docker Compose (Entwicklung/Test)

```bash
docker compose up --build
```

Startet PostgreSQL 17 und die Anwendung (Gunicorn) auf Port 8000 – **mit Demodaten** (`ERP_DEMODATEN=1`) und
unsicheren Test-Einstellungen. Nur für Test/Schulung auf dem eigenen Rechner.

### Produktivbetrieb auf eigenem Server

Für den Betrieb auf einem eigenen Linux-Server (Ubuntu 22.04/24.04) gibt es ein Installationspaket unter
[`deploy/`](deploy/) mit Anleitung **[deploy/INSTALLATION.md](deploy/INSTALLATION.md)**:

- **Docker-Weg (empfohlen):** `deploy/docker-compose.prod.yml` – PostgreSQL 17, Gunicorn, Caddy mit
  automatischem HTTPS (Let's Encrypt), täglicher Backup-Dienst (Rotation 7/4/12, optional rclone/rsync).
- **Nativer Weg:** `deploy/install.sh --domain … --email …` – PostgreSQL 17 (PGDG), venv, systemd, Caddy,
  Backup-Timer; Trockenlauf mit `--trocken`.
- Betriebsskripte in `deploy/scripts/`: `backup.sh`, `restore.sh`, `update.sh`, `erstbenutzer.sh`, `gesundheit.sh`;
  Health-Endpoint `/gesundheit/`; Integritätsprüfung `python manage.py erp_pruefen` (GoBD-Trigger, Hash-Ketten).

> Hinweis: Docker war in der Entwicklungsumgebung nicht verfügbar – die Compose-Dateien und `install.sh` wurden
> statisch geprüft (YAML, `bash -n`, shellcheck, Trockenlauf), aber nicht auf einem frischen Server ausgeführt.
> Gunicorn mit Produktionseinstellungen sowie `backup.sh`/`restore.sh` wurden gegen PostgreSQL 17 real getestet.

### Performance

Budgets (≤ 15 Queries je Liste, p95 < 300 ms für Listen/Details, < 2 s für Berichte), Messwerkzeuge
(`erzeuge_lastdaten`, `erp_performance_messen`, `erp_pg_statistik`), Indizes und Caching sind in
**[docs/PERFORMANCE.md](docs/PERFORMANCE.md)** beschrieben; Server-Schritte (`pg_stat_statements`, `pg_trgm`,
optional Redis) in [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 13.

### LDAP / Active Directory (optional)

Anmeldung mit dem Windows-/Verzeichnis-Konto über `django-auth-ldap`; ohne `ERP_LDAP_AKTIV=1` bleibt alles wie
bisher (nur lokale Anmeldung). Lokale Konten werden immer zuerst geprüft und funktionieren auch bei LDAP-Ausfall
(Service- und Notfall-Admins), LDAP wartet höchstens `ERP_LDAP_TIMEOUT` Sekunden (Standard 5).
- **Gruppenmapping** AD-/LDAP-Gruppe (DN) → Berechtigungsprofil unter **Verwaltung → LDAP / Active Directory**
  (Pflege nur mit Verwaltungs-Änderungsrecht, also Administratoren). Abgleich bei jeder Anmeldung; im Standardmodus
  `ergaenzen` entfernt LDAP nur Gruppen, die es selbst vergeben hat – lokal vergebene Gruppen bleiben erhalten
  (`strikt`: gemappte Gruppen folgen ausschließlich LDAP).
- Vorname, Nachname und E-Mail werden übernommen; LDAP-Benutzer haben kein lokales Passwort und sind in der
  Benutzerverwaltung mit „LDAP“ gekennzeichnet. Im Verzeichnis deaktivierte/gesperrte Konten werden abgelehnt
  und im ERP deaktiviert.
- `python manage.py erp_ldap_test [--benutzer NAME]` (Verbindungs- und Mapping-Test),
  `python manage.py erp_ldap_sync --trocken` (Abgleich vorhandener LDAP-Benutzer, zuerst als Trockenlauf).
- Konfiguration, Beispiele für Active Directory und OpenLDAP sowie Test-Schritte:
  [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 14.

### Dashboard & Widgets

Die Startseite nach der Anmeldung ist ein persönliches Dashboard aus Widgets. Das Reporting-Cockpit bleibt
unverändert erhalten.
- **Widgets** (17 im Startumfang) gibt es als Kennzahl, Diagramm, Liste oder Schnellzugriff, z. B. offene Posten/überfällig,
  OP-Altersstruktur, Umsatz Monat/Vorjahr mit Diagramm, offene Bestellungen, Wareneingänge heute, Produktion,
  Lagerunterschreitungen, offene DMS-Eingänge, Postfach-Fehler, offene SEPA-Läufe, letzte Belege und Favoriten.
  Jedes Widget verlangt ein Modulrecht. Angezeigt und angeboten werden nur Widgets, für die der Benutzer das
  Recht hat.
- **Anpassen** (Button „Dashboard anpassen“): Widgets hinzufügen oder entfernen, über Auf/Ab oder Ziehen mit der Maus
  anordnen, Größe klein/mittel/groß wählen, auf den Rollen-Standard zurücksetzen. Die Seite enthält eine
  ausklappbare Hilfe.
- **Rollen-Standards** pflegen Administratoren je Gruppe/Profil unter **Verwaltung → Dashboard-Standards**. Benutzer
  ohne eigenes Layout sehen die Standards ihrer Gruppen (zusammengeführt, alphabetisch nach Gruppe). Ohne passenden
  Standard gilt ein eingebauter Standard. `python manage.py erp_dashboard_standards [--zuruecksetzen]` legt die
  Vorschläge für die Standardprofile an. `erp_grunddaten` erledigt das für neue Profile automatisch.
- Kennzahlen kommen bis zu 10 Minuten aus dem Cache und werden bei Änderungen per Signal verworfen. Live-Widgets
  wie „Letzte Belege“ werden nie gecacht. Diagramme werden einzeln nachgeladen. Ein fehlerhaftes Widget zeigt eine
  Fehlerkarte und lässt die übrige Seite intakt.
- Chart.js 4.4.4 wird lokal ausgeliefert (`static/vendor/chartjs/`, MIT-Lizenz), es gibt kein CDN mehr. Eigene Widgets
  registriert eine App in `<app>/dashboard_widgets.py` mit dem Dekorator `@widget(...)` aus `apps/core/widgets.py`.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 15.

### Hilfe & Einführung

- **Hilfe-Panel:** Das Fragezeichen oben rechts öffnet auf jeder Seite ein seitliches Panel mit dem passenden
  Hilfeartikel. Zugeordnet wird über den URL-Namen der Seite. Ohne passenden Artikel erscheint der Startartikel.
  Das Panel hat ein Suchfeld und einen Link zur Übersicht.
- **Hilfe-Übersicht** (Menü **Hilfe**, `/hilfe/`): durchsuchbar über Titel, Stichworte und Text, gruppiert nach
  Bereich, Paginierung 50.
- **Rechtefilter:** Ein Artikel mit Modulangabe ist nur sichtbar, wenn der Benutzer auf eines der Module Leserecht
  hat. Inaktive Module sind ausgeblendet. Der direkte Aufruf eines nicht erlaubten Artikels liefert 403.
- **Inhalte pflegen:** Die Artikel liegen als Markdown im Repository unter `hilfe/<slug>.md` (25 Artikel im
  Startumfang) mit einem Kopfbereich aus `titel`, `bereich`, `modul`, `seiten` (URL-Namen, `*` als Platzhalter),
  `stichworte` und `reihenfolge`. Der Markdown-Umsetzer ist eingebaut (`apps/core/markdown_lite.py`), ohne neue
  Abhängigkeit und ohne CDN. HTML im Text wird maskiert. Links auf andere Artikel schreibt man als
  `[Text](hilfe:slug)`, Links auf ERP-Seiten als `[Text](url:namespace:name)`; ein Test prüft, dass alle Links
  auflösbar sind. Die Artikel werden einmal je Prozess eingelesen. Nach Änderungen ist im Betrieb ein Neustart
  nötig, bei `DEBUG` werden sie automatisch neu geladen.
- **Feldhilfen:** Zentrale Formulare (Belege, Bestellungen, Banf, Wareneingang, Fertigungsauftrag, Aufträge,
  Buchungen, Eingangsrechnungen, SEPA-Mandate, Lagerbuchungen, Artikel, Geschäftspartner, Benutzer) zeigen kurze
  Hinweise unter dem Feld und als Tooltip. Formulare setzen dafür `feldhilfen = {...}` (`BootstrapMixin`), generische
  Stammdaten-Formulare nutzen `crud_urls(..., feldhilfen=...)`.
- **Einführung (Onboarding):** Neue Benutzer sehen auf der Startseite eine Checkliste als erste Karte. Die Schritte
  richten sich nach ihren Profilen aus Punkt 5 (z. B. Buchhaltung: Journal, offene Posten, Bankimport, Mahnlauf,
  SEPA, Abschluss). Für eigene Profile ohne Vorlage gelten allgemeine Schritte plus die Kern-Schritte der
  berechtigten Module. Angeboten werden nur Schritte, für die der Benutzer Rechte hat. Ein Klick auf einen Schritt
  öffnet die Seite und hakt ihn ab; abhaken und wieder öffnen geht auch manuell. „Überspringen“ blendet die Karte
  aus. Unter **Hilfe → Einführung** (`/einfuehrung/`) lässt sie sich jederzeit neu starten. Der Fortschritt wird je
  Benutzer gespeichert.
- **Zurücksetzen durch Administratoren:** in **Verwaltung → Benutzer → Bearbeiten**, Karte „Einführung“ (Recht
  Verwaltung/Ändern, mit Audit-Log-Eintrag), oder per Command
  `python manage.py erp_einfuehrung_zuruecksetzen --benutzer NAME | --gruppe NAME | --alle [--nur-anzeigen]`.
- Das Widget „Einführung“ kann zusätzlich fest ins Dashboard aufgenommen werden.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 16.

### Mobile Nutzung (Feature 15)

Die kritischen Pfade sind für Smartphone (ab 360 px) und Tablet (768 px) optimiert, ohne eigene App und ohne neue
Abhängigkeit (`static/css/erp-mobil.css`, `static/js/erp-mobil.js`, `static/js/erp-scan.js`).

- **Untere Navigationsleiste** unter 768 px: Übersicht, Scannen, Terminal (nur mit Leserecht BDE), Freigaben (nur mit
  einem Freigaberecht) und Menü (öffnet das Seitenmenü). Angezeigt werden nur berechtigte Einträge.
- **Scannen:** Barcode-Eingabefelder für Handscanner (Enter schließt ab) und – wo der Browser es kann – Kamera-Scan
  über die eingebaute BarcodeDetector-API (Chrome/Edge unter Android, nur über HTTPS). Die Suche hat einen
  Scan-Modus (`/suche/?scan=1`): Ein eindeutiger Treffer öffnet direkt die Detailseite (Artikel, Belege, Bestellungen,
  Fertigungsaufträge, Lieferscheine, Touren, Wareneingänge, Chargen/Seriennummern), sonst erscheint die Trefferliste. Scan-Knöpfe
  gibt es im Stempel-Terminal (Ausweis, Auftrag), im Wareneingang und bei Lagerbuchungen (Charge/Seriennummer).
- **Freigaben-Übersicht** (`/freigaben/`): alle offenen Freigaben der Bereiche, für die der Benutzer das Recht
  „freigeben“ hat (Belege, Bestellungen, Fertigungsaufträge, Touren, Wareneingangsprüfung, Eingangsrechnungen,
  Buchungen, Zahlungsläufe, DMS-Prüfung), je Bereich bis zu 10 Einträge mit Sprung auf die bestehende Detailseite.
  Freigegeben wird wie bisher dort – die Buchungslogik ist unverändert.
- **Darstellung:** Touch-Ziele mindestens 44 px (Touch-Geräte und unter 768 px), Eingaben in 16 px (kein Zoom unter
  iOS), lange Texte brechen um. Tabellen scrollen innerhalb ihres Rahmens; kritische Listen (Wareneingang, Touren,
  Versandlager, laufende Stempelungen, Rückmeldungen, Bankumsätze) erscheinen unter 768 px als Karten, die
  Akkordauswertung mit fester erster Spalte. Behoben: Überlauf auf `/fibu/bank/`, enge Top-10-Chartlabels im
  Cockpit (Namen gekürzt, kompakte Euro-Werte, voller Text im Tooltip).
- **PWA-Basis:** Manifest (`/manifest.webmanifest`), Icons und ein schlanker Service Worker (`/sw.js`), der nur
  statische Dateien zwischenspeichert und ohne Netz eine Offline-Hinweisseite zeigt. Seiten, Daten und Formulare
  werden nie zwischengespeichert; Offline-Erfassung gibt es bewusst nicht (GoBD).
- **Sichtprüfung:** `python tests_ui/mobil_check.py` (Playwright, laufender Server) prüft 17 Seiten bei 360 und
  768 px auf horizontalen Überlauf, Touch-Ziele und die Leiste; Screenshots unter `tests_ui/screenshots/`.
- Hilfeartikel „Mobile Nutzung“ (`hilfe/mobil.md`). Server-Schritte (HTTPS, Caddy, `collectstatic`):
  [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 21.

### Chargen- und Seriennummernverfolgung (Feature 7)

Erweitert die vorhandenen Chargen des Lagers (kein zweites Chargenmodell) um Seriennummern, Haltbarkeit,
Qualitätssperre und Rückverfolgung über alle Module.

- **Artikelkennzeichen** (Stammdaten): `chargenpflicht`, neu `seriennummernpflicht`, `mhd_pflicht` und
  `mindestrestlaufzeit_tage`. Seriennummern- und MHD-Pflicht schalten die Chargenpflicht automatisch ein.
- **Seriennummer = Charge mit Art `SERIENNUMMER`:** jede Bewegung genau 1 Einheit, eine Seriennummer kann nicht
  zweimal am Lager sein. Bestände je Charge/Seriennummer liefert die vorhandene Bestandstabelle.
- **Erfassung:** Wareneingang (mehrere Seriennummern per Komma/Leerzeichen/Zeilenumbruch bzw. Scan, Anzahl = Menge,
  MHD-Pflicht), Fertigmeldung (Charge/Seriennummern + MHD; ohne Eingabe Seriennummern aus dem Nummernkreis
  `FERTIGUNGSCHARGE`), Lagerbuchung/Umbuchung (Scan-Knopf), Lieferschein und Materialentnahme mit Vorgabe oder
  automatischer Auswahl.
- **FEFO:** kürzestes MHD zuerst, ohne MHD FIFO nach Herstell-/Anlagedatum. Auslieferung lässt gesperrte,
  abgelaufene und Chargen unter der Mindestrestlaufzeit aus; die Materialentnahme schlägt keine gesperrten und
  automatisch keine abgelaufenen Chargen vor.
- **Qualitätssperre** (Recht Lager „freigeben"): Sperren/Entsperren mit Pflichtgrund auf der Chargen-Detailseite
  oder per API. Blockiert Abgänge aus dem freien Bestand und Umbuchungen Sperr- → Freibestand in `buchen()`;
  Zugänge, Platzumbuchungen, Abgang aus dem Sperrbestand und Inventur bleiben möglich. Jede Aktion steht im
  unveränderlichen **Chargenprotokoll** (Code + PL/pgSQL-Trigger), Events `charge.gesperrt`/`charge.entsperrt`.
- **Rückverfolgung** (`/lager/charge/<id>/detail/`): rückwärts bis Wareneingang/Lieferant inkl. Lieferantencharge,
  über Fertigungsaufträge und verbrauchte Materialchargen mehrstufig; vorwärts über Materialentnahmen und
  Fertigmeldungen bis Lieferschein/Kunde und Restbestand. Nur lesend aus vorhandenen Belegen.
- **Rückrufliste** je Charge inkl. aller Folgeprodukte als Seite, **PDF** und **CSV** (Semikolon, UTF-8 mit BOM);
  Bericht „Gesperrte Chargen / Seriennummern" (`lager.gesperrte_chargen`).
- **Suche/Scan:** Treffer „Chargen / Seriennummern" führen auf die Detailseite; ein gescannter Code springt direkt hin.
- **REST-API** `/api/v1/chargen/`: Felder `art`, `gesperrt`, `sperrgrund`, `abgelaufen`, `resttage` (Sperrfelder
  schreibgeschützt), Filter `art`, `gesperrt`, `abgelaufen`, `mhd_bis`, Aktionen `POST …/sperren/`,
  `POST …/entsperren/` (Body `{"grund": …}`, Konflikt → 409), `GET …/rueckverfolgung/`, `GET …/rueckruf/`
  (`?als=csv`).
- Hilfeartikel `hilfe/chargen.md`. Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 22.

### Kapazitäts- & Ressourcenplanung (Feature 8)

Erweitert die vorhandenen Arbeitsplätze, Arbeitspläne und Fertigungsaufträge (keine zweite Ressourcen- oder
Arbeitsgangtabelle) um Kapazitäten, Terminierung, Plantafel und Plan/Ist-Abgleich. Menü **Produktion →
Kapazitätsplanung** (`/produktion/kapazitaet/`), Rechte über das Modul Produktion (lesen; Terminieren,
Umplanen und Pflege mit „ändern").

- **Ressourcen:** Arbeitsplatz-Art neu *Personalgruppe* (neben Maschine und Handarbeitsplatz); je Arbeitsplatz
  **Schichtmodell** (Stunden je Wochentag, Schichtbeginn; leer = Standardmodell), **Anzahl** parallel, **Effizienz**
  (%) und **Kapazität begrenzt**. Kapazität je Tag = Schichtstunden × Anzahl × Effizienz, abzüglich Feiertag/
  Betriebsruhe und **Ausfallzeiten** (Wartung, Störung, Urlaub …; ganztägig oder Stunden je Tag). Rüst- und
  Stückzeit sowie Arbeitsplatz kommen wie bisher aus dem Arbeitsplan bzw. Arbeitsgang.
- **Betriebskalender** (`/produktion/kapazitaet/kalender/`): Feiertage je Bundesland ohne Zusatzpaket
  (Standard Bayern, `ERP_FEIERTAGE_LAND`, auch `BY-EV`/`BY-A`), Übernahme je Jahr per Knopf oder
  `python manage.py erp_feiertage --jahr 2027 --land BY`; Betriebsruhe und zusätzliche Arbeitstage
  (Sonderschicht mit Stunden). `erp_grunddaten` legt die Feiertage des laufenden und nächsten Jahres an.
- **Terminierung** im Auftrag: vorwärts (ab jetzt/Starttermin) oder rückwärts (vom Endtermin), gegen begrenzte oder
  unbegrenzte Kapazität, im Tagesraster. Rückwärts nicht haltbar → automatisch vorwärts mit Hinweis. Liegt das
  geplante Ende nach dem Endtermin, gilt der Auftrag als **Termin gefährdet**. **Neuplanung** aller offenen Aufträge
  nach Endtermin; ab `ERP_KAPAZITAET_JOB_AB` (30) Aufträgen als Hintergrundauftrag `produktion.neuplanung`.
- **Kapazitätsübersicht:** Heatmap je Arbeitsplatz und Tag (14 Tage) oder KW (8 Wochen), > 85 % gelb,
  > 100 % rot, Chart.js-Diagramm Belastung/Kapazität (lokal ausgeliefert), Filter Arbeitsplatz/Art.
- **Plantafel** (`/produktion/kapazitaet/plantafel/`): geplante Arbeitsgänge je Arbeitsplatz mit Gantt-Balken,
  paginiert (50), auf dem Handy als Karten; **Umplanen** per Formular (neuer Start, optional anderer Arbeitsplatz,
  Pflichtgrund, Fixierung). Folgearbeitsgänge werden nachgezogen; fixierte Arbeitsgänge bleiben bei Neuplanungen
  stehen. Jede Umplanung steht im unveränderlichen **Umplanungsprotokoll**; Events `produktion.terminiert`,
  `produktion.umgeplant`.
- **Plan/Ist:** im Auftrag je Arbeitsgang Vorgabezeit gegen gestempelte Zeit, Planspanne und Verzug; der Bericht
  `produktion.auslastung` heißt jetzt „Auslastung der Arbeitsplätze (Plan/Ist)" und rechnet die Kapazität aus
  Schichtmodell, Kalender und Ausfallzeiten (statt Pauschale) mit zusätzlichen Spalten *Geplant* und *Ist/Plan*.
- **Dashboard-Widget** „Kapazitätsauslastung" (nächste 14 Tage, Überlast hervorgehoben), Standard im Profil
  Fertigungsleitung.
- **REST-API:** `/api/v1/kapazitaet/schichtmodelle/`, `/kalender/` (Filter `jahr`, `art`, `datum_von/bis`),
  `/ausfallzeiten/` (Filter `arbeitsplatz`, `grund`, `datum_von/bis`), `GET /api/v1/kapazitaet/auslastung/`
  (`?von=&bis=&raster=tag|kw&arbeitsplatz=&art=`), `/api/v1/arbeitsgaenge/` (Planfelder, Filter `auftrag`,
  `arbeitsplatz`, `geplant`, `fixiert`, `plan_von/bis`) mit `POST …/umplanen/` und `GET …/umplanungen/`;
  am Fertigungsauftrag `POST …/terminieren/`, `GET …/plan-ist/`, `POST /api/v1/fertigungsauftraege/neuplanung/`
  (202 + Job-ID im Hintergrund). Fachliche Konflikte → 409.
- Einstellungen: `ERP_KAPAZITAET_STUNDEN_TAG` (8, Standardschicht bei der Migration),
  `ERP_FEIERTAGE_LAND` (BY), `ERP_KAPAZITAET_HORIZONT_TAGE` (730), `ERP_KAPAZITAET_JOB_AB` (30).
- Hilfeartikel `hilfe/kapazitaet.md`. Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 23.

### Forecasting & Bestellvorschläge (Feature 12)

Verbrauchsprognose je Artikel und prognosebasierte Disposition mit Bestellvorschlägen. Menü **Einkauf →
Bestellvorschläge (Prognose)** (`/einkauf/disposition/`) und **Prognosen** (`/einkauf/prognosen/`). Der einfache
Bestellvorschlag aus Melde-/Mindestbestand (`/einkauf/vorschlag/`) bleibt unverändert bestehen.

- **Prognose** aus dem Monatsverbrauch der letzten 24 Monate (Lagerabgänge aus Lieferschein und Produktion,
  abzüglich Lieferschein-Storno; der laufende Monat zählt nicht). Verfahren: **gleitender Durchschnitt** (3 Perioden),
  **exponentielle Glättung** (α = 0,3), **Saison** (Glättung × Saisonfaktor des Kalendermonats, ab 24 Monaten
  Historie) und **Automatisch** (kleinster MAPE, bei Gleichstand das einfachere Verfahren). Die **Prognosegüte MAPE**
  wird je Verfahren über die letzten 12 Monate rückwirkend gemessen. Verfahren, Perioden, α und „in der Disposition
  berücksichtigen" sind je Artikel einstellbar (`Prognoseeinstellung`); Detailseite mit Diagramm Ist/Prognose.
- **Disposition** je Lagerartikel (ohne Eigenfertigung mit aktiver Stückliste und Arbeitsplan): freier Bestand
  − Reservierungen aus Aufträgen − Materialbedarf offener Fertigungsaufträge (Entwürfe per Stücklistenauflösung)
  − Rohstoffbedarf offener Auftragsmengen von Eigenfertigungsartikeln ohne Fertigungsauftrag (Stücklistenauflösung)
  + offene Bestellmengen (inkl. Entwürfe) gegen Prognosebedarf über Wiederbeschaffungszeit + Reichweite (30 Tage)
  + Sicherheitsbestand (`mindestbestand`), Meldebestand als Auslöser. Menge auf Mindestbestellmenge, Losgröße
  (`bestellmenge`) und Verpackungseinheit aufgerundet. Lieferant = bevorzugter Lieferant, sonst Hauptlieferant aus
  dem Katalog; Preis = Katalog-Staffelpreis, sonst Artikel-Einkaufspreis. Jeder Vorschlag trägt eine **Begründung**
  in Klartext und die Rechenwerte; **kritisch**, wenn der verfügbare Bestand den Sicherheitsbestand bereits unterschreitet.
- **Bestellvorschläge:** Liste (50 je Seite, auf dem Handy als Karten) mit Filtern Status, Lieferant, ohne
  Lieferant, kritisch, Bedarfstermin und Suche. Aktionen **ändern** (Menge, Lieferant, Preis), **verwerfen** (Pflichtgrund,
  Sperre 7 Tage) und **übernehmen**: je Lieferant ein **Bestellentwurf** (ohne Nummer – die Nummer vergibt erst die
  Freigabe, GoBD). Jede Aktion steht im unveränderlichen `BestellvorschlagProtokoll` und im Audit-Log. Geänderte Vorschläge
  bleiben bei neuen Läufen stehen und blockieren einen zweiten Vorschlag für denselben Artikel.
- **Prognoselauf** über Oberfläche, Hintergrundauftrag `einkauf.prognoselauf` (ab 200 Artikeln automatisch im
  Hintergrund; Zeitplan „Prognoselauf & Bestellvorschläge", täglich, standardmäßig inaktiv) oder
  `python manage.py erp_forecast [--artikel NR …] [--hintergrund]`. Ein neuer Lauf ersetzt die offenen Vorschläge;
  geänderte, übernommene und verworfene bleiben erhalten.
- **Rechte** über das Modul Einkauf: lesen = sehen; anlegen = Prognoselauf und Übernahme; ändern = ändern,
  verwerfen und Prognoseeinstellung.
- **Dashboard-Widget** „Bestellvorschläge" (offene und kritische Vorschläge), Standard im Profil Sachbearbeiter Einkauf.
- **REST-API:** `/api/v1/einkauf/bestellvorschlaege/` (Filter `status`, `lieferant`, `ohne_lieferant`, `kritisch`,
  `artikel`, `lauf`, `bedarfstermin_bis`, Suche `q`; `PATCH` ändern, `POST …/uebernehmen/` und `…/verwerfen/` mit
  `ids`), `/api/v1/einkauf/prognosen/` (lesen; Filter `artikel`, `methode`, `mape_ab`) und
  `/api/v1/einkauf/prognoselaeufe/` (`POST` startet einen Lauf: 201 sofort bzw. 202 + Job-ID im Hintergrund).
  Fachliche Konflikte → 409.
- Einstellungen: `ERP_FORECAST_HISTORIE_MONATE` (24), `ERP_FORECAST_HORIZONT_MONATE` (6),
  `ERP_FORECAST_REICHWEITE_TAGE` (30), `ERP_FORECAST_VERWERFEN_TAGE` (7), `ERP_FORECAST_JOB_AB` (200).
- Hilfeartikel `hilfe/forecasting.md`. Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 24.

### Lieferantenqualität & Abweichungsmanagement (Feature 9)

Lieferantenbewertung aus den gebuchten Wareneingängen und Abweichungsmanagement (Lieferantenreklamationen nach 8D).
Neues Modul **Lieferantenqualität** (`apps/qualitaet`, Menü **Lieferantenqualität**, `/qualitaet/`). Die Agenda
nennt zu Feature 9 nur den Titel; Umfang und Standardwerte wurden daher wie folgt festgelegt.

- **Scorecard** (`/qualitaet/`, Standard: letzte 12 Monate, Filter Zeitraum/Klasse/Lieferant, 50 je Seite, auf dem
  Handy als Karten) je Lieferant, bewertet je **Lieferposition** (Bestellposition in einem Wareneingang):
  **Termintreue** (Eingang im Fenster Solltermin −5/+2 Tage; Solltermin der Position, sonst der Bestellung),
  **Mengentreue** (Abweichung ≤ 5 % der offenen Menge), **Qualitätsquote** (keine QS-Sperre und keine Abweichung der
  Art Qualität/Papiere/Verpackung), **Preistreue** (Lieferscheinpreis ≤ Bestellpreis) und **ppm**.
  **Punkte** = gewichteter Mittelwert (Termin 30 %, Menge 20 %, Qualität 40 %, Preis 10 %) − Abzug für Abweichungen
  im Zeitraum (gering 0, mittel 2, kritisch 5, höchstens 20). **Klassen** A ≥ 90, B ≥ 75, sonst C; ohne Lieferungen
  „–“. Die Kennzahlen werden live mit konstant vier Abfragen berechnet (`apps/qualitaet/bewertung.py`).
- **Lieferantenseite** mit Monatsverlauf (12 Monate), Abweichungen, festgeschriebenen Bewertungen, Protokoll und
  **Qualitätsstatus**: freigegeben, bedingt freigegeben (Hinweis in der Bestellung), gesperrt (Bestellungen können
  nicht freigegeben werden, **Anfragen bleiben möglich**) sowie **verschärfte Eingangsprüfung** (jede WE-Position
  geht in die QS-Prüfung). Bedingt/gesperrt verlangen eine Begründung; Wiedervorlagedatum möglich.
- **Abweichungen** (`/qualitaet/abweichungen/`, Nummernkreis `QA-`): Art, Schwere, Forderung (Ersatz, Gutschrift,
  Nacharbeit, Rücksendung, Sonderfreigabe, Information), Bezug zu Wareneingang/Position/Bestellung/Artikel/Charge,
  betroffene Menge, interne Folgekosten und Gutschrift, 8D-Felder D2–D8. Ablauf **Offen → An Lieferant gemeldet**
  (Antwortfrist 14 Tage, überfällige rot) **→ Maßnahmen** (setzt D4 voraus) **→ Abgeschlossen**; Pflicht beim
  Abschluss: mittel/kritisch D4 + D5/D6, kritisch zusätzlich D8. **Wiedereröffnen** und **Stornieren** nur mit
  Begründung, nie Löschen. Erfassung direkt aus dem Wareneingang (Detail/Position, Werte werden übernommen);
  **Reklamations-PDF** (8D-Bericht) je Abweichung.
- **Automatik:** Eine **QS-Sperre im Wareneingang** legt automatisch eine Abweichung an (Qualitätsmangel, mittel;
  `ERP_LQ_AUTO_ABWEICHUNG`). Beim **Festschreiben** einer Bewertung wird ein Lieferant mit **Klasse C** bedingt
  freigegeben und unter verschärfte Prüfung gestellt (`ERP_LQ_C_VERSCHAERFT`; gesperrte bleiben gesperrt).
- **Festschreiben** (Recht Freigeben): Snapshot aller Lieferanten mit Lieferungen im Zeitraum samt Gewichten und
  Toleranzen, je Lieferant und Zeitraum nur einmal, Ende nicht in der Zukunft (`/qualitaet/bewertungen/`).
- **GoBD:** Festgeschriebene Bewertungen und das feldgenaue `Qualitaetsprotokoll` (wer, wann, vorher/nachher) sind
  per Code und Datenbank-Trigger unveränderlich; abgeschlossene/stornierte Abweichungen sind schreibgeschützt.
- **Rechte** (neues Modul `qualitaet`): lesen = ansehen; anlegen = Abweichung erfassen; ändern = bearbeiten, melden,
  Maßnahmen; freigeben = abschließen/wiedereröffnen, Lieferantenstatus, festschreiben; löschen = stornieren.
  Standardprofile: Einkauf alle Rechte, Leitung lesen + freigeben, Lagerist lesen + anlegen, Fertigungsleitung und
  Buchhaltung lesen.
- **Integration:** Dashboard-Widget „Lieferantenqualität“ (offene/überfällige Abweichungen, C-Lieferanten, Sperren;
  Standard bei Leitung, Sachbearbeiter Einkauf und Lagerist), **Offene Freigaben** „Abweichungen zum Abschluss“
  (Status Maßnahmen), **globale Suche** nach Nummer/Titel, Berichte `qualitaet.scorecard` und
  `qualitaet.abweichungen`, Verknüpfungen in Wareneingang und Bestellung, Einführungsschritt „Lieferanten bewerten“.
- **REST-API:** `/api/v1/qualitaet/abweichungen/` (Filter `status`, `art`, `schwere`, `lieferant`, `offen`,
  `ueberfaellig`, `erkannt_von`/`erkannt_bis`, Suche `q`, Sortierung; `POST` anlegen, `PATCH` bearbeiten, Aktionen
  `melden`, `massnahmen`, `abschliessen`, `wiedereroeffnen`, `stornieren`; `PUT`/`DELETE` → 405),
  `/api/v1/qualitaet/lieferantenkennzahlen/` (live; `von`, `bis`, `klasse`, `lieferant`, `sortierung`),
  `/api/v1/qualitaet/lieferantenbewertungen/` (lesen, `POST …/festschreiben/`) und `/api/v1/qualitaet/lieferantenstatus/`
  (lesen, `POST` setzen mit Recht Freigeben). Ungültige Filter → 400, fachliche Fehler → 409.
- Einstellungen: `ERP_LQ_GEWICHTE` (30,20,40,10), `ERP_LQ_TERMIN_FRUEH_TAGE` (5), `ERP_LQ_TERMIN_SPAET_TAGE` (2),
  `ERP_LQ_MENGE_TOLERANZ_PROZENT` (5), `ERP_LQ_KLASSE_A` (90), `ERP_LQ_KLASSE_B` (75), `ERP_LQ_ANTWORTFRIST_TAGE` (14),
  `ERP_LQ_AUTO_ABWEICHUNG` (an), `ERP_LQ_C_VERSCHAERFT` (an).
- Hilfeartikel `hilfe/lieferantenqualitaet.md`. Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 25.

### Anlagen & Investitionsplanung (P3 / Feature 2)

Anlagenbuchhaltung mit monatlicher AfA in die Fibu und Investitionsplanung mit Genehmigung und Plan/Ist-Vergleich.
Neues Modul **Anlagen & Investitionen** (`apps/anlagen`, Menü **Anlagen & Investitionen**, `/anlagen/`). Die Agenda
nennt zu Feature 2 nur den Titel; Umfang und Standardwerte wurden daher wie folgt festgelegt.

- **Anlagenklassen** (`/anlagen/klassen/`): `erp_grunddaten` legt acht Standardklassen zum Kontenrahmen an
  (SKR03/SKR04) – Software (36 Monate), Maschinen (120), Pkw (72), Betriebs- und Geschäftsausstattung (120),
  EDV-Hardware (12, digitale Wirtschaftsgüter), Büroeinrichtung (156), GWG und Sammelposten – je mit Bestands- und
  AfA-Konto, Standardmethode und Nutzungsdauer nach amtlicher AfA-Tabelle. Bestehende Klassen bleiben unverändert;
  neue Konten: 0485/0675 Sammelposten, 2310/6895 Anlagenabgänge, 4822/6200, 4840/6230, 4862/6264.
- **Anlagen** (`/anlagen/`, Inventarnummer `ANL-000001` ohne Jahr, Filter Status/Klasse/Kostenstelle/Suche,
  50 je Seite): Aktivierung von Hand oder **direkt aus einer gebuchten Eingangsrechnung** (Button „Als Anlage
  aktivieren“; Lieferant, Bestellung, Datum und Nettobetrag werden übernommen). Die Aktivierung bucht **keine**
  Anschaffungskosten – diese laufen über die Eingangsrechnung (Position auf dem Bestandskonto der Klasse).
  **Methode automatisch:** Anschaffungskosten ≤ 800 € → GWG (Sofortabschreibung im Anschaffungsmonat), sonst die
  Methode der Klasse; Sammelposten (250–1.000 €) nur bei Wahl der Klasse/Methode. Altdatenübernahme über
  „AfA außerhalb gebucht bis“ und „übernommene kumulierte AfA“. Detailseite mit AfA-Plan je Jahr, Positionen und
  Protokoll. Bewertungsfelder (Klasse, Datum, AK, Methode, Nutzungsdauer, Satz, Übernahme) sind nach der ersten
  gebuchten AfA gesperrt.
- **AfA-Berechnung** (`apps/anlagen/afa.py`): **linear** monatsgenau pro rata temporis (Anschaffungsmonat zählt voll,
  kumulative Rundung, Summe exakt), **degressiv** mit automatischem Wechsel zur linearen AfA, sobald diese höher ist –
  nur in den steuerlichen Zeitfenstern (01/2009–12/2010 und 01/2020–12/2022: 2,5-fach, max. 25 %; 04/2024–12/2024:
  2-fach, max. 20 %; 07/2025–12/2027: 3-fach, max. 30 %), sonst Fehler (`ERP_ANLAGEN_DEGRESSIV_FREI` schaltet die
  Prüfung ab). **GWG** im Anschaffungsmonat, **Sammelposten** je 1/5 im Dezember der fünf Jahre ab Anschaffungsjahr
  (kein Einzelabgang). Erinnerungswert 0 € (`ERP_ANLAGEN_ERINNERUNGSWERT`).
- **AfA-Lauf** (`/anlagen/afa/`, Recht Freigeben): Vorschau und Buchung eines Monats als **eine Sammelbuchung** zum
  Monatsende in die Fibu (Soll AfA-Konto / Haben Bestandskonto, je Kontenpaar), **nicht gebuchte Vormonate werden
  nachgeholt**, je Monat nur ein gebuchter Lauf, nie in die Zukunft, Periode muss offen sein. **Storno** nur des
  letzten Laufs mit Begründung (Gegenbuchung, Anlagenstände werden zurückgesetzt). Die Seite zeigt den fälligen Monat.
- **Abgang** (Verkauf, Verschrottung, Sonstiges; Recht Freigeben): die noch nicht gebuchte AfA bis einschließlich
  Abgangsmonat und die Ausbuchung des Restbuchwerts auf 2310 (SKR04 6895) gegen das Bestandskonto werden in einer
  Buchung erfasst; ist bereits AfA nach dem Abgangsmonat gebucht, müssen diese Läufe zuerst storniert werden. Der
  Erlös wird nur informativ erfasst (die Ausgangsrechnung bleibt in der Fakturierung). Sammelposten haben keinen
  Einzelabgang. Storno des Abgangs mit Begründung (Recht Löschen, Gegenbuchung).
- **Anlagenspiegel** (`/anlagen/spiegel/`, Geschäftsjahr) je Klasse: AK Anfang, Zugänge, Abgänge, AK Ende,
  kumulierte AfA Anfang, AfA des Jahres, AfA auf Abgänge, kumulierte AfA Ende, Buchwerte – auf Basis der
  **gebuchten** AfA (inkl. übernommener Altdaten).
- **Investitionsplan** (`/anlagen/investitionen/`, Nummer `IP-JJJJ-0001`): Titel, Begründung, Planjahr/-monat,
  Kostenstelle, Anlagenklasse, Planbetrag, Priorität, Verantwortlicher, Bestellung. Ablauf **Geplant → Genehmigt →
  Bestellt → Aktiviert** sowie Zurückstellen (zurück in die Planung) und Verwerfen/Wiederaufnehmen, jeweils mit
  Begründung, wo sinnvoll. **Vier-Augen-Prinzip:** die eigene Investition kann nicht selbst genehmigt werden
  (`ERP_ANLAGEN_VIER_AUGEN`). Anlagen dürfen nur genehmigte/bestellte Investitionen referenzieren; die erste Anlage
  setzt die Investition auf „Aktiviert“. **Budget je Kostenstelle** (Plan, genehmigt, Ist = Anschaffungskosten der
  verknüpften Anlagen, Rest, Überschreitung rot) und **Plan-AfA** der offenen Investitionen für fünf Jahre.
- **GoBD:** AfA-Positionen und das feldgenaue `Anlagenprotokoll` sind per Datenbank-Trigger unveränderlich;
  gebuchte AfA-Läufe dürfen nur storniert, nie geändert oder gelöscht werden (Trigger `anlagen_afalauf_gobd`).
  Alle drei Trigger stehen in `erp_pruefen`. Anlagen werden nie gelöscht.
- **Rechte** (neues Modul `anlagen`): lesen = ansehen; anlegen = Anlage aktivieren, Investition planen; ändern =
  bearbeiten, „bestellt“, „aktiviert“; freigeben = AfA-Lauf buchen, Abgang buchen, Investition genehmigen/
  zurückstellen/verwerfen; löschen = AfA-Lauf und Abgang stornieren. Standardprofile: Buchhaltung alle Rechte,
  Leitung lesen + freigeben.
- **Integration:** Dashboard-Widget „Anlagen & Investitionen“ (Anzahl, Buchwert, fälliger AfA-Monat, Plan/genehmigt/
  Ist des Jahres, offene Genehmigungen; Standard bei Leitung und Buchhaltung), **Offene Freigaben** „Investitionen
  zur Genehmigung“, **globale Suche** (Gruppe „Anlagen & Investitionen“: Inventarnummer, Bezeichnung, Seriennummer bzw. Nummer/Titel),
  Berichte `anlagen.spiegel`, `anlagen.afa_vorschau` und `anlagen.investitionsplan` (Plan/Ist), Button in der
  Eingangsrechnung, Einführungsschritt „Anlagen und AfA“, Ereignisse `anlagen.aktiviert`, `anlagen.afa_gebucht`,
  `anlagen.abgang`, `anlagen.investition_genehmigt`. Demodaten: drei Anlagen (Maschine, Pkw mit Altdatenübernahme,
  GWG), ein AfA-Lauf und zwei Investitionen.
- **REST-API** (Feature-19-Konventionen): `/api/v1/anlagen/anlagen/` (Filter `status`, `klasse`, `methode`,
  `kostenstelle`, `investition`, `eingangsrechnung`, `angeschafft_von`/`angeschafft_bis`, Suche `q`, Sortierung;
  `POST` aktivieren, `PATCH` bearbeiten, `GET …/afa-plan/`, `POST …/abgang/`, `POST …/abgang-stornieren/`;
  `PUT`/`DELETE` → 405), `/api/v1/anlagen/klassen/` (lesen), `/api/v1/anlagen/afa-laeufe/` (lesen,
  `GET …/vorschau/?jahr=&monat=`, `POST …/buchen/`, `POST …/{id}/stornieren/`) und `/api/v1/anlagen/investitionen/`
  (Filter `jahr`, `status`, `kostenstelle`, `prioritaet`, `klasse`; `POST`, `PATCH`, Aktionen `genehmigen`,
  `zurueckstellen`, `bestellt`, `verwerfen`, `wiederaufnehmen`, `aktivieren`). Fachliche Fehler → 409.
- Einstellungen: `ERP_ANLAGEN_GWG_GRENZE` (800), `ERP_ANLAGEN_SAMMELPOSTEN_UNTERGRENZE` (250),
  `ERP_ANLAGEN_SAMMELPOSTEN_OBERGRENZE` (1000), `ERP_ANLAGEN_ERINNERUNGSWERT` (0), `ERP_ANLAGEN_DEGRESSIV_FREI` (aus),
  `ERP_ANLAGEN_VIER_AUGEN` (an).
- **Grenzen:** keine Teilabgänge und keine Zuschreibungen; außerplanmäßige AfA nur als Konto (4840/6230), ohne
  eigenen Ablauf; kein Leasing, keine IFRS-/Parallelbewertung, keine Anlagen im Bau mit Teilaktivierung;
  Investitions-Ist = Anschaffungskosten der verknüpften Anlagen (keine Obligo-Rechnung aus Bestellungen);
  Kostenstelle als freies Textfeld; Veräußerungserlös ohne automatische Fakturierung; der AfA-Lauf setzt ein
  angelegtes Geschäftsjahr mit offener Periode voraus.
- Hilfeartikel `hilfe/anlagen.md`. Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 26.

### Projektplanung (P3 / Feature 3)

Projekte mit Phasen, Meilensteinen, server-gerendertem Gantt-Diagramm und laufendem Budget-vs.-Ist-Vergleich aus
Einkauf, Finanzbuchhaltung und Produktion. Neues Modul **Projekte** (`apps/projekte`, Menü **Projekte**,
`/projekte/`). Die Agenda nennt zu Feature 3 nur den Titel; Umfang und Standardwerte wurden wie folgt festgelegt.

- **Projekte** (`/projekte/`, Nummer `PRJ-JJJJ-0001`, Filter Status [Standard: offene]/Kunde/Projektleitung/Suche,
  50 je Seite): Titel, Ziel, Laufzeit (Start/geplantes Ende), optional Kunde, **Kundenauftrag** (höchstens ein Projekt je
  Auftrag), Kostenstelle (Freitext wie bei den Anlagen), Projektleitung, Budget netto je **Kostenart** (Material,
  Fremdleistung, Personal/Stunden, Sonstiges) und Stundensatz. Ablauf **Geplant → Aktiv ⇄ Pausiert →
  Abgeschlossen** bzw. **Abgebrochen**, Wiederaufnahme mit Begründung. Nach dem Start ist das Budget nur mit
  Freigaberecht änderbar (alt/neu im Protokoll); Abschluss erst, wenn alle Meilensteine erreicht sind – dabei werden
  Budget, Ist, Obligo und Stunden im Protokoll festgeschrieben, danach ist das Projekt schreibgeschützt.
- **Phasen und Meilensteine:** Phasen (Arbeitspakete) mit Zeitraum innerhalb der Projektlaufzeit, Fortschritt
  0–100 %, Verantwortlichem und optionalem **Vorgänger** (Ende-Anfang-Beziehung, Zyklen werden abgelehnt);
  Meilensteine mit Termin, optional je Phase, **Erreicht** (Verzug wird protokolliert) und Zurücksetzen mit Grund.
  **Verschieben** verschiebt Projekt, Phasen und offene Meilensteine um n Tage. Projektfortschritt = nach Dauer
  gewichteter Mittelwert der Phasen, Plan-Fortschritt = verstrichener Anteil der Laufzeit.
- **Gantt** (`apps/projekte/gantt.py`): ohne JavaScript, alle Balken als Prozentwerte des Zeitraums – passt in jede
  Breite (kein horizontales Scrollen bei 360/768 px), Achse in Wochen, Monaten oder Quartalen je nach Zeitraum.
  Projektseite: Projektbalken, Phasen mit Fortschrittsanteil, Meilenstein-Rauten (grün erreicht, rot überfällig),
  Heute-Linie. **Portfolio-Gantt** (`/projekte/gantt/`) für alle gefilterten Projekte, Balkenfarbe = Terminampel.
- **Budget vs. Ist** (`apps/projekte/auswertung.py`, für beliebig viele Projekte mit konstanter Query-Zahl):
  zugeordnete **Bestellungen** – Ist = nicht stornierte Eingangsrechnungen zur Bestellung, **Obligo** = restlicher
  Bestellwert (bestellt/teilgeliefert/geliefert, nie negativ); zugeordnete **Eingangsrechnungen** ohne Bestellbezug
  – Nettobetrag; **Fertigungsaufträge** (zugeordnet oder automatisch aus den Positionen des Kundenauftrags) –
  Material = Entnahmen, Personal = Lohn + Arbeitsplatzkosten der Stempelzeiten (Bewertung wie die
  FA-Nachkalkulation); **Projektbuchungen** – manuelle Kosten oder Stunden × Stundensatz (Projekt, sonst
  `ERP_PROJEKTE_STUNDENSATZ`). Ein Beleg gehört höchstens zu einem Projekt; Rechnungen einer zugeordneten Bestellung
  werden nicht doppelt gezählt. Kennzahlen je Kostenart: Budget, Ist, Obligo, Prognose (Ist + Obligo), Rest,
  Verbrauch %, bei Kundenauftrag Auftragswert und Deckungsbeitrag. **Budgetampel** gelb ab
  `ERP_PROJEKTE_BUDGET_WARNUNG_PROZENT` (90 %), rot ab 100 %; **Terminampel** rot bei überfälligem Meilenstein oder
  überschrittenem Endtermin, gelb bei mehr als 15 Prozentpunkten Rückstand zum Plan-Fortschritt.
- **GoBD:** Projektbuchungen sind unveränderlich (Korrektur per Storno-Gegenbuchung mit Grund), das feldgenaue
  `Projektprotokoll` ebenso – beides per Datenbank-Trigger (`projekte_buchung_unveraenderlich`,
  `projekte_protokoll_unveraenderlich`, in `erp_pruefen`). Projekte werden nie gelöscht (API `DELETE` → 405).
- **Rechte** (neues Modul `projekte`): lesen = ansehen; anlegen = Projekt anlegen; ändern = bearbeiten, Phasen/
  Meilensteine pflegen, Belege zuordnen, buchen, starten/pausieren/fortsetzen/verschieben; freigeben = Budget nach
  Start ändern, abschließen, abbrechen, wiederaufnehmen; löschen = Buchungen stornieren, Zuordnungen lösen, Phasen
  und Meilensteine entfernen. Standardprofile: Leitung alle Rechte, Vertrieb lesen/anlegen/ändern, Einkauf und
  Buchhaltung lesen.
- **Integration:** Dashboard-Widget „Projekte“ (offene/kritische Projekte mit Termin- und Budgetampel, überfällige
  Meilensteine; Standard bei Leitung und Vertrieb), **globale Suche** (Gruppe „Projekte“: Nummer, Titel,
  Kostenstelle – gemeinsam mit Anlagen/Investitionen in einer UNION-Abfrage), Bericht `projekte.budget`
  („Projekte Budget vs. Ist“, Filter Zeitraum/Kunde, Export), Einführungsschritt „Projekte planen“, Ereignisse
  `projekte.abgeschlossen` und `projekte.meilenstein_erreicht`. Demodaten: ein aktives Kundenprojekt mit drei
  Phasen, drei Meilensteinen, zugeordneter Bestellung und Fertigungsauftrag sowie zwei Buchungen und ein geplantes
  internes Projekt.
- **REST-API** (Feature-19-Konventionen): `/api/v1/projekte/projekte/` (mit Kennzahlen; Filter `status`, `kunde`,
  `auftrag`, `verantwortlich`, `kostenstelle`, `start_von`/`start_bis`, `ende_von`/`ende_bis`, Suche `q`,
  Sortierung; `POST`, `PATCH`, `POST …/status/`, `POST …/verschieben/`, `GET …/kosten/`, `GET …/protokoll/`;
  `PUT`/`DELETE` → 405), `/api/v1/projekte/phasen/`, `/api/v1/projekte/meilensteine/` (`POST …/erreicht/`,
  `POST …/zuruecksetzen/`), `/api/v1/projekte/zuordnungen/` (`POST …/loesen/`) und `/api/v1/projekte/buchungen/`
  (`POST …/stornieren/`). Fachliche Fehler → 409.
- Einstellungen: `ERP_PROJEKTE_BUDGET_WARNUNG_PROZENT` (90), `ERP_PROJEKTE_STUNDENSATZ` (65 €).
- **Grenzen:** kein Ressourcen-/Kapazitätsabgleich der Projektmitarbeiter und keine Zeiterfassung je Mitarbeiter
  auf Projekte (Stunden nur als Projektbuchung bzw. über FA-Stempelzeiten); keine Berechnung des kritischen Pfads
  (nur Ende-Anfang-Prüfung der Vorgänger); Gantt ohne Drag & Drop (Verschieben per Tage-Eingabe); Rechnungen und
  Bestellungen werden ganz einem Projekt zugeordnet (keine Aufteilung); FA-Kosten ohne Gemeinkostenzuschläge;
  keine Projektfakturierung/Abschlagsrechnungen; Kennzahlen werden live berechnet und erst beim Abschluss
  festgeschrieben; Kostenstelle als Freitext.
- Hilfeartikel `hilfe/projektplanung.md`. Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md),
  Abschnitt 27.

### Workflows / Freigabeketten (P3 / Feature 10)

Neues Modul `apps/workflows` (Menü „Workflows") für konfigurierbare, mehrstufige Freigaben bestehender Vorgänge.
**Ohne aktive Freigabekette ändert sich nichts** – die Fachmodule arbeiten dann wie bisher.

- **Prozesse:** Bestellfreigabe (`einkauf.bestellung`, Ausführung = Bestellung freigeben/Nummer vergeben),
  Rechnungsfreigabe Fibu (`fibu.eingangsrechnung`, Ausführung = buchen), Rechnungsfreigabe DMS (`dms.rechnung`,
  Ausführung = verbuchen und archivieren) und Investitionsgenehmigung (`anlagen.investition`). Weitere Prozesse
  lassen sich in `apps/workflows/prozesse.py` per `registrieren(Prozess(...))` ergänzen.
- **Freigabeketten** (`/workflows/definitionen/`, Rechte anlegen/ändern/löschen): je Prozess mit Betragsschwelle
  (netto) und optionaler Kostenstelle; Ketten mit passender Kostenstelle haben Vorrang, danach gilt die höchste
  erreichte Schwelle. Sequenzielle Stufen mit
  Genehmiger *Benutzer*, *Profil/Gruppe* (ein Mitglied genügt) oder *Modulrecht* (wer im Fachmodul „freigeben"
  darf), optionaler Stufen-Schwelle (sonst übersprungen), Frist (Standard `ERP_WORKFLOW_FRIST_STUNDEN` = 48 h) und
  Eskalationsempfänger. Die Stufen werden beim Start kopiert – Änderungen gelten nur für neue Vorgänge. Benutzte
  Ketten werden nur deaktiviert.
- **Ablauf:** In den Fachmodulen sperrt eine passende Kette die Freigabe/Buchung („Freigabe anfordern" mit
  Begründung, Nummer `WF-JJJJ-0001`). Nach der letzten Genehmigung wird die Aktion automatisch mit dem Benutzer des
  letzten Genehmigers ausgeführt (abschaltbar je Kette; dann manuell). Ablehnung erfordert einen Kommentar;
  Antragsteller und Freigeber können laufende Vorgänge abbrechen. Steigt der Betrag nach dem Antrag, ist eine neue
  Freigabe nötig. **Vier-Augen-Prinzip:** Antragsteller und Ersteller genehmigen nicht, eine Person genehmigt nur
  eine Stufe.
- **Meine Freigaben** (`/workflows/`, zusätzlich als erste Gruppe in der zentralen Freigabeliste): offene Stufen
  des Benutzers inkl. Vertretungen und Eskalationen mit Genehmigen/Ablehnen und Kommentar; Vorgangsliste mit
  Filtern und Paginierung (50), Detailseite mit Stufen und Protokoll, Statusanzeige auf den Detailseiten der
  Fachobjekte.
- **Vertretung** (`/workflows/vertretungen/`): Zeitraum, Vertreter, Grund (z. B. Urlaub); eigene Vertretungen darf
  jeder pflegen, fremde nur mit Recht Ändern.
- **Eskalation:** Hintergrundauftrag `workflows.eskalation` (Standard-Zeitplan „Workflow-Fristen & Eskalation" alle
  15 Minuten, manuell `python manage.py erp_workflow_fristen`): nach Fristablauf geht die Stufe zusätzlich an den
  Eskalationsempfänger, ohne Empfänger wird erinnert – jeweils einmal je Stufe.
- **Audit:** `workflows_workflowprotokoll` ist per Trigger unveränderlich (GoBD, in `erp_pruefen`).
- **Benachrichtigung:** E-Mail über das Standard-Versandpostfach (wenn vorhanden und `ERP_WORKFLOW_MAIL=1`, Links
  absolut mit `ERP_BASIS_URL`), Dashboard-Widget „Meine Freigaben" (Standard bei Leitung, Einkauf, Buchhaltung),
  Ereignisse `workflows.gestartet`, `.schritt_offen`, `.genehmigt`, `.abgelehnt`, `.eskaliert`, globale Suche
  (Gruppe „Freigabevorgänge"), Einführungsschritt. Demodaten: Kette „Bestellfreigabe ab 5.000 €" mit zwei Stufen
  und ein laufender Vorgang.
- **Rechte** (neues Modul `workflows`): lesen = alle Vorgänge und Ketten ansehen (eigene Anträge und Vorgänge des
  eigenen Fachmoduls sind auch ohne dieses Recht sichtbar); anlegen/ändern/löschen = Ketten verwalten, ändern =
  fremde Vertretungen; Freigeben = fremde Vorgänge abbrechen. Genehmigen darf, wer in der Stufe zuständig ist – unabhängig vom Modulrecht. Standardprofile: Leitung
  alle, Einkauf/Vertrieb/Buchhaltung lesen.
- **REST-API:** `/api/v1/workflows/definitionen/`, `/api/v1/workflows/vorgaenge/` (`POST .../anfordern/`,
  `POST .../{id}/abbrechen/`, `POST .../{id}/ausfuehren/`, `GET .../{id}/protokoll/`), `/api/v1/workflows/aufgaben/`
  (offene Stufen des Benutzers, `POST .../{id}/genehmigen/`, `POST .../{id}/ablehnen/`) und
  `/api/v1/workflows/vertretungen/` (`POST .../{id}/beenden/`). Fachliche Fehler → 409.
- **Grenzen:** kein grafischer BPMN-Editor, nur sequenzielle Stufen (keine parallelen Zweige oder Bedingungen außer
  Betrag/Kostenstelle), Fristen in Kalenderstunden, Vertriebsbelege und Urlaubsanträge nicht im Umfang (Urlaub nur
  als Vertretung), die DMS-Verbuchung prüft die Kette des DMS-Prozesses (nicht zusätzlich die Fibu-Kette).
- Hilfeartikel `hilfe/workflows.md`. Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md),
  Abschnitt 28.

### Betriebsrat & Zeiterfassungs-Compliance (P4 / Feature 11)

Neues Modul `apps/zeiterfassung` (Menü „Zeiterfassung & Compliance") plus das reine Rechte-Modul `apps/zeitdaten`
(„Personenbezogene Zeitdaten"). Die Agenda nennt zu Punkt 11 nur den Titel; Umfang und Standardwerte sind hier
festgelegt. Grundlage sind die bestehenden Anwesenheiten (Kommen/Gehen am BDE-Terminal) und Auftragsstempelungen –
**es werden keine Zeitbuchungen verändert oder neu berechnet**.

- **ArbZG-Prüfung** (`apps/zeiterfassung/arbzg.py`): je Mitarbeiter und Arbeitstag (Datum des Kommens, Nachtschichten
  zählen zum Beginntag) aus den abgeschlossenen Anwesenheiten. Regeln und Standard-Schwere:

  | Regel | Grundlage | Schwere |
  |---|---|---|
  | Arbeitszeit > 8 h | § 3 Satz 2 ArbZG | Warnung (Ausgleich auf durchschnittlich 8 h binnen 6 Monaten nötig) |
  | Arbeitszeit > 10 h | § 3 ArbZG | Verstoß |
  | Ruhezeit < 11 h zum vorigen Arbeitsende | § 5 Abs. 1 ArbZG | Verstoß |
  | Pause < 30 min (> 6 h) bzw. < 45 min (> 9 h) | § 4 Satz 1 ArbZG | Verstoß |
  | > 6 h ohne Pause | § 4 Satz 3 ArbZG | Verstoß |
  | Arbeit an Sonntagen / Feiertagen | § 9 ArbZG | Warnung (Ausnahme §§ 10, 13 und Ersatzruhetag § 11 prüfen) |

  Lücken ab 15 Minuten zwischen zwei Anwesenheiten zählen als Pause. Feiertage: gesetzliche Feiertage des
  Bundeslands `ERP_FEIERTAGE_LAND` plus Betriebskalender-Einträge der Art „Feiertag". Mit aktivierter „fester
  Pausenregelung" der Betriebsvereinbarung wird die gesetzliche Mindestpause pauschal abgezogen. Der Prüflauf
  gleicht die Befunde ab (neu/entfallen; bewertete Befunde bleiben erhalten), täglich als Hintergrundauftrag
  `zeiterfassung.arbzg_pruefung` über die letzten `ERP_ZEIT_PRUEFUNG_TAGE` (14) Tage, manuell über **Jetzt prüfen**
  oder `python manage.py erp_arbzg_pruefen [--von JJJJ-MM-TT --bis JJJJ-MM-TT]`.
- **Befunde bewerten:** Stellungnahme, Status *Offen / Begründet (Ausnahme) / Erledigt* (Recht `zeiterfassung` ändern
  plus `zeitdaten` lesen).
- **Warnungen am Terminal:** Nach Kommen/Gehen weist das Stempel-Terminal auf eine Ruhezeit unter 11 h bzw. eine
  Tagesarbeitszeit über 9,5 h (Vorwarnung) oder über 10 h hin (abschaltbar in der Betriebsvereinbarung). Gebucht wird
  trotzdem – das ArbZG verbietet die Arbeit, nicht die Erfassung.
- **Zweckbindung/Datenschutz:** Personenbezogene Einzelauswertungen (Befundliste mit Namen, Tagesübersicht je
  Mitarbeiter, Korrekturprotokoll, Leistungsprofil) erfordern das eigene Recht **`zeitdaten` lesen** und vor jeder
  Anzeige die Wahl eines **Zwecks** (Arbeitszeitkontrolle, Lohnabrechnung, Klärung/Korrektur, Auskunft Art. 15
  DSGVO, Leistungsbeurteilung laut BV). Jeder Zugriff landet im **Zugriffsprotokoll** (wer, wann, Bereich, Zweck,
  betroffener Mitarbeiter, Parameter; auch über die REST-API). Die Übersicht zeigt nur **Gruppenwerte** je
  Lohngruppe und Regel; Gruppen unter der **Mindestgruppengröße** (BV, sonst `ERP_ZEIT_MINDESTGRUPPE` = 5,
  mindestens 2) werden zu „Übrige (zusammengefasst)" zusammengelegt oder unterdrückt.
- **Leistungsprofile** (Leistungsgrad-Verlauf der letzten 6 Monate je Mitarbeiter aus dem Akkord) gibt es **nur**,
  wenn eine Betriebsvereinbarung in Kraft ist, die diese Funktion ausdrücklich erlaubt (§ 87 Abs. 1 Nr. 6 BetrVG).
- **Betriebsvereinbarung** (`/zeiterfassung/vereinbarungen/`): Bezeichnung, Aktenzeichen/Fassung, Gültigkeit
  (ab/bis), aktivierte Funktionen (Leistungsprofile, Terminal-Warnungen, feste Pausenregelung), Mindestgruppe und
  Aufbewahrungsfristen in Monaten (Standard: Anwesenheiten 24 – § 16 Abs. 2 ArbZG, Befunde 24, Zugriffsprotokoll
  24, Korrekturprotokoll 72; 0 = keine automatische Löschung). Lebenszyklus *Entwurf → In Kraft → Beendet*; es ist
  immer höchstens eine Vereinbarung in Kraft (eine neue beendet die alte). In Kraft gesetzte Fassungen sind
  unveränderlich – Änderungen erfolgen über eine neue Fassung.
- **Löschfristen:** Hintergrundauftrag `zeiterfassung.loeschfristen` (täglich) bzw. Löschlauf mit Vorschau
  (Recht `zeiterfassung` löschen) oder `python manage.py erp_zeit_loeschfristen [--trocken]`. Gelöscht werden
  Anwesenheiten, Befunde, Zugriffs- und Korrekturprotokoll älter als die Frist; **ohne Betriebsvereinbarung wird
  nichts gelöscht**. Jeder Lauf wird im unveränderlichen Löschprotokoll mit Stichtagen und Anzahl festgehalten.
- **Korrekturprotokoll (GoBD):** Jede Korrektur und jeder Nachtrag von Anwesenheiten (neu: Korrigieren/Nachtragen in
  der Tagesübersicht, Recht `bde` ändern + `zeitdaten` lesen, Pflichtgrund) und von Auftragsstempelungen (Ereignis
  `bde.korrigiert`) wird mit Vorher/Nachher, Grund und Benutzer in einer SHA-256-Hash-Kette festgehalten.
  Korrektur-, Zugriffs- und Löschprotokoll sind per Datenbank-Trigger reine Anfügetabellen (Löschen nur im Löschlauf
  nach Frist, Löschprotokoll nie); `erp_pruefen` prüft Trigger und Hash-Kette.
- **Meine Arbeitszeiten** (`/zeiterfassung/meine-zeiten/`, Link im Seitenmenü für alle): jeder Benutzer mit
  verknüpftem Mitarbeiter sieht ohne weiteres Recht seine eigenen Anwesenheiten, Tagessummen, Befunde und
  Korrekturen (kein Zugriffsprotokoll-Eintrag für die eigene Einsicht).
- **Export für den Betriebsrat:** CSV (Semikolon, UTF-8 mit BOM) ausschließlich mit Gruppenwerten – keine Namen,
  Personalnummern oder Tageswerte einzelner Personen.
- **Rechte:** Modul `zeiterfassung` – lesen = Übersicht/Export/Vereinbarungen/Protokolle, anlegen = Prüflauf und
  BV-Entwurf, ändern = Entwurf bearbeiten und Befunde bewerten, freigeben = BV in Kraft setzen/beenden, löschen =
  Löschlauf. Modul `zeitdaten` – lesen = personenbezogene Einzelauswertungen. Standardprofile: Leitung alle Rechte
  in `zeiterfassung` und `zeitdaten` lesen (Arbeitgeberpflicht § 16 Abs. 2, § 17 ArbZG), Fertigungsleitung `zeiterfassung` lesen/anlegen/ändern + `zeitdaten`
  lesen, **neues Profil „Betriebsrat"** nur `zeiterfassung` lesen. „Nur Lesen" erhält `zeitdaten` nicht.
- **Weiteres:** Dashboard-Widget „ArbZG-Befunde" (nur Kennzahlen, Standard bei Leitung, Fertigungsleitung,
  Betriebsrat), Einführungsschritt „Arbeitszeit-Compliance prüfen", Ereignisse `zeiterfassung.pruefung_abgeschlossen`
  und `zeiterfassung.loeschlauf`, Hilfeartikel `hilfe/zeiterfassung.md`. Demodaten: BV „BV Arbeitszeit & BDE" in
  Kraft (Mindestgruppe 3), vier Wochen Anwesenheiten mit typischen Befunden (10,5-h-Tag, kurze Ruhezeit, fehlende
  Pause, Sonntagsarbeit), eine protokollierte Korrektur, ein Prüflauf und der Benutzer `betriebsrat`.
- **REST-API** (Konventionen Feature 19): `/api/v1/zeiterfassung/vereinbarungen/` (`POST .../{id}/in-kraft/`,
  `POST .../{id}/beenden/`, PATCH nur für Entwürfe), `/api/v1/zeiterfassung/auswertung/?von=&bis=` (Gruppenwerte),
  `/api/v1/zeiterfassung/pruefungslaeufe/` (POST startet einen Lauf), `/api/v1/zeiterfassung/befunde/` und
  `/api/v1/zeiterfassung/korrekturen/` (personenbezogen: Recht `zeitdaten` lesen und Pflichtparameter `zweck`, sonst
  400; `POST .../befunde/{id}/bewerten/`), `/api/v1/zeiterfassung/zugriffe/` und
  `/api/v1/zeiterfassung/meine-zeiten/`. Fachliche Fehler → 409.
- **Grenzen:** kein Durchschnitt über den Ausgleichszeitraum (6 Monate/24 Wochen) – Tage über 8 h sind nur Warnungen;
  keine Sonderregeln für Jugendliche (JArbSchG), Mutterschutz (MuSchG), Bereitschaftsdienst oder tarifliche
  Abweichungen nach § 7 ArbZG; Ersatzruhetage (§ 11) werden nicht nachgehalten; Auftragsstempelungen werden vom
  Löschlauf nicht gelöscht (Nachweis für Fertigungsaufträge/Akkord) und fließen nicht in die ArbZG-Prüfung ein;
  Gruppenbildung nur nach Lohngruppe; keine Wochenarbeitszeit-/Überstundenkonten (kein HR-Modul); die
  Anonymisierung schützt nicht vor Rückschlüssen durch Kombination mehrerer Zeiträume (Betriebsrat-Export daher
  zusätzlich über die Mindestgruppe begrenzt). Keine Rechtsberatung – die Regeln bilden das ArbZG vereinfacht ab.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 29.

### Intercompany-Buchhaltung (P4 / Feature 13)

Neues Modul `apps/intercompany` (Menü „Intercompany", Bereich Finanzen). Die Agenda nennt zu Punkt 13 nur den Titel;
Umfang und Standardwerte sind hier festgelegt. **Grundannahme:** Jede Konzerngesellschaft führt ihre Bücher in ihrer
**eigenen PYRON-Installation** (eigener Mandant); die Gesellschaften erkennen sich am **Kürzel**, Belege und
Saldenbestätigungen werden per Datei ausgetauscht.

- **Gesellschaften** (`/intercompany/gesellschaften/`): Kürzel, Name, Geschäftspartner (Pflicht für verbundene
  Gesellschaften – dessen Personenkonten zählen zum IC-Saldo), Land, USt-IdNr., Beteiligungsquote,
  Konsolidierungsart (Voll/Quote/Equity/keine), umsatzsteuerliche Organschaft, IC-Konten und Vorgabekonten. Die
  eigene Gesellschaft wird beim ersten Aufruf aus den Firmendaten angelegt. Leere IC-Konten eröffnet PYRON je
  Gesellschaft automatisch (Forderungen SKR03 ab 1310 / SKR04 ab 1260, Verbindlichkeiten SKR03 ab 0700 / SKR04 ab
  3400; belegte Nummern werden übersprungen) – vor dem ersten Buchen mit dem Steuerberater abstimmen.
- **IC-Verrechnungen** (`/intercompany/verrechnungen/`): Richtung (Forderung = IC-Forderung an Erlös + USt,
  Verbindlichkeit = Aufwand + Vorsteuer an IC-Verbindlichkeit), Art (Leistung, Umlage, Ware, Lizenz, Miete,
  Darlehen, Zinsen, Sonstiges), Netto/Steuer/Brutto, Kostenstelle. Konto- und Steuerschlüssel-Vorschlag nach Art,
  Land und Organschaft (Inland U19/V19, EU-Waren IGL/IGE19, EU-Leistung nicht steuerbar/RC19, Drittland AUS bzw.
  ohne, Darlehen/Zinsen/Organschaft ohne USt). Lebenszyklus *Entwurf → Gebucht → Storniert*: Buchen (Recht
  „freigeben") vergibt **IC-JJJJ-nnnnn** und erzeugt die Fibu-Buchung, danach unveränderbar; Storno nur mit
  Begründung und Gegenbuchung.
- **Belegaustausch** (`/intercompany/austausch/`): Export gebuchter Verrechnungen (einzeln oder je Gesellschaft und
  Zeitraum) als JSON-Datei (`PYRON-IC-BELEG`) mit SHA-256-Prüfsumme; Import bei der Partnergesellschaft prüft
  Prüfsumme, Absender und Empfänger und legt die Belege **gespiegelt als Entwurf** an (Partnernummer als Referenz,
  Dubletten werden übersprungen, Hinweis bei abweichendem Brutto).
- **Saldenabstimmung** (`/intercompany/abstimmungen/`, **ICA-JJJJ-nnnn**): eigener Saldo aus der Fibu (IC-Konten +
  Personenkonten des Partners) zum Stichtag, Partnersaldo manuell oder per importierter **Saldenbestätigung**
  (`PYRON-IC-SALDO`), Differenz = eigener Saldo + Partnersaldo, **Differenzanalyse** auf Belegebene (übereinstimmend,
  Betragsabweichung, nur bei einer Seite, Rest aus direkten Fibu-Buchungen). **Abschließen** (Recht „freigeben")
  friert die Aufstellung ein und versiegelt sie mit SHA-256; bei Differenz Begründung Pflicht. Eine Abstimmung je
  Gesellschaft und Stichtag.
- **Eliminierungsliste** (`/intercompany/eliminierung/`): je Partner IC-Forderungen/-Verbindlichkeiten zum Stichtag
  (Schuldenkonsolidierung) und Innenumsatz/-aufwand im Zeitraum (Aufwands- und Ertragskonsolidierung), gewichtet mit
  der Quote aus der Konsolidierungsart (Voll 100 %, Quote = Beteiligung, Equity/keine 0 %).
- **GoBD:** Gebuchte/stornierte Verrechnungen, abgeschlossene Abstimmungen und das Protokoll
  (`/intercompany/protokoll/`, jede Aktion inkl. Import/Export) sind per Datenbank-Trigger geschützt; `erp_pruefen`
  prüft die drei Trigger.
- **Rechte:** Modul `intercompany` – lesen = Listen, Exporte, Eliminierungsliste, Protokoll; anlegen = Gesellschaft,
  Verrechnung, Abstimmung, Import; ändern = Entwürfe/Gesellschaften, Partnersaldo manuell, Saldo aktualisieren;
  freigeben = Buchen, Stornieren, Abschließen; löschen = Entwürfe und offene Abstimmungen. Standardprofile:
  Buchhaltung alle Rechte, Leitung lesen + freigeben.
- **Weiteres:** Dashboard-Widget „Intercompany" (IC-Forderungen/-Verbindlichkeiten, offene Differenzen, Entwürfe;
  Standard bei Leitung und Buchhaltung),
  drei Standardberichte (`intercompany.salden`, `intercompany.eliminierung`, `intercompany.verrechnungen`),
  Einführungsschritt „Intercompany verrechnen und abstimmen", Nummernkreise `IC_VERRECHNUNG`/`IC_ABSTIMMUNG`,
  Hilfeartikel `hilfe/intercompany.md`. Demodaten: Tochter „MW-SVC" (Inland, Organschaft, Vollkonsolidierung) und „MW-PL" (Polen, 50 %
  Quotenkonsolidierung), vier gebuchte Verrechnungen und ein Entwurf, eine abgestimmte und eine offene Abstimmung
  mit Differenz.
- **REST-API** (Konventionen Feature 19): `/api/v1/intercompany/gesellschaften/`, `/verrechnungen/` (PATCH/DELETE nur
  Entwürfe, `POST .../{id}/buchen/`, `.../stornieren/`, `.../export/`, `POST .../import/`), `/abstimmungen/`
  (`.../partnersaldo/`, `.../aktualisieren/`, `GET .../differenzen/`, `.../abschliessen/`,
  `.../saldenbestaetigung/`, `POST .../import/`), `/protokoll/`, `/salden/?stichtag=` und
  `/eliminierung/?von=&bis=`. Fachliche Fehler → 409.
- **Grenzen:** eine buchende Gesellschaft je Installation (kein Mehrmandanten-Konzern in einer Datenbank);
  Belegaustausch per Datei statt Live-Schnittstelle; nur EUR (keine Fremdwährungsumrechnung); Steuerschlüssel sind
  vereinfachte Vorschläge (keine Sonderfälle wie Grundstücksleistungen, keine Verrechnungspreisdokumentation);
  keine Konsolidierungsbuchungen, keine Kapitalkonsolidierung und keine Zwischenergebniseliminierung – die
  Eliminierungsliste ist nur die Vorbereitung; Darlehen ohne Tilgungs-/Zinsplan.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 30.

### Druckerverwaltung & Druckaufträge über CUPS (P5 / Feature A1)

Neues Modul `apps/druck` (Menü „Druck", Bereich Verwaltung). Belege werden direkt auf Drucker eines **CUPS-Servers**
gedruckt; **ohne CUPS bleibt alles wie bisher** (PDF-Download, keine Drucken-Schaltflächen).

- **Adapter-Schicht** (`apps/druck/adapter.py`, `ERP_DRUCK_ADAPTER=auto`): pycups, wenn installiert, sonst die
  Kommandozeile `lp`/`lpstat`/`cancel` (Paket `cups-client`), sonst „aus". CUPS-Server per `ERP_DRUCK_CUPS_SERVER`
  (leer = lokal). Einheitliche Status- und Fehlermeldungen auf Deutsch.
- **Drucker** (`/druck/drucker/`): Bezeichnung, CUPS-Warteschlange, Standort, Papierformat (A4/A5/A6/Letter,
  Etikettenformate), Schacht (`InputSlot`), Duplex, **Raw-Druck (ZPL/EPL)** für Etikettendrucker, aktiv; Status
  prüfen (Bereit/Druckt/Angehalten/Nicht erreichbar), Testseite (PDF bzw. ZPL-Testetikett), **Übernahme aller
  Warteschlangen aus CUPS** als inaktive Drucker.
- **Druckregeln** (`/druck/regeln/`): Standarddrucker mit Kopienzahl und Schacht je Belegart (Lieferschein,
  Rechnung, Mahnung, Etikett, Sonstige); eine Regel mit Benutzer überschreibt den Standard. Auflösung: Benutzerregel
  → Standardregel der Belegart → Regel „Sonstige" (nur aktive Drucker). Gutschriften laufen als „Rechnung".
- **Drucken-Schaltfläche** an Beleg (Rechnung, Gutschrift, Lieferschein …), Lieferschein-Ansicht im Vertrieb und je
  Mahnung im Mahnlauf → Druckdialog (Drucker, Kopien 1–99, Schacht; vorbelegt aus der Druckregel).
- **Druckaufträge** (`/druck/auftraege/`): Status *Wartend → Gesendet → Gedruckt* bzw. *Fehler/Abgebrochen*,
  CUPS-Auftrags-ID, Versuche, Fehlertext; **Wiederholen** (Fehler/abgebrochen) und **Abbrechen** (wartend: Job der
  Queue, gesendet: in CUPS). Versand als Job `druck.senden` über `apps/jobs`; Zeitplan „Druckstatus abgleichen"
  (alle 2 min). Standard `ERP_DRUCK_SOFORT=auto`: läuft kein Worker, wird sofort im Request gesendet.
- **Raw-Druck (vorbereitet):** `services.raw_drucken(drucker, zpl, titel, benutzer)` bzw. API `quelle=raw` sendet
  ZPL/EPL unverändert an Raw-Drucker – Grundlage für den Etiketten-Designer (A2).
- **GoBD:** Festgeschriebene Belege werden aus dem PDF-Archiv gedruckt (Archiv nur gelesen, Prüfsumme der Druckdatei
  = Prüfsumme des Archiv-PDFs), Entwürfe wie in der PDF-Vorschau. Jede Druckdatei liegt als Kopie mit SHA-256 unter
  `MEDIA_ROOT/druck/` und wird vor dem Senden geprüft. **Druckprotokoll** (`/druck/protokoll/`: wer, was, wann –
  Anforderung, Versand, Ergebnis, Wiederholung, Abbruch, Drucker-/Regeländerungen) ist per Trigger
  `druck_protokoll_unveraenderlich` geschützt; `erp_pruefen` prüft ihn.
- **Rechte:** Modul `druck` – lesen = Listen/Protokoll; anlegen = drucken, eigene Aufträge wiederholen/abbrechen;
  ändern = Druckerverwaltung (Drucker, Regeln, Testseite, fremde Aufträge); löschen = Drucker ohne Aufträge, Regeln.
  Standardprofile: Leitung, Einkauf, Vertrieb, Produktion, Fertigungsleitung, Lagerist, Buchhaltung lesen + anlegen;
  „Nur Lesen" lesen; Druckerverwaltung nur Administrator. Gedruckt werden darf nur, was der Benutzer auch lesen darf
  (Belege bzw. Mahnwesen).
- **REST-API** (Konventionen Feature 19): `/api/v1/druck/drucker/` (`.../pruefen/`, `.../testseite/`,
  `POST .../importieren/`), `/regeln/`, `/auftraege/` (POST = drucken mit `quelle` beleg/mahnung/raw,
  `.../wiederholen/`, `.../abbrechen/`) und `/protokoll/`. Fachliche Fehler → 409, nur PATCH (PUT → 405).
- Hilfeartikel `hilfe/druck.md`.
- **Grenzen:** keine Treiberverwaltung (Warteschlangen/Treiber im CUPS), keine Druckkostenabrechnung, kein
  Sammeldruck ganzer Listen, Etikettenlayouts erst mit A2; Schacht- und Mediennamen sind treiberabhängig – die
  Abnahme am echten Drucker erfolgt beim Betreiber.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 31.

### Etiketten-Designer & Etikettendruck (P5 / Feature A2)

Neues Modul `apps/etiketten` (Menü „Etiketten drucken“) plus Rechte-Modul `apps/etiketten_vorlagen`. Etiketten werden im Browser gestaltet
und über die Druckverwaltung (A1) als PDF oder – auf Raw-Druckern – als ZPL gedruckt.

- **Formate** (`/etiketten/formate/`): Etikettgröße in mm, **Rolle** (ein Etikett je Seite) oder **Bogen** (Spalten ×
  Zeilen, Seitengröße, Ränder oben/links, Abstände waagerecht/senkrecht; Prüfung, dass das Raster auf die Seite
  passt). Mitgeliefert (Datenmigration): **100 × 50 mm**, **62 × 29 mm** (Rolle) und **A4-Bogen 3 × 7**
  (70 × 42,3 mm) – schreibgeschützt, nicht löschbar, aber kopierbar. Eigene Formate sind nur ohne Vorlagen löschbar.
- **Vorlagen** (`/etiketten/vorlagen/`): je Datenkontext (Artikel, Lagerplatz, Charge/Seriennummer, Wareneingang,
  Packstück, frei) und Format; Inhalt als **JSON mit Schema-Version** (`schema: 1`). Jede inhaltliche Änderung
  erzeugt eine neue, unveränderliche **Version** (SHA-256, Kommentar, wer/wann); ältere Versionen sind ansehbar und
  wiederherstellbar (als neue Version). Vorlagen werden deaktiviert statt gelöscht. Sieben Standardvorlagen
  (Artikel, Artikel EAN-13 A4-Bogen, Lagerplatz, Charge, Seriennummer, Wareneingang, Packstück) sind schreibgeschützt
  und kopierbar. **Vorschau als PDF und SVG** (je Version, mit Beispieldaten).
- **WYSIWYG-Designer** (`/etiketten/vorlagen/<id>/designer/`): Vanilla-JS ohne CDN (`static/etiketten/`), läuft
  offline. Elemente **Text** (mit Variablen `{artikelnummer}` …), **Variable**, **Linie**, **Rahmen**, **Bild/Logo**
  (PNG/JPEG/GIF/SVG ≤ 256 KB, eingebettet), Barcodes **Code-128, EAN-13, Code-39, DataMatrix** und **QR-Code**; Ziehen
  mit Maus/Touch, Raster 0,5 mm, Pfeiltasten, Eigenschaften in mm, Ebenen, Server-Vorschau mit Prüfung
  (z. B. EAN-Prüfziffer), Speichern mit Kommentar.
- **Barcodes:** Code-128/Code-39/EAN-13 über `python-barcode` (vorhanden), **QR über `segno`** (BSD),
  **DataMatrix über `ppf-datamatrix`** (MIT) – beide reines Python, neu in `requirements.txt`. EAN-13 akzeptiert
  12 Stellen (Prüfziffer wird ergänzt) oder 13 Stellen mit korrekter Prüfziffer.
- **Drucken** (`/etiketten/drucken/`): Vorlage, Anzahl je Datensatz (1–1000, gesamt höchstens `ERP_ETIKETTEN_MAX`),
  **Startposition auf dem Bogen** (angebrochene Bögen weiterverwenden), Ausgabe PDF oder ZPL (`ERP_ETIKETTEN_ZPL_DPI`,
  Standard 203 dpi), Ziel Download oder Drucker (Druckregel „Etikett“ aus A1 vorbelegt; Raw-Drucker erhalten
  automatisch ZPL). ZPL umfasst Text, Linien/Rahmen, alle Barcodes und QR; Bilder werden in ZPL weggelassen (Hinweis).
- **Etikett-Schaltflächen** an Artikel (Stammdaten und Lageransicht), Lagerort (je Lagerplatz bzw. alle Plätze),
  Charge/Seriennummer, Wareneingang (ein Etikett je Position) und Lieferschein (Packstück-Etiketten 1 … n).
  Datenquellen-Resolver je Kontext lesen nur und prüfen das Leserecht auf die Quelle.
- **GoBD:** Versionen (`etiketten_version_unveraenderlich`) und Etikettenprotokoll (`etiketten_druck_unveraenderlich`,
  wer, was, wann, Vorlagenversion, Anzahl, Startposition, Ausgabe, Druckauftrag, SHA-256) sind per Trigger
  unveränderlich und stehen in `erp_pruefen`. Auch Downloads werden protokolliert (`/etiketten/protokoll/`).
- **Rechte:** Modul `etiketten` – lesen = Vorlagen/Vorschau/Protokoll, anlegen = drucken (an Drucker zusätzlich
  `druck`/anlegen); Modul `etiketten_vorlagen` – Vorlagen und Formate pflegen (anlegen/ändern/löschen), standardmäßig
  nur Administrator. Fachprofile mit Druckrecht erhalten `etiketten` lesen + anlegen, „Nur Lesen“ lesen.
- **REST-API:** `/api/v1/etiketten/formate/` (`.../kopieren/`), `/vorlagen/` (`.../versionen/`,
  `.../wiederherstellen/`, `.../vorschau/?art=svg|pdf`, `.../kopieren/`, `.../drucken/`, `variablen/`) und
  `/protokoll/`. Fachliche Fehler → 409, Standardobjekte → 409, nur PATCH, Vorlagen ohne DELETE.
- Hilfeartikel `hilfe/etiketten.md`.
- **Grenzen:** keine Bedingungslogik/Formeln in Vorlagen (v1), ZPL nur Text/Linie/Rahmen/Barcode/QR (keine Bilder,
  Schrift = Druckerschrift `^A0`), keine Drehung von Elementen, `{seriennummer}` nur bei Chargen der Art
  Seriennummer gefüllt; Abnahme am echten Etikettendrucker beim Betreiber.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 32.

### Retouren/RMA – Kundenreklamationen (P5 / Feature B1)

Neues Modul `apps/rma` (Menü „Retouren (RMA)“). Kundenretouren laufen vollständig im ERP:
**Antrag → Genehmigung → Wareneingang (Sperrbestand) → Prüfung/Befund → Entscheidung je Position → Erledigung**.

- **Antrag** (`/rma/neu/`): aus dem Lieferschein (Schaltfläche „Retoure anlegen“ in der Lieferschein-Ansicht bzw.
  Suche nach Lieferscheinnummer) mit Übernahme von Kunde, Auftrag, Rechnung, Lieferdatum, **Charge/Seriennummer** und
  Preis je Position oder frei (Kunde, Artikel, Charge-/Seriennummer). Die Rückgabemenge wird gegen die gelieferte
  bzw. noch nicht retournierte Menge geprüft; chargen-/seriennummernpflichtige Artikel brauchen die Charge.
  Nummernkreis **RMA-JJJJ-NNNNN**, Gründe-Katalog (Defekt, Qualitätsmangel, Transportschaden, Falschlieferung,
  Mengenabweichung, nicht benötigt, Sonstiges; Pflege im Admin).
- **Gewährleistung:** `ERP_RMA_GEWAEHRLEISTUNG_MONATE` (Standard 24) ab Lieferdatum; danach wird die Retoure als
  **Kulanzfall** gekennzeichnet (kein Fehler, Hinweis in Liste, Detail und Beleg).
- **Genehmigung/Ablehnung** (Recht *freigeben*); optional über die Freigabekette **„rma.genehmigung“**
  (`apps/workflows`, Betrag = Warenwert). Storno nur vor dem Wareneingang (Recht *löschen*).
- **Wareneingang** der Retoure: Zugang in den **Sperrbestand** des Retourenlagers (`ERP_RMA_LAGERORT`, sonst
  Versandlager) mit Charge und dem Bewertungspreis des ursprünglichen Warenausgangs. Lagerbewegung „Retoure“ =
  Bewegungen mit Quelle `rma` über die bestehende Lagerlogik.
- **Prüfung:** Befund (QS) je Position, danach **Entscheidung je Position** mit Lagerbuchung: zurück an Lager
  (Umbuchung Sperr- → freier Bestand), Sperrlager (bleibt gesperrt), Verschrottung (Abgang), Nacharbeit (bleibt
  gesperrt bis zur Reparatur), **Rücksendung an Lieferant** (legt eine **Lieferantenreklamation** in
  `apps/qualitaet` an – Lieferant der Charge bzw. Hauptlieferant, Forderung Gutschrift – und bucht den Abgang),
  Rücksendung an Kunden (Abgang, keine Leistung).
- **Erledigung:** **Gutschrift** über den bestehenden Belegweg (`vertrieb.gutschrift_erstellen` → Beleg-Hashkette,
  Festschreibung, automatische Fibu-Buchung; Mengen werden den Rechnungspositionen zugeordnet), **Ersatzlieferung**
  (neuer Kundenauftrag zum Preis 0), **Reparatur** (Abgang der nachgearbeiteten Ware an den Kunden) oder
  **Ablehnung** (Begründung). Interne Kosten (Prüfung, Fracht, Nacharbeit) je Retoure.
- **Dokumente:** **RMA-Beleg** und **Retourenschein** (Rücksendeschein mit Code-128 und QR-Code der RMA-Nummer) als
  PDF; Druck über die Druckverwaltung A1 (Druckquellen `rma_beleg`, `rma_retourenschein`, Belegart „Sonstige“).
- **Auswertung** (`/rma/auswertung/`): Rückgabequote je Artikel und Kunde (retournierte / gelieferte Menge), Gründe,
  Warenwert, Gutschriften und Kosten; Berichte `rma.quote_artikel`, `rma.quote_kunde`, `rma.gruende` (Reporting
  inkl. Export) und Dashboard-Kachel „Retouren“.
- **GoBD:** unveränderliches Protokoll aller Statuswechsel, Befunde und Drucke (Trigger
  `rma_protokoll_unveraenderlich`, in `erp_pruefen`); Retouren werden nie gelöscht, nur storniert.
- **Rechte (Modul `rma`):** lesen; anlegen = Antrag, Wareneingang, Befund; freigeben = genehmigen/ablehnen; ändern =
  Entscheidung und Erledigung; löschen = stornieren. Profile: Vertrieb lesen/anlegen/löschen, Lagerist
  lesen/anlegen, Leitung lesen/ändern/freigeben, Einkauf/Buchhaltung/Nur Lesen lesen.
- **REST-API:** `/api/v1/rma/rueckgaben/` (Filter `status`, `kunde`, `lieferung`, `auftrag`, `artikel`, `grund`,
  `erledigungsart`, `kulanz`, `offen`, `datum_von/bis`; Aktionen `genehmigen`, `ablehnen`, `stornieren`,
  `wareneingang`, `befund`, `entscheiden`, `erledigen`), `/gruende/`, `/protokoll/` (nur lesend), `/statistik/`.
  Fachfehler → 409, kein DELETE.
- Hilfeartikel `hilfe/rma.md`.
- **Grenzen:** kein Kunden-Selbstservice (E8), kein Rücksendeetikett-Kontext im Etiketten-Designer (Folgepunkt),
  kein automatischer E-Mail-Versand des Retourenscheins (Download/Druck), Gutschrift nur mit Rechnungsbezug.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 33.

### Inventur-Ausbau (P5 / Feature B2)

Die bestehende Inventur in `apps/lager` (Menü **Lager → Inventur**) ist zu einer vollständigen Inventurlösung
ausgebaut: **Anlegen → Zählen (Zählaufträge, Blind-/Zweitzählung) → Zählung abschließen → Freigabe mit Bewertung**.

- **Inventurarten:** Stichtagsinventur (Buchung zum Stichtag) und permanente Inventur (Buchung zum Freigabedatum),
  je Lagerort, optional eingeschränkt auf eine **Zone** (neues Feld `Lagerplatz.zone`) und einen Artikelbereich
  („Artikelnummer beginnt mit"). Keine überlappenden laufenden Inventuren je Lagerort.
- **Zählaufträge je Zone** mit Zuweisung an eine Zählperson; Abschluss je Auftrag.
- **Blindzählung** (Standard an): Zähler sehen keinen Buchbestand; Buchbestand, Abweichung, Bewertung und CSV nur
  mit Recht *freigeben* (auch in der API verdeckt).
- **Zweitzählung** (Standard an, Toleranz 0 % = jede Abweichung): automatische Markierung bei Abweichung über der
  Toleranz; optional „durch andere Person". Die Zweitzählung gilt als Ergebnis.
- **Mobile Zählung mit Barcode-Scan** (`/lager/inventur/<id>/zaehlen/`): Scanfeld mit Autofokus (Hardware-Scanner
  als Tastatur-Wedge), erkennt Zähletikett `INVP-<id>`, Lagerplatz, Artikelnummer/EAN, Charge und Seriennummer
  (zählt direkt 1); Karten mit Touch-Zielen ≥ 44 px; **Nachtrag** gefundener Ware (Artikel, Platz, Charge/SN).
- **Chargen-/SN-Zählung** je Position; chargen-/SN-pflichtige Artikel brauchen beim Nachtrag eine Charge.
- **Zähletiketten** (A2): neuer Etiketten-Datenkontext „Zähletikett (Inventur)" mit Standardvorlage (Code-128
  `INVP-…`, Lagerplatz, Artikel, Charge), Druck je Inventur oder Zählauftrag.
- **Buchungssperre oder Fortschreibung** je Inventur: *Fortschreibung* (Standard) merkt den Buchbestand zum
  Zählzeitpunkt und bucht `Zählung − Buchbestand bei Zählung`; *Buchungssperre* blockiert in `lager.services.buchen()`
  alle Bewegungen im Umfang der laufenden Inventur und bucht gegen den aktuellen Bestand.
- **Freigabe** (Recht *freigeben*, getrennt vom Zählen = *aendern*): Differenzen als Inventurkorrektur ins
  unveränderliche Lagerjournal (Quelle `inventur`, Beleg = Inventurnummer); **Bewertung zum Bestandspreis**
  (gleitender Ø, ersatzweise EK) mit Inventurwert und Differenzwert (Seite **Bewertung**, CSV). Zurückweisen zur
  Nachzählung, Storno nur ohne Buchung (Recht *loeschen*).
- **GoBD:** unveränderliches **Inventurprotokoll** jeder Zählung, Zweitzählung, jedes Nachtrags, Abschlusses und
  jeder Freigabe (Seite **Protokoll**, CSV); nach Buchung/Storno sind Inventur und Positionen per DB-Trigger
  festgeschrieben (`lager_inventurprotokoll_unveraenderlich`, `lager_inventur_festgeschrieben`,
  `lager_inventurposition_festgeschrieben`, alle in `erp_pruefen`); Admin nur lesend.
- **REST-API:** `/api/v1/inventuren/` (Filter `status`, `art`, `verfahren`, `lagerort`, `zone`, `stichtag_von/bis`,
  Suche, Sortierung; POST legt an; Aktionen `zaehlen`, `nachtragen`, `auftrag_abschliessen`, `abschliessen`,
  `freigeben`, `zurueckweisen`, `stornieren`), `/api/v1/inventurpositionen/` (Filter `inventur`, `zaehlauftrag`,
  `artikel`, `lagerplatz`, `zweitzaehlung_noetig`, `offen`), `/api/v1/inventurprotokoll/` (nur lesend).
  Fachfehler → 409, kein DELETE.
- Hilfeartikel `hilfe/inventur.md`.
- **Grenzen:** keine Kamera-Barcode-Erkennung im Browser (Hardware-Scanner nötig), keine Offline-Zählung, Bewertung
  nur zum gleitenden Ø (kein Niederstwert/FIFO), keine automatische Fibu-Buchung der Inventurdifferenzen.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 34.

### Zoll-Stammdaten & Einfuhr-Referenzkalkulation (P5 / Feature C1)

Neue App `apps/zoll` (Menü **Stammdaten → Zollsätze** und **Einkauf → Einfuhrkalkulation**).

- **Artikel:** Zolltarifnummer mit Formatprüfung (8-stellig KN oder 10-stellig TARIC, Leerzeichen/Punkte werden
  entfernt), **Ursprungsland** (ISO-3166 Alpha-2), **Brutto-** (bisher „Gewicht“) und **Nettogewicht** je Einheit
  (netto ≤ brutto), Kennzeichen **präferenzberechtigt** (Ursprungsnachweis liegt vor).
- **Zollsätze** je Warennummer (2–10 Ziffern als Präfix, längste Übereinstimmung gewinnt) und Ursprungsland (leer =
  erga omnes, landesspezifisch hat Vorrang): Drittlands-, Präferenz- und EUSt-Satz, Gültigkeitszeitraum, Quelle.
  **Keine Rückwirkung:** Ein neuer Satz beginnt bei vorhandenen Sätzen frühestens heute und beendet den laufenden
  Satz am Vortag; Beenden frühestens zum Vortag; nur noch nicht wirksame Sätze dürfen korrigiert/gelöscht werden.
  Satzprüfung („welcher Satz gilt am Stichtag?“).
- **CSV-Import** mit Vorlage (Semikolon/Komma, UTF-8/Windows-1252, Dezimalkomma), Fehler je Zeile mit Grund,
  Modus „nur prüfen“.
- **Einfuhr-Referenzkalkulation** aus Bestellung, Artikel oder frei: Warenwert (mit Kurs) + Fracht bis Grenze +
  Versicherung = Zollwert → Zoll; EUSt-Bemessung = Zollwert + Zoll + Fracht ab Grenze → EUSt; Einstandswert =
  Zollwert + Fracht ab Grenze + Nebenkosten + Zoll (ohne EUSt, da Vorsteuer). Kopfkosten nach Wert oder
  Bruttogewicht verteilt (Rundungsrest an die größte Position), Präferenz- oder manueller Satz je Position.
  „Berechnen“ als Vorschau, „Speichern“ unveränderbar (Nummer `EK-00001`).
- **Artikelbewertung:** Referenz-Einstandspreis am Artikel und Bericht `zoll.einstandspreise` (Stamm-EK, gleitender
  Ø, Referenz-Einstandspreis, Aufschlag). Keine Auswirkung auf Lagerbewertung oder Buchungen.
- **Rechte:** Zollsätze lesen = *stammdaten/lesen*, pflegen/importieren = *stammdaten/aendern*; Kalkulationen lesen
  = *einkauf/lesen*, berechnen/speichern = *einkauf/anlegen*.
- **GoBD:** Kalkulationen sind als Referenzwert gekennzeichnet (Constraint `referenzwert = true`, Hinweis auf jeder
  Seite) und per Trigger unveränderbar (`zoll_kalkulation_unveraenderlich`, `zoll_kalkpos_unveraenderlich`);
  Trigger `zoll_zollsatz_historie` sperrt wirksame und abgelaufene Sätze (alle drei in `erp_pruefen`).
- **REST-API:** `/api/v1/zoll/saetze/` (Filter `warennummer`, `ursprungsland`, `gueltig_am`; POST mit
  *stammdaten/aendern*; Aktionen `beenden`, `finden`), `/api/v1/zoll/kalkulationen/` (Filter `bestellung`,
  `lieferant`, `artikel`, `stichtag_von/bis`; POST speichert; Aktion `berechnen` ohne Speichern). Fachfehler → 409,
  kein PUT/PATCH/DELETE.
- Hilfeartikel `hilfe/zoll.md`.
- **Grenzen:** keine automatische EZT-Online-Abfrage, keine ATLAS-Anmeldung; Sätze und Ergebnisse sind Referenzwerte,
  kein Zollbescheid. Antidumping-/Ausgleichszölle, Kontingente, Verbrauchsteuern und Zollwertanpassungen (Lizenzgebühren,
  Provisionen) werden nicht berechnet; sonstige Nebenkosten gehen vereinfachend nicht in die EUSt-Bemessung ein.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 35.

### Intrastat-Meldungen (P5 / Feature C2)

Neue App `apps/intrastat` (eigenes Menümodul **Intrastat**, Rechte-Modul `intrastat`).

- **Erfassung:** *Eingang* aus Wareneingangspositionen (Eingangsdatum im Monat, Lieferant mit Sitz in einem anderen
  EU-Staat laut Haupt-/Rechnungs-/Lieferadresse, ohne zurückgesandte Ware; Wert = Menge × Bestellpreis netto) und
  *Versendung* aus Lieferscheinen mit gebuchtem Warenausgang (Lieferdatum im Monat, Lieferland EU ≠ DE; Wert =
  anteiliger Nettobetrag nach Positionsrabatt; USt-IdNr. des Kunden). Merkmale: Warennummer (KN-8 aus der
  Zolltarifnummer), Partner- und Ursprungsland, Eigenmasse (Nettogewicht, ersatzweise Bruttogewicht mit Hinweis),
  Rechnungsbetrag, Art des Geschäfts, Verkehrszweig, Bundesland (99 bei Versendung ausländischer Ware),
  Lieferbedingung (Info). Einzelvorgänge bleiben je Position nachvollziehbar (`Intrastatquelle`).
- **Aggregation** je Warennummer, Partnerland, Ursprungsland, Art des Geschäfts, Verkehrszweig, Bundesland und
  USt-IdNr.; Rundung auf volle kg/€ (0 < x < 1 → 1).
- **Schwellenprüfung** je Richtung (Einstellung, Vorbelegung 3 Mio. €/1 Mio. €): Vorjahr überschritten → ganzes Jahr,
  sonst ab dem Monat der kumulierten Überschreitung; manuelles „immer meldepflichtig“. Übersicht mit 12-Monats-Status
  und Abgabefrist (10. Arbeitstag).
- **Plausibilitätsprüfung** (Fehler sperren den Abschluss): Melder-ID 16-stellig, Mandantenanschrift, Warennummer,
  Länder, Codes, Eigenmasse, Betrag, USt-IdNr. bei Versendung (Präfix passend zum Land, `QV…` zulässig); Warnungen
  z. B. für €/kg-Ausreißer und fehlende Meldepflicht.
- **Export** INSTAT/XML 6.2 (ein Envelope, eine Declaration) und Semikolon-CSV (15 Spalten) für IDEV;
  Beispieldateien `docs/beispiele/intrastat_*` (Testvergleich).
- **GoBD:** Abschluss erzeugt beide Dateien, speichert SHA-256 und setzt den Status *abgeschlossen*; die Trigger
  `intrastat_meldung_gobd`, `intrastat_position_gobd`, `intrastat_quelle_gobd` (in `erp_pruefen`) sperren jede
  Änderung/Löschung und prüfen die Prüfsummen beim Abschluss. Korrektur nur als **Berichtigungsmeldung** mit Grund
  und Verweis auf das Original.
- **Rechte:** lesen = Ansicht/Download; anlegen = erzeugen/neu erfassen/Berichtigung; aendern = Positionen und
  Einstellungen; freigeben = abschließen; loeschen = Entwurf verwerfen. Profile: Buchhaltung alles, Leitung lesen +
  freigeben, Einkauf/Vertrieb lesen.
- **REST-API:** `/api/v1/intrastat/meldungen/` (POST erzeugt; Aktionen `aktualisieren`, `pruefung`, `abschliessen`,
  `berichtigen`, `xml`, `csv`, `schwellen`; DELETE nur Entwurf) und `/api/v1/intrastat/positionen/` (PATCH im
  Entwurf). Fachfehler → 409.
- Hilfeartikel `hilfe/intrastat.md`.
- **Grenzen:** keine direkte Übermittlung (Upload in IDEV manuell, CSV-Importdefinition einmalig in IDEV anlegen);
  Formate und Schwellen vor Produktivbetrieb mit Steuerberater/Destatis abgleichen; Retouren, Gutschriften,
  Lohnveredelung und Dreiecksgeschäfte nicht automatisch; Feiertage in der Abgabefrist nicht berücksichtigt.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 36.

### Versanddienstleister & Versandetiketten (P5 / Feature E1)

Neue App `apps/paketversand` (eigenes Menümodul **Paketversand**, Rechte-Modul `paketversand`). Die bestehende App
`apps/versand` (Touren, Ladelisten, LVS) bleibt unverändert.

- **Adapter-Schicht** (`apps/paketversand/adapter.py`) mit einheitlicher Schnittstelle `anlegen` / `stornieren` /
  `verfolgen`: **Mock** (Standard, ohne Netzwerk, deterministische Sendungsnummern, simulierte Verfolgung),
  **DHL** Parcel DE Shipping API v2, **DPD** Cloud Webservice, **UPS** Shipping/Tracking API (OAuth) und **GLS**
  ShipIT. Fehler werden einheitlich als Fachfehler gemeldet: „Adresse ungültig“ (formale Prüfung vor dem Senden
  bzw. HTTP 400/422 des Dienstleisters), „Zeitüberschreitung“ (`ERP_VERSAND_TIMEOUT`) und Dienstleisterfehler
  (Verbindung, Anmeldung, Antwort). `ERP_VERSAND_ADAPTER=mock` erzwingt global den Mock (Test-/Schulungssystem).
- **Sendung aus dem Lieferschein** (Status *Kommissioniert* bis *Verladen*; Schaltfläche „Paketsendung“ am
  Lieferschein): Empfänger aus der Lieferanschrift (abweichend erfassbar), **Packstücke** 1..n mit Gewicht/Maßen,
  Vorschlag nach Gewicht und Höchstgewicht des Dienstleisters; höchstens eine aktive Sendung je Lieferschein.
  Nummernkreis `SEND` (`SEND-JJJJ-nnnnn`). Am Lieferschein zeigt die Karte „Paketsendungen und Packstücke“ alle
  Sendungen mit Paketnummern.
- **Versandetikett** als PDF oder ZPL: Etikett des Dienstleisters unverändert, sonst (Mock) über die neue
  A2-Etikettenvorlage „Versandetikett 100 × 150“ (Kontext *Versandetikett*, ein Etikett je Packstück, Barcode der
  Paketnummer). SHA-256 wird gespeichert und bei jedem Abruf geprüft. **Druck über A1** (Druckregel Belegart
  „Etikett“, ZPL nur an Raw-Drucker) oder Download mit Vermerk „gedruckt“.
- **Sendungsverfolgung** per Abfrage (Detailseite, API, `manage.py paketversand_verfolgen` für Cron); Ereignisse
  werden nur angefügt, Status *Unterwegs* / *Zugestellt* / *Zustellproblem* wird abgeleitet. **Storno** mit Grund
  nur vor der Übergabe, zuerst beim Dienstleister.
- **Zugangsdaten** je Dienstleister: Passwort, API-Schlüssel und -Geheimnis verschlüsselt (Fernet, Schlüssel
  `ERP_MAIL_SCHLUESSEL`, Präfix `enc1:`), nur schreibbar, nie angezeigt oder protokolliert; Umgebungsvariablen
  `ERP_VERSAND_<CODE>_<FELD>` haben Vorrang. Vorbelegt: DHL, DPD, UPS, GLS mit Adapter *Mock* und *Sandbox*.
- **GoBD:** Der Lieferschein wird nie verändert (Empfänger, Gewicht, Referenz als Kopie in der Sendung). Das
  `Versandprotokoll` hält Anlage, Etikett (mit SHA-256), Druck, Verfolgung, Storno, Fehler und Änderungen an
  Zugangsdaten (nur Feldnamen) fest. Trigger `paketversand_protokoll_unveraenderlich`,
  `paketversand_ereignis_unveraenderlich`, `paketversand_packstueck_unveraenderlich` und `paketversand_sendung_gobd`
  (keine Löschung; Nummer, Lieferschein, Dienstleister fest; Sendungsnummer und Etikett nach dem Setzen fest;
  Storno endgültig) – alle in `erp_pruefen`.
- **Rechte:** lesen = ansehen/Etikett; anlegen = Sendung, Druck, Verfolgung; aendern = Dienstleister/Zugangsdaten;
  loeschen = Storno. Profile: Lagerist lesen/anlegen/löschen, Vertrieb lesen/anlegen, Leitung lesen.
- **REST-API:** `/api/v1/paketversand/sendungen/` (POST legt an, ohne `pakete` gilt der Vorschlag; Aktionen
  `etikett`, `drucken`, `verfolgen`, `stornieren`; kein DELETE), `/api/v1/paketversand/dienstleister/` (GET/PATCH,
  Geheimnisse nur schreibbar) und `/api/v1/paketversand/protokoll/`. Fachfehler → 409.
- Hilfeartikel `hilfe/paketversand.md`.
- **Grenzen:** HTTP-Adapter gegen gemockte Antworten getestet, nicht gegen die Live-Systeme (vor Produktivbetrieb in
  der Sandbox abnehmen); DHL legt je Packstück eine Sendung an; keine Zoll-/Exportdokumente, Rücksendeetiketten oder
  Abholaufträge; Verfolgung nur per Abfrage (keine Webhooks); GLS-Etikett vereinfacht ausgewertet.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 38.

### Umsatzsteuer-Voranmeldung, ZM und OSS (P5 / Feature E2)

Neue App `apps/ustva` (Menümodul **Umsatzsteuer-Meldungen**, Rechte-Modul `ustva`). Die Meldungen werden aus den
Buchungszeilen der Finanzbuchhaltung mit Steuerschlüssel berechnet (Belegdatum im Meldezeitraum).

- **Umsatzsteuer-Voranmeldung (UStVA):** Kennzahlen je Steuerschlüssel (`kz_bemessung`, `kz_steuer`,
  `kz_vorsteuer`, z. B. U19 → Kz 81, U7 → 86, IGL → 41, AUS → 43, IGE19 → 89/61, RC19 → 84/85/67, V19/V7 → 66).
  Bemessungsgrundlagen werden auf volle Euro **abgerundet** (Richtung null); die Steuer zu Kz 81/86/87/89/93 wird
  wie bei ELSTER aus der gerundeten Bemessungsgrundlage berechnet (Abweichung > 1 € zur gebuchten Steuer als
  Warnung), alle übrigen Steuerbeträge centgenau. Kz 83 = Umsatzsteuer − Vorsteuer (negativ = Überschuss).
- **Zusammenfassende Meldung (ZM):** Summe je USt-IdNr. des Erwerbers und Art **L** (Lieferung), **S** (sonstige
  Leistung) oder **D** (Dreiecksgeschäft), kaufmännisch auf volle Euro gerundet. Partner aus der Buchungszeile,
  sonst aus der Personenkontenzeile derselben Buchung. Schlüssel der Art IGL gelten ohne Zuordnung als „L".
- **OSS-Meldung:** Bemessungsgrundlage und Steuer centgenau je Mitgliedstaat und Steuersatz (nur Schlüssel mit
  hinterlegtem OSS-Land; diese Umsätze fehlen dann in der UStVA). Nur bei aktivierter OSS-Teilnahme, vierteljährlich.
- **Zeiträume und Fristen:** monatlich oder vierteljährlich (Einstellungen), Dauerfristverlängerung (+1 Monat),
  ZM am 25. des Folgemonats, OSS am Monatsende nach dem Quartal; Sa/So verschieben auf Montag. Übersicht mit
  den letzten sechs Zeiträumen je Art und überfälligen Meldungen.
- **Ablauf:** Entwurf (neu berechnen, verwerfen) → **Freigabe durch den Steuerberater** (Name, Datum, Vermerk;
  Werte werden neu berechnet, geprüft und per SHA-256 eingefroren) → **Abgabe** (Exportdateien erzeugt, mit
  SHA-256 archiviert, festgeschrieben). Ändert sich die Fibu nach der Freigabe, ist die Abgabe gesperrt. Zu einer
  abgegebenen Meldung legt **Korrektur** eine berichtigte Meldung an (UStVA mit Kz 10 = 1, vollständige Werte).
- **Prüfung** vor Freigabe/Abgabe: Steuernummer (13-stelliges ELSTER-Format) bzw. eigene USt-IdNr., fehlende oder
  deutsche USt-IdNr. in der ZM, Steuersatz in der OSS-Meldung, Zeitraum noch nicht beendet (Fehler); Nullmeldung,
  ungesperrte Buchungsperioden, Rundungsabweichungen (Warnung).
- **Export als Datei (keine Direktübermittlung in v1):** UStVA als ELSTER-XML „Anmeldungssteuern" (Datenteil zur
  Übermittlung über ERiC bzw. die Steuerberater-Software, Testmerker standardmäßig an) und Kennzahlen-CSV; ZM als
  CSV im BZStOnline-Importformat und XML; OSS als CSV/XML je Mitgliedstaat. Vor der Abgabe als „VORSCHAU_…".
- **GoBD:** Trigger `ustva_meldung_gobd` (abgegebene Meldungen unveränderbar und nicht löschbar; freigegebene nur
  abgeben oder zurücknehmen; Abgabe nur mit dokumentierter Freigabe, Dateien und korrekter SHA-256),
  `ustva_zeile_gobd` (Zeilen ab Freigabe fest) und `ustva_protokoll_unveraenderlich` – alle in `erp_pruefen`.
  Das Protokoll hält Anlage, Berechnung, Freigabe, Rücknahme, Abgabe, Korrektur, Download und Einstellungen fest.
- **Rechte:** lesen = ansehen/Download; anlegen = Meldung anlegen, neu berechnen, Korrektur; freigeben =
  Steuerberater-Freigabe, Rücknahme, Abgabe; aendern = Einstellungen/Zuordnungen; loeschen = Entwurf verwerfen.
  Profile: **Buchhaltung** alle Rechte, **Leitung** lesen/freigeben (Administrator wie immer Vollzugriff); alle
  übrigen Profile ohne Zugriff.
- **REST-API:** `/api/v1/ustva/meldungen/` (POST legt an; Aktionen `neu_berechnen`, `freigabe`,
  `freigabe_zuruecknehmen`, `abgeben`, `korrektur`, `pruefung`, `xml`, `csv`; DELETE nur für Entwürfe),
  `/api/v1/ustva/zeilen/`, `/api/v1/ustva/protokoll/`. Fachfehler → 409.
- Hilfeartikel `hilfe/ustva.md`.
- **Grenzen:** keine Direktübermittlung (kein ERiC), ELSTER-XML nicht gegen das offizielle Schema validiert
  (vor Produktivbetrieb mit dem Steuerberater abstimmen); Feiertage in den Fristen nicht berücksichtigt; keine
  Sondervorauszahlung (Kz 39) und keine Umsatzsteuer-Jahreserklärung.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 39.

### Instandhaltung / Wartungsplanung (P5 / Feature E3)

Neue App `apps/instandhaltung` (Menümodul **Instandhaltung**, Rechte-Modul `instandhaltung`). Wartungsobjekt ist
ein **Arbeitsplatz** (wirkt in der Kapazitätsplanung) und/oder eine **Anlage** aus der Anlagenbuchhaltung.

- **Zähler und Zählerstände:** Betriebsstunden, Stück/Takte oder km je Objekt; Ablesungen manuell, mobil, per API
  oder bei der Auftragserledigung. Ein Zählerstand darf nicht kleiner werden; Ablesungen sind unveränderbar.
- **Wartungspläne:** zeitbasiert (Intervall in Tagen/Wochen/Monaten, Monatsende gekappt), zählerbasiert
  (Zählerintervall ab dem Stand der letzten Ausführung) oder beides – **was zuerst eintritt**. Vorlauf in Tagen bzw.
  Zählereinheiten, Checkliste, Ersatzteile, Dauer und Stillstand je Tag, optional **automatisch einplanen**.
  Je Plan höchstens ein offener Auftrag; „Auftrag jetzt erzeugen" unabhängig von der Fälligkeit.
- **Auftragserzeugung per Job:** Standard-Zeitplan **„Instandhaltung: Wartungsfälligkeiten"** (Job
  `instandhaltung.faelligkeit`, täglich) legt für alle fälligen aktiven Pläne Aufträge an; Planer können die
  Prüfung in der Übersicht sofort starten. Sperre nur auf den Plan (`SELECT … FOR UPDATE OF`), damit parallele
  Läufe keine Doppelaufträge erzeugen.
- **Störmeldungen:** mobile Seite „Störung melden" (große Schaltflächen, auch am Terminal), „Maschine steht" setzt
  Priorität **Stillstand**. Die Instandhaltung übernimmt die Meldung als Störungsauftrag (bei Stillstand sofort
  ganztägige Ausfallzeit für heute) oder lehnt sie mit Begründung ab.
- **Wartungsaufträge:** `WA-JJJJ-nnnnn`, Art planmäßig/Störung/sonstig; Offen → Geplant → In Arbeit → Erledigt
  bzw. Storniert (nur Offen/Geplant, alle Ersatzteile zurückgebucht).
- **Kapazitätswirkung:** Einplanen legt genau **eine** `produktion.Ausfallzeit` (Grund Wartung bzw. Störung) am
  Arbeitsplatz an bzw. ändert sie beim Umplanen; Storno entfernt sie; frühere Erledigung kürzt sie auf den
  Erledigungstag (bzw. entfernt sie, wenn noch nicht begonnen). Die Kapazitätsplanung rechnet damit wie mit jeder
  anderen Ausfallzeit.
- **Ersatzteile:** Entnahme als Lagerabgang, Rückgabe als Zugang (Durchschnittspreis, Beleg = Auftragsnummer,
  Charge bei chargenpflichtigen Artikeln); Rückgabe höchstens bis zur entnommenen Menge.
- **Wartungsnachweis / GoBD:** Beim Erledigen entsteht ein Klartext-Nachweis (Objekt, Plan, Datum, Ausführender,
  Arbeitszeit, Zählerstand, Checkliste, Ersatzteile, Befund) mit **SHA-256**; Download als Textdatei mit
  Prüfsummenkontrolle. Trigger `ih_auftrag_gobd` (erledigte/stornierte Aufträge unveränderbar, Erledigung nur mit
  Nachweis und passender Prüfsumme), `ih_entnahme_unveraenderlich`, `ih_zaehlerstand_unveraenderlich` und
  `ih_protokoll_unveraenderlich` – alle in `erp_pruefen`. Unveränderliches Protokoll aller Aktionen.
- **Rechte – Melden getrennt von Planen:** lesen = ansehen/Nachweis; anlegen = **Melden** (Störung, Zählerstand);
  aendern = **Planen** (Pläne, Zähler, Aufträge, Einplanung, Ersatzteile, Störmeldung übernehmen/ablehnen);
  freigeben = **Erledigen**; loeschen = **Stornieren**. Profile: neues Profil **Instandhaltung** und
  **Fertigungsleitung** alle Rechte; **Produktion** und **Terminal** lesen/melden; **Leitung** lesen/erledigen;
  **Lagerist** und „Nur Lesen" lesen.
- **REST-API:** `/api/v1/instandhaltung/zaehler/`, `zaehlerstaende/`, `plaene/` (Aktion `ausloesen`),
  `stoermeldungen/` (Aktionen `uebernehmen`, `ablehnen`), `auftraege/` (Aktionen `einplanen`, `beginnen`,
  `ersatzteil`, `entnahmen`, `erledigen`, `stornieren`, `nachweis`), `protokoll/`. Fachfehler → 409.
- Hilfeartikel `hilfe/instandhaltung.md` (Querverweis in `hilfe/kapazitaet.md`).
- **Grenzen:** keine Zählerübernahme direkt aus BDE/Maschinensteuerung (nur manuell, mobil oder per API); keine
  Fremdfirmen-Bestellung aus dem Auftrag, keine Auswertung der Instandhaltungskosten je Anlage; Wartungen ohne
  Arbeitsplatz (nur Anlage) wirken nicht in der Kapazitätsplanung.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 40.

### Gefahrgut / Gefahrstoffe – ADR, SDB (P5 / Feature E4)

Neue App `apps/gefahrgut` (Menümodul **Gefahrgut**, Rechte-Modul `gefahrgut`).
- **UN-Stammtabelle** (pflegbar, CSV-Import mit Fehlerzeilen, Demo-Auszug als Grunddaten) und **Gefahrgutdaten am
  Artikel**: UN-Nr. (4-stellig geprüft), offizielle Benennung, Klasse, Nebengefahren, Verpackungsgruppe,
  Tunnelbeschränkungscode, Beförderungskategorie, LQ/EQ-Kennzeichen und -Grenzen, umweltgefährdend.
- **Sicherheitsdatenblätter** im DMS mit Version, Ausgabedatum, Sprache und Gültig-bis/Überprüfungsintervall;
  Versionen per DB-Trigger unveränderbar. Warnung bei veraltetem SDB in der Übersicht, als Hinweis am Lieferschein
  und über den Zeitplan **„Gefahrgut: Sicherheitsdatenblätter prüfen"** (Benachrichtigung/Mail an Pflegeberechtigte).
- **Prüfung je Lieferschein** mit **1000-Punkte-Berechnung** (ADR 1.1.3.6, Faktoren 0/1/2/3/4 → unbegrenzt/50/3/1/0,
  LQ-Mengen getrennt) und **Beförderungspapier** nach ADR 5.4.1 als PDF (WeasyPrint), im DMS mit SHA-256 archiviert,
  GoBD-Trigger, Nummernkreis `BEFOERDERUNGSPAPIER` (GG-…). Der Lieferschein selbst bleibt unverändert.
- **Etiketten** (A2, Kontext `GEFAHRGUT`: Gefahrzettel-/UN-Kennzeichnung, LQ-Kennzeichen), Druck über A1.
- **Paketversand (E1):** Sperre (Standard) bzw. Warnung, wenn Gefahrgut an einen Dienstleister ohne Freigabe geht
  (`ERP_GEFAHRGUT_VERSAND_SPERRE`).
- **Rechte:** lesen getrennt von aendern = **Gefahrgutdaten pflegen**; neues Profil **Gefahrgutbeauftragter**.
- REST-API unter `/api/v1/gefahrgut/` (`un-nummern`, `artikel`, `sdb`, `lieferscheine`, `punkte`, `papiere`,
  `freigaben`, `protokoll`); Hilfeartikel `hilfe/gefahrgut.md`; 35 Tests in `apps/gefahrgut/tests.py`.
- **Rechtlicher Hinweis:** Die Umsetzung orientiert sich am ADR 2025 (Beförderungspapier 5.4.1, Freistellung 1.1.3.6, LQ 3.4, EQ 3.5). Die Software ersetzt keinen Gefahrgutbeauftragten: Stammdaten, Vorlagen und Abläufe sind vor dem Produktivbetrieb durch den Gefahrgutbeauftragten zu prüfen; die UN-Grunddaten sind nur ein Auszug und keine amtliche Tabelle A.
- **Grenzen:** UN-Stamm nur Auszug; Gefahrzettel vereinfacht (Text-Rauten, ZPL ohne Bilder); keine
  Zusammenladeverbote, keine Seefracht/Luftfracht (IMDG/IATA); Mail nur über das Standard-Versandpostfach.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 41.

### Preislisten, Staffeln & Rabattmatrix (P5 / Feature E5)

Neue App `apps/preise` (Menümodul **Preise**, Rechte-Modul `preise`).
- **Preislisten** für einen Kunden, eine Kundengruppe oder alle Kunden mit Gültigkeit (ab/bis einschließlich),
  Priorität und **Mengenstaffeln**; Kennzeichen **Nettopreisliste** (keine Matrix-Rabatte).
- **Rabattmatrix**: Kunde | Kundengruppe | alle × Artikel | Artikelgruppe | alle, optional ab Menge und befristet;
  es gilt genau ein Rabatt (die spezifischste Zelle). **Kunden-/Artikelgruppen** mit Zuordnung.
- **Preisfindung** an einer Stelle (`apps/preise/preisfindung.py`) für Angebot, Auftrag, Belegpositionen und die
  **Preisauskunft**: Kundenpreis Kunde → Preisliste Kunde → Preisliste Kundengruppe → Preisliste alle → allgemeine
  Staffel → Listenpreis (dokumentiert in `hilfe/preise.md`), höchstens 5 Abfragen.
- **Preisherkunft** je Position (`preisherkunft` an Auftrags- und Belegpositionen), sichtbar in Angebot, Auftrag
  und Beleg; manuelle Preise als „Manuell erfasst“, Übernahme Angebot → Auftrag mit Verweis.
- **GoBD:** Preise werden in die Position kopiert – festgeschriebene Belege behalten ihren Preis. Jede Preisänderung
  (auch Kundenpreise) steht mit Vorher/Nachher und Benutzer im **Preisprotokoll** (Trigger
  `preise_protokoll_unveraenderlich`).
- **Rechte:** Preise pflegen (Modul `preise`) getrennt von der Belegerfassung; Kundenpreise jetzt ebenfalls über
  `preise`. Neues Profil **Preisverantwortlicher**; Vertrieb liest.
- REST-API unter `/api/v1/preise/` (`preislisten`, `positionen`, `rabattregeln`, `kundengruppen`, `artikelgruppen`,
  `kundenzuordnungen`, `artikelzuordnungen`, `protokoll`) und `GET /api/v1/preise/auskunft/`; Demodaten `preise_demodaten`;
  38 Tests in `apps/preise/tests.py`.
- **Grenzen:** keine Währungs-/Fremdsprachenpreislisten, keine Aktionszeiträume je Position (nur je Liste), keine
  Rabattkumulation, keine Einkaufspreislisten (nur Verkauf).
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 42.

### Prüfmittel & Qualitätsdokumentation – 8D, Erstmuster (P5 / Feature E6)

Neue App `apps/pruefmittel` (Menümodul **Prüfmittel & QS-Dokumentation**, Rechte-Modul `pruefmittel`).
- **Prüfmittelverwaltung** (`PM-`): Art, Hersteller/Typ/Seriennummer, Messbereich, Standort, Verantwortlicher,
  **Kalibrierintervall** (Monate) und **Warnfrist** (Tage). Ampel ok · bald fällig · überfällig · gesperrt ·
  ausgemustert; Sperren/Entsperren/Ausmustern mit Pflichtgrund.
- **Kalibriernachweise** (`KAL-`): Ergebnis i. O. / i. O. nach Justierung / n. i. O., Dienstleister, Zertifikat,
  Normal, Messwerte; die nächste Fälligkeit wird aus dem Intervall berechnet. „n. i. O.“ sperrt das Prüfmittel,
  entsperrt wird erst nach einer Kalibrierung „i. O.“. PDF-Kalibriernachweis.
- **Fälligkeitswarnung**: Übersicht mit Fälligkeiten der nächsten 60 Tage; täglicher Hintergrundauftrag
  `pruefmittel.faelligkeit` („Prüfmittel: Kalibrierfälligkeiten“) sperrt überfällige Prüfmittel und meldet bald
  fällige (Ereignisse `pruefmittel.faellig`/`pruefmittel.gesperrt`).
- **8D-Report** (`8D-`): Workflow D1/D2 → D3 → D4 → D5/D6 → D7 → D8 → Abgeschlossen mit Pflichtfeldern je Stufe,
  Zurückstufen und Storno mit Grund; Anlage aus einer **Lieferantenreklamation** (Abweichung) oder einer
  **Kundenreklamation** (RMA) mit Vorbelegung, verknüpfte Reports erscheinen dort. PDF-Bericht.
- **Erstmusterprüfbericht** (`EMPB-`, VDA-/PPAP-orientiert): Lieferanten- oder Kundenbemusterung, Anlass,
  Zeichnung/Index, Merkmale messend (Soll/Toleranz, automatische Bewertung) oder attributiv, Prüfmittel je Merkmal
  (gesperrte/überfällige Prüfmittel werden abgewiesen), Entscheidung freigegeben/bedingt/abgelehnt. PDF-Bericht.
- **GoBD:** Kalibriernachweise sind ab Erfassung unveränderbar, 8D-Reports und EMPB ab Abschluss/Storno
  (Nachweistext mit SHA-256-Prüfsumme; Trigger `pm_kalibrierung_unveraenderlich`, `pm_achtd_gobd`,
  `pm_empb_gobd`, `pm_merkmal_gobd`, `pm_protokoll_unveraenderlich`); alle Aktionen im **QS-Protokoll**.
- **Rechte:** Modul `pruefmittel` (lesen; anlegen = Prüfmittel/Berichte anlegen und kalibrieren; ändern = bearbeiten
  und 8D-Stufen; freigeben = sperren/entsperren und Berichte abschließen; löschen = ausmustern/stornieren). Neues Profil
  **Qualitätsbeauftragter**; Produktion, Fertigungsleitung und Lager lesen bzw. erfassen, Leitung liest und gibt frei.
- REST-API unter `/api/v1/pruefmittel/` (`pruefmittel` inkl. `kalibrieren`/`sperren`/`entsperren`/`ausmustern`/
  `faelligkeit`, `kalibrierungen` inkl. `pdf`, `8d` inkl. `weiter`/`zurueck`/`abschliessen`/`stornieren`/`pdf`,
  `erstmuster` inkl. `merkmal`/`abschliessen`/`stornieren`/`pdf`, `merkmale`, `protokoll`) und
  `GET /api/v1/pruefmittel/kennzahlen/`; Demodaten `pruefmittel_demodaten`; 22 Tests in `apps/pruefmittel/tests.py`.
- **Grenzen:** keine Messsystemanalyse (MSA/GR&R), keine Prüfmittel-Ausleihe, kein PPAP-Vorlagestufen-Paket,
  keine Anhänge direkt am Bericht (Dokumente über das DMS), 8D ohne Teamkalender/Aufgabenverfolgung.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 43.

### Stücklistenrevisionen & Änderungswesen – ECO (P5 / Feature E7)

Neue App `apps/aenderungswesen` (Menümodul **Änderungswesen**, Rechte-Modul `aenderungswesen`).
- **Revisionen** für Stücklisten und Arbeitspläne: Revisionsstatus Frei (Altbestand) · Entwurf · Freigegeben ·
  Verworfen, Gültigkeit **ab Datum** und/oder **ab Charge** des Erzeugnisses, Freigabezeitpunkt.
- **Änderungsantrag** (`ECO-JJJJ-nnnn`): Titel, Erzeugnis, Grund, Priorität, Beschreibung, Referenz, Gültigkeit;
  der Antrag legt Revisionsentwürfe als Kopie der gültigen Revision an, in denen Positionen und Arbeitsgänge
  bearbeitet werden. Workflow Entwurf → Beantragt → Freigegeben/Abgelehnt (Zurückweisen in den Entwurf, Zurückziehen);
  ein offener Antrag je Erzeugnis.
- **Vier-Augen-Prinzip**: Freigeben darf nicht, wer beantragt hat (abschaltbar mit `ERP_ECO_VIER_AUGEN=0`).
- **Fertigungsaufträge** verwenden die zum Starttermin bzw. zur FA-Charge (neues Feld `charge`) gültige Revision.
  Laufende und freigegebene FA bleiben unverändert; FA-Entwürfe können bei der Freigabe optional umgestellt werden.
- **Revisionsvergleich** zweier Stücklisten- oder Arbeitsplanrevisionen (neu/entfallen/geändert/gleich), auch im
  Antrag und im **PDF** des Änderungsantrags (mit Freigabenachweis und Protokoll).
- **GoBD:** freigegebene Revisionen samt Positionen/Arbeitsgängen und entschiedene Anträge sind per Trigger
  unveränderbar (`eco_stueckliste_gobd`, `eco_arbeitsplan_gobd`, `eco_stklpos_gobd`, `eco_arbeitsgang_gobd`,
  `eco_antrag_gobd`); Freigabe mit Nachweistext und SHA-256-Prüfsumme; lückenloses **Änderungsprotokoll**
  (`eco_protokoll_unveraenderlich`).
- **Rechte:** Modul `aenderungswesen` (lesen; anlegen = Antrag anlegen und beantragen; ändern = Revisionsentwürfe
  bearbeiten; freigeben = freigeben/ablehnen/zurückweisen). Neues Profil **Arbeitsvorbereitung** (beantragen);
  Fertigungsleitung und Leitung geben frei, Produktion und QS beantragen.
- REST-API unter `/api/v1/aenderungswesen/` (`antraege` inkl. `position`/`position-entfernen`/`arbeitsgang`/
  `arbeitsgang-entfernen`/`revision-ergaenzen`/`revision-entfernen`/`beantragen`/`zurueckweisen`/`freigeben`/
  `ablehnen`/`zurueckziehen`/`vergleich`/`pdf`, `protokoll`, `revisionen?artikel=&stichtag=&charge=`, `vergleich`,
  `kennzahlen`); Demodaten `aenderungswesen_demodaten`; 28 Tests in `apps/aenderungswesen/tests.py`.
- **Grenzen:** Gültig-ab-Datum in der Vergangenheit gilt ab Freigabetag; ein offener Antrag je Erzeugnis;
  Chargenvergleich mit natürlicher Sortierung; FA ohne Charge nutzen keine Revision mit Ab-Charge; keine
  Mehrstufen-Änderung über Baugruppen hinweg.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 44.

### Kunden-/Lieferantenportal (P5 / Feature E8)

Neue App `apps/portale`: ein vom internen ERP **getrenntes Portal unter `/portal/`** für Kunden und Lieferanten
sowie die interne **Portalverwaltung** unter `/portale/` (Menümodul **Portalverwaltung**, Rechte-Modul `portale`).
- **Eigene Portalbenutzer** (`PortalBenutzer`, keine Django-Benutzer, keine Gruppen/Rechte des ERP): Anmeldung mit
  E-Mail und Passwort (Django-Passwort-Hash, Passwortrichtlinie), Verknüpfung mit genau einem Geschäftspartner,
  Portalrollen **Kunde**, **Kunde mit Buchhaltung** (zusätzlich offene Posten) und **Lieferant**. Einladung und
  Passwort-Reset per Einmal-Link (nur SHA-256 des Tokens gespeichert, befristet), Sperren/Entsperren/Deaktivieren.
- **Eigene Sitzung:** eigenes Cookie (`pyron_portal`, nur Pfad `/portal/`, HttpOnly), Leerlauf-Timeout (30 min) und
  Höchstdauer (8 h); Sperren, Deaktivieren oder Passwortwechsel beenden alle Sitzungen (Sitzungsversion). Interne
  Anmeldungen gelten im Portal nicht, Portal-Sitzungen nicht im ERP.
- **Rate-Limit/Lockout:** nach 5 Fehlversuchen wird das Konto 15 min gesperrt, nach 20 Fehlversuchen je IP-Adresse
  in 15 min wird die Adresse blockiert; unbekannte E-Mails werden gleich behandelt (keine Kontenermittlung).
- **Kundenportal:** eigene Angebote, Auftragsbestätigungen, Lieferscheine, Rechnungen und Gutschriften (nur
  festgeschriebene/stornierte Belege) mit Download des **archivierten PDFs** (Prüfsummenkontrolle, keine
  Neuerzeugung), Aufträge mit Status sowie bestellter/gelieferter/offener Menge je Position, offene Posten (nur Rolle Kunde mit Buchhaltung).
- **Lieferantenportal:** eigene Bestellungen (bestellt/teilgeliefert/geliefert/storniert) und
  **Lieferantenbestätigungen** (`LB-JJJJ-nnnn`): Bestätigung, Terminmeldung (Gesamt- oder Positionstermine) oder
  Ablehnung. Die Bestellung bleibt unverändert; der Einkauf übernimmt die Termine intern (Bestellpositionen,
  Lieferanten-Auftragsnummer als Referenz) oder verwirft die Rückmeldung.
- **Datensatztrennung:** alle Abfragen laufen über den Partner des angemeldeten Portalbenutzers; fremde Belege,
  Aufträge und Bestellungen sowie Seiten einer anderen Portalrolle liefern **404** (protokolliert als „Zugriff
  verweigert“); interne Seiten leiten Portalbesucher zur internen Anmeldung um, Portalseiten interne Benutzer zur
  Portalanmeldung.
- **GoBD:** Zugriffsprotokoll (Anmeldung, Fehlversuch, Sperre, Ansicht, Download, Bestätigung, Verwaltung)
  append-only per Trigger `portal_protokoll_unveraenderlich`; Lieferantenbestätigungen inhaltlich unveränderbar und
  nach Entscheidung eingefroren (`portal_lb_gobd`); Portalbenutzer nicht löschbar (`portal_benutzer_kein_loeschen`).
- **Rechte:** Modul `portale` (lesen; anlegen = Portalbenutzer anlegen; ändern = bearbeiten, einladen, sperren,
  entsperren; löschen = deaktivieren; freigeben = Lieferantenbestätigungen übernehmen/verwerfen). Neues Profil **Portalverwaltung**;
  Einkauf (inkl. Übernahme), Vertrieb, Buchhaltung und Leitung erhalten passende Rechte.
- REST-API unter `/api/v1/portale/` (nur interne Verwaltung): `benutzer` (inkl. `einladen`/`sperren`/`entsperren`/
  `deaktivieren`, kein Löschen), `bestaetigungen` (inkl. `uebernehmen`/`verwerfen`), `protokoll`, `kennzahlen`;
  Demodaten `portale_demodaten`; 45 Tests in `apps/portale/tests.py`.
- **Grenzen:** keine Zwei-Faktor-Anmeldung, keine Selbstregistrierung, ein Partner je Portalbenutzer, keine
  Portal-REST-API für Kunden/Lieferanten, kein Upload von Dokumenten durch Lieferanten, Rate-Limit über die
  Datenbank (kein Redis). Betrieb über eigene Subdomain per Reverse-Proxy möglich (INSTALLATION, Abschnitt 45).
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 45.

### Vertragsverwaltung mit Fristen (P5 / Feature E9)

Neue App `apps/vertraege` unter `/vertraege/` (Menümodul **Verträge**, Rechte-Modul `vertraege`).
- **Verträge** (`V-JJJJ-nnnn`, Nummernkreis `VERTRAG`): Kunden-, Lieferanten- und sonstige Verträge mit Vertragsart,
  Partner (Geschäftspartner oder Freitext), Beginn/Ende bzw. Erstlaufzeit, Mindestlaufzeit, Kündigungsfrist (Tage,
  Wochen, Monate) zum Laufzeit-, Monats-, Quartals-, Halbjahres- oder Jahresende, Verlängerungsautomatik, Betrag mit
  Zahlungsrhythmus (Jahreswert), Verantwortlichem, Wiedervorlage und Status Entwurf → Aktiv → Gekündigt → Beendet
  (bzw. Storniert aus dem Entwurf).
- **Fristen:** letzter Kündigungstag (Monatsende-Logik: 30.06. − 3 Monate = 31.03.), Verlängerung, Vertragsende,
  Ende der Mindestlaufzeit, Wiedervorlagen und manuelle Fristen mit Erinnerungsdatum; **Fristenkalender** (3 Monate,
  überfällig, „fällig“) und Dashboard-Hinweise.
- **Job** `vertraege.fristen` (Zeitplan „Verträge: Fristenüberwachung“, täglich): verlängert Verträge automatisch,
  beendet abgelaufene/gekündigte und erinnert den Verantwortlichen genau einmal je Frist (Ereignis
  `vertraege.frist_faellig`, E-Mail über das Versandpostfach, abschaltbar mit `ERP_VERTRAEGE_MAIL=0`).
- **Freigabe** mit SHA-256-Nachweis, optional über den Workflow-Prozess `vertraege.freigabe` (z. B. ab Jahreswert).
- **DMS:** Vertragsurkunde, Nachträge und Korrespondenz hochladen (Dokumentart Vertrag, versioniert mit SHA-256) oder
  vorhandene Dokumente verknüpfen; Vertragsblatt als PDF.
- **GoBD:** jede Änderung schreibt eine unveränderliche Version (vollständiger Stand, Hashkette, Trigger
  `vt_version_gobd`); Verträge nicht löschbar, beendete/stornierte unveränderbar (`vt_vertrag_gobd`); Protokoll
  append-only (`vt_protokoll_unveraenderlich`).
- **Rechte:** Modul `vertraege` (lesen; anlegen; ändern = bearbeiten, kündigen, verlängern, beenden, Fristen;
  freigeben; löschen = Entwurf stornieren). **Vertrauliche Verträge** sehen nur Verantwortlicher, Ersteller,
  Mitglieder der berechtigten Gruppen und Superuser (Listen, Kalender, Kennzahlen, PDF, API). Neues Profil
  **Vertragsverwaltung**; Leitung (lesen, freigeben), Einkauf/Vertrieb (lesen, anlegen, ändern), Buchhaltung und
  Nur Lesen (lesen).
- REST-API unter `/api/v1/vertraege/`: `vertraege` (inkl. `freigeben`/`kuendigen`/`verlaengern`/`beenden`/
  `stornieren`/`fristen`/`versionen`/`dokumente`/`pdf`), `fristen` (inkl. `erledigen`, `?faellig=true`), `arten`,
  `protokoll`, `kennzahlen`; Demodaten `vertraege_demodaten`; 28 Tests in `apps/vertraege/tests.py`.
- **Grenzen:** Kennzahlen-Jahreswerte nur für EUR (keine Währungsumrechnung); bei unbefristeten Verträgen wird der
  nächste Kündigungstermin nur angezeigt, überwacht wird das Ende der Mindestlaufzeit; kein iCal-Export; keine
  Vertragsvorlagen/Textbausteine; Upload max. 50 MB; verknüpfte DMS-Dokumente folgen den DMS-Rechten.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 46.

### Zwei-Faktor-Anmeldung & Passwortrichtlinie (P5 / Feature E10)

Erweiterung des Moduls Core (keine neue App; Rechte-Modul `verwaltung`). Hilfeartikel: `hilfe/sicherheit.md`.
- **Zwei-Faktor-Anmeldung (TOTP, RFC 6238)** mit Authenticator-App: Einrichtung unter **Mein Konto → Sicherheit**
  (Klick auf den Benutzernamen) per QR-Code (`segno`, SVG inline) oder Einrichtungsschlüssel, Bestätigung mit
  erstem Code; mehrere Geräte je Benutzer, Entfernen nur mit Passwort. Codes gelten ±30 Sekunden und **nur einmal**
  (Replay-Schutz über den letzten Zeitschritt). Login-Zwischenschritt `/anmelden/zweiter-faktor/` (10 Minuten gültig,
  Fehlversuche zählen zur Sperre).
- **Wiederherstellungscodes:** 10 Codes `xxxx-xxxx`, nur einmal angezeigt, gespeichert als SHA-256 mit Salz,
  einmalig einlösbar; neu erzeugen macht alte ungültig.
- **Pflicht je Profil:** Standard Superuser + Profile Administrator, Buchhaltung, Leitung (`ERP_2FA_SUPERUSER`,
  `ERP_2FA_GRUPPEN`), änderbar unter **Verwaltung → Sicherheit & 2FA → Richtlinie**. Übergangsfrist ab der ersten
  Anmeldung (Standard 14 Tage, `ERP_2FA_FRIST_TAGE`), danach nur noch die Einrichtungsseite erreichbar.
- **Admin-Reset:** Zwei-Faktor zurücksetzen (alle Geräte und Codes), Sperre aufheben, Passwortwechsel erzwingen –
  nur mit Recht **Verwaltung – ändern**, jeweils mit Grund im Sicherheitsprotokoll.
- **Passwortrichtlinie** (Django-Password-Validators, Werte aus der Richtlinie, Startwerte aus `.env`): Mindestlänge
  **12** (`ERP_PASSWORT_MIN_LAENGE`), **3 von 4** Zeichenklassen (`ERP_PASSWORT_ZEICHENKLASSEN`), keine
  Wiederverwendung der letzten **5** (`ERP_PASSWORT_HISTORIE`), maximales Alter **0 = kein Ablauf**
  (`ERP_PASSWORT_MAX_ALTER_TAGE`, z. B. 90 → Zwangswechsel), dazu Ähnlichkeits- und Common-Password-Prüfung.
  **Sperre** nach **5** Fehlversuchen für **15 Minuten** (`ERP_ANMELDUNG_SPERRE_VERSUCHE`/`_MINUTEN`); das
  Sperr-Backend steht vor dem LDAP-Backend, gesperrte Konten erreichen das Verzeichnis nicht.
- **Sicherheitsprotokoll** (`core_sicherheitsprotokoll`): Anmeldung, Abmeldung, Fehlversuch, Sperre, 2FA-Ereignisse,
  Passwortänderungen, Token-Abrufe, abgelehnte API-Anmeldungen, Richtlinienänderungen – mit IP, Browser und
  ausführender Person; append-only per Trigger `core_sicherheitsprotokoll_unveraenderlich`, SHA-256-Hashkette,
  geprüft von `erp_pruefen`. Passwörter, Codes und Geheimnisse werden nie protokolliert (auch nicht im Audit-Log).
- **Verschlüsselung:** TOTP-Geheimnisse mit Fernet (AES-128-CBC + HMAC), Schlüssel per HKDF aus `ERP_2FA_SCHLUESSEL`
  bzw. – wenn leer – aus `SECRET_KEY` abgeleitet; mehrere Schlüssel kommagetrennt für den Schlüsselwechsel.
- **LDAP:** 2FA gilt genauso; Passwortlänge/-historie/-ablauf regelt das Verzeichnis. **API:** Token-Auth bleibt,
  `POST /api/v1/token/` verlangt bei aktiver 2FA das Feld `code`; Basic-Auth wird bei aktiver 2FA bzw. nach
  Fristablauf abgelehnt.
- REST-API unter `/api/v1/sicherheit/`: `benutzer` (Status, Filter `zwei_faktor`, `gesperrt`, `aktiv`; Aktionen
  `zuruecksetzen`, `entsperren`, `passwort-erzwingen`), `protokoll` (Filter `ereignis`, `benutzer`, `benutzername`,
  `datum_von`/`_bis`), `richtlinie` (GET/PATCH), `mein-status`; 38 Tests in `apps/core/tests_sicherheit.py`.
- **Grenzen:** nur TOTP (keine SMS/E-Mail-Codes, kein WebAuthn/FIDO2, kein „Gerät merken"); Portal-Login
  (`apps/portale`) ohne 2FA; Sitzungen ohne Anmeldemaske (`force_login`, künftige SSO-Erweiterungen) werden nicht
  geprüft; Passwortregeln für LDAP-Konten nur im Verzeichnis; Wechsel des `SECRET_KEY` ohne `ERP_2FA_SCHLUESSEL`
  macht eingerichtete Geräte unbrauchbar (Benutzer müssen per Reset neu einrichten).
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 47.
### Kalkulation: BAB, Zuschlagssätze, Vor-/Angebotskalkulation (P5 / Feature D1)

Neue App `apps/kalkulation` (eigenes Menümodul **Kalkulation**, Rechte-Modul `kalkulation`).

- **Grundlagen:** Kostenstellen (Vorkostenstellen und Hauptkostenstellen der Bereiche Material, Fertigung,
  Verwaltung, Vertrieb; Reihenfolge für die Stufenleiter), Kostenarten mit Fibu-Kontenbereich (Gemeinkosten,
  Einzelkosten Material bzw. Lohn), Verteilungsschlüssel (Gewichte) und Leistungsbeziehungen der Vorkostenstellen.
- **BAB je Monat:** Primärkosten = Saldo der Fibu-Konten mit Belegdatum im Monat (Periodenabgrenzung) plus zusätzlich
  erfasste Kosten; centgenaue Verteilung nach Schlüssel; Umlage nach **Stufenleiterverfahren** oder
  **Gleichungsverfahren** (simultan, exakt mit Brüchen gelöst); Zuschlagssätze MGK (auf Materialeinzelkosten), FGK (auf
  Fertigungslöhne), VwGK/VtGK (auf Herstellkosten des Umsatzes inkl. Bestandsveränderung). Matrixansicht Kostenarten ×
  Kostenstellen, Umlagen mit Verrechnungssätzen, Hinweise. Abschluss sperrt die Periode (SHA-256), danach Übernahme
  der Sätze ab Folgemonat.
- **Sätze mit Gültigkeitszeitraum:** Zuschlagssätze und Stundensätze je Arbeitsplatz (Maschinen-/Platzkostensatz,
  optional Lohnsatz). Ein neuer Satz beendet den unbefristeten Vorgänger; Überschneidungen werden abgewiesen.
- **Kalkulation:** Vorkalkulation Artikel (Stückliste erste Ebene, aktiver Arbeitsplan; Handelsware mit EK) und
  Fertigungsauftrag, Angebotskalkulation mit Gewinnaufschlag, Skonto und Rabatt (im Hundert). Schema MEK → MK → FK
  (inkl. Maschinenstunden und SEK) → HK → SK → BVP → ZVP → LVP, gesamt und je Stück. Nummernkreis `KALK`.
- **Soll/Ist** mit der Nachkalkulation des Fertigungsauftrags (Ist-Material, Ist-Zeiten aus BDE/Akkord, Soll auf
  Gutmenge bzw. Auftragsmenge skaliert, Gemeinkosten zu den Sätzen der Vorkalkulation).
- **GoBD:** festgeschriebene Kalkulationen enthalten alle verwendeten Sätze als Momentaufnahme (keine Rückwirkung);
  verwendete Sätze sind unveränderbar. Trigger `kalkulation_bab_gobd`, `kalkulation_babzeile_gobd`,
  `kalkulation_kalkulation_gobd` (in `erp_pruefen`, jetzt 41 Pflicht-Trigger).
- **Rechte:** lesen = ansehen; anlegen = Kalkulation/BAB-Entwurf; aendern = **Sätze und Grundlagen pflegen**;
  freigeben = BAB abschließen, Sätze übernehmen, festschreiben; loeschen = Entwürfe. Profile: Buchhaltung alles,
  Leitung lesen + freigeben, Vertrieb lesen + anlegen, Einkauf/Produktion lesen.
- **REST-API:** `/api/v1/kalkulation/` mit `kostenstellen`, `kostenarten`, `schluessel`, `leistungen`, `bab`
  (Aktionen `berechnen`, `abschliessen`, `saetze-uebernehmen`), `zuschlagssaetze` und `stundensaetze` (Filter
  `gueltig_am`), `kalkulationen` (Aktionen `berechnen`, `festschreiben`, `kopieren`, `soll-ist`). Fachfehler → 409.
- Hilfeartikel `hilfe/kalkulation.md`.
- **Grenzen:** Kostenstellenstruktur, Schlüssel und Verfahren mit Steuerberater/Controlling abstimmen; Stückliste nur
  erste Ebene (Halbzeuge zum Bestandspreis); Ist-Platzkosten im Soll/Ist mit dem Platzkostensatz aus dem
  Arbeitsplatz-Stamm (wie die Nachkalkulation der Fertigung); keine Plankostenrechnung, keine Deckungsbeitragsrechnung.
- Server-Schritte: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 37.

### Demo-Zugänge (nur nach `erp_demodaten`)

| Benutzer      | Passwort     | Gruppe (Profil)                           |
|---------------|--------------|-------------------------------------------|
| `admin`       | `Admin!2026` | Superuser + Administrator                 |
| `einkauf`     | `Demo!2026`  | Sachbearbeiter Einkauf                    |
| `vertrieb`    | `Demo!2026`  | Vertrieb                                  |
| `produktion`  | `Demo!2026`  | Produktion                                |
| `meister`     | `Demo!2026`  | Fertigungsleitung (inkl. Akkord, Stempelkorrektur) |
| `terminal`    | `Demo!2026`  | Nur Stempel-Terminal (Kiosk)              |
| `lager`       | `Demo!2026`  | Lagerist                                  |
| `buchhaltung` | `Demo!2026`  | Buchhaltung (darf freigeben/festschreiben)|
| `leitung`     | `Demo!2026`  | Leitung (liest alles, Freigaben, Reporting)|
| `gast`        | `Demo!2026`  | Nur Lesen                                 |
| `betriebsrat` | `Demo!2026`  | Betriebsrat (nur anonymisierte Zeitauswertung) |

Hinweis (P5 E10): Die Demo-Passwörter sind kürzer als die Passwortrichtlinie (12 Zeichen) – sie gelten weiter, beim
nächsten Passwortwechsel greift die Richtlinie. Für `admin`, `buchhaltung` und `leitung` ist die Zwei-Faktor-Anmeldung
Pflicht; die Übergangsfrist (14 Tage) beginnt mit der ersten Anmeldung.

Portal-Zugänge unter `/portal/` (nur nach `portale_demodaten`, Passwort `Portal!Demo2026`):
`einkauf@mueller.example` (Kunde mit Buchhaltung, Müller Maschinenbau), `service@weber.example` (Kunde, Autoteile
Weber), `vertrieb@schmidt.example` (Lieferant, Stahlhandel Schmidt); `verkauf@becker.example` ist nur eingeladen.

**Passwörter vor jedem echten Einsatz ändern** (Verwaltung → Benutzer oder Django-Admin).

### Tests

```bash
python3 manage.py test apps
```

Der DB-Benutzer braucht dafür das Recht `CREATEDB` (Test-Datenbank). Die Tests decken Rechte, Rechte-Matrix,
Nummernkreise (inkl. Rollback und parallele Vergabe), Audit-Log, Events, Beleg-Workflow, GoBD-Sperre im Code
und per DB-Trigger, Storno, PDF-Erzeugung, Weboberfläche, REST-API und Stücklistenauflösung ab.
Phase 2 ergänzt Tests für Bestandsbuchung und gleitenden Durchschnittspreis, unveränderliches Lagerjournal
(Code + Trigger), Inventur, Melde-/Mindestbestand, Bestellfreigabe/Nummernkreis, Storno, Bestellerfassung über
die Weboberfläche, Bestellvorschlag, Bestell- und WE-PDF, Teil-/Rest-/Überlieferung mit Bestellstatus,
Preisdifferenzen, Chargenpflicht, QS-Sperre/-Freigabe und Reklamation mit Rücksendung sowie Rechte in Web und API
Phase 3 ergänzt 18 Tests für Bedarfsermittlung, Fehlteile und Unteraufträge, Freigabe/Storno, Stempellogik
(keine Überlappung, Unterbrechung, Gehen beendet laufende Stempelung, DB-Constraint), Terminal-Buchung,
Korrektur mit Audit-Log, Akkordberechnung (Leistungsgrad, Verdienst, Mindestlohngarantie, Zeitlohn, CSV),
chargengenaue Materialentnahme, Fertigmeldung zu Herstellkosten inkl. Teilmeldung und Nachkalkulation, Events,
Seiten/PDF, Web-Ablauf, Rechte und REST-API (Stand nach Phase 3: 66 Tests).
Phase 4 ergänzt 20 Tests für die Finanzbuchhaltung (gesamt 86). Phase 5 ergänzt 21 Tests für Vertrieb und
Versand (Kernfluss Angebot → Auftrag → Lieferschein → Rechnung mit Lagerabgang, Fibu-Buchung und OP,
Teillieferung, Gutschrift, ZUGFeRD-/XRechnung-XML inkl. XSD und Summen, PDF/A-3-Einbettung, Shop-API mit Token
und Idempotenz, EDIFACT-Parser/-Generator, Tourenbildung, Kapazitätsprüfung, LVS-Export/-Rückmeldung, Rechte).
Das Dokumentenmanagement ergänzt Tests für Ablage, SHA-256/GoBD-Trigger, Volltextsuche, Versionierung, Rechte,
Textlayer-/OCR-Erkennung (Tesseract, PDF/A), ZUGFeRD/XRechnung, Hotfolder, Trennblätter, Belegerkennung inkl.
Konfidenzen/Plausibilität/Dubletten, Lernregeln, Prüfmaske und Verbuchung (synthetische Testrechnungen aus
`apps/dms/testdaten.py`; OCR-Tests werden ohne Tesseract übersprungen).
Die E-Mail-Funktion ergänzt Tests für Verschlüsselung der Zugangsdaten, SMTP/IMAP- und Graph-Provider (OAuth2,
Token-Erneuerung, große Anhänge per Upload-Session), Verbindungstest, Vorlagen/Platzhalter, ZUGFeRD-Anhang,
unveränderbares Versandprotokoll (DB-Trigger), Wiederholversuch, Mahnlauf-Sammelversand, Rechte sowie den
Belegempfang aus IMAP- und Microsoft-365-Postfächern ins DMS – SMTP, IMAP und Graph sind dabei gemockt.
Benutzergruppen & Berechtigungsprofile ergänzen Tests für Vererbung/Addition von Gruppen- und Direktrechten, Modulausschluss in Menü und Views, idempotente Standardprofile, die Verwaltungsoberfläche und die verlustfreie Datenmigration (`apps/core/tests_rollen.py`).
Die Datenbank-Performance (P0 / Punkt 17) ergänzt Tests für den Lastdaten-Generator, Query-Budgets (konstante
Query-Anzahl bei wachsender Datenmenge, ≤ 15 je Liste), Seitengröße 50, die Indizes sowie das Caching
(Rechteänderung sofort wirksam, Kennzahlen gecacht, GoBD-Ansichten ohne Cache) in `apps/core/tests_performance.py`.
Die LDAP-Anbindung (P0 / Punkt 4) ergänzt Tests mit simuliertem Verzeichnis (kein echter LDAP-Server) für
Gruppenmapping, Rollensync in beiden Modi, Attributübernahme, lokalen Fallback und LDAP-Ausfall, gesperrte
Konten, ausgeschaltetes LDAP, Oberfläche/Rechte, Abfragebudget und die Commands (`apps/core/tests_ldap.py`).
Das Dashboard (P0 / Punkt 14) ergänzt Tests für die Rechteprüfung der Widgets, Rollen-Standard gegenüber persönlichem
Layout, Zurücksetzen, Anordnen, Query-Budget, Cache/Signal, Nachladen, Fehlerisolation und lokales Chart.js
(`apps/core/tests_dashboard.py`).
Hilfe & Einführung (P0 / Punkt 16) ergänzen Tests für Markdown-Sicherheit, gültige Artikel und Links,
Seitenzuordnung, Suche, Rechtefilter, Feldhilfen, Einführung je Profil, Fortschritt, Überspringen/Neustart,
Admin-Reset, Command und Query-Budget (`apps/core/tests_hilfe.py`). Feature 19 ergänzt 17 Tests zu Seiten, Filtern,
Sortierung und OpenAPI der REST-API (`apps/core/tests_api_standard.py`). Der Lieferantenkatalog (Feature 6) ergänzt
25 Tests zu Staffelpreis, Gültigkeit, Import inkl. Fehlerfällen, Übernahme in die Bestellmaske, API und Rechten
(`apps/einkauf/tests_katalog.py`). Die Marktplatz-Anbindung (Feature 1) ergänzt 50 Tests mit gemockten
HTTP-Antworten zu allen Adaptern, Bestellimport/Idempotenz, Zuordnung, Klärfällen, Bestandsabgleich,
Versandmeldung, Fehlern/Backoff, Webhook-Signatur, Rechten, API und Oberfläche (`apps/shopapi/tests.py`).
Die Mobile-Optimierung (Feature 15) ergänzt 23 Tests zu mobilem Layout, Leiste nach Rechten, Scan-Sprung der Suche,
Freigaben-Übersicht, kritischen Seiten und PWA-Basis (`apps/core/tests_mobil.py`).
Die Chargen- und Seriennummernverfolgung (Feature 7) ergänzt 10 Tests zu Artikelkennzeichen und Migration,
Seriennummernregeln, Sperre mit unveränderlichem Protokoll, FEFO mit Mindestrestlaufzeit, Erfassung im Wareneingang
und in der Fertigmeldung, Rückverfolgung über die Fertigung, Rückrufliste (CSV/PDF), Seiten/Rechten/Scan, Bericht
und API (`apps/lager/tests_chargen.py`).
Die Kapazitäts- & Ressourcenplanung (Feature 8) ergänzt 31 Tests zu Feiertagen je Bundesland, Kalender (Feiertag,
Sonderschicht, Ausfall, Anzahl/Effizienz), Terminierung vorwärts/rückwärts gegen begrenzte und unbegrenzte
Kapazität inkl. Ausweich und Horizont, Neuplanung, Umplanung mit Fixierung und unveränderlichem Protokoll,
Auslastung, Plan/Ist, Seiten, Rechten, Query-Budget, REST-API, Job, Widget, Bericht und Befehl
(`apps/produktion/tests_kapazitaet.py`).
Forecasting & Bestellvorschläge (Feature 12) ergänzen 40 Tests zu den Prognoseverfahren (gleitender Durchschnitt,
exponentielle Glättung, Saison, MAPE, automatische Wahl), Verbrauchshistorie, Dispositionsrechnung (Reservierungen,
FA- und Stücklistenbedarf, offene Bestellungen, Losgröße/Mindestmenge, kritisch), Prognoselauf und Sperren,
Übernahme in Bestellentwürfe je Lieferant ohne Nummer, Ändern/Verwerfen mit Protokoll, Rechten, Seiten, REST-API,
Query-Budget, Job, Widget und Befehl (`apps/einkauf/tests_forecasting.py`).
Lieferantenqualität (Feature 9) ergänzt 31 Tests zu Kennzahlen, Punkten, Klassen und ppm, Abzug mit Deckel,
einstellbaren Gewichten/Toleranzen, Verlauf, Festschreiben (Snapshot, einmalig, Klasse C → bedingt + verschärft),
GoBD-Triggern, 8D-Ablauf mit Pflichtfeldern, Schreibschutz, Wiedereröffnen/Stornieren, automatischer Abweichung
bei QS-Sperre, verschärfter Prüfung, Bestellsperre (Anfragen erlaubt), Rechten, Seiten, PDF, Freigaben, Suche,
Widget, Berichten, REST-API und Query-Budget (`apps/qualitaet/tests.py`).
Anlagen & Investitionsplanung (P3 / Feature 2) ergänzt 41 Tests zur AfA-Berechnung (linear pro rata, degressiv mit
Höchstsätzen und Wechsel, GWG, Sammelposten, Übernahme), Standardklassen, Aktivierung aus der Eingangsrechnung,
AfA-Lauf mit Nachholung, Gruppierung je Kontenpaar und Storno, Abgang und Abgangsstorno, Feldsperre, GoBD-Triggern,
Investitionsablauf mit Vier-Augen-Prinzip, Budget/Plan-AfA, Anlagenspiegel, Rechten, Seiten, Suche, Freigaben,
Widget, Berichten, REST-API und Query-Budget (`apps/anlagen/tests.py`).
Projektplanung (P3 / Feature 3) ergänzt 27 Tests zu Anlage und Status-Workflow, Budgetänderung nach Start,
Abschluss mit Festschreibung, Phasen mit Vorgängern und Zyklenprüfung, Meilensteinen, Verschieben, Kostenquellen
(Bestellung mit Ist/Obligo, Eingangsrechnung, Fertigungsauftrag direkt und über den Kundenauftrag, Buchungen mit
Storno), Ampeln, GoBD-Triggern, Gantt-Berechnung, Seiten und Rechten, REST-API, Widget, Bericht, Suche,
Demodaten und Query-Budget (`apps/projekte/tests.py`).
Workflows / Freigabeketten (P3 / Feature 10) ergänzen 30 Tests zu Kettenauswahl (Betrag, Kostenstelle),
Stufen-Schwellen, Genehmigerarten, Vertretung, Vier-Augen-Prinzip, Ablehnung, Abbruch, automatischer Ausführung,
Freigabesperre in Einkauf/Fibu/DMS/Anlagen, Eskalation nach Frist, unveränderlichem Protokoll, Seiten und Rechten,
REST-API, E-Mail-Benachrichtigung und Query-Budget (`apps/workflows/tests.py`).
Betriebsrat & Zeiterfassungs-Compliance (P4 / Feature 11) ergänzen 26 Tests zu allen ArbZG-Regeln (8/10 h,
Ruhezeit, Pausen, 6-h-Block, Sonn-/Feiertage, feste Pausenregelung, Nachtschicht), Terminal-Hinweisen,
Lebenszyklus und Unveränderlichkeit der Betriebsvereinbarung, Zweckabfrage und Zugriffsprotokoll, Mindestgruppe und
CSV-Export ohne Personenbezug, Leistungsprofil nur mit BV, „Meine Arbeitszeiten", Hash-Kette und DB-Triggern,
Löschlauf nach Fristen, REST-API, Widget, Demodaten und Query-Budget (`apps/zeiterfassung/tests.py`).
Intercompany-Buchhaltung (P4 / Feature 13) ergänzt 27 Tests zu Gesellschaften und automatischen IC-Konten,
Steuerschlüssel-Vorschlägen, Buchen und Storno in der Fibu, Belegexport/-import mit Prüfsumme und Dublettenschutz,
Saldenabstimmung mit Saldenbestätigung, Differenzanalyse und Siegel, Eliminierungsliste, GoBD-Triggern, Seiten,
Rechten, deutschem Zahlenformat, REST-API, Widget, Berichten, Demodaten und Query-Budget
(`apps/intercompany/tests.py`).
Druckerverwaltung (P5 / Feature A1) ergänzt 44 Tests mit vollständig gemocktem CUPS: Regelauflösung, Versand über
die Job-Queue, Status-Abgleich, Wiederholen/Abbrechen, Kopien-Grenzen, Raw/ZPL, Prüfsummen-Schutz, GoBD (Druck aus
dem Archiv-PDF, Beleg unverändert, Protokoll-Trigger), lp/lpstat- und pycups-Adapter, Seiten, Druckdialog für
Beleg und Mahnung, Rechte, REST-API und Query-Budget (`apps/druck/tests.py`).
Etiketten (P5 / Feature A2) ergänzt 41 Tests: Formate und Standardschutz, Versionierung und GoBD-Trigger,
Rendering je Barcode (Code-128, EAN-13, Code-39, DataMatrix, QR; optional Rückdekodierung mit zxing-cpp),
EAN-13-Prüfziffer, Variablen, PDF/SVG, ZPL, Startposition, Datenquellen-Resolver mit Demodaten, Rechte
(Pflegen ≠ Drucken), Druck über A1 (PDF/ZPL, Protokoll), Oberfläche inkl. Offline-Designer, REST-API und
Query-Budget (`apps/etiketten/tests.py`).
Retouren/RMA (P5 / Feature B1) ergänzt 16 Tests: Statusübergänge und Fehlerfälle, Mengen- und
Gewährleistungsprüfung (Kulanz), Lagerbuchungen (Sperrbestand, Wiedereinlagerung, Verschrottung, Reparatur), Charge
mit Lieferanten-Regress (Lieferantenreklamation), Gutschrift über den Belegweg mit Fibu-Buchung und Hashketten,
Ersatzauftrag, Statistik, Berichte und Dashboard-Kachel, getrennte Rechte, Druck über A1, REST-API, Query-Budget und
GoBD-Trigger (`apps/rma/tests.py`).
Inventur-Ausbau (P5 / Feature B2) ergänzt 19 Tests: Differenzbuchung, Zweitzählungsauslöser (Toleranz, andere
Person), Buchungssperre und Fortschreibung, Bewertung zum Bestandspreis, getrennte Rechte (Zählen ≠ Freigeben),
Blindzählung, Scan-Auflösung (Zähletikett, Lagerplatz, Charge/SN), Nachtrag, GoBD-Trigger, Oberfläche, REST-API und
Query-Budget (`apps/lager/tests_inventur.py`).
Zoll-Stammdaten & Einfuhrkalkulation (P5 / Feature C1) ergänzt 31 Tests: Formatprüfung Zolltarifnummer/Land,
Satzfindung (Präfix, Land, Stichtag), keine Rückwirkung, GoBD-Trigger, Rechenbeispiele mit festen Erwartungswerten
(Zollwert, Zoll, EUSt, Einstandswert, Fremdwährung, Gewichtsaufteilung, Rundungsrest, Präferenz), CSV-Import mit
Fehlerzeilen, Oberfläche, Rechte, REST-API und Query-Budget (`apps/zoll/tests.py`).
**Aktueller Stand: 982 Tests** (gezählt mit `python manage.py test apps`). Hinweis: Die DMS-Tests teilen
sich ein temporäres Verzeichnis und laufen daher nur ohne `--parallel` zuverlässig.

---

## Architektur

**Modularer Monolith**: eine Django-Instanz, eine PostgreSQL-Datenbank, jedes Fachgebiet als eigene App unter
`apps/`. Module kommunizieren lose über Events, nicht über direkte Importe.

```
erp_system/
├── config/            Einstellungen, URLs, API-Router, WSGI/ASGI
├── apps/
│   ├── core/          Mandant, Modul-Registry, Gruppen & Rechte, Nummernkreise, Audit-Log, Events, Verwaltung
│   ├── stammdaten/    Artikel, Geschäftspartner, Stücklisten, Arbeitspläne, Konten, Steuersätze
│   ├── belege/        Belegmodell, Workflow, GoBD-Kette, PDF-Erzeugung, Vorlagen
│   ├── lager/         Lagerorte/-plätze, Chargen, Bestände, Bewegungsjournal, Inventur, Bewertung   (Phase 2)
│   ├── einkauf/       Bestellanforderung, Anfrage, Bestellung, Bestellvorschlag, Bestell-PDF          (Phase 2)
│   ├── wareneingang/  Wareneingang gegen Bestellung, Qualitätsprüfung, WE-PDF                        (Phase 2)
│   ├── produktion/ bde/ akkord/   Fertigung, Terminal-Recht, Akkord-Recht (Phase 3)
│   ├── vertrieb/ versand/ fibu/ reporting/   Vertrieb/Versand, Finanzbuchhaltung, Reporting (Phasen 4–6)
│   ├── dms/          Dokumentenmanagement: Ablage, OCR, Stapel/Eingangsordner, Belegerkennung, Verbuchung
├── templates/         Bootstrap-5-Oberfläche (CDN), PDF-Vorlage belege/pdf/standard.html
├── docker/            Entrypoint des App-Containers
├── deploy/            Produktivbetrieb: Compose, install.sh, Caddy, systemd, Skripte, INSTALLATION.md
├── docs/              DATENMODELL.md, ROADMAP.md
└── media/             PDF-Archiv (archiv/belege/<Jahr>/<belegart>/…), DMS-Ablage (dms/<Jahr>/<Monat>/…)
```

### Modul-Registry
Jede App erklärt in ihrer `apps.py` ein Attribut `erp_modul` (Code, Name, Icon, Reihenfolge, Start-URL,
Pflichtmodul ja/nein, geplante Funktionen). Nach jedem `migrate` werden die Module in die Tabelle
`core_modul` synchronisiert. Unter **Verwaltung → Module** lassen sich Module an- und abschalten;
abgeschaltete Module verschwinden aus Menü und Dashboard und sind für alle Benutzer gesperrt
(auch für Superuser, auch in der API). Pflichtmodule (z. B. Verwaltung) können nicht abgeschaltet werden.

### Rechte, Benutzergruppen & Berechtigungsprofile
Das Rechtesystem setzt vollständig auf Djangos **Group/Permission** auf – es gibt kein zweites Rechtemodell.
- Ein Modulrecht ist eine Django-Permission `core.modul_<modul>_<aktion>` (z. B. `core.modul_belege_freigeben`)
  mit den Aktionen `lesen`, `anlegen`, `aendern`, `freigeben`, `loeschen`. Die Permissions werden nach jedem
  `migrate` für alle registrierten Module automatisch angelegt.
- **Benutzergruppen** (= Berechtigungsprofile) sind Django-Gruppen. Ein Benutzer kann **mehreren Gruppen**
  angehören und zusätzlich **Direktrechte** haben. Wirksam ist die **Vereinigung** aus Direkt- und
  Gruppenrechten (Rechte addieren sich, es gibt keine Verbote).
- Pflege in der ERP-Oberfläche unter **Verwaltung → Gruppen & Rechte** (Rechte-Matrix je Gruppe, neue Gruppe
  als Kopie eines Profils, Mitgliederzahl, Löschen mit Bestätigung) und **Verwaltung → Benutzer** (Gruppen
  zuordnen, optionale Direktrechte, Übersicht „Wirksame Rechte“ mit Kennzeichnung geerbter Rechte).
  Zugriff nur mit Modulrecht `verwaltung` (lesen bzw. ändern). Alternativ im Django-Admin (Gruppen mit
  ERP-Profilangaben).
- Das Menü und das Dashboard zeigen nur Module, für die der Benutzer (direkt oder über eine Gruppe) das Recht
  `lesen` hat und die aktiv sind.
- Prüfung zentral in `apps/core/permissions.py` (Auflösung in `apps/core/rechte.py`):
  - Views: Decorator `@recht_erforderlich("belege", "freigeben")` bzw. `ModulRechtMixin`
  - API: DRF-Permission `ModulRecht` (Methoden werden auf Aktionen abgebildet: GET → lesen, POST → anlegen,
    PUT/PATCH → aendern, DELETE → loeschen; Workflow-Aktionen → freigeben)
  - Templates: `{% hat_recht "stammdaten" "anlegen" as darf %}`
- Superuser haben alle Rechte in aktiven Modulen.

**Standardprofile** (`apps/core/profile.py`, idempotent angelegt durch `erp_grunddaten` oder
`python3 manage.py erp_profile`):

| Profil | Kurzbeschreibung |
|---|---|
| Administrator | alle Rechte in allen Modulen |
| Leitung | liest alle Module inkl. Lohndaten, Freigaben in Belegen/Einkauf/Vertrieb/Produktion/SEPA/DMS, Reporting voll, Verwaltung lesen |
| Sachbearbeiter Einkauf | Einkauf voll, Stammdaten pflegen, Wareneingang buchen, Belege bis Freigabe, Lager lesen |
| Vertrieb | Vertrieb und EDI voll, Belege inkl. Freigabe, Shop-API, Versand/Lager lesen |
| Produktion | Produktion voll, Stempel-Terminal, Materialentnahme, Stammdaten pflegen |
| Fertigungsleitung | Produktion inkl. Akkord und Stempelkorrektur, Instandhaltung voll |
| Instandhaltung | Wartungspläne, Wartungsaufträge, Störmeldungen, Zähler voll; Ersatzteilentnahme aus dem Lager |
| Terminal | Stempel-Terminal (Kiosk) und Störmeldung |
| Lagerist | Lager, Wareneingang (inkl. QS-Entscheid) und Versand voll |
| Buchhaltung | Finanzbuchhaltung, SEPA, Mahnwesen, Abschluss inkl. Freigabe/Festschreiben |
| Nur Lesen | lesen in allen Fachmodulen (ohne Verwaltung und Lohndaten/Akkord) |

`erp_profile` legt fehlende Profile an und ergänzt bei bestehenden Profilen nur **neu hinzugekommene Module**
(gemerkt im `GruppenProfil.bekannte_module`); bewusst entzogene Rechte bleiben entzogen. Mit
`--zuruecksetzen` werden die Standardprofile auf die Vorgabe zurückgesetzt. Eigene Gruppen werden nie verändert.

**Umstellung bestehender Installationen**: Die Migration `core 0003` übernimmt die bisherigen Rollen samt
Rechte-Matrix verlustfrei in Gruppen/Permissions (Rolle „Einkauf“ → „Sachbearbeiter Einkauf“, „Lager“ →
„Lagerist“; bei Namensgleichheit mit einer vorhandenen Django-Gruppe entsteht „<Name> (ERP)“). Kein Benutzer
verliert oder gewinnt dabei Rechte (getestet). Danach einmal `python3 manage.py erp_profile` ausführen, um das
neue Profil „Leitung“ anzulegen.

### Nummernkreise
`apps/core/nummernkreise.py → naechste_nummer(code, datum)` vergibt Nummern **lückenlos**: Die Zeile des
Nummernkreises wird mit `SELECT … FOR UPDATE` gesperrt und die Nummer in derselben Transaktion verbraucht.
Schlägt die Transaktion fehl, wird auch die Nummer zurückgerollt. Jahresbezogene Kreise beginnen zum
Jahreswechsel wieder bei 1 (Format z. B. `RE-2026-00001`). Belegnummern werden erst bei der **Freigabe**
vergeben, Entwürfe haben keine Nummer – so entstehen keine Lücken durch verworfene Entwürfe.
Pflege unter **Verwaltung → Nummernkreise**.

### Audit-Log
Signal-Handler (`apps/core/signals.py`) protokollieren jedes Anlegen, Ändern (mit Alt-/Neu-Werten je Feld),
Löschen und jede M2M-Änderung aller ERP-Modelle sowie der Benutzer (Passwörter maskiert) in `core_auditlog`
– inklusive angemeldetem Benutzer (über `AktuellerBenutzerMiddleware`). Ansicht: **Verwaltung → Audit-Log**.

### Events (modulübergreifende Kommunikation)
```python
from apps.core.events import veroeffentlichen, abonnieren

@abonnieren("beleg.festgeschrieben")
def buchung_vorbereiten(beleg, benutzer, **kwargs): ...

veroeffentlichen("beleg.festgeschrieben", beleg=beleg, benutzer=user)
```
Bereits veröffentlicht: `beleg.freigegeben`, `beleg.festgeschrieben`, `beleg.storniert` sowie ab Phase 2
`lager.bewegung`, `bestand.unterschritten`, `inventur.gebucht`, `bestellung.freigegeben`, `bestellung.storniert`,
`bestellung.status`, `wareneingang.gebucht` (nach Commit; Daten: `wareneingang`, `bestellung`, `wert`,
`benutzer`) und `wareneingang.qs_entschieden`.
Beispiel-Abonnent: `apps/fibu/ereignisse.py` (protokolliert festgeschriebene Belege und gebuchte Wareneingänge –
Ausgangspunkt für automatische Buchung und WE/RE-Verrechnung in Phase 4; **noch keine Fibu-Logik**).

### Belege, Workflow und GoBD
Einheitliches Belegmodell (Kopf + Positionen) für die Belegarten Angebot, Auftragsbestätigung, Lieferschein,
Rechnung, Gutschrift, Anfrage, Bestellung und Wareneingangsbeleg.

```
Entwurf ──freigeben──▶ Freigegeben ──festschreiben──▶ Festgeschrieben
                           │                               │
                           └────────stornieren────────────┴──▶ Storniert (mit Pflicht-Grund)
```

- **Entwurf**: frei bearbeitbar und löschbar. PDF-Vorschauen tragen bis zur Festschreibung das Wasserzeichen
  „ENTWURF“, stornierte Belege „STORNIERT“.
- **Freigeben** (Recht `belege.freigeben`): Belegnummer aus dem Nummernkreis, Partneradresse wird als
  Snapshot eingefroren, Inhalt gesperrt.
- **Festschreiben** (Recht `belege.freigeben`): SHA-256-Prüfsumme über alle Inhalte inkl. Prüfsumme des
  Vorgängers (**Hash-Kette**), PDF wird erzeugt, unter `media/archiv/belege/<Jahr>/<belegart>/` archiviert und mit eigener
  Prüfsumme gespeichert. Die Kettenreihenfolge wird über einen PostgreSQL-Advisory-Lock serialisiert.
- **Stornieren**: nur mit Begründung; der Beleg bleibt erhalten (kein Löschen).
- **Unveränderbarkeit dreifach abgesichert**:
  1. im Code (`Beleg.save()/delete()` und `BelegPosition` werfen `BelegGesperrt` außerhalb des Workflows),
  2. in der Datenbank (PL/pgSQL-Trigger aus Migration `belege/0002_gobd_trigger` – greift auch bei direktem
     SQL; einzig erlaubt ist Festgeschrieben → Storniert bei unverändertem Inhalt),
  3. nachträglich prüfbar (**Verwaltung → GoBD-Kettenprüfung**: Verkettung, Inhalts- und PDF-Prüfsummen).

> GoBD-Konformität ist am Ende eine Frage des Gesamtverfahrens (Verfahrensdokumentation, Berechtigungen,
> Datensicherung, Aufbewahrung). Die Technik hier ist die Grundlage, ersetzt aber keine Abstimmung mit
> Steuerberatung bzw. Wirtschaftsprüfung.

### PDF-Erzeugung
Django-Template-Engine + WeasyPrint (`apps/belege/pdf.py`). Auswahl der Vorlage:
1. aktive DB-Vorlage der jeweiligen Belegart, sonst
2. aktive DB-Vorlage ohne Belegart (Standard), sonst
3. Datei `templates/belege/pdf/standard.html` (DIN-5008-nah: Anschriftfeld für Fensterumschlag,
   Informationsblock, Positionen, Steueraufstellung, Fußzeile mit Firmen-/Bankdaten).

Vorlagen sind unter **Verwaltung → Belegvorlagen** und im Django-Admin als HTML editierbar. Verfügbare
Variablen: `beleg`, `positionen`, `partner` (Adress-Snapshot), `mandant`, `steuer_aufstellung`, `titel`,
`entwurf`, `storniert`; Filter `euro`, `menge`, `zahl`.

### Stammdaten
Artikel (Rohstoff, Halbzeug, Werkzeug, Betriebsmittel, Fertigartikel, Handelsware; Einheit, Chargenpflicht, Preise,
Steuersatz, EAN, Zolltarifnummer), Geschäftspartner (Kunde und/oder Lieferant, automatische Nummer, Adressen,
Ansprechpartner, USt-ID-Prüfung des Formats, Leitweg-ID, Zahlungsbedingung, Debitoren-/Kreditorenkonto),
mehrstufige Stücklisten (Auflösung mit Zykluserkennung, Rohstoffbedarf), Arbeitspläne mit Arbeitsgängen
(Rüst-/Stückzeit, Lohngruppe, Arbeitsplatz, Lohnart Akkord/Zeitlohn – seit Phase 3), Kontenrahmen SKR03/SKR04 (**Grundbestand** von 107 Konten –
vor Produktivnutzung mit Steuerberatung abgleichen bzw. vollständigen Kontenrahmen importieren),
Steuersätze, Einheiten, Zahlungsbedingungen.

---

## Phase 2: Warenfluss

### Lager (`apps/lager`, Menü **Lager**)
- **Lagerorte und -plätze** (z. B. RL Rohstofflager mit RL-01…03, FL Fertigwarenlager, WE Wareneingang/QS-Zone).
- **Bestand je Artikel × Lagerort × Lagerplatz × Charge × Bestandsart** (`FREI` oder `GESPERRT` = Sperrbestand QS);
  negative Bestände verhindert eine DB-Check-Constraint.
- **Bewegungsjournal** (Zugang, Abgang, Umbuchung, Inventurkorrektur) mit Wert, Ø-Preis und Gesamtbestand danach,
  Quelle (manuell, Wareneingang, QS, Inventur) und Belegnummer. **Unveränderlich**: im Code (`save()/delete()`
  werfen `LagerFehler`) und per PL/pgSQL-Trigger (`lager/0002_journal_trigger`, verbietet UPDATE/DELETE auch
  per SQL). Korrekturen nur über Gegenbuchungen.
- **Einzige Buchungsstelle** ist `apps/lager/services.py → buchen(...)`; parallele Buchungen eines Artikels werden
  per `SELECT … FOR UPDATE` auf die Dispositionsdaten serialisiert.
- **Bewertung: gleitender Durchschnittspreis** je Artikel (über alle Orte inkl. Sperrbestand):
  Zugang `Ø_neu = (Bestand × Ø_alt + Menge × Preis) / (Bestand + Menge)`, Abgang zum Ø, Umbuchung/QS-Freigabe
  ohne Werteffekt, Inventur-Mehr-/Mindermengen zum Ø.
- **Dispositionsdaten** je Artikel: Mindest-/Meldebestand, Standard-Bestellmenge, Wiederbeschaffungszeit,
  bevorzugter Lieferant, Standard-Lagerort, **QS-Pflicht**. Unterschreitungen erscheinen als Hinweis auf dem
  Dashboard und in der Bestandsübersicht; bei Abgängen wird `bestand.unterschritten` veröffentlicht.
- **Chargen**: Chargennummer, Lieferant, Lieferantencharge, Herstelldatum, MHD (optional); bei Artikeln mit
  `chargenpflicht` ist jede Buchung ohne Charge unzulässig. Seriennummern, Qualitätssperre, FEFO und
  Rückverfolgung: siehe „Chargen- und Seriennummernverfolgung (Feature 7)".
- **Inventur**: Zählliste je Lagerort (optional Zone/Artikelbereich) aus den Buchbeständen (Nummernkreis
  `INVENTUR`, `INV-`), Stichtags- oder permanente Inventur, Zählaufträge, Blind-/Zweitzählung, mobile Scan-Zählung,
  Freigabe mit Bewertung, Buchungssperre oder Fortschreibung – siehe „Inventur-Ausbau (P5 / Feature B2)".

### Einkauf (`apps/einkauf`, Menü **Einkauf**)
- **Bestellanforderung** (BANF, `BA-`): Artikel, Menge, Bedarfstermin, Begründung; Übernahme mehrerer BANFs in
  einen Bestellentwurf.
- **Anfrage** (`EA-`) und **Bestellung** (`EK-`) mit Positionen (Artikel, Lieferanten-Art.-Nr., Menge, Einheit,
  Preis, Rabatt, USt, Liefertermin); leere Felder werden aus dem Artikelstamm vorbelegt. Anfrage → Bestellung per
  Knopfdruck.
- **Status**: Entwurf → Bestellt (bzw. Angefragt) → Teilgeliefert → Geliefert; Storniert (mit Pflicht-Grund,
  nur solange nichts geliefert ist). Die Nummer wird erst bei der **Freigabe** über `naechste_nummer()` vergeben,
  die Lieferantenanschrift dabei eingefroren. Unterlieferungen lassen sich als „Restmenge abgeschlossen“ erledigen.
- **Bestell-PDF** über WeasyPrint mit eigener Vorlage `templates/einkauf/pdf/bestellung.html` (DIN-5008-nah,
  gleiche Kopf-/Fußgestaltung wie die Belege).
- **Liefertermin-Übersicht** offener Positionen (überfällige rot markiert) und **Bestellvorschlag**: Artikel, deren
  freier Bestand + offene Bestellmenge unter dem Meldebestand liegt; Menge = max(Standard-Bestellmenge, Bedarf);
  „Bestellen“ erzeugt je bevorzugtem Lieferanten einen Bestellentwurf.
- Bestellungen sind bewusst ein eigenes Modell (nicht `belege.Beleg`): Sie sind keine buchungsrelevanten
  Belege, werden aber vollständig im Audit-Log protokolliert. Die GoBD-Logik der `belege` bleibt unberührt.

### Lieferantenkatalog (Feature 6, Menü **Einkauf → Lieferantenkatalog**)
- **Lieferanten-Artikelstamm** je Lieferant und Artikel: Lieferanten-Art.-Nr., Lieferanten-Bezeichnung,
  Einkaufspreis mit **Preisstaffeln** nach Menge, Währung, Preiseinheit, Bestelleinheit mit Umrechnungsfaktor
  (Lagereinheiten je Bestelleinheit), Mindestbestellmenge, Verpackungseinheit/Bestellintervall, Lieferzeit in Tagen,
  gültig ab/bis, Hauptlieferant (höchstens einer je Artikel), aktiv. Mehrere Einträge je Lieferant/Artikel für
  verschiedene, nicht überlappende Zeiträume; gilt am Stichtag mehr als einer, gewinnt das jüngste „gültig ab“.
- **Verwaltung**: Liste mit Suche (`q`), Filtern (Lieferant, Artikel, Gültigkeit, Hauptlieferant) und Seiten zu
  50 Einträgen, Anlage/Bearbeitung mit Staffeln, Löschen mit Bestätigung. Erreichbar auch vom Artikel und vom
  Lieferanten aus. Löschen ändert keine bestehenden Bestellungen.
- **CSV-Import** der Preisliste eines Lieferanten mit Vorschau und deutschem Fehlerbericht: Trennzeichen
  `;`/`,`/Tab, UTF-8 oder Windows-1252, deutsche Zahlen, Datum `TT.MM.JJJJ` oder ISO, mehrere Zeilen je Artikel mit
  `ab_menge` = Staffeln. Ein neues „gültig ab“ beendet den offenen Vorgängereintrag am Vortag. Artikel mit
  fehlerhaften Zeilen werden vollständig übersprungen. Ab 2.000 Zeilen (oder per Häkchen) läuft der Import als
  Hintergrundauftrag `einkauf.katalogimport`; der Fehlerbericht liegt dann als CSV am Auftrag. Grenzen: 10 MB,
  50.000 Zeilen.
- **Bestellmaske**: Suchfeld „Aus Katalog übernehmen“ (Katalog des gewählten Lieferanten) füllt die nächste freie
  Zeile mit Artikel, Lief.-Art.-Nr., Bezeichnung, Einheit, Staffelpreis zur Menge und Liefertermin-Vorschlag
  (heute + Lieferzeit, nur ohne Kopftermin). Beim Speichern werden leere Felder auch ohne Suche aus dem Katalog
  ergänzt; Mindestmenge und Verpackungseinheit erscheinen als Hinweis (kein Blockieren). Ändert sich die Menge im
  Entwurf, wird der Staffelpreis neu ermittelt, sofern der bisherige Preis der Katalogpreis war. Manuell gesetzte
  Werte werden nie überschrieben; freigegebene Bestellungen bleiben unverändert (GoBD).
- Positionen bleiben in der Lagereinheit: Preis je Lagereinheit = Staffelpreis ÷ Preiseinheit ÷ Umrechnungsfaktor.
  Nur EUR-Preise werden übernommen, sonst gilt der EK aus dem Artikelstamm (mit Hinweis).
- Der **Bestellvorschlag** nutzt den bevorzugten Lieferanten aus den Lagerdaten, sonst den Hauptlieferanten aus
  dem Katalog, und rundet auf Mindestmenge/Verpackungseinheit.
- REST-API `/api/v1/einkauf/lieferantenartikel/` (CRUD mit Staffeln, Filter `lieferant`, `artikel`,
  `artikelnummer`, `lieferanten_artikelnummer`, `hauptlieferant`, `aktiv`, `waehrung`, `gueltig_am`, Suche `q`,
  Sortierung) und `GET …/{id}/preis/?menge=&datum=` für die Preisermittlung.
- Rechte (Modul `einkauf`): lesen = Liste, Suche, API lesen; anlegen = neue Einträge, Import; ändern = bearbeiten;
  löschen = löschen. Hilfe: Hilfeseite „Lieferantenkatalog“.
- Die Migration übernimmt vorhandene Daten verlustfrei: bevorzugte Lieferanten aus den Lagerdaten (als
  Hauptlieferant, Preis = EK des Artikels, Lieferzeit = Wiederbeschaffungszeit) und Lieferant/Artikel-Paare aus
  nicht stornierten Bestellungen (letzter Preis, letzte Lieferanten-Art.-Nr.).

### Wareneingang (`apps/wareneingang`, Menü **Wareneingang**)
- **Buchung gegen eine offene Bestellung** (Nummernkreis `WARENEINGANG`, `WEB-`) mit Lieferschein-Nr. des
  Lieferanten (Pflicht), Lagerort/-platz, Teil-, Rest- und Überlieferung. Über-/Unterlieferung und
  **Preisdifferenzen** (Lieferpreis ≠ Bestellpreis) werden je Position und im Kopf protokolliert.
- **Chargenerfassung** (Charge, Lieferantencharge, MHD, Herstelldatum) – Pflicht bei chargenpflichtigen Artikeln.
- **Qualitätsprüfung**: Artikel mit QS-Pflicht (oder Häkchen „QS prüfen“) gehen in den **Sperrbestand**, Status
  *offen*. **Freigeben** bucht Sperrbestand → frei verfügbar; **Sperren/Reklamieren** verlangt einen Grund und kann
  die Ware zurücksenden (Abgang aus Sperrbestand, gelieferte Menge der Bestellung wird wieder offen).
  QS-Entscheidungen erfordern das Recht `wareneingang.freigeben` (Profil Lagerist).
- Je Buchung: Lagerzugang (bewertet zum Lieferpreis, sonst Bestell-Nettopreis), Fortschreibung der
  Bestellposition und des Bestellstatus, Event `wareneingang.gebucht` (nur Event, keine Fibu-Buchung).
- **Wareneingangsbeleg-PDF** (`templates/wareneingang/pdf/wareneingang.html`).

### Rechte (Standardprofile)
| Profil | Lager | Einkauf | Wareneingang |
|---|---|---|---|
| Sachbearbeiter Einkauf | lesen | alle | lesen, anlegen (buchen) |
| Lagerist | alle | lesen | alle (inkl. QS-Entscheid) |
| Produktion | lesen, anlegen | – | lesen |
| Buchhaltung | lesen | lesen | lesen |
| Nur Lesen | lesen | lesen | lesen |

`erp_grunddaten` bzw. `erp_profile` ergänzen bei bestehenden Profilen nur neu hinzugekommene Module, ohne vorhandene Rechte zu ändern.

### Demo-Ablauf (nach `erp_demodaten`)
1. Als `einkauf` anmelden → **Einkauf → Neue Bestellung**, Lieferant und Positionen erfassen → **Freigeben**
   → **PDF**.
2. Als `lager` anmelden → **Wareneingang** → offene Bestellung wählen → Teilmenge mit Charge buchen.
3. Bei QS-pflichtigen Artikeln (Demo: R-1000 Stahlblech, B-3100 Schweißdraht) erscheint die Position unter
   „Offene QS-Prüfungen“ → **Freigeben** → Bestand ist frei verfügbar (**Lager → Bestandsübersicht**).

Die Demodaten enthalten bereits eine teilgelieferte Bestellung bei Stahlhandel Schmidt mit Charge
`CH-2026-0101` (R-1000) in QS-Sperre, eine offene Bestellung bei Normteile Becker, einen Bestellentwurf, eine
Anfrage, eine BANF sowie einen Bestellvorschlag (R-1010 unter Meldebestand).

---

## Phase 3: Produktion mit Betriebsdatenerfassung und Akkord

Module: `apps/produktion` (Menü **Produktion**), Rechte-Module `bde` (Stempel-Terminal) und `akkord`
(Lohnauswertung, vertraulich). Stammdaten-Ergänzungen unter **Stammdaten → Arbeitsplätze** und
**Produktion → Mitarbeiter**.

### Stammdaten
- **Arbeitsplatz** (Maschine/Handarbeitsplatz): Code, Bezeichnung, Art, Kostenstelle, **Stundensatz €/h**
  (Platzkosten für Kalkulation).
- **Mitarbeiter** (Personal): Personalnummer, Ausweis-/Stempelkartennummer, Lohngruppe, **Stundenlohn**
  (Grundlohn, Basis für Zeitlohn und Garantie), **Akkordrichtsatz €/h**, optional verknüpfter Benutzer.
- **Arbeitsgang** im Arbeitsplan: Position, Arbeitsplatz (FK), Rüstzeit tr (min), Stückzeit te (min/Stk),
  Lohngruppe, **Lohnart** Akkord oder Zeitlohn.

### Fertigungsaufträge
- Anlegen aus Fertigartikel/Halbzeug/Werkzeug mit aktiver Stückliste und aktivem Arbeitsplan, Menge, Start-/
  Endtermin, Ziel-Lagerort. Nummer `FA-2026-00001` aus dem Nummernkreis `FERTIGUNGSAUFTRAG`.
- Status: **Entwurf → Freigegeben → In Arbeit → Rückgemeldet/teilgefertigt → Abgeschlossen**, Storno mit Grund
  (nur ohne Entnahme/Fertigmeldung).
- **Freigabe** kopiert Materialbedarf (Stückliste, eine Ebene) und Arbeitsgänge in den Auftrag. Optional
  (Häkchen „Unteraufträge“) werden für fehlende Eigenfertigungsteile (Halbzeuge) eigene Unteraufträge angelegt;
  die Fehlteilliste (Bedarf gegen **freien** Bestand) zeigt diese Vorschläge mehrstufig an.
- **Laufkarte/Arbeitsbegleitschein (PDF)**: Kopf mit Barcode der Auftragsnummer, Arbeitsgänge mit Vorgaben und
  Code-128-Barcode samt Klartext je Arbeitsgang (`FA-2026-00001-10`), Materialliste mit Fehlmengen, Felder für
  Gut/Ausschuss.

### Stempel-Terminal (Menü **Produktion → Terminal**)
Großflächige Seite für Tastatur und Barcodescanner (Scanner im Tastaturmodus, schließt mit Enter ab):
1. **Personalnummer oder Ausweisnummer** scannen/eintippen → Enter springt ins Feld Arbeitsgang.
2. **Arbeitsgang-Code** von der Laufkarte scannen → Enter bucht automatisch:
   - ohne Code und nicht anwesend → **Kommen**;
   - mit Code → **Start** (Fertigen) an diesem Arbeitsgang; fehlt das Kommen, wird es automatisch gebucht.
     Ist der Mitarbeiter noch an einem anderen Arbeitsgang angestempelt, lehnt das Terminal ab – erst
     „Unterbrechung“ oder „Ende“ buchen (keine überlappenden Auftragsstempelungen, zusätzlich per DB-Constraint).
3. Schaltflächen für gezielte Aktionen: **Kommen**, **Gehen** (unterbricht eine laufende Stempelung),
   **Rüsten**, **Start**, **Unterbrechung**, **Ende**. Bei Unterbrechung/Ende können Gutmenge, Ausschuss (mit
   Ausschussgrund – Pflicht bei Ausschuss) und Nacharbeit gleich mit zurückgemeldet werden.
4. Die Codes `KOMMEN` bzw. `GEHEN` können als Barcode am Terminal hängen und statt eines Arbeitsgangs
   gescannt werden.

Für einen Kiosk-PC einen eigenen Benutzer mit Rolle **Terminal** anlegen (Demo: `terminal`); diese Rolle darf
nur stempeln. Rückmeldungen ohne Stempelung erfasst man unter **Produktion → Rückmeldungen**.
**Korrekturen und Nachträge** von Stempelungen (Produktion → Stempelungen) erfordern das Recht `bde.ändern`
(Rolle Fertigungsleitung), verlangen einen Grund und werden mit Vorher/Nachher im Audit-Log protokolliert.

### Zeitakkord (Menü **Produktion → Akkord**, Recht `akkord`)
Je Mitarbeiter und Zeitraum (optional je Auftrag), nur Arbeitsgänge mit Lohnart Akkord:

| Größe | Formel |
|---|---|
| Vorgabezeit (min) | Σ ( Gutmenge × te ) + tr (Rüstzeit einmal je Arbeitsgang, beim Mitarbeiter mit der ersten Rüst-Stempelung) |
| Ist-Zeit (min) | Σ Dauer der abgeschlossenen Akkord-Stempelungen |
| **Leistungsgrad** | Vorgabezeit ÷ Ist-Zeit × 100 % |
| Minutenfaktor | Akkordrichtsatz ÷ 60 |
| **Akkordverdienst** | Vorgabezeit × Akkordrichtsatz ÷ 60 |
| Garantiesatz | max( Stundenlohn, gesetzlicher Mindestlohn ) |
| Garantie | Ist-Zeit ÷ 60 × Garantiesatz |
| Ausgleich | max( Garantie − Akkordverdienst, 0 ) |
| Akkordlohn | Akkordverdienst + Ausgleich |
| Zeitlohn | Ist-Zeit der Zeitlohn-Arbeitsgänge ÷ 60 × Garantiesatz (separat ausgewiesen) |

Beispiel: Vorgabe 480 min, Ist 450 min, Richtsatz 18 €/h → Leistungsgrad 106,7 %, Verdienst 144,00 €.
Der Mindestlohn steht in `settings.ERP_MINDESTLOHN` (Vorgabe **13,90 €/h**, per Umgebungsvariable änderbar –
bitte den aktuell gültigen gesetzlichen Wert prüfen). Ausgabe als Bildschirmliste, **PDF** (Lohnübersicht,
A4 quer) und **CSV** (Semikolon, Dezimalkomma) für die Lohnbuchhaltung – **keine Lohnabrechnung**.
Hinweis: Zeiterfassung und Akkord sind mitbestimmungspflichtig (Betriebsrat) und datenschutzrelevant; das
Produktions-Dashboard zeigt Leistungsgrade deshalb nur je Arbeitsgang, nicht je Person.

### Material, Fertigmeldung, Kalkulation
- **Materialentnahme** (Produktion → Auftrag → Entnahme): Lagerabgang `ABGANG` zum Auftrag über
  `lager.services.buchen()`, chargengenau (bei Chargenpflicht Bestand/Charge wählen), „Rest entnehmen“ für
  alle nicht chargenpflichtigen Materialien (FIFO über Bestände). Wert = gleitender Durchschnittspreis.
- **Fertigmeldung**: Lagerzugang `ZUGANG` des Artikels mit **Fertigungscharge** `FC-2026-00001` (oder eigener
  Nummer) zu **Herstellkosten** = Material (Entnahmewerte) + Lohn (Ist-Zeit × Richtsatz bzw. Stundenlohn) +
  Arbeitsplatzkosten (Ist-Zeit × Stundensatz). Teilmeldungen aktivieren die bis dahin angefallenen Kosten
  anteilig, die Schlussmeldung den Rest; ohne Ist-Kosten wird zu Soll-Herstellkosten bewertet.
- **Nachkalkulation** Soll/Ist je Kostenart, Material und Arbeitsgang (inkl. Leistungsgrad je AG). Soll für
  Auftragsmenge und Gutmenge; Abweichung bei abgeschlossenen Aufträgen gegen die Gutmenge.
- Events `produktion.freigegeben`, `produktion.material_entnommen`, `produktion.rueckmeldung`,
  `produktion.fertiggemeldet` – die Fibu (`apps/fibu/ereignisse.py`) protokolliert sie nur, Buchungen folgen
  mit Phase 4.

### Rechte (Standardrollen Produktion)
| Profil | produktion | bde (Terminal) | akkord (Lohn) | lager |
|---|---|---|---|---|
| Produktion | alle | lesen, anlegen (stempeln) | – | lesen, anlegen |
| Fertigungsleitung | alle | alle (inkl. Korrektur) | alle | lesen, anlegen |
| Terminal | – | lesen, anlegen | – | – |
| Buchhaltung | lesen | – | lesen | lesen |
| Nur Lesen | lesen | lesen | – | lesen |

### Demo-Ablauf Produktion
1. Als `produktion` anmelden → **Produktion → Neuer Auftrag**, z. B. H-2000 (Blechzuschnitt), 50 Stk →
   **Freigeben** → **Laufkarte (PDF)**.
2. **Entnahme**: Charge `CH-2026-0001` für R-1000 wählen → entnehmen.
3. **Terminal**: `P1005` + `FA-2026-0000x-10` scannen (Start), danach „Ende“ mit Gutmenge.
4. **Fertigmelden** → Bestand unter Lager, Kosten unter **Nachkalkulation**.
5. Als `meister` → **Akkord**: Leistungsgrad, Verdienst, Garantie; PDF/CSV.

Die Demodaten enthalten Arbeitsplätze, fünf Mitarbeiter (P1001–P1005, darunter P1003 mit Stundenlohn unter
Mindestlohn), Arbeitspläne für F-5000/H-2000/H-2010/F-5010 und vier Fertigungsaufträge (abgeschlossen,
teilgefertigt, in Arbeit mit Nacharbeit, Entwurf) mit Stempelungen über die letzten Werktage.

---

## Phase 4: Finanzbuchhaltung

Menü **Finanzbuchhaltung** (`apps/fibu`, Rechte-Module `fibu`, `fibu_bank`, `fibu_mahnwesen`, `fibu_abschluss`).

> **Wichtig:** Kontenrahmen, Steuerschlüssel, Kontierungsregeln, UStVA-Kennziffern, Bilanz-/GuV-Gliederung und
> DATEV-Export sind fachlich sorgfältig, aber **nicht von einem Steuerberater abgenommen**. Vor dem produktiven
> Einsatz müssen Kontenzuordnung, Steuerlogik und Verfahrensdokumentation (GoBD) durch den Steuerberater bzw.
> Wirtschaftsprüfer geprüft und freigegeben werden. Kein ELSTER-Versand.

### Funktionen
- **Hauptbuch (HGB):** Geschäftsjahre mit 12 Monatsperioden, Periodensperre (schreibt offene Buchungen fest),
  Splitbuchungen mit erzwungenem Soll = Haben, Nummernkreis `FIBU_BUCHUNG`.
- **Steuerschlüssel:** U19/U7 (USt), V19/V7 (VSt), IGL/AUS (steuerfrei), IGE19/IGE7 (innergem. Erwerb) und
  RC19 (§ 13b) – automatische Steuerzeile; igE/§ 13b zweiseitig (VSt und USt, saldoneutral).
- **GoBD:** Festschreibung mit SHA-256-Hash-Kette (Seite *Hash-Kette prüfen*), Code-Sperre im Modell und
  PostgreSQL-Trigger gegen UPDATE/DELETE festgeschriebener Buchungen und Zeilen. Korrektur nur per Storno.
- **Kontenrahmen SKR03/SKR04** (je Mandant wählbar) mit Bilanz-/GuV-Zuordnung, Automatik- und Sammelkonten.
- **Nebenbücher:** Personenkonten (Debitoren 10000 ff., Kreditoren 70000 ff., automatisch je Partner),
  offene Posten, vollständiger/teilweiser Ausgleich, Skonto mit anteiliger Steuerkorrektur.
- **Eingangsrechnungen** (`ER-…`): Erfassung frei oder aus Wareneingang, Rechnungsprüfung gegen Bestellung
  und Wareneingang (Menge, Preis mit Toleranz `ERP_RECHNUNGSPRUEFUNG_TOLERANZ_PROZENT`), bei Abweichung
  ist eine Freigabe nötig.
- **Bankimport** CAMT.053 und MT940: Dubletten werden über Datei-Hash und Umsatz-Schlüssel erkannt. Danach
  bewertete Zuordnungsvorschläge (Belegnummer, Betrag inkl. Skonto, IBAN, Name), automatische Zuordnung
  eindeutiger Treffer, Gebühren auf Nebenkosten des Geldverkehrs, Rest auf Sachkonto oder Verrechnungskonto
  „ungeklärt“ (spätere Umbuchung möglich). Beispiel-Dateien: `docs/beispiele/camt053_demo.xml` und
  `docs/beispiele/mt940_demo.sta`.
- **Mahnwesen:** Stufen (Zahlungserinnerung, 1.–3. Mahnung) mit Fristen, Gebühren und Zinsen (§ 288 BGB:
  Basiszins + 9 Prozentpunkte B2B bzw. + 5 Prozentpunkte B2C; Basiszinssätze als Einstellung). Ablauf:
  Vorschlagslauf → Ausführen (Mahnhistorie an den OPs). Mahnsperre je Partner und je OP, Mahn-PDF.
- **Auswertungen** (Ansicht, PDF, CSV): Summen- und Saldenliste, Kontoblatt, Journal, OP-Listen mit
  Fälligkeitsraster, Bilanz (§ 266) und GuV (§ 275 GKV) in vereinfachter Gliederung, UStVA-Kennziffern,
  DATEV-Buchungsstapel (EXTF 700, cp1252).
- **Jahresabschluss:** Saldenvortrag ins Folgejahr (GuV-Ergebnis → Gewinnvortrag), Geschäftsjahr abschließen.
- **REST-API:** `/api/v1/fibu/konten/` (mit Salden), `/api/v1/buchungen/` (GET/POST, Aktionen `festschreiben`,
  `stornieren`), `/api/v1/offene-posten/`, `/api/v1/bankumsaetze/`.

### Kontierungslogik (Automatikbuchungen, idempotent über Quelle + ID)
| Vorgang (Event) | Buchung (SKR03) |
|---|---|
| Ausgangsrechnung festgeschrieben (`beleg.festgeschrieben`) | Debitor an 8400 Erlöse 19 % + 1776 USt, OP |
| Beleg storniert | Stornobuchung |
| Wareneingang (`wareneingang.gebucht`) | Bestand (3970 RHB / 7000 unfertige / 7110 fertige Erzeugnisse) an 1595 WE/RE |
| Eingangsrechnung mit Bestellbezug | 1595 WE/RE (WE-Wert) + Preisdifferenz auf Aufwand + 1576 VSt an Kreditor, OP |
| Eingangsrechnung ohne Bestellbezug | Aufwandskonto (Position bzw. Regel) + VSt an Kreditor |
| Materialentnahme (`produktion.material_entnommen`) | 3000 Materialaufwand an Bestand |
| Fertigmeldung (`produktion.fertiggemeldet`) | Bestand Erzeugnisse an 8980/8960 Bestandsveränderung |
| Zahlungseingang/-ausgang | Bank an Debitor bzw. Kreditor an Bank; Skonto 8736/3736 mit Steuerkorrektur |

Die Konten werden über **Kontierungsregeln** (Vorgang × Artikelart × Steuerschlüssel, je Kontenrahmen) ermittelt.
Sie sind unter *Finanzbuchhaltung → Einstellungen* pflegbar. Schlägt eine Automatikbuchung fehl (z. B. weil kein
Geschäftsjahr angelegt oder die Periode gesperrt ist), läuft der Vorgang im Vorsystem trotzdem durch. Der Fehler
steht im Automatik-Protokoll und lässt sich über „Nachbuchen“ erneut versuchen.

### Rechte
Die Rolle **Buchhaltung** hat alle Fibu-Rechte. Die Rechte sind getrennt:

| Modul | Recht | Erlaubt |
|---|---|---|
| `fibu` | anlegen | Buchen |
| `fibu` | freigeben | Festschreiben |
| `fibu_abschluss` | anlegen | Periodenabschluss / Saldenvortrag |
| `fibu_mahnwesen` | anlegen | Mahnvorschlag |
| `fibu_mahnwesen` | freigeben | Mahnlauf ausführen |
| `fibu_bank` | anlegen | Bankimport / Zuordnung |

**Nur Lesen** darf ansehen.

### Demodaten Fibu
Inhalt:
- Geschäftsjahr 2026 mit Eröffnungsbilanz.
- Ausgangsrechnungen RE-2026-00001…00005:
  - 00001 bezahlt
  - 00002 überfällig, bereits erinnert
  - 00003 mit Skonto bezahlt
  - 00004 teilbezahlt und überfällig
  - 00005 offen
- Eingangsrechnungen von Becker (bezahlt) und Schmidt (offen).
- Eine Rechnung zum Wareneingang ist erfasst und noch nicht gebucht.
- Der MT940-Auszug Juli–November ist abgearbeitet.
- Die Perioden 01–09/2026 sind gesperrt.

### Demo-Ablauf Fibu (Login `buchhaltung` / `Demo!2026`)
1. **Dashboard Fibu:** offene Forderungen/Verbindlichkeiten, Überfälliges, Bankstand.
2. **Bank → Kontoauszug importieren:** `docs/beispiele/camt053_demo.xml` mit „automatisch zuordnen“ hochladen.
   - RE-2026-00005 (Müller) wird mit 2 % Skonto ausgeglichen, inklusive USt-Korrektur.
   - Die Zahlung an Schmidt gleicht ER-2026-00002 aus.
   - Die Gebühr wird gebucht.
   - Die Gutschrift „Hans Mustermann“ bleibt offen; über den Umsatz auf „ungeklärt“ buchen.
3. **OP-Liste:** RE-2026-00005 ist ausgeglichen (Ausgleichshistorie im OP).
4. **Mahnwesen → Vorschlag:** Stichtag heute ergibt eine Mahnung an Autoteile Weber (Stufe 1. Mahnung, Zinsen
   nach § 288 BGB, 5 € Gebühr) → PDF ansehen → Lauf ausführen.
5. **Eingangsrechnungen → SH-RE-2026-4471:** „Prüfen“ (gegen Wareneingang WEB-2026-00001) → „Buchen“. Danach ist
   das WE/RE-Konto ausgeglichen.
6. **Auswertungen:** Bilanz und GuV 2026, UStVA 11/2026 und DATEV-Export (Zeitraum wählen), jeweils als PDF oder CSV.

---

## Phase 5: Vertrieb und Versand

Neue Module (Registry `erp_modul`, Rechte getrennt): **vertrieb** (CRM, Angebote, Aufträge, Lieferscheine,
Rechnungen), **edi** (EDIFACT), **shopapi** (Onlineshop-Schnittstelle), **versand** (Touren, Fahrzeuge, LVS).

### Funktionen
- **CRM** (Menü **Vertrieb**): Leads mit Status Neu → Qualifiziert → Angebot → Gewonnen/Verloren, Zuständiger,
  Umwandlung in Kunde (Geschäftspartner mit Kundennummer aus dem Nummernkreis), Aktivitäten (Anruf, Besuch,
  E-Mail, Notiz) mit Wiedervorlage, Verkaufschancen mit Wert und Wahrscheinlichkeit, Pipeline-Übersicht.
- **Verkaufsprozess:** Angebot (Beleg) → Auftrag mit Auftragsbestätigung (AB-Beleg, festgeschrieben) →
  Lieferschein(e) mit **Teillieferungen** → Rechnung je Lieferschein oder **Sammelrechnung** → Gutschrift/Storno.
  Rechnungen sind normale Belege: Festschreibung, GoBD-Hash und die Fibu-Automatikbuchung inkl. OP laufen
  unverändert über das Event `beleg.festgeschrieben`.
- **Kundenpreise:** kundenspezifische Preise und einfache Mengenstaffeln (Preis oder Rabatt %), je Kunde oder
  für alle Kunden; Liefertermine je Position.
- **Verfügbarkeitsprüfung** gegen freien Lagerbestand mit Hinweis auf Fertigungsbedarf; optional
  Fertigungsauftrag direkt aus der Auftragsposition.
- **Lieferschein buchen** erzeugt den Lagerabgang chargengenau (FIFO-Vorschlag oder Charge aus LVS-Rückmeldung)
  über das bestehende Lagerjournal.
- **E-Rechnung:** ZUGFeRD 2.x / Factur-X Profil EN 16931 (PDF/A-3b mit eingebettetem `factur-x.xml`) und
  **XRechnung** (UBL 2.1 bzw. CII, Leitweg-ID aus dem Partnerstamm). Prüfung gegen die offiziellen XSD und
  eigene Summenregeln (BR-CO-10/13/14/15). Download auf der Rechnungsseite.
- **Shop-API** (`/api/v1/shop/…`): Artikel und Bestände lesen, Bestellung anlegen (Kunde wird per E-Mail/Name
  gefunden oder angelegt), Statusabfrage mit Versandinformation; Auth per Token je Shop
  (`Authorization: Shop <token>`), **Idempotenz** über die externe Bestellnummer (201 neu, 200 Wiederholung).
- **EDIFACT D.96A:** Import ORDERS → Kundenauftrag; Export ORDRSP (aus AB), DESADV (aus Lieferschein) und
  INVOIC (aus Rechnung). Partner mit GLN/ILN und Kundenartikelnummern-Zuordnung, Nachrichten-Eingang/-Ausgang
  mit Status und Fehlerprotokoll (Menü **Vertrieb → EDI**).
- **Versand** (Menü **Versand**): Regionen (PLZ-Bereiche, Liefertage, Sortierung nach PLZ oder Entfernung über
  hinterlegte Geokoordinaten – kein externer Dienst), Fahrzeuge mit Gewichts-/Palettenkapazität,
  automatische **Tourenbildung** aus gebuchten Lieferscheinen mit Auslastungsprüfung, Stopp-Reihenfolge,
  Versandstatus (Geplant → Freigegeben → Unterwegs → Zugestellt), **Tourenliste/Ladeliste als PDF**.
- **LVS-Schnittstelle** (Adapter): Export von Kommissionieraufträgen als CSV/JSON, Import von Rückmeldungen
  (kommissionierte Mengen, Chargen, Packstücke) per Datei oder REST, Protokoll je Import.
- **Dashboards:** Vertrieb (Pipeline, offene Aufträge, Lieferrückstand, Umsatz Monat), Versand (Touren heute/
  morgen, Auslastung); Kacheln auf der Startseite.

### Shops & Marktplätze (Feature 1, Menü **Vertrieb → Marktplätze**, `/marktplaetze/`)
Aktive Anbindung externer Verkaufskanäle – das ERP holt Bestellungen ab und meldet Bestand und Versand zurück.
Die bestehende Shop-API (`/api/v1/shop/…`, Push durch den Shop) bleibt unverändert.
- **Verkaufskanäle** vom Typ **Shopify** (Admin-REST-API, Vorgabe 2024-10, GraphQL für die SKU-Suche),
  **Amazon** (Selling Partner API, Login with Amazon), **eBay** (Sell Fulfillment/Inventory API, OAuth) und
  **generisch REST** (eigene Schnittstelle, Bearer-Token). Je Kanal: Standardkunde (Sammelkunde), Lager,
  Versandartikel, Preise brutto/netto, automatische Bestätigung, Bestandspuffer, Versanddienstleister und
  Abrufintervalle (Vorgabe Bestellungen 15 min, Bestand 60 min). **Verbindung testen** und **Jetzt
  synchronisieren** direkt in der Kanalmaske.
- **Zugangsdaten** werden verschlüsselt gespeichert (wie Postfach-Passwörter, Schlüssel `ERP_MAIL_SCHLUESSEL`)
  oder – empfohlen – aus Umgebungsvariablen `<PRÄFIX>_TOKEN`, `_CLIENT_SECRET`, `_WEBHOOK_SECRET` gelesen;
  in Oberfläche, API und Änderungsprotokoll erscheinen sie nur maskiert.
- **Artikel-Zuordnung** je Kanal (SKU/Listing-ID ↔ Artikel); eine SKU, die einer Artikelnummer entspricht, wird
  automatisch zugeordnet. Unbekannte SKUs, inaktive Artikel, fehlender Versandartikel, Fremdwährung und
  unvollständige Daten werden zu **Klärfällen**; nach Zuordnung wird die Bestellung erneut verarbeitet.
- **Bestellimport** → Kundenauftrag (Quelle **Marktplatz**), **idempotent** über die externe Bestell-ID (keine
  Dubletten, auch bei Webhook + Abruf). Kunde: Sammelkunde, sonst Suche per E-Mail bzw. Name+PLZ, sonst neuer
  Gastkunde mit Adresse. Bruttopreise werden je Steuersatz in Netto umgerechnet, Rabatte als Positionsrabatt,
  Versandkosten als Position mit dem Versandartikel, Marktplatzgebühren nur dokumentiert (nicht gebucht).
  Unbezahlte Bestellungen und Amazon-FBA werden nicht importiert; Stornos nach dem Import werden Klärfälle.
- **Bestandsabgleich:** gemeldet wird freier Bestand (verfügbar − Reservierungen − Puffer, nie negativ), nur bei
  Änderung. **Versandmeldung:** beim Buchen eines Lieferscheins zu einem Marktplatz-Auftrag wird die Meldung
  vorgemerkt und mit Trackingnummer an den Kanal übertragen (Trackingnummer in der Liste **Versand** nachtragbar).
- **Synchronisation über die Job-Queue:** Zeitplan „Marktplätze & Shops synchronisieren“ (alle 5 min) stößt je
  fälligem Kanal Abruf, Bestand und Versand an; 429/5xx werden mit Wartezeit bis zu 3-mal sofort und danach
  über den Job-Backoff wiederholt, 401/403 brechen sofort ab. Jeder Lauf erscheint im **Protokoll** mit deutschen
  Meldungen.
- **Shopify-Webhook** `/marktplaetze/webhook/shopify/<kanal-id>/` mit HMAC-SHA256-Prüfung
  (`X-Shopify-Hmac-Sha256`); ungültige Signaturen werden mit 401 abgewiesen.
- **REST-API** `/api/v1/marktplaetze/{kanaele,zuordnungen,bestellungen,laeufe,klaerfaelle,versandmeldungen}/`
  nach den Standardkonventionen (Seiten, Filter, Sortierung), Aktionen `testen`/`synchronisieren`.
- Dashboard-Widget **„Shop-Sync-Status“**, Hilfeseite `hilfe/marktplaetze.md`, mobile Darstellung (Spalten unter
  768 px ausgeblendet). Rechte über das Modul **shopapi** (siehe Tabelle).

### Rechte (Standardrollen)
| Profil | vertrieb | edi | shopapi | versand |
|---|---|---|---|---|
| Vertrieb | alle | alle | lesen/anlegen/ändern | lesen |
| Lager | lesen | – | – | alle |
| Gast | lesen | lesen | lesen | lesen |
| Admin | alle | alle | alle | alle |

### Demodaten (`python manage.py erp_demodaten`)
5 Leads in allen Status inkl. Aktivitäten/Wiedervorlagen und Verkaufschancen; Kundenpreise; Aufträge
VA-…-1 (aus Angebot, geliefert und berechnet), VA-…-2 (Müller, Teillieferung + Restlieferschein in der
Kommissionierung beim LVS), VA-…-3 (Fertigungsbedarf), VA-…-4 (aus der **Shop-API**, Neukunde „Werkstatt
Keller“), VA-…-5 (aus **EDIFACT** `docs/beispiele/orders_demo.edi`, Autoteile Weber AG, mit ORDRSP, DESADV,
INVOIC); drei Fahrzeuge, drei Regionen (Stuttgart, Neckar, Bayern) und Touren in mehreren Status;
festgeschriebene Rechnungen RE-2026-00006 bis -00008 mit OP in der Fibu.

### Demo-Ablauf (Login `vertrieb` / `Demo!2026`, Versand mit `lager` / `Demo!2026`)
1. **Vertrieb → Pipeline:** Lead „Kunststofftechnik Rems GmbH“ öffnen, Aktivität erfassen, qualifizieren, in Kunde umwandeln.
2. **Angebote → Neu** für den neuen Kunden, Positionen erfassen (Kundenpreise werden vorgeschlagen), Angebot
   übernehmen → Auftrag; im Auftrag **Verfügbarkeit** prüfen und **bestätigen** (AB-PDF).
3. **Lieferschein erzeugen** (Teilmenge möglich) → **buchen** (Lagerabgang chargengenau).
4. **Versand → Touren bilden** für das Lieferdatum → Tour freigeben, Ladeliste als PDF.
5. **Rechnung erzeugen** (oder Sammelrechnung über mehrere Lieferscheine) → **festschreiben** → ZUGFeRD-PDF und
   XRechnung herunterladen; in **Fibu → Offene Posten** erscheint der Debitoren-OP.
6. **Vertrieb → EDI:** `docs/beispiele/orders_demo.edi` hochladen → Auftrag entsteht; INVOIC aus einer Rechnung
   erzeugen und herunterladen.

Beispiel-PDFs (frisch aus den Demodaten erzeugt): `docs/beispiel_pdfs/` – `rechnung_zugferd.pdf`,
`lieferschein.pdf`, `tourenliste.pdf`, `mahnung.pdf`.

### API-Beispiele (curl)
```bash
# Shop-API – Demo-Token (nur für die Demo! In Produktion je Shop einen eigenen Token hinterlegen, Vertrieb → Shops)
SHOP="Authorization: Shop shop_demo_musterwerk_2026"
curl -H "$SHOP" localhost:3000/api/v1/shop/artikel/
curl -H "$SHOP" localhost:3000/api/v1/shop/bestaende/
curl -X POST -H "$SHOP" -H "Content-Type: application/json" localhost:3000/api/v1/shop/bestellungen/ -d '{
  "externe_nummer": "WEB-100777",
  "kunde": {"name": "Metallbau Beispiel GmbH", "strasse": "Hauptstr. 1", "plz": "70173", "ort": "Stuttgart",
            "email": "einkauf@metallbau-beispiel.de"},
  "positionen": [{"artikelnummer": "F-5000", "menge": "10"}]
}'   # 201 = angelegt; gleicher Aufruf erneut → 200 mit demselben Auftrag (idempotent)
curl -H "$SHOP" localhost:3000/api/v1/shop/bestellungen/WEB-100777/   # Status + Versandinformation

# Interne API (Token wie oben unter „REST-API“)
curl -H "Authorization: Token $TOKEN" localhost:3000/api/v1/vertrieb/auftraege/
curl -H "Authorization: Token $TOKEN" localhost:3000/api/v1/vertrieb/auftraege/1/verfuegbarkeit/
curl -X POST -H "Authorization: Token $TOKEN" -F datei=@docs/beispiele/orders_demo.edi \
     localhost:3000/api/v1/edi/nachrichten/orders/
curl -X POST -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
     localhost:3000/api/v1/versand/touren/bilden/ -d '{"datum": "2026-11-24"}'
curl -H "Authorization: Token $TOKEN" "localhost:3000/api/v1/versand/lvs/kommissionierauftraege/?format=CSV"
curl -X POST -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
     localhost:3000/api/v1/versand/lvs/rueckmeldungen/ -d '{"buchen": false, "rueckmeldungen": [
  {"referenz": "<Kommissionier-Referenz>", "positionen": [{"position_id": 1, "menge": "20",
   "charge": "FC-…", "packstueck": "PAL-1"}]}]}'
```
OpenAPI-Schema: `/api/v1/schema/`, Swagger-UI: `/api/v1/docs/`, ReDoc: `/api/v1/redoc/`.

### REST-API-Konventionen: Seiten, Filter, Suche, Sortierung (Feature 19)
Alle Listen der internen API (`/api/v1/...`) verhalten sich gleich (Umsetzung: `apps/core/api_standard.py`):

| Parameter | Bedeutung | Beispiel |
|---|---|---|
| `seite` (Alias `page`) | Seitennummer ab 1, `letzte` für die letzte Seite | `?seite=3` |
| `seitengroesse` (Alias `page_size`) | Einträge je Seite, Standard 50, höchstens 500 (größere Werte werden gekappt) | `?seitengroesse=200` |
| Filter je Endpunkt | z. B. `status`, `partner`, `datum_von`, `datum_bis`; Auswahlfelder und IDs auch mehrfach mit Komma | `?status=ENTWURF,FREIGEGEBEN` |
| `q` | Suche (enthält, ohne Groß-/Kleinschreibung) über die Hauptfelder; im DMS Volltextsuche | `?q=müller` |
| `sortierung` (Alias `ordering`) | Komma-getrennt, `-` für absteigend, nur freigegebene Felder | `?sortierung=-belegdatum,nummer` |

Antwort (bisherige Felder unverändert, neu `seite`, `seiten`, `seitengroesse`):
```json
{"count": 125, "next": "…/api/v1/belege/?seite=2", "previous": null,
 "seite": 1, "seiten": 3, "seitengroesse": 50, "results": [ … ]}
```
- **Werte werden geprüft.** Ungültige Parameter liefern HTTP 400 mit einer deutschen Meldung je Parameter, z. B.
  `{"datum_von": ["Ungültiges Datum „31.12.2026“ – erwartet JJJJ-MM-TT."], "status": ["Ungültiger Wert „FOO“ – zulässig: …"]}`.
  Eine Seite außerhalb des Bereichs liefert 404 (`{"detail": "Seite „9“ gibt es nicht."}`).
- Datumswerte immer `JJJJ-MM-TT`; Ja/Nein-Filter akzeptieren `ja/nein`, `1/0`, `true/false`.
- Unbekannte Parameter werden ignoriert. Filter und Sortierung gelten nur für Listen, nicht für Detailabrufe.
- Die Reihenfolge ist stabil: Der Primärschlüssel wird immer als letztes Sortierkriterium angehängt, damit beim
  Blättern keine Einträge doppelt erscheinen oder fehlen.
- Welche Filter und Sortierfelder ein Endpunkt kennt, steht in Swagger-UI (`/api/v1/docs/`) bei jedem List-Aufruf.
- **Rückwärtskompatibel:** Alle bisherigen Parameter (`belegart`, `status`, `lieferant`, `art`, `offen=1`, `von`/`bis`
  im Buchungsjournal, `datum_von`/`datum_bis` im DMS usw.) gelten weiter. Strenger als vorher: Ungültige Werte
  (z. B. `?status=foo`) ergeben jetzt 400 statt einer leeren Liste; `offen=0` bei offenen Posten filtert jetzt auf
  ausgeglichene Posten (vorher ohne Wirkung).
- **Ausnahmen:** Die Shop-API `GET /api/v1/shop/bestellungen/` (höchstens 200 Einträge) und `/api/v1/shop/bestaende/`
  bleiben unverändert als einfache Liste, damit angebundene Shops nicht angepasst werden müssen. `/api/v1/shop/artikel/`
  ist wie bisher seitenweise. Berichte (`/api/v1/berichte/<code>/`) haben eigene Parameter.

```bash
curl -H "Authorization: Token $TOKEN" "localhost:3000/api/v1/belege/?belegart=RECHNUNG&datum_von=2026-11-01&sortierung=-nummer&seitengroesse=100"
curl -H "Authorization: Token $TOKEN" "localhost:3000/api/v1/offene-posten/?art=D&offen=ja&faellig_bis=2026-12-31"
```

### EDI-Hinweise
- Unterstützt: EDIFACT **D.96A**, UNA/UNB-Syntax UNOC, Segmente u. a. BGM, DTM, NAD (GLN), LIN (EAN), PIA
  (Kundenartikelnummer), QTY, PRI. Zuordnung des Kunden über die GLN aus NAD+BY im **EDI-Partner** (Demo:
  Autoteile Weber AG, GLN `4298765000007`), Artikel über EAN oder Kundenartikelnummer (Demo: `WEB-LB200`,
  `WEB-AE1`).
- Fehlerhafte Nachrichten (unbekannter Partner/Artikel, Syntaxfehler) werden mit Status **Fehler** und
  Fehlerprotokoll gespeichert, es entsteht kein Auftrag. Doppelte Bestellnummern werden abgewiesen.
- Ausgehende Nachrichten (ORDRSP/DESADV/INVOIC) haben Status **Erzeugt** und werden heruntergeladen; „als
  übertragen markieren“ setzt **Übertragen**. Eine echte Übertragungsstrecke (AS2, X.400, SFTP, Clearingstelle)
  ist **nicht** enthalten – dafür gibt es eine Adapter-Klasse als Einstiegspunkt.

---

## SEPA-Zahlungsverkehr (`apps/fibu_sepa`, Menü **SEPA**)

- **Mandate:** Lastschriftmandate je Kunde (CORE/B2B, einmalig/wiederkehrend), Mandatsreferenz automatisch,
  Sequenz FRST/RCUR/FNAL/OOFF wird selbst bestimmt, Verfall nach 36 Monaten ohne Einzug.
- **Zahlungsläufe:** Überweisungsvorschlag aus fälligen Eingangsrechnungen (mit Skonto) und Lastschriftvorschlag aus
  offenen Ausgangsrechnungen von Kunden mit gültigem Mandat → Freigabe (Recht „freigeben“) → Export als
  pain.001.001.09 bzw. pain.008.001.08 (XSD-geprüft) zum Hochladen ins Online-Banking. Der Export bucht gegen
  Geldtransit (1360 SKR03 / 1460 SKR04); danach ist der Lauf gesperrt (auch per DB-Trigger), Korrektur nur per Storno.
- **Kontoauszug:** Beim CAMT-Import wird die Sammelbuchung über die Referenz erkannt und gegen Geldtransit
  abgeglichen. Rücklastschriften öffnen den Debitoren-OP wieder (Mahnwesen), buchen die Gebühr und sperren je
  nach Rückgabegrund das Mandat.
- **Rechnungen:** Bei gültigem Mandat steht die Vorabankündigung (Einzugsdatum, maskierte IBAN, Mandatsreferenz,
  Gläubiger-ID) auf dem PDF; ZUGFeRD/XRechnung enthalten Zahlungsart 59.
- **Voraussetzungen:** Gläubiger-ID in den Firmendaten (Demo: DE98ZZZ09999999999), IBAN/BIC beim Partner.
- **Grenzen:** keine EBICS/FinTS-Direktübertragung; vor dem Echtbetrieb einen Testlauf mit der Hausbank machen.

## Phase 6: Reporting

Menü **Reporting** (`apps/reporting`, Recht `reporting`). Ein Bericht ist nur sichtbar, wenn der Benutzer
**`reporting.lesen` und Leserecht auf das Quellmodul** des Berichts hat (z. B. `fibu` für OP-Berichte). Reporting
liest ausschließlich über Querysets/Services der Module und schreibt nur in die eigene Tabelle `Berichtsvariante`.

### Berichtsliste (34 Standardberichte)
| Modul | Berichte (Code) |
|---|---|
| Vertrieb | Umsatz nach Monat/Kunde/Artikel/Vertriebsmitarbeiter (`vertrieb.umsatz_*`), Auftragsbestand, Lieferrückstand, Angebotserfolgsquote, ABC-Analyse Kunden |
| Einkauf | Einkaufsvolumen nach Lieferant/Artikelart, offene Bestellungen, Liefertreue Lieferanten (termin-/mengengerecht) |
| Lager | Bestandswert nach Artikelart/Lagerort, Meldebestands-Unterschreitungen, Lagerumschlag/Reichweite, Ladenhüter (keine Bewegung seit X Tagen), Chargen mit MHD-Ablauf, gesperrte Chargen/Seriennummern |
| Produktion / Akkord | Leistungsgrad je Mitarbeiter (Recht `akkord`) und je Arbeitsplatz, Ausschussquote nach Artikel/Grund, Nachkalkulation Soll/Ist je Auftrag, Auslastung der Arbeitsplätze Plan/Ist (Kapazität aus Schichtmodell, Betriebskalender und Ausfallzeiten) |
| Fibu | Offene Posten Debitoren/Kreditoren mit Altersstruktur (nicht fällig/0–30/31–60/61–90/>90 Tage), Liquiditätsübersicht (Bank + erwartete Ein-/Auszahlungen aus OPs), GuV-Monatsvergleich, Deckungsbeitrag einfach (Umsatz − Durchschnitts-EK) |
| Versand | Touren je Region, Fahrzeugauslastung, Liefertreue gegenüber Kunden |
| Lieferantenqualität | Lieferanten-Scorecard mit Klassen (`qualitaet.scorecard`), Abweichungen nach Lieferant und Art inkl. Kosten/Gutschrift (`qualitaet.abweichungen`) |
| Anlagen | Anlagenspiegel je Klasse (`anlagen.spiegel`), AfA-Vorschau bis Stichtag (`anlagen.afa_vorschau`), Investitionsplan Plan/Ist (`anlagen.investitionsplan`) |

Umsatz = festgeschriebene Rechnungen netto abzüglich festgeschriebener Gutschriften (Belegdatum im Zeitraum).
Filter je Bericht: Zeitraum, Stichtag, Kunde, Lieferant, Artikel, Artikelart, Kostenstelle, Tage, Gruppierung.

**Management-Cockpit** (`/reporting/cockpit/`): KPI-Kacheln (Umsatz Monat/Jahr mit Vorjahresvergleich,
Auftragseingang, Auftragsbestand, Lagerwert, offene Forderungen/Verbindlichkeiten, überfällige Forderungen,
Liquidität, Leistungsgrad und Ausschussquote der letzten 30 Tage) und Diagramme (Chart.js per CDN:
Umsatz 12 Monate, Top-10-Kunden, OP-Altersstruktur) – jeweils nur für Module, auf die der Benutzer Leserecht hat.

**Berichtsvarianten**: Auf jeder Berichtsseite lassen sich die aktuellen Filter unter einem Namen speichern
(je Benutzer); als „Favorit" markierte Varianten erscheinen im Dashboard und im Cockpit.

**Globale Suche** in der Kopfzeile: Artikel, Geschäftspartner, Belegnummern, Kundenaufträge, Bestellungen und
Fertigungsaufträge – je nach Leserecht.

### Exporte
Jede Berichtsseite bietet Excel, CSV und PDF (URL-Parameter `?format=xlsx|csv|pdf`, Filter bleiben erhalten):
- **Excel (.xlsx, openpyxl)**: Titel, Mandant/Erstellzeit und Filterangaben im Kopf, formatierte Kopfzeile,
  deutsche Zahlenformate (`#.##0,00 €`), Summenzeile als `=SUMME()`-Formel, Autofilter, fixierte Kopfzeile.
- **CSV**: Semikolon, UTF-8 mit BOM (öffnet direkt in Excel), deutsche Zahlen ohne Einheit, Summenzeile.
- **PDF**: WeasyPrint über `templates/reporting/pdf/bericht.html`; Berichte mit mehr als 7 Spalten im Querformat.

Beispiele: [docs/beispiel_berichte/umsatz_nach_kunde.xlsx](docs/beispiel_berichte/umsatz_nach_kunde.xlsx),
[docs/beispiel_berichte/op_altersstruktur.pdf](docs/beispiel_berichte/op_altersstruktur.pdf).

**REST-API**: `GET /api/v1/berichte/` (sichtbare Berichte mit Filtern und Spalten) und
`GET /api/v1/berichte/<code>/?von=2026-01-01&bis=2026-12-31&kunde=<id>` (Zeilen, Summen, Hinweise als JSON;
403 ohne Recht, 404 unbekannt, 400 bei ungültigen Filtern).

### Eigene Berichte registrieren (Entwickleranleitung)
In einer Datei `berichte.py` der jeweiligen App (wird beim Start automatisch geladen):

```python
from decimal import Decimal
from apps.reporting.registry import Spalte, bericht

@bericht("lager.mein_bericht", "Mein Bericht", modul="lager",          # modul = Recht des Quellmoduls
         filter=["stichtag", "artikel"],                                 # Namen aus apps/reporting/filter.py
         spalten=[Spalte("artikel", "Artikel"),
                  Spalte("wert", "Wert", "geld", summe=True)],           # Typen: text/zahl/menge/geld/prozent/datum/stunden
         beschreibung="Kurzbeschreibung für die Berichtsliste",
         diagramm={"typ": "bar", "label": "artikel", "wert": "wert"})   # optional
def mein_bericht(f):  # f = bereinigte Filterwerte (Standardwerte bereits gesetzt)
    return [{"artikel": "F-5000", "wert": Decimal("12.50")}]
    # oder {"zeilen": [...], "summen_extra": {"quote": ...}, "hinweise": ["..."]}
```
Neue Filtertypen werden in `FILTER` (`apps/reporting/filter.py`) ergänzt. Summen bildet die Registry aus
Spalten mit `summe=True`; abgeleitete Summen (Quoten) liefert die Funktion über `summen_extra`.
Export, Web-Ansicht, Varianten und API funktionieren dann ohne weiteren Code.

### Kennzahlenbibliothek (P6 / Feature A1, `apps/kennzahlen`, Menü **Kennzahlen**)
Zentrale, nachvollziehbare Produktionskennzahlen als gemeinsame Grundlage für Cockpit, Berichte und Dashboards:
**Auftragsfortschritt**, **Ausschussquote**, **Termintreue**, **Durchlaufzeit**. Jede Kennzahl ist mit Formel,
Datenquelle, Einheit, unterstützten Filtern (Zeitraum, Arbeitsplatz/Produktionslinie, Artikel, Auftrag),
Mindestdatenbasis und Aktualität registriert. Jedes Ergebnis trägt Wert, Datenstand und Status
(gültig / zu wenig Daten / veraltet / Fehler) – fehlende Daten werden nie als 0 ausgegeben; gleiche Filter und
gleicher Datenstand liefern identische Ergebnisse. Management-Cockpit (Ausschussquote) und Bericht
`produktion.ausschuss` rechnen über die Bibliothek.

- Seite `/kennzahlen/`: Definitionen und Probeberechnung mit Filtern (Recht `kennzahlen` *lesen*).
- REST: `GET /api/v1/kennzahlen/?von=2026-11-01&bis=2026-11-30&arbeitsplatz=<id>` (paginiert) und
  `GET /api/v1/kennzahlen/<schluessel>/`.
- Keine personenbezogenen Kennzahlen (Leistungsgrad bleibt bei Akkord).
- Bestandsanalyse, Definitionen und Entwickleranleitung (neue Kennzahl registrieren, testen, Rechte):
  [docs/Kennzahlen.md](docs/Kennzahlen.md).

### Produktions-Dashboards / Hallenmonitor (P6 / Feature A2, `apps/hallenmonitor`, Menü **Produktions-Dashboards**)
Konfigurierbare Vollbild-Monitore je Produktionslinie für die Halle – ohne Maschinenanbindung, rein aus ERP-Daten:
laufender und nächster Fertigungsauftrag mit Soll/Ist und Fortschritt, Materialverfügbarkeit, Kennzahlen aus der
Kennzahlenbibliothek (A1, keine eigene Berechnung), Arbeitsanweisungen, fällige Prüfmittel und Wartungen.

- Linien (`/hallenmonitor/linien/`) fassen Arbeitsplätze zusammen; je Linie beliebig viele Monitore.
- Konfiguration im Browser: Widgets, Reihenfolge/Breite, Filter, Schwellen, Aktualisierungsintervall; Entwurf →
  Vorschau → Freigabe, jede Freigabe als unveränderliche Version, Rückkehr zur letzten Freigabe; Vorlagen je Linie.
- Anzeige `/hallenmonitor/anzeige/<schluessel>/`: Vollbild mit Datenstand je Widget, sichtbarem
  Aktualisierungsfehler (letzter Stand bleibt stehen) und „keine Daten“ statt 0.
- Keine personenbezogenen Daten (keine Namen, kein Leistungsgrad); Profil **Hallenmonitor** für Kiosk-Benutzer.
- Rechte-Modul `hallenmonitor` (lesen = anzeigen, aendern = konfigurieren, freigeben = freigeben/wiederherstellen);
  Widgets, deren Quellmodul der Benutzer nicht lesen darf, werden ausgeblendet.
- Neue Widgets registrieren: [docs/Dashboards.md](docs/Dashboards.md); Hilfe: `hilfe/hallenmonitor.md`;
  Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 49.

### Schichtübergabebuch (P6 / Feature A3, `apps/schichtbuch`, Menü **Schichtübergabebuch**)

Strukturierte Übergabe offener Punkte, Störungen und Besonderheiten an die Folgeschicht – je Produktionslinie (aus
A2), Arbeitsplatz oder Schicht.

- Einträge mit Kategorie (Störung, Material, Qualität, offene Aufgabe, Information), Zuständigkeit,
  Bearbeitungsstatus und optionaler Lesebestätigung; Verknüpfung zu Fertigungsaufträgen, Wartungsaufträgen und
  Störmeldungen.
- Entwurf → Freigabe mit Nummer `SB-JJJJ-xxxxx`; danach unveränderlich (GoBD-analog, Datenbank-Trigger mit
  SHA-256-Prüfsumme). Korrekturen als neue Version mit Verweis auf den Vorgänger und Korrekturgrund.
- Status-, Zuständigkeits- und Lesebestätigungsänderungen sowie Kommentare im unveränderlichen Verlauf.
- Schichtübergabe (`SU-JJJJ-xxxxx`): offene und seit der letzten Übergabe erledigte Punkte werden festgeschrieben,
  Folgeschicht automatisch bestimmt, Übernahme durch die Folgeschicht bestätigt.
- Sichtbarkeit: Schichtleitung (Recht `freigeben`) sieht alle Linien, alle anderen ihre Linien (Linienzuordnungen),
  linienlose sowie eigene und zugewiesene Punkte. Keine Auswertungen je Person.
- Standardschichten Früh/Spät/Nacht (06/14/22 Uhr), pflegbar; `erp_pruefen` prüft Trigger und Prüfsummen.
- Entwicklerdoku: [docs/Schichtbuch.md](docs/Schichtbuch.md); Hilfe: `hilfe/schichtuebergabebuch.md`;
  Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 50.

### Produktions-Engpassradar (P6 / Feature A4, `apps/engpassradar`, Menü **Engpassradar**)

Gefährdete Fertigungsaufträge früh erkennen – mit Ursache, Datenquelle und Datenstand, nur lesend.

- Prüfregeln für **Material** (freier Bestand gegen kumulierten Bedarf, Bestellungen rechtzeitig/zu spät/überfällig,
  Unteraufträge), **Kapazität** (Überlast > 100 % bzw. keine Kapazität an Belegungstagen, Ausfallzeit als Ursache,
  offene Störmeldungen), **Freigabe** (Entwurf kurz vor Start, offene Änderungsanträge) und **Termin** (Endtermin,
  geplantes Ende, Kundenliefertermin, Puffer, Planrückstand).
- Filter Zeitraum, Linie (A2), Auftrag/Erzeugnis, Ursache, Schwere, „Nur meine Aufträge“; Verweise auf die
  Datenquellen nur bei Leserecht im Zielmodul.
- Unvollständige und veraltete Daten werden gekennzeichnet, fehlende Werte nie als 0 gewertet; keine Personendaten.
- Keine Tabellen/Migrationen; konstante Abfragezahl (≤ 15 je Seite), Ergebnis-Cache 120 s mit „Neu berechnen“.
- Entwicklerdoku: [docs/Engpassradar.md](docs/Engpassradar.md); Hilfe: `hilfe/engpassradar.md`;
  Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 51.

### Materialbereitstellung (P6 / Feature A5, `apps/materialbereitstellung`, Menü **Materialbereitstellung**)

Material freigegebener Fertigungsaufträge transparent an Linie/Arbeitsplatz bereitstellen und quittieren.

- **Bereitstelllisten** je Fertigungsauftrag aus dem offenen Auftragsmaterial (Stückliste), Nummernkreis
  `BEREITSTELLUNG` (`BS-…`), Bedarfstermin und Bereitstellort werden vorgeschlagen (Arbeitsplatz/Linie des ersten
  Arbeitsgangs, geplanter Start); Status Offen → In Kommissionierung → Bereitgestellt → Quittiert (bzw. Storniert).
- **Kommissionierung** als Umbuchung im bestehenden Lager (FEFO-Quellen, Barcode-Scan der Charge, gesperrte und
  abgelaufene Chargen ausgeschlossen); **Verbrauch** über die Materialentnahme der Produktion, **Rücklagerung**
  ins Lager – Lagerjournal, Inventursperre und Chargenrückverfolgung bleiben unverändert wirksam.
- **Fehlteilübersicht** je Auftrag (Fehlmenge, frei im Lager, echter Fehlbestand); **Quittierung** durch Produktion
  oder Lager mit Abweichungsanzeige, Bemerkungspflicht und SHA-256-Prüfsumme; PDF-Bereitstellliste mit Barcodes.
- GoBD: 3 PostgreSQL-Trigger (quittierte/stornierte Listen unveränderlich, Bereitstelljournal nur fortschreibbar),
  `erp_pruefen` gleicht Prüfsummen und Bereitstell- mit Lagerjournal ab; keine Auswertungen je Person.
- Entwicklerdoku: [docs/Materialbereitstellung.md](docs/Materialbereitstellung.md); Hilfe:
  `hilfe/materialbereitstellung.md`; Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 59.

### KI-Anbieteranbindung (P6 / Feature B1, `apps/ki`, Menü **KI-Anbindung**)

Gemeinsame, abschaltbare Anbindung von Sprachmodellen – Grundlage für spätere KI-Funktionen (B2–B4). Das ERP
funktioniert ohne KI vollständig.

- Adapter für **Ollama** (lokal), **OpenAI** bzw. OpenAI-kompatible Server und **Azure OpenAI** hinter einer
  gemeinsamen Schnittstelle (`apps.ki.dienste.anfragen`).
- Administration: Anbieter anlegen, **Verbindungstest**, **Freigabe nur nach erfolgreichem Test**, Deaktivieren;
  geänderte Verbindungsdaten heben die Freigabe auf. API-Schlüssel verschlüsselt in der DB (`ERP_KI_SCHLUESSEL`,
  analog E-Mail-Modul) oder per Umgebungsvariable; nie im Formular, Log oder Audit-Log sichtbar.
- Je Anbieter freigegebene **Datenkategorien** (Hilfe, Artikel, Produktion, Lager, Belege, Partner, Finanzen,
  Personal, Dokumente); personenbezogene Kategorien extern nur mit geprüfter Auftragsverarbeitung, Personaldaten
  nur lokal. Nicht freigegebene Anfragen werden abgelehnt und protokolliert.
- Unveränderliches **Übermittlungsprotokoll** (DB-Trigger, nur Metadaten und SHA-256, nie Inhalte).
- Ausfallsicherheit: kurze Zeitlimits, Störungssperre 60 s, Fehler nur als `KiFehler`; Notschalter `ERP_KI_AKTIV=0`.
- Rechte: Administrator alle, Leitung lesen; 45 Tests (alle Anbieter gemockt).
- Entwicklerdoku: [docs/KI.md](docs/KI.md); Hilfe: `hilfe/ki.md`;
  Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 52.

### Lesender KI-Assistent (P6 / Feature B2, `apps/assistent`, Menü **KI-Assistent**)

Fragen in natürlicher Sprache zur Hilfe und zu ERP-Daten, die der Benutzer ohnehin lesen darf – z. B. „Wie lege ich
eine Retoure an?“, „Welche Aufträge der Linie L1 sind wegen fehlendem Material gefährdet?“, „Erkläre die Abweichung
zwischen Vor- und Nachkalkulation von FA-…“.

- **Rein lesend:** keine Buchungen, Statuswechsel oder Freigaben, keine freie SQL; Quellen werden nach festen Regeln
  über das ORM gesammelt (auf PostgreSQL in einer schreibgeschützten Transaktion).
- **Rechte strikt:** Quellen (Hilfe, Artikel/Bestand, Fertigungs-/Kunden-/Bestellaufträge, Retouren, Kalkulation
  mit Soll/Ist, Engpassradar A4, Kennzahlen A1) nur aus Modulen mit Leserecht; Verweise nur bei Zielrecht.
- **Quellen und Datenstand:** jede Aussage mit Verweis [Qn] auf den Datensatz; nicht belegte Absätze und ungültige
  Verweise werden gekennzeichnet; ohne KI-Dienst werden die Quellen angezeigt.
- Übermittlung nur über die KI-Anbindung (B1) an freigegebene Anbieter und nur in freigegebenen Datenkategorien;
  Schutz gegen Prompt-Injection (abgegrenzte Daten, entschärfte Trenner, escaped Ausgabe).
- **Anfrageprotokoll** (unveränderlich, DB-Trigger; Fragetext standardmäßig nur als SHA-256), **Rate-Limit** je
  Benutzer (10/Minute, 200/Tag), Datenschutz-Hinweis mit Anbieter und Verarbeitungsort.
- Rechte-Modul `assistent` (lesen, freigeben = Protokoll aller); 40 Tests (KI gemockt).
- Entwicklerdoku: [docs/KI.md](docs/KI.md), Abschnitt „KI-Assistent (B2)“; Hilfe: `hilfe/assistent.md`;
  Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 53.

### MCP-Schnittstelle (P6 / Feature B3, `apps/mcp`, Menü **MCP-Schnittstelle**)

Externe KI-Clients lesen ausgewählte ERP-Daten über das **Model Context Protocol** (`POST /mcp/api/`, JSON-RPC 2.0,
Bearer-Token je Zugang).

- **Rein lesend:** 7 feste Funktionen (Hilfe, Artikel, Fertigungsauftrag, Kundenauftrag, Bestellung, Engpassradar,
  Kennzahlen) mit strengem Eingabeschema, feste ORM-Abfragen in schreibgeschützter Transaktion, keine freie SQL.
- **Nur Freigegebenes:** je Zugang ausdrücklich freigegebene Funktionen und Datenbereiche; Personal, Finanzen,
  Dokumente/E-Mail und Geschäftspartnerstamm gesperrt; *Belege* nur mit Datenschutzprüfung.
- **Nie mehr als die regulären Rechte:** jeder Zugang gehört einem ERP-Benutzer (kein Superuser), Prüfung von
  Recht *MCP lesen* und Modul-Leserechten bei jeder Anfrage.
- **Widerruf:** pausieren, Token erneuern, endgültig widerrufen (DB-Trigger), Ablaufdatum; Token nur als SHA-256
  gespeichert und einmalig angezeigt.
- Unveränderliches **MCP-Protokoll** (DB-Trigger), Limits je Benutzer, Fehlanmelde-Sperre je IP, erlaubte Netze,
  Origin-Prüfung, Notschalter `ERP_MCP_AKTIV` (Standard aus), Daten als „keine Anweisungen“ gekennzeichnet.
- Rechte-Modul `mcp` (lesen, freigeben = alle Zugänge und gesamtes Protokoll); 47 Tests.
- Entwicklerdoku: [docs/MCP.md](docs/MCP.md); Hilfe: `hilfe/mcp.md`;
  Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 58.

### KI-Entwürfe & freigabepflichtige Aktionen (P6 / Feature B4, `apps/ki_aktionen`, Menü **KI-Entwürfe & Aktionen**)

Ein freigegebener KI-Dienst (B1) erstellt **Vorschläge** für wiederkehrende Aufgaben – die KI entscheidet nichts und
schreibt nie selbst ins ERP.

- **Vier Vorschlagsarten (feste Allowlist):** E-Mail-Entwurf (nur Text/`mailto:`, **kein Versand**),
  Zusammenfassung einer Schichtübergabe und Schichtbuch-Eintrag (jeweils Schichtbuch-**Entwurf**), vorbereiteter
  Änderungsantrag (ECO im Status **Entwurf**). Buchungen, Zahlungen, Bestellungen, Personalentscheidungen und
  Löschungen sind ausgeschlossen.
- **Ablauf:** erzeugen → prüfen/bearbeiten → einreichen (Inhalt per SHA-256 eingefroren) → **ausdrückliche
  Freigabe** mit Anzeige der vollständigen Auswirkungen, Bestätigungshäkchen und **Vier-Augen-Prinzip** →
  Ausführung über den bestehenden Fachservice mit erneuter Rechteprüfung; optional über eine Freigabekette im
  Workflow-Modul (Prozess „KI-Vorschlag freigeben“).
- **Rechte:** *freigeben* plus Fachrecht im Zielmodul; die KI sieht nur Daten, die der Ersteller lesen darf.
  Eingefügte E-Mails/Dokumente gelten als nicht vertrauenswürdig und erweitern keine Rechte.
- Hash-verkettetes, unveränderliches **KI-Aktionsprotokoll** (DB-Trigger, Prüfung in `erp_pruefen`), Limits je
  Benutzer, Schalter `ERP_KI_AKTIONEN_AKTIV` (Standard aus), Ereignisse `ki_aktionen.freigegeben`/`.ausgefuehrt`.
- Nummernkreis `KIVORSCHLAG` (`KV-JJJJ-NNNNN`); 2 PostgreSQL-Trigger; Recht `ki_aktionen`; 38 Tests (KI gemockt).
- Entwicklerdoku: [docs/KI_Aktionen.md](docs/KI_Aktionen.md); Hilfe: `hilfe/ki_aktionen.md`;
  Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 66.

### Personalstammdaten und Vertragsverläufe (P6 / Feature C1, `apps/personal`, Menü **Personal**)

Personalakten zum Mitarbeiterstamm mit historisiertem Vertragsverlauf – nachvollziehbar zu jedem Stichtag.

- **Vertragsstände** mit „gültig ab“, Art und Quelle der Änderung: Beschäftigungszeitraum (Eintritt, Austritt,
  Befristung, Probezeit), Wochenarbeitszeit und Arbeitszeitmodell, Team, Kostenstelle, Tätigkeit, Lohngruppe,
  Stundenlohn oder Monatsgehalt. Entwurf → Freigabe (Nummernkreis `PERSONALVORGANG`, PV-) → unveränderlich
  (DB-Trigger mit Prüfsumme); Korrekturen als neuer Stand.
- **Stichtag und Wissensstand:** gültiger Stand an einem Datum, optional so, wie er zu einem Zeitpunkt bekannt war.
- **Mindestlohnprüfung** gegen `ERP_MINDESTLOHN` (Standard 13,90 €/h, Monatsgehalt umgerechnet); Freigabe darunter
  nur mit Begründung. Die Freigabe gleicht Lohngruppe, Stundenlohn und Aktiv-Kennzeichen in den Mitarbeiterstamm ab.
- **Personalunterlagen** (Nummernkreis `PERSONALUNTERLAGE`, SHA-256, unveränderlich) mit Fristen und
  Aufbewahrungsfrist; Downloads protokolliert; Fristenübersicht (Befristung, Probezeit, Austritt, Unterlagen).
- **Unveränderliches Personalprotokoll** (Hash-Kette, `erp_pruefen`); Mitarbeiterbereich **Meine Personaldaten**.
- Gesonderte Rechte `personal`, `personal_entgelt`, `personal_unterlagen`; Profil *Personalverwaltung*; Personaldaten
  nur für lokale KI-Anbieter; 35 Tests.
- Hilfe: `hilfe/personal.md`; Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 54.

### Qualifikationsmatrix und Unterweisungen (P6 / Feature C2, `apps/qualifikationen`, Menü **Qualifikationen**)

Wer darf wo arbeiten – und was läuft demnächst ab?

- **Katalog** von Qualifikationen, Unterweisungen und Berechtigungen mit Standard-Gültigkeit und Vorlauf
  (Beispielkatalog als Richtwerte); **Anforderungen je Arbeitsplatz** (Pflicht/empfohlen, Mindestanzahl).
- **Matrix** Person × Qualifikation mit Ampel (gültig, läuft ab, abgelaufen, fehlt) zu jedem Stichtag.
- **Nachweise** mit Gültigkeit, Quelle und optionaler Datei (Nummernkreis `QUALINACHWEIS`, QN-, SHA-256);
  Entwurf → Freigabe → unveränderlich (DB-Trigger); Korrektur und Widerruf als neuer Nachweis.
- **Verlängerungsplanung** und **Schulungen/Pflichtunterweisungen** (Nummernkreis `SCHULUNG`, SCH-); der Abschluss
  erzeugt die Nachweise der Teilnehmer.
- **Produktion:** Hinweis am Terminal bei fehlender Pflichtqualifikation (keine Sperre), Hallenmonitor-Widget
  *Qualifikationsabdeckung* ohne Namen; Mitarbeiterbereich **Meine Qualifikationen**.
- Unveränderliches Protokoll (Hash-Kette, `erp_pruefen`); Recht `qualifikationen`; 26 Tests.
- Hilfe: `hilfe/qualifikationen.md`; Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 55.

### Schicht- und Personalplanung (P6 / Feature C3, `apps/schichtplanung`, Menü **Schichtplanung**)

Wer arbeitet wann an welcher Linie – und reicht die Besetzung?

- **Besetzungsbedarf** je Linie und Schicht (Schichten aus dem Schichtübergabebuch, Linien aus dem Hallenmonitor),
  **Schichtmodelle** (z. B. Wechselschicht) mit Zuordnungen je Person.
- **Schichtplan** je Linie und Zeitraum (Nummernkreis `SCHICHTPLAN`, SP-): erstellen (von Hand oder aus Modellen) →
  prüfen → freigeben; danach unveränderlich (Prüfsumme, DB-Trigger), Änderungen über neue Version oder Tausch.
- **Warnungen** mit Regel: Mindestbesetzung, Arbeitszeitgesetz (§ 3, § 4, § 5, § 9 ArbZG), Abwesenheit, Doppeleinsatz,
  fehlende Pflichtqualifikation (C2) – keine Sperre, ersetzt keine rechtliche Prüfung.
- **Abwesenheiten** mit Antrag/Genehmigung (Art und Grund nur mit eigenem Recht), **Schichttausch** mit Freigabe,
  **Soll/Ist** gegen die Zeiterfassung nur je Tag und Schicht, Druckansicht, Mitarbeiterbereich **Mein Dienstplan**.
- Unveränderliches Protokoll (Hash-Kette, `erp_pruefen`); Rechte `schichtplanung` und `schichtplanung_abwesenheit`;
  keine Auswertungen je Person; Betriebsrat/DSFA vor Produktivbetrieb; 42 Tests.
- Hilfe: `hilfe/schichtplanung.md`; Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 56.

### Lohnvorbereitung und externe Übergabe (P6 / Feature C4, `apps/lohnvorbereitung`, Menü **Lohnvorbereitung**)

Monatsdaten prüfen, Mindestlohn kontrollieren und an das Lohnbüro übergeben – **ohne eigene Lohnabrechnung**.

- **Lohnperiode** je Monat (Nummernkreis `LOHNPERIODE`, LP-): anlegen → ermitteln → Prüfung abschließen → freigeben im
  Vier-Augen-Prinzip; danach unveränderlich (Prüfsumme, DB-Trigger), Nachberechnungen über Korrekturversionen.
- **Bewegungen** je Person: Arbeitsstunden aus der Zeiterfassung, Nacht-/Sonntags-/Feiertagszuschläge, Akkordmehrverdienst,
  Monatsgehalt anteilig, Fehlzeiten aus der Schichtplanung, manuelle Prämien/Zulagen.
- **Mindestlohnprüfung** mit zeitlich gültigen, freigegebenen Regelständen (gesetzliche Sätze 2015–2027 als Grunddaten),
  Anrechenbarkeit je Lohnart nach fachlich freigegebener Regel (Nachtzuschlag nie anrechenbar), Akkord gegen
  tatsächliche Stunden.
- **Übergabe** mit konfigurierbarem Exportprofil (CSV, DATEV-LODAS-ähnlich): Vorschau, explizite Freigabe,
  unveränderlich archivierte Datei mit SHA-256 (Nummernkreis `LOHNUEBERGABE`, LU-).
- Unveränderliches Lohnprotokoll (Hash-Kette, `erp_pruefen`); Recht `lohnvorbereitung`; nur lokale KI; 31 Tests.
- Hilfe: `hilfe/lohnvorbereitung.md`; Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 57.

### Ausschuss- und Nacharbeitsanalyse (P6 / Feature D1, `apps/ausschuss`, Menü **Ausschussanalyse**)

Ausschuss und Nacharbeit auswerten und Ursachen strukturiert klären – **ohne Doppelführung**: einzige Mengenquelle sind
die Rückmeldungen der Fertigung.

- **Analyse** nach Artikel, Produktionslinie (A2), Arbeitsplatz, Fertigungsauftrag, Ausschussgrund, Fehlerart oder
  Tag/Kalenderwoche/Monat mit Ausschuss- und Nacharbeitsquote (gleiche Formel wie Kennzahl „Ausschussquote"),
  Pareto (Anteil, kumuliert), Drilldown bis zur Rückmeldung und CSV-Export; Standardzeitraum 30 Tage.
- **Befund** je Rückmeldung mit Fehlerart (Fehlerkatalog unter den festen Ausschussgründen, 15 Standard-Fehlerarten),
  Ursache und Maßnahme; Abschluss mit Pflichtfeldern, Wiedereröffnen mit Grund, unveränderliches Befundprotokoll.
- **Verknüpfung** mit 8D-Reports (E6, auch Anlage eines internen 8D aus dem Befund) und Lieferantenreklamationen.
- 3 PostgreSQL-Trigger (Befunde nicht löschbar, abgeschlossene Befunde und Protokoll unveränderlich); Recht
  `ausschuss`; keine Auswertungen je Person.
- Entwicklerdoku: [docs/Ausschussanalyse.md](docs/Ausschussanalyse.md); Hilfe: `hilfe/ausschuss.md`;
  Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 60.

### Werkzeug- und Vorrichtungsverwaltung (P6 / Feature D2, `apps/werkzeuge`, Menü **Werkzeugverwaltung**)

Einzeln identifizierbare Werkzeuge, Vorrichtungen und Formen verwalten – **Prüffristen und Wartung bleiben in der
Instandhaltung maßgeblich** (Werkzeug als zusätzliches Wartungsobjekt neben Arbeitsplatz und Anlage).

- **Bestand** mit Kennzahlen, Filtern und Scan-Suche; Nummernkreis `WERKZEUG` (WZ-nnnnn) oder eigene Nummer.
- **Einsatzort** (Lager mit Stammplatz, Arbeitsplatz, extern) und **Zustand** nur über Aktionen: Ausgabe, Umsetzung,
  Übergabe extern, Rückgabe (mit Nutzung als Zählerstand der Instandhaltung und optionaler Störmeldung), Sperren,
  Ausmustern.
- **Verfügbarkeit** je Zeitraum (Standard 14 Tage) und **Reservierung für Fertigungsaufträge** ohne Überschneidung;
  der Fertigungsauftrag zeigt seine reservierten Werkzeuge.
- **Prüffristen/Standzeit** aus Wartungsplänen und Zählern der Instandhaltung (Ampel); überschrittene Frist oder
  erreichte Standmenge sperrt die Ausgabe.
- Unveränderliches Werkzeugprotokoll; 3 PostgreSQL-Trigger; Recht `werkzeuge`.
- Entwicklerdoku: [docs/Werkzeugverwaltung.md](docs/Werkzeugverwaltung.md); Hilfe: `hilfe/werkzeuge.md`;
  Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 61.

### Benachrichtigungszentrale (P6 / Feature D3, `apps/benachrichtigungen`, Menü **Benachrichtigungen**)

Hinweise zu Fehlteilen, Freigaben, Wartungen und Qualifikationen **nach Berechtigung gebündelt** – mit Zuständigkeit
und automatischer Erledigt-Erkennung, ohne eigene Fachdaten (die Hinweise werden live aus den Fachmodulen abgeleitet).

- **12 Quellen:** Freigaben (Workflow-Engine inkl. Vertretung/Eskalation), Fehlteile in Fertigungsaufträgen,
  Fehlbestand in Bereitstelllisten, Mindestbestand, Wartungsaufträge, neue Störmeldungen, Werkzeug-Prüffristen,
  Prüfmittel-Kalibrierung, Qualifikationsfristen, eigene Qualifikationen, Vertragsfristen, zugewiesene
  Schichtbuch-Einträge – jeweils nur mit Recht im Quellmodul.
- **Zuständigkeit** aus dem Fachmodul und Kennzeichen „Ihnen zugewiesen“; erledigte Vorgänge werden automatisch
  erkannt (Vorgang erledigt / kein Recht mehr / ausgeblendet), wieder auftauchende erneut geöffnet.
- **Glocke** in der Kopfzeile (ungelesene Hinweise), Dashboard-Widget, Filter, persönliche Einstellungen (Quellen
  abbestellen, nur zugewiesene, E-Mail-Zusammenfassung neuer dringender Hinweise über das Versandpostfach).
- Abgleich beim Öffnen (nach 5 Min.) und per Zeitplan alle 15 Min. (Jobtyp `benachrichtigungen.abgleich`), Ereignis
  `benachrichtigungen.neu`; keine Lesezeit-Auswertung.
- Unveränderliches Protokoll; 2 PostgreSQL-Trigger; Recht `benachrichtigungen`.
- Entwicklerdoku: [docs/Benachrichtigungen.md](docs/Benachrichtigungen.md); Hilfe: `hilfe/benachrichtigungen.md`;
  Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 62.

### Audit- und Datenqualitäts-Cockpit (P6 / Feature D4, `apps/datenqualitaet`, Menü **Datenqualität**)

Fehlende oder widersprüchliche **Stammdaten und Einstellungen** sowie die Ergebnisse der bestehenden
**Prüfkommandos** (`erp_pruefen`) an einer Stelle – jeder Hinweis mit **Ursache** und **Verweis** auf die betroffene
Stelle, mit Zuständigkeit und Bearbeitungsstatus. Das Cockpit liest nur und korrigiert nichts; GoBD-Daten bleiben
unberührt.

- **28 Prüfregeln:** Stammdaten (Artikel ohne EK/VK, ohne Stückliste/Arbeitsplan, doppelte EAN, Netto > Brutto,
  Ursprung außerhalb der EU ohne Zolltarif, Partner ohne Adresse/Zahlungsbedingung/IBAN, EU-Kunde ohne USt-IdNr.,
  Namensdubletten, Arbeitsplatz ohne Kostensatz), Einstellungen (Firmendaten, fehlende Nummernkreise,
  Versandpostfach, Worker) und Integrität (GoBD-Pflicht-Trigger, Hash-Ketten und Prüfsummen der Module).
- **Befunde** mit Stufe, Zuständigkeit und Status offen / in Bearbeitung / akzeptiert (bewusste Ausnahme mit
  Begründung) / behoben; der Prüflauf erkennt behobene und wieder auftretende Mängel selbst.
- Sichtbarkeit nach Recht im Quellmodul; Integritätsbefunde nur für Verwaltung bzw. *Datenqualität – freigeben*.
- Täglicher Zeitplan „Datenqualität prüfen“ (Jobtyp `datenqualitaet.pruefung`), „Jetzt prüfen“ und „Erneut prüfen“
  je Regel, Ereignis `datenqualitaet.pruefung_abgeschlossen`.
- Unveränderliche Prüfläufe und Verlauf; 3 PostgreSQL-Trigger; Recht `datenqualitaet`.
- Entwicklerdoku: [docs/Datenqualitaet.md](docs/Datenqualitaet.md); Hilfe: `hilfe/datenqualitaet.md`;
  Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 63.

### Szenarioplanung (P6 / Feature D5, `apps/szenarioplanung`, Menü **Szenarioplanung**)

**Was-wäre-wenn-Simulation** für die Fertigung: Auswirkungen **verspäteter Materialien**, **zusätzlicher Schichten**
und **Maschinenausfälle** auf alle offenen Fertigungsaufträge. Jede Seite trägt das Banner **„SIMULATION“**;
produktive Planungsdaten, Ausfallzeiten, Bestellungen und Buchungen werden nie geändert.

- **Szenarien** mit Fragestellung, Betrachtungszeitraum und beliebig kombinierbaren **Annahmen**:
  Materialverspätung (Material, optional nur eine Bestellung, Verzug in Tagen), Zusatzschicht (Arbeitsplatz oder
  alle, Zeitraum, Stunden je Tag), Maschinenausfall (Arbeitsplatz, Zeitraum, ganztägig oder Stunden je Tag).
- **Simulationslauf**: Basis und Szenario mit dem Planer der Kapazitätsplanung (vorwärts, begrenzte Kapazität,
  Materialtermin aus Bestand und offenen Bestellungen als frühester Start) – Verschiebung je Auftrag mit Grund,
  neu gefährdete bzw. entlastete Endtermine, Auslastung je Arbeitsplatz (Kennzahlenbibliothek A1), Datenhinweise.
- Läufe unveränderlich; **Abschließen** mit Entscheidung (aktueller Lauf als Entscheidungsgrundlage), Verwerfen,
  Wieder öffnen, Kopieren für Varianten; unveränderliches Protokoll, Ereignis `szenarioplanung.gerechnet`.
- Nummernkreis `SZENARIO` (`SZ-JJJJ-NNNN`); 4 PostgreSQL-Trigger; Recht `szenarioplanung`.
- Entwicklerdoku: [docs/Szenarioplanung.md](docs/Szenarioplanung.md); Hilfe: `hilfe/szenarioplanung.md`;
  Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 64.

### Energie- und Medienverbrauch (P6 / Feature D6, `apps/energie`, Menü **Energie & Medien**)

**Manuelle Erfassung** des Verbrauchs von Strom, Erdgas, Wasser, Druckluft, Wärme und weiteren Medien je
**Fertigungsauftrag, Arbeitsplatz und/oder Anlage** – nachvollziehbar dokumentiert mit Einheit, Datenquelle,
Zuordnungsmethode und Zeitraum. **Schätzungen sind immer als solche gekennzeichnet** und tragen ihre Grundlage.

- Drei Erfassungsarten: **Menge** (mobiles Messgerät, Versorgerrechnung, Schätzung), **Zählerablesung** an einer
  Messstelle (Vorstand aus der letzten Ablesung, Umrechnungsfaktor) und **Berechnung** aus Nennleistung × Laufzeit ×
  Lastfaktor (gilt immer als Schätzung, Formel wird als Grundlage gespeichert).
- **Aufteilen auf Fertigungsaufträge** nach Vorgabezeit, Gutmenge (Vorschlag aus den Rückmeldungen am Arbeitsplatz)
  oder manuell; Aufteilungen verweisen auf ihre Quelle und zählen in Summen nicht doppelt.
- **Auswertung** je Medium (gemessen/geschätzt, Schätzanteil, Kosten zum optionalen Verrechnungspreis als
  Richtwert), je Arbeitsplatz, Anlage und Fertigungsauftrag (mit Verbrauch je Gutstück); Hinweis auf mögliche
  Doppelerfassungen.
- Erfassungen unveränderlich und nicht löschbar, Korrektur über **Storno mit Grund** und Neuerfassung;
  unveränderliches Protokoll, Ereignis `energie.erfasst`. Keine Buchungen.
- Stammdaten **Medien** (feste Einheit) und **Messstellen** (Zähler, optional an Arbeitsplatz/Anlage, externe
  Kennung für spätere automatische Messwerte).
- Nummernkreis `ENERGIE` (`EN-JJJJ-NNNNN`); 3 PostgreSQL-Trigger; Recht `energie`.
- Entwicklerdoku: [docs/Energieverbrauch.md](docs/Energieverbrauch.md); Hilfe: `hilfe/energie.md`;
  Betrieb: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 65.

---

## Dokumentenmanagement (DMS) mit OCR und Belegerkennung (`apps/dms`, Menü **Dokumente**)

Revisionssichere Ablage für Eingangs-/Ausgangsrechnungen, Verträge, Lieferscheine und sonstige Dokumente mit
Texterkennung, Stapelverarbeitung und automatischer Erkennung von Eingangsrechnungen bis zur Buchung in der Fibu.
Systempakete und Betrieb: [deploy/INSTALLATION.md, Abschnitt 11](deploy/INSTALLATION.md#11-dokumentenmanagement-dms-und-ocr).

### Funktionen
- **Ablage**: Upload von PDF, PNG/JPEG, TIFF und XML (XRechnung) bis 50 MB; Dokumentarten Eingangsrechnung,
  Ausgangsrechnung, Vertrag, Lieferschein, Sonstiges; Titel, Dokumentdatum, Bemerkung, Schlagwörter (Tags),
  Verknüpfung mit Geschäftspartner, Beleg, Buchung und Eingangsrechnung; Nummernkreis `DMS_DOKUMENT` (DOK-JJJJ-nnnnn).
- **Versionierung**: Jede Datei ist eine unveränderbare `DokumentVersion` mit SHA-256; neue Versionen statt
  Überschreiben; die OCR erzeugt eine abgeleitete Version „Durchsuchbares PDF/A“, das Original bleibt erhalten.
- **GoBD**: SHA-256-Siegel je Datei (`erp_pruefen` prüft sie), lückenloses Protokoll (nur INSERT, per Trigger
  geschützt), Archivierung („revisionssicher“) sperrt Dokument, Dateien und Löschung per PostgreSQL-Trigger;
  Aufbewahrungsfrist je Dokumentart (31.12. des Jahres Dokumentdatum + 8/10/6 Jahre), Fristenübersicht; gelöscht
  werden kann nur ein nicht archiviertes Dokument ohne Buchungsbezug (Recht `loeschen`, protokolliert).
- **Volltextsuche**: PostgreSQL-FTS (Konfiguration `german` mit Wortstammbildung, GIN-Index) über Nummer, Titel,
  Bemerkung und OCR-Text, Suchsyntax wie bei Websuchen („…“, `-wort`, `or`); Filter nach Art, Status, Partner,
  Schlagwort; Treffer auch in der globalen Suche der Kopfzeile.
- **Stapelverarbeitung**: Mehrfach-Upload (Mehrfachauswahl im Dateidialog) und Eingangsordner (`dms_eingang`, systemd-Timer bzw.
  Docker-Dienst) bilden einen `Stapel`; Warteschlange mit Status *Neu → In OCR → Erkannt/Zu prüfen → Gebucht*
  bzw. *Abgelegt/Fehler*; Fortschrittsbalken im Browser (ein Dokument je Anfrage, kein Celery nötig);
  `dms_verarbeiten` arbeitet Rückstände ab.
- **E-Mail-Rechnungseingang** (`dms_mailabruf`): alle Postfächer „Für Belegempfang“ aus **E-Mail & Postfächer**
  (IMAP mit SSL/STARTTLS oder Microsoft 365 über die Graph-API) sowie optional das Umgebungs-Postfach `ERP_DMS_IMAP_*`.
  Anhänge (PDF, PNG/JPEG, TIFF, XML) jeder ungelesenen Mail werden ein Stapel (Quelle „E-Mail-Eingang“),
  Absender/Betreff/Message-ID im Protokoll, Lieferant über die (Rechnungs-)E-Mail-Adresse; Dubletten per
  Message-ID und SHA-256; verarbeitete Mails werden in einen Zielordner verschoben bzw. als gelesen markiert,
  Mails ohne Anhang in einen Fehlerordner; technische Fehler werden bis zu 3-mal wiederholt. Übersicht unter
  **Dokumente → E-Mail-Eingang**; systemd-Timer `erp-dms-mailabruf.timer` bzw. Docker-Dienst `dms-mailabruf`.
- **Sammel-PDFs**: automatische Trennung an Trennblättern (Barcode „PYRON-TRENNBLATT“ per zbar oder Text
  „TRENNBLATT“; Vorlage unter „Hochladen → Trennblatt“) oder manuell nach Seitenbereichen („1-2, 3, 4-6“).
- **OCR**: digitale PDFs über den Textlayer (PyMuPDF), Scans/Bilder über OCRmyPDF + Tesseract (`deu`) mit
  durchsuchbarem PDF/A-2b, Ersatzweg pytesseract; ZUGFeRD/Factur-X-PDFs und XRechnung (CII/UBL) werden direkt
  aus dem XML gelesen – ohne OCR.
- **Belegerkennung Eingangsrechnungen**: Lieferant (Zuordnung USt-IdNr. → IBAN → Name), Rechnungsnummer,
  Rechnungsdatum, Fälligkeit, Zahlungsbedingung, Netto/Steuer/Brutto, Steuersätze, IBAN (Prüfziffer) und Positionen
  (Menge, Einheit, Beschreibung, Einzelpreis, Betrag, Steuersatz) – regelbasiert (Regex + Zeilen-/Tabellenheuristik)
  mit Konfidenz je Feld und Gesamtkonfidenz. Ab 80 % und ohne Plausibilitätsfehler „Erkannt“, sonst „Zu prüfen“.
- **Plausibilität**: Summenabgleich (Positionen = Netto, Netto + Steuer = Brutto, berechnete Steuer je Satz), Dubletten nach
  Lieferant + Rechnungsnummer (DMS und Fibu), Pflichtfelder, Steuerschlüssel je Position, Datum/Fälligkeit,
  unbekannter Lieferant, IBAN abweichend von der hinterlegten Lieferanten-IBAN. Fehler verhindern die Verbuchung.
- **Lernregeln (Kontierung)**: Vorschlag je Position aus Stichwortregel → Lieferantenregel → letzter Buchung beim
  Lieferanten → Standard-Aufwandskonto; jede Verbuchung lernt die verwendeten Konten (Menü „Lernregeln“,
  pflegbar).
- **Prüfmaske (Split-Ansicht)**: Dokument links (PDF/Bild), rechts editierbare Kopffelder mit Konfidenz-Ampel,
  Positionen mit Konto/Steuerschlüssel, Live-Summen, Plausibilitätsmeldungen; „Speichern“, „Kontierung neu
  vorschlagen“, „Speichern, freigeben und verbuchen“.
- **WORM-Speicher**: Archivierte Dateien werden inhaltsadressiert (SHA-256) und nicht überschreib-/löschbar abgelegt,
  ein Append-only-Manifest mit Hash-Kette dokumentiert jede Ablage; `python manage.py dms_worm_pruefen` prüft Hashes und
  Kette. Optional `chattr +i` (Produktion) und S3 Object Lock – siehe deploy/INSTALLATION.md.
- **Skonto automatisch**: Zahlungsbedingungen wie „14 Tage 2 % Skonto, 30 Tage netto“ werden aus dem Text bzw.
  aus ZUGFeRD/XRechnung (BT-20, strukturierte Skontoangaben, XRechnung-Syntax `#SKONTO#…#`) erkannt; Skontosatz,
  -frist und -betrag sind in der Prüfmaske korrigierbar und werden beim Verbuchen in Eingangsrechnung und offenen
  Posten übernommen. Zahlungsvorschlag und SEPA-Zahlungslauf ziehen Skonto innerhalb der Frist ab; die
  Skontobuchung bucht den Skontoertrag (SKR03 3736/3731, SKR04 5736/5731) mit Vorsteuerberichtigung.
- **Dreifach-Abgleich Bestellung ↔ Wareneingang ↔ Rechnung**: Die Bestellnummer wird aus der E-Rechnung (BT-13,
  CII `BuyerOrderReferencedDocument` bzw. UBL `OrderReference`) oder dem Text („Ihre Bestellung …“, „Bestell-Nr.“)
  erkannt; alternativ wählt man in der Prüfmaske eine der offenen Bestellungen des Lieferanten (Vorschlagsliste)
  oder „ohne Bestellbezug“. Rechnungspositionen werden den Bestellpositionen zugeordnet (Artikel-/
  Lieferantenartikelnummer, Bezeichnung, sonst Reihenfolge) und Menge (gegen gelieferte minus bereits berechnete
  Menge) sowie Preis (gegen Lieferpreis des Wareneingangs bzw. Bestellpreis) verglichen. Toleranzen konfigurierbar
  (`ERP_DMS_TOLERANZ_MENGE_PROZENT`, `…_PREIS_PROZENT`, `…_BETRAG`; Preis gilt erst bei Überschreiten von Prozent-
  **und** Betragsgrenze als Abweichung). Abweichungen außerhalb der Toleranz (auch „kein Wareneingang“) erlauben
  die Verbuchung nur mit **Begründung (≥ 10 Zeichen) und Freigaberecht** (`einkauf.freigeben` oder
  `fibu.freigeben`, einstellbar über `ERP_DMS_ABWEICHUNG_RECHTE`); die Freigabe wird protokolliert und gilt nur
  für genau diesen Abweichungsstand. Bei der Verbuchung verweist die Eingangsrechnung auf die Bestellung und jede
  zugeordnete Position auf ihre Bestellposition; diese Positionen werden gegen das WE/RE-Verrechnungskonto gebucht,
  Fracht u. Ä. ohne Bezug weiter über das Aufwandskonto.
- **REST-API** (`/api/v1/dms/…`, Token-Authentifizierung, Rechte wie in der Oberfläche): Upload als Stapel,
  Suche/Filter, Detail mit OCR-Text und erkannten Daten, Status, Download je Version, Schlagwörter, Verarbeitung,
  Archivierung, Verbuchung (mit Bestellbezug/Begründung), Protokoll – siehe Abschnitt „REST-API“.
- **Verbuchung**: Freigabe erzeugt eine `fibu.Eingangsrechnung` mit `ERPosition`en (Nummernkreis `FIBU_ER`) und
  bucht sie über `fibu.services.er_buchen` – Aufwand + Vorsteuer an Kreditor, Offener Posten, Hash-Kette der Fibu
  unverändert. Das Dokument wird archiviert und mit Eingangsrechnung/Buchung verknüpft; Eingangsrechnung und
  Buchung zeigen „Originalbeleg (DMS)“.

### Rechte (Modul `dms`)
| Aktion | Bedeutung | Standardrollen |
|---|---|---|
| `lesen` | Dokumente, Stapel, Suche, Fristen, Dateien ansehen | alle Fachrollen inkl. Nur Lesen |
| `anlegen` | Hochladen, (erneut) verarbeiten, Trennen, neue Version, Prüfmaske bearbeiten | Einkauf, Lager, Buchhaltung |
| `aendern` | Metadaten/Schlagwörter, Lernregeln pflegen, Archivieren | Buchhaltung |
| `freigeben` | Verbuchen in die Fibu (zusätzlich `fibu.anlegen` nötig) | Buchhaltung |
| `loeschen` | Nicht archivierte Dokumente ohne Buchungsbezug löschen | Buchhaltung |

### Befehle
```bash
python3 manage.py dms_eingang [--ordner PFAD] [--art VERTRAG] [--ohne-verarbeitung]   # Eingangsordner einlesen
python3 manage.py dms_mailabruf [--postfach NAME] [--trocken] [--alle] [--limit 50]  # Empfangspostfächer abrufen
python3 manage.py dms_verarbeiten [--limit 20]                                       # Warteschlange abarbeiten
python3 manage.py dms_demodaten [--ohne-ocr]                                         # Beispielrechnungen (Demo)
python3 manage.py erp_pruefen                                                        # inkl. SHA-256 der DMS-Dateien
```

### Demodaten und Demo-Ablauf (`dms_demodaten`, Login `buchhaltung` / `Demo!2026`)
`dms_demodaten` (nach `erp_demodaten`; im Docker-/`install.sh`-Demobetrieb automatisch) legt den Lieferanten
„Bürobedarf Schneider GmbH“ und einen Stapel mit **synthetischen** Rechnungen an: ZUGFeRD-Rechnung (wird direkt
verbucht), digitale PDF-Rechnung (wartet auf Freigabe), gescannte Rechnung (OCR), Sammel-PDF mit Trennblatt
(wird in zwei Dokumente geteilt), einen Rahmenvertrag mit Schlagwort und eine simulierte Lieferanten-E-Mail mit
PDF-Anhang (E-Mail-Eingang ohne echtes Postfach). Sind die ERP-Demodaten (Einkauf/Lager) vorhanden, kommt eine
Bestellung bei „Stahlhandel Schmidt GmbH“ mit Wareneingang und eine Rechnung mit Bestellnummer und leicht erhöhtem
Schraubenpreis hinzu: Die Prüfmaske zeigt den **Dreifach-Abgleich** mit Preisabweichung (Verbuchung nur mit Begründung).
1. **Dokumente** → Übersicht: Warteschlange und „Zu prüfen“/„Erkannt“.
2. Rechnung öffnen → **Prüfmaske**: Felder kontrollieren, Konto anpassen → „Speichern, freigeben und verbuchen“.
3. Weiterleitung zur Eingangsrechnung in der Fibu (Kreditor-OP, Buchung mit Vorsteuer) mit Link zum Originalbeleg.
4. **Hochladen**: mehrere PDFs/Scans auf einmal auswählen, Fortschritt im Stapel verfolgen; **Suche** nach Begriffen im OCR-Text.

---

## E-Mail: Belegversand und Belegempfang (`apps/postfach`, Menü **E-Mail & Postfächer**)

### Postfächer und Anbindungen
- **SMTP/IMAP** (klassisches Postfach): Versand per SMTP mit STARTTLS (587) oder SSL/TLS (465), Abruf per IMAP
  mit SSL/TLS (993) oder STARTTLS – stets mit Zertifikatsprüfung.
- **Microsoft 365 / Exchange Online** über die **Microsoft Graph-API** mit OAuth2-Client-Credentials
  (App-Registrierung: Tenant-ID, Client-ID, Client-Secret): Versand über `sendMail` (große Anhänge über
  Upload-Session), Abruf der Rohmail (MIME) und Verschieben/Gelesen-Markieren. Einrichtung in
  [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt „E-Mail-Postfächer“.
- Gemeinsames **Provider-Interface** (`apps/postfach/provider/base.py`): weitere Anbieter als Unterklasse von
  `MailProvider` ergänzen und in `provider/__init__.py` registrieren – Versand und DMS-Abruf nutzen nur dieses Interface.
- **Zugangsdaten** werden mit Fernet (AES-128-CBC + HMAC) verschlüsselt gespeichert (`ERP_MAIL_SCHLUESSEL`, Rotation
  mit mehreren Schlüsseln) oder – empfohlen – aus einer Umgebungsvariablen gelesen (Feld „Geheimnis aus
  Umgebungsvariable“). Sie werden nie angezeigt, protokolliert oder in Fehlermeldungen ausgegeben.
- **Verbindungstest** je Postfach in der Oberfläche (Anmeldung, Versand, Abrufordner; optional Testmail).

### Belegversand
- Versand von Rechnung und Gutschrift (**ZUGFeRD-PDF**, EN 16931), Angebot, Auftragsbestätigung, Lieferschein,
  Anfrage, Bestellung und Mahnung – nur festgeschriebene bzw. freigegebene Belege; Schaltfläche „Per E-Mail senden“
  und Versandstatus auf den Belegseiten.
- **Vorlagen** je Belegart (Rückfallvorlage für alle übrigen) mit Platzhaltern wie `{{ nummer }}`, `{{ partner }}`,
  `{{ betrag }}`, `{{ faellig_am }}`, `{{ benutzer }}`; Bedingungen per `{% if %}`. Eigene, abgeschottete
  Template-Engine (kein `{% include %}`, kein HTML-Escaping), Prüfung beim Speichern.
- **Empfängervorschlag** aus den Stammdaten (Rechnungs-E-Mail vor allgemeiner Adresse, Ansprechpartner zur Auswahl),
  CC/BCC frei bzw. aus der Vorlage, automatische BCC-Kopie je Postfach (z. B. Ablage).
- **Versandprotokoll** (Menü „Versandprotokoll“): wer, wann, an wen (An/CC/BCC), Betreff, Anhänge mit SHA-256,
  Status, Fehlermeldung, Message-ID. Einträge sind per DB-Trigger unveränderbar (nur *Wartet → Gesendet/Fehler*,
  kein Löschen); Prüfung über `erp_pruefen`.
- **Wiederholversuch**: manuell im Protokoll (neuer, verknüpfter Eintrag) oder automatisch für vorübergehende
  Fehler mit `mail_versand_wiederholen` (systemd-Timer `erp-mail-wiederholen.timer`, Docker-Dienst `dms-mailabruf`).
- **Sammelversand Mahnlauf**: „Sammelversand per E-Mail“ beim ausgeführten Mahnlauf; bereits versendete Mahnungen
  werden übersprungen, Mahnungen ohne Adresse gemeldet.

### Belegempfang
Postfächer mit „Für Belegempfang“ werden von `dms_mailabruf` (alle 5 Minuten) bzw. über „Jetzt abrufen“
abgerufen; Anhänge landen als Stapel im DMS-Eingang (Lieferantenzuordnung über die E-Mail-Adresse, Dubletten per
Message-ID und SHA-256) – siehe Abschnitt Dokumentenmanagement.

### Rechte (Modul `postfach`)
| Aktion | Bedeutung | Standardrollen |
|---|---|---|
| `lesen` | Versandprotokoll, Vorlagen, Postfächer ansehen; Versandstatus an Belegen | Einkauf, Vertrieb, Buchhaltung |
| `anlegen` | Belege per E-Mail senden, Wiederholversuch, Mahnlauf-Sammelversand (zusätzlich Leserecht auf das Belegmodul) | Einkauf, Vertrieb, Buchhaltung |
| `aendern` | E-Mail-Vorlagen pflegen | Buchhaltung |
| `freigeben` | Postfächer einrichten, Verbindungstest, „Jetzt abrufen“ (zusätzlich `dms.anlegen`) | Administrator |
| `loeschen` | Postfächer löschen (mit Versandprotokoll: nur deaktivieren), Vorlagen löschen | Administrator |

### Befehle
```bash
python3 manage.py mail_versand_wiederholen [--max-versuche 3] [--wartezeit 10] [--trocken]
python3 manage.py dms_mailabruf [--postfach NAME|umgebung] [--trocken] [--alle]
```

---

## REST-API

Basis: `/api/v1/` – Authentifizierung per Session, Basic-Auth oder Token. Alle Endpunkte prüfen die
Modulrechte des Benutzers.

| Endpunkt | Beschreibung |
|---|---|
| `POST /api/v1/token/` | Token holen (`username`, `password`) |
| `/api/v1/artikel/` (Filter `?art=ROHSTOFF`), `/partner/`, `/stuecklisten/` | Stammdaten (CRUD) |
| `/api/v1/konten/`, `/steuersaetze/` | Kontenrahmen und Steuersätze (nur lesen) |
| `/api/v1/belege/` | Belege inkl. Positionen (CRUD für Entwürfe) |
| `POST /api/v1/belege/{id}/freigeben/` · `/festschreiben/` · `/stornieren/` (`grund`) | Workflow |
| `GET /api/v1/belege/{id}/pdf/` | PDF herunterladen |
| `/api/v1/bestellungen/` (Filter `?status=`, `?typ=`, `?lieferant=`) | Anfragen/Bestellungen inkl. Positionen (CRUD für Entwürfe) |
| `POST /api/v1/bestellungen/{id}/freigeben/` · `/stornieren/` (`grund`) · `GET …/pdf/` · `GET /api/v1/bestellungen/offen/` | Einkaufs-Workflow, PDF, offene Positionen |
| `/api/v1/einkauf/lieferantenartikel/` (inkl. `staffeln`) · `GET …/{id}/preis/?menge=&datum=` | Lieferantenkatalog (CRUD), Staffelpreis zur Menge |
| `GET /api/v1/wareneingaenge/` · `POST /api/v1/wareneingaenge/` | Wareneingänge lesen / gegen Bestellung buchen |
| `POST /api/v1/wareneingaenge/{id}/qs/` (`position`, `entscheid` FREIGEGEBEN/GESPERRT, `bemerkung`, `ruecksenden`) · `GET …/pdf/` | QS-Entscheid, WE-PDF |
| `GET /api/v1/bestaende/` (Filter `?artikel=`, `?lagerort=`, `?charge=`, `?bestandsart=`) | Bestände (nur lesen) |
| `GET /api/v1/lagerbewegungen/` · `POST` (manuelle Buchung: `art`, `artikel`, `menge`, `von_lagerort`/`nach_lagerort` (+ Plätze), `bestandsart`, `chargennummer`, `preis`) | Bewegungsjournal |
| `/api/v1/lagerorte/`, `/api/v1/chargen/` | Lagerorte (inkl. Plätze) und Chargen |
| `/api/v1/fertigungsauftraege/` (Filter `?status=`, `?artikel=`) | Fertigungsaufträge inkl. Material und Arbeitsgängen (Anlegen; Ändern nur im Entwurf) |
| `POST /api/v1/fertigungsauftraege/{id}/freigeben/` (`unterauftraege`) · `/stornieren/` (`grund`) · `GET …/fehlteile/` · `…/laufkarte/` · `…/nachkalkulation/` | Auftrags-Workflow, Fehlteile, Laufkarte-PDF, Nachkalkulation |
| `GET /api/v1/stempelungen/` · `GET …/laufend/` · `POST /api/v1/stempelungen/` (`personalnummer`, `code`, `aktion` auto/kommen/gehen/ruesten/start/unterbrechung/ende, `gut`, `ausschuss`, `grund`, `nacharbeit`) | Stempelungen; POST für externe Terminals (Quelle `API`) |
| `PATCH /api/v1/stempelungen/{id}/korrektur/` (`beginn`, `ende`, `grund`) | Korrektur (Recht `bde.ändern`, Audit-Log) |
| `/api/v1/rueckmeldungen/` (GET, POST) | Rückmeldungen Gut/Ausschuss/Nacharbeit |
| `GET /api/v1/dms/dokumente/` (Filter `?q=` Volltext, `?art=`, `?status=`, `?tag=`, `?partner=`, `?stapel=`, `?archiviert=ja/nein`, `?datum_von=`, `?datum_bis=`) | DMS: Dokumente suchen/filtern (Recht `dms.lesen`) |
| `POST /api/v1/dms/dokumente/` (multipart: `dateien` mehrfach, `art`, `bezeichnung`, `partner`, `stapel`, `automatisch_trennen`, `sofort_verarbeiten`) | DMS: Upload einer oder mehrerer Dateien als Stapel (`dms.anlegen`); Antwort mit Stapel, Dokumenten, Fehlern und Dubletten-Hinweisen |
| `GET /api/v1/dms/dokumente/{id}/` · `PATCH` (`titel`, `belegdatum`, `bemerkung`, `metadaten`, `partner`) · `DELETE` | DMS: Detail inkl. `ocr_text`, `erkennung` (Felder, Positionen, Plausibilität) und Versionen; Ändern/Löschen nur vor der Archivierung (sonst 409) |
| `GET /api/v1/dms/dokumente/{id}/status/` · `GET .../datei/` (`?version=<id>`, `?original=true`; Header `X-Sha256`) · `GET .../protokoll/` | DMS: Verarbeitungsstatus, Download der Datei/Version, Protokoll |
| `POST /api/v1/dms/dokumente/{id}/tags/` (`tags`, `modus` setzen/hinzufuegen/entfernen) · `.../archivieren/` (`dms.aendern`) · `.../verarbeiten/` (`dms.anlegen`) · `.../verbuchen/` (`dms.freigeben` + `fibu.anlegen`; optional `bestellung` = ID/`ohne`/leer für automatisch, `begruendung` bei Abweichung im Dreifach-Abgleich) | DMS: Schlagwörter, Archivierung, OCR/Erkennung, Freigabe und Buchung als Eingangsrechnung (Abweichung ohne Begründung/Recht → 409) |
| `GET /api/v1/dms/stapel/` · `POST /api/v1/dms/stapel/{id}/verarbeiten/` (`?limit=`) · `/api/v1/dms/tags/` | DMS: Stapel mit Fortschritt, Warteschlange abarbeiten, Schlagwörter |

Gesperrte Belege und fachlich unzulässige Buchungen (z. B. zu wenig Bestand, fehlende Charge, Bestellung nicht
offen) liefern **409 Conflict** mit `{"fehler": "…"}`, fehlende Rechte **403**.

Das vollständige OpenAPI-Schema liegt zusätzlich als Datei unter [`docs/schema.yml`](docs/schema.yml)
(neu erzeugen mit `python manage.py spectacular --file docs/schema.yml`).

```bash
# DMS: zwei Rechnungen als Stapel hochladen, sofort erkennen und eine davon verbuchen
curl -H "Authorization: Token $TOKEN" -F dateien=@rechnung1.pdf -F dateien=@rechnung2.xml \
     -F art=ER -F sofort_verarbeiten=true localhost:8000/api/v1/dms/dokumente/
curl -H "Authorization: Token $TOKEN" "localhost:8000/api/v1/dms/dokumente/?q=Toner&status=ERKANNT"
curl -X POST -H "Authorization: Token $TOKEN" localhost:8000/api/v1/dms/dokumente/<id>/verbuchen/
curl -X POST -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
     -d '{"bestellung": "42", "begruendung": "Preiserhöhung vom Lieferanten bestätigt"}' \
     localhost:8000/api/v1/dms/dokumente/<id>/verbuchen/
curl -H "Authorization: Token $TOKEN" -OJ "localhost:8000/api/v1/dms/dokumente/<id>/datei/?original=true"
```

```bash
# Wareneingang per API buchen
curl -X POST -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" localhost:8000/api/v1/wareneingaenge/ -d '{
  "bestellung": 1, "lieferschein_nr": "LS-4711", "lagerort": 3,
  "positionen": [{"bestellposition": 1, "menge": "500", "chargennummer": "CH-2026-0200", "lieferantencharge": "SH-1"}]
}'
```

```bash
TOKEN=$(curl -s -X POST localhost:8000/api/v1/token/ -d username=admin -d 'password=Admin!2026' | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')
curl -H "Authorization: Token $TOKEN" localhost:8000/api/v1/artikel/

curl -X POST -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" localhost:8000/api/v1/belege/ -d '{
  "belegart": "RECHNUNG", "partner": 1, "belegdatum": "2026-11-20",
  "positionen": [{"bezeichnung": "Montagearbeiten", "menge": "4", "einheit": "h", "einzelpreis": "85.00", "steuersatz": "19.00"}]
}'
curl -X POST -H "Authorization: Token $TOKEN" localhost:8000/api/v1/belege/<id>/freigeben/
```

---

## Hintergrundaufträge (`apps/jobs`, Menü **Hintergrundaufträge**, Feature 18)

Langlaufende Arbeiten laufen als Aufträge in einer Warteschlange in PostgreSQL. Ein eigener Dienst arbeitet sie ab
(`python manage.py erp_worker`, systemd `erp-worker.service` bzw. Docker-Dienst `worker`). Redis und Celery sind nicht
nötig: Der Worker holt Aufträge per `SELECT … FOR UPDATE SKIP LOCKED`, sodass mehrere Worker parallel laufen können.

- **Meine Aufträge** (Seitenmenü, für alle Benutzer): eigene Aufträge mit Status, Live-Fortschritt, Abbrechen,
  Erneut ausführen und Download der Ergebnisdatei.
- **Berichtsexport im Hintergrund**: Schaltfläche „Im Hintergrund“ in jedem Bericht. Berichte, deren gemessene
  Laufzeit über `ERP_REPORTING_ASYNC_SEKUNDEN` (Standard 2 s) liegt, werden automatisch asynchron exportiert.
- **Zeitpläne** (Intervall in Minuten): Belegempfang per E-Mail, Versandwiederholung, DMS-Eingang/OCR (anfangs
  inaktiv, ersetzen die systemd-Timer) sowie das tägliche Aufräumen (aktiv). Timer und Worker schließen sich über
  Advisory-Locks gegenseitig aus, deshalb ist ein paralleler Betrieb während der Umstellung unschädlich.
- **Übersicht** aller Aufträge mit Worker-Status, REST-API `GET /api/v1/jobs/` (nur lesend, eigene Aufträge bzw. alle
  mit Leserecht), Dashboard-Widget „Hintergrundaufträge“, Feld `worker` in `/gesundheit/`.
- Rechte (Modul `jobs`): Lesen = alle Aufträge sehen, Ändern = fremde Aufträge steuern, Freigeben = Zeitpläne
  pflegen und fremde Ergebnisdateien laden. Eigene Aufträge brauchen kein Recht.
- Eigene Auftragsarten (Entwickler): in `apps/<app>/jobtypen.py`

  ```python
  from apps.jobs.registry import jobtyp
  from apps.jobs import queue

  @jobtyp("lager.inventurliste", "Inventurliste erstellen", max_versuche=1)
  def inventurliste(k):            # k: parameter, benutzer, fortschritt(), datei_speichern(), abbruch_pruefen()
      k.fortschritt(50, "Bestände lesen")
      return {"zeilen": 123}

  queue.einreihen("lager.inventurliste", {"lager": 1}, benutzer=request.user)
  ```

Einrichtung, Umstellung der Timer und Einstellungen: [deploy/INSTALLATION.md](deploy/INSTALLATION.md), Abschnitt 17.

## Oberfläche (Branch `feature/ui-modernisierung`)

- **Navigation** nach Fachbereichen in aufklappbaren Gruppen (Zustand je Browser gemerkt, Menüfilter, nur Module mit Leserecht).
- **Live-Signale:** Glocke, Hallenmonitor und Job-Fortschritt aktualisieren sich sofort, wenn der optionale
  WebSocket-Dienst (`erp-ws`, Port 8001, Proxy `/ws/`) läuft – sonst wie bisher per Abruf. Details: INSTALLATION.md §68.
- **AJAX:** Listen-Suche, Benachrichtigungsfilter und -aktionen laden nur den Inhaltsbereich; ohne JavaScript normale Formulare.
- **Eigenes CSS** unter Verwaltung → Oberfläche (Notabschaltung `python manage.py erp_eigenes_css --aus`).
- **Browser-Funktionen:** Kopieren von Beleg-/Auftragsnummern und IBAN, Druckansicht, Teilen, Desktop-Hinweise (opt-in),
  Wake Lock/Vollbild am Hallenmonitor.
- **Fotos zu Aufträgen** (Vertrieb und Produktion) mit Drag & Drop und Kamera; EXIF/GPS wird entfernt, Fotos sind löschbar (§69).
- **Mehrfachabsendung:** Sperre, Warte-Hinweis und serverseitiges Einmal-Token (§70).

## Weitere Dokumentation
- [docs/DATENMODELL.md](docs/DATENMODELL.md) – Datenmodell als Mermaid-ERD
- [docs/ROADMAP.md](docs/ROADMAP.md) – Phasen 2–6 und DMS (erledigt), nächste Schritte für den Produktivbetrieb
- [docs/Kennzahlen.md](docs/Kennzahlen.md) – Kennzahlenbibliothek: Bestandsanalyse, Definitionen, Entwickleranleitung
- [docs/Dashboards.md](docs/Dashboards.md) – Produktions-Dashboards/Hallenmonitor: Aufbau, Konfiguration, neue Widgets
- [docs/Schichtbuch.md](docs/Schichtbuch.md) – Schichtübergabebuch: Datenmodell, Sichtbarkeit, GoBD-Schutz, Übergabelogik
- [docs/Engpassradar.md](docs/Engpassradar.md) – Produktions-Engpassradar: Prüfregeln, Datenhinweise, Standardwerte, neue Regeln
- [docs/Materialbereitstellung.md](docs/Materialbereitstellung.md) – Materialbereitstellung: Datenmodell, Mengenformeln, Lager-/Chargenbezug, GoBD-Schutz, Standardwerte
- [docs/Ausschussanalyse.md](docs/Ausschussanalyse.md) – Ausschuss- und Nacharbeitsanalyse: Rechenregeln, Befunde, 8D-Verknüpfung, Trigger, Standardwerte, Grenzen
- [docs/Werkzeugverwaltung.md](docs/Werkzeugverwaltung.md) – Werkzeug- und Vorrichtungsverwaltung: Abgrenzung zu Instandhaltung/Prüfmittel/Lager, Datenmodell, Reservierung, Trigger, Standardwerte, Grenzen
- [docs/Benachrichtigungen.md](docs/Benachrichtigungen.md) – Benachrichtigungszentrale: Quellen, Berechtigung, Abgleich und Erledigt-Erkennung, Trigger, Datenschutz, neue Quellen, Grenzen
- [docs/Datenqualitaet.md](docs/Datenqualitaet.md) – Audit- und Datenqualitäts-Cockpit: Prüfregeln, Abgleich, Bearbeitung, Berechtigung, Trigger, Standardwerte, neue Regeln, Grenzen
- [docs/Szenarioplanung.md](docs/Szenarioplanung.md) – Szenarioplanung: Simulationsregeln (Basis/Szenario, Materialtermin, Kapazitätsannahmen), Annahmearten, Statusmodell, Trigger, Standardwerte, Rechte, Erweitern, Grenzen
- [docs/Energieverbrauch.md](docs/Energieverbrauch.md) – Energie- und Medienverbrauch: Mess- und Zuordnungsregeln (Standardwerte), Erfassungsarten, Schätzkennzeichnung, Aufteilung auf Aufträge, Trigger, Rechte, Erweitern (automatische Messwerte), Grenzen
- [docs/KI.md](docs/KI.md) – KI-Anbieteranbindung und lesender KI-Assistent: Schnittstelle für KI-Funktionen, Datenkategorien, Adapter, Quellenregeln, Sicherheitsregeln
- [docs/MCP.md](docs/MCP.md) – MCP-Schnittstelle: Endpunkt, Anmeldung, Werkzeuge, Client-Konfiguration, Schutzmaßnahmen
- [docs/KI_Aktionen.md](docs/KI_Aktionen.md) – KI-Entwürfe & freigabepflichtige Aktionen: Abnahmekriterien, Vorschlagsarten (Allowlist), Lebenszyklus, Freigabe/Vier-Augen, Trigger und Hash-Kette, Einstellungen, Rechte, Erweitern, Grenzen
- [deploy/INSTALLATION.md](deploy/INSTALLATION.md) – Installation, Datensicherung, Updates, Betrieb, DMS/OCR (Abschnitt 11), Job-Worker (Abschnitt 17), Lieferantenkatalog (Abschnitt 19)

## Bekannte Grenzen (Stand Phase 6 + DMS + E-Mail)
- Reporting: keine geplanten Berichte per E-Mail, kein freier Berichtsdesigner; Diagramme laden Chart.js per CDN
  (ohne Internetzugang keine Diagramme, Tabellen und Exporte funktionieren weiter); Vorjahresvergleiche sind
  mit den Demodaten leer (keine Vorjahresumsätze).
- E-Rechnung: Prüfung nur per XSD (Factur-X EN 16931 / CII D16B, UBL 2.1) und eigenen Summenregeln; kein
  Schematron/KoSIT-Validator, keine veraPDF-Prüfung des PDF/A-3. Kein Empfang von E-Rechnungen im Einkauf.
- EDIFACT/LVS: nur Datei-Upload/-Download und REST, keine Übertragungsstrecke (AS2/X.400/SFTP), Adapter vorbereitet.
- Tourenplanung ohne Routenoptimierung/Kartendienst (Sortierung nach PLZ bzw. Luftlinie), keine Versanddienstleister-Etiketten.
- Fibu: keine Steuerberater-Abnahme, kein ELSTER-Versand, keine Anlagenbuchhaltung/AfA, keine Kostenrechnung,
  Bilanz/GuV in vereinfachter Gliederung, nur Euro.
- Produktion: keine Kapazitätsplanung/Plantafel, keine Materialreservierung (Verfügbarkeit gegen freien Bestand
  zum Prüfzeitpunkt), nur Zeitakkord (kein Geldakkord/Gruppenakkord), Akkordauswertung ist keine
  Lohnabrechnung.
- Lieferantenspezifische Preise/Artikelnummern werden je Bestellposition erfasst, es gibt noch keine
  Lieferanten-Preisliste; Bestellvorschlag nur aus Meldebestand (noch nicht aus Stücklistenbedarf).
- Bestandsbewertung nur gleitender Durchschnitt (kein FIFO/Niederstwert).
- Ein Mandant (Firma) pro Installation.
- DMS: Belegerkennung und OCR-Genauigkeit nur mit **synthetischen** Testrechnungen geprüft, nicht mit einer größeren
  Zahl echter Lieferantenrechnungen; die Positionserkennung aus Text ist eine Zeilenheuristik und layoutabhängig
  (ZUGFeRD/XRechnung sind zuverlässig). Keine KI-/ML-Extraktion, Barcode-Trennblätter nur mit installiertem zbar (sonst Texterkennung „TRENNBLATT“), Verbuchung nur
  für Eingangsrechnungen ohne Bestellbezug (keine automatische Rechnungsprüfung gegen Bestellung/Wareneingang),
  keine WORM-Speicheranbindung (Unveränderbarkeit über DB-Trigger + SHA-256).
- E-Mail: SMTP/IMAP und Microsoft Graph nur gegen Attrappen getestet, nicht gegen einen echten Mailserver bzw.
  einen echten Microsoft-365-Tenant; Mails nur als Text (kein HTML-Layout), keine Zustellungs-/Lesebestätigung,
  keine Bounce-Auswertung, kein delegierter OAuth2-Flow (nur App-Berechtigungen), kein Gmail-API-Provider.
- Kontenrahmen SKR03/SKR04 als erweiterter Grundbestand (kein vollständiger DATEV-Kontenrahmen).
- Hintergrundaufträge: Zeitpläne nur als Intervall (keine festen Uhrzeiten/Cron-Ausdrücke), verpasste Läufe werden
  nicht einzeln nachgeholt; die automatische Asynchronität von Exporten greift erst nach einer gemessenen langsamen
  Ausführung; keine E-Mail-Benachrichtigung bei Fertigstellung; die systemd-Timer werden nicht automatisch abgeschaltet.
- KI-Anbindung (B1): nur Infrastruktur, noch keine Anwenderfunktion; nur gegen Attrappen getestet (nicht gegen
  echte Ollama-/OpenAI-/Azure-Dienste); kein Streaming, keine Embeddings/RAG, keine Kostenerfassung, Azure nur mit
  API-Schlüssel.
- KI-Assistent (B2): Einzelfragen ohne Chatverlauf/Streaming, Quellensuche über Stichworte/Nummern statt
  Embeddings, keine DMS-/E-Mail-, Finanz- oder Personaldaten, nur gegen gemockte KI getestet; Antwortqualität
  modellabhängig.
- MCP-Schnittstelle (B3): nur lesend und nur 7 Funktionen; kein Ereignisstrom (SSE), keine Stapelanfragen, keine
  Ressourcen/Prompts, kein OAuth (statisches Token); nur mit dem Django-Testclient getestet.
- Docker-Weg und `install.sh` nicht auf einem frischen Server ausgeführt (siehe „Produktivbetrieb“ oben).

## Oberflächentest (Playwright)

Voraussetzungen: Server läuft (`python3 manage.py runserver 0.0.0.0:3000`), Grund- und Demodaten sind geladen, `pip install playwright` und Chromium (`playwright install chromium`) sind vorhanden.

```bash
python3 tests_ui/ui_crawl.py                      # alle Rollen, Breitensuche über alle internen Links
python3 tests_ui/ui_crawl.py --rollen admin,gast --max 50 --parallel 2
python3 tests_ui/ui_klickpfade.py                 # zentrale Formular-Abläufe (verändert Daten!)
```

- `ui_crawl.py` meldet sich mit jeder Demo-Rolle an und prüft je Seite: HTTP-Status, JS-Fehler, fehlgeschlagene Requests, Template-Rückstände, englische Standardtexte, leere Tabellen, horizontales Überlaufen (1366 px und 390 px), kaputte Bilder sowie die Rechte (403 statt 500, keine Menüpunkte ohne Recht). Keine POST-Aktionen.
- `ui_klickpfade.py` führt die Abläufe Artikel → Bestellung → Wareneingang/QS → FA/Laufkarte → Stempelterminal → Angebot bis ZUGFeRD-Rechnung → Bankimport → Mahnvorschlag → Bericht-Export → Suche aus. **Danach Demodaten neu laden** (DB neu anlegen, `migrate`, `erp_grunddaten`, `erp_demodaten`).
- Ergebnis: `tests_ui/ui_bericht.md` (Teil A Crawl, Teil B Klickpfade, Teil C Korrekturen), Screenshots unter `tests_ui/screenshots/` (nicht versioniert). Exit-Code 1 bei Befunden hoch/mittel bzw. fehlgeschlagenen Schritten.


## Lizenz

PYRON ERP ist **dual lizenziert** – Sie wählen eine der beiden Lizenzen:

| Lizenz | Für wen | Datei |
|---|---|---|
| **GNU AGPL v3** (oder später) | Open-Source-Nutzung. Wer die Software verändert und Dritten – auch nur über ein Netzwerk – bereitstellt, muss den Quellcode der veränderten Fassung unter der AGPL v3 offenlegen. | [`LICENSE`](LICENSE) (Originaltext, englisch) |
| **Kommerzielle Lizenz** | Unternehmen und Partner, die die Software intern anpassen möchten, ohne die AGPL-Pflichten zu übernehmen. | [`COMMERCIAL_LICENSE.md`](COMMERCIAL_LICENSE.md) (Entwurf) |

- Übersicht und Erläuterung: [`LICENSE.md`](LICENSE.md).
- Änderungen und Anpassungen für Dritte nur durch den Lizenzgeber oder von ihm autorisierte Partner;
  **kostenpflichtige Addons, Anpassungen und Erweiterungen exklusiv durch den Lizenzgeber**.
- **Beiträge** werden nur nach Abstimmung und auf Grundlage des Contributor License Agreement (CLA) angenommen,
  damit sie unter beiden Lizenzen verteilt werden können – siehe [`CONTRIBUTING.md`](CONTRIBUTING.md).
- Bibliotheken Dritter unterliegen ihren eigenen Lizenzen.
- SPDX-Kennung des Projekts: `AGPL-3.0-or-later OR LicenseRef-Commercial`.

**Lizenzgeber und Kontakt:** Markus Feicht · [markus.feicht78@gmail.com](mailto:markus.feicht78@gmail.com)

*Die kommerzielle Lizenz und das CLA sind Entwürfe und sollten vor Verwendung rechtlich geprüft werden.*
