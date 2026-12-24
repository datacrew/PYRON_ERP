# Datenmodell – Phasen 1 bis 6 und Dokumentenmanagement

Stand: Phase 3 (Produktion). Lager, Einkauf und Wareneingang siehe Abschnitt [Phase 2](#phase-2--lager-einkauf-wareneingang), Fertigung/BDE/Akkord siehe [Phase 3](#phase-3--produktion-bde-akkord). Tabellennamen folgen dem Django-Schema `<app>_<modell>`
(z. B. `belege_beleg`). Primärschlüssel ist jeweils `id` (bigint). Geldbeträge sind `numeric` (Decimal),
nie Gleitkomma.

## Übersicht

```mermaid
erDiagram
    USER }o--o{ GROUP : "ist Mitglied (auth_user_groups)"
    GROUP ||--o{ PERMISSION : "Gruppenrechte (auth_group_permissions)"
    USER }o--o{ PERMISSION : "Direktrechte (auth_user_user_permissions)"
    GROUP ||--o| GRUPPENPROFIL : "ERP-Zusatzangaben"
    USER ||--o| LDAPKONTO : "stammt aus LDAP"
    GROUP ||--o{ LDAPGRUPPENZUORDNUNG : "Ziel des Mappings"
    MODUL ||--o{ PERMISSION : "core.modul_<code>_<aktion>"
    USER ||--o{ AUDITLOG : "verursacht"

    EINHEIT ||--o{ ARTIKEL : "Mengeneinheit"
    STEUERSATZ ||--o{ ARTIKEL : "Umsatzsteuer"
    ZAHLUNGSBEDINGUNG ||--o{ GESCHAEFTSPARTNER : "Standard"
    GESCHAEFTSPARTNER ||--o{ ADRESSE : "hat"
    GESCHAEFTSPARTNER ||--o{ ANSPRECHPARTNER : "hat"
    ARTIKEL ||--o{ STUECKLISTE : "wird gefertigt nach"
    STUECKLISTE ||--o{ STUECKLISTENPOSITION : "enthält"
    ARTIKEL ||--o{ STUECKLISTENPOSITION : "ist Komponente in"
    ARTIKEL ||--o{ ARBEITSPLAN : "wird gefertigt mit"
    ARBEITSPLAN ||--o{ ARBEITSGANG : "besteht aus"

    GESCHAEFTSPARTNER ||--o{ BELEG : "Empfänger/Absender"
    ZAHLUNGSBEDINGUNG ||--o{ BELEG : "gilt für"
    BELEG ||--o{ BELEGPOSITION : "enthält"
    ARTIKEL ||--o{ BELEGPOSITION : "optional"
    USER ||--o{ BELEG : "erstellt/freigegeben/festgeschrieben/storniert"
    BELEG |o--o| BELEG : "Vorgänger in Hash-Kette (über Prüfsumme)"

    MANDANT {
        string name
        string strasse
        string plz
        string ort
        string ust_id
        string steuernummer
        string handelsregister
        string iban
        string bic
        string kontenrahmen "SKR03 oder SKR04"
    }
    MODUL {
        slug code UK
        string name
        bool aktiv
        bool pflicht
        int reihenfolge
        string url_name
        json geplant
    }
    GROUP {
        string name UK "Django auth.Group, im ERP als Proxy Rolle"
    }
    PERMISSION {
        string codename "modul_<code>_<aktion>"
        fk content_type "core.modul"
        string name
    }
    GRUPPENPROFIL {
        fk gruppe PK
        text beschreibung
        bool standard "Standardprofil aus profile.py"
        json bekannte_module "von erp_profile bereits berücksichtigte Module"
    }
    NUMMERNKREIS {
        slug code UK "z. B. BELEG_RECHNUNG"
        string praefix
        bool jahresbezogen
        int stellen
        int naechste_nummer
        int aktuelles_jahr
    }
    AUDITLOG {
        datetime zeitpunkt
        fk benutzer
        string aktion "anlegen/aendern/loeschen/zuordnung"
        string app_label
        string modell
        string objekt_id
        json aenderungen "Feld: alt -> neu"
    }
    ARTIKEL {
        string artikelnummer UK
        string bezeichnung
        string art "ROHSTOFF/HALBZEUG/WERKZEUG/BETRIEBSMITTEL/FERTIGARTIKEL/HANDELSWARE"
        fk einheit
        bool chargenpflicht
        bool seriennummernpflicht "impliziert chargenpflicht"
        bool mhd_pflicht "impliziert chargenpflicht"
        int mindestrestlaufzeit_tage "für Auslieferung (FEFO)"
        fk steuersatz
        decimal einkaufspreis
        decimal verkaufspreis
        decimal gewicht_kg "Bruttogewicht"
        decimal nettogewicht_kg
        string ean
        string zolltarifnummer "8/10-stellig (P5 C1)"
        string ursprungsland "ISO Alpha-2"
        bool praeferenzberechtigt
    }
    GESCHAEFTSPARTNER {
        string nummer UK "aus Nummernkreis PARTNER"
        string name
        bool ist_kunde
        bool ist_lieferant
        string ust_id
        string leitweg_id
        string gln
        fk zahlungsbedingung
        string debitorenkonto
        string kreditorenkonto
    }
    ADRESSE {
        fk partner
        string typ "HAUPT/RECHNUNG/LIEFER"
        string strasse
        string plz
        string ort
        string land
    }
    ANSPRECHPARTNER {
        fk partner
        string vorname
        string nachname
        string funktion
        string email
    }
    STUECKLISTE {
        fk artikel
        int version
        decimal basismenge
        bool aktiv
    }
    STUECKLISTENPOSITION {
        fk stueckliste
        int position
        fk komponente
        decimal menge
    }
    ARBEITSPLAN {
        fk artikel
        int version
        bool aktiv
    }
    ARBEITSGANG {
        fk arbeitsplan
        int position
        string bezeichnung
        fk arbeitsplatz "seit Phase 3"
        decimal ruestzeit_min
        decimal stueckzeit_min
        string lohngruppe
        string lohnart "AKKORD | ZEITLOHN (ersetzt akkordfaehig)"
    }
    KONTO {
        string kontenrahmen "SKR03/SKR04"
        string nummer
        string bezeichnung
        string kontoart
    }
    STEUERSATZ {
        string code UK
        decimal satz
    }
    ZAHLUNGSBEDINGUNG {
        string code UK
        int tage_netto
        int skonto_tage
        decimal skonto_prozent
    }
    BELEGVORLAGE {
        string name
        string belegart "leer = Standard"
        text html "Django-Template"
        bool aktiv
    }
    BELEG {
        string belegart
        string nummer UK "erst ab Freigabe"
        string status "ENTWURF/FREIGEGEBEN/FESTGESCHRIEBEN/STORNIERT"
        fk partner
        json partner_daten "Adress-Snapshot ab Freigabe"
        date belegdatum
        date leistungsdatum
        decimal summe_netto
        decimal summe_steuer
        decimal summe_brutto
        int ketten_index UK "Position in der GoBD-Kette"
        string pruefsumme "SHA-256"
        string vorgaenger_pruefsumme
        file pdf "Archiv-PDF"
        string pdf_pruefsumme
        text storno_grund
    }
    BELEGPOSITION {
        fk beleg
        int position
        fk artikel
        string bezeichnung
        decimal menge
        string einheit
        decimal einzelpreis
        decimal rabatt_prozent
        decimal steuersatz "Wert zum Belegzeitpunkt"
        decimal betrag_netto
    }
```

`MANDANT`, `NUMMERNKREIS`, `KONTO`, `BELEGVORLAGE` haben keine Fremdschlüssel; Nummernkreise werden über
ihren `code` angesprochen (`PARTNER`, `BELEG_<BELEGART>`).

## Wichtige Regeln

| Bereich | Regel | Umsetzung |
|---|---|---|
| Rechte | Django-Permission `core.modul_<modul>_<aktion>` je Modul × Aktion; wirksam = Direktrechte ∪ Rechte aller Gruppen des Benutzers (additiv) | `core.rechte.effektive_modulrechte()`, `core.permissions.rechte_fuer()` |
| Navigation | Menü/Dashboard zeigen nur aktive Module mit Recht `lesen` | Kontextprozessor + `rechte_fuer()` |
| Module | Inaktives Modul ist für alle gesperrt | Registry + Rechteprüfung |
| Nummernkreise | lückenlos, transaktionssicher, Jahreswechsel | `SELECT … FOR UPDATE` in `naechste_nummer()` |
| Belegnummer | wird erst bei Freigabe vergeben | `belege.services.freigeben()` |
| Steuersatz in Position | wird als Wert kopiert, nicht referenziert | spätere Satzänderungen verändern alte Belege nicht |
| Partneradresse im Beleg | Snapshot (`partner_daten`) ab Freigabe | Änderungen am Stamm wirken nicht rückwirkend |
| GoBD | festgeschriebene/stornierte Belege unveränderbar | Code-Sperre + PL/pgSQL-Trigger + Hash-Kette |
| Stücklisten | mehrstufig, zyklenfrei | `Stueckliste.aufloesen()` wirft `StuecklistenFehler` bei Zyklus |
| Löschen | Stammdaten mit Verwendung sind geschützt | `on_delete=PROTECT` |

### Benutzergruppen & Berechtigungsprofile (P0 / Punkt 5)
- Es gibt **kein eigenes Rechtemodell** mehr: Modulrechte sind Django-Permissions am ContentType `core.modul`
  mit dem Codename `modul_<modulcode>_<aktion>` (Aktionen `lesen`, `anlegen`, `aendern`, `freigeben`,
  `loeschen`). `module_synchronisieren()` legt sie nach jedem `migrate` für alle Module an.
- `core.Rolle` ist ein **Proxy-Modell auf `auth.Group`**; `GruppenProfil` (1:1 zur Gruppe) hält Beschreibung,
  Standard-Kennzeichen und die Liste der von `erp_profile` bereits berücksichtigten Module.
- Wirksame Rechte = Direktrechte des Benutzers ∪ Rechte aller seiner Gruppen, gefiltert auf aktive Module;
  Superuser haben alle Rechte in aktiven Modulen. Fremde (nicht-ERP-)Permissions einer Gruppe bleiben beim
  Speichern der Rechte-Matrix unverändert.
- Migration `core 0003_gruppenprofil_rechte_uebernehmen`: jede alte Rolle → Gruppe (Einkauf → „Sachbearbeiter
  Einkauf“, Lager → „Lagerist“, bei Namenskonflikt „<Name> (ERP)“), Mitglieder → `user.groups`, jedes gesetzte
  Bool-Feld einer `core_recht`-Zeile → Permission. `core 0004_rolle_als_gruppe` entfernt `core_recht` und
  `core_rolle`. Die Rückrichtung baut Rollen/Rechte aus den Gruppen wieder auf (Direktrechte gehen dabei verloren).

### LDAP / Active Directory (P0 / Punkt 4)

| Tabelle | Wichtige Felder | Bedeutung |
|---|---|---|
| `core_ldapgruppenzuordnung` | `ldap_gruppe` (DN, normalisiert: Kleinschreibung, ohne Leerzeichen um `,`/`=`; eindeutig je Zielgruppe), `gruppe` → `auth_group`, `aktiv`, `bemerkung` | Mapping AD-/LDAP-Gruppe → Berechtigungsprofil; eine LDAP-Gruppe darf auf mehrere Profile zeigen |
| `core_ldapkonto` | `benutzer` (1:1 → `auth_user`), `dn`, `letzte_synchronisation`, `ldap_gruppen` (JSON, zuletzt gelesene Gruppen-DNs), `sync_gruppen` (JSON, von LDAP vergebene Gruppen-IDs), `gesperrt_durch_ldap` | Kennzeichen „Benutzer stammt aus LDAP“ samt Sync-Stand |

- Ein Benutzer mit `LdapKonto` ist LDAP-Benutzer und hat ein unbrauchbares Passwort; ohne `LdapKonto` ist er lokal.
- Gruppenzuordnung wie bisher über `auth_user_groups`; `sync_gruppen` merkt sich im Modus `ergaenzen`, welche
  Gruppen LDAP selbst vergeben hat – nur diese entfernt der Abgleich wieder.
- `gesperrt_durch_ldap` unterscheidet eine Sperre aus dem Verzeichnis (wird bei Freigabe automatisch aufgehoben)
  von einer Deaktivierung im ERP (bleibt bestehen).
- Migration `core 0005_ldap_anbindung`; Änderungen an `letzte_synchronisation` erzeugen keinen Audit-Eintrag.

### Performance-Indizes und Cache (P0 / Punkt 17)

| Tabelle | Index | Definition | Zweck |
|---|---|---|---|
| `belege_beleg` | `beleg_datum_desc_idx` | (belegdatum DESC, id DESC) | Belegliste, Sortierung |
| `belege_beleg` | `beleg_art_status_datum_idx` | (belegart, status, belegdatum DESC) | gefilterte Listen |
| `belege_beleg` | `beleg_nummer_trgm_idx`, `beleg_betreff_trgm_idx` | GIN `gin_trgm_ops` auf `UPPER(nummer)` / `UPPER(betreff)` | Teiltextsuche |
| `stammdaten_artikel` | `artikel_nummer_trgm_idx`, `artikel_bez_trgm_idx` | GIN Trigramm auf `UPPER(...)` | Artikelsuche |
| `stammdaten_geschaeftspartner` | `partner_nummer_trgm_idx`, `partner_name_trgm_idx` | GIN Trigramm auf `UPPER(...)` | Partnersuche, Belegsuche nach Partner |
| `fibu_buchung` | `buchung_datum_desc_idx` | (belegdatum DESC, id DESC) | Buchungsjournal |
| `fibu_buchung` | `buchung_erfasst_idx` | partiell `WHERE status = 'ERFASST'` | Zähler „nicht festgeschrieben“ |
| `fibu_buchung` | `buchung_quelle_idx` | (quelle) | Quellen-Filter (Loose Index Scan) |
| `fibu_buchungszeile` | `bzeile_konto_saldo_idx` | (konto) INCLUDE (soll, haben) | Kontosalden |
| `fibu_offenerposten` | `op_offen_faellig_idx` | (art, faellig_am) partiell `WHERE offen <> 0` | OP-Liste, Überfälligkeit |

Alle Indizes werden per `AddIndexConcurrently` angelegt (Migrationen `stammdaten 0005`, `belege 0003`,
`fibu 0005`; Extension `pg_trgm` per `TrigramExtension`). Der Django-Cache enthält keine Tabellendaten mit
GoBD-Bezug – nur Rechte/Menü, aktive Module, Mandant für die Kopfzeile und Kennzahlen (Details
`docs/PERFORMANCE.md`, Abschnitt 6).

### Dashboard-Layouts (P0 / Punkt 14)

| Tabelle | Feld | Typ | Bedeutung |
|---|---|---|---|
| `core_dashboardlayout` | `benutzer_id` | OneToOne → `auth_user`, NULL | persönliches Layout |
| | `gruppe_id` | OneToOne → `auth_group`, NULL | Rollen-Standard der Gruppe/des Profils |
| | `widgets` | JSON | geordnete Liste `[{"code": "op_ueberfaellig", "groesse": "klein"}, …]` |
| | `geaendert_am`, `geaendert_von_id` | Zeitstempel, FK → `auth_user` | letzte Änderung |

Regeln:
- Eine Check-Constraint stellt sicher, dass genau eines von `benutzer` und `gruppe` gesetzt ist. Je Benutzer bzw. Gruppe gibt es höchstens ein Layout.
- Reihenfolge der Auflösung: persönliches Layout, sonst die Standards aller Gruppen des Benutzers (alphabetisch,
  ohne Doppelte), sonst der eingebaute Standard. Das Laden kostet eine Query.
- Codes und Größen (`klein`, `mittel`, `gross`) werden beim Speichern normalisiert. Unbekannte Codes werden verworfen,
  höchstens 30 Einträge. Widgets ohne Recht bleiben gespeichert, werden aber nicht angezeigt.
- Widgets selbst sind keine Tabellen, sie sind im Code registriert (`apps/core/widgets.py`).
- Migration `core 0006_dashboard_layout`.

### Einführung/Onboarding (P0 / Punkt 16)

| Tabelle | Feld | Typ | Bedeutung |
|---|---|---|---|
| `core_einfuehrung` | `benutzer_id` | OneToOne → `auth_user` | eine Zeile je Benutzer |
| | `erledigt` | JSON | Codes der abgehakten Schritte, z. B. `["allgemein_hilfe", "fibu_journal"]` |
| | `ausgeblendet` | Boolean | vom Benutzer übersprungen |
| | `gestartet_am`, `abgeschlossen_am` | Zeitstempel | Start bzw. (Neu-)Start, Abschluss aller Schritte |
| | `zurueckgesetzt_am`, `zurueckgesetzt_von_id` | Zeitstempel, FK → `auth_user`, NULL | letzter Admin-Reset |

Regeln:
- Die Zeile entsteht erst bei der ersten Aktion. Ohne Zeile gilt die Einführung als neu und erscheint auf der
  Startseite.
- Die Schritte selbst sind keine Tabelle. Sie sind im Code registriert (`apps/core/onboarding.py`, `SCHRITTE`,
  `PROFIL_SCHRITTE`). Welche Schritte ein Benutzer sieht, ergibt sich zur Laufzeit aus seinen Gruppen/Profilen und
  Rechten; nachträglich entzogene Rechte blenden Schritte aus, ohne gespeicherte Codes zu löschen.
- Reine Bedienhilfe ohne GoBD-Bezug: Änderungen durch den Benutzer werden nicht protokolliert, das Zurücksetzen
  durch Administratoren oder das Command schreibt einen Audit-Log-Eintrag.
- Hilfeartikel sind keine Tabelle, sie liegen als Dateien unter `hilfe/*.md`.
- Migration `core 0007_einfuehrung`.

### Hintergrundaufträge (P1 / Punkt 18, `apps/jobs`)

| Tabelle | Feld | Typ | Bedeutung |
|---|---|---|---|
| `jobs_job` | `typ`, `titel` | Text | registrierte Auftragsart (z. B. `reporting.export`), Anzeige |
| | `parameter`, `ergebnis` | JSON | Eingaben bzw. Ergebnis (z. B. Befehlsausgabe, Zeilenzahl) |
| | `status` | Text | `WARTEND`, `LAEUFT`, `ERLEDIGT`, `FEHLER`, `ABGEBROCHEN` |
| | `prioritaet`, `geplant_fuer` | Zahl, Zeitstempel | Reihenfolge (kleiner = früher), frühester Start |
| | `versuche`, `max_versuche` | Zahl | Wiederholversuche mit wachsendem Abstand |
| | `eindeutig` | Text | Eindeutigkeitsschlüssel; höchstens ein wartender/laufender Auftrag je Schlüssel |
| | `fortschritt`, `fortschritt_text` | Zahl (0–100), Text | Fortschritt für die Anzeige |
| | `fehler` | Text | Fehlermeldung (bei Wiederholung die letzte) |
| | `datei`, `dateiname` | Datei, Text | Ergebnisdatei unter `MEDIA_ROOT/jobs/JJJJ/MM/` |
| | `abbruch_angefordert` | Boolean | vom Benutzer angeforderter Abbruch |
| | `erstellt_von_id`, `zeitplan_id`, `erneut_von_id` | FK → `auth_user`, `jobs_zeitplan`, `jobs_job`, NULL | Herkunft |
| | `erstellt_am`, `gestartet_am`, `beendet_am`, `heartbeat_am`, `worker` | Zeitstempel, Text | Verlauf, Lebenszeichen, bearbeitender Worker |
| `jobs_zeitplan` | `name`, `typ`, `parameter`, `beschreibung` | Text, JSON | wiederkehrender Auftrag |
| | `intervall_minuten`, `aktiv` | Zahl, Boolean | Abstand (1 Minute bis 31 Tage), nur aktive laufen |
| | `naechster_lauf`, `letzter_lauf`, `letzter_job_id` | Zeitstempel, FK → `jobs_job` | Planung |
| `jobs_worker` | `name`, `rechner`, `pid` | Text, Zahl | Worker-Prozess (Standardname `Rechner:PID`) |
| | `gestartet_am`, `heartbeat_am`, `beendet` | Zeitstempel, Boolean | Lebenszeichen; aktiv, solange jünger als `ERP_JOBS_WORKER_TOLERANZ_SEKUNDEN` |
| | `aktueller_job_id`, `verarbeitet` | FK → `jobs_job`, Zahl | aktueller Auftrag, Zähler |

Regeln:
- Abholen per `SELECT … FOR UPDATE SKIP LOCKED` über den Teilindex `jobs_wartend_idx` (nur `WARTEND`), dadurch
  bekommen mehrere Worker nie denselben Auftrag.
- Eindeutigkeit über einen bedingten Unique-Index `jobs_eindeutig_aktiv` (nur wartend/laufend, Schlüssel nicht leer).
- Betriebsdaten ohne GoBD-Bezug: `jobs_job` und `jobs_worker` stehen nicht im Audit-Log (sonst schreibt jeder
  Herzschlag einen Eintrag); Änderungen an Zeitplänen werden protokolliert. Fachliche Buchungen und Belege, die ein
  Auftrag erzeugt, laufen über die üblichen Wege und werden wie gewohnt protokolliert.
- Aufbewahrung: erledigte/abgebrochene Aufträge nach `ERP_JOBS_AUFBEWAHRUNG_TAGE` (30), fehlgeschlagene nach
  `ERP_JOBS_AUFBEWAHRUNG_FEHLER_TAGE` (90) löschen, samt Ergebnisdatei (Zeitplan „Erledigte Aufträge aufräumen“).
  Exportdateien sind Kopien von Auswertungen und keine aufbewahrungspflichtigen Originalbelege.
- Auftragsarten sind keine Tabelle, sie sind im Code registriert (`apps/jobs/registry.py`, `jobtypen.py` je App).
- Migration `jobs 0001_initial`.

### Lieferantenkatalog (P1 / Punkt 6, `apps/einkauf`)

| Tabelle | Feld | Typ | Bedeutung |
|---|---|---|---|
| `einkauf_lieferantenartikel` | `lieferant_id`, `artikel_id` | FK → `stammdaten_geschaeftspartner`, `stammdaten_artikel` (CASCADE) | Lieferant und Artikel |
| | `lieferanten_artikelnummer`, `lieferanten_bezeichnung` | Text | Nummer (indiziert) und Bezeichnung beim Lieferanten |
| | `einkaufspreis`, `waehrung` | Dezimal (4 NK), Text (3) | Grundpreis je Preiseinheit, Standard `EUR` |
| | `preiseinheit` | Dezimal | Preis gilt je n Bestelleinheiten (Standard 1, > 0) |
| | `bestelleinheit`, `umrechnungsfaktor` | Text, Dezimal | Einheit des Lieferanten; Lagereinheiten je Bestelleinheit (Standard 1, > 0) |
| | `mindestmenge`, `verpackungseinheit` | Dezimal | in Bestelleinheit; 0 = keine Vorgabe (nur Hinweis) |
| | `lieferzeit_tage` | Zahl | Grundlage des Liefertermin-Vorschlags |
| | `gueltig_ab`, `gueltig_bis` | Datum, NULL | Gültigkeitszeitraum (offen = unbegrenzt) |
| | `hauptlieferant`, `aktiv` | Boolean | höchstens ein Hauptlieferant je Artikel (fachlich), inaktive Einträge gelten nie |
| | `bemerkung`, `geaendert_am` | Text, Zeitstempel | |
| `einkauf_lieferantenpreisstaffel` | `lieferantenartikel_id` | FK → `einkauf_lieferantenartikel` (CASCADE) | |
| | `ab_menge`, `preis` | Dezimal | Staffel ab Menge (Bestelleinheit, > 0), Preis je Preiseinheit (≥ 0) |

Regeln:
- Eindeutig je `lieferant`, `artikel`, `gueltig_ab` (`NULLS NOT DISTINCT`); Zeiträume desselben Paares dürfen sich
  nicht überschneiden (Prüfung in Formular, Import und API). Check-Constraints: Faktoren positiv,
  `gueltig_bis ≥ gueltig_ab`; Staffel eindeutig je `ab_menge`.
- Gültiger Eintrag zum Stichtag: aktiv und Datum im Zeitraum; bei mehreren gewinnt das jüngste `gueltig_ab`.
- Staffelpreis = Preis der höchsten Staffel mit `ab_menge ≤ Menge` (in Bestelleinheit), sonst `einkaufspreis`.
  Preis je Lagereinheit für die Bestellposition = Staffelpreis ÷ `preiseinheit` ÷ `umrechnungsfaktor` (4 NK).
- Keine Verknüpfung zu `einkauf_bestellposition`: Positionen speichern die übernommenen Werte als Kopie. Änderungen
  oder Löschungen im Katalog wirken nicht auf bestehende Bestellungen (freigegebene Bestellungen sind ohnehin
  unveränderlich). Änderungen am Katalog stehen im Audit-Log.
- Index `einkauf_la_artikel_haupt` (`artikel`, `hauptlieferant`) für Bestellvorschlag und Suche.
- Migrationen `einkauf 0003_lieferantenkatalog` (Tabellen) und
  `einkauf 0004_lieferantenkatalog_uebernahme` (verlustfreie, idempotente Übernahme: bevorzugte Lieferanten aus
  `lager_artikellager` als Hauptlieferant mit EK des Artikels und WBZ als Lieferzeit, Lieferant/Artikel-Paare aus
  nicht stornierten Bestellungen mit letztem Preis und letzter Lieferanten-Art.-Nr.).

### Forecasting & Bestellvorschläge (P2 / Punkt 12, `apps/einkauf`)

```mermaid
erDiagram
    Artikel ||--o| Prognoseeinstellung : "Verfahren je Artikel (fehlt = AUTO)"
    Artikel ||--o| Prognose : "letzte Prognose"
    Prognoselauf ||--o{ Prognose : "berechnet"
    Prognoselauf ||--o{ Bestellvorschlag : "erzeugt"
    Artikel ||--o{ Bestellvorschlag : ""
    Geschaeftspartner |o--o{ Bestellvorschlag : "Lieferant (leer = fehlt)"
    Bestellvorschlag |o--o| BestellPosition : "nach Übernahme"
    Bestellvorschlag ||--o{ BestellvorschlagProtokoll : "unveränderlich"
```

| Tabelle | Feld | Typ | Bedeutung |
|---|---|---|---|
| `einkauf_prognoseeinstellung` | `artikel_id` | 1:1 → `stammdaten_artikel` (CASCADE) | ohne Eintrag gilt AUTO mit Standardwerten |
| | `methode` | Text | `AUTO`, `GD` (gleitender Durchschnitt), `ES` (exponentielle Glättung), `SAISON` |
| | `perioden`, `alpha` | Zahl 1–24 (Standard 3), Dezimal 0,01–1 (Standard 0,3) | Parameter GD bzw. ES/Saison |
| | `aktiv` | Boolean | aus = weder Prognose noch Vorschlag (Auslaufartikel) |
| | `geaendert_von_id`, `geaendert_am` | FK → Benutzer (SET_NULL), Zeitstempel | |
| `einkauf_prognoselauf` | `gestartet_am`, `beendet_am`, `gestartet_von_id` | Zeitstempel, FK → Benutzer | |
| | `quelle` | Text | `OBERFLAECHE`, `JOB`, `BEFEHL`, `API` |
| | `artikel_anzahl`, `vorschlaege_anzahl`, `dauer_sekunden`, `meldung` | Zahl, Dezimal, Text | Ergebnis |
| `einkauf_prognose` | `artikel_id` | 1:1 → `stammdaten_artikel` (CASCADE) | wird je Lauf ersetzt |
| | `lauf_id` | FK → `einkauf_prognoselauf` (SET_NULL) | |
| | `methode`, `mape`, `vergleich` | Text, Dezimal (1 NK, NULL), JSON | verwendetes Verfahren, MAPE %, MAPE je Verfahren |
| | `historie`, `werte` | JSON | Verbrauch je Monat (Ist), Prognose je Monat (Horizont) |
| | `monatsbedarf`, `tagesbedarf`, `berechnet_am` | Dezimal (3 bzw. 4 NK), Zeitstempel | |
| `einkauf_bestellvorschlag` | `lauf_id`, `artikel_id`, `lieferant_id` | FK (SET_NULL, PROTECT, PROTECT/NULL) | |
| | `menge`, `menge_berechnet` | Dezimal (3 NK) | aktuelle bzw. ursprünglich berechnete Menge (Check `menge > 0`) |
| | `einzelpreis` | Dezimal (4 NK), NULL | je Lagereinheit (Katalog-Staffel bzw. Artikel-EK) |
| | `bedarfstermin`, `liefertermin` | Datum | Bestand erreicht den Sicherheitsbestand bzw. heute + WBZ |
| | `kritisch` | Boolean | verfügbarer Bestand < Sicherheitsbestand |
| | `begruendung`, `details` | Text, JSON | Klartext und Rechenwerte (frei, reserviert, FA, Stückliste, bestellt, Schwellen …) |
| | `status` | Text (indiziert) | `OFFEN`, `GEAENDERT`, `UEBERNOMMEN`, `VERWORFEN` |
| | `bearbeitet_von_id`, `bearbeitet_am`, `verwerfgrund` | FK, Zeitstempel, Text | |
| | `bestellposition_id` | FK → `einkauf_bestellposition` (SET_NULL) | Position im erzeugten Bestellentwurf |
| `einkauf_bestellvorschlagprotokoll` | `vorschlag_id` | FK → `einkauf_bestellvorschlag` (PROTECT) | |
| | `zeitpunkt`, `benutzer_id`, `aktion`, `vorher`, `nachher`, `text` | | `GEAENDERT`, `VERWORFEN`, `UEBERNOMMEN`; Vorher/Nachher als JSON |

Regeln:
- Verbrauch je Monat = Lagerabgänge mit Quelle Lieferschein oder Produktion minus Lieferschein-Storno, gruppiert
  in einer Abfrage; der laufende Monat zählt nicht (`prognose.verbrauch()`).
- MAPE: Ex-post-Prognose der letzten 12 Monate je Verfahren, Monate ohne Verbrauch ausgeschlossen; AUTO nimmt den
  kleinsten MAPE, bei Gleichstand GD vor ES vor Saison; Saison erst ab 24 Monaten Historie (`prognose.berechnen()`).
- Disposition: verfügbar = frei − reserviert − FA-Material − Stücklistenbedarf + offen bestellt (inkl. Entwürfe);
  Auslöser verfügbar < max(Meldebestand, Sicherheitsbestand + Tagesbedarf × WBZ); Ziel = max(Meldebestand,
  Sicherheitsbestand + Tagesbedarf × (WBZ + Reichweite)); Menge = max(Netto, Losgröße, Mindestmenge), auf
  Verpackungseinheit gerundet (`disposition.rechnen()`). Eigenfertigungsartikel (aktive Stückliste + Arbeitsplan)
  werden nicht vorgeschlagen.
- Ein Lauf löscht nur Vorschläge im Status `OFFEN` der betroffenen Artikel; Artikel mit geändertem Vorschlag oder
  innerhalb der Sperrfrist (`ERP_FORECAST_VERWERFEN_TAGE`) verworfenem Vorschlag erhalten keinen neuen.
- Aktionen sperren die Zeile (`SELECT … FOR UPDATE OF`), prüfen das Modulrecht (ändern/verwerfen: `aendern`,
  übernehmen: `anlegen`) und schreiben `BestellvorschlagProtokoll` (Code verhindert Ändern/Löschen) sowie Audit-Log.
- Übernahme: je Lieferant eine `einkauf_bestellung` im Status Entwurf **ohne Nummer** (Nummer erst bei Freigabe,
  GoBD-Nummernkreis); Vorschläge ohne Lieferant werden übersprungen.
- Index `einkauf_vorschlag_status_lief` (`status`, `lieferant`); Migration `einkauf 0005_forecasting` (nur neue
  Tabellen, keine Datenänderung).

### Lieferantenqualität (P2 / Punkt 9, `apps/qualitaet`)

```mermaid
erDiagram
    Geschaeftspartner ||--o| Lieferantenstatus : "Qualitätsstatus (fehlt = freigegeben)"
    Geschaeftspartner ||--o{ Abweichung : "Lieferant"
    Wareneingang |o--o{ Abweichung : ""
    WEPosition |o--o{ Abweichung : ""
    Bestellung |o--o{ Abweichung : ""
    Charge |o--o{ Abweichung : ""
    Geschaeftspartner ||--o{ Lieferantenbewertung : "festgeschrieben"
    Abweichung |o--o{ Qualitaetsprotokoll : "unveränderlich"
    Geschaeftspartner ||--o{ Qualitaetsprotokoll : ""
```

| Tabelle | Feld | Typ | Bedeutung |
|---|---|---|---|
| `qualitaet_lieferantenstatus` | `lieferant_id` | 1:1 → `stammdaten_geschaeftspartner` (PROTECT) | ohne Eintrag gilt „freigegeben“ |
| | `status` | Text | `FREIGEGEBEN`, `BEDINGT`, `GESPERRT` (gesperrt = keine Bestellfreigabe, Anfragen erlaubt) |
| | `verschaerfte_pruefung` | Boolean | jede WE-Position geht in die QS-Prüfung |
| | `grund`, `naechste_pruefung`, `geaendert_von_id`, `geaendert_am` | Text, Datum, FK, Zeitstempel | Pflichtbegründung bei bedingt/gesperrt |
| `qualitaet_abweichung` | `nummer` | Text, eindeutig | Nummernkreis `QS_ABWEICHUNG` (`QA-JJJJ-NNNNN`) |
| | `lieferant_id`, `wareneingang_id`, `we_position_id`, `bestellung_id`, `artikel_id`, `charge_id` | FK (alle PROTECT; Lieferant Pflicht, übrige optional) | Bezug |
| | `art` | Text | `QUALITAET`, `MENGE`, `TERMIN`, `PREIS`, `DOKUMENTE`, `VERPACKUNG`, `SONSTIGE` |
| | `schwere` | Text | `GERING`, `MITTEL`, `KRITISCH` (Abzug 0/2/5 Punkte) |
| | `status` | Text | `OFFEN`, `GEMELDET`, `MASSNAHMEN`, `ABGESCHLOSSEN`, `STORNIERT` |
| | `forderung`, `lieferant_referenz`, `menge_betroffen` (> 0 oder NULL), `einheit` | Text, Dezimal (3 NK) | |
| | `titel`, `beschreibung` (D2), `sofortmassnahme` (D3), `ursache` (D4), `korrekturmassnahme` (D5/D6), `vorbeugemassnahme` (D7), `wirksamkeit` (D8) | Text | 8D-Felder |
| | `erkannt_am`, `frist_antwort`, `gemeldet_am`, `abgeschlossen_am`, `abgeschlossen_von_id` | Datum/Zeitstempel/FK | Frist beim Melden vorbelegt (14 Tage) |
| | `kosten`, `gutschrift` | Dezimal (2 NK), Check ≥ 0 | interne Folgekosten, Belastung Lieferant |
| | `automatisch`, `erstellt_von_id`, `erstellt_am`, `geaendert_am` | Boolean, FK, Zeitstempel | `automatisch` = aus QS-Sperre |
| `qualitaet_lieferantenbewertung` | `lieferant_id`, `von`, `bis` | FK (PROTECT), Datum; eindeutig, Check `bis ≥ von` | festgeschriebener Zeitraum |
| | `lieferungen`, `termintreue`, `mengentreue`, `qualitaet`, `preistreue`, `ppm`, `abweichungen`, `abzug`, `punkte`, `klasse` | Zahl, Dezimal (1 NK) | Kennzahlen; Klasse `A`, `B`, `C`, `-` |
| | `details`, `bemerkung`, `erstellt_von_id`, `erstellt_am` | JSON, Text, FK, Zeitstempel | Gewichte/Toleranzen/Zählwerte beim Festschreiben |
| `qualitaet_qualitaetsprotokoll` | `lieferant_id`, `abweichung_id` | FK (PROTECT) | |
| | `zeitpunkt`, `benutzer_id`, `aktion`, `vorher`, `nachher`, `text` | | `ANGELEGT`, `GEAENDERT`, `STATUS`, `LIEFERANTENSTATUS`, `BEWERTUNG`; feldgenau als JSON |

Regeln:
- Kennzahlen werden nicht gespeichert, sondern je Lieferposition (Wareneingang × Bestellposition) aus
  `wareneingang_weposition` und Abweichungen berechnet (`bewertung.berechnen()`, konstant vier Abfragen).
- Abschluss: mittel/kritisch verlangen D4 und D5/D6, kritisch zusätzlich D8; „Maßnahmen“ verlangt D4.
  Abgeschlossene/stornierte Abweichungen sind schreibgeschützt (`Abweichung.save()`); Wiedereröffnen/Stornieren nur
  über den Service mit Begründung; Löschen ist ausgeschlossen.
- GoBD: Trigger `qualitaet_bewertung_unveraenderlich` und `qualitaet_protokoll_unveraenderlich` (Funktion
  `qualitaet_unveraenderlich()`) verhindern UPDATE/DELETE; beide stehen in `erp_pruefen` (Pflicht-Trigger).
- Bestellfreigabe prüft `Lieferantenstatus.status = GESPERRT` (nur Typ Bestellung); der Wareneingang setzt bei
  `verschaerfte_pruefung` jede Position auf QS-Prüfung; QS-Sperre → automatische Abweichung (on_commit-Ereignis).
- Indizes `qualitaet_abw_status_lief`, `qualitaet_abw_lief_datum`, `qualitaet_abw_frist_offen` (partiell, offene),
  `qualitaet_bew_zeitraum`, `qualitaet_prot_lief`; Migrationen `qualitaet 0001_initial` und `0002_gobd_trigger`
  (nur neue Tabellen, keine Datenänderung).

### Anlagen & Investitionsplanung (P3 / Punkt 2, `apps/anlagen`)

```mermaid
erDiagram
    Anlagenklasse ||--o{ Anlage : ""
    Anlagenklasse |o--o{ Investition : ""
    Konto ||--o{ Anlagenklasse : "Bestands-/AfA-Konto"
    Investition |o--o{ Anlage : "Ist"
    Eingangsrechnung |o--o{ Anlage : "Aktivierung"
    Bestellung |o--o{ Anlage : ""
    Bestellung |o--o{ Investition : ""
    AfaLauf ||--o{ AfaPosition : "unveränderlich"
    Anlage ||--o{ AfaPosition : ""
    AfaLauf |o--|| Buchung : "Sammelbuchung / Storno"
    Anlage |o--o| Buchung : "Abgangsbuchung"
    Anlage |o--o{ Anlagenprotokoll : "unveränderlich"
    Investition |o--o{ Anlagenprotokoll : ""
```

| Tabelle | Feld | Typ | Bedeutung |
|---|---|---|---|
| `anlagen_anlagenklasse` | `code`, `bezeichnung` | Text (Code eindeutig) | z. B. `MASCHINEN`, `PKW`, `GWG`, `SAMMEL` |
| | `bestandskonto_id`, `afa_konto_id` | FK → `fibu_konto` (PROTECT) | Kontenpaar der AfA-Buchung |
| | `methode`, `nutzungsdauer_monate`, `aktiv` | Text, Zahl, Boolean | Vorgaben für neue Anlagen |
| `anlagen_investition` | `nummer` | Text, eindeutig | Nummernkreis `INVESTITION` (`IP-JJJJ-NNNN`) |
| | `titel`, `beschreibung`, `jahr`, `monat`, `kostenstelle`, `klasse_id`, `planbetrag`, `prioritaet` | | Planwerte (nur in Geplant/Genehmigt änderbar); Priorität `1`–`3` |
| | `status` | Text | `GEPLANT`, `GENEHMIGT`, `BESTELLT`, `AKTIVIERT`, `VERWORFEN` |
| | `verantwortlich_id`, `bestellung_id`, `genehmigt_von_id`, `genehmigt_am`, `erstellt_von_id`, `erstellt_am`, `geaendert_am` | FK, Zeitstempel | Vier-Augen-Prüfung über `erstellt_von` ≠ Genehmiger |
| `anlagen_anlage` | `inventarnummer` | Text, eindeutig | Nummernkreis `ANLAGE` (`ANL-NNNNNN`, ohne Jahr) |
| | `bezeichnung`, `klasse_id`, `bestandskonto_id`, `kostenstelle`, `standort`, `seriennummer`, `bemerkung` | | Bestandskonto wird aus der Klasse übernommen |
| | `anschaffungsdatum`, `anschaffungskosten`, `lieferant_id`, `eingangsrechnung_id`, `bestellung_id`, `investition_id` | Datum, Dezimal (2 NK), FK (PROTECT) | Zugang |
| | `methode`, `nutzungsdauer_monate`, `degressiv_satz` | Text, Zahl, Dezimal | `LINEAR`, `DEGRESSIV`, `GWG`, `SAMMELPOSTEN`, `KEINE` |
| | `uebernahme_bis`, `afa_uebernahme` | Datum, Dezimal | Altdatenübernahme (AfA im Vorsystem) |
| | `afa_bis`, `afa_kumuliert` | Datum, Dezimal | Stand der gebuchten AfA (inkl. Übernahme); Buchwert = AK − kumuliert |
| | `status`, `abgangsdatum`, `abgangsart`, `erloes`, `abgang_afa`, `abgang_restbuchwert`, `abgang_buchung_id`, `afa_bis_vor_abgang` | | `AKTIV`/`ABGEGANGEN`; Abgangsart `VERKAUF`, `VERSCHROTTUNG`, `SONSTIGES` |
| `anlagen_afalauf` | `jahr`, `monat`, `status` | Zahl, Text | `GEBUCHT`/`STORNIERT`; partiell eindeutig je Monat für `GEBUCHT` |
| | `summe`, `anzahl`, `buchung_id`, `gebucht_von_id`, `gebucht_am` | | Sammelbuchung in `fibu_buchung` |
| | `storno_buchung_id`, `storniert_von_id`, `storniert_am`, `storno_grund` | | nur der letzte Lauf ist stornierbar |
| `anlagen_afaposition` | `lauf_id`, `anlage_id`, `von`, `bis`, `betrag`, `buchwert_vorher`, `buchwert_nachher`, `afa_bis_vorher` | | AfA je Anlage und Lauf (mehrere Monate bei Nachholung) |
| `anlagen_anlagenprotokoll` | `anlage_id`, `investition_id`, `lauf_id`, `zeitpunkt`, `benutzer_id`, `aktion`, `text`, `daten` | FK (PROTECT), JSON | `ANGELEGT`, `GEAENDERT`, `AFA`, `AFA_STORNO`, `ABGANG`, `ABGANG_STORNO`, `STATUS` |

Regeln:
- Die AfA wird nicht vorab gespeichert, sondern je Anlage aus AK, Methode, Nutzungsdauer und Übernahme berechnet
  (`afa.plan()`, fällige Raten über `afa.faellig()`); der AfA-Lauf schreibt die Monatsraten als `AfaPosition` fest und bucht eine Sammelbuchung je
  Kontenpaar (Quelle `anlagen_afa`). Storno setzt `afa_bis`/`afa_kumuliert` aus den Positionen zurück.
- Abgang: Rest-AfA bis Abgangsmonat und Restbuchwert (Konto 2310 bzw. 6895) in einer Buchung (Quelle
  `anlagen_abgang`); Sammelposten haben keinen Einzelabgang.
- Bewertungsfelder sind nach der ersten gebuchten AfA gesperrt (`Anlage.stammdaten_gesperrt`).
- GoBD: Trigger `anlagen_position_unveraenderlich` und `anlagen_protokoll_unveraenderlich` (Funktion
  `anlagen_unveraenderlich()`) verhindern UPDATE/DELETE, `anlagen_afalauf_gobd` (Funktion `anlagen_afalauf_schutz()`)
  erlaubt bei gebuchten Läufen nur den Statuswechsel zum Storno und verbietet DELETE; alle drei stehen in
  `erp_pruefen` (Pflicht-Trigger).
- Indizes `anlagen_inv_jahr_status`, `anlagen_status_klasse`, `anlagen_anschaffung`; Migrationen `anlagen 0001_initial`
  und `0002_gobd_trigger` (nur neue Tabellen, keine Datenänderung).

### Projektplanung (P3 / Punkt 3, `apps/projekte`)

```mermaid
erDiagram
    Geschaeftspartner |o--o{ Projekt : "Kunde"
    Auftrag |o--o| Projekt : "Kundenauftrag"
    Projekt ||--o{ Projektphase : ""
    Projektphase |o--o{ Projektphase : "Vorgänger"
    Projekt ||--o{ Meilenstein : ""
    Projektphase |o--o{ Meilenstein : ""
    Projekt ||--o{ Projektzuordnung : ""
    Bestellung |o--o| Projektzuordnung : ""
    Eingangsrechnung |o--o| Projektzuordnung : ""
    Fertigungsauftrag |o--o| Projektzuordnung : ""
    Projekt ||--o{ Projektbuchung : "unveränderlich"
    Projektbuchung |o--o| Projektbuchung : "Storno"
    Projekt ||--o{ Projektprotokoll : "unveränderlich"
```

| Tabelle | Feld | Typ | Bedeutung |
|---|---|---|---|
| `projekte_projekt` | `nummer` | Text, eindeutig | Nummernkreis `PROJEKT` (`PRJ-JJJJ-NNNN`) |
| | `titel`, `beschreibung`, `kostenstelle` | Text | Kostenstelle als Freitext |
| | `kunde_id`, `auftrag_id`, `verantwortlich_id` | FK (PROTECT bzw. SET_NULL) | `auftrag` partiell eindeutig (`projekte_auftrag_eindeutig`) |
| | `start`, `ende` | Datum | Check `projekte_ende_nach_start` |
| | `status` | Text | `GEPLANT`, `AKTIV`, `PAUSIERT`, `ABGESCHLOSSEN`, `ABGEBROCHEN` |
| | `budget_material`, `budget_fremdleistung`, `budget_personal`, `budget_sonstiges` | Dezimal (2 NK) | Budget netto je Kostenart |
| | `stundensatz` | Dezimal, optional | leer = `ERP_PROJEKTE_STUNDENSATZ` |
| | `abgeschlossen_am`, `erstellt_von_id`, `erstellt_am`, `geaendert_am` | Zeitstempel, FK | |
| `projekte_projektphase` | `projekt_id`, `reihenfolge`, `name`, `beschreibung`, `start`, `ende`, `fortschritt` | | Fortschritt 0–100 (Check), Zeitraum innerhalb des Projekts |
| | `vorgaenger_id`, `verantwortlich_id` | FK (SET_NULL) | Ende-Anfang-Beziehung, zyklenfrei (Service-Prüfung) |
| `projekte_meilenstein` | `projekt_id`, `phase_id`, `name`, `termin`, `erreicht_am`, `beschreibung` | | Zustand offen/überfällig/erreicht wird berechnet |
| `projekte_projektzuordnung` | `projekt_id`, `phase_id`, `art`, `kostenart` | | `BESTELLUNG`, `EINGANGSRECHNUNG`, `FERTIGUNGSAUFTRAG` |
| | `bestellung_id`, `eingangsrechnung_id`, `fertigungsauftrag_id` | OneToOne (PROTECT) | genau ein Beleg passend zur Art (Check `projekte_zuordnung_genau_ein_beleg`); ein Beleg höchstens einem Projekt |
| `projekte_projektbuchung` | `projekt_id`, `phase_id`, `datum`, `kostenart`, `text`, `stunden`, `betrag` | | manuelle Kosten/Stunden; Kostenart `MATERIAL`, `FREMDLEISTUNG`, `PERSONAL`, `SONSTIGES` |
| | `storno_zu_id`, `erstellt_von_id`, `erstellt_am` | OneToOne self, FK | Storno = Gegenbuchung mit negativem Betrag |
| `projekte_projektprotokoll` | `projekt_id`, `zeitpunkt`, `benutzer_id`, `aktion`, `text`, `daten` | FK (PROTECT), JSON | `ANGELEGT`, `GEAENDERT`, `BUDGET`, `STATUS`, `PHASE`, `MEILENSTEIN`, `ZUORDNUNG`, `BUCHUNG`, `STORNO`, `ABSCHLUSS` |

Regeln:
- Budget vs. Ist wird nicht gespeichert, sondern live berechnet (`auswertung.kennzahlen()`, konstante Query-Zahl für
  beliebig viele Projekte): Ist aus Eingangsrechnungen zu zugeordneten Bestellungen bzw. direkt zugeordneten
  Eingangsrechnungen (netto, ohne Storno), Obligo = Restbestellwert, Fertigungsaufträge (zugeordnet oder aus den
  Positionen des Kundenauftrags) mit Materialentnahmen und Stempelzeiten, Projektbuchungen. Beim Abschluss werden
  die Kennzahlen als `ABSCHLUSS`-Eintrag im Protokoll festgeschrieben.
- Abgeschlossene/abgebrochene Projekte sind schreibgeschützt (Wiederaufnahme mit Grund); Budgetänderung nach dem
  Start nur mit Recht Freigeben, protokolliert mit alt/neu.
- GoBD: Trigger `projekte_buchung_unveraenderlich` und `projekte_protokoll_unveraenderlich` (Funktion
  `projekte_unveraenderlich()`) verhindern UPDATE/DELETE; beide stehen in `erp_pruefen` (Pflicht-Trigger).
  Projekte werden nie gelöscht.
- Index `projekte_status_start`; Migrationen `projekte 0001_initial` und `0002_gobd_trigger` (nur neue Tabellen,
  keine Datenänderung).

### Workflows / Freigabeketten (P3 / Punkt 10, `apps/workflows`)

```mermaid
erDiagram
    WORKFLOWDEFINITION ||--o{ DEFINITIONSSCHRITT : "Stufen (Vorlage)"
    WORKFLOWDEFINITION ||--o{ WORKFLOWINSTANZ : "gestartet als"
    WORKFLOWINSTANZ ||--o{ INSTANZSCHRITT : "Stufen (Kopie beim Start)"
    WORKFLOWINSTANZ ||--o{ WORKFLOWPROTOKOLL : "Audit"
    INSTANZSCHRITT ||--o{ WORKFLOWPROTOKOLL : "betrifft"
    BENUTZER ||--o{ VERTRETUNG : "wird vertreten"
    WORKFLOWINSTANZ }o--|| CONTENTTYPE : "Vorgang (generisch)"
```

| Tabelle | Wichtige Felder | Schlüssel / Typen | Werte |
|---|---|---|---|
| `workflows_workflowdefinition` | `name`, `prozess`, `beschreibung`, `aktiv`, `betrag_ab`, `kostenstelle`, `selbstfreigabe_verboten`, `automatisch_ausfuehren`, `erstellt_von_id`, `erstellt_am`, `geaendert_am` | `betrag_ab` Decimal(14,2) NULL | `prozess`: `einkauf.bestellung`, `fibu.eingangsrechnung`, `dms.rechnung`, `anlagen.investition` |
| `workflows_definitionsschritt` | `definition_id`, `reihenfolge`, `name`, `art`, `benutzer_id`, `gruppe_id`, `betrag_ab`, `frist_stunden`, `eskalation_benutzer_id`, `eskalation_gruppe_id` | FK CASCADE zur Definition, PROTECT zu Benutzer/Gruppe | `art`: `BENUTZER`, `GRUPPE`, `MODULRECHT` |
| `workflows_vertretung` | `benutzer_id`, `vertreter_id`, `von`, `bis`, `grund`, `aktiv`, `erstellt_von_id`, `erstellt_am` | Datumsbereich inklusiv | – |
| `workflows_workflowinstanz` | `nummer`, `definition_id`, `prozess`, `content_type_id`, `objekt_id`, `objekt_text`, `betrag`, `kostenstelle`, `status`, `kommentar`, `gestartet_von_id`, `ersteller_id`, `gestartet_am`, `abgeschlossen_am`, `ausgefuehrt_am`, `ausfuehrung_fehler` | `nummer` eindeutig (Nummernkreis `WORKFLOW`, `WF-JJJJ-0001`), Definition PROTECT | `status`: `LAEUFT`, `GENEHMIGT`, `ABGELEHNT`, `ABGEBROCHEN` |
| `workflows_instanzschritt` | Genehmigerfelder wie Definitionsschritt sowie `instanz_id`, `modul`, `status`, `aktiviert_am`, `faellig_am`, `eskaliert_am`, `erledigt_von_id`, `vertretung_fuer_id`, `erledigt_am`, `kommentar` | FK CASCADE zur Instanz | `status`: `WARTET`, `OFFEN`, `GENEHMIGT`, `ABGELEHNT`, `UEBERSPRUNGEN`, `ABGEBROCHEN` |
| `workflows_workflowprotokoll` | `instanz_id`, `schritt_id`, `zeitpunkt`, `aktion`, `benutzer_id`, `text`, `daten` | FK PROTECT, JSON | `GESTARTET`, `AKTIVIERT`, `GENEHMIGT`, `ABGELEHNT`, `UEBERSPRUNGEN`, `ESKALIERT`, `ERINNERT`, `ABGESCHLOSSEN`, `AUSGEFUEHRT`, `FEHLER`, `ABGEBROCHEN`, `BENACHRICHTIGT` |

Regeln:
- Ein Vorgang ist nur freigabepflichtig, wenn eine **aktive** Definition für den Prozess passt (Betrag ≥ `betrag_ab`,
  ggf. Kostenstelle) und mindestens eine Stufe hat. Ohne passende Definition arbeiten die Fachmodule unverändert.
- Beim Start werden die Stufen in `workflows_instanzschritt` kopiert; spätere Änderungen an der Definition wirken
  nur auf neue Vorgänge. Stufen mit `betrag_ab` über dem Vorgangsbetrag werden `UEBERSPRUNGEN`.
- Je Objekt (`content_type_id`, `objekt_id`) läuft höchstens ein Vorgang mit Status `LAEUFT`.
- Das Freigaberecht wird zur Laufzeit ermittelt (Benutzer, Gruppenmitglied oder Recht „freigeben" im Fachmodul,
  zzgl. aktiver Vertretungen und Eskalationsempfänger); Antragsteller/Ersteller und Genehmiger früherer Stufen sind
  ausgeschlossen (Vier-Augen-Prinzip).
- GoBD: Trigger `workflows_protokoll_unveraenderlich` verhindert UPDATE/DELETE im Protokoll und steht in
  `erp_pruefen` (Pflicht-Trigger). Benutzte Definitionen werden nicht gelöscht, nur deaktiviert.
- Migrationen `workflows 0001_initial` und `0002_gobd_trigger` (nur neue Tabellen, keine Datenänderung).

### Betriebsrat & Zeiterfassungs-Compliance (P4 / Punkt 11, `apps/zeiterfassung`, Rechte-Modul `apps/zeitdaten`)

```mermaid
erDiagram
    MITARBEITER ||--o{ ANWESENHEIT : "Kommen/Gehen (bestehend)"
    MITARBEITER ||--o{ VERSTOSS : "ArbZG-Befunde"
    PRUEFUNGSLAUF |o--o{ VERSTOSS : "erkannt in"
    MITARBEITER ||--o{ ZEITKORREKTUR : "unveränderlich, Hash-Kette"
    ZEITKORREKTUR }o--|| ANWESENHEIT : "objekt_id (generisch)"
    ZEITKORREKTUR }o--|| STEMPELUNG : "objekt_id (generisch)"
    MITARBEITER |o--o{ ZUGRIFF : "betroffen (unveränderlich)"
    BETRIEBSVEREINBARUNG ||--o{ LOESCHLAUF : "Grundlage (Text)"
```

| Tabelle | Wichtige Felder | Schlüssel / Typen | Werte |
|---|---|---|---|
| `zeiterfassung_betriebsvereinbarung` | `bezeichnung`, `aktenzeichen`, `gueltig_ab`, `gueltig_bis`, `status`, `leistungsprofile`, `terminal_warnungen`, `pausen_pauschal`, `mindestgruppe`, `frist_anwesenheit`, `frist_verstoesse`, `frist_zugriffe`, `frist_korrekturen`, `bemerkung`, `erstellt_von_id`, `erstellt_am`, `in_kraft_von_id`, `in_kraft_am`, `beendet_am` | Fristen in Monaten (0 = keine Löschung); Unique-Constraint `zeiterfassung_bv_eine_aktive` (höchstens eine `AKTIV`), Check `zeiterfassung_bv_zeitraum` | `status`: `ENTWURF`, `AKTIV`, `BEENDET` |
| `zeiterfassung_pruefungslauf` | `von`, `bis`, `gestartet_am`, `gestartet_von_id`, `beendet_am`, `tage`, `neu`, `entfallen` | – | – |
| `zeiterfassung_verstoss` | `mitarbeiter_id`, `datum`, `regel`, `schwere`, `wert`, `grenzwert`, `text`, `status`, `stellungnahme`, `bearbeitet_von_id`, `bearbeitet_am`, `lauf_id`, `erkannt_am` | Unique (`mitarbeiter`, `datum`, `regel`); `wert`/`grenzwert` Decimal(6,2) in Stunden; Mitarbeiter PROTECT | `regel`: `TAG_8`, `TAG_10`, `RUHEZEIT`, `PAUSE`, `BLOCK_6`, `SONNTAG`, `FEIERTAG`; `schwere`: `WARNUNG`, `VERSTOSS`; `status`: `OFFEN`, `BEGRUENDET`, `ERLEDIGT` |
| `zeiterfassung_zeitkorrektur` | `zeitpunkt`, `objekt`, `objekt_id`, `aktion`, `mitarbeiter_id`, `vorher`, `nachher`, `grund`, `benutzer_id`, `benutzername`, `vorgaenger_pruefsumme`, `pruefsumme` | JSON Vorher/Nachher, SHA-256 über Inhalt + Vorgänger | `objekt`: `STEMPELUNG`, `ANWESENHEIT`; `aktion`: `KORREKTUR`, `NACHTRAG` |
| `zeiterfassung_zugriff` | `zeitpunkt`, `benutzer_id`, `benutzername`, `bereich`, `zweck`, `mitarbeiter_id`, `parameter` | Mitarbeiter optional (NULL = Liste über mehrere Personen), JSON-Parameter (Filter, Zeitraum) | `bereich`: `VERSTOESSE`, `TAGE`, `KORREKTUREN`, `LEISTUNG`, `AKKORD`, `API`; `zweck`: `ARBZG`, `LOHN`, `KLAERUNG`, `AUSKUNFT`, `LEISTUNG` |
| `zeiterfassung_loeschlauf` | `zeitpunkt`, `benutzername`, `stichtage`, `anzahl`, `betriebsvereinbarung` | JSON (Stichtag bzw. Anzahl je Bereich) | Bereiche `anwesenheiten`, `befunde`, `zugriffe`, `korrekturen` |

Das Rechte-Modul `zeitdaten` hat keine eigenen Tabellen (nur Modul-Eintrag und Rechte).

Regeln:
- Grundlage der Prüfung sind ausschließlich **abgeschlossene** `produktion_anwesenheit`-Datensätze; Arbeitstag =
  lokales Datum des Kommens. Befunde werden je Lauf abgeglichen: neue angelegt, geänderte Werte bei offenen
  Befunden aktualisiert, entfallene **offene** Befunde gelöscht; bewertete Befunde (`BEGRUENDET`, `ERLEDIGT`)
  bleiben unverändert.
- Eine Betriebsvereinbarung gilt, wenn `status = AKTIV` und heute im Zeitraum `gueltig_ab`–`gueltig_bis` liegt.
  Nicht-Entwürfe sind im Modell unveränderlich (Statuswechsel nur über den Service) und nicht löschbar.
- GoBD/Datenschutz: Trigger `zeiterfassung_korrektur_unveraenderlich` und `zeiterfassung_zugriff_unveraenderlich`
  verbieten UPDATE immer und DELETE außerhalb eines Löschlaufs (Transaktionsvariable `erp.loeschlauf = '1'`, nur vom
  Löschlauf-Service für die Dauer der Löschung gesetzt); `zeiterfassung_loeschlauf_unveraenderlich` verbietet UPDATE
  und DELETE ganz. Alle drei stehen in `erp_pruefen` (Pflicht-Trigger), ebenso die Prüfung der Hash-Kette.
- Löschlauf: löscht `produktion_anwesenheit` (nach `kommen`), `zeiterfassung_verstoss` (nach `datum`),
  `zeiterfassung_zugriff` und `zeiterfassung_zeitkorrektur` (nach `zeitpunkt`) älter als die jeweilige Frist der
  aktiven Vereinbarung – ohne Kopie ins Audit-Log; ohne aktive Vereinbarung wird nichts gelöscht.
  `produktion_stempelung` wird nie gelöscht.
- Korrekturen an `produktion_anwesenheit` laufen nur über den Service (Pflichtgrund, Überschneidungs- und
  Zukunftsprüfung); Korrekturen an `produktion_stempelung` werden über das Ereignis `bde.korrigiert` protokolliert.
- Migrationen `zeiterfassung 0001_initial` und `0002_gobd_trigger` (nur neue Tabellen und Trigger, keine Änderung an
  bestehenden Tabellen oder Daten).

### Intercompany-Buchhaltung (P4 / Punkt 13, `apps/intercompany`)

```mermaid
erDiagram
    GESCHAEFTSPARTNER |o--o| GESELLSCHAFT : "Debitor/Kreditor der Gesellschaft"
    KONTO |o--o{ GESELLSCHAFT : "IC-Forderung, IC-Verbindlichkeit, Erlös, Aufwand"
    GESELLSCHAFT ||--o{ ICVERRECHNUNG : "verrechnet"
    KONTO ||--o{ ICVERRECHNUNG : "Gegenkonto"
    ICVERRECHNUNG |o--o| BUCHUNG : "Fibu-Buchung / Storno-Buchung"
    GESELLSCHAFT ||--o{ ICABSTIMMUNG : "je Stichtag"
    ICVERRECHNUNG |o--o{ ICPROTOKOLL : "ohne DB-Fremdschlüssel"
    ICABSTIMMUNG |o--o{ ICPROTOKOLL : "ohne DB-Fremdschlüssel"
```

| Tabelle | Wichtige Felder | Schlüssel / Typen | Werte |
|---|---|---|---|
| `intercompany_gesellschaft` | `kuerzel`, `name`, `ist_eigene`, `partner_id`, `land`, `ust_id`, `beteiligung_prozent`, `konsolidierung`, `organschaft`, `forderungskonto_id`, `verbindlichkeitskonto_id`, `erloeskonto_id`, `aufwandskonto_id`, `aktiv`, `bemerkung`, `angelegt_am` | `kuerzel` unique; `partner` OneToOne (PROTECT); Unique `intercompany_genau_eine_eigene` (höchstens eine eigene Gesellschaft), Check `intercompany_beteiligung_0_100` | `konsolidierung`: `VOLL`, `QUOTE`, `EQUITY`, `KEINE` |
| `intercompany_icverrechnung` | `nummer`, `gesellschaft_id`, `richtung`, `art`, `datum`, `text`, `gegenkonto_id`, `steuerschluessel`, `betrag_netto`, `betrag_steuer`, `betrag_brutto`, `kostenstelle`, `status`, `herkunft`, `fremdreferenz`, `import_pruefsumme`, `hinweis`, `buchung_id`, `storno_buchung_id`, `storno_grund`, `erstellt_*`, `gebucht_*`, `storniert_*` | `nummer` unique (NULL im Entwurf, IC-JJJJ-nnnnn); Check `intercompany_betrag_positiv`; Unique `intercompany_import_einmalig` (`gesellschaft`, `fremdreferenz` bei Import, nicht storniert); Indizes Status/Datum und Gesellschaft/Datum | `richtung`: `FORDERUNG`, `VERBINDLICHKEIT`; `art`: `LEISTUNG`, `UMLAGE`, `WARE`, `LIZENZ`, `MIETE`, `DARLEHEN`, `ZINSEN`, `SONSTIGES`; `status`: `ENTWURF`, `GEBUCHT`, `STORNIERT`; `herkunft`: `MANUELL`, `IMPORT` |
| `intercompany_icabstimmung` | `nummer`, `gesellschaft_id`, `stichtag`, `status`, `ergebnis`, `saldo_eigen`, `saldo_partner`, `partner_quelle`, `partner_belege`, `aufstellung`, `begruendung`, `erstellt_*`, `abgeschlossen_*`, `pruefsumme` | Unique `intercompany_abstimmung_je_stichtag` (`gesellschaft`, `stichtag`); JSON Belegliste des Partners und eingefrorene Aufstellung; SHA-256-Siegel | `status`: `OFFEN`, `ABGESCHLOSSEN`; `ergebnis`: leer, `ABGESTIMMT`, `DIFFERENZ`; `partner_quelle`: leer, `MANUELL`, `IMPORT` |
| `intercompany_icprotokoll` | `zeitpunkt`, `benutzer_id`, `aktion`, `gesellschaft_id`, `verrechnung_id`, `abstimmung_id`, `objekt`, `text` | Verweise ohne DB-Fremdschlüssel (`db_constraint=False`), damit das Löschen eines Entwurfs kein UPDATE im Protokoll auslöst | `aktion`: `ANGELEGT`, `GEAENDERT`, `IMPORTIERT`, `GEBUCHT`, `STORNIERT`, `GELOESCHT`, `EXPORTIERT`, `PARTNERSALDO`, `ABGESCHLOSSEN` |

Regeln:
- Vorzeichen: Saldo positiv = Forderung gegen die Partnergesellschaft. Eigener Saldo = Salden der IC-Konten der
  Gesellschaft plus der Personenkonten ihres Geschäftspartners zum Stichtag (aus `fibu_buchung`); Differenz =
  `saldo_eigen + saldo_partner` (Partnersaldo aus Sicht des Partners).
- Buchen erzeugt genau eine `fibu_buchung` (Quelle Intercompany) und vergibt die Nummer aus dem Nummernkreis
  `IC_VERRECHNUNG`; Storno erzeugt eine Gegenbuchung (`storno_buchung_id`). Abstimmungsnummern aus `IC_ABSTIMMUNG`.
- IC-Konten werden bei Bedarf als Sachkonten in `stammdaten_konto` angelegt (SKR03 1310 ff./0700 ff., SKR04
  1260 ff./3400 ff.) – per Service, nicht per Migration.
- Austauschformate (JSON): `PYRON-IC-BELEG` (Belege) und `PYRON-IC-SALDO` (Saldenbestätigung mit Belegliste), Version
  1, jeweils mit SHA-256-Prüfsumme über den Inhalt.
- GoBD: Trigger `intercompany_verrechnung_gobd` (Entwürfe frei änderbar/löschbar; gebuchte nur
  `GEBUCHT → STORNIERT` mit Storno-Buchung und unveränderten Belegdaten; nicht-Entwürfe nie löschbar),
  `intercompany_abstimmung_gobd` (abgeschlossene Abstimmungen weder änderbar noch löschbar) und
  `intercompany_protokoll_unveraenderlich` (UPDATE/DELETE verboten). Alle drei stehen in `erp_pruefen`.
- Migrationen `intercompany 0001_initial` und `0002_gobd_trigger` (nur neue Tabellen und Trigger, keine Änderung an
  bestehenden Tabellen).

### Druckerverwaltung & Druckaufträge (P5 / Feature A1, `apps/druck`)

```mermaid
erDiagram
    DRUCKER ||--o{ DRUCKREGEL : "Standarddrucker"
    USER |o--o{ DRUCKREGEL : "Überschreibung je Benutzer"
    DRUCKER ||--o{ DRUCKAUFTRAG : "PROTECT"
    JOB |o--o{ DRUCKAUFTRAG : "druck.senden"
    BELEG |o..o{ DRUCKAUFTRAG : "quelle=beleg (ohne FK)"
    MAHNUNG |o..o{ DRUCKAUFTRAG : "quelle=mahnung (ohne FK)"
    DRUCKAUFTRAG |o--o{ DRUCKPROTOKOLL : "ohne DB-Fremdschlüssel"
    DRUCKER |o--o{ DRUCKPROTOKOLL : "ohne DB-Fremdschlüssel"
```

| Tabelle | Wichtige Felder | Schlüssel / Typen | Werte |
|---|---|---|---|
| `druck_drucker` | `name`, `warteschlange`, `standort`, `beschreibung`, `papierformat`, `schacht`, `duplex`, `raw`, `aktiv`, `status`, `status_text`, `status_am`, `angelegt_am` | `name` unique | `papierformat`: `A4`, `A5`, `A6`, `Letter`, `Custom.100x50mm`, `Custom.62x29mm`, `Custom.100x150mm`, leer (Druckerstandard); `status`: `UNBEKANNT`, `BEREIT`, `BESCHAEFTIGT`, `GESTOPPT`, `NICHT_ERREICHBAR` |
| `druck_druckregel` | `belegart`, `benutzer_id`, `drucker_id`, `kopien`, `schacht` | Unique `druckregel_standard` (`belegart` ohne Benutzer), Unique `druckregel_benutzer` (`belegart`, `benutzer`), Check `druckregel_kopien` (1–99); `drucker` CASCADE | `belegart`: `LIEFERSCHEIN`, `RECHNUNG`, `MAHNUNG`, `ETIKETT`, `SONSTIGE` |
| `druck_druckauftrag` | `belegart`, `titel`, `quelle`, `quelle_id`, `drucker_id`, `kopien`, `schacht`, `papierformat`, `raw`, `datei`, `dateiname`, `inhaltstyp`, `pruefsumme`, `status`, `cups_auftrag`, `fehler`, `versuche`, `job_id`, `erstellt_von_id`, `erstellt_am`, `gesendet_am`, `abgeschlossen_am` | Check `druckauftrag_kopien` (1–99); Index `druck_auftrag_quelle` (`quelle`, `quelle_id`); Indizes `status`, `erstellt_am`; `drucker` PROTECT, `job` SET NULL | `status`: `WARTEND`, `GESENDET`, `GEDRUCKT`, `FEHLER`, `ABGEBROCHEN`; `quelle`: `beleg`, `mahnung`, `raw`, `test` |
| `druck_druckprotokoll` | `zeitpunkt`, `benutzer_id`, `aktion`, `auftrag_id`, `drucker_id`, `objekt`, `text` | Verweise ohne DB-Fremdschlüssel (`db_constraint=False`, DO_NOTHING), damit Löschen von Druckern kein UPDATE im Protokoll auslöst | `aktion`: `ANGELEGT`, `GESENDET`, `GEDRUCKT`, `FEHLER`, `ABGEBROCHEN`, `WIEDERHOLT`, `DRUCKER`, `REGEL` |

Regeln:
- Regelauflösung: Benutzerregel der Belegart → Standardregel der Belegart → Regel `SONSTIGE` (Benutzer vor
  Standard); Regeln mit inaktivem Drucker werden übersprungen. Beleg-Belegarten: `LIEFERSCHEIN` → Lieferschein,
  `RECHNUNG`/`GUTSCHRIFT` → Rechnung, übrige → Sonstige.
- Druckdatei (`datei`, Speicher `MEDIA_ROOT/druck/JJJJ/MM/`) ist eine Kopie mit SHA-256 (`pruefsumme`); vor dem
  Senden wird die Prüfsumme verglichen, Abweichung → `FEHLER`. Bei festgeschriebenen Belegen ist es das
  unveränderte Archiv-PDF (`belege_beleg.pdf` wird nur gelesen).
- Statuswechsel: `WARTEND → GESENDET` (Job `druck.senden`), `GESENDET → GEDRUCKT/FEHLER/ABGEBROCHEN`
  (Statusabgleich, Job `druck.status`), `WARTEND/GESENDET → ABGEBROCHEN` (Benutzer), `FEHLER/ABGEBROCHEN → WARTEND`
  (Wiederholen, `versuche` +1).
- GoBD: Trigger `druck_protokoll_unveraenderlich` (Funktion `druck_unveraenderlich()`, UPDATE/DELETE auf
  `druck_druckprotokoll` verboten); steht in `erp_pruefen`.
- Migrationen `druck 0001_initial` und `0002_gobd_trigger` (nur neue Tabellen und Trigger, keine Änderung an
  bestehenden Tabellen).

### Etiketten-Designer & Etikettendruck (P5 / Feature A2, `apps/etiketten`)

```mermaid
erDiagram
    ETIKETTENFORMAT ||--o{ ETIKETTENVORLAGE : "PROTECT"
    ETIKETTENVORLAGE ||--o{ VORLAGENVERSION : "PROTECT, unveränderlich"
    ETIKETTENVORLAGE |o--o{ ETIKETTENVORLAGE : "kopie_von"
    ETIKETTENVORLAGE |o..o{ ETIKETTENDRUCK : "ohne DB-Fremdschlüssel"
    DRUCKAUFTRAG |o..o{ ETIKETTENDRUCK : "ohne DB-Fremdschlüssel"
```

| Tabelle | Wichtige Felder | Schlüssel / Typen | Werte |
|---|---|---|---|
| `etiketten_etikettenformat` | `name`, `beschreibung`, `art`, `breite_mm`, `hoehe_mm`, `seite_breite_mm`, `seite_hoehe_mm`, `spalten`, `zeilen`, `abstand_x_mm`, `abstand_y_mm`, `rand_oben_mm`, `rand_links_mm`, `standard`, `aktiv`, `angelegt_am` | `name` unique; Checks `etikettenformat_groesse` (> 0), `etikettenformat_raster` (≥ 1) | `art`: `ROLLE`, `BOGEN`; Maße als Dezimal in mm |
| `etiketten_etikettenvorlage` | `name`, `beschreibung`, `kontext`, `format_id`, `inhalt` (JSON, aktuelle Version), `version`, `standard`, `aktiv`, `kopie_von_id`, `angelegt_am`, `geaendert_am`, `geaendert_von_id` | `name` unique; `format` PROTECT | `kontext`: `ARTIKEL`, `LAGERPLATZ`, `CHARGE`, `WARENEINGANG`, `PACKSTUECK`, `FREI` |
| `etiketten_vorlagenversion` | `vorlage_id`, `version`, `schema_version`, `inhalt` (JSON), `format_name`, `pruefsumme` (SHA-256), `kommentar`, `erstellt_von_id`, `erstellt_am` | Unique `etikett_version_eindeutig` (`vorlage`, `version`); `vorlage` PROTECT | `schema_version`: 1 |
| `etiketten_etikettendruck` | `zeitpunkt`, `benutzer_id`, `vorlage_id`, `vorlage_name`, `vorlage_version`, `kontext`, `objekte`, `anzahl`, `startposition`, `ausgabe`, `gedruckt`, `druckauftrag_id`, `pruefsumme` | Verweise ohne DB-Fremdschlüssel (`db_constraint=False`, DO_NOTHING) | `ausgabe`: `PDF`, `ZPL`; `gedruckt` = an Drucker gesendet (sonst Download) |

Regeln:
- Inhalt (`schema: 1`): `{"schema": 1, "elemente": [{"id", "typ", "x", "y", "b", "h", ...}]}` mit Maßen in mm;
  `typ`: `text`, `linie`, `rahmen`, `bild` (data-URI ≤ 256 KB), `barcode` (`symbologie`: `code128`, `ean13`,
  `code39`, `datamatrix`, `qr`). Variablen `{name}` in `text` und Barcode-`wert` je Kontext (Katalog
  `apps/etiketten/daten.py`); das Designer-Element „Variable“ ist ein Textelement mit Platzhalter.
- Jede inhaltliche Änderung (Inhalt oder Format) legt eine neue `vorlagenversion` an und setzt `version`/`inhalt`
  der Vorlage; Wiederherstellen erzeugt ebenfalls eine neue Version. Standardformate/-vorlagen (`standard=True`) sind
  schreibgeschützt; eigene Formate nur ohne Vorlagen löschbar; Vorlagen werden nur deaktiviert.
- GoBD: Trigger `etiketten_version_unveraenderlich` und `etiketten_druck_unveraenderlich` (Funktion
  `etiketten_unveraenderlich()`, UPDATE/DELETE verboten); beide stehen in `erp_pruefen`.
- Druck an Drucker über `apps/druck` (Belegart `ETIKETT`, PDF-Druckauftrag bzw. Raw-ZPL), Verweis in `druckauftrag_id`.
- Migrationen `etiketten 0001_initial`, `0002_gobd_trigger` und `0003_standardvorlagen` (Datenmigration: drei
  Standardformate, sieben Standardvorlagen mit Version 1); keine Änderung an bestehenden Tabellen.

### Retouren/RMA – Kundenreklamationen (P5 / Feature B1, `apps/rma`)

```mermaid
erDiagram
    GESCHAEFTSPARTNER ||--o{ RUECKGABE : "kunde, PROTECT"
    AUFTRAG |o--o{ RUECKGABE : "auftrag / ersatzauftrag"
    LIEFERUNG |o--o{ RUECKGABE : "lieferung"
    BELEG |o--o{ RUECKGABE : "rechnung / gutschrift"
    RUECKGABE ||--o{ RUECKGABEPOSITION : "PROTECT"
    RUECKGABE ||--o{ RUECKGABEPROTOKOLL : "PROTECT, unveränderlich"
    RUECKGABEGRUND ||--o{ RUECKGABEPOSITION : "PROTECT"
    LIEFERPOSITION |o--o{ RUECKGABEPOSITION : "lieferposition"
    CHARGE |o--o{ RUECKGABEPOSITION : "charge (Charge/SN)"
    ABWEICHUNG |o--o{ RUECKGABEPOSITION : "Lieferantenreklamation"
    LAGERBEWEGUNG |o--o{ RUECKGABEPOSITION : "eingang / entscheidung / erledigung"
```

| Tabelle | Wichtige Felder | Schlüssel / Typen | Werte |
|---|---|---|---|
| `rma_rueckgabegrund` | `code`, `bezeichnung`, `lieferantenbezug`, `aktiv`, `reihenfolge` | `code` unique | Datenmigration: `DEFEKT`, `QUALITAET`, `TRANSPORT`, `FALSCH`, `MENGE`, `NICHT_BENOETIGT`, `SONSTIGE` |
| `rma_rueckgabe` | `nummer`, `kunde_id`, `auftrag_id`, `lieferung_id`, `rechnung_id`, `status`, `datum`, `kunde_referenz`, `beschreibung`, `lieferdatum`, `gewaehrleistung_bis`, `kulanz`, `lagerort_id`, `erledigungsart`, `gutschrift_id`, `ersatzauftrag_id`, `warenwert`, `gutschrift_betrag`, `kosten`, `ablehngrund`, `bemerkung`, `genehmigt_von_id`, `genehmigt_am`, `eingegangen_am`, `geprueft_am`, `erledigt_am`, `erstellt_von_id`, `erstellt_am`, `geaendert_am` | `nummer` unique (Nummernkreis `RMA`); Index `rma_kunde_datum`; alle Verweise PROTECT | `status`: `ANGELEGT`, `GENEHMIGT`, `ABGELEHNT`, `EINGEGANGEN`, `GEPRUEFT`, `ERLEDIGT`, `STORNIERT`; `erledigungsart`: `GUTSCHRIFT`, `ERSATZ`, `REPARATUR`, `ABLEHNUNG` |
| `rma_rueckgabeposition` | `rueckgabe_id`, `position`, `artikel_id`, `menge`, `einheit`, `charge_id`, `lieferposition_id`, `grund_id`, `fehlerbeschreibung`, `einzelpreis`, `befund`, `entscheidung`, `lieferant_id`, `abweichung_id`, `bewegung_eingang_id`, `bewegung_entscheidung_id`, `bewegung_erledigung_id` | alle Verweise PROTECT | `entscheidung`: `LAGER`, `SPERRLAGER`, `VERSCHROTTUNG`, `NACHARBEIT`, `LIEFERANT`, `KUNDE` |
| `rma_rueckgabeprotokoll` | `rueckgabe_id`, `zeitpunkt`, `aktion`, `status_vorher`, `status_nachher`, `benutzer_id`, `text`, `daten` (JSON) | `rueckgabe` PROTECT | `aktion`: `ANGELEGT`, `GENEHMIGT`, `ABGELEHNT`, `EINGANG`, `BEFUND`, `GEPRUEFT`, `ERLEDIGT`, `STORNIERT`, `DRUCK` |

Regeln:
- Status: `ANGELEGT → GENEHMIGT | ABGELEHNT`, `GENEHMIGT → EINGEGANGEN → GEPRUEFT → ERLEDIGT`; `STORNIERT` aus
  `ANGELEGT`/`GENEHMIGT`. Jeder Wechsel schreibt eine Protokollzeile (vorher/nachher, Benutzer). Retouren werden nie
  gelöscht (`delete()` wirft `RMAFehler`).
- Rückgabemenge je Lieferscheinposition ≤ gelieferte Menge abzüglich der Mengen in nicht stornierten/abgelehnten
  Retouren; `gewaehrleistung_bis` = Lieferdatum + `ERP_RMA_GEWAEHRLEISTUNG_MONATE`, `kulanz` = Antragsdatum danach.
- Lagerbewegung „Retoure“ = `lager_lagerbewegung` mit `quelle='rma'`, `quelle_id` = Retoure: Wareneingang als Zugang
  in den Bestand `GESPERRT` (Bewertungspreis der ursprünglichen Lieferbewegung), Entscheidung `LAGER` als Umbuchung
  gesperrt → frei, `VERSCHROTTUNG`/`LIEFERANT`/`KUNDE` und Reparatur als Abgang aus dem Sperrbestand.
- `LIEFERANT` legt eine `qualitaet_abweichung` (Art Qualität, Forderung Gutschrift, Charge, Menge) an.
- Gutschrift ausschließlich über `vertrieb.gutschrift_erstellen` (Beleg `GUTSCHRIFT` mit Hashkette, Fibu-Buchung
  `quelle='beleg'`); Ersatz = neuer `vertrieb_auftrag` (Preis 0).
- GoBD: Trigger `rma_protokoll_unveraenderlich` (Funktion `rma_unveraenderlich()`, UPDATE/DELETE auf
  `rma_rueckgabeprotokoll` verboten); steht in `erp_pruefen`.
- Migrationen `rma 0001_initial`, `0002_gobd_trigger` und `0003_grunddaten` (Datenmigration: Gründe-Katalog und
  Nummernkreis `RMA`); keine Änderung an bestehenden Tabellen.

### Inventur-Ausbau (P5 / Feature B2, `apps/lager`)

Baut auf der bestehenden Inventur (`lager_inventur`, `lager_inventurposition`) auf; keine neue App.

```mermaid
erDiagram
    LAGERORT ||--o{ INVENTUR : "PROTECT"
    LAGERORT ||--o{ LAGERPLATZ : ""
    INVENTUR ||--o{ ZAEHLAUFTRAG : "je Zone"
    INVENTUR ||--o{ INVENTURPOSITION : "Zählliste"
    ZAEHLAUFTRAG ||--o{ INVENTURPOSITION : "PROTECT"
    LAGERPLATZ |o--o{ INVENTURPOSITION : "lagerplatz (zone)"
    CHARGE |o--o{ INVENTURPOSITION : "Charge/SN"
    INVENTUR ||--o{ INVENTURPROTOKOLL : "PROTECT, unveränderlich"
    INVENTURPOSITION |o--o{ INVENTURPROTOKOLL : "PROTECT"
    LAGERBEWEGUNG |o--o| INVENTURPOSITION : "bewegung (Inventurkorrektur)"
```

| Tabelle | Wichtige Felder | Schlüssel / Typen | Werte |
|---|---|---|---|
| `lager_lagerplatz` (neu: Feld) | `zone` | leer = keine Zone | frei (z. B. `A`, `HOCHREGAL`) |
| `lager_inventur` (erweitert) | `nummer`, `art`, `lagerort_id`, `zone`, `artikel_praefix`, `stichtag`, `bezeichnung`, `verfahren`, `blindzaehlung`, `zweitzaehlung`, `toleranz_prozent`, `zweitzaehlung_anderer_zaehler`, `status`, `erstellt_von_id`, `abgeschlossen_von_id`/`_am`, `gebucht_von_id`/`_am`, `storniert_von_id`/`_am`, `storno_grund` | `nummer` unique (Nummernkreis `INVENTUR`); Index `lager_inv_ort_status` | `art`: `STICHTAG`, `PERMANENT`; `verfahren`: `FORTSCHREIBUNG`, `SPERRE`; `status`: `OFFEN`, `FREIGABE`, `GEBUCHT`, `STORNIERT` |
| `lager_zaehlauftrag` (neu) | `inventur_id`, `nummer`, `bezeichnung`, `zone`, `zugewiesen_an_id`, `status`, `abgeschlossen_von_id`, `abgeschlossen_am` | unique (`inventur`, `nummer`) | `status`: `OFFEN`, `ABGESCHLOSSEN` |
| `lager_inventurposition` (erweitert) | `inventur_id`, `zaehlauftrag_id`, `artikel_id`, `lagerplatz_id`, `charge_id`, `bestandsart`, `nachtrag`, `sollmenge`, `zaehlung1`, `zaehlung1_von_id`/`_am`, `zweitzaehlung_noetig`, `zaehlung2`, `zaehlung2_von_id`/`_am`, `istmenge`, `soll_bei_zaehlung`, `differenz`, `bewertungspreis`, `wert_ist`, `wert_differenz`, `bewegung_id` | Verweise PROTECT | Barcode des Zähletiketts: `INVP-<id>` |
| `lager_inventurprotokoll` (neu) | `inventur_id`, `position_id`, `aktion`, `zaehlung`, `menge`, `sollmenge`, `wert`, `text`, `benutzer_id`, `zeitpunkt` | PROTECT | `aktion`: `ANGELEGT`, `GEZAEHLT`, `NACHTRAG`, `ZWEITZAEHLUNG`, `AUFTRAG_FERTIG`, `ABGESCHLOSSEN`, `ZURUECK`, `GEBUCHT`, `FREIGEGEBEN`, `STORNIERT` |

Regeln:
- Status: `OFFEN → FREIGABE` (alle Positionen gezählt, keine Zweitzählung offen; Recht *aendern*),
  `FREIGABE → OFFEN` (Zurückweisen, Recht *freigeben*), `FREIGABE → GEBUCHT` (Freigabe, Recht *freigeben*),
  `OFFEN/FREIGABE → STORNIERT` (Recht *loeschen*). Je Lagerort keine zwei laufenden Inventuren mit überlappendem
  Umfang (Zone, Artikelpräfix).
- Zählung: `istmenge` = `zaehlung2` falls vorhanden, sonst `zaehlung1`. Zweitzählung wird ausgelöst, wenn
  |Zählung − Buchbestand| > `toleranz_prozent` % des Buchbestands (0 = jede Abweichung); optional durch eine andere
  Person als die Erstzählung. Blindzählung: Buchbestand/Werte nur für Benutzer mit Recht *freigeben* sichtbar
  (Oberfläche und API).
- Verfahren `FORTSCHREIBUNG`: `soll_bei_zaehlung` = Buchbestand im Moment der Zählung, gebuchte Differenz =
  `istmenge − soll_bei_zaehlung`. Verfahren `SPERRE`: `lager.services.buchen()` verweigert Bewegungen für Bestände im
  Umfang einer laufenden Sperr-Inventur (außer Inventurkorrekturen); Differenz = `istmenge −` aktueller Bestand.
- Freigabe: je Position mit Differenz ≠ 0 eine `lager_lagerbewegung` Art `INVENTUR`, `quelle='inventur'`,
  `beleg_nummer` = Inventurnummer, Datum = Stichtag (`STICHTAG`) bzw. Freigabedatum (`PERMANENT`).
  `bewertungspreis` = gleitender Durchschnittspreis (ersatzweise Einkaufspreis) zum Freigabezeitpunkt;
  `wert_ist = istmenge × preis`, `wert_differenz = differenz × preis`.
- GoBD (PostgreSQL-Trigger, Migration `lager 0005_inventur_trigger`, alle in `erp_pruefen`):
  `lager_inventurprotokoll_unveraenderlich` (UPDATE/DELETE verboten), `lager_inventur_festgeschrieben` und
  `lager_inventurposition_festgeschrieben` (UPDATE/DELETE verboten, sobald die Inventur `GEBUCHT` oder `STORNIERT`
  ist). Inventurdifferenzen stehen zusätzlich im unveränderlichen Lagerjournal.
- Etiketten: neuer Datenkontext `INVENTUR` („Zähletikett (Inventur)", Migration `etiketten 0004_kontext_inventur`
  mit Standardvorlage).
- Migrationen `lager 0004_inventur_ausbau` (Schema; Datenmigration übernimmt vorhandene Zählmengen als
  Erstzählung), `lager 0005_inventur_trigger`, `etiketten 0004_kontext_inventur`.

## Beleg-Status

```mermaid
stateDiagram-v2
    [*] --> ENTWURF
    ENTWURF --> FREIGEGEBEN: freigeben (Nummer vergeben, Snapshot)
    FREIGEGEBEN --> FESTGESCHRIEBEN: festschreiben (Prüfsumme, PDF-Archiv)
    FREIGEGEBEN --> STORNIERT: stornieren (Grund)
    FESTGESCHRIEBEN --> STORNIERT: stornieren (Grund)
    ENTWURF --> [*]: löschen
    STORNIERT --> [*]
```

## Hash-Kette (GoBD)

```
pruefsumme(n) = SHA-256( vorgaenger_pruefsumme(n-1) | Kopfdaten | Positionen | Summen | Partner-Snapshot | Festschreibzeitpunkt | Ketten-Index )
```

Jede Manipulation an einem festgeschriebenen Beleg (auch per direktem SQL bei deaktiviertem Trigger) wird
bei der Kettenprüfung (Verwaltung → GoBD-Kettenprüfung) erkannt: Die Prüfsumme des Belegs stimmt dann nicht
mehr und die Verkettung zum Nachfolger bricht.

---

## Phase 2 – Lager, Einkauf, Wareneingang

```mermaid
erDiagram
    LAGERORT ||--o{ LAGERPLATZ : "hat"
    ARTIKEL ||--o| ARTIKELLAGER : "Dispositions-/Bewertungsdaten"
    LAGERORT ||--o{ ARTIKELLAGER : "Standard-Lagerort"
    GESCHAEFTSPARTNER ||--o{ ARTIKELLAGER : "bevorzugter Lieferant"
    ARTIKEL ||--o{ CHARGE : "hat"
    GESCHAEFTSPARTNER ||--o{ CHARGE : "Lieferant"
    ARTIKEL ||--o{ BESTAND : ""
    LAGERORT ||--o{ BESTAND : ""
    LAGERPLATZ ||--o{ BESTAND : "optional"
    CHARGE ||--o{ BESTAND : "optional"
    ARTIKEL ||--o{ LAGERBEWEGUNG : ""
    CHARGE ||--o{ LAGERBEWEGUNG : "optional"
    CHARGE ||--o{ CHARGENPROTOKOLL : "Sperren/Entsperren"
    LAGERORT ||--o{ LAGERBEWEGUNG : "von / nach"
    LAGERORT ||--o{ INVENTUR : ""
    INVENTUR ||--o{ INVENTURPOSITION : "Zählliste"

    GESCHAEFTSPARTNER ||--o{ BESTELLUNG : "Lieferant"
    GESCHAEFTSPARTNER ||--o{ LIEFERANTENARTIKEL : "Katalog"
    ARTIKEL ||--o{ LIEFERANTENARTIKEL : "Konditionen"
    LIEFERANTENARTIKEL ||--o{ LIEFERANTENPREISSTAFFEL : "Staffeln"
    BESTELLUNG ||--o{ BESTELLPOSITION : "enthält"
    ARTIKEL ||--o{ BESTELLPOSITION : ""
    BESTELLUNG |o--o{ BESTELLUNG : "Anfrage → Folgebestellung"
    LAGERORT ||--o{ BESTELLUNG : "Lieferort"
    ARTIKEL ||--o{ BESTELLANFORDERUNG : ""
    BESTELLPOSITION |o--o{ BESTELLANFORDERUNG : "übernommen in"

    BESTELLUNG ||--o{ WARENEINGANG : "geliefert mit"
    WARENEINGANG ||--o{ WEPOSITION : "enthält"
    BESTELLPOSITION ||--o{ WEPOSITION : "beliefert"
    CHARGE |o--o{ WEPOSITION : "erfasst"
    LAGERBEWEGUNG |o--o| WEPOSITION : "Zugangsbuchung"

    ARTIKELLAGER {
        decimal mindestbestand
        decimal meldebestand
        decimal bestellmenge
        int wiederbeschaffungszeit_tage
        bool qs_pflicht
        decimal durchschnittspreis "gleitend, nur per Buchung"
        decimal bestand_gesamt "inkl. Sperrbestand"
    }
    CHARGE {
        string chargennummer "UK je Artikel"
        string art "CHARGE | SERIENNUMMER"
        string lieferantencharge
        date herstelldatum
        date mhd "MHD / Verfalldatum"
        bool gesperrt "nur über Sperren/Entsperren"
        string sperrgrund
        datetime gesperrt_am
        fk gesperrt_von
    }
    CHARGENPROTOKOLL {
        fk charge
        string aktion "GESPERRT | ENTSPERRT"
        string grund
        datetime zeitpunkt
        fk benutzer
    }
    BESTAND {
        string bestandsart "FREI | GESPERRT"
        decimal menge "CHECK >= 0"
    }
    LAGERBEWEGUNG {
        string art "ZUGANG | ABGANG | UMBUCHUNG | INVENTUR"
        decimal menge
        string von_bestandsart
        string nach_bestandsart
        decimal bewertungspreis
        decimal wert
        decimal durchschnittspreis_neu
        decimal bestand_neu
        string quelle "manuell | wareneingang | qs | inventur | anfangsbestand"
        string beleg_nummer
    }
    INVENTUR {
        string nummer UK "INV-"
        date stichtag
        string art "STICHTAG | PERMANENT"
        string verfahren "FORTSCHREIBUNG | SPERRE"
        string status "OFFEN | FREIGABE | GEBUCHT | STORNIERT"
    }
    INVENTURPOSITION {
        decimal sollmenge
        decimal istmenge
        decimal differenz
    }
    BESTELLUNG {
        string typ "ANFRAGE | BESTELLUNG"
        string nummer "EA- / EK-, ab Freigabe"
        string status "ENTWURF | ANGEFRAGT | BESTELLT | TEILGELIEFERT | GELIEFERT | STORNIERT"
        json partner_daten "Snapshot ab Freigabe"
        date liefertermin
        decimal summe_netto
        string storno_grund
    }
    BESTELLPOSITION {
        decimal menge
        decimal einzelpreis
        decimal rabatt_prozent
        decimal steuersatz "Wert kopiert"
        date liefertermin
        decimal geliefert_menge "nur durch Wareneingang"
        bool erledigt "Restmenge abgeschlossen"
    }
    BESTELLANFORDERUNG {
        string nummer UK "BA-"
        decimal menge
        date bedarfstermin
        string status "OFFEN | BESTELLT | ABGELEHNT"
    }
    WARENEINGANG {
        string nummer UK "WEB-"
        string lieferschein_nr
        date datum
        text hinweise "Differenzprotokoll"
    }
    WEPOSITION {
        decimal menge
        decimal offen_vorher
        decimal mengendifferenz "+ Über-, - Unterlieferung"
        decimal bestellpreis
        decimal lieferpreis
        decimal preisdifferenz
        string qs_status "OFFEN | FREIGEGEBEN | GESPERRT"
        bool zuruckgesendet
    }
```

### Regeln Phase 2

| Bereich | Regel | Umsetzung |
|---|---|---|
| Bestandsänderung | nur über eine Funktion, mit Journal | `lager.services.buchen()`; Sperre `SELECT … FOR UPDATE` auf `ArtikelLager` |
| Journal | unveränderlich, Korrektur nur per Gegenbuchung | `Lagerbewegung.save()/delete()` + Trigger `lager_bewegung_unveraenderlich` |
| Bestand | nie negativ, eindeutig je Artikel/Ort/Platz/Charge/Bestandsart | Check-Constraint, Unique-Constraint (`NULLS NOT DISTINCT`) |
| Bewertung | gleitender Durchschnitt; Abgang/Inventur-Minus zum Ø; Umbuchung ohne Wert | `buchen()` |
| Chargenpflicht | keine Buchung/kein Wareneingang ohne Charge | `buchen()`, `wareneingang.services.buchen()` |
| Seriennummer (Feature 7) | Charge mit Art `SERIENNUMMER`; je Bewegung genau 1 Einheit, kein Zugang bei vorhandenem Bestand | `buchen()`, `charge_holen()` |
| MHD-Pflicht (Feature 7) | Wareneingang und Fertigmeldung nur mit MHD | `wareneingang.services.buchen()`, `produktion.services.fertigmelden()` |
| FEFO (Feature 7) | kürzestes MHD zuerst, ohne MHD FIFO; Auslieferung ohne gesperrte/abgelaufene/zu kurze Chargen | `lager.chargen.fefo()`, `vertrieb.services._zuteilen()`, `produktion.services.entnahme_bestaende()` |
| Chargensperre (Feature 7) | kein Abgang aus FREI, keine Umbuchung GESPERRT → FREI; Protokoll unveränderlich | `buchen()`, `lager.chargen.sperren()/entsperren()`, Trigger `lager_chargenprotokoll_unveraenderlich` |
| Rückverfolgung (Feature 7) | nur lesend aus WE-Positionen, Materialentnahmen, Fertigmeldungen, Lieferpositionen, Lagerbewegungen | `lager.chargen.rueckwaerts()/vorwaerts()/rueckruf()` |
| QS | QS-pflichtige Zugänge in Sperrbestand; Freigabe = Umbuchung GESPERRT → FREI | `wareneingang.services.qs_entscheiden()` |
| Nummern | BA-, EA-, EK- (bei Freigabe), WEB-, INV- | `naechste_nummer()` |
| Bestellstatus | aus gelieferten/erledigten Positionen abgeleitet | `einkauf.services.status_fortschreiben()` |
| Fibu-Kopplung | nur Event `wareneingang.gebucht` (nach Commit) | Abonnent in `apps/fibu/ereignisse.py` (Logging) |

### Bestellstatus

```mermaid
stateDiagram-v2
    [*] --> ENTWURF
    ENTWURF --> BESTELLT: freigeben (Bestellung, Nummer EK-)
    ENTWURF --> ANGEFRAGT: freigeben (Anfrage, Nummer EA-)
    BESTELLT --> TEILGELIEFERT: Wareneingang (Teilmenge)
    TEILGELIEFERT --> GELIEFERT: Restlieferung / Restmenge abgeschlossen
    BESTELLT --> GELIEFERT: Wareneingang (vollständig)
    TEILGELIEFERT --> BESTELLT: Rücksendung der gesamten Liefermenge
    ENTWURF --> STORNIERT: stornieren (Grund)
    BESTELLT --> STORNIERT: stornieren (Grund, nur ohne Lieferung)
    ANGEFRAGT --> STORNIERT: stornieren (Grund)
    ENTWURF --> [*]: löschen
```


## Phase 3 – Produktion, BDE, Akkord

Neue Stammdaten in `apps/stammdaten` (`Arbeitsplatz`, `Mitarbeiter`, Auswahl `Lohnart`), Bewegungsdaten in
`apps/produktion`. Migration `stammdaten/0002` übernimmt den bisherigen Text-Arbeitsplatz und `akkordfaehig`
in die neuen Felder.

```mermaid
erDiagram
    ARBEITSPLATZ ||--o{ ARBEITSGANG : "Plan"
    ARBEITSPLATZ ||--o{ FA_ARBEITSGANG : "Auftrag"
    ARTIKEL ||--o{ FERTIGUNGSAUFTRAG : fertigt
    STUECKLISTE ||--o{ FERTIGUNGSAUFTRAG : "Version"
    ARBEITSPLAN ||--o{ FERTIGUNGSAUFTRAG : "Version"
    FERTIGUNGSAUFTRAG ||--o{ FERTIGUNGSAUFTRAG : "Unterauftrag (uebergeordnet)"
    FERTIGUNGSAUFTRAG ||--o{ FA_MATERIAL : Bedarf
    FERTIGUNGSAUFTRAG ||--o{ FA_ARBEITSGANG : Arbeitsgaenge
    FA_MATERIAL o|--o| FERTIGUNGSAUFTRAG : "unterauftrag"
    FA_MATERIAL ||--o{ MATERIALENTNAHME : entnommen
    MATERIALENTNAHME ||--|| LAGERBEWEGUNG : "ABGANG"
    FERTIGUNGSAUFTRAG ||--o{ FERTIGMELDUNG : gemeldet
    FERTIGMELDUNG ||--|| LAGERBEWEGUNG : "ZUGANG"
    FERTIGMELDUNG }o--|| CHARGE : "Fertigungscharge"
    MITARBEITER ||--o{ ANWESENHEIT : "Kommen/Gehen"
    MITARBEITER ||--o{ STEMPELUNG : stempelt
    FA_ARBEITSGANG ||--o{ STEMPELUNG : Zeiten
    FA_ARBEITSGANG ||--o{ RUECKMELDUNG : Mengen
    STEMPELUNG |o--o{ RUECKMELDUNG : "beim Abstempeln"
    MITARBEITER }o--o| USER : "optional"

    ARBEITSPLATZ {
        string code UK
        string bezeichnung
        string art "MASCHINE | HAND"
        string kostenstelle
        decimal stundensatz "EUR/h"
    }
    MITARBEITER {
        string personalnummer UK
        string ausweisnummer "Stempelkarte, eindeutig wenn gesetzt"
        string vorname
        string nachname
        string lohngruppe
        decimal stundenlohn "Grundlohn EUR/h"
        decimal akkordrichtsatz "EUR/h"
        fk benutzer "optional"
    }
    FERTIGUNGSAUFTRAG {
        string nummer UK "FA-JJJJ-NNNNN"
        fk artikel
        fk stueckliste
        fk arbeitsplan
        decimal menge
        date starttermin
        date termin
        string status
        fk uebergeordnet
        fk ziel_lagerort
        decimal gut_menge
        decimal ausschuss_menge
        datetime freigegeben_am
        string storno_grund
    }
    FA_MATERIAL {
        fk auftrag
        int position
        fk artikel
        decimal soll_menge
        decimal entnommen_menge
        fk unterauftrag
    }
    FA_ARBEITSGANG {
        fk auftrag
        int position "Code = Auftragsnr-Position"
        string bezeichnung
        fk arbeitsplatz
        decimal ruestzeit_min
        decimal stueckzeit_min
        string lohngruppe
        string lohnart
        string status "OFFEN | LAEUFT | UNTERBROCHEN | ERLEDIGT"
        decimal gut_menge
        decimal ausschuss_menge
        decimal nacharbeit_menge
    }
    ANWESENHEIT {
        fk mitarbeiter
        datetime kommen
        datetime gehen
    }
    STEMPELUNG {
        fk mitarbeiter
        fk arbeitsgang
        string taetigkeit "RUESTEN | FERTIGEN"
        datetime beginn
        datetime ende
        string ende_art "UNTERBRECHUNG | ENDE"
        string quelle "TERMINAL | API | MANUELL"
        bool korrigiert
        string korrektur_grund
    }
    RUECKMELDUNG {
        fk arbeitsgang
        fk mitarbeiter
        fk stempelung
        datetime zeitpunkt
        decimal gut_menge
        decimal ausschuss_menge
        string ausschuss_grund
        decimal nacharbeit_menge
    }
    MATERIALENTNAHME {
        fk auftrag
        fk material
        fk artikel
        fk charge
        fk lagerort
        decimal menge
        decimal wert
        fk bewegung
    }
    FERTIGMELDUNG {
        fk auftrag
        decimal menge
        fk charge
        fk lagerort
        decimal materialkosten
        decimal lohnkosten
        decimal platzkosten
        decimal herstellkosten_stueck
        fk bewegung
    }
```

### Regeln Phase 3

| Bereich | Regel | Umsetzung |
|---|---|---|
| Nummern | `FA-` (Anlage), Fertigungscharge `FC-` (Fertigmeldung ohne eigene Nummer) | `naechste_nummer()` |
| Freigabe | kopiert Stücklisten-Bedarf (eine Ebene, × Menge) und Arbeitsgänge; optional Unteraufträge für fehlende Eigenfertigungsteile | `produktion.services.freigeben()` |
| Fehlteile | Bedarf gegen **freien** Bestand, mehrstufig für Eigenfertigungsteile | `fehlteile()` |
| Stempeln | höchstens eine offene Stempelung und eine offene Anwesenheit je Mitarbeiter, keine Überschneidung, Ende ≥ Beginn | Service-Prüfung + Partial-Unique- und Check-Constraints |
| Korrektur | nur mit Recht `bde.ändern`, Grund Pflicht, Vorher/Nachher im Audit-Log | `stempelung_korrigieren()`, `nachtragen()` |
| Rückmeldung | Ausschuss nur mit Grund; Mengen ≥ 0 | `rueckmelden()` |
| Lager | Entnahme = `ABGANG`, Fertigmeldung = `ZUGANG` ausschließlich über `lager.services.buchen()` (Journal-Trigger bleibt wirksam) | `material_entnehmen()`, `fertigmelden()` |
| Bewertung | Herstellkosten = Material (Entnahmewerte) + Lohn (Ist-Zeit × Richtsatz/Stundenlohn) + Arbeitsplatz (Ist-Zeit × Stundensatz) | `ist_kosten()`, `fertigmelden()` |
| Akkord | Vorgabe = Σ Gut × te + tr; Leistungsgrad = Vorgabe/Ist; Verdienst = Vorgabe × Richtsatz/60; Garantie = Ist × max(Stundenlohn, Mindestlohn)/60 | `akkord_auswertung()` |
| Fibu-Kopplung | nur Events `produktion.material_entnommen`, `produktion.fertiggemeldet` | Abonnent in `apps/fibu/ereignisse.py` (Logging) |

### Status Fertigungsauftrag

```mermaid
stateDiagram-v2
    [*] --> ENTWURF
    ENTWURF --> FREIGEGEBEN: freigeben (Material + Arbeitsgänge kopieren)
    FREIGEGEBEN --> IN_ARBEIT: erste Entnahme / Anstempelung
    FREIGEGEBEN --> TEILGEFERTIGT: erste Rückmeldung
    IN_ARBEIT --> TEILGEFERTIGT: Rückmeldung oder Teil-Fertigmeldung
    TEILGEFERTIGT --> ABGESCHLOSSEN: Restmenge gemeldet oder „abschließen“
    IN_ARBEIT --> ABGESCHLOSSEN: Fertigmeldung der gesamten Menge
    ENTWURF --> STORNIERT: stornieren (Grund)
    FREIGEGEBEN --> STORNIERT: stornieren (ohne Entnahme/Fertigmeldung, niemand angestempelt)
    IN_ARBEIT --> STORNIERT: dto.
    ENTWURF --> [*]: löschen
```

### Kapazitäts- & Ressourcenplanung (Feature 8)

Erweitert Arbeitsplatz, Fertigungsauftrag und Arbeitsgang um Kapazitäts- und Planfelder; neue Tabellen nur für
Schichtmodelle, Betriebskalender, Ausfallzeiten, Belegungen (Plan je Tag) und das Umplanungsprotokoll.

```mermaid
erDiagram
    Schichtmodell ||--o{ Arbeitsplatz : "Kapazität (leer = Standard)"
    Arbeitsplatz ||--o{ Ausfallzeit : "mindert Kapazität"
    Arbeitsplatz ||--o{ FAArbeitsgang : "ausführender Platz"
    Fertigungsauftrag ||--o{ FAArbeitsgang : "plan_start/plan_ende"
    FAArbeitsgang ||--o{ Belegung : "Minuten je Tag"
    Arbeitsplatz ||--o{ Belegung : "belastet"
    FAArbeitsgang ||--o{ Umplanung : "Protokoll (unveränderlich)"
    Betriebskalender }o..o{ Arbeitsplatz : "Feiertag / Betriebsruhe / Arbeitstag gilt für alle"

    Schichtmodell {
        string code UK
        time beginn
        decimal mo_bis_so "Stunden je Wochentag 0-24"
        bool standard "genau eines (Partial-Unique)"
    }
    Arbeitsplatz {
        string art "MASCHINE / HAND / PERSONAL"
        int anzahl "parallel"
        decimal effizienz "Prozent 0-200"
        bool kapazitaet_begrenzt
    }
    Betriebskalender {
        date datum UK
        string art "FEIERTAG / BETRIEBSRUHE / ARBEITSTAG"
        decimal stunden "nur ARBEITSTAG"
    }
    Ausfallzeit {
        date von
        date bis "bis >= von (Check)"
        decimal stunden_je_tag "leer = ganztägig"
        string grund
    }
    Fertigungsauftrag {
        datetime plan_start
        datetime plan_ende
        datetime terminiert_am
        string terminierung "z. B. vorwärts, begrenzt"
    }
    FAArbeitsgang {
        datetime plan_start
        datetime plan_ende
        decimal plan_minuten
        bool plan_fixiert
    }
    Belegung {
        date datum
        decimal minuten
    }
    Umplanung {
        datetime zeitpunkt
        datetime alt_start
        datetime neu_start
        string grund "Pflicht"
    }
```

| Bereich | Regel | Umsetzung |
|---|---|---|
| Kapazität | Minuten/Tag = Schichtstunden(Wochentag) × 60 × Anzahl × Effizienz/100; Feiertag/Betriebsruhe → 0, Arbeitstag → Stunden des Eintrags; Ausfall ganztägig → 0, sonst − Stunden je Tag | `kalender.Kalender.minuten()` |
| Feiertage | Osterformel ohne Zusatzpaket, Vorlage je Bundesland (`ERP_FEIERTAGE_LAND`, Standard BY); Übernahme legt nur fehlende Tage an | `kalender.feiertage()`, `feiertage_uebernehmen()`, `erp_feiertage` |
| Terminierung | nur offene Aufträge (freigegeben, in Arbeit, teilgefertigt); Arbeitsgänge nacheinander; Last = Rüstzeit (falls nicht begonnen) + offene Menge × te; erledigte und fixierte Arbeitsgänge bleiben stehen | `planung.terminieren()` |
| Begrenzt/unbegrenzt | begrenzt nur bei Arbeitsplätzen mit `kapazitaet_begrenzt`; belegte Minuten anderer offener Aufträge werden berücksichtigt | `planung._Planer` |
| Rückwärts | vom Endtermin 23:59; Start vor jetzt → Ausweich vorwärts mit Hinweis | `planung.terminieren()` |
| Termin gefährdet | geplantes Ende (Datum) nach Endtermin | `Fertigungsauftrag.termin_gefaehrdet` |
| Neuplanung | Reihenfolge Endtermin → Starttermin → Nummer; ab `ERP_KAPAZITAET_JOB_AB` als Job | `planung.neuplanung()`, Job `produktion.neuplanung` |
| Umplanung | Grund Pflicht; nicht in die Vergangenheit; Arbeitsplatzwechsel nur bei Status OFFEN und aktivem Platz; Arbeitsgang wird unbegrenzt ab neuem Start geplant und (standardmäßig) fixiert, Folgegänge begrenzt nachgezogen | `planung.umplanen()` |
| Protokoll (GoBD) | `Umplanung` kann weder geändert noch gelöscht werden; Arbeitsgang mit Protokoll ist geschützt (`PROTECT`) | `Umplanung.save()/delete()` |
| Auslastung | Belastung nur aus offenen Arbeitsgängen offener Aufträge; Stufe „hoch“ > 85 %, „über“ > 100 % oder Last ohne Kapazität; konstante Abfragenzahl | `planung.auslastung()` |
| Plan/Ist | Soll = Vorgabezeit, Ist = Summe Stempelzeiten, Verzug = Ist-Ende bzw. heute gegen Planende | `planung.plan_ist()` |

## Phase 4 – Finanzbuchhaltung (`apps/fibu`)

```mermaid
erDiagram
    Geschaeftsjahr ||--|{ Periode : "12 Monate"
    Periode ||--o{ Buchung : enthaelt
    Buchung ||--|{ Buchungszeile : "Soll = Haben"
    Buchungszeile }o--|| Konto : "SKR03/SKR04"
    Buchungszeile }o--o| Steuerschluessel : "USt/VSt/igE/13b"
    Buchungszeile ||--o{ Buchungszeile : "Steuerzeilen"
    Buchung |o--o| Buchung : "storno_von"
    Buchung ||--o{ OffenerPosten : erzeugt
    OffenerPosten }o--|| Geschaeftspartner : Personenkonto
    OffenerPosten ||--o{ Ausgleich : "Zahlung/Skonto"
    Eingangsrechnung ||--|{ ERPosition : enthaelt
    ERPosition }o--o| BestellPosition : "Rechnungspruefung"
    Eingangsrechnung |o--o| Buchung : gebucht
    Bankkonto ||--o{ Bankimport : "CAMT/MT940"
    Bankimport ||--|{ Bankumsatz : enthaelt
    Bankumsatz }o--o| Buchung : "Zuordnung"
    Mahnlauf ||--|{ Mahnung : "je Partner"
    Mahnung }o--|| Mahnstufe : stufe
    Mahnung ||--|{ MahnPosition : enthaelt
    MahnPosition }o--|| OffenerPosten : op
    Kontierungsregel }o--|| Konto : "Vorgang x Artikelart x Schluessel"
```

Regeln:
- `Buchung`: Nummer aus dem Kreis `FIBU_BUCHUNG`, `quelle`/`quelle_id` sind eindeutig, damit Automatikbuchungen
  idempotent sind. Ab `status = FESTGESCHRIEBEN` gelten `ketten_index`, `pruefsumme` und `vorgaenger_pruefsumme`
  (SHA-256-Kette). PG-Trigger `fibu_buchung_gobd`/`fibu_zeile_gobd` verbieten UPDATE/DELETE.
- `Periode.gesperrt`: Danach sind keine Buchungen mit einem Belegdatum in dieser Periode mehr möglich.
- `OffenerPosten.offen`: Restbetrag. `steuer_aufteilung` (Schlüssel, netto, Steuer) dient der Skonto-Steuerkorrektur.
- `Bankumsatz.dubletten_schluessel`: SHA-256 über IBAN, Datum, Betrag, Referenz, Zweck und Name.
- `Konto`: zusätzlich `kontoart`, `bilanz_position`, `guv_position`, `steuerschluessel` (Automatikkonto), `automatik`
  (Code) und `partner` (Personenkonten). `Geschaeftspartner`: `iban`, `mahnsperre`, `debitorenkonto`, `kreditorenkonto`.

## Phase 5 – Vertrieb und Versand (`apps/vertrieb`, `apps/versand`)

| Modell | Zweck / wichtige Felder |
|---|---|
| Lead | Interessent: Firma, Kontakt, Status (NEU/QUALIFIZIERT/ANGEBOT/GEWONNEN/VERLOREN), Zuständiger, → Geschäftspartner nach Umwandlung |
| Aktivitaet | Anruf/Besuch/E-Mail/Notiz zu Lead oder Kunde, Wiedervorlage-Datum, erledigt |
| Verkaufschance | Lead/Kunde, Wert, Wahrscheinlichkeit %, erwarteter Abschluss |
| Kundenpreis | Artikel, Kunde (leer = alle), ab Menge, Preis oder Rabatt %, gültig von/bis |
| Auftrag / AuftragPosition | Kundenauftrag (Nummernkreis), Quelle MANUELL/ANGEBOT/SHOP/EDI/MARKTPLATZ, Status, AB-Beleg; Positionen mit Menge, geliefert, berechnet, Liefertermin, optional Fertigungsauftrag |
| Lieferung / LieferPosition | Lieferschein (Beleg) mit Status, Kommissionier-Referenz (LVS), Gewicht/Paletten; Positionen mit Menge, Charge, Packstück |
| Shop / ShopBestellung | Shop mit Token-Hash; Bestellung mit externer Nummer (eindeutig je Shop → Idempotenz) → Auftrag |
| EdiPartner / EdiArtikelZuordnung | GLN je Kunde, Kundenartikelnummer ↔ Artikel |
| EdiNachricht | Richtung EIN/AUS, Typ ORDERS/ORDRSP/DESADV/INVOIC, Status, Inhalt, Fehlerprotokoll, Bezug Auftrag/Lieferung/Beleg |
| Region / PlzKoordinate | PLZ-Bereiche, Liefertage, Sortierung PLZ/ENTFERNUNG, Standardfahrzeug; Geokoordinaten je PLZ (offline) |
| Fahrzeug | Kennzeichen, max. Gewicht, max. Paletten |
| Tour / TourStopp | Tour (Nummernkreis) je Datum/Region/Fahrzeug mit Status; Stopps = Lieferscheine mit Reihenfolge |
| LvsProtokoll | Export/Import zum Lagerverwaltungssystem (Format, Inhalt, Ergebnis, Fehler) |

Rechnungen, Gutschriften, Angebote und Auftragsbestätigungen bleiben Belege (`apps/belege`) – GoBD-Festschreibung,
Hash-Kette und Fibu-Automatikbuchung gelten unverändert; Lagerabgänge laufen über das Lagerjournal.

## Shops & Marktplätze (`apps/shopapi`, Feature 1)

| Modell | Zweck / wichtige Felder |
|---|---|
| Verkaufskanal | Name (eindeutig), Typ SHOPIFY/AMAZON/EBAY/REST, aktiv, Basis-URL, Konto-/Verkäufer-ID, Client-ID, Marktplatz-ID, Standort-ID, API-Version; Geheimnisse `zugangstoken`, `client_secret`, `webhook_geheimnis` (verschlüsselt) oder `env_praefix` (Umgebungsvariablen haben Vorrang); Standardkunde, Lager, Versandartikel, Preise brutto, Auto-Bestätigung, Bestandspuffer, Versand melden/ohne Tracking, Versanddienstleister, Intervalle Bestellungen/Bestand, Bestellungen seit, letzte Abrufe und Testergebnis |
| KanalArtikel | Zuordnung Kanal + SKU (eindeutig) ↔ Artikel, Listing-ID, aktiv, Bestand melden, zuletzt gemeldeter Bestand/Zeitpunkt/Fehler |
| KanalBestellung | Kanal + externe ID (**eindeutig → Idempotenz**), externe Nummer, Status IMPORTIERT/KLAERUNG/IGNORIERT, → Auftrag (1:1), Käufer, Währung, Summe brutto, Versandkosten, Rabatte, Marktplatzgebühren (nur dokumentiert), normierte Bestelldaten (JSON), Hinweis |
| Versandmeldung | Lieferung (1:1) → Kanalbestellung, Versanddienstleister, Trackingnummer, Status WARTET/BEREIT/GEMELDET/FEHLER, Versuche, letzter Fehler, gemeldet am |
| SyncLauf | Protokoll je Lauf: Kanal, Art BESTELLUNGEN/BESTAND/VERSAND/TEST/WEBHOOK, Status LAEUFT/OK/TEILWEISE/FEHLER, Start/Ende, Zähler OK/Fehler/Klärfälle, Meldungen (JSON, deutsch), Fehlertext, Job-Bezug |
| Klaerfall | Kanal, Art SKU/ARTIKEL/VERSAND/DATEN/STORNO/BESTAND/VERSANDMELDUNG, Status OFFEN/ERLEDIGT, Referenz, SKU, Beschreibung, Bezug Kanalbestellung, erledigt am/von |

Regeln: Ein Auftrag entsteht je externer Bestellung genau einmal (unique `kanal, externe_id`); erneute Abrufe und
Webhooks aktualisieren nur Status/Daten der Kanalbestellung, nie einen bestehenden Auftrag. Geheimnisse stehen nie im
Code und werden im Änderungsprotokoll maskiert; `SyncLauf` ist als reines Betriebsprotokoll vom Audit-Log
ausgenommen. Klärfälle werden beim erfolgreichen erneuten Import automatisch geschlossen. `Auftrag.quelle` kennt
zusätzlich `MARKTPLATZ` (Migration `vertrieb 0002`).

## Phase 6 – Reporting (`apps/reporting`)

| Modell | Zweck / wichtige Felder |
|---|---|
| Berichtsvariante | Gespeicherte Filter je Benutzer: benutzer → User, bericht (Code aus der Registry, z. B. `vertrieb.umsatz_kunde`), name, filter (JSON), favorit (im Dashboard/Cockpit), erstellt_am; eindeutig je (benutzer, bericht, name) |

Berichte selbst sind keine Datenbankobjekte: Sie werden im Code über die Bericht-Registry
(`apps/reporting/registry.py`, je Modul `berichte.py`) registriert und lesen nur über Querysets/Services der
Fachmodule. Reporting schreibt nicht in fremde Tabellen.

## SEPA-Zahlungsverkehr (`apps/fibu_sepa`)

| Modell | Zweck / wichtige Felder |
|---|---|
| SepaMandat | Lastschriftmandat eines Kunden: partner, mandatsreferenz (Nummernkreis SEPA_MANDAT), typ (CORE/B2B), art (RCUR/OOFF), unterschrieben_am, kontoinhaber, iban, bic, status (aktiv, widerrufen, gesperrt, verfallen, beendet), letzte_lastschrift (FNAL), letzte_nutzung; Verfall 36 Monate nach letzter Nutzung |
| Zahlungslauf | Überweisungs- oder Lastschriftlauf: nummer (SEPA_UEBERWEISUNG/SEPA_LASTSCHRIFT), art, bankkonto, ausfuehrungsdatum, status (Entwurf → freigegeben → exportiert → ausgeführt; verworfen/storniert), msg_id, summe, anzahl, xml_inhalt, xml_dateiname, xsd_geprueft, buchung/storno_buchung, Freigabe-/Export-/Storno-Benutzer und -Zeitpunkt; nach Export per Trigger eingefroren |
| ZahlungslaufPosten | Position je offenem Posten: lauf, op, partner, mandat, ausgewaehlt, name, iban, bic, offen, skonto, betrag, verwendungszweck, end_to_end_id, pmtinf_id, sequenz, mandatsreferenz, mandat_datum, lastschrift_typ, status (offen, abgeglichen, zurückgegeben), bankumsatz, abgleich_buchung |
| Ruecklastschrift | Verarbeitete Rücklastschrift: posten, bankumsatz (1:1), grund (ISO-Code), betrag, gebuehr, gebuehr_weiterbelastet, gebuehr_op, buchung (Belegnummer aus Nummernkreis SEPA_RUECKLAST, „RL-“), erfasst_von/-am; Gründe wie AC04/MD01 sperren das Mandat, MD06 wird vermerkt |

Ergänzte Felder: `Mandant.glaeubiger_id`, `Geschaeftspartner.bic`, `Bankumsatz.sammlerreferenz` und
`Bankumsatz.rueckgabegrund`, Ausgleichsart `RUECKLAST`. Trigger `fibu_sepa_lauf_gesperrt` und
`fibu_sepa_posten_gesperrt` (Migration `0002_sperre_trigger`).


## Dokumentenmanagement (`apps/dms`)

```mermaid
erDiagram
    Stapel ||--o{ Dokument : "Upload / Eingangsordner"
    Dokument ||--|{ DokumentVersion : "Original, PDF/A"
    DokumentVersion |o--o{ DokumentVersion : "quelle (Ableitung)"
    Dokument ||--|{ DokumentProtokoll : "nur INSERT"
    Dokument |o--o{ Dokument : "eltern (Sammel-PDF → Teile)"
    Dokument }o--o{ Tag : Schlagwoerter
    Dokument }o--o| Geschaeftspartner : partner
    Dokument }o--o| Beleg : beleg
    Dokument }o--o| Buchung : buchung
    Dokument }o--o| Eingangsrechnung : "nach Verbuchung"
    Kontierungsregel }o--|| Geschaeftspartner : Lieferant
    Kontierungsregel }o--|| Konto : Aufwandskonto
    MailEingang }o--o| Stapel : "Anhänge einer Mail"
    Eingangsrechnung }o--o| Bestellung : "Dreifach-Abgleich"
    ERPosition }o--o| BestellPosition : "zugeordnete Position"
```

| Modell | Zweck / wichtige Felder |
|---|---|
| Stapel | Verarbeitungsstapel: Nummer (Kreis `DMS_STAPEL`), Quelle UPLOAD/EINGANGSORDNER/TRENNUNG/EMAIL/API, Vorgabe-Dokumentart, `automatisch_trennen`; Fortschritt aus den Status der Dokumente |
| Dokument | Nummer (Kreis `DMS_DOKUMENT`), Titel, Art (ER/AR/VERTRAG/LIEFERSCHEIN/SONSTIGES), Status (NEU, OCR, ERKANNT, PRUEFEN, GEBUCHT, ABGELEGT, FEHLER), Stapel, `eltern`/`seiten_von`/`seiten_bis`/`aufgeteilt` (Sammel-PDF), Partner, Tags, Dokumentdatum, Bemerkung, `metadaten` (JSON), Bezüge `beleg`, `buchung`, `eingangsrechnung`, `seiten`, `textquelle` (textlayer/ocr/xml), `ocr_text`, `suchvektor` (tsvector, GIN-Index `dms_dokument_suche`), `erkennung` (JSON: Felder mit Wert + Konfidenz inkl. `bestellnummer`, Positionen, Plausibilität, `abgleich` = Dreifach-Abgleich: Auswahl auto/manuell/ohne, Vorschläge offener Bestellungen, `bestellung_id`, Quelle, Vergleichszeilen je Position mit Abweichungen KEIN_WE/MENGE/PREIS, Positionen ohne Bezug, noch nicht berechnete Bestellpositionen, Toleranzen, `freigabe` mit Begründung/Benutzer/Signatur), `konfidenz`, `fehlermeldung`, `archiviert`/`archiviert_am`/`archiviert_von`, `aufbewahren_bis` |
| DokumentVersion | Unveränderbare Datei: Version, Art ORIGINAL/PDFA, `quelle` (Original einer PDF/A-Ableitung), Datei (`media/dms/JJJJ/MM/`), Dateiname, MIME, Größe, `sha256` |
| DokumentProtokoll | Revisionsprotokoll: Zeitpunkt, Benutzer(name), Aktion (Eingang, Texterkennung, Belegerkennung, Korrektur, Verbucht, Archiviert, …), Text |
| Tag | Schlagwort mit Farbe |
| MailEingang | E-Mail-Rechnungseingang (`dms_mailabruf`, Migration 0003): `message_id` (eindeutig → Dublettenschutz; ohne Header SHA-256 der Rohmail), Absender, Betreff, `gesendet_am`, Postfach, Status UEBERNOMMEN/OHNE_ANHANG/IGNORIERT/FEHLER/ABGEBROCHEN, Anzahl Anhänge, Hinweise (abgelehnte Anhänge), Fehler, Versuche (max. 3), `stapel`. Absender/Betreff/Message-ID stehen zusätzlich im Dokumentprotokoll und in `Dokument.metadaten["email"]` |
| Kontierungsregel | Lernregel je Lieferant (+ optional Stichwort in der Positionsbeschreibung): Konto, Steuerschlüssel, Anzahl Verwendungen, gelernt/manuell, zuletzt verwendet |

Regeln:
- **GoBD**: PG-Trigger `dms_version_gobd` und `dms_protokoll_gobd` verbieten jedes UPDATE von Versionen und
  Protokolleinträgen (nur Anfügen) sowie das Löschen, sobald das Dokument archiviert ist; `dms_dokument_gobd`
  verbietet das Löschen archivierter Dokumente, das Zurücknehmen der Archivierung, Änderungen an `nummer`, `art`,
  `ocr_text`, `archiviert_am`, `erstellt_am` und das Verkürzen von `aufbewahren_bis` (Code-Sperre zusätzlich in
  `Dokument.save()`/`services.py`).
- `aufbewahren_bis` = 31.12. des Jahres (Dokumentdatum bzw. Eingang) + Frist je Art (ER/AR 8, VERTRAG 10, sonst 6
  Jahre; überschreibbar über `ERP_DMS_AUFBEWAHRUNG`). Es wird nichts automatisch gelöscht.
- Verbuchung legt **keine eigene Buchungsstruktur** an: `fibu.Eingangsrechnung` + `ERPosition` (Kreis `FIBU_ER`),
  gebucht über `fibu.services.er_buchen` (Aufwand + Vorsteuer an Kreditor, `OffenerPosten` Art K, Hash-Kette der Fibu).
  Danach zeigen `Dokument.eingangsrechnung`/`Dokument.buchung` auf das Ergebnis (Rückverweis `dms_dokumente`).
- **WormEintrag** (`dms_wormeintrag`, Migrationen `dms/0004`, `0005`): Append-only-Manifest des WORM-Speichers –
  `version` (1:1 DokumentVersion), `sha256`, `pfad` (`<sha[:2]>/<sha256>`), `groesse`, `aufbewahren_bis`, `s3_ziel`,
  `vorgaenger_hash`, `kettenhash` (SHA-256 über Vorgänger|SHA|Pfad|Frist|Version); Trigger verbietet UPDATE/DELETE.
- **Skonto** (Migration `fibu/0004_skonto_eingangsrechnung`): `fibu.Eingangsrechnung` erhält `skonto_prozent`,
  `skonto_tage`, `skonto_bis`, `skontobetrag` (aus der Rechnung, Vorrang vor der Zahlungsbedingung des Lieferanten);
  `fibu.OffenerPosten` erhält `skontobetrag` (fester Skontobetrag laut Rechnung; 0 = Satz × Betrag). Die
  DMS-Erkennung liefert die Felder `skonto_prozent`, `skonto_tage`, `skonto_bis`, `skonto_betrag`.
- **Dreifach-Abgleich** (`apps/dms/abgleich.py`, keine eigene Tabelle, keine Migration): nutzt die vorhandenen
  Felder `fibu.Eingangsrechnung.bestellung` (FK → `einkauf.Bestellung`, Rückverweis `eingangsrechnungen`) und
  `fibu.ERPosition.bestellposition` (FK → `einkauf.BestellPosition`) sowie `BestellPosition.geliefert_menge` und
  `wareneingang.WEPosition.lieferpreis`. Bereits berechnete Mengen = Summe der Positionen gebuchter
  Eingangsrechnungen je Bestellposition. Die Verbuchung setzt `abweichung_akzeptiert`, weil die Prüfung samt
  begründeter Freigabe im DMS erfolgt ist; das Ergebnis steht in `Dokument.erkennung["abgleich"]` und im Protokoll.
- Dublettenprüfung: gleiche Datei (SHA-256 des Originals) beim Eingang; gleicher Lieferant + Rechnungsnummer
  gegen andere DMS-Dokumente und `fibu.Eingangsrechnung` vor der Verbuchung.

## E-Mail: Belegversand und Belegempfang (`apps/postfach`)

```mermaid
erDiagram
    Mandant |o--o{ Postfach : postfaecher
    Postfach |o--o{ EmailVorlage : "Absender-Postfach (optional)"
    Postfach ||--o{ Versand : versendungen
    Versand }o--|| ContentType : "objekt_typ + objekt_id (Beleg, Bestellung, Mahnung)"
    Versand }o--o| Geschaeftspartner : partner
    Versand }o--o| User : benutzer
    Versand |o--o| Versand : "wiederholung_von (Wiederholversuch)"
    Postfach ||..o{ MailEingang : "Abruf (Feld postfach = Name: Ordner)"
```

| Modell | Zweck / wichtige Felder |
|---|---|
| Postfach | Anbindung SMTP_IMAP oder M365_GRAPH, `mandant`, `aktiv`, `fuer_versand`, `fuer_empfang`, `standard` (höchstens eines, Constraint `postfach_ein_standard`), Absenderadresse/-name, Reply-To, `bcc_kopie`; SMTP-/IMAP-Host, Port, Verschlüsselung SSL/STARTTLS/KEINE, Benutzer, `passwort`/`imap_passwort` (verschlüsselt); `tenant_id`, `client_id`, `client_secret` (verschlüsselt), `graph_postfach`; `geheimnis_env` (Name einer Umgebungsvariablen, Vorrang vor gespeichertem Geheimnis); Empfang: `ordner`, `zielordner`, `fehlerordner`, `empfang_art`, `absender_filter`, `max_mails`, `timeout`; `letzter_test_am/_ok/_meldung`, `letzter_abruf_am` |
| EmailVorlage | Betreff/Text mit Platzhaltern je `belegart` (eindeutig; leer = Rückfallvorlage), optional Absender-Postfach, CC, BCC, `aktiv`. Standardvorlagen per Migration `postfach/0003` |
| Versand | Versandprotokoll je Versuch: `erstellt_am`, `benutzer` + `benutzer_name`, `postfach`, `absender`, Beleg generisch (`objekt_typ`, `objekt_id`, `belegart`, `belegnummer`), `partner`, An/CC/BCC, Betreff, Text, `anhaenge` (JSON: Name, Größe, SHA-256), `message_id` (eindeutig), `sammelversand` (z. B. Mahnlaufnummer), `wiederholung_von` (1:1), `versuch`, Status WARTET/GESENDET/FEHLER, `fehler`, `voruebergehend`, `gesendet_am` |

Regeln:
- Geheimnisse werden mit Fernet (Schlüssel `ERP_MAIL_SCHLUESSEL`, mehrere = Rotation; ohne Schlüssel abgeleitet aus
  `SECRET_KEY`) verschlüsselt gespeichert (Präfix `enc1:`), nie im Formular angezeigt und nie protokolliert.
- **Unveränderbarkeit**: PG-Trigger `postfach_versand_unveraenderlich` (Funktion `postfach_versand_schutz`,
  Migration `postfach/0003`) verbietet DELETE und jede Änderung der Inhaltsfelder; erlaubt sind nur der
  Statusübergang WARTET → GESENDET/FEHLER (mit `fehler`, `voruebergehend`, `gesendet_am`) und `benutzer_id` → NULL
  beim Löschen eines Benutzers. Ein Wiederholversuch legt einen neuen Eintrag an (`wiederholung_von`).
  `erp_pruefen` prüft, dass der Trigger vorhanden ist.
- Der Versandstatus wird nicht am (festgeschriebenen, GoBD-gesperrten) Beleg gespeichert, sondern aus dem
  Protokoll abgeleitet (`{% versandstatus %}`).
- Belegempfang: keine eigene Tabelle – `dms.MailEingang` (Dublettenschutz per Message-ID) und `dms.Stapel`;
  `MailEingang.postfach` enthält „Postfachname: Ordner“ bzw. bei `ERP_DMS_IMAP_*` den Ordner.

## REST-API-Konventionen (Feature 19)
Keine neuen Tabellen oder Felder. Filter, Suche und Sortierung der API arbeiten direkt auf den hier beschriebenen
Feldern (z. B. `belegdatum`, `status`, `partner_id`); als letztes Sortierkriterium dient immer der Primärschlüssel.

### Zoll-Stammdaten & Einfuhr-Referenzkalkulation (P5 / Feature C1, `apps/zoll`)

```mermaid
erDiagram
    ARTIKEL |o--o{ EINFUHRKALKULATIONSPOSITION : "artikel, PROTECT"
    BESTELLUNG |o--o{ EINFUHRKALKULATION : "bestellung, PROTECT"
    GESCHAEFTSPARTNER |o--o{ EINFUHRKALKULATION : "lieferant, PROTECT"
    EINFUHRKALKULATION ||--o{ EINFUHRKALKULATIONSPOSITION : "PROTECT, unveränderlich"
    BESTELLPOSITION |o--o{ EINFUHRKALKULATIONSPOSITION : "bestellposition"
    ZOLLSATZ |o--o{ EINFUHRKALKULATIONSPOSITION : "zollsatz (verwendeter Satz)"
```

| Tabelle | Wichtige Felder | Schlüssel / Typen | Werte |
|---|---|---|---|
| `stammdaten_artikel` (neu: Felder) | `zolltarifnummer` (Validator 8/10 Ziffern), `ursprungsland`, `nettogewicht_kg`, `praeferenzberechtigt`; `gewicht_kg` heißt jetzt „Bruttogewicht“ | Migration `stammdaten 0008_zoll_stammdaten` normalisiert vorhandene Nummern (Leerzeichen/Punkte entfernt) | `ursprungsland`: ISO-3166 Alpha-2, leer erlaubt |
| `zoll_zollsatz` (neu) | `warennummer`, `ursprungsland`, `drittlandszollsatz`, `praeferenzzollsatz`, `eust_satz`, `gueltig_ab`, `gueltig_bis`, `quelle`, `bemerkung`, `erfasst_von_id`, `erfasst_am`, `geaendert_am` | unique (`warennummer`, `ursprungsland`, `gueltig_ab`); Check `gueltig_bis ≥ gueltig_ab`, Sätze ≥ 0 | `warennummer`: 2–10 Ziffern (Präfix); `ursprungsland` leer = erga omnes |
| `zoll_einfuhrkalkulation` (neu) | `bezeichnung`, `bestellung_id`, `lieferant_id`, `stichtag`, `waehrung`, `kurs`, `aufteilung`, `fracht_grenze`, `versicherung`, `fracht_inland`, `nebenkosten`, `warenwert_eur`, `zollwert`, `zoll`, `eust_bemessung`, `eust`, `einstandswert`, `referenzwert`, `bemerkung`, `erstellt_von_id`, `erstellt_am` | Check `referenzwert = true`, `kurs > 0`; Nummer `EK-<id 5-stellig>` (Property) | `aufteilung`: `WERT`, `GEWICHT` |
| `zoll_einfuhrkalkulationsposition` (neu) | `kalkulation_id`, `position`, `artikel_id`, `bestellposition_id`, `bezeichnung`, `menge`, `warenwert`, `warenwert_eur`, `bruttogewicht_kg`, `warennummer`, `ursprungsland`, `praeferenz`, `zollsatz_id`, `zollsatz_manuell`, `zollsatz_prozent`, `eust_satz`, `anteil_fracht_grenze`, `anteil_versicherung`, `anteil_fracht_inland`, `anteil_nebenkosten`, `zollwert`, `zoll`, `eust_bemessung`, `eust`, `einstandswert`, `einstandspreis` | unique (`kalkulation`, `position`); Check `menge > 0` | Satz und Ergebnis werden als Momentaufnahme gespeichert |

Regeln:
- Satzfindung (`zoll.services.satz_finden`, eine Abfrage): alle Präfixe der Zolltarifnummer, gültig am Stichtag;
  Vorrang längste Warennummer → landesspezifisch vor erga omnes → jüngstes `gueltig_ab`. Präferenzsatz nur bei
  `praeferenzberechtigt` und gepflegtem `praeferenzzollsatz`.
- Keine Rückwirkung (`satz_anlegen`): Gibt es Sätze für Warennummer/Land, beginnt ein neuer frühestens heute und der
  laufende endet am Vortag; nur die Ersterfassung darf zurückliegen. `satz_beenden` frühestens zum Vortag.
- Rechnung je Position (Cent, kaufmännisch): Zollwert = Warenwert ÷ Kurs + Anteil Fracht bis Grenze + Anteil
  Versicherung; Zoll = Zollwert × Satz; EUSt-Bemessung = Zollwert + Zoll + Anteil Fracht ab Grenze; EUSt =
  Bemessung × EUSt-Satz; Einstandswert = Zollwert + Fracht ab Grenze + Nebenkosten + Zoll; Einstandspreis =
  Einstandswert ÷ Menge (4 Nachkommastellen). Kopfkosten nach Warenwert EUR oder Bruttogewicht, Rundungsrest an die
  Position mit dem größten Schlüssel.
- GoBD (PostgreSQL-Trigger, Migration `zoll 0002_gobd_trigger`, alle in `erp_pruefen`):
  `zoll_kalkulation_unveraenderlich` und `zoll_kalkpos_unveraenderlich` (UPDATE/DELETE verboten),
  `zoll_zollsatz_historie` (wirksamer Satz: nur `gueltig_bis` auf ≥ gestern setzbar; abgelaufener Satz gesperrt;
  DELETE nur bei Beginn in der Zukunft).



### Intrastat-Meldungen (P5 / Feature C2, `apps/intrastat`)

```mermaid
erDiagram
    INTRASTATMELDUNG ||--o{ INTRASTATPOSITION : "CASCADE (nur Entwurf)"
    INTRASTATMELDUNG ||--o{ INTRASTATQUELLE : "CASCADE (nur Entwurf)"
    INTRASTATPOSITION ||--o{ INTRASTATQUELLE : "Vorgänge der Position"
    INTRASTATMELDUNG |o--o{ INTRASTATMELDUNG : "berichtigt, PROTECT"
    WEPOSITION |o--o{ INTRASTATQUELLE : "we_position, PROTECT (Eingang)"
    LIEFERPOSITION |o--o{ INTRASTATQUELLE : "liefer_position, PROTECT (Versendung)"
    ARTIKEL ||--o{ INTRASTATQUELLE : "artikel, PROTECT"
    GESCHAEFTSPARTNER |o--o{ INTRASTATQUELLE : "partner, PROTECT"
```

| Tabelle | Wichtige Felder | Schlüssel / Typen | Werte |
|---|---|---|---|
| `intrastat_intrastateinstellung` (neu, ein Datensatz) | `bundesland_finanzamt`, `steuernummer`, `unterscheidungsnummer`, `region`, `art_des_geschaefts`, `verkehrszweig`, `ansprechpartner`, `telefon`, `email`, `testmeldung`, `schwelle_eingang`, `schwelle_versendung`, `pflicht_eingang`, `pflicht_versendung`, `geaendert_von_id`, `geaendert_am` | Melder-ID (Property) = Bundesland (2) + Steuernummer (11, 10-stellig + „0“) + Unterscheidungsnummer (3) | Defaults: Region `09`, Art `11`, Verkehrszweig `3`, Test an, Schwellen 3 Mio./1 Mio. € |
| `intrastat_intrastatmeldung` (neu) | `nummer`, `richtung`, `jahr`, `monat`, `art`, `berichtigt_id`, `berichtigungsgrund`, `status`, `anzahl_positionen`, `summe_masse_kg`, `summe_rechnungsbetrag`, `erstellt_von_id`, `erstellt_am`, `erfasst_am`, `abgeschlossen_von_id`, `abgeschlossen_am`, `dateiname`, `xml_datei`, `csv_datei`, `pruefsumme_xml`, `pruefsumme_csv` | unique `nummer` (Nummernkreis `INTRA`, `INTRA-JJJJ-nnnn`); unique (`richtung`, `jahr`, `monat`) für `art = ORIGINAL`; Check `monat` 1–12 | `richtung`: `EINGANG`, `VERSENDUNG` (flowCode A/D); `status`: `ENTWURF`, `ABGESCHLOSSEN`; `art`: `ORIGINAL`, `BERICHTIGUNG` |
| `intrastat_intrastatposition` (neu) | `meldung_id`, `nr`, `warennummer`, `warenbezeichnung`, `partnerland`, `ursprungsland`, `art_des_geschaefts`, `verkehrszweig`, `region`, `partner_ust_id`, `lieferbedingung`, `masse_kg`, `besondere_einheit`, `menge_besondere_einheit`, `rechnungsbetrag`, `statistischer_wert`, `anzahl_quellen`, `manuell_geaendert` | unique (`meldung`, `nr`) | `region` `99` nur Versendung; Export gerundet auf volle kg/€ |
| `intrastat_intrastatquelle` (neu) | `meldung_id`, `position_id`, `we_position_id`, `liefer_position_id`, `datum`, `beleg`, `partner_id`, `artikel_id`, `menge`, `masse_kg`, `betrag`, `hinweis` | – | Hinweis z. B. „Eigenmasse aus Bruttogewicht“ |

Regeln:
- Erfassung (`intrastat.services.vorgaenge`): Eingang = `WEPosition` (nicht zurückgesandt) mit Datum im Monat und
  Lieferant-Sitzland (Adresse HAUPT > RECHNUNG > sonstige) in `PARTNERLAENDER` (EU ohne DE, plus XI);
  Versendung = `LieferPosition` mit Lieferstatus gebucht/verladen/zugestellt, Lieferdatum im Monat, `lieferung.land`
  in `PARTNERLAENDER`. Aggregation je (KN-8, Partnerland, Ursprung, Art, Verkehrszweig, Region, USt-IdNr.).
- Schwellen (`schwellenpruefung`): Vorjahressumme > Schwelle oder manuell → ab Januar; sonst ab dem Monat, in dem die
  kumulierte Summe des Jahres die Schwelle überschreitet (Summen per DB-Aggregation je Monat).
- Abschluss (`abschliessen`): nur nach Monatsende und ohne Plausibilitätsfehler; erzeugt INSTAT/XML 6.2 und CSV,
  speichert SHA-256 (Hex) und setzt `ABGESCHLOSSEN`. Berichtigung = neue Meldung `art = BERICHTIGUNG` mit
  `berichtigt_id`, nur bei abgeschlossenem Original und ohne offenen Entwurf im Monat.
- GoBD (PostgreSQL-Trigger, Migration `intrastat 0002_gobd_trigger`, alle in `erp_pruefen`):
  `intrastat_meldung_gobd` (abgeschlossene Meldung weder UPDATE noch DELETE; beim Wechsel auf `ABGESCHLOSSEN`
  müssen beide Dateien gefüllt sein und `pruefsumme_* = encode(sha256(convert_to(datei,'UTF8')),'hex')`),
  `intrastat_position_gobd` und `intrastat_quelle_gobd` (kein INSERT/UPDATE/DELETE bei abgeschlossener Meldung).

### Versanddienstleister & Versandetiketten (P5 / Feature E1, `apps/paketversand`)

```mermaid
erDiagram
    LIEFERUNG ||--o{ SENDUNG : "lieferung, PROTECT (related sendungen)"
    VERSANDDIENSTLEISTER ||--o{ SENDUNG : "dienstleister, PROTECT"
    SENDUNG ||--o{ PACKSTUECK : "sendung, PROTECT (1..n)"
    SENDUNG ||--o{ TRACKINGEREIGNIS : "Sendungsverfolgung"
    SENDUNG |o--o{ VERSANDPROTOKOLL : "sendung (optional)"
    LIEFERUNG |o--o{ VERSANDPROTOKOLL : "lieferung (optional)"
    VERSANDDIENSTLEISTER |o--o{ VERSANDPROTOKOLL : "dienstleister (optional)"
    ETIKETTENVORLAGE |o--o{ VERSANDDIENSTLEISTER : "etikettenvorlage, PROTECT (Kontext VERSAND)"
### Kalkulation (P5 / Feature D1, `apps/kalkulation`)

```mermaid
erDiagram
    KOSTENART ||--o{ VERTEILUNGSSCHLUESSEL : "CASCADE"
    KOSTENSTELLE ||--o{ VERTEILUNGSSCHLUESSEL : "PROTECT"
    KOSTENSTELLE ||--o{ LEISTUNGSBEZIEHUNG : "von / an, PROTECT"
    BABPERIODE ||--o{ BABKOSTENZEILE : "CASCADE (nur Entwurf)"
    KOSTENART ||--o{ BABKOSTENZEILE : "PROTECT"
    KOSTENSTELLE |o--o{ BABKOSTENZEILE : "PROTECT (leer = per Schlüssel verteilen)"
    BABPERIODE |o--o{ ZUSCHLAGSSATZ : "quelle, PROTECT"
    ARBEITSPLATZ ||--o{ STUNDENSATZ : "PROTECT"
    ARTIKEL ||--o{ KALKULATION : "PROTECT"
    FERTIGUNGSAUFTRAG |o--o{ KALKULATION : "PROTECT"
    GESCHAEFTSPARTNER |o--o{ KALKULATION : "kunde, PROTECT"
```

| Tabelle | Wichtige Felder | Schlüssel / Typen | Werte |
|---|---|---|---|
| `paketversand_versanddienstleister` (neu) | `code`, `name`, `adapter`, `sandbox`, `api_url`, `benutzername`, `passwort`, `api_schluessel`, `api_geheimnis`, `kundennummer`, `abrechnungsnummer`, `produkt`, `etikett_format`, `etikettenvorlage_id`, `tracking_url`, `max_gewicht_kg`, `aktiv`, `reihenfolge`, `geaendert_am` | unique `code`; `passwort`/`api_schluessel`/`api_geheimnis` als verschlüsseltes Feld (Präfix `enc1:`, Schlüssel `ERP_MAIL_SCHLUESSEL`) | `adapter`: `MOCK`, `DHL`, `DPD`, `UPS`, `GLS`; `etikett_format`: `PDF`, `ZPL`; `tracking_url` mit Platzhalter `{nummer}`; Default `max_gewicht_kg` 31,5 |
| `paketversand_sendung` (neu) | `nummer`, `lieferung_id`, `dienstleister_id`, `adapter`, `sandbox`, `produkt`, `status`, `referenz`, `empfaenger_name`, `empfaenger_zusatz`, `empfaenger_strasse`, `empfaenger_plz`, `empfaenger_ort`, `empfaenger_land`, `empfaenger_email`, `empfaenger_telefon`, `gewicht_kg`, `sendungsnummer`, `etikett`, `etikett_format`, `etikett_sha256`, `etikett_quelle`, `tracking_status`, `tracking_aktualisiert`, `zugestellt_am`, `storniert_am`, `storno_grund`, `erstellt_von_id`, `erstellt_am`, `geaendert_am` | unique `nummer` (Nummernkreis `SEND`, `SEND-JJJJ-nnnnn`); Index `sendungsnummer`; Etikett-Datei unter `paketversand/%Y/%m/` | `status`: `ANGELEGT`, `GEDRUCKT`, `UNTERWEGS`, `ZUGESTELLT`, `PROBLEM`, `STORNIERT`; `etikett_quelle`: „Dienstleister“ oder „A2-Vorlage“ |
| `paketversand_packstueck` (neu) | `sendung_id`, `lfd_nr`, `gewicht_kg`, `laenge_cm`, `breite_cm`, `hoehe_cm`, `inhalt`, `paketnummer` | unique (`sendung`, `lfd_nr`) `paketversand_packstueck_nr` | `lfd_nr` 1..n je Sendung (Packstück-Etikett „1/n“) |
| `paketversand_trackingereignis` (neu) | `sendung_id`, `zeitpunkt`, `status`, `code`, `text`, `ort`, `erfasst_am` | unique (`sendung`, `zeitpunkt`, `status`, `code`) – doppelte Abfragen legen nichts doppelt an | `status`: `ANGEKUENDIGT`, `UNTERWEGS`, `ZUSTELLUNG`, `ZUGESTELLT`, `PROBLEM`, `RUECKLAUF` |
| `paketversand_versandprotokoll` (neu) | `zeitpunkt`, `aktion`, `lieferung_id`, `sendung_id`, `dienstleister_id`, `sendungsnummer`, `pruefsumme`, `benutzer_id`, `text`, `daten` (JSON) | nur Anfügen | `aktion`: `ANGELEGT`, `ETIKETT`, `DRUCK`, `TRACKING`, `STORNIERT`, `FEHLER`, `ZUGANG` |
| `etiketten_etikettenvorlage` (geändert, Migration `etiketten 0005_kontext_versand`) | `kontext` | – | neuer Kontext `VERSAND` (Versandetikett mit Sendungsnummer, Barcode, Empfänger, Packstück „x/n“) |

Regeln:
- Sendungsanlage (`paketversand.services.sendung_anlegen`): nur für Lieferscheine im Status `KOMMISSIONIERT`,
  `GEBUCHT` oder `VERLADEN`; je Lieferung höchstens eine aktive Sendung (`ANGELEGT`, `GEDRUCKT`, `UNTERWEGS`,
  `PROBLEM`), geprüft unter `select_for_update` auf der Lieferung. Der Lieferschein selbst wird nicht verändert;
  Empfängeranschrift und Gewicht werden in die Sendung kopiert. Packstück-Gewicht ≤ `max_gewicht_kg`.
- Adapter (`paketversand.adapter`): `MOCK` (Default, ohne Netz), `DHL`, `DPD`, `UPS`, `GLS` über HTTP mit
  `ERP_VERSAND_TIMEOUT`; Fehler werden als „Adresse ungültig“, „Zeitüberschreitung“ oder Dienstleisterfehler
  gemeldet und mit Aktion `FEHLER` protokolliert. `ERP_VERSAND_ADAPTER=mock` erzwingt den Mock-Adapter.
  Zugangsdaten aus `ERP_VERSAND_<CODE>_<FELD>` haben Vorrang vor den gespeicherten (verschlüsselten) Werten.
- Etikett: vom Dienstleister (PDF/ZPL) oder ersatzweise aus der A2-Vorlage im Kontext `VERSAND`; SHA-256 wird
  beim Speichern protokolliert und bei jedem Abruf/Druck geprüft. Druck über A1 (Belegart „Etikett“), danach
  Status `GEDRUCKT`.
- Sendungsverfolgung: Status aus dem jüngsten Ereignis – `UNTERWEGS`/`ZUSTELLUNG` → `UNTERWEGS`,
  `ZUGESTELLT` → `ZUGESTELLT` (mit `zugestellt_am`), `PROBLEM`/`RUECKLAUF` → `PROBLEM`; Massenabfrage per
  `manage.py paketversand_verfolgen --limit 500`.
- Storno nur bei `ANGELEGT` oder `GEDRUCKT` (beim Dienstleister und lokal, mit Grund); danach neue Sendung möglich.
- GoBD (PostgreSQL-Trigger, Migration `paketversand 0002_gobd_trigger`, alle in `erp_pruefen`):
  `paketversand_protokoll_unveraenderlich`, `paketversand_ereignis_unveraenderlich` und
  `paketversand_packstueck_unveraenderlich` (weder UPDATE noch DELETE); `paketversand_sendung_gobd` (kein DELETE;
  `nummer`, `lieferung_id`, `dienstleister_id`, `erstellt_am` unveränderbar; `sendungsnummer` und Etikett
  (`etikett`, `etikett_sha256`) nach dem ersten Setzen unveränderbar; `STORNIERT` ist endgültig).


### Umsatzsteuer-Voranmeldung, ZM und OSS (P5 / Feature E2, `apps/ustva`)

```mermaid
erDiagram
    FIBU_STEUERSCHLUESSEL ||--o| STEUERZUORDNUNG : "steuerschluessel, CASCADE (ZM-Art / OSS-Land)"
    USTMELDUNG ||--o{ USTMELDEZEILE : "meldung, CASCADE (nur Entwurf, per Trigger)"
    USTMELDUNG |o--o{ USTMELDUNG : "korrektur_von, PROTECT (Korrekturmeldung)"
    GESCHAEFTSPARTNER |o--o{ USTMELDEZEILE : "partner, PROTECT (ZM)"
    USTMELDUNG |o--o{ USTPROTOKOLL : "meldung, SET_NULL (Nummer als Kopie)"
    FIBU_BUCHUNGSZEILE }o--|| FIBU_STEUERSCHLUESSEL : "Datenquelle der Berechnung"
```

| Tabelle | Wichtige Felder | Schlüssel / Typen | Werte |
|---|---|---|---|
| `ustva_usteinstellung` (neu) | `steuernummer`, `voranmeldung_quartal`, `dauerfristverlaengerung`, `zm_quartal`, `oss_teilnahme`, `berater_name`, `berater_nummer`, `testmerker`, `geaendert_von_id`, `geaendert_am` | genau ein Datensatz (`laden()`) | `steuernummer` 13 Ziffern (ELSTER-Format); `testmerker` Default an |
| `ustva_steuerzuordnung` (neu) | `steuerschluessel_id`, `zm_art`, `oss_land`, `geaendert_am` | unique `steuerschluessel_id` (1:1 zu `fibu_steuerschluessel`) | `zm_art`: leer, `L`, `S`, `D`; `oss_land`: EU-Länder ohne DE; nie beides zugleich |
| `ustva_ustmeldung` (neu) | `nummer`, `art`, `jahr`, `zeitraumtyp`, `periode`, `von`, `bis`, `korrektur_von_id`, `korrekturgrund`, `status`, `anzahl_zeilen`, `summe_bemessung`, `summe_steuer`, `anzahl_buchungszeilen`, `werte_pruefsumme`, `berechnet_am`, `erstellt_von_id`, `erstellt_am`, `stb_name`, `stb_datum`, `stb_vermerk`, `freigabe_erfasst_von_id`, `freigabe_erfasst_am`, `abgegeben_von_id`, `abgegeben_am`, `uebermittelt_am`, `transferticket`, `dateiname`, `xml_datei`, `csv_datei`, `pruefsumme_xml`, `pruefsumme_csv` | unique `nummer` (Nummernkreis `UST_MELDUNG`, `UST-JJJJ-nnnn`); unique (`art`, `jahr`, `zeitraumtyp`, `periode`) für Originale (`ust_ein_original_je_zeitraum`, Bedingung `korrektur_von IS NULL`); Check `periode` 1–12, `von ≤ bis` | `art`: `USTVA`, `ZM`, `OSS`; `zeitraumtyp`: `MONAT`, `QUARTAL`; `status`: `ENTWURF`, `FREIGEGEBEN`, `ABGEGEBEN`; `summe_steuer` = Kz 83 (UStVA) bzw. Steuer gesamt (OSS) |
| `ustva_ustmeldezeile` (neu) | `meldung_id`, `nr`, `kennzahl`, `bezeichnung`, `land`, `ust_id`, `partner_id`, `zm_art`, `satz`, `bemessung`, `wert`, `steuer`, `anzahl` | unique (`meldung`, `nr`) `ust_zeile_nr_eindeutig` | UStVA: `kennzahl` + `wert` (Bemessungsgrundlage in vollen Euro bzw. Steuer in Cent), `bemessung` exakt; ZM: `ust_id`, `zm_art`, `wert` in vollen Euro; OSS: `land`, `satz`, `bemessung`, `steuer` |
| `ustva_ustprotokoll` (neu) | `meldung_id`, `meldung_nummer`, `aktion`, `text`, `benutzer_id`, `zeitpunkt` | nur Anfügen | `aktion`: `ERSTELLT`, `BERECHNET`, `FREIGEGEBEN`, `FREIGABE_ZURUECK`, `ABGEGEBEN`, `KORREKTUR`, `VERWORFEN`, `EXPORT`, `EINSTELLUNG` |

Regeln:
- Berechnung (`ustva.services.berechne_ustva/_zm/_oss`) aus `fibu_buchungszeile` mit Steuerschlüssel und
  Belegdatum im Zeitraum, je eine Aggregatabfrage. UStVA: Bemessungsgrundlage nach `kz_bemessung` (Ausgang
  Haben − Soll, Eingang Soll − Haben), Steuerzeilen nach `kz_steuer` (Umsatzsteuer bzw. Gegenkonto zweiseitiger
  Schlüssel) und `kz_vorsteuer` (Default 66). Bemessungsgrundlage auf volle Euro abgerundet (Richtung null); Steuer
  zu Kz 81/86/87/89/93 aus der gerundeten Bemessungsgrundlage, übrige Steuer centgenau; Kz 83 = Umsatzsteuer −
  Vorsteuer. Schlüssel mit `oss_land` gehen nur in die OSS-Meldung.
- ZM: Gruppierung nach Partner (Buchungszeile, sonst erste Partnerzeile derselben Buchung) und ZM-Art; Betrag
  kaufmännisch auf volle Euro. Ländercode aus dem Präfix der USt-IdNr. (`EL` ↔ GR).
- Je Art und Zeitraum genau ein Original; nach der Abgabe nur Korrekturmeldungen (`korrektur_von`, Grund Pflicht,
  höchstens eine offene Meldung je Zeitraum). UStVA-Korrektur mit Kz 10 = 1.
- Freigabe (`freigabe_dokumentieren`): nur Entwurf, Name und Datum (nicht in der Zukunft) Pflicht; Werte werden
  neu berechnet und geprüft (keine Fehler), `werte_pruefsumme` (SHA-256) eingefroren. Abgabe (`abgeben`): nur
  `FREIGEGEBEN` und unveränderte Fibu-Werte; erzeugt `xml_datei`/`csv_datei` mit SHA-256.
- GoBD (PostgreSQL-Trigger, Migration `ustva 0002_gobd_trigger`, alle in `erp_pruefen`): `ustva_meldung_gobd`
  (`ABGEGEBEN` weder änderbar noch löschbar; `FREIGEGEBEN` nicht löschbar, nur Abgabe ohne Änderung von Werten und
  Freigabe oder Rücknahme nach `ENTWURF`; `ABGEGEBEN` nur aus `FREIGEGEBEN` mit `stb_name`, `stb_datum`, beiden
  Dateien und passender SHA-256); `ustva_zeile_gobd` (kein INSERT/UPDATE/DELETE bei `FREIGEGEBEN`/`ABGEGEBEN`);
  `ustva_protokoll_unveraenderlich` (nur das `SET_NULL` von `meldung_id` beim Verwerfen eines Entwurfs erlaubt).


### Instandhaltung / Wartungsplanung (P5 / Feature E3, `apps/instandhaltung`)

```mermaid
erDiagram
    ARBEITSPLATZ |o--o{ WARTUNGSPLAN : "arbeitsplatz, PROTECT (Kapazitätswirkung)"
    ANLAGE |o--o{ WARTUNGSPLAN : "anlage, PROTECT"
    ZAEHLER ||--o{ ZAEHLERSTAND : "zaehler, PROTECT (unveränderbar)"
    ZAEHLER |o--o{ WARTUNGSPLAN : "zaehler, PROTECT (zählerbasiert)"
    WARTUNGSPLAN ||--o{ WARTUNGSPLANTEIL : "plan, CASCADE (Ersatzteile)"
    WARTUNGSPLAN |o--o{ WARTUNGSAUFTRAG : "plan, PROTECT"
    STOERMELDUNG |o--o{ WARTUNGSAUFTRAG : "stoermeldung, PROTECT"
    WARTUNGSAUFTRAG |o--o| AUSFALLZEIT : "ausfallzeit, 1:1 SET_NULL (produktion)"
    WARTUNGSAUFTRAG ||--o{ ERSATZTEILENTNAHME : "auftrag, PROTECT"
    ERSATZTEILENTNAHME }o--|| LAGERBEWEGUNG : "bewegung, PROTECT"
    WARTUNGSAUFTRAG |o--o{ IHPROTOKOLL : "auftrag, PROTECT"
```

Arbeitsplatz/Anlage (`arbeitsplatz_id`, `anlage_id`, beide `PROTECT`) haben Zähler, Wartungsplan, Störmeldung und
Wartungsauftrag gemeinsam; mindestens eines von beiden ist Pflicht (Checks `ih_*_objekt`). Seit P6 / D2
(`instandhaltung.0004_werkzeug_als_objekt`) ist zusätzlich `werkzeug_id` → `werkzeuge_werkzeug` (`PROTECT`) als
Objekt zulässig (Checks: mindestens Arbeitsplatz, Anlage **oder** Werkzeug); `instandhaltung_zaehlerstand.quelle`
kennt zusätzlich `WERKZEUG` (Nutzung bei der Werkzeugrückgabe).

| Tabelle | Wichtige Felder | Schlüssel / Typen | Werte |
|---|---|---|---|
| `instandhaltung_zaehler` (neu) | `arbeitsplatz_id`, `anlage_id`, `bezeichnung`, `einheit`, `stand`, `stand_am`, `aktiv` | Check `ih_zaehler_objekt` | `einheit`: `h`, `Stk`, `km`; `stand` = letzte Ablesung |
| `instandhaltung_zaehlerstand` (neu) | `zaehler_id`, `stand`, `zeitpunkt`, `quelle`, `bemerkung`, `benutzer_id` | nur Anfügen (Trigger) | `quelle`: `MANUELL`, `MOBIL`, `API`, `ERLEDIGUNG`; nie kleiner als der aktuelle Stand |
| `instandhaltung_wartungsplan` (neu) | `code`, `bezeichnung`, `beschreibung`, `taetigkeiten`, `intervall_wert`, `intervall_einheit`, `zaehler_id`, `intervall_zaehler`, `beginn`, `letzte_ausfuehrung`, `letzter_zaehlerstand`, `vorlauf_tage`, `vorlauf_zaehler`, `dauer_stunden`, `dauer_tage`, `automatisch_einplanen`, `verantwortlich_id`, `aktiv`, `erstellt_am`, `geaendert_am` + Objekt | unique `code`; Checks `ih_plan_objekt`, `ih_plan_intervall` (Zeitintervall > 0 oder Zähler mit Zählerintervall > 0), `ih_plan_dauer` (≥ 1 Tag) | `intervall_einheit`: `TAGE`, `WOCHEN`, `MONATE`; `taetigkeiten` eine Tätigkeit je Zeile; `dauer_stunden` leer = ganztägig |
| `instandhaltung_wartungsplanteil` (neu) | `plan_id`, `artikel_id`, `menge` | unique (`plan`, `artikel`); Check `menge > 0` | Ersatzteile, die in jeden Auftrag übernommen werden |
| `instandhaltung_stoermeldung` (neu) | `nummer`, `beschreibung`, `prioritaet`, `stillstand`, `status`, `gemeldet_von_id`, `gemeldet_am`, `ablehnungsgrund` + Objekt | unique `nummer` (Nummernkreis `STOERUNG`, `SM-JJJJ-nnnnn`); Index `status` | `prioritaet`: `1` niedrig … `4` Stillstand; `status`: `NEU`, `IN_ARBEIT`, `BEHOBEN`, `ABGELEHNT` |
| `instandhaltung_wartungsauftrag` (neu) | `nummer`, `art`, `titel`, `beschreibung`, `plan_id`, `stoermeldung_id`, `prioritaet`, `status`, `faellig_am`, `faellig_zaehlerstand`, `checkliste` (JSON), `geplant_von`, `geplant_bis`, `stunden_je_tag`, `ausfallzeit_id`, `zustaendig_id`, `begonnen_am`, `erledigt_am`, `erledigt_von_id`, `ausgefuehrt_von`, `arbeitszeit_stunden`, `zaehlerstand_erledigung`, `ergebnis`, `nachweis`, `nachweis_pruefsumme`, `stornogrund`, `erstellt_von_id`, `erstellt_am` + Objekt | unique `nummer` (Nummernkreis `WARTUNG`, `WA-JJJJ-nnnnn`); unique `ausfallzeit_id` (1:1); Checks `ih_auftrag_objekt`, `ih_auftrag_zeitfolge`; Index `status` | `art`: `PLAN`, `STOERUNG`, `SONSTIG`; `status`: `OFFEN`, `GEPLANT`, `IN_ARBEIT`, `ERLEDIGT`, `STORNIERT`; `nachweis_pruefsumme` = SHA-256 von `nachweis` |
| `instandhaltung_ersatzteilentnahme` (neu) | `auftrag_id`, `art`, `artikel_id`, `charge_id`, `lagerort_id`, `lagerplatz_id`, `menge`, `wert`, `bewegung_id`, `benutzer_id`, `zeitpunkt` | Check `menge > 0`; nur Anfügen (Trigger) | `art`: `ENTNAHME` (Lagerabgang), `RUECKGABE` (Zugang) |
| `instandhaltung_ihprotokoll` (neu) | `aktion`, `auftrag_id`, `plan_id`, `stoermeldung_id`, `bezug`, `text`, `benutzer_id`, `zeitpunkt` | nur Anfügen (Trigger) | `aktion`: `PLAN`, `AUFTRAG`, `GEPLANT`, `BEGONNEN`, `ENTNAHME`, `RUECKGABE`, `ERLEDIGT`, `STORNIERT`, `STOERUNG`, `ABGELEHNT`, `ZAEHLER`, `FAELLIG` |

Regeln:
- Fälligkeit (`instandhaltung.services`): zeitbasiert = (`letzte_ausfuehrung` bzw. `beginn`) + Intervall
  (Monatsende gekappt); zählerbasiert = `letzter_zaehlerstand` (ohne Ausführung 0) + `intervall_zaehler`; bei
  beiden gilt das frühere Ereignis. Ein Auftrag entsteht ab Fälligkeit − Vorlauf; je Plan höchstens ein offener
  Auftrag (Sperre `SELECT … FOR UPDATE OF` auf den Plan). Job `instandhaltung.faelligkeit` (Standard-Zeitplan, täglich).
- Einplanen: Mit Arbeitsplatz genau eine `produktion_ausfallzeit` (Grund `WARTUNG` bzw. `STOERUNG`, `stunden_je_tag`
  leer = ganztägig), beim Umplanen geändert, beim Storno gelöscht, bei früherer Erledigung gekürzt bzw. gelöscht.
- Ersatzteile über `lager.services` (Abgang/Zugang zum Durchschnittspreis, Beleg = Auftragsnummer); Rückgabe höchstens
  bis zur entnommenen Menge; Storno nur, wenn alles zurückgebucht ist.
- Erledigen: Ergebnis Pflicht, Datum nicht in der Zukunft; Nachweistext + SHA-256; Plan erhält `letzte_ausfuehrung`
  und ggf. `letzter_zaehlerstand` (Zählerstand bei Erledigung wird als Ablesung `ERLEDIGUNG` gespeichert).
- GoBD (PostgreSQL-Trigger, Migration `instandhaltung 0002_gobd_trigger`, alle in `erp_pruefen`):
  `ih_auftrag_gobd` (`ERLEDIGT`/`STORNIERT` weder änderbar noch löschbar, nur Leeren von Benutzer-/Ausfallzeit-
  Verweisen durch `SET_NULL` erlaubt; `ERLEDIGT` nur mit `erledigt_am`, Nachweis und passender SHA-256; löschen nur
  `OFFEN`); `ih_entnahme_unveraenderlich` (Anfügen nur an offenen Aufträgen, sonst unveränderbar);
  `ih_zaehlerstand_unveraenderlich` und `ih_protokoll_unveraenderlich`.

### Gefahrgut / Gefahrstoffe (P5 / Feature E4, `apps/gefahrgut`)

| Modell | Zweck / wichtige Felder |
|---|---|
| `UNNummer` | UN-Stammtabelle: `un_nummer` (4-stellig), `benennung`, `klasse`, `nebengefahren`, `verpackungsgruppe`, `tunnelcode`, `befoerderungskategorie` (0–4), `lq_grenze`/`lq_einheit`, `eq_code`, `umweltgefaehrdend`, `gefahrzettel`, `sondervorschriften`; eindeutig je UN-Nr./VG/Variante |
| `ArtikelGefahrgut` | 1:1 zum Artikel, gleiche Gefahrgutfelder plus `un_eintrag`, `technische_benennung`, `lq`/`eq`-Kennzeichen, `menge_je_einheit`, `brutto_kg_je_einheit`, `verpackung` |
| `Sicherheitsdatenblatt` | SDB-Version im DMS: `artikel`, `dokument`, `version`, `ausgabedatum`, `sprache`, `gueltig_bis`, `ueberpruefung_monate`, `sha256`; Trigger `gg_sdb_unveraenderlich` |
| `DienstleisterFreigabe` | Gefahrgut-Freigabe je Versanddienstleister (`gefahrgut_erlaubt`, `lq_erlaubt`, `eq_erlaubt`) |
| `Befoerderungspapier` | Nummer (Nummernkreis `BEFOERDERUNGSPAPIER`), `lieferung`, `status`, `inhalt` (JSON, Pflichtangaben ADR 5.4.1) + `inhalt_sha256`, `punkte`, `freistellung`, `dokument` (PDF) + `pdf_sha256`, Storno-Felder; Trigger `gg_papier_gobd` (nur Storno) |
| `GGProtokoll` | Unveränderbares Protokoll (Trigger `gg_protokoll_unveraenderlich`) |

### Preise (P5 / Feature E5, `apps/preise`)

| Modell | Zweck / wichtige Felder |
|---|---|
| `Kundengruppe`, `Artikelgruppe` | Gruppen der Preisfindung (`code`, `name`) |
| `KundengruppeZuordnung`, `ArtikelgruppeZuordnung` | 1:1 Kunde → Kundengruppe bzw. Artikel → Artikelgruppe |
| `Preisliste` | `code`, `partner` *oder* `kundengruppe` (beides leer = alle Kunden), `gueltig_ab`/`gueltig_bis`, `prioritaet` (kleiner gewinnt), `rabatt_erlaubt` (aus = Nettopreisliste), `aktiv` |
| `Preislistenposition` | Staffelpreis: `preisliste`, `artikel`, `ab_menge`, `preis`; eindeutig je Liste/Artikel/Staffel |
| `Rabattregel` | Matrixzelle: `partner`/`kundengruppe` × `artikel`/`artikelgruppe` (je leer = alle), `ab_menge`, `rabatt_prozent`, Gültigkeit, `aktiv` |
| `Preisprotokoll` | `aktion` (ANGELEGT/GEAENDERT/GELOESCHT), `objekt`, `objekt_id`, `bezug`, `alt`/`neu` (JSON), `benutzer`, `zeitpunkt`; Trigger `preise_protokoll_unveraenderlich` |

Zusätzlich: `vertrieb.AuftragPosition.preisherkunft` und `belege.BelegPosition.preisherkunft` (Text, nicht
editierbar, nicht Teil der Beleg-Prüfsumme).

### Prüfmittel & Qualitätsdokumentation (P5 / Feature E6, `apps/pruefmittel`)

| Modell | Zweck / wichtige Felder |
|---|---|
| `Pruefmittel` | Nummer (Nummernkreis `PRUEFMITTEL`, `PM-`), `bezeichnung`, `art` (Messmittel/Lehre/Prüfgerät/Messmaschine/Sonstig), `hersteller`, `typ`, `seriennummer`, `messbereich`, `standort`, `verantwortlich`, `intervall_monate` (≥ 1), `warn_tage`, `extern`, `status` (AKTIV/GESPERRT/AUSGEMUSTERT), `sperrgrund`, `letzte_kalibrierung`, `naechste_faelligkeit`; Ampel `ampel()` |
| `Kalibrierung` | Kalibriernachweis (Nummernkreis `KALIBRIERUNG`, `KAL-`): `pruefmittel`, `datum`, `ergebnis` (IO/IO_JUSTIERT/NIO), `durchgefuehrt_von`, `zertifikat_nr`, `normal`, `messwerte`, `naechste_faelligkeit`, `nachweis` + `nachweis_pruefsumme` (SHA-256); Trigger `pm_kalibrierung_unveraenderlich` (ab Erfassung unveränderbar) |
| `AchtDReport` | 8D-Report (Nummernkreis `ACHTD`, `8D-`): `titel`, `art` (KUNDE/LIEFERANT/INTERN), `status` (D2, D3, D4, D5, D7, D8, ABGESCHLOSSEN, STORNIERT), `abweichung` (→ `qualitaet.Abweichung`), `rueckgabe` (→ `rma.Rueckgabe`), `partner`, `artikel`, `referenz`, `teamleiter`, `zieltermin`, Texte `d1_team` … `d8_abschluss`, Abschluss-/Storno-Felder, Nachweis + Prüfsumme; Trigger `pm_achtd_gobd` |
| `Erstmusterbericht` | EMPB (Nummernkreis `EMPB`, `EMPB-`): `artikel`, `richtung` (LIEFERANT/KUNDE), `partner`, `anlass`, `zeichnung`/`zeichnung_index`, `muster_menge`, `los`, `abweichung`, `pruefer`, `pruef_datum`, `status` (OFFEN/ABGESCHLOSSEN/STORNIERT), `entscheidung` (FREIGEGEBEN/BEDINGT/ABGELEHNT), `begruendung`, Nachweis + Prüfsumme; Trigger `pm_empb_gobd` |
| `EmpbMerkmal` | Merkmal je Bericht: `position` (eindeutig je Bericht), `merkmal`, `art` (VARIABEL/ATTRIBUTIV), `sollwert`, `toleranz_unten`/`toleranz_oben`, `einheit`, `vorgabe`, `istwert`, `befund`, `pruefmittel`, `ergebnis` (OFFEN/IO/NIO); Trigger `pm_merkmal_gobd` (nur bei offenem Bericht änderbar) |
| `PMProtokoll` | QS-Protokoll: `aktion`, `pruefmittel`/`achtd`/`empb`, `bezug`, `text`, `benutzer`, `zeitpunkt`; Trigger `pm_protokoll_unveraenderlich` |

### Stücklistenrevisionen & Änderungswesen (P5 / Feature E7, `apps/aenderungswesen`)

| Modell | Zweck / wichtige Felder |
|---|---|
| `stammdaten.Stueckliste` / `stammdaten.Arbeitsplan` (erweitert, Migration `stammdaten 0009_revisionen`) | Revisionsfelder `status` (FREI/ENTWURF/FREIGEGEBEN/VERWORFEN), `gueltig_ab`, `gueltig_ab_charge`, `freigegeben_am`; Trigger `eco_stueckliste_gobd`/`eco_arbeitsplan_gobd` (freigegebene Revisionen unveränderbar), `eco_stklpos_gobd`/`eco_arbeitsgang_gobd` (Positionen/Arbeitsgänge nur in Entwürfen änderbar) |
| `produktion.Fertigungsauftrag` (erweitert, Migration `produktion 0003_fa_charge`) | `charge` – steuert die Revisionsauswahl nach Ab-Charge |
| `Aenderungsantrag` | ECO (Nummernkreis `AENDERUNGSANTRAG`, `ECO-`): `titel`, `artikel`, `grund`, `prioritaet`, `beschreibung`, `referenz`, `status` (ENTWURF/BEANTRAGT/FREIGEGEBEN/ABGELEHNT/ZURUECKGEZOGEN), `gueltig_ab`, `gueltig_ab_charge`, `entwuerfe_umstellen`, `stueckliste_alt`/`_neu`, `arbeitsplan_alt`/`_neu`, Beantragt-/Entschieden-Felder, `entscheidung_text`, `nachweis` + `nachweis_pruefsumme` (SHA-256); Trigger `eco_antrag_gobd` |
| `AenderungsProtokoll` | Änderungshistorie: `aktion`, `antrag`, `artikel`, `bezug`, `text`, `benutzer`, `zeitpunkt`; Trigger `eco_protokoll_unveraenderlich` |

### Kunden-/Lieferantenportal (P5 / Feature E8, `apps/portale`)

| Modell | Zweck / wichtige Felder |
|---|---|
| `PortalBenutzer` | Externer Portalzugang, **kein** Django-Benutzer: `email` (Anmeldename, eindeutig ohne Groß-/Kleinschreibung), `name`, `rolle` (KUNDE/KUNDE_BH = Kunde mit Buchhaltung/LIEFERANT), `partner` (→ `stammdaten.Geschaeftspartner`, Datensatzgrenze aller Portalabfragen), `passwort` (Django-Hash), `aktiv`, `gesperrt` + `gesperrt_grund`, `fehlversuche`, `gesperrt_bis` (automatische Sperre), `token_hash` (SHA-256 des Einmal-Links) + `token_art` (EINLADUNG/RESET) + `token_ablauf`, `sitzungs_version` (Erhöhung beendet alle Sitzungen), `passwort_geaendert_am`, `letzte_anmeldung`, `erstellt_von`/`erstellt_am`; Trigger `portal_benutzer_kein_loeschen` (nur deaktivieren) |
| `Lieferantenbestaetigung` | Rückmeldung eines Lieferanten zu einer Bestellung (Nummernkreis `LIEFERANTENBESTAETIGUNG`, `LB-`): `bestellung` (→ `einkauf.Bestellung`, wird nicht verändert), `portal_benutzer`, `art` (BESTAETIGT/TERMIN/ABGELEHNT), `liefertermin`, `auftragsnummer_lieferant`, `bemerkung`, `positionen` (JSON: Termin je Bestellposition), `status` (NEU/UEBERNOMMEN/VERWORFEN), `bearbeitet_von`/`bearbeitet_am`/`bearbeitung_text`, `erstellt_am`; Trigger `portal_lb_gobd` (Inhalt unveränderbar, nach Entscheidung eingefroren, nie löschbar) |
| `PortalProtokoll` | Zugriffsprotokoll (append-only): `zeitpunkt`, `aktion` (Anmeldung, Fehlversuch, Blockiert, Auto-Sperre, Abmeldung, Abgelaufen, Ansicht, Download, Verweigert, Bestätigung, Passwort, Reset angefordert, Verwaltungsaktionen, LB übernommen/verworfen), `portal_benutzer`, `partner`, `email`, `objekt`, `pfad`, `ip`, `user_agent`, `text`, `benutzer` (interner Bearbeiter); Trigger `portal_protokoll_unveraenderlich` (nur Leeren des Benutzerverweises beim Löschen interner Benutzer erlaubt) |

Die Portal-Sitzung nutzt das Django-Session-Backend mit eigenem Cookie (`ERP_PORTAL_COOKIE`, Pfad `/portal/`);
Belege, Aufträge, offene Posten und Bestellungen werden nur gelesen (archivierte Beleg-PDFs mit Prüfsummenkontrolle).

### Vertragsverwaltung mit Fristen (P5 / Feature E9, `apps/vertraege`)

| Modell | Zweck / wichtige Felder |
|---|---|
| `Vertragsart` | Stammdaten: `code`, `bezeichnung`, `typ` (Vorschlag), `beschreibung`, `aktiv`, `sortierung` (Grunddaten u. a. RAHMEN, WARTUNG, MIETE, LIZENZ, VERSICHERUNG) |
| `Vertrag` | Nummernkreis `VERTRAG` (`V-JJJJ-nnnn`): `titel`, `typ` (KUNDE/LIEFERANT/SONSTIG), `art`, `partner` (→ `stammdaten.Geschaeftspartner`) bzw. `partner_text`, `referenz`, `beschreibung`, `beginn`, `laufzeit_monate`, `ende`, `mindestlaufzeit_monate`, `kuendigungsfrist_wert` + `_einheit`, `kuendigung_ausrichtung`, `automatische_verlaengerung`, `verlaengerung_monate`, `wert`, `waehrung`, `zahlungsrhythmus`, `verantwortlich`, `vertraulich` + `gruppen` (→ `auth.Group`, berechtigte Gruppen), `erinnerung_tage`, `wiedervorlage`(+`_text`), `status` (ENTWURF/AKTIV/GEKUENDIGT/BEENDET/STORNIERT), Kündigungsfelder, `beendet_am`, `freigegeben_am`/`_von`, `nachweis` + `nachweis_pruefsumme` (SHA-256), `version`; Constraints `vt_ende_nach_beginn`, `vt_partner_noetig`; Trigger `vt_vertrag_gobd` (nicht löschbar, beendet/storniert unveränderbar, Freigabe-Nachweis festgeschrieben) |
| `VertragVersion` | Versionshistorie: `vertrag`, `version` (lückenlos), `anlass`, `aenderungen` (JSON), `inhalt` (kanonisches JSON des Vertragsstands inkl. Gruppen), `vorgaenger_pruefsumme`, `pruefsumme` = SHA-256(Vorgänger + Inhalt), `benutzer`, `zeitpunkt`; Trigger `vt_version_gobd` (Hashkette, unveränderbar) |
| `Vertragsfrist` | Termin: `vertrag`, `art` (KUENDIGUNG/VERLAENGERUNG/ENDE/MINDESTLAUFZEIT/WIEDERVORLAGE/SONSTIG), `datum`, `bezeichnung`, `erinnern_ab`, `automatisch` (aus Vertragsdaten berechnet), `erinnert_am` (einmalige Erinnerung), `erledigt` + `erledigt_am`/`_von`, `bemerkung` |
| `VertragDokument` | Verknüpfung `vertrag` ↔ `dms.Dokument` (versioniert mit SHA-256 im DMS), `bemerkung`, `verknuepft_von`/`_am` |
| `VertragProtokoll` | Änderungsprotokoll: `aktion`, `vertrag`, `bezug`, `text`, `benutzer`, `zeitpunkt`; Trigger `vt_protokoll_unveraenderlich` |

### Zwei-Faktor-Anmeldung & Passwortrichtlinie (P5 / Feature E10, `apps/core/models_sicherheit.py`)

| Modell | Zweck / wichtige Felder |
|---|---|
| `Sicherheitsrichtlinie` | Einzeldatensatz (pk=1): `passwort_min_laenge` (12), `passwort_zeichenklassen` (3), `passwort_historie` (5), `passwort_max_alter_tage` (0 = kein Ablauf), `sperre_fehlversuche` (5), `sperre_minuten` (15), `zwei_faktor_superuser`, `zwei_faktor_gruppen` (→ `auth.Group`, Pflichtprofile), `zwei_faktor_frist_tage` (14), `geaendert_am`/`_von`; Startwerte aus `.env` (Migration `core 0010`), zwischengespeichert im Cache |
| `Benutzersicherheit` | 1:1 zum Benutzer (`erp_sicherheit`): `passwort_geaendert_am`, `muss_passwort_aendern`, `fehlversuche`, `letzter_fehlversuch`, `gesperrt_bis`, `zwei_faktor_pflicht_seit` (Beginn der Übergangsfrist), `letzte_anmeldung_ip` |
| `PasswortHistorie` | `benutzer`, `passwort_hash` (Django-Hash, nie Klartext), `erstellt_am`; es bleiben die letzten N Einträge |
| `ZweiFaktorGeraet` | TOTP-Gerät: `benutzer`, `name`, `geheimnis` (Fernet-verschlüsselt, Präfix `zf1:`, Schlüssel per HKDF aus `ERP_2FA_SCHLUESSEL` bzw. `SECRET_KEY`), `erstellt_am`, `bestaetigt_am` (erst dann aktiv), `zuletzt_benutzt_am`, `letzter_zeitschritt` (Replay-Schutz) |
| `Wiederherstellungscode` | `benutzer`, `salz`, `code_hash` (SHA-256), `erstellt_am`, `benutzt_am` (einmalig) |
| `Sicherheitsprotokoll` | append-only: `zeitpunkt`, `ereignis` (ANMELDUNG, ABMELDUNG, FEHLVERSUCH, BLOCKIERT, SPERRE, ENTSPERRT, ZF_OK, ZF_FEHLER, ZF_EINGER, ZF_ENTF, ZF_RESET, CODE_BENUTZT, CODES_NEU, PW_GEAENDERT, PW_GESETZT, PW_ERZWUNGEN, PW_ABGELAUF, ZF_FRIST, API_ABGEL, TOKEN, RICHTLINIE), `benutzer` + `benutzername`, `ausgefuehrt_von` + `_name`, `anmeldeweg`, `ip`, `user_agent`, `text`, `vorgaenger_hash`, `hash` = SHA-256-Kette; Trigger `core_sicherheitsprotokoll_unveraenderlich` (nur das Leeren der Benutzerverweise beim Löschen eines Benutzers ist erlaubt) |
| `kalkulation_kostenstelle` (neu) | `nummer`, `bezeichnung`, `bereich`, `aktiv` | unique `nummer` | `bereich`: `VORKOSTENSTELLE`, `MATERIAL`, `FERTIGUNG`, `VERWALTUNG`, `VERTRIEB` |
| `kalkulation_kostenart` (neu) | `nummer`, `bezeichnung`, `art`, `konto_von`, `konto_bis`, `aktiv` | unique `nummer`; Check `kalkulation_kostenart_bereich_vollstaendig` (Kontenbereich leer oder vollständig) | `art`: `GEMEINKOSTEN`, `MATERIAL_EK` (Basis MGK), `LOHN_EK` (Basis FGK) |
| `kalkulation_verteilungsschluessel` (neu) | `kostenart_id`, `kostenstelle_id`, `anteil` | unique (`kostenart`, `kostenstelle`); Check `anteil > 0` | Gewichte, werden auf 100 % normiert |
| `kalkulation_leistungsbeziehung` (neu) | `von_id`, `an_id`, `menge`, `einheit` | unique (`von`, `an`); Check `von ≠ an`, `menge > 0` | innerbetriebliche Leistungen der Vorkostenstellen |
| `kalkulation_babperiode` (neu) | `jahr`, `monat`, `verfahren`, `status`, `bestandsveraenderung`, `basis_material`, `basis_lohn`, `ergebnis_json`, `pruefsumme`, `berechnet_am`, `erstellt_von_id`, `abgeschlossen_von_id`, `abgeschlossen_am` | unique (`jahr`, `monat`) | `verfahren`: `STUFENLEITER`, `GLEICHUNG`; `status`: `ENTWURF`, `ABGESCHLOSSEN` |
| `kalkulation_babkostenzeile` (neu) | `periode_id`, `kostenart_id`, `kostenstelle_id`, `betrag`, `text` | – | manuelle Primärkosten (Korrekturen, kalkulatorische Kosten) |
| `kalkulation_zuschlagssatz` (neu) | `art`, `satz`, `gueltig_ab`, `gueltig_bis`, `quelle_id`, `bemerkung`, `geaendert_von_id`, `geaendert_am` | unique (`art`, `gueltig_ab`); Check `gueltig_bis ≥ gueltig_ab` | `art`: `MGK`, `FGK`, `VWGK`, `VTGK` |
| `kalkulation_stundensatz` (neu) | `arbeitsplatz_id`, `maschinensatz`, `lohnsatz`, `gueltig_ab`, `gueltig_bis`, `bemerkung` | unique (`arbeitsplatz`, `gueltig_ab`); Check `gueltig_bis ≥ gueltig_ab` | €/h |
| `kalkulation_kalkulation` (neu) | `nummer`, `art`, `status`, `artikel_id`, `fertigungsauftrag_id`, `kunde_id`, `bezeichnung`, `menge`, `stichtag`, `sek_fertigung`, `sek_vertrieb`, `gewinn_prozent`, `skonto_prozent`, `rabatt_prozent`, `ergebnis_json`, `pruefsumme`, `selbstkosten`, `angebotspreis`, `festgeschrieben_von_id`, `festgeschrieben_am` | unique `nummer` (Nummernkreis `KALK`); Index (`status`, `art`) | `art`: `ARTIKEL`, `FA`, `ANGEBOT`; `status`: `ENTWURF`, `FESTGESCHRIEBEN` |

Regeln:
- Primärkosten (`kalkulation.services.primaerkosten`): Fibu-Salden der Konten im Kontenbereich je Kostenart für den
  Monat, verteilt nach Verteilungsschlüssel, plus manuelle Kostenzeilen.
- Umlage: Stufenleiterverfahren (Vorkostenstellen in fester Reihenfolge, keine Rückflüsse) oder Gleichungsverfahren
  (lineares Gleichungssystem mit gegenseitigen Leistungen, exakte Verrechnungspreise); umgelegte Vorkostenstellen
  sind danach entlastet (`0.00`).
- Sätze: Zuschlagssätze aus dem BAB (MGK auf Materialeinzelkosten, FGK auf Fertigungslöhne, VwGK/VtGK auf
  Herstellkosten des Umsatzes) mit Gültigkeitszeitraum; ein neuer Satz beendet den vorherigen am Vortag.
  Verwendete Sätze (festgeschriebene Kalkulation im Zeitraum) sind nicht mehr änderbar.
- GoBD (PostgreSQL-Trigger, Migration `kalkulation 0002_gobd_trigger`, alle in `erp_pruefen`):
  `kalkulation_bab_gobd` (abgeschlossene Periode weder UPDATE noch DELETE; beim Abschluss Ergebnis und
  SHA-256-Prüfsumme Pflicht), `kalkulation_babzeile_gobd` (keine Änderung von Kostenzeilen abgeschlossener
  Perioden), `kalkulation_kalkulation_gobd` (festgeschriebene Kalkulation unveränderbar, Prüfsumme Pflicht).
  Kalkulationen speichern ihr Ergebnis als Momentaufnahme – spätere Satzänderungen wirken nicht zurück.

### Kennzahlenbibliothek (P6 / Feature A1, `apps/kennzahlen`)

**Keine neuen Tabellen, keine Migrationen.** Kennzahlen sind Code-Registrierungen (`@kennzahl` in
`apps/kennzahlen/produktion.py`, Registry `apps/kennzahlen/registry.py`) nach dem Muster der Berichts-Registry. Die
Bibliothek liest ausschließlich, und zwar per Datenbank-Aggregat:

| Kennzahl | Gelesene Tabellen / Felder |
|---|---|
| `auftragsfortschritt` | `produktion_fertigungsauftrag` (`menge`, `gut_menge`, `status`, `freigegeben_am`, `artikel_id`), `produktion_faarbeitsgang` (`arbeitsplatz_id`, Filter), `produktion_fertigmeldung` (`zeitpunkt`) als Datenstand |
| `ausschussquote` | `produktion_rueckmeldung` (`zeitpunkt`, `gut_menge`, `ausschuss_menge`) → `produktion_faarbeitsgang` (`arbeitsplatz_id`) → `produktion_fertigungsauftrag` (`artikel_id`) |
| `termintreue` | `produktion_fertigungsauftrag` (`status = ABGESCHLOSSEN`, `abgeschlossen_am`, `termin`, `artikel_id`), Arbeitsplatz über `produktion_faarbeitsgang` |
| `durchlaufzeit` | `produktion_fertigungsauftrag` (`status = ABGESCHLOSSEN`, `abgeschlossen_am`, `freigegeben_am`, `artikel_id`), Arbeitsplatz über `produktion_faarbeitsgang` |

Regeln:
- Personenbezogene Felder (`produktion_rueckmeldung.mitarbeiter_id`, Stempelungen) werden nie gelesen.
- Rechte-Modul `kennzahlen` (Zeile in `core_modul`, angelegt vom Modulabgleich bei `migrate`).
- Optionaler Ergebnis-Cache nur im Django-Cache (`apps.core.cache.kennzahl`, Schlüssel mit Versionszähler
  `erp:kz:kennzahlen:version`), keine Datenbankablage; Invalidierung per `post_save`/`post_delete` der App
  `produktion`.

### Produktions-Dashboards (P6 / Feature A2, `apps/hallenmonitor`)

Migration `hallenmonitor/0001_initial`. Details und Entwickleranleitung in [Dashboards.md](Dashboards.md).

| Tabelle | Inhalt |
|---|---|
| `hallenmonitor_produktionslinie` | `code` (eindeutig), `bezeichnung`, `beschreibung`, `pruefmittel_standort` (Textfilter auf `pruefmittel_pruefmittel.standort`), `aktiv` |
| `hallenmonitor_produktionslinie_arbeitsplaetze` | M2M Linie ↔ `stammdaten_arbeitsplatz` (ein Arbeitsplatz darf in mehreren Linien sein) |
| `hallenmonitor_monitor` | `code` (Slug, eindeutig, Teil der Anzeige-URL), `bezeichnung`, `linie_id` (PROTECT), `entwurf` (JSON), `konfiguration` (JSON, zuletzt freigegeben), `version`, `freigegeben_am/_von`, `entwurf_geaendert_am/_von`, `aktiv` |
| `hallenmonitor_monitorversion` | `monitor_id` (CASCADE), `version`, `konfiguration` (JSON), `freigegeben_am/_von`, `kommentar`; eindeutig (`monitor`, `version`) per `hallenmonitor_version_eindeutig`; im ORM unveränderlich (nur Anlage) |
| `hallenmonitor_vorlage` | `bezeichnung`, `linie_id` (leer = für alle Linien), `konfiguration` (JSON), `erstellt_am/_von` |
| `hallenmonitor_arbeitsanweisung` | `titel`, `text`, `linie_id` / `arbeitsplatz_id` / `artikel_id` (mindestens eins: Check `hallenmonitor_anweisung_bezug`), `dokument_id` (DMS, SET_NULL), `gueltig_ab`, `gueltig_bis` (Check `hallenmonitor_anweisung_zeit`: bis ≥ ab), `wichtig`, `aktiv` |

Die Konfiguration (JSON) enthält Widgets mit Code, Breite, Parametern und Schwellen sowie Intervall und
Filter; sie wird beim Speichern gegen die Widget-Registry normalisiert (`apps/hallenmonitor/konfiguration.py`).

Gelesene fremde Tabellen (nur lesend): `produktion_fertigungsauftrag`, `produktion_faarbeitsgang`,
`produktion_famaterial`, `lager_bestand`, `pruefmittel_pruefmittel`, `instandhaltung_stoermeldung`,
`instandhaltung_wartungsauftrag`, `produktion_ausfallzeit`; Kennzahlen ausschließlich über die
Kennzahlenbibliothek (A1). Personenbezogene Felder (Mitarbeiter, Rückmeldende, Stempelungen) werden nie gelesen
oder ausgegeben. Rechte-Modul `hallenmonitor` (Zeile in `core_modul` per Modulabgleich bei `migrate`).

### Schichtübergabebuch (P6 / Feature A3, `apps/schichtbuch`)

Migrationen `schichtbuch/0001_initial` (Tabellen), `0002_gobd_trigger` (Trigger), `0003_grunddaten`
(Nummernkreise, Standardschichten). Details und Entwickleranleitung in [Schichtbuch.md](Schichtbuch.md).

| Tabelle | Inhalt |
|---|---|
| `schichtbuch_schicht` | `code` (eindeutig), `bezeichnung`, `beginn`, `ende` (Ende < Beginn = Folgetag; Check `schichtbuch_schicht_dauer`: beginn ≠ ende), `reihenfolge` (bestimmt die Folgeschicht), `aktiv` |
| `schichtbuch_linienzuordnung` | `benutzer_id` ↔ `linie_id` (`hallenmonitor_produktionslinie`, beide CASCADE); eindeutig per `schichtbuch_zuordnung_eindeutig`; Grundlage der Sichtbarkeit |
| `schichtbuch_eintrag` | `nummer` (SB-JJJJ-xxxxx, eindeutig, leer bis zur ersten Freigabe), `status` (OFFEN/IN_ARBEIT/ERLEDIGT, Index `schichtbuch_eintrag_status`), `verantwortlich_id`, `erledigt_am`, `aktuelle_version_id` (gültige freigegebene Version), `angelegt_am/_von`, `freigegeben_am` |
| `schichtbuch_eintragversion` | `eintrag_id`, `version`, `vorgaenger_id` (Korrektur → Vorgängerversion), `status` (ENTWURF/FREIGEGEBEN), `kategorie` (STOERUNG/MATERIAL/QUALITAET/AUFGABE/INFO), `titel`, `text`, `datum` (Schichtdatum), `schicht_id`, `linie_id`, `arbeitsplatz_id`, `fertigungsauftrag_id`, `wartungsauftrag_id`, `stoermeldung_id` (alle PROTECT, optional), `lesebestaetigung`, `korrekturgrund`, `erstellt_am/_von`, `freigegeben_am/_von`, `pruefsumme` (SHA-256); eindeutig (`eintrag`, `version`); höchstens ein Entwurf je Eintrag (`schichtbuch_ein_entwurf`) |
| `schichtbuch_verlauf` | `eintrag_id`, `zeitpunkt`, `benutzer_id`, `art` (FREIGEGEBEN/KORRIGIERT/STATUS/ZUSTAENDIG/KOMMENTAR/GELESEN), `version`, `alt`, `neu`, `text`; nur Anlage |
| `schichtbuch_lesebestaetigung` | `version_id`, `benutzer_id`, `zeitpunkt`; eindeutig je Version und Benutzer; nur Anlage |
| `schichtbuch_uebergabe` | `nummer` (SU-JJJJ-xxxxx), `datum`, `schicht_id`, `linie_id` (leer = linienübergreifend), `folgeschicht_id`, `folgedatum`, `bemerkung`, `status` (ENTWURF/ABGESCHLOSSEN), `seit`, `inhalt` (kanonisches JSON), `pruefsumme` (SHA-256 über `inhalt`), `erstellt_am/_von`, `abgeschlossen_am/_von`; eindeutig (`datum`, `schicht`, `linie`) mit `nulls_distinct=False` |
| `schichtbuch_uebergabepunkt` | `uebergabe_id`, `eintrag_id`, `version_id`, `art` (OFFEN/ERLEDIGT), `neu`, `status` und `verantwortlich` (Name) zum Zeitpunkt der Übergabe |
| `schichtbuch_uebergabebestaetigung` | `uebergabe_id`, `benutzer_id`, `zeitpunkt` (Übernahme durch die Folgeschicht); eindeutig je Übergabe und Benutzer; nur Anlage |

PostgreSQL-Trigger (geprüft von `erp_pruefen`): `schichtbuch_version_gobd` (freigegebene Versionen unveränderlich,
Prüfsumme bei Freigabe), `schichtbuch_eintrag_gobd` (kein Löschen nach Freigabe, Nummer fest),
`schichtbuch_verlauf_unveraenderlich`, `schichtbuch_lesebestaetigung_unveraenderlich`,
`schichtbuch_uebernahme_unveraenderlich`, `schichtbuch_uebergabe_gobd` (abgeschlossene Übergaben unveränderlich,
Prüfsumme bei Abschluss), `schichtbuch_punkt_gobd` (Punkte abgeschlossener Übergaben fest).

Nummernkreise in `core_nummernkreis`: `SCHICHTBUCH` (Präfix SB-, jahresbezogen) und `SCHICHTUEBERGABE` (SU-,
jahresbezogen); Vergabe ausschließlich über `apps.core.nummernkreise`. Rechte-Modul `schichtbuch` (Zeile in
`core_modul` per Modulabgleich bei `migrate`). Es werden keine personenbezogenen Auswertungen gespeichert oder
berechnet.

### Produktions-Engpassradar (P6 / Feature A4, `apps/engpassradar`)

**Keine eigenen Tabellen, keine Migrationen.** Das Radar liest ausschließlich (keine INSERT/UPDATE/DELETE, per Test
geprüft); Details und Prüfregeln in [Engpassradar.md](Engpassradar.md).

Gelesene Tabellen: `produktion_fertigungsauftrag` (Status, Start-/Endtermin, `plan_start`, `plan_ende`,
`terminiert_am`, `erstellt_von_id`/`freigegeben_von_id` nur für den Filter „Nur meine Aufträge“),
`produktion_famaterial`, `produktion_faarbeitsgang`, `produktion_belegung`, `produktion_ausfallzeit`,
`produktion_betriebskalender`, `stammdaten_arbeitsplatz`, `stammdaten_schichtmodell`, `stammdaten_arbeitsgang`
(Linienfilter für Entwürfe), `hallenmonitor_produktionslinie` mit Zuordnung zu Arbeitsplätzen, `lager_bestand`
(nur Bestandsart FREI), `einkauf_bestellung`/`einkauf_bestellposition` (Typ Bestellung, offene Status),
`vertrieb_auftrag`/`vertrieb_auftragposition` (Verknüpfung `fertigungsauftrag_id`, Liefertermin, `zustaendig_id`
nur für den Filter), `aenderungswesen_aenderungsantrag` (offene Status), `instandhaltung_stoermeldung` (Neu/In
Arbeit, ohne Melder). Ergebnis-Cache im ERP-Kennzahlen-Cache (`erp:kz:engpassradar:…`, 120 s), nicht in der
Datenbank. Rechte-Modul `engpassradar` (Zeile in `core_modul` per Modulabgleich bei `migrate`). Es werden keine
personenbezogenen Auswertungen gespeichert oder berechnet.

### Materialbereitstellung (P6 / Feature A5, `apps/materialbereitstellung`)

Migrationen `0001_initial` (Tabellen), `0002_gobd_trigger` (Trigger), `0003_grunddaten` (Nummernkreis). Details,
Mengenformeln und Standardwerte in [Materialbereitstellung.md](Materialbereitstellung.md).

| Tabelle | Felder |
|---|---|
| `materialbereitstellung_bereitstellort` | `code` (eindeutig), `bezeichnung`, `lagerort_id` → `lager_lagerort`, `lagerplatz_id` → `lager_lagerplatz` (optional), `arbeitsplatz_id` → `stammdaten_arbeitsplatz`, `linie_id` → `hallenmonitor_produktionslinie`, `standard`, `aktiv` |
| `materialbereitstellung_bereitstellliste` | `nummer` (eindeutig, Nummernkreis `BEREITSTELLUNG`), `fertigungsauftrag_id` → `produktion_fertigungsauftrag`, `bereitstellort_id`, `ziel_lagerort_id`, `ziel_lagerplatz_id`, `bedarfstermin`, `status` (OFFEN/KOMMISSIONIERUNG/BEREITGESTELLT/QUITTIERT/STORNIERT), `bemerkung`, `erstellt_am/_von`, `bereitgestellt_am/_von`, `quittiert_am/_von`, `quittung_bemerkung`, `mit_abweichung`, `storniert_am/_von`, `storno_grund`, `inhalt`, `pruefsumme` (SHA-256) |
| `materialbereitstellung_bereitstellposition` | `liste_id`, `position` (eindeutig je Liste), `fa_material_id` → `produktion_famaterial`, `artikel_id` → `stammdaten_artikel`, `bedarf_menge`, `quittiert_menge` |
| `materialbereitstellung_bereitstellbuchung` | `position_id`, `art` (BEREITSTELLUNG/RUECKLAGERUNG/VERBRAUCH), `menge`, `charge_id` → `lager_charge`, `von_lagerort_id`/`von_lagerplatz_id`, `nach_lagerort_id`/`nach_lagerplatz_id`, `lagerbewegung_id` → `lager_lagerbewegung` (1:1), `materialentnahme_id` → `produktion_materialentnahme` (1:1, nur Verbrauch), `gescannt`, `zeitpunkt`, `benutzer_id` |

Bereitgestellte, verbrauchte und an der Linie liegende Mengen werden nicht gespeichert, sondern aus
`…_bereitstellbuchung` berechnet. Jede Buchung verweist auf genau eine Lagerbewegung (Umbuchung bzw. Abgang der
Materialentnahme); Bestände ändert das Modul nur über `lager.buchen` bzw. `produktion.material_entnehmen`.
Trigger (nur PostgreSQL, Pflicht-Trigger in `erp_pruefen`): `mb_liste_gobd`, `mb_position_gobd`,
`mb_buchung_unveraenderlich`. Nummernkreis `BEREITSTELLUNG` (Präfix `BS-`, jahresbezogen). Rechte-Modul
`materialbereitstellung` (Zeile in `core_modul` per Modulabgleich bei `migrate`). Keine personenbezogenen
Auswertungen.

### KI-Anbieteranbindung (P6 / Feature B1, `apps/ki`)

Details und Sicherheitsregeln in [KI.md](KI.md).

```mermaid
erDiagram
    KiAnbieter ||--o{ KiProtokoll : "protokolliert (PROTECT)"
    User ||--o{ KiProtokoll : "löst aus (PROTECT, optional)"
    KiAnbieter {
        string name UK
        string art "OLLAMA | OPENAI | AZURE_OPENAI"
        bool aktiv "freigegeben"
        bool standard "höchstens einer (Constraint)"
        string basis_url
        string modell "bzw. Azure-Deployment"
        string api_version
        string organisation
        text api_schluessel "Fernet, Präfix enc1:"
        string schluessel_env "Vorrang vor api_schluessel"
        string verarbeitungsort "LOKAL | EU | DRITTLAND"
        json datenkategorien "Codes aus apps/ki/kategorien.py"
        bool avv_geprueft
        int timeout
        int max_tokens
        decimal temperatur
        datetime letzter_test_am
        bool letzter_test_ok
        datetime freigegeben_am
        string freigegeben_von
    }
    KiProtokoll {
        datetime zeitpunkt
        string anbieter_name
        string art
        string modell
        string benutzer_name
        string zweck
        json kategorien
        string status "OK | ABGELEHNT | FEHLER"
        string meldung
        int dauer_ms
        int zeichen_gesendet
        int zeichen_empfangen
        int tokens_eingabe
        int tokens_ausgabe
        string anfrage_sha256 "nie der Inhalt"
    }
```

Tabellen `ki_kianbieter` und `ki_kiprotokoll` (Migrationen `ki.0001_initial`, `ki.0002_protokoll_trigger`).
Trigger `ki_protokoll_unveraenderlich`: Protokolleinträge können weder geändert noch gelöscht werden (Pflicht-Trigger
in `erp_pruefen`); das ORM verhindert zusätzlich `save()` auf vorhandenen Einträgen. Anbieter- und Namensfelder
werden im Protokoll kopiert, damit es lesbar bleibt; Anbieter mit Protokolleinträgen sind nur deaktivierbar
(`PROTECT`). Das Protokoll ist vom Audit-Log ausgenommen (eigenes Protokoll); Änderungen an `KiAnbieter` stehen im
Audit-Log mit maskiertem API-Schlüssel (`***`). Kein Nummernkreis. Inhalte von Anfragen und Antworten werden nicht
gespeichert. Rechte-Modul `ki` (Zeile in `core_modul` per Modulabgleich bei `migrate`).

### Lesender KI-Assistent (P6 / Feature B2, `apps/assistent`)

Details in [KI.md](KI.md), Abschnitt „KI-Assistent (B2)“. Der Assistent liest ausschließlich über das ORM aus
vorhandenen Tabellen (Hilfeartikel aus `hilfe/*.md`, `stammdaten_artikel`, `lager_bestand`,
`produktion_fertigungsauftrag`, `vertrieb_auftrag`/`vertrieb_auftragposition`, `einkauf_bestellung`,
`rma_rueckgabe`, `kalkulation_kalkulation`, Engpassradar- und Kennzahlenauswertung) und schreibt nur sein eigenes
Anfrageprotokoll (und über B1 `ki_kiprotokoll`).

```mermaid
erDiagram
    User ||--o{ AssistentAnfrage : "fragt (PROTECT)"
    KiProtokoll ||--o| AssistentAnfrage : "Übermittlung (PROTECT, optional)"
    AssistentAnfrage {
        datetime zeitpunkt
        string benutzer_name "Kopie"
        string status "BEANTWORTET | OHNE_KI | KEINE_QUELLEN | LIMIT | ABGELEHNT | FEHLER"
        string frage_sha256 "Prüfsumme der Frage"
        int frage_zeichen
        text frage "nur bei ERP_ASSISTENT_FRAGEN_SPEICHERN=1"
        json quellen "art, modul, kennung – keine Inhalte"
        json module
        json kategorien "an die KI übermittelte Datenkategorien"
        bool ki_genutzt
        bool unsicher
        string anbieter_name
        string meldung
        int dauer_ms
    }
```

Tabelle `assistent_assistentanfrage` (Migrationen `assistent.0001_initial`, `assistent.0002_anfrage_trigger`).
Trigger `assistent_anfrage_unveraenderlich`: Einträge können weder geändert noch gelöscht werden (Pflicht-Trigger in
`erp_pruefen`); das ORM verhindert zusätzlich `save()` auf vorhandenen Einträgen und `delete()`. Vom Audit-Log
ausgenommen (eigenes Protokoll). Kein Nummernkreis. Der Fragetext wird standardmäßig nicht gespeichert, Antworttexte
und Quellinhalte nie. Rechte-Modul `assistent` (Zeile in `core_modul` per Modulabgleich bei `migrate`).

### MCP-Schnittstelle (P6 / Feature B3, `apps/mcp`)

Details in [MCP.md](MCP.md). Die Werkzeuge lesen ausschließlich über das ORM aus vorhandenen Tabellen (dieselben
Quellen wie der KI-Assistent: Hilfeartikel, `stammdaten_artikel`, `lager_bestand`, `produktion_fertigungsauftrag`,
`vertrieb_auftrag`/`vertrieb_auftragposition`, `einkauf_bestellung`, Engpassradar- und Kennzahlenauswertung) und
schreiben nur das eigene Protokoll sowie Zeitpunkt/IP der letzten Nutzung am Zugang.

```mermaid
erDiagram
    User ||--o{ McpZugang : "Benutzer des Zugangs (PROTECT)"
    McpZugang ||--o{ McpProtokoll : "protokolle (PROTECT, optional)"
    User ||--o{ McpProtokoll : "Benutzer (PROTECT, optional)"
    McpZugang {
        string name "eindeutig"
        string token_praefix "erste 16 Zeichen, Anzeige"
        string token_sha256 "eindeutig – Klartext nie gespeichert"
        json werkzeuge "freigegebene Funktionen"
        json datenkategorien "freigegebene Datenbereiche (Hilfe, Artikel, Produktion, Lager, Belege)"
        bool datenschutz_geprueft "Pflicht für Belege"
        string erlaubte_netze "IP-Adressen/Netze, optional"
        date gueltig_bis
        bool aktiv "false = pausiert"
        datetime token_erneuert_am
        datetime widerrufen_am "gesetzt = endgültig"
        string widerrufen_von
        string widerruf_grund
        datetime letzte_nutzung_am
        string letzte_ip
    }
    McpProtokoll {
        datetime zeitpunkt
        string ereignis "ANMELDUNG | WERKZEUGLISTE | AUFRUF | VERWEIGERT | UNGUELTIG | LIMIT | AUTH_FEHLER | HERKUNFT | FEHLER | ANGELEGT | GEAENDERT | TOKEN_NEU | PAUSIERT | REAKTIVIERT | WIDERRUFEN"
        bool erfolgreich
        string zugang_name "Kopie"
        string benutzer_name "Kopie"
        string ausgefuehrt_von "Verwaltungsaktionen"
        string methode
        string werkzeug
        string argumente_sha256
        json kennungen "gelieferte Datensätze – keine Inhalte"
        json kategorien "gelieferte Datenbereiche"
        string ip
        string client
        string meldung
        int dauer_ms
    }
```

Tabellen `mcp_mcpzugang`, `mcp_mcpprotokoll` (Migrationen `mcp.0001_initial`, `mcp.0002_trigger`). Trigger
`mcp_protokoll_unveraenderlich`: Protokolleinträge können weder geändert noch gelöscht werden; Trigger
`mcp_zugang_widerruf_endgueltig`: Zugänge können nie gelöscht und nach dem Widerruf nicht mehr geändert werden (beide
Pflicht-Trigger in `erp_pruefen`, danach 101). Das ORM verhindert zusätzlich `save()` auf vorhandenen
Protokolleinträgen und `delete()` beider Modelle. Das Protokoll ist vom Audit-Log ausgenommen, `token_sha256` im
Audit-Log maskiert. Kein Nummernkreis. Rechte-Modul `mcp` (Zeile in `core_modul` per Modulabgleich bei `migrate`).

### KI-Entwürfe & freigabepflichtige Aktionen (P6 / Feature B4, `apps/ki_aktionen`)

Details in [KI_Aktionen.md](KI_Aktionen.md). Migrationen `ki_aktionen.0001_initial` (Tabellen),
`ki_aktionen.0002_trigger` (Trigger) und `ki_aktionen.0003_grunddaten` (Nummernkreis). Fachdaten entstehen
ausschließlich nach ausdrücklicher Freigabe über die bestehenden Fachservices: `schichtbuch.services.entwurf_anlegen`
(Schichtbuch-Eintrag als Entwurf) bzw. `aenderungswesen.services.antrag_anlegen` (Änderungsantrag im Entwurf, Feld
`referenz` = „KI-Vorschlag KV-…“). E-Mail-Entwürfe schreiben nichts außerhalb der eigenen Tabellen.

```mermaid
erDiagram
    User ||--o{ KiVorschlag : "erstellt_von / entschieden_von (PROTECT)"
    KiProtokoll |o--o{ KiVorschlag : "ki_protokoll – B1-Übermittlungsprotokoll (PROTECT)"
    KiVorschlag |o--o{ KiAktionsProtokoll : "protokoll (PROTECT)"
    User |o--o{ KiAktionsProtokoll : "benutzer (PROTECT)"
    KiVorschlag {
        string nummer "KV-JJJJ-NNNNN, eindeutig"
        string art "EMAIL_ENTWURF | SCHICHT_ZUSAMMENFASSUNG | SCHICHTBUCH_EINTRAG | AENDERUNGSANTRAG"
        string status "ENTWURF | ZUR_FREIGABE | FREIGEGEBEN | AUSGEFUEHRT | ABGELEHNT | VERWORFEN"
        string titel
        json eingabe "vom Menschen gewählte Bezüge (IDs + Anzeigetexte), unveränderlich"
        text eingabe_text "Stichpunkte / eingefügter Text, unveränderlich"
        json vorschlag "Feldwerte laut Allowlist"
        string inhalt_sha256 "Pflicht ab Einreichung"
        bool ki_genutzt
        string anbieter_name
        json hinweise "verworfene Felder, ungültige Werte, KI-Fehler"
        datetime erstellt_am
        datetime geaendert_am
        datetime eingereicht_am
        datetime entschieden_am "Pflicht bei FREIGEGEBEN | AUSGEFUEHRT | ABGELEHNT"
        string kommentar
        datetime ausgefuehrt_am
        string ergebnis_text
        string ergebnis_url "Verweis auf den angelegten Entwurf"
    }
    KiAktionsProtokoll {
        datetime zeitpunkt
        string vorschlag_nummer "Kopie"
        string art
        string aktion "ERZEUGT | BEARBEITET | EINGEREICHT | WORKFLOW | FREIGEGEBEN | AUSGEFUEHRT | FEHLGESCHLAGEN | ABGELEHNT | VERWORFEN | ABGEWIESEN"
        string benutzer_name "Kopie"
        string inhalt_sha256
        string text
        string vorgaenger_sha256 "Hash-Kette"
        string eintrag_sha256
    }
```

Tabellen `ki_aktionen_kivorschlag` (Unique `nummer`), `ki_aktionen_kiaktionsprotokoll`. PostgreSQL-Trigger
(Pflicht-Trigger in `erp_pruefen`, danach 124): `kia_unveraenderlich` – Protokoll nur fortschreibbar;
`kia_vorschlag_schutz` – kein Löschen, nur erlaubte Statusübergänge, Nummer/Art/Ersteller/Eingabe/KI-Metadaten
unveränderlich, Inhalt ab Einreichung eingefroren, abgeschlossene Vorschläge unveränderlich, Prüfsumme bzw.
Entscheider je Status Pflicht. Das ORM verhindert zusätzlich `delete()` beider Modelle und `save()` auf vorhandenen
Protokolleinträgen. Das Aktionsprotokoll ist vom Audit-Log ausgenommen (eigene Hash-Kette, geprüft von
`erp_pruefen`). Nummernkreis `KIVORSCHLAG` (Präfix `KV-`, jahresbezogen, 5 Stellen). Rechte-Modul `ki_aktionen`
(Zeile in `core_modul` per Modulabgleich bei `migrate`). Optionaler Freigabe-Workflow über `workflows` (Prozess
`ki_aktionen.vorschlag`, Instanz verweist generisch auf den Vorschlag).

### Personalstammdaten und Vertragsverläufe (P6 / Feature C1, `apps/personal`)

Personalakte 1:1 zum Mitarbeiterstamm (`stammdaten_mitarbeiter`, Personalnummer bleibt dort). Der Vertrag ist eine
Folge **historisierter Vertragsstände**: Jeder Stand gilt ab `gueltig_ab` bis zum Tag vor dem nächsten wirksamen
Stand („gültig bis“ wird abgeleitet, nie gespeichert). Wirksam = freigegeben und nicht durch eine freigegebene
Korrektur ersetzt. Über `freigegeben_am` lässt sich zusätzlich der **Wissensstand** zu einem Zeitpunkt rekonstruieren
(Korrekturen, die danach freigegeben wurden, bleiben unberücksichtigt).

```mermaid
erDiagram
    Mitarbeiter ||--o| Personalakte : "1:1 (PROTECT)"
    Personalakte ||--o{ Vertragsstand : "Verlauf (PROTECT)"
    Personalakte ||--o{ Personalunterlage : "Unterlagen (PROTECT)"
    Personalakte ||--o{ Personalprotokoll : "Änderungen (PROTECT)"
    Vertragsstand o|--o{ Vertragsstand : "korrektur_von"
    Vertragsstand }o--o| Arbeitszeitmodell : ""
    Vertragsstand }o--o| Team : ""
    Vertragsstand }o--o| Kostenstelle : "kalkulation"
    Vertragsstand }o--o| Lohngruppe : ""
    Arbeitszeitmodell }o--o| Schichtmodell : "stammdaten"
    Personalakte {
        date geburtsdatum
        string strasse_plz_ort_land
        string telefon_email "privat"
        string notfallkontakt
    }
    Vertragsstand {
        string nummer "PV-JJJJ-nnnnn, erst bei Freigabe"
        string status "ENTWURF | FREIGEGEBEN"
        date gueltig_ab
        string art "EINTRITT | AENDERUNG | ENTGELT | VERSETZUNG | VERLAENGERUNG | AUSTRITT | KORREKTUR"
        string quelle "ARBEITSVERTRAG | AENDERUNGSVERTRAG | TARIF | BETRIEBSVEREINBARUNG | GESETZ | ..."
        string quelle_text "Beleg/Referenz"
        string beschaeftigungsart
        date eintritt
        date austritt
        date befristet_bis
        date probezeit_bis
        decimal wochenstunden
        string taetigkeit
        string entgeltart "STUNDENLOHN | MONATSGEHALT"
        decimal stundenlohn
        decimal monatsgehalt
        string mindestlohn_begruendung
        datetime freigegeben_am
        string pruefsumme "SHA-256"
    }
    Personalunterlage {
        string nummer "PU-JJJJ-nnnnn"
        string kategorie
        string titel
        file datei "MEDIA_ROOT/personal"
        string sha256
        date frist
        bool frist_erledigt
        date aufbewahren_bis "leer = unbefristet"
        bool fuer_mitarbeiter
    }
    Personalprotokoll {
        datetime zeitpunkt
        string aktion
        json vorher
        json nachher
        string grund
        string benutzername
        string vorgaenger_pruefsumme
        string pruefsumme
    }
```

Tabellen `personal_team`, `personal_arbeitszeitmodell`, `personal_lohngruppe`, `personal_personalakte`,
`personal_vertragsstand`, `personal_personalunterlage`, `personal_personalprotokoll` (Migrationen
`personal.0001_initial`, `personal.0002_gobd_trigger`, `personal.0003_grunddaten`). Trigger (Pflicht-Trigger in
`erp_pruefen`):

- `personal_vertragsstand_gobd`: freigegebene Stände weder änderbar noch löschbar; bei Freigabe müssen Nummer und
  SHA-256 über alle fachlichen Felder passen (gleiche Berechnung wie `services.pruefsumme_stand`).
- `personal_protokoll_unveraenderlich`: Anfügetabelle (zusätzlich ORM-Sperre für `save()`/`delete()`), Hash-Kette
  `vorgaenger_pruefsumme` → `pruefsumme`, serialisiert per `pg_advisory_xact_lock`.
- `personal_unterlage_gobd`: Datei-/Kopffelder unveränderlich, `aufbewahren_bis` nicht in die Vergangenheit, Löschen
  erst nach Ablauf von `aufbewahren_bis`.

Nummernkreise `PERSONALVORGANG` (PV-) und `PERSONALUNTERLAGE` (PU-) über `apps/core/nummernkreise.py`. Die Freigabe
gleicht den heute gültigen Stand in `stammdaten_mitarbeiter` ab (`lohngruppe` = Code der Lohngruppe, `stundenlohn`
nur bei Entgeltart Stundenlohn, `aktiv` nach Beschäftigungszeitraum). Personalakte, Vertragsstand, Unterlage und
Protokoll sind vom Audit-Log ausgenommen (eigenes Protokoll). Rechte-Module `personal`, `personal_entgelt`,
`personal_unterlagen` (Zeilen in `core_modul` per Modulabgleich bei `migrate`).

### Qualifikationsmatrix und Unterweisungen (P6 / Feature C2, `apps/qualifikationen`)

Katalog (`Qualifikation`) mit Standard-Gültigkeit und Vorlauf, **Anforderungen je Arbeitsplatz**
(`stammdaten_arbeitsplatz`) und **Nachweise je Person** (`stammdaten_mitarbeiter`) mit Gültigkeitszeitraum. Der Status
einer Person für eine Qualifikation an einem Stichtag wird aus den wirksamen Nachweisen abgeleitet, nie gespeichert:
*gültig*, *läuft ab* (Ablauf innerhalb `vorlauf_tage`), *abgelaufen*, *fehlt*. Wirksam = freigegeben, Art
`ERTEILUNG` oder `KORREKTUR` und nicht durch eine freigegebene Korrektur ersetzt; ein freigegebener `WIDERRUF`
kürzt die Gültigkeit des betroffenen Nachweises auf den Tag vor `gueltig_ab` des Widerrufs. Bei mehreren gleichzeitig
gültigen Nachweisen zählt der am längsten gültige (Verlängerung = neuer Nachweis).

```mermaid
erDiagram
    Arbeitsplatz ||--o{ Anforderung : "qualifikationsanforderungen (CASCADE)"
    Qualifikation ||--o{ Anforderung : "PROTECT"
    Qualifikation ||--o{ Nachweis : "PROTECT"
    Qualifikation ||--o{ Schulung : "PROTECT"
    Mitarbeiter ||--o{ Nachweis : "qualifikationsnachweise (PROTECT)"
    Mitarbeiter ||--o{ Teilnahme : "schulungsteilnahmen (PROTECT)"
    Schulung ||--o{ Teilnahme : "teilnahmen"
    Teilnahme |o--o| Nachweis : "erzeugter Nachweis"
    Schulung |o--o{ Nachweis : "Quelle Schulung"
    Nachweis o|--o{ Nachweis : "korrektur_von"
    Mitarbeiter |o--o{ Qualifikationsprotokoll : ""
    Qualifikation {
        string code UK
        string bezeichnung
        string art "QUALIFIKATION | UNTERWEISUNG | BERECHTIGUNG"
        int gueltigkeit_monate "leer = unbefristet"
        int vorlauf_tage "Standard 60"
        bool aktiv
    }
    Anforderung {
        bool pflicht
        int mindestanzahl "für die Abdeckungsampel"
        string bemerkung
    }
    Nachweis {
        string nummer "QN-JJJJ-nnnnn, erst bei Freigabe"
        string status "ENTWURF | FREIGEGEBEN"
        string art "ERTEILUNG | KORREKTUR | WIDERRUF"
        string quelle "SCHULUNG | EXTERN | ZEUGNIS | UEBERNAHME | KORREKTUR | SONSTIGE"
        string quelle_text "Beleg/Aussteller bzw. Grund"
        date erworben_am
        date gueltig_ab
        date gueltig_bis "leer = unbefristet"
        file datei "MEDIA_ROOT/qualifikationen"
        string sha256
        datetime freigegeben_am
        string pruefsumme "SHA-256"
    }
    Schulung {
        string nummer "SCH-JJJJ-nnnnn"
        string titel
        date termin
        decimal dauer_stunden
        string ort_referent_inhalt
        string status "GEPLANT | DURCHGEFUEHRT | ABGESAGT"
        datetime abgeschlossen_am
    }
    Teilnahme {
        string ergebnis "ANGEMELDET | ERFOLGREICH | NICHT_BESTANDEN | NICHT_ERSCHIENEN"
    }
    Qualifikationsprotokoll {
        datetime zeitpunkt
        string aktion
        string objekt
        json daten
        string grund
        string benutzername
        string vorgaenger_pruefsumme
        string pruefsumme
    }
```

Tabellen `qualifikationen_qualifikation`, `qualifikationen_anforderung` (eindeutig je Arbeitsplatz und
Qualifikation), `qualifikationen_schulung`, `qualifikationen_teilnahme` (eindeutig je Schulung und Mitarbeiter),
`qualifikationen_nachweis` (Check-Constraints: `gueltig_bis` ≥ `gueltig_ab`; freigegeben nur mit Nummer und
Prüfsumme), `qualifikationen_qualifikationsprotokoll` (Migrationen `qualifikationen.0001_initial`,
`qualifikationen.0002_gobd_trigger`, `qualifikationen.0003_grunddaten`). Trigger (Pflicht-Trigger in `erp_pruefen`):

- `qualifikationen_nachweis_gobd`: freigegebene Nachweise weder änderbar noch löschbar; bei Freigabe müssen Nummer
  und SHA-256 über alle fachlichen Felder passen (gleiche Berechnung wie `services.pruefsumme_nachweis`).
- `qualifikationen_schulung_gobd`: durchgeführte oder abgesagte Schulungen weder änderbar noch löschbar.
- `qualifikationen_teilnahme_gobd`: Teilnehmerliste nach Abschluss/Absage unveränderlich (kein Einfügen, Ändern,
  Löschen).
- `qualifikationen_protokoll_unveraenderlich`: Anfügetabelle (zusätzlich ORM-Sperre für `save()`/`delete()`),
  Hash-Kette `vorgaenger_pruefsumme` → `pruefsumme`, serialisiert per `pg_advisory_xact_lock`.

Nummernkreise `QUALINACHWEIS` (QN-) und `SCHULUNG` (SCH-) über `apps/core/nummernkreise.py`. Der Abschluss einer
Schulung erzeugt für erfolgreiche Teilnahmen je einen freigegebenen Nachweis (Quelle `SCHULUNG`, gültig ab Termin,
`gueltig_bis` aus `gueltigkeit_monate`). Nachweis, Schulung, Teilnahme und Protokoll sind vom Audit-Log ausgenommen
(eigenes Protokoll); Katalog und Anforderungen nicht. Der Hallenmonitor (Widget `qualifikationsabdeckung`) und das
BDE-Terminal lesen nur über `services.abdeckung` (anonyme Zahlen) bzw. `services.hinweise_fuer` (eigene Person).
Rechte-Modul `qualifikationen` (Zeile in `core_modul` per Modulabgleich bei `migrate`).


## Schicht- und Personalplanung (`apps/schichtplanung`, P6 / Feature C3)

```mermaid
erDiagram
    Produktionslinie ||--o{ Bedarf : "Mindestbesetzung"
    Schicht ||--o{ Bedarf : ""
    Arbeitsplatz |o--o{ Bedarf : "optional"
    Schichtmodell ||--o{ Modellzuordnung : ""
    Mitarbeiter ||--o{ Modellzuordnung : ""
    Produktionslinie ||--o{ Modellzuordnung : ""
    Produktionslinie ||--o{ Plan : ""
    Plan |o--o| Plan : "vorgaenger (Version)"
    Plan ||--o{ Einsatz : ""
    Schicht ||--o{ Einsatz : ""
    Mitarbeiter ||--o{ Einsatz : ""
    Einsatz ||--o{ Tausch : ""
    Mitarbeiter ||--o{ Abwesenheit : ""
    Plan |o--o{ Schichtplanprotokoll : ""
    Bedarf {
        smallint mindestbesetzung
        bool mo_bis_so "Wochentage"
        bool an_feiertagen
        bool aktiv
    }
    Schichtmodell {
        string code "eindeutig, z. B. WS2"
        string bezeichnung
        string folge "Schichtcodes, '-' = frei"
        bool aktiv
    }
    Modellzuordnung {
        date gueltig_ab "Tag 1 der Folge"
        date gueltig_bis "leer = offen"
    }
    Plan {
        string nummer "SP-JJJJ-nnnnn"
        smallint version
        date von
        date bis "höchstens 62 Tage"
        string status "ENTWURF | GEPRUEFT | FREIGEGEBEN | ERSETZT"
        int warnungen
        datetime geprueft_am
        datetime freigegeben_am
        datetime ersetzt_am
        string pruefsumme "SHA-256"
    }
    Einsatz {
        date datum "Beginntag der Schicht"
        string bemerkung
    }
    Abwesenheit {
        string art "URLAUB | KRANK | SCHULUNG | AUSGLEICH | SONSTIGE"
        date von
        date bis
        string grund "nur mit Recht schichtplanung_abwesenheit"
        string status "BEANTRAGT | GENEHMIGT | ABGELEHNT | STORNIERT"
    }
    Tausch {
        string status "BEANTRAGT | GENEHMIGT | ABGELEHNT | ZURUECKGEZOGEN"
        string begruendung
        json warnungen "bei der Entscheidung"
    }
    Schichtplanprotokoll {
        datetime zeitpunkt
        string aktion
        string objekt
        json daten
        string grund
        string benutzername
        string vorgaenger_pruefsumme
        string pruefsumme
    }
```

Tabellen `schichtplanung_bedarf`, `schichtplanung_schichtmodell`, `schichtplanung_modellzuordnung`
(Check: `gueltig_bis` ≥ `gueltig_ab`), `schichtplanung_plan` (Checks: `bis` ≥ `von`; freigegeben/ersetzt nur mit
Prüfsumme), `schichtplanung_einsatz` (eindeutig je Plan, Datum und Mitarbeiter; Index Mitarbeiter/Datum),
`schichtplanung_abwesenheit` (Check: `bis` ≥ `von`), `schichtplanung_tausch` (höchstens ein genehmigter Tausch je
Einsatz; Abgeber ≠ Übernehmer), `schichtplanung_schichtplanprotokoll` (Migrationen `schichtplanung.0001_initial`,
`schichtplanung.0002_gobd_trigger`, `schichtplanung.0003_grunddaten`). Fremdschlüssel auf `schichtbuch.Schicht`,
`hallenmonitor.Produktionslinie`, `stammdaten.Mitarbeiter` und `stammdaten.Arbeitsplatz`. Trigger (Pflicht-Trigger
in `erp_pruefen`):

- `schichtplanung_plan_gobd`: freigegebene Pläne weder änderbar noch löschbar – einzige Ausnahme ist der Übergang
  `FREIGEGEBEN → ERSETZT`, bei dem sich nur `status` und `ersetzt_am` ändern dürfen; ersetzte Pläne sind ganz
  gesperrt. Bei Freigabe müssen Nummer, Freigabezeitpunkt und Prüfsumme (64 Zeichen) gesetzt sein.
- `schichtplanung_einsatz_gobd`: Einsätze freigegebener oder ersetzter Pläne weder einfügbar, änderbar noch löschbar.
- `schichtplanung_protokoll_unveraenderlich`: Anfügetabelle (zusätzlich ORM-Sperre), Hash-Kette
  `vorgaenger_pruefsumme` → `pruefsumme`, serialisiert per `pg_advisory_xact_lock` (Schlüssel 470842).

Die Plan-Prüfsumme (`services.pruefsumme_plan`) umfasst Kopf (Nummer, Version, Vorgänger, Linie, Zeitraum,
Bemerkung, Ersteller, Freigebender) und alle Einsätze; `erp_pruefen` vergleicht sie für alle freigegebenen und
ersetzten Pläne. Ein genehmigter Tausch ändert den Plan nicht; die wirksame Besetzung (Raster, Mein Dienstplan,
Soll/Ist, ArbZG-Prüfung) ergibt sich aus Einsatz plus genehmigtem Tausch. Nummernkreis `SCHICHTPLAN` (SP-) über
`apps/core/nummernkreise.py`. Plan, Einsatz, Abwesenheit, Tausch und Protokoll sind vom Audit-Log ausgenommen (eigenes
Protokoll; Abwesenheiten dort ohne Art und Grund); Bedarf, Modelle und Zuordnungen nicht. Rechte-Module
`schichtplanung` und `schichtplanung_abwesenheit` (letzteres über die tabellenlose App
`apps.schichtplanung_abwesenheit`, Zeilen in `core_modul` per Modulabgleich bei `migrate`).

## Lohnvorbereitung und externe Übergabe (`apps/lohnvorbereitung`, P6 / Feature C4)

```mermaid
erDiagram
    Lohnperiode |o--o| Lohnperiode : "vorgaenger (Korrekturversion)"
    Lohnperiode ||--o{ Lohnposition : ""
    Lohnperiode ||--o{ Personenergebnis : ""
    Lohnperiode ||--o{ Uebergabe : ""
    Exportprofil ||--o{ Uebergabe : ""
    Lohnart ||--o{ Lohnposition : ""
    Lohnart ||--o{ Erfassung : "nur Kategorie PRAEMIE"
    Mitarbeiter ||--o{ Lohnposition : ""
    Mitarbeiter ||--o{ Personenergebnis : ""
    Mitarbeiter ||--o{ Erfassung : ""
    Lohnperiode |o..o{ Lohnprotokoll : "ohne DB-Fremdschlüssel"

    Mindestlohnsatz {
        date gueltig_ab "eindeutig"
        decimal betrag "EUR je Zeitstunde"
        string quelle "Rechtsgrundlage"
        string status "ENTWURF/FREIGEGEBEN"
        string pruefsumme "SHA-256 bei Freigabe"
    }
    Lohnart {
        string code "eindeutig"
        string kategorie "STUNDEN/GEHALT/AKKORD/NACHT/SONNTAG/FEIERTAG/Fehlzeiten/PRAEMIE"
        string einheit "STD/TAGE/EUR"
        decimal zuschlag_prozent
        bool anrechenbar "NACHT nie (Check)"
        string export_schluessel "Lohnartennummer im Zielsystem"
        datetime regel_freigegeben_am
    }
    Exportprofil {
        string format "CSV/LODAS"
        string trennzeichen
        string kodierung
        string beraternummer
        string mandantennummer
        string bs_stunden_tage_betrag
    }
    Erfassung {
        date monat
        decimal menge
        decimal betrag
        string bemerkung "Begründung/Beleg"
    }
    Lohnperiode {
        string nummer "LP-, Nummernkreis LOHNPERIODE"
        date monat
        int version
        string status "OFFEN/ERMITTELT/GEPRUEFT/FREIGEGEBEN/ERSETZT"
        string pruefsumme "SHA-256 bei Freigabe"
    }
    Lohnposition {
        string lohnart_schluessel "Momentaufnahme"
        string kategorie
        bool anrechenbar "Momentaufnahme"
        decimal menge
        decimal satz
        decimal betrag
        string quelle "ZEIT/VERTRAG/AKKORD/ABW/MANUELL"
    }
    Personenergebnis {
        decimal stunden
        decimal entgelt_anrechenbar
        decimal mindestlohn_soll
        decimal differenz
        string status "OK/HINWEIS/VERSTOSS/AUSGENOMMEN"
        json tage "Stunden und Mindestlohnsatz je Tag"
        string vermerk "Klärungsvermerk"
    }
    Uebergabe {
        string nummer "LU-, Nummernkreis LOHNUEBERGABE"
        file datei "MEDIA_ROOT/lohnvorbereitung/uebergaben"
        string sha256
        json profil_daten "Profil bei der Übergabe"
        int zeilen
    }
    Lohnprotokoll {
        string aktion
        json daten "ohne Entgeltbeträge je Person"
        string vorgaenger_pruefsumme
        string pruefsumme "Hash-Kette"
    }
```

Tabellen `lohnvorbereitung_mindestlohnsatz` (eindeutig je „gültig ab"; Check: freigegeben nur mit Prüfsumme),
`lohnvorbereitung_lohnart` (Checks: Nachtzuschlag nie anrechenbar; je Kategorie außer Prämie höchstens eine aktive
Lohnart), `lohnvorbereitung_exportprofil`, `lohnvorbereitung_erfassung`, `lohnvorbereitung_lohnperiode` (eindeutig je
Monat und Version; Check: freigegeben/ersetzt nur mit Prüfsumme; `vorgaenger` 1:1), `lohnvorbereitung_lohnposition`
(Index Periode/Mitarbeiter), `lohnvorbereitung_personenergebnis` (eindeutig je Periode und Mitarbeiter),
`lohnvorbereitung_uebergabe`, `lohnvorbereitung_lohnprotokoll` (Migrationen `lohnvorbereitung.0001_initial`,
`lohnvorbereitung.0002_gobd_trigger`, `lohnvorbereitung.0003_grunddaten`). Fremdschlüssel auf `stammdaten.Mitarbeiter`
und den Benutzer (jeweils PROTECT); gelesen werden außerdem `personal.Personalakte`/`Vertragsstand` (C1),
`produktion.Anwesenheit` und die Akkordauswertung, die Betriebsvereinbarung der Zeiterfassung und
`schichtplanung.Abwesenheit` (C3, nur genehmigte) – ohne Fremdschlüssel, die Positionen sind eine Momentaufnahme.

PostgreSQL-Trigger (Pflicht-Trigger in `erp_pruefen`, insgesamt 99):

- `lohnvorbereitung_mindestlohn_gobd`: freigegebene Regelstände weder änderbar noch löschbar; Freigabe nur mit
  Zeitpunkt und Prüfsumme.
- `lohnvorbereitung_lohnperiode_gobd`: freigegebene Perioden nicht löschbar und nur im Übergang *Freigegeben → Ersetzt*
  (sonst unverändert) änderbar; ersetzte Perioden vollständig gesperrt; Freigabe nur mit Nummer, Zeitpunkt, Prüfsumme.
- `lohnvorbereitung_lohnposition_gobd`, `lohnvorbereitung_personenergebnis_gobd`: Positionen und Ergebnisse
  freigegebener oder ersetzter Perioden weder einfügbar, änderbar noch löschbar.
- `lohnvorbereitung_uebergabe_unveraenderlich`: Übergaben nur für freigegebene Perioden und mit SHA-256 einfügbar,
  danach weder änderbar noch löschbar (zusätzlich ORM-Sperre).
- `lohnvorbereitung_protokoll_unveraenderlich`: Anfügetabelle (zusätzlich ORM-Sperre), Hash-Kette über
  `vorgaenger_pruefsumme` (serialisiert per `pg_advisory_xact_lock`).

Die Perioden-Prüfsumme (SHA-256) umfasst Nummer, Monat, Version, Vorgänger, ermittelnde/prüfende/freigebende Person,
alle Positionen und alle Prüfergebnisse inklusive Klärungsvermerk; `erp_pruefen` vergleicht sie für alle freigegebenen
und ersetzten Perioden, ebenso die Prüfsummen freigegebener Regelstände und die SHA-256 der archivierten Exportdateien
(Datei vorhanden und unverändert). Lohnpositionen speichern Lohnartennummer, Bezeichnung, Kategorie, Einheit und
Anrechenbarkeit als Momentaufnahme – spätere Änderungen an Lohnarten wirken nicht zurück. Nummernkreise `LOHNPERIODE`
(LP-) und `LOHNUEBERGABE` (LU-) über `apps/core/nummernkreise.py`. Alle neun Modelle sind vom Audit-Log ausgenommen
(eigenes Protokoll ohne Entgeltbeträge einzelner Personen). Rechte-Modul `lohnvorbereitung` (nicht in *Nur Lesen*).

## Ausschuss- und Nacharbeitsanalyse (`apps/ausschuss`, P6 / Feature D1)

Migrationen `ausschuss.0001_initial` (Tabellen), `ausschuss.0002_trigger` (Trigger), `ausschuss.0003_fehlerkatalog`
(15 Standard-Fehlerarten). Rechenregeln und Standardwerte in [Ausschussanalyse.md](Ausschussanalyse.md).

```mermaid
erDiagram
    Rueckmeldung ||--o| Befund : "befund (1:1, PROTECT)"
    Fehlerart ||--o{ Befund : "PROTECT"
    AchtDReport |o--o{ Befund : "ausschussbefunde (PROTECT, optional)"
    Abweichung |o--o{ Befund : "ausschussbefunde (PROTECT, optional)"
    Befund ||--o{ Befundprotokoll : "protokoll (PROTECT)"
    Fehlerart {
        string code UK
        string bezeichnung
        string grund "Rueckmeldung.Grund: MATERIAL | MASS | BEARBEITUNG | EINRICHTEN | BESCHAEDIGUNG | SONSTIGES"
        text beschreibung
        int reihenfolge
        bool aktiv
    }
    Befund {
        text ursache "Pflicht vor Abschluss"
        text massnahme "Pflicht vor Abschluss"
        string status "OFFEN | ABGESCHLOSSEN"
        datetime erstellt_am
        datetime geaendert_am
        datetime abgeschlossen_am
    }
    Befundprotokoll {
        datetime zeitpunkt
        string aktion "ANGELEGT | GEAENDERT | ABGESCHLOSSEN | WIEDEREROEFFNET | ACHTD"
        json aenderungen "Feld: [vorher, nachher]"
        string text
    }
```

`ausschuss_fehlerart` (`code` eindeutig), `ausschuss_befund` (`rueckmeldung_id` → `produktion_rueckmeldung`
eindeutig, `fehlerart_id`, `achtd_id` → `pruefmittel_achtdreport`, `abweichung_id` → `qualitaet_abweichung`,
`erstellt_von_id`/`abgeschlossen_von_id` → Benutzer; Index `ausschuss_befund_status`),
`ausschuss_befundprotokoll` (`befund_id`, `benutzer_id`). **Der Befund enthält keine Mengen:** Gut-, Ausschuss- und
Nacharbeitsmenge, Ausschussgrund, Zeitpunkt, Arbeitsgang (→ Auftrag → Artikel) und Arbeitsplatz (→ Produktionslinien
`hallenmonitor_produktionslinie_arbeitsplaetze`) werden für jede Auswertung aus `produktion_rueckmeldung` gelesen.
`produktion_rueckmeldung.mitarbeiter_id` wird nicht gelesen – keine personenbezogenen Auswertungen.

PostgreSQL-Trigger (Pflicht-Trigger in `erp_pruefen`, insgesamt 107):

- `ausschuss_befund_schutz`: Befunde nicht löschbar, `rueckmeldung_id` unveränderlich; abgeschlossene Befunde
  unveränderlich, erlaubt ist nur der Statuswechsel zurück auf *OFFEN* ohne Inhaltsänderung.
- `ausschuss_protokoll_unveraenderlich`: Befundprotokoll nur fortschreibbar (zusätzlich ORM-Sperre).
- `ausschuss_fehlerart_schutz`: `code` und `grund` unveränderlich, sobald Befunde auf die Fehlerart verweisen.

Das Befundprotokoll ist vom Audit-Log ausgenommen (eigenes Protokoll). Kein Nummernkreis (8D-Reports aus Befunden
nutzen `ACHTD` über `apps/core/nummernkreise.py`). Rechte-Modul `ausschuss` (Zeile in `core_modul` per Modulabgleich
bei `migrate`).

## Werkzeug- und Vorrichtungsverwaltung (`apps/werkzeuge`, P6 / Feature D2)

Migrationen `werkzeuge.0001_initial` (Tabellen), `werkzeuge.0002_trigger` (Trigger), `werkzeuge.0003_grunddaten`
(Nummernkreis `WERKZEUG`) sowie `instandhaltung.0004_werkzeug_als_objekt`. Fachregeln und Standardwerte in
[Werkzeugverwaltung.md](Werkzeugverwaltung.md).

```mermaid
erDiagram
    Werkzeug ||--o{ Reservierung : "reservierungen (PROTECT)"
    Werkzeug ||--o{ Werkzeugprotokoll : "protokoll (PROTECT)"
    Reservierung |o--o{ Werkzeugprotokoll : "protokoll (PROTECT, optional)"
    Werkzeug |o--o| Reservierung : "ort_reservierung (ausgegeben für)"
    Fertigungsauftrag |o--o{ Reservierung : "werkzeugreservierungen (PROTECT, optional)"
    Werkzeug |o--o{ Zaehler : "ih_zaehler (Instandhaltung)"
    Werkzeug |o--o{ Wartungsplan : "ih_wartungsplan (Instandhaltung)"
    Werkzeug |o--o{ Wartungsauftrag : "ih_wartungsauftrag (Instandhaltung)"
    Werkzeug |o--o{ Stoermeldung : "ih_stoermeldung (Instandhaltung)"
    Werkzeug {
        string nummer UK "Nummernkreis WERKZEUG (WZ-nnnnn) oder eigene Nummer; unveränderlich"
        string bezeichnung
        string art "WERKZEUG | VORRICHTUNG | FORM | SONSTIG"
        decimal standmenge "optional, Lebensdauer in Zählereinheiten"
        string zustand "GUT | VERSCHLEISS | DEFEKT | REPARATUR"
        string status "AKTIV | GESPERRT | AUSGEMUSTERT"
        string ort "LAGER | ARBEITSPLATZ | EXTERN"
        string ort_extern
        datetime ort_seit
    }
    Reservierung {
        date von
        date bis "inklusiv"
        string zweck "Pflicht ohne Auftrag"
        string status "RESERVIERT | AUSGEGEBEN | ERLEDIGT | STORNIERT"
        datetime ausgegeben_am
        datetime erledigt_am
        string stornogrund
    }
    Werkzeugprotokoll {
        datetime zeitpunkt
        string aktion "ANGELEGT | GEAENDERT | RESERVIERT | RES_GEAEND | RES_STORNO | AUSGABE | UMSETZUNG | EXTERN | RUECKGABE | ZUSTAND | GESPERRT | ENTSPERRT | AUSGEMUSTERT | NUTZUNG | STOERUNG"
        string ort_vorher
        string ort_nachher
        string zustand_vorher
        string zustand_nachher
        decimal menge "Nutzung"
        string text
    }
```

`werkzeuge_werkzeug` (`nummer` eindeutig; `artikel_id`/`erzeugnis_id` → `stammdaten_artikel`, `eigentuemer_id` →
`stammdaten_geschaeftspartner`, `anlage_id` → `anlagen_anlage`, Stammplatz `lagerort_id`/`lagerplatz_id` → Lager,
Einsatzort `ort_arbeitsplatz_id` → `stammdaten_arbeitsplatz`, `ort_reservierung_id`; alle `PROTECT`),
`werkzeuge_reservierung` (`werkzeug_id`, `auftrag_id` → `produktion_fertigungsauftrag`, `arbeitsgang_id` →
`produktion_faarbeitsgang`, `arbeitsplatz_id`, `erstellt_von_id`), `werkzeuge_werkzeugprotokoll` (`werkzeug_id`,
`reservierung_id`, `benutzer_id`). **Keine Fristen, Intervalle oder Zählerstände im Werkzeug:** Prüffristen, Ampel
und Standzeit werden zur Laufzeit aus `instandhaltung_wartungsplan`, `instandhaltung_zaehler`,
`instandhaltung_wartungsauftrag` und `instandhaltung_stoermeldung` (Spalte `werkzeug_id`) berechnet. Keine
Lagerbewegungen, keine Finanzbuchungen.

PostgreSQL-Trigger (Pflicht-Trigger in `erp_pruefen`, insgesamt 110):

- `wz_werkzeug_schutz`: Werkzeuge nicht löschbar, `nummer` unveränderlich, ausgemusterte Werkzeuge unveränderlich.
- `wz_reservierung_schutz`: Reservierungen nicht löschbar, Werkzeug und Erstellung fest, erledigte/stornierte
  Reservierungen unveränderlich, keine Überschneidung aktiver Reservierungen (RESERVIERT/AUSGEGEBEN) desselben
  Werkzeugs.
- `wz_protokoll_unveraenderlich`: Werkzeugprotokoll nur fortschreibbar.

Das Werkzeugprotokoll ist vom Audit-Log ausgenommen (eigenes Protokoll). Nummernkreis `WERKZEUG` über
`apps/core/nummernkreise.py`. Rechte-Modul `werkzeuge` (Zeile in `core_modul` per Modulabgleich bei `migrate`).

## Benachrichtigungszentrale (`apps/benachrichtigungen`, P6 / Feature D3)

Migrationen `benachrichtigungen.0001_initial` (Tabellen) und `benachrichtigungen.0002_trigger` (Trigger). Quellen,
Abgleich und Standardwerte in [Benachrichtigungen.md](Benachrichtigungen.md).

```mermaid
erDiagram
    User ||--o{ Benachrichtigung : "benachrichtigungen (CASCADE)"
    User ||--o| Einstellung : "benachrichtigung_einstellung (CASCADE)"
    User |o--o{ Protokoll : "benutzer / empfaenger (SET_NULL)"
    Benachrichtigung {
        string quelle "Code der Quelle, z. B. wartung"
        string kategorie "fehlteile | freigaben | wartung | qualifikationen | fristen | schichtbuch"
        string schluessel "eindeutig je Empfänger, z. B. wartung:42; unveränderlich"
        string stufe "danger | warning | info"
        string titel
        string text
        string url "lokaler Pfad im Quellmodul"
        string zustaendig_text
        bool mir_zugewiesen
        date faellig_am
        datetime erstmals_am "unveränderlich"
        datetime aktualisiert_am
        datetime gelesen_am
        datetime erledigt_am
        string erledigung "AUTOMATISCH | KEIN_RECHT | MANUELL"
    }
    Einstellung {
        json quellen_aus "abbestellte Quellen"
        bool nur_zugewiesen
        bool mail
        datetime abgeglichen_am
    }
    Protokoll {
        datetime zeitpunkt
        string aktion "ABGLEICH | GELESEN | AUSGEBLENDET | WIEDER | EINSTELLUNG | MAIL"
        int neu
        int aktualisiert
        int erledigt
        string text
    }
```

`benachrichtigungen_benachrichtigung` (`empfaenger_id` → `auth_user`, Unique `(empfaenger_id, schluessel)`, Indizes
`(empfaenger_id, erledigt_am, gelesen_am)` und `schluessel`), `benachrichtigungen_einstellung` (`benutzer_id` 1:1),
`benachrichtigungen_protokoll` (`benutzer_id`, `empfaenger_id` – NULL bei Gesamtläufen). **Keine Fachdaten:** Inhalt,
Stufe und Zuständigkeit werden beim Abgleich aus den Quellmodulen (Workflows, Produktion, Materialbereitstellung,
Lager, Instandhaltung, Werkzeuge, Prüfmittel, Qualifikationen, Verträge, Schichtbuch) abgeleitet; keine
Fremdschlüssel auf deren Tabellen, nur der Vorgangsschlüssel.

PostgreSQL-Trigger (Pflicht-Trigger in `erp_pruefen`, insgesamt 112):

- `bn_benachrichtigung_schutz`: `empfaenger_id`, `schluessel` und `erstmals_am` unveränderlich (Löschen nur mit dem
  Benutzerkonto).
- `bn_protokoll_unveraenderlich`: Protokoll nur fortschreibbar.

Alle drei Tabellen sind vom Audit-Log ausgenommen (eigenes Protokoll, keine Auswertung je Person). Kein
Nummernkreis. Rechte-Modul `benachrichtigungen` (Zeile in `core_modul` per Modulabgleich bei `migrate`).

## Audit- und Datenqualitäts-Cockpit (`apps/datenqualitaet`, P6 / Feature D4)

Migrationen `datenqualitaet.0001_initial` (Tabellen) und `datenqualitaet.0002_trigger` (Trigger). Prüfregeln,
Abgleich und Standardwerte in [Datenqualitaet.md](Datenqualitaet.md).

```mermaid
erDiagram
    Befund ||--o{ Protokoll : "protokoll (PROTECT)"
    User |o--o{ Befund : "zustaendig (SET_NULL)"
    User |o--o{ Lauf : "benutzer (SET_NULL)"
    User |o--o{ Protokoll : "benutzer (SET_NULL)"
    Befund {
        string regel "Code der Prüfregel; unveränderlich"
        string schluessel "eindeutig, z. B. artikel_ohne_ek:42; unveränderlich"
        string bereich "STAMMDATEN | EINSTELLUNGEN | INTEGRITAET"
        string quellmodul "Rechte-Modul der betroffenen Stelle"
        string stufe "danger | warning | info"
        string titel
        string ursache "Pflicht: Mangel, Folge, Abhilfe"
        string url "lokaler Pfad der betroffenen Stelle"
        string objekt_text
        string status "OFFEN | IN_BEARBEITUNG | AKZEPTIERT | BEHOBEN"
        text notiz
        datetime erstmals_am "unveränderlich"
        datetime zuletzt_am
        datetime behoben_am
        datetime geaendert_am
    }
    Lauf {
        datetime zeitpunkt
        int regeln
        int neu
        int wieder
        int behoben
        int offen
        json fehler "Regelfehler"
        int dauer_ms
    }
    Protokoll {
        datetime zeitpunkt
        string aktion "NEU | WIEDER | BEHOBEN | STATUS | ZUWEISUNG | NOTIZ"
        string vorher
        string nachher
        string text
    }
```

`datenqualitaet_befund` (Unique `schluessel`, Indizes `dq_befund_status` (status, bereich), `dq_befund_zustaendig`
(zustaendig_id, status), `dq_befund_regel`), `datenqualitaet_lauf` (`benutzer_id` NULL = Zeitplan),
`datenqualitaet_protokoll` (`befund_id` PROTECT, Index `dq_prot_zeit`). **Keine Fachdaten:** Titel, Ursache und
Verweis werden bei jedem Prüflauf aus Stammdaten, Mandant, Nummernkreisen, Postfach, Jobs und den Prüffunktionen
der GoBD-Module abgeleitet; keine Fremdschlüssel auf deren Tabellen, nur der Befundschlüssel.

PostgreSQL-Trigger (Pflicht-Trigger in `erp_pruefen`, insgesamt 115):

- `dq_befund_schutz`: `regel`, `schluessel` und `erstmals_am` unveränderlich, kein Löschen.
- `dq_lauf_unveraenderlich`, `dq_protokoll_unveraenderlich`: nur fortschreibbar.

Alle drei Tabellen sind vom Audit-Log ausgenommen (eigenes Protokoll). Kein Nummernkreis. Rechte-Modul
`datenqualitaet` (Zeile in `core_modul` per Modulabgleich bei `migrate`).

## Szenarioplanung (`apps/szenarioplanung`, P6 / Feature D5)

Migrationen `szenarioplanung.0001_initial` (Tabellen), `szenarioplanung.0002_trigger` (Trigger) und
`szenarioplanung.0003_grunddaten` (Nummernkreis). Simulationsregeln und Standardwerte in
[Szenarioplanung.md](Szenarioplanung.md).

```mermaid
erDiagram
    Szenario ||--o{ Annahme : "annahmen (PROTECT)"
    Szenario ||--o{ Lauf : "laeufe (PROTECT)"
    Szenario ||--o{ Protokoll : "protokoll (PROTECT)"
    Szenario |o--o| Lauf : "entscheidungslauf (PROTECT)"
    Szenario |o--o{ Szenario : "kopiert_von (SET_NULL)"
    Artikel |o--o{ Annahme : "artikel (PROTECT)"
    Bestellung |o--o{ Annahme : "bestellung (PROTECT)"
    Arbeitsplatz |o--o{ Annahme : "arbeitsplatz (PROTECT)"
    User |o--o{ Szenario : "erstellt_von / abgeschlossen_von (SET_NULL)"
    User |o--o{ Lauf : "benutzer (SET_NULL)"
    User |o--o{ Protokoll : "benutzer (SET_NULL)"
    Szenario {
        string nummer "SZ-JJJJ-NNNN, eindeutig; unveränderlich"
        string bezeichnung
        text beschreibung
        date von "Betrachtungszeitraum"
        date bis
        string status "ENTWURF | ABGESCHLOSSEN | VERWORFEN"
        text entscheidung
        datetime annahmen_stand "letzte Änderung von Annahmen/Zeitraum"
        datetime erstellt_am "unveränderlich"
        datetime geaendert_am
        datetime abgeschlossen_am
    }
    Annahme {
        string art "MATERIAL | ZUSATZSCHICHT | AUSFALL"
        int verzug_tage "Material: 1-365"
        date von
        date bis
        decimal stunden_je_tag "Zusatzschicht Pflicht; Ausfall leer = ganztägig"
        string bemerkung
    }
    Lauf {
        datetime zeitpunkt
        json annahmen "eingefrorenes Abbild"
        json ergebnis "Basis/Szenario je Auftrag und Arbeitsplatz"
        json hinweise
        int auftraege
        int verschoben
        int frueher
        int neu_gefaehrdet
        int entlastet
        int max_verschiebung_tage
        int dauer_ms
    }
    Protokoll {
        datetime zeitpunkt
        string aktion "ANGELEGT | KOPIERT | GEAENDERT | ANNAHME_NEU | ANNAHME_AE | ANNAHME_DEL | GERECHNET | ABGESCHL | VERWORFEN | GEOEFFNET"
        string text
    }
```

`szenarioplanung_szenario` (Unique `nummer`, Index `sz_szenario_status` (status, -erstellt_am), Check
`sz_szenario_zeitraum`), `szenarioplanung_annahme` (Check `sz_annahme_zeitraum`), `szenarioplanung_lauf`,
`szenarioplanung_protokoll` (Index `sz_prot_zeit`). **Nur lesend gegenüber Fachdaten:** Annahmen referenzieren
Artikel, Bestellung und Arbeitsplatz (PROTECT), die Simulation liest Fertigungsaufträge, Arbeitsgänge, Belegungen,
Materialbedarf, Bestand, Bestellpositionen, Arbeitsplätze, Schichtmodelle, Betriebskalender und Ausfallzeiten,
schreibt aber nie in deren Tabellen; Ergebnisse stehen nur im JSON des Laufs.

PostgreSQL-Trigger (Pflicht-Trigger in `erp_pruefen`, insgesamt 119):

- `sz_szenario_schutz`: kein Löschen; `nummer` und `erstellt_am` unveränderlich; Status ABGESCHLOSSEN vollständig
  unveränderlich.
- `sz_annahme_schutz`: INSERT/UPDATE/DELETE nur, solange das Szenario im ENTWURF ist; `szenario_id` unveränderlich.
- `sz_lauf_unveraenderlich`, `sz_protokoll_unveraenderlich`: nur fortschreibbar.

Alle vier Tabellen sind vom Audit-Log ausgenommen (eigenes Protokoll). Nummernkreis `SZENARIO` (Präfix `SZ-`,
jahresbezogen, 4 Stellen). Rechte-Modul `szenarioplanung` (Zeile in `core_modul` per Modulabgleich bei `migrate`).

## Energie- und Medienverbrauch (`apps/energie`, P6 / Feature D6)

Migrationen `energie.0001_initial` (Tabellen), `energie.0002_trigger` (Trigger) und `energie.0003_grunddaten`
(Nummernkreis und Standardmedien). Mess- und Zuordnungsregeln sowie Standardwerte in
[Energieverbrauch.md](Energieverbrauch.md).

```mermaid
erDiagram
    Medium ||--o{ Messstelle : "messstellen (PROTECT)"
    Medium ||--o{ Erfassung : "erfassungen (PROTECT)"
    Messstelle |o--o{ Erfassung : "erfassungen (PROTECT)"
    Erfassung |o--o{ Erfassung : "quelle / aufteilungen (PROTECT)"
    Erfassung |o--o{ Protokoll : "protokoll (PROTECT)"
    Fertigungsauftrag |o--o{ Erfassung : "auftrag (PROTECT)"
    Arbeitsplatz |o--o{ Erfassung : "arbeitsplatz (PROTECT)"
    Arbeitsplatz |o--o{ Messstelle : "arbeitsplatz (PROTECT)"
    Anlage |o--o{ Erfassung : "anlage (PROTECT)"
    Anlage |o--o{ Messstelle : "anlage (PROTECT)"
    User |o--o{ Erfassung : "erfasst_von / storniert_von (SET_NULL)"
    User |o--o{ Protokoll : "benutzer (SET_NULL)"
    Medium {
        string code "eindeutig; nach erster Erfassung unveränderlich"
        string bezeichnung
        string einheit "kWh | MWh | m³ | Nm³ | l | kg | t; nach erster Erfassung unveränderlich"
        decimal preis_je_einheit "optionaler Richtwert, keine Buchung"
        int reihenfolge
        bool aktiv
    }
    Messstelle {
        string code "eindeutig"
        string bezeichnung
        string standort
        string zaehlernummer
        decimal faktor "> 0; nach erster Ablesung fest"
        string externe_kennung "für spätere automatische Messwerte"
        bool aktiv
    }
    Erfassung {
        string nummer "EN-JJJJ-NNNNN, eindeutig"
        decimal menge "> 0"
        string einheit "Kopie der Medium-Einheit"
        date von
        date bis "Zuordnung zum Auswertungszeitraum"
        string datenquelle "ZAEHLER | MESSGERAET | RECHNUNG | BERECHNUNG | SCHAETZUNG | AUTOMATISCH (vorgesehen)"
        string zuordnung "DIREKT | PAUSCHAL | LAUFZEIT | MENGE | MANUELL"
        bool geschaetzt "Pflicht bei BERECHNUNG/SCHAETZUNG"
        string schaetzgrundlage "Pflicht bei Schätzung"
        decimal stand_alt
        decimal stand_neu
        json berechnung "Nennleistung, Laufzeit, Lastfaktor"
        decimal basiswert "Schlüsselwert der Aufteilung"
        string status "GUELTIG | STORNIERT"
        string storno_grund
        datetime erfasst_am
    }
    Protokoll {
        datetime zeitpunkt
        string aktion "ERFASST | AUFGETEILT | STORNIERT | MEDIUM | MESSSTELLE"
        string bezug
        string text
    }
```

`energie_medium` (Unique `code`, Check `en_medium_preis`), `energie_messstelle` (Unique `code`, Check
`en_messstelle_faktor`), `energie_erfassung` (Unique `nummer`, Indizes `en_erf_medium_bis`, `en_erf_status_bis`,
Checks `en_erf_menge_positiv`, `en_erf_zeitraum`, `en_erf_bezug` (mindestens Auftrag, Arbeitsplatz oder Anlage),
`en_erf_schaetzquelle`, `en_erf_schaetzgrundlage`, `en_erf_aufteilung_quelle` (Aufteilungsmethoden genau dann mit
Quellerfassung)), `energie_protokoll` (Index `en_prot_zeit`). **Nur lesend gegenüber Fachdaten:**
Fertigungsaufträge, Rückmeldungen (Aufteilungsvorschlag), Arbeitsplätze und Anlagen werden referenziert bzw. gelesen,
aber nie geändert; es entstehen keine Buchungen und keine Lagerbewegungen.

PostgreSQL-Trigger (Pflicht-Trigger in `erp_pruefen`, insgesamt 122):

- `en_erfassung_schutz`: kein Löschen; alle erfassten Werte unveränderlich; einzige erlaubte Änderung ist das
  einmalige Storno (GUELTIG → STORNIERT mit Grund und Zeitpunkt), danach vollständig unveränderlich (bis auf
  Benutzerverweise mit `SET NULL`).
- `en_medium_schutz`: Code und Einheit eines Mediums unveränderlich, sobald Erfassungen existieren.
- `en_protokoll_unveraenderlich`: nur fortschreibbar.

Alle vier Tabellen sind vom Audit-Log ausgenommen (eigenes Protokoll). Nummernkreis `ENERGIE` (Präfix `EN-`,
jahresbezogen, 5 Stellen). Rechte-Modul `energie` (Zeile in `core_modul` per Modulabgleich bei `migrate`).

## Oberflächenmodernisierung (`apps/core`, Branch `feature/ui-modernisierung`)

| Modell | Tabelle | Zweck |
|---|---|---|
| `OberflaechenStil` | `core_oberflaechenstil` | Eigenes CSS des Betreibers (genau eine Zeile, pk=1): `css`, `aktiv`, `geaendert_am`, `geaendert_von`. Audit-Log. |
| `EinmalToken` | `core_einmaltoken` | Serverseitiger Schutz vor Mehrfachabsendung: Token je Benutzer, Pfad, Status, zwischengespeicherte Antwort (nur HTML/JSON), Ablauf. Technische Tabelle, nicht im Audit-Log, abgelaufene Einträge werden aufgeräumt. |
| `Auftragsfoto` | `core_auftragsfoto` | Fotos zu Aufträgen, generisch über `content_type` + `objekt_id` (freigeschaltet: `vertrieb.Auftrag`, `produktion.Fertigungsauftrag`). Felder: `datei`, `vorschau` (unter `MEDIA_ROOT/auftragsfotos/`), `dateiname`, `mime`, `groesse`, `breite`, `hoehe`, `beschreibung`, `hochgeladen_von`, `hochgeladen_am`. **Löschbar** (DSGVO) – bewusst nicht im WORM-DMS; Dateien werden beim Löschen (nach Commit) und beim Löschen des Auftrags mit entfernt. Audit-Log. |

Keine neuen Datenbank-Trigger (erp_pruefen-Erwartung unverändert).
