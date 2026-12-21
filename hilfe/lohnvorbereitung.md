---
titel: Lohnvorbereitung – Monatsdaten prüfen, Mindestlohn kontrollieren, Übergabe an das Lohnbüro
bereich: Personal
modul: lohnvorbereitung
seiten: lohnvorbereitung:*
stichworte: Lohnvorbereitung, Lohn, Lohnabrechnung, Gehalt, Lohnbüro, Steuerberater, Lohnperiode, Abrechnungsmonat, Lohnart, Lohnartennummer, Bewegungsdaten, Stunden, Arbeitsstunden, Zuschlag, Nachtzuschlag, Sonntagszuschlag, Feiertagszuschlag, Akkord, Akkordlohn, Fehlzeit, Urlaub, Krank, Arbeitsunfähigkeit, Prämie, Zulage, Mindestlohn, MiLoG, MiLoV, Regelstand, Anrechenbarkeit, Vier-Augen-Prinzip, Freigabe, Korrektur, Nachberechnung, Übergabe, Export, CSV, DATEV, LODAS, SHA-256, Prüfsumme
reihenfolge: 45
---
Im Modul **Lohnvorbereitung** bereiten Sie je Monat alle abrechnungsrelevanten Daten auf – Arbeitsstunden, Nacht-, Sonn- und Feiertagszuschläge, Akkord, Fehlzeiten und Prämien –, prüfen sie gegen den gesetzlichen Mindestlohn des jeweiligen Zeitraums, geben sie im Vier-Augen-Prinzip frei und übergeben sie als Datei an Ihr Lohnbüro bzw. Ihren Steuerberater.

**Wichtig: Die Lohnvorbereitung ist keine Lohnabrechnung.** Es werden keine Lohnsteuer, keine Sozialversicherungsbeiträge und keine Nettobeträge berechnet. Die angezeigten Beträge dienen nur der Plausibilitäts- und Mindestlohnprüfung; maßgeblich ist die Abrechnung des Lohnbüros. Die Prüfung ersetzt keine rechtliche Beratung.

Sie finden das Modul im Menü unter **[Lohnvorbereitung](url:lohnvorbereitung:index)**.

## Ablauf je Monat

1. **[Neue Lohnperiode](url:lohnvorbereitung:periode_neu)** für einen abgelaufenen oder laufenden Monat anlegen (Nummer LP-… aus dem Nummernkreis). Je Monat gibt es eine Periode; Änderungen nach der Freigabe laufen über eine Korrekturversion.
2. **Ermitteln** sammelt die Bewegungen aller Beschäftigten aus den vorhandenen Daten (siehe unten) und prüft den Mindestlohn. Ermitteln lässt sich bis zur Freigabe beliebig oft wiederholen – z. B. nach einer Korrektur in der Zeiterfassung.
3. **Prüfung abschließen**: Jede Mindestlohnunterschreitung braucht vorher einen **Klärungsvermerk** (z. B. „Aufstockung durch Lohnbüro veranlasst“). Hinweise (offene Anwesenheiten, fehlende Vertragsstände, Arbeitszeit über 10 Stunden …) sind keine Sperre.
4. **Freigeben** (Recht *freigeben*): Die Freigabe muss eine **andere Person** erteilen als die, die ermittelt oder die Prüfung abgeschlossen hat. Mit der Freigabe erhält die Periode eine SHA-256-Prüfsumme über alle Positionen und Ergebnisse und ist auch auf Datenbankebene gesperrt.
5. **Übergabe**: Exportprofil wählen, die **angezeigten Übergabedaten prüfen** und ausdrücklich bestätigen. Erst dann wird die Exportdatei erzeugt, mit SHA-256 unveränderlich archiviert und zum Download bereitgestellt (Nummer LU-…).

## Woher die Daten kommen

| Bewegung | Quelle |
|---|---|
| Arbeitsstunden | abgeschlossene Anwesenheiten (Kommen/Gehen) der Zeiterfassung, abzüglich Pausen; bei fester Pausenregelung laut Betriebsvereinbarung die gesetzliche Mindestpause. Ein Arbeitstag zählt zum Datum des Kommens. |
| Stundenlohn / Gehalt | Vertragsstände der [Personalakte](url:personal:index) (je Tag der gültige Stand); ohne Personalakte der Stundenlohn aus dem Mitarbeiterstamm (mit Hinweis). Monatsgehälter anteilig nach Kalendertagen der Beschäftigung. |
| Nachtzuschlag | Zeit zwischen 23 und 6 Uhr (§ 2 Abs. 3 ArbZG), minutengenau |
| Sonntags- / Feiertagszuschlag | Zeit am Sonntag bzw. gesetzlichen Feiertag (0–24 Uhr); fällt beides zusammen, gilt nur der Feiertagszuschlag. Nacht kommt zusätzlich hinzu. |
| Akkord | Akkordauswertung der Produktion (Stempelungen, Gutmengen). Übergeben wird der **Akkordmehrverdienst** über dem Grundlohn der Akkordstunden. |
| Fehlzeiten | genehmigte Abwesenheiten der [Schichtplanung](url:schichtplanung:abwesenheiten) in Tagen (Montag bis Freitag ohne Feiertage), je Art eine eigene Lohnart |
| Prämien, Zulagen, Korrekturen | **[Manuelle Bewegungen](url:lohnvorbereitung:erfassungen)** des Monats (Lohnarten der Kategorie „Prämie / Zulage“, mit Begründung bzw. Beleg) |

Die Zeiterfassung kennt keine eigene Freigabe: **abgeschlossene** Anwesenheiten (inklusive protokollierter Korrekturen) gelten als freigegeben. Offene Anwesenheiten ohne „Gehen“ werden nicht berücksichtigt und als Hinweis gemeldet.

Die Seite **Person** einer Periode zeigt je Mitarbeiter alle Bewegungen mit Menge, Satz, Betrag, Quelle und Erläuterung, die Stunden je Tag mit dem jeweils gültigen Mindestlohnsatz sowie das Prüfergebnis.

## Mindestlohnprüfung

- **Soll** = tatsächliche Arbeitsstunden je Tag × Mindestlohnsatz des jeweiligen Tages. Ändert sich der Mindestlohn innerhalb eines Monats (z. B. 01.07.2021 oder 01.10.2022), wird tageweise richtig gerechnet.
- **Ist** = Summe der Beträge aller **auf den Mindestlohn anrechenbaren** Lohnarten.
- **Differenz** = Ist − Soll; negativ bedeutet *Mindestlohn unterschritten*.
- Gehaltsempfänger ohne Zeiterfassung werden mit den vertraglichen Stunden geprüft (Wochenstunden × 13/3, anteilig).
- **Akkord**: Der Stundenverdienst im Akkord wird zusätzlich den tatsächlichen Akkordstunden gegenübergestellt. Liegt er unter dem Mindestlohn, zeigt die Person die Differenz als Hinweis. Ebenso gemeldet wird gestempelte Auftragszeit, die die Anwesenheit übersteigt.
- Bei Auszubildenden und Praktikanten, für die der Mindestlohn ggf. nicht gilt (§ 22 MiLoG; Vertragsstand der Personalakte), lautet das Ergebnis *Mindestlohn gilt ggf. nicht*.

| Ergebnis | Bedeutung |
|---|---|
| In Ordnung | anrechenbares Entgelt ≥ Soll, keine Hinweise |
| Hinweis | anrechenbares Entgelt ≥ Soll, aber mindestens ein Hinweis zur Klärung |
| Mindestlohn unterschritten | anrechenbares Entgelt < Soll – Klärungsvermerk vor Abschluss der Prüfung nötig |
| Mindestlohn gilt ggf. nicht | Beschäftigungsart nach § 22 MiLoG |

## Mindestlohn-Regelstände

Unter **[Mindestlohn](url:lohnvorbereitung:mindestlohn)** stehen die gesetzlichen Mindestlöhne mit „gültig ab“ und Quelle – es gibt **keinen einzelnen globalen Festwert**. Die Grunddaten enthalten alle Sätze von 8,50 € (01.01.2015) bis 13,90 € (01.01.2026) und 14,60 € (01.01.2027) (Quelle: BMAS; zuletzt Fünfte Mindestlohnanpassungsverordnung – MiLoV5, BGBl. 2025 I Nr. 268).

Einen **neuen Satz** erfassen Sie als Entwurf mit Rechtsgrundlage, **bevor der Abrechnungszeitraum beginnt**; eine andere Person gibt ihn frei (Vier-Augen-Prinzip). Freigegebene Sätze sind unveränderlich. Ein Satz, der bereits freigegebene Lohnperioden beträfe (rückwirkend), kann nicht freigegeben werden – so werden frühere Ergebnisse nie unbemerkt geändert. Startseite und Übersicht weisen darauf hin, wenn für den heutigen Tag kein freigegebener Satz hinterlegt ist oder noch Entwürfe offen sind.

## Lohnarten und Anrechenbarkeit

Unter **[Lohnarten](url:lohnvorbereitung:lohnarten)** legen Sie je Bewegungsart die **Lohnartennummer im Zielsystem**, die Einheit der Übergabe (Stunden, Tage oder Euro), bei Zuschlägen den Prozentsatz und die **Anrechenbarkeit auf den Mindestlohn** fest. Jede Änderung einer Regel hebt deren fachliche Freigabe auf; ermittelt werden kann erst wieder, wenn die Regel erneut freigegeben ist (Recht *freigeben*). Bereits ermittelte und freigegebene Perioden behalten die Regel, die bei der Ermittlung galt.

Voreinstellung (Vorschlag – bitte mit Ihrem Lohnbüro abstimmen):

| Nr. | Lohnart | Einheit | Zuschlag | anrechenbar |
|---|---|---|---|---|
| 100 | Arbeitsstunden | Stunden | – | ja |
| 110 | Akkordmehrverdienst | Euro | – | ja |
| 200 | Monatsgehalt (anteilig) | Euro | – | ja |
| 300 | Nachtzuschlag | Stunden | 25 % | **nie** |
| 310 | Sonntagszuschlag | Stunden | 50 % | nein |
| 320 | Feiertagszuschlag | Stunden | 125 % | nein |
| 400–440 | Urlaub, Arbeitsunfähigkeit, Schulung/Dienstreise, Freizeitausgleich, Sonstige | Tage | – | nein |
| 500 | Prämie | Euro | – | nein |

**Nachtzuschläge sind nicht auf den Mindestlohn anrechenbar** (§ 6 Abs. 5 ArbZG, BAG 5 AZR 135/16) – das lässt sich auch nicht umstellen. Fehlzeiten fließen nicht in die Prüfung ein. Wird eine andere Zulage als anrechenbar eingestuft, ist die fachliche Begründung Pflicht. Lohnarten ohne Lohnartennummer werden angezeigt, aber nicht übergeben.

## Korrekturen und Nachberechnungen

Eine freigegebene Periode wird nie überschrieben. Ändern sich Quelldaten nachträglich, zeigt **Abgleich mit aktuellen Quelldaten** (in der Periode, Recht *freigeben*) die Differenzen je Person und Lohnart, ohne etwas zu ändern. Für eine Nachberechnung legen Sie mit Begründung eine **Korrekturversion** an (V2, V3 …), ermitteln, prüfen und geben sie frei. Erst mit dieser Freigabe wird die Vorversion als *Ersetzt* gekennzeichnet – sie bleibt mit allen Daten, Prüfsumme und bisherigen Übergaben erhalten. Die Korrekturversion zeigt ihre Differenzen zur Vorversion; die Exportdatei ist als Korrekturlieferung gekennzeichnet. Ob das Lohnbüro die vollständige neue Version oder nur die Differenz verarbeitet, stimmen Sie bitte mit ihm ab.

## Übergabe und Exportprofile

Unter **[Exportprofile](url:lohnvorbereitung:profile_liste)** konfigurieren Sie das Übergabeformat:

- **CSV**: eine Zeile je Bewegung mit Kopfzeile (Periode, Monat, Version, Korrektur, Personalnummer, Name, Lohnartennummer, Lohnart, Einheit, Menge, Betrag, optional Kostenstelle); Trennzeichen, Dezimalkomma und Zeichenkodierung einstellbar.
- **DATEV-LODAS-ähnlich**: ASCII-Importdatei mit den Abschnitten `[Allgemein]`, `[Satzbeschreibung]` und `[Bewegungsdaten]` (Abrechnungszeitraum, Bearbeitungsschlüssel, Wert, Lohnart, Personalnummer, optional Kostenstelle), Berater- und Mandantennummer sowie Bearbeitungsschlüssel für Stunden, Tage und Beträge (Voreinstellung 1, 2, 4). Das Format ist **nicht von DATEV zertifiziert** – Aufbau und Schlüssel vor dem ersten Echtbetrieb mit dem Lohnbüro abstimmen und eine Testdatei einspielen lassen.

Die Seite **Übergabe** zeigt vor dem Export genau die Zeilen, die in die Datei gehen, und die Positionen, die mangels Lohnartennummer nicht übergeben werden. Erst mit der ausdrücklichen Bestätigung wird die Datei erzeugt. Sie ist unveränderlich archiviert (Profileinstellungen, Anzahl der Zeilen, SHA-256, freigebende Person); unter **[Übergaben](url:lohnvorbereitung:uebergaben)** lässt sie sich erneut herunterladen – jeder Abruf wird protokolliert. Die Übermittlung an das Lohnbüro (E-Mail, Portal) erfolgt außerhalb des ERP.

## Rechte und Protokoll

| Recht *Lohnvorbereitung* | erlaubt |
|---|---|
| lesen | Perioden, Bewegungen und Prüfergebnisse je Person, Mindestlohnsätze, Lohnarten, manuelle Bewegungen und Exportprofile einsehen |
| anlegen | Perioden anlegen und ermitteln, manuelle Bewegungen und Mindestlohn-Entwürfe erfassen |
| ändern | Klärungsvermerke, Prüfung abschließen, Korrekturversion anlegen, Lohnarten, Exportprofile und Entwürfe pflegen |
| freigeben | Perioden, Mindestlohnsätze und Lohnart-Regeln freigeben, Übergabe freigeben und Dateien herunterladen, Abgleich mit Quelldaten, Protokoll |
| löschen | offene Perioden, Mindestlohn-Entwürfe und manuelle Bewegungen löschen |

Standardprofile: *Personalverwaltung* alle Rechte; *Leitung* lesen und freigeben; *Buchhaltung* lesen. *Nur Lesen*, *Produktion*, *Terminal*, *Betriebsrat* und alle anderen Profile haben keinen Zugriff.

Das **[Lohnprotokoll](url:lohnvorbereitung:protokoll)** verzeichnet jede Periode, Ermittlung, Prüfung, Freigabe, Korrektur, Übergabe, jeden Download und jede Änderung an Mindestlohnsätzen, Lohnarten und manuellen Bewegungen unveränderlich mit Hash-Kette – ohne Entgeltbeträge einzelner Personen. `erp_pruefen` prüft die Kette, die Prüfsummen freigegebener Sätze und Perioden sowie die SHA-256 der archivierten Exportdateien.

## Datenschutz

Lohn- und Entgeltdaten sind besonders schutzwürdige Beschäftigtendaten (Art. 88 DSGVO, § 26 BDSG). Sie stehen nicht im allgemeinen Audit-Log, sind nicht im Profil *Nur Lesen* enthalten und werden nie an externe KI-Anbieter übermittelt. Bitte die Exportdateien nur über gesicherte Wege an das Lohnbüro weitergeben.
