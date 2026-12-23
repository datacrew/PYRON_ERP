# PYRON ERP – Feature-Agenda P6 (Ideensammlung)

Stand: 15. Dezember 2026 · Freigabe durch Markus Feicht · Brainstorming-Chat „Ideensammlung Produktionserweiterungen"
Dieses Dokument ist die Übergabe an spätere Implementierungs-Chats. Im Brainstorming-Chat wurde **kein Code geändert und nichts committet**.

---

## 1. Spielregeln für jeden Implementierungs-Chat

- Ein Feature = ein eigener Branch (`feature/<name>`) = ein Pull Request. **Der Owner reviewt und merged selbst.**
- Ein Commit pro Punkt, Commit-Texte auf Deutsch.
- Alle Tests grün (`python manage.py test apps` in sauberer Shell ohne Produktiv-Umgebungsvariablen).
- Alle Texte (UI, Doku, Kommentare) auf Deutsch.
- GoBD-Integrität wahren: keine nachträgliche Änderung festgeschriebener Belege/Buchungen.
- Doku nachziehen: README, docs/DATENMODELL.md, docs/ROADMAP.md, ggf. deploy/INSTALLATION.md.
- Am Ende: frisches Release-Archiv (`tar` mit `--exclude='.abacus.*'`, `.git`, `.env`, `media`, `staticfiles`, `__pycache__`, `tests_ui/screenshots`).
- Keine Rückfragen – sinnvolle Defaults wählen und dokumentieren.
- Jedes neue Modul wird erst dann in Rechte und Menü aufgenommen, wenn auch die zugehörigen Views vorhanden sind.
- MES, OPC UA und WebSerial sind ausdrücklich für später vorgesehen und werden erst nach gesonderter Freigabe umgesetzt.
- Eine eigene Lohn- und Gehaltsabrechnung (C5) ist ein separates Großprojekt und nicht Bestandteil von Lohnvorbereitung (C4).

---

## 2. Priorisierte Agenda

| Rang | Nr. | Feature | Nutzen | Aufwand | Wichtige Abhängigkeit |
|---:|---:|---|---|---|---|
| 1 | A1 | Kennzahlenbibliothek | Sehr hoch | Mittel | Definitionen und Datenquellen prüfen |
| 2 | A2 | Konfigurierbare Produktions-Dashboards | Sehr hoch | Mittel | Bestehende Dashboard-Funktion; A1 empfohlen |
| 3 | A3 | Schichtübergabebuch | Hoch | Niedrig–mittel | Produktion, Rechte, Protokollierung |
| 4 | A4 | Produktions-Engpassradar | Hoch | Mittel–hoch | Kapazität, Material- und Auftragsdaten |
| 5 | B1 | KI-Anbieteranbindung | Hoch | Mittel–hoch | Anbieter- und Datenschutzkonzept |
| 6 | B2 | Lesender ERP-KI-Assistent | Hoch | Mittel–hoch | B1, Rechteprüfung und Quellenzugriff |
| 7 | C1 | Personalstammdaten und Vertragsverläufe | Hoch | Hoch | Datenschutz, Rollen- und Aufbewahrungskonzept |
| 8 | C2 | Qualifikationsmatrix und Unterweisungen | Hoch | Mittel | C1; bestehende Instandhaltungs-/Prüfmittelfunktionen prüfen |
| 9 | C3 | Schicht- und Personalplanung | Hoch | Hoch | C1/C2, Zeiterfassung und Betriebsratsprüfung |
| 10 | C4 | Lohnvorbereitung und externe Übergabe | Hoch | Sehr hoch | C1/C3, externe Lohnlösung und fachliche Abnahme |
| 11 | B3 | MCP-Schnittstelle | Mittel–hoch | Mittel–hoch | Sicherheitskonzept, Rechte und Authentifizierung |
| 12 | A5 | Materialbereitstellung für die Fertigung | Mittel–hoch | Mittel | Lager-, Chargen- und Produktionsabläufe |
| 13 | D1 | Ausschuss- und Nacharbeitsanalyse | Mittel–hoch | Mittel | Qualitätsdaten und bestehende 8D-Funktionen prüfen |
| 14 | D2 | Werkzeug- und Vorrichtungsverwaltung | Mittel | Mittel | Instandhaltung und Prüfmittel abgrenzen |
| 15 | D3 | Benachrichtigungszentrale | Mittel | Mittel | Workflows und vorhandene Nachrichtenfunktionen |
| 16 | D4 | Audit- und Datenqualitäts-Cockpit | Mittel | Mittel | Bestehende Prüfkommandos bündeln |
| 17 | D5 | Szenarioplanung | Mittel | Hoch | Kapazitäts- und Auftragsdaten |
| 18 | D6 | Energie- und Medienverbrauch | Mittel | Mittel | Mess- und Zuordnungsregeln festlegen |
| 19 | B4 | KI-gestützte Entwürfe und Aktionen | Mittel | Hoch | B1/B2, Freigaben und Auditierung |
| 20 | C5 | Eigene Lohn- und Gehaltsabrechnung | Potenziell hoch | Sehr hoch | Separate Machbarkeit, laufende Regelpflege und fachliche Prüfung |
| — | E1 | MES / Maschinendatenerfassung | Später | Sehr hoch | Produktionsdatenmodell und Maschinenlandschaft |
| — | E2 | OPC-UA-Anbindung | Später | Sehr hoch | Netzwerk-, Zertifikats- und Maschinenprüfung |
| — | E3 | WebSerial / COM-Geräte | Später | Mittel–hoch | Browser-/Geräteprüfung und Einsatzanforderungen |

**Begründung der Reihenfolge:** Kennzahlen und Produktions-Dashboard zuerst, weil sie unmittelbaren Nutzen in der Fertigung bringen und keine aufwendigen Vorstudien erfordern. KI-Anbindung und HR folgen danach, da sie entweder auf stabilen Datengrundlagen aufbauen (KI) oder umfangreiche fachliche Klärung benötigen (HR/Lohn). MES, OPC UA und WebSerial bleiben zurückgestellt, bis Datenmodell, Maschinenlandschaft und Sicherheitsanforderungen verbindlich geklärt sind.

---

## 3. Phase A – Produktionsübersicht

### A1 – Kennzahlenbibliothek

**Ziel:** Einheitliche und nachvollziehbare Berechnung von Produktionskennzahlen als gemeinsame Grundlage für Dashboards und Berichte.

**Vorschlag Branch:** `feature/kennzahlen-bibliothek`

**Umfang:**
- Definitionen für Auftragsfortschritt, Ausschussquote, Termintreue und Durchlaufzeit.
- Datenquelle, Berechnungsformel, Zeitraum und Aktualität für jede Kennzahl dokumentieren.
- Einheitliche Verwendung in Dashboards und Berichten sicherstellen.
- Kennzahlen nur anzeigen, wenn ausreichende Datenbasis vorhanden ist; fehlende oder veraltete Daten kenntlich machen.

**Abnahmekriterien:**
- Jede bereitgestellte Kennzahl hat eine dokumentierte Definition mit Quelle und Formel.
- Gleiche Filter und Datenstände führen zu identischen Ergebnissen.
- Fehlende oder veraltete Daten werden erkennbar dargestellt, nicht stillschweigend ignoriert.

**Abhängigkeit:** Bestehende Kennzahlen und Datenpfade im ERP vor der Umsetzung prüfen.

---

### A2 – Konfigurierbare Produktions-Dashboards

**Ziel:** Individuelle Hallenmonitor-Anzeigen für Produktionslinien und Arbeitsplätze; durch die Administration anpassbar.

**Vorschlag Branch:** `feature/produktions-dashboard`

**Umfang:**
- Laufender und nächster Fertigungsauftrag, Soll-/Ist-Mengen, Fortschritt, Materialhinweise.
- Anzeige relevanter Arbeitsanweisungen, fälliger Prüfungen und Wartungshinweise.
- Administrationsoberfläche für Widgets, Layout, Filter, Schwellenwerte und Aktualisierungsintervall.
- Vorlagen pro Produktionslinie, Vorschau vor Aktivierung, Rückkehr zur letzten freigegebenen Konfiguration.
- Hallenmonitor-Modus ohne unnötige personenbezogene Daten.
- Deutschsprachige Entwicklerdokumentation für zusätzliche Widgets (Registrierung, Datenquellen, Rechte, Tests).

**Abnahmekriterien:**
- Mindestens zwei Produktionslinien können unabhängig voneinander konfiguriert werden.
- Datenstand und Fehler bei der Aktualisierung sind im Hallenmonitor sichtbar.
- Berechtigungen und Datensichtbarkeit werden korrekt durchgesetzt.
- Ein Hallenmonitor ist ohne automatische Maschinenanbindung vollständig nutzbar.
- Neue Widgets können anhand der Entwicklerdokumentation ergänzt werden.

**Abhängigkeit:** Bestehende Dashboard-/Widget-Funktion aus der Roadmap prüfen; A1 empfohlen.

---

### A3 – Schichtübergabebuch

**Ziel:** Offene Punkte, Störungen und Besonderheiten strukturiert und nachvollziehbar von einer Schicht an die nächste übergeben.

**Vorschlag Branch:** `feature/schichtuebergabebuch`

**Umfang:**
- Einträge je Produktionslinie, Arbeitsplatz oder Schicht.
- Kategorien: Störung, Material, Qualität, offene Aufgabe, Information.
- Verantwortlichkeit, Bearbeitungsstatus und optionale Lesebestätigung.
- Verknüpfung zu Fertigungsaufträgen und Wartungsvorgängen, soweit vorhanden.
- Einträge unveränderlich nach Freigabe (GoBD-analog); Korrekturen als neue Version mit Verweis auf den Vorgänger.

**Abnahmekriterien:**
- Eine Schicht kann offene und erledigte Punkte nachvollziehbar an die Folgeschicht übergeben.
- Änderungen, Zuständigkeiten und Lesestatus sind protokolliert.
- Berechtigte Personen sehen nur die für sie relevanten Übergaben.

---

### A4 – Produktions-Engpassradar

**Ziel:** Fertigungsaufträge, die wegen Material, Kapazität, Freigaben oder Terminen gefährdet sind, frühzeitig erkennbar machen.

**Vorschlag Branch:** `feature/engpassradar`

**Umfang:**
- Hinweise auf fehlendes Material, Kapazitätskonflikte, offene Freigaben und kritische Liefertermine.
- Ursache direkt anzeigen statt nur einer Ampelfarbe.
- Filter nach Linie, Zeitraum, Auftrag und Verantwortlichkeit.
- Direkter Verweis auf die zugrunde liegende Datenquelle.

**Abnahmekriterien:**
- Für jeden angezeigten Engpass ist die Ursache nachvollziehbar benannt.
- Veraltete oder unvollständige Daten werden gekennzeichnet.
- Das Radar verändert keine Planungsdaten automatisch.

**Abhängigkeit:** Kapazitäts-, Material- und Auftragsdaten vorher prüfen; A1 empfohlen.

---

### A5 – Materialbereitstellung für die Fertigung

**Ziel:** Benötigtes Material für Fertigungsaufträge transparent bereitstellen und quittieren.

**Vorschlag Branch:** `feature/materialbereitstellung`

**Umfang:**
- Bereitstelllisten und Fehlteilübersicht je Auftrag.
- Quittierung durch Lager oder Produktion; Abweichungen zwischen Bedarf und bereitgestellter Menge anzeigen.
- Optional Barcode-Unterstützung und Chargenzuordnung.
- Lagerbewegungen laufen ausschließlich über die bestehenden ERP-Abläufe.

**Abnahmekriterien:**
- Bereitstellung und Fehlmengen sind je Auftrag nachvollziehbar.
- Chargenpflichtige Materialien bleiben rückverfolgbar.
- Bestehende Lager- und Chargenabläufe werden nicht umgangen.

**Abhängigkeit:** Lager-, Chargen- und Produktionsabläufe vorab prüfen.

**Status:** umgesetzt auf Branch `feature/materialbereitstellung`, PR #55 (App `apps/materialbereitstellung`, siehe
`docs/Materialbereitstellung.md`, `docs/ROADMAP.md` und `deploy/INSTALLATION.md` Abschnitt 59).

---

## 4. Phase B – KI und Integration

### B1 – KI-Anbieteranbindung

**Ziel:** Optionale, durch die Administration konfigurierbare Anbindung von KI-Diensten; austauschbar zwischen Anbietern.

**Vorschlag Branch:** `feature/ki-anbieter`

**Umfang:**
- Anbieteradapter für Ollama (lokal), OpenAI und Azure OpenAI hinter einer gemeinsamen Schnittstelle.
- Auswahl, Freigabe und Verbindungstest durch die Administration.
- Zugangsdaten verschlüsselt in der Datenbank (analog zum E-Mail-Modul).
- Konfiguration, welche Datenkategorien an welchen Anbieter übermittelt werden dürfen.
- ERP-Grundfunktionen bleiben ohne KI-Anbindung vollständig verfügbar.

**Abnahmekriterien:**
- Ein Anbieter kann konfiguriert, getestet und deaktiviert werden.
- Daten werden nur gemäß freigegebener Konfiguration übermittelt.
- Ein Anbieterausfall blockiert den regulären ERP-Betrieb nicht.

---

### B2 – Lesender ERP-KI-Assistent

**Ziel:** Fragen zu Hilfedokumentation und berechtigten ERP-Informationen beantworten.

**Vorschlag Branch:** `feature/ki-assistent`

**Beispielanfragen:**
- „Wie lege ich eine Retoure an?"
- „Welche Aufträge dieser Linie sind wegen fehlendem Material gefährdet?"
- „Erkläre die Abweichung zwischen Vor- und Nachkalkulation."

**Umfang:**
- Zugriff nur auf Daten, für die der anfragende Benutzer berechtigt ist.
- Verwendete Quellen und Datenstand transparent anzeigen.
- Nicht belegbare Aussagen als unsicher kennzeichnen.
- Keine automatischen Änderungen an ERP-Daten.
- Externe Inhalte (Dokumente, E-Mails) als nicht vertrauenswürdige Eingaben behandeln.

**Abnahmekriterien:**
- Antworten zu ERP-Daten respektieren die Benutzerrechte.
- Datenstand und ggf. Quellen sind erkennbar.
- Der Assistent nimmt keine eigenständigen Schreiboperationen vor.

**Abhängigkeit:** B1 abgeschlossen.

---

### B3 – MCP-Schnittstelle

**Ziel:** Ausgewählte ERP-Funktionen für kompatible KI-Clients kontrolliert bereitstellen.

**Vorschlag Branch:** `feature/ki-mcp`

**Umfang:**
- Zunächst ausschließlich lesende Abfragen.
- Authentifizierung und Durchsetzung der bestehenden Benutzerrechte.
- Administrative Freigabe einzelner Funktionen und Datenbereiche.
- Zugriff widerrufen und sicherheitsrelevante Ereignisse protokollieren.

**Abnahmekriterien:**
- Ein Client erhält nur ausdrücklich freigegebene Funktionen.
- Über MCP sind nicht mehr Daten sichtbar als über die regulären ERP-Berechtigungen.
- Widerrufene Zugänge funktionieren nicht mehr.

**Abhängigkeit:** Sicherheits- und Berechtigungskonzept muss vorher feststehen.

**Status:** umgesetzt auf Branch `feature/b3-mcp-schnittstelle`, PR #54 (App `apps/mcp`, siehe `docs/MCP.md`,
`docs/ROADMAP.md` und `deploy/INSTALLATION.md` Abschnitt 58). Das Sicherheits- und Berechtigungskonzept folgt B1/B2:
Zugang je Client gebunden an einen ERP-Benutzer, dessen Modulrechte gelten; Freigabe je Funktion und Datenbereich
durch Benutzer mit *MCP freigeben*; Personal-/Finanzdaten nicht freigebbar; unveränderliches Protokoll.

---

### B4 – KI-gestützte Entwürfe und freigabepflichtige Aktionen

**Ziel:** KI-Vorschläge für wiederkehrende Aufgaben erstellen, ohne Entscheidungen zu automatisieren.

**Vorschlag Branch:** `feature/ki-aktionen`

**Beispiele:** E-Mail-Entwurf, Zusammenfassung einer Schichtübergabe, vorbereiteter Änderungsvorschlag.

**Umfang:**
- Änderungen vor Ausführung mit vollständigen Auswirkungen anzeigen.
- Eine berechtigte Person muss jede Aktion ausdrücklich freigeben.
- Buchungen, Zahlungen, Bestellungen, Personalentscheidungen und Löschungen sind ausgeschlossen.
- Inhalte aus Dokumenten oder E-Mails dürfen keine Berechtigungen ausweiten.

**Abnahmekriterien:**
- Keine automatischen Schreiboperationen ohne Benutzerfreigabe.
- Jede durchgeführte Aktion ist revisionssicher protokolliert.

**Abhängigkeit:** B1 und B2 abgeschlossen; Freigabe- und Protokollierungsmechanismus feststehend.

**Status:** umgesetzt auf Branch `feature/ki-aktionen`, PR #62 (App `apps/ki_aktionen`, siehe `docs/KI_Aktionen.md`,
`docs/ROADMAP.md` und `deploy/INSTALLATION.md` Abschnitt 66). Die KI erstellt nur Vorschläge; erst nach ausdrücklicher
Freigabe durch eine Person mit Fachrecht im Zielmodul (Vier-Augen-Prinzip, Rechte bei Ausführung erneut geprüft) legt der
Fachdienst einen Entwurf an. Jede Aktion steht im unveränderlichen, hash-verketteten Aktionsprotokoll.

---

## 5. Phase C – Personal und Schichten

### C1 – Personalstammdaten und Vertragsverläufe

**Ziel:** Personal- und Beschäftigungsdaten strukturiert und historisch nachvollziehbar verwalten.

**Vorschlag Branch:** `feature/personalstamm`

**Umfang:**
- Beschäftigungszeiträume, Teams, Kostenstellen, Arbeitszeitmodelle und Lohngruppen.
- Historisierte Vertrags- und Entgeltänderungen mit Gültigkeitszeitraum und Quelle.
- Personalunterlagen mit gesonderten Zugriffsrechten und Fristenverwaltung.
- Optionaler Mitarbeiterbereich für eigene Stammdaten, Dokumente und Anträge.
- Datenschutzkonforme Datenhaltung; Aufbewahrungs- und Löschkonzept vor Produktivbetrieb festlegen.

**Abnahmekriterien:**
- Berechtigte können den für einen Stichtag gültigen Datenstand nachvollziehen.
- Sensible Daten sind durch gesonderte Rechte geschützt.
- Änderungen werden unveränderlich protokolliert.

**Vor Umsetzung klären:** Datenschutzkonzept, Betriebsvereinbarung, Aufbewahrungsfristen.

**Status:** umgesetzt auf Branch `feature/personalstammdaten`, PR #50 (App `apps/personal`, siehe `docs/ROADMAP.md` und
`deploy/INSTALLATION.md` Abschnitt 54). Die drei Klärungspunkte sind organisatorisch-rechtlich und bleiben Aufgabe
des Betreibers vor dem Produktivbetrieb; die Software stellt gesonderte Rechte, Aufbewahrungsfristen je Unterlage,
unveränderliche Protokollierung und einen Vorschlag für das Löschkonzept (INSTALLATION §54) bereit.

---

### C2 – Qualifikationsmatrix und Unterweisungen

**Ziel:** Qualifikationen und Unterweisungen für Arbeitsplätze sichtbar machen und Fristen überwachen.

**Vorschlag Branch:** `feature/qualifikationen`

**Umfang:**
- Anforderungen je Arbeitsplatz und vorhandene Qualifikationen je Person mit Gültigkeit.
- Nachweise, Ablauffristen und Verlängerungsplanung.
- Planung und Dokumentation von Schulungen und Pflichtunterweisungen.
- Hinweise auf fehlende oder ablaufende Qualifikationen für Schichtplanung und Produktion.

**Abnahmekriterien:**
- Fehlende oder ablaufende Qualifikationen sind für berechtigte Personen rechtzeitig erkennbar.
- Historische Nachweise und Gültigkeitszeiträume bleiben unveränderlich nachvollziehbar.
- In der Produktionsanzeige erscheinen nur erforderliche Informationen.

**Abhängigkeit:** C1 abgeschlossen; bestehende Instandhaltungs- und Prüfmittelfunktionen vorab prüfen.

**Status:** umgesetzt auf Branch `feature/qualifikationen`, PR #51 (App `apps/qualifikationen`, siehe `docs/ROADMAP.md` und
`deploy/INSTALLATION.md` Abschnitt 55). Abhängigkeit geprüft: C1 ist in `main` (PR #50); Instandhaltung und
Prüfmittel verwalten nur Geräte (Wartung, Kalibrierung) und enthielten keine Personenqualifikationen – keine
Überschneidung, keine Migration nötig. Die Schichtplanung (C3) kann die anonyme Abdeckung bzw. den Status je Person
über `apps.qualifikationen.services` (`abdeckung`, `status_am`, `ist_einsetzbar`) nutzen.

---

### C3 – Schicht- und Personalplanung

**Ziel:** Schichten bedarfsgerecht und gesetzeskonform planen.

**Vorschlag Branch:** `feature/schichtplanung`

**Umfang:**
- Schichtmodelle, wiederkehrende Pläne, Feiertage und Ausnahmen.
- Besetzungsbedarf je Linie und Qualifikationsanforderung.
- Urlaube, Abwesenheiten und Schichttausch mit Freigabe.
- Soll-/Ist-Vergleich mit der bestehenden Zeiterfassung.
- Warnungen zu Ruhezeiten, Pausen, Arbeitszeitgrenzen (ArbZG) und fehlender Besetzung.
- Abwesenheitsgründe nur für berechtigte Personen sichtbar.

**Abnahmekriterien:**
- Ein Plan kann erstellt, geprüft und freigegeben werden.
- Fehlende Besetzung und Qualifikationslücken sind erkennbar.
- Warnungen nennen die zugrunde liegende Regel; sie ersetzen keine rechtliche Prüfung.

**Vor Umsetzung klären:** Betriebsratsbeteiligung, Datenschutzfolgenabschätzung für Auswertungen. Bestehende Zeiterfassungs-Compliance und ihre dokumentierten Grenzen berücksichtigen (kein Ausgleichszeitraum, kein Jugend-/Mutterschutz, keine Tarifabweichungen).

**Abhängigkeit:** C1 und C2 abgeschlossen.

**Status:** umgesetzt auf Branch `feature/schichtplanung`, PR #52 (App `apps/schichtplanung`, siehe `docs/ROADMAP.md`
und `deploy/INSTALLATION.md` Abschnitt 56). Abhängigkeiten geprüft: C1 (PR #50) und C2 (PR #51) sind in `main`;
C2 wird nur als Warnung genutzt und ist optional. Abwesenheiten je Person gab es bisher nicht (nur den Urlaubsanspruch
im Vertrag aus C1 und die Betriebsruhe im Betriebskalender, die als arbeitsfrei berücksichtigt wird) – sie sind
daher Teil von C3. Die Zeiterfassungs-Compliance (Paragraphen, Pausenregeln) wird wiederverwendet, ihre
Grenzen gelten auch hier (kein Ausgleichszeitraum, kein Jugend-/Mutterschutz, keine Tarifabweichungen).
Betriebsratsbeteiligung und Datenschutz-Folgenabschätzung sind vor dem Produktivbetrieb durch den Betrieb zu klären;
das Modul enthält bewusst keine Auswertungen je Person.

---

### C4 – Lohnvorbereitung und externe Übergabe

**Ziel:** Abrechnungsrelevante Daten prüfen, Mindestlohn kontrollieren und an eine externe Lohnlösung oder ein Lohnbüro übergeben.

**Vorschlag Branch:** `feature/lohnvorbereitung`

**Umfang:**
- Freigegebene Arbeitszeiten, Zuschläge, Akkorddaten und Abwesenheiten aufbereiten.
- Mindestlohnprüfung mit **zeitlich gültigen Regelständen** (kein einzelner globaler Festwert).
- Tabelle gesetzlicher Mindestlöhne (Quelle: BMAS / MiLoV5, BGBl. 2025 I Nr. 268):

| Gültig ab | Mindestlohn brutto je Zeitstunde |
|---|---|
| 01.01.2015 | 8,50 € |
| 01.01.2017 | 8,84 € |
| 01.01.2019 | 9,19 € |
| 01.01.2020 | 9,35 € |
| 01.01.2021 | 9,50 € |
| 01.07.2021 | 9,60 € |
| 01.01.2022 | 9,82 € |
| 01.07.2022 | 10,45 € |
| 01.10.2022 | 12,00 € |
| 01.01.2024 | 12,41 € |
| 01.01.2025 | 12,82 € |
| 01.01.2026 | 13,90 € |
| 01.01.2027 | 14,60 € |

- Gültige Regelstände administrativ pflegen und freigeben; neue Sätze eintragen, bevor der Abrechnungszeitraum beginnt.
- Akkordlohn: Mindestlohnprüfung anhand tatsächlicher Arbeitsstunden; Differenzen sichtbar machen.
- Zulagen: Anrechenbarkeit anhand fachlich freigegebener Regeln je Zulagenart; Nachtarbeitszuschläge nicht anrechenbar (gesetzliche Verpflichtung).
- Korrekturen und Nachberechnungen nachvollziehbar behandeln; frühere freigegebene Ergebnisse nicht unbemerkt überschreiben.
- Übergabeformat nach Anforderungen des tatsächlichen Zielsystems festlegen (muss vor Umsetzung bekannt sein).
- Übergabedaten vor Export anzeigen und freigeben.

**Abnahmekriterien:**
- Prüfung verwendet den für den jeweiligen Abrechnungszeitraum gültigen Regelstand.
- Stunden, berücksichtigte Entgeltbestandteile und Prüfergebnis sind je Person nachvollziehbar.
- Rückwirkende Änderungen überschreiben keine früher freigegebenen Ergebnisse.
- Übergabedaten werden vor der Übermittlung explizit freigegeben.

**Vor Umsetzung klären:** Zielsystem (Lohnbüro oder Software) und Übergabeformat; fachliche Abnahme durch Lohnbüro oder geeignete Fachberatung; Anforderungen je Zulagenart. **C4 ist keine vollständige Lohnabrechnung.**

**Abhängigkeit:** C1 und C3 abgeschlossen.

**Status:** umgesetzt auf Branch `feature/lohnvorbereitung`, PR #53 (App `apps/lohnvorbereitung`, siehe
`docs/ROADMAP.md` und `deploy/INSTALLATION.md` Abschnitt 57). Abhängigkeiten geprüft: C1 (Personalakte), C2 und C3
(Schichtplanung mit Abwesenheiten) sind in `main`. Die offenen Punkte „Vor Umsetzung klären" sind mit Defaults gelöst,
die der Betrieb vor dem Produktivbetrieb mit dem Lohnbüro bestätigen muss: **Zielsystem/Format** – konfigurierbare
Exportprofile CSV und DATEV-LODAS-ähnlich (nicht zertifiziert), Lohnartennummern 100–500 und Bearbeitungsschlüssel
1/2/4 als Vorschlag; **Abnahme** – das Modul kennzeichnet sich als Vorbereitung, nicht als Lohnabrechnung, eine
fachliche Abnahme durch das Lohnbüro ist Voraussetzung; **Zulagenarten** – Stunden, Gehalt und Akkord anrechenbar,
Nachtzuschlag nie, Sonn-/Feiertagszuschläge und Prämien standardmäßig nicht (änderbar nur mit erneuter fachlicher
Regelfreigabe). Weitere Defaults: Die Zeiterfassung hat keine eigene Freigabe – abgeschlossene Anwesenheiten gelten als
freigegeben, offene werden gemeldet; Nachtzeit 23–6 Uhr, Feiertag hat Vorrang vor Sonntag; Fehlzeiten in Tagen Mo–Fr
ohne Feiertage; Gehaltsempfänger ohne Zeiterfassung mit Wochenstunden × 13/3. **C4 ist keine vollständige
Lohnabrechnung.**

---

### C5 – Eigene Lohn- und Gehaltsabrechnung (separates Großprojekt)

**Ziel:** Langfristig eine eigenständige Abrechnung prüfen und ggf. umsetzen.

**Vorbedingung:** Separate Machbarkeitsstudie mit folgenden Punkten:
- Steuer- und Sozialversicherungsregeln, Meldeverfahren und Bescheinigungen.
- Laufende Regelpflege, rückwirkende Korrekturen und Jahreswechsel.
- Erforderliche Prüfungen, Zulassungen oder Zertifizierungen je Meldeverfahren.
- Fachliche Verantwortung, Wartungsaufwand und Betrieb.

**C4 ist keine Vorstufe, die automatisch zu C5 führt.** Die Umsetzung von C5 erfordert eine ausdrückliche Freigabe nach Abschluss der Machbarkeitsstudie.

**Status:** Machbarkeitsstudie liegt als PR #63 vor (Branch `feature/c5-machbarkeitsstudie`,
[C5_Machbarkeitsstudie.md](C5_Machbarkeitsstudie.md)); nur Dokumentation, kein Code. Empfehlung der Studie:
**Variante A** – PYRON bereitet Daten auf und übergibt sie an das bestehende Lohnsystem bzw. Lohnbüro (Ausbau von C4
um abgestimmtes Zielformat, Quittung/Wiederholschutz und Rückabgleich; einmalig 32–56 PT, jährlich 7–15 PT);
**B** (geprüftes Drittmodul, 82–148 PT) erst nach eigener Freigabe und Ende-zu-Ende-Nachweis je Meldeverfahren;
**C** nur als gekennzeichnete Simulation ohne produktive Wirkung (35–64 PT); **D** (eigene Abrechnung mit Meldewesen,
250–460 PT) unter den aktuellen Annahmen No-Go. **Die Umsetzung von C5 – auch von Variante A – erfolgt weiterhin nur
nach ausdrücklicher Freigabe durch den Owner.**

---

## 6. Phase D – Weitere ERP-Erweiterungen

### D1 – Ausschuss- und Nacharbeitsanalyse

**Vorschlag Branch:** `feature/ausschuss-analyse`

Gründe, Mengen und betroffene Aufträge strukturiert erfassen; Auswertungen nach Artikel, Linie und Zeitraum; Verknüpfung zu bestehenden Qualitätsmaßnahmen und 8D-Funktionen prüfen.

**Abnahme:** Ursachen und Mengen nachvollziehbar; keine Doppelführung mit bestehender Qualitätserfassung.

**Status:** umgesetzt auf Branch `feature/ausschuss-analyse`, PR #56 (App `apps/ausschuss`, siehe
`docs/Ausschussanalyse.md`, `docs/ROADMAP.md` und `deploy/INSTALLATION.md` Abschnitt 60).

---

### D2 – Werkzeug- und Vorrichtungsverwaltung

**Vorschlag Branch:** `feature/werkzeugverwaltung`

Bestand, Einsatzort, Zustand, Verfügbarkeit und Prüffristen verwalten; Reservierung für Aufträge; Abgrenzung zur Prüfmittel- und Instandhaltungsfunktion vorab klären.

**Abnahme:** Verfügbarkeit und Zuordnung nachvollziehbar; bestehende Wartungsdaten bleiben maßgeblich.

**Status:** umgesetzt auf Branch `feature/werkzeugverwaltung`, PR #57 (App `apps/werkzeuge`, siehe
`docs/Werkzeugverwaltung.md`, `docs/ROADMAP.md` und `deploy/INSTALLATION.md` Abschnitt 61).

---

### D3 – Benachrichtigungszentrale

**Vorschlag Branch:** `feature/benachrichtigungen`

Hinweise zu Fehlteilen, Freigaben, Wartungen und Qualifikationen nach Berechtigung bündeln; vorhandene Workflow- und Nachrichtenfunktionen wiederverwenden.

**Abnahme:** Berechtigte erhalten relevante Hinweise; erledigte Vorgänge und Zuständigkeiten erkennbar.

**Status:** umgesetzt auf Branch `feature/benachrichtigungszentrale`, PR #58 (App `apps/benachrichtigungen`, siehe
`docs/Benachrichtigungen.md`, `docs/ROADMAP.md` und `deploy/INSTALLATION.md` Abschnitt 62).

---

### D4 – Audit- und Datenqualitäts-Cockpit

**Vorschlag Branch:** `feature/datenqualitaet`

Fehlende oder widersprüchliche Stammdaten und Einstellungen anzeigen; Ergebnisse bestehender Prüfkommandos bündeln; Zuständigkeiten und Bearbeitungsstatus ergänzen. GoBD-geschützte Daten werden nicht verändert.

**Abnahme:** Jeder Hinweis enthält Ursache und Verweis auf die betroffene Stelle.

**Status:** umgesetzt auf Branch `feature/audit-datenqualitaet`, PR #59 (App `apps/datenqualitaet`, siehe
`docs/Datenqualitaet.md`, `docs/ROADMAP.md` und `deploy/INSTALLATION.md` Abschnitt 63).

---

### D5 – Szenarioplanung

**Vorschlag Branch:** `feature/szenarioplanung`

Auswirkungen verspäteter Materialien, zusätzlicher Schichten oder Maschinenausfälle simulieren; Szenarien klar als Simulation kennzeichnen; keine Änderungen an produktiven Planungsdaten.

**Abhängigkeit:** Verlässliche Kapazitäts- und Auftragsdaten; sinnvoll erst nach A4.

**Status:** umgesetzt auf Branch `feature/szenarioplanung`, PR #60 (App `apps/szenarioplanung`, siehe `docs/Szenarioplanung.md`, `docs/ROADMAP.md` und `deploy/INSTALLATION.md` Abschnitt 64).

---

### D6 – Energie- und Medienverbrauch

**Vorschlag Branch:** `feature/energieverbrauch`

Verbrauch zunächst manuell je Auftrag oder Anlage erfassen; Einheit, Datenquelle und Zuordnungsmethode dokumentieren; automatische Messwerte als spätere Ergänzung vorsehen.

**Abnahme:** Erfasste Werte nachvollziehbar; Schätzungen als solche gekennzeichnet.

**Status:** umgesetzt auf Branch `feature/energieverbrauch`, PR #61 (App `apps/energie`, siehe `docs/Energieverbrauch.md`, `docs/ROADMAP.md` und `deploy/INSTALLATION.md` Abschnitt 65).

---

## 7. Phase E – Für später vorgemerkt

Diese Punkte werden **erst nach gesonderter Freigabe und detaillierter Planung** umgesetzt.

### E1 – MES / Maschinendatenerfassung

Maschinenzustände, Stückzahlen, Stillstände und Ausschuss erfassen; Daten Aufträgen und Schichten zuordnen; manuelle und automatische Erfassung nebeneinander ermöglichen.

**Vor Umsetzung:** Datenmodell, Maschinenlandschaft, Ereignisqualität, Zeitstempel-Synchronisation und Kennzahldefinitionen gemeinsam festlegen.

### E2 – OPC-UA-Anbindung (SPS-Kommunikation)

Lesende Integration über eine abgegrenzte Schicht; freigegebene Datenpunkte pro Maschine konfigurieren; Zertifikate, Netzwerksegmentierung, Überwachung und Ausfallverhalten planen.

**Vor Umsetzung:** Sicherheitskonzept und konkrete Maschinenschnittstellen prüfen. Keine sicherheitskritische Steuerung durch das ERP.

### E3 – WebSerial / COM-Geräte (z. B. Waagen)

Konfigurierbare Geräteprofile für Verbindungsparameter und Messwertformat; Messwerte anzeigen, plausibilisieren und nach Bestätigung übernehmen; Einheit, Gerät und Messzeitpunkt dokumentieren.

**Vor Umsetzung:** Browser-, Betriebssystem- und Geräteunterstützung prüfen; bei eichpflichtigen Anwendungen gesonderte Anforderungen klären.

---

## 8. Übergreifende Abhängigkeiten und Prüfpunkte

| Thema | Vor einer Umsetzung klären |
|---|---|
| **Bestand** | Bestehende Module, offene Pull Requests und vorhandene Funktionen gegen die jeweilige Idee abgleichen. |
| **Rechte und Datenschutz** | Vorhandenes Rechtesystem nutzen; Personal- und Produktionsdaten nach Zweck und Sichtbarkeit trennen. |
| **Betriebsrat** | Beteiligungsrechte und mögliche Auswirkungen von Auswertungen auf Beschäftigte vor Einführung prüfen. |
| **Historische Regeln** | Für Personal und Lohn Gültigkeitszeiträume, Quellen, Freigaben und Korrekturverfahren vorsehen. |
| **Performance** | Dashboard-Aktualisierungen und KI-Abfragen gegen die bestehenden Performance-Budgets (≤ 15 Queries, p95 < 300 ms) prüfen. |
| **KI-Sicherheit** | Keine ungeprüften Schreibaktionen; externe Inhalte niemals als vertrauenswürdige Anweisungen behandeln; Übermittlung auf freigegebene Datenkategorien beschränken. |
| **GoBD-Integrität** | GoBD-geschützte Daten und bestehende Buchungs- und Lagerverfahren nicht umgehen. |
| **Fachliche Abnahme** | Rechtliche und abrechnungsbezogene Regeln vor Produktiveinsatz durch geeignete Fachleute prüfen. |
