---
titel: Zeiterfassung & Betriebsrat (ArbZG, Datenschutz)
bereich: Produktion
modul: zeiterfassung
seiten: zeiterfassung:*
stichworte: Arbeitszeitgesetz, ArbZG, Höchstarbeitszeit, 8 Stunden, 10 Stunden, Ruhezeit, 11 Stunden, Pause, Ruhepause, Sonntagsarbeit, Feiertagsarbeit, Verstoß, Befund, Warnung, Betriebsrat, Betriebsvereinbarung, BetrVG, Mitbestimmung, Zweckbindung, Datenschutz, DSGVO, Zugriffsprotokoll, Anonymisierung, Mindestgruppe, Leistungsprofil, Leistungskontrolle, Löschfrist, Aufbewahrung, Korrekturprotokoll, Stempelzeit, Kommen, Gehen, Anwesenheit, Nachtrag, Meine Arbeitszeiten, Auskunft, GoBD
reihenfolge: 36
---
Die **Zeiterfassungs-Compliance** prüft die Stempelzeiten (Kommen/Gehen am BDE-Terminal) nach dem **Arbeitszeitgesetz**, schützt personenbezogene Zeitdaten durch **Zweckbindung** und **Zugriffsprotokoll**, wendet die **Löschfristen** der Betriebsvereinbarung an und hält jede **Korrektur** von Zeitbuchungen unveränderlich fest.

## Übersicht für Betriebsrat und Leitung
Die **[Übersicht](url:zeiterfassung:index)** zeigt die Befunde des gewählten Zeitraums **nur als Gruppenwerte** (je Lohngruppe und Regel: Anzahl Befunde und betroffene Personen) – ohne Namen oder Personalnummern.

- Gruppen mit weniger Personen als die **Mindestgruppengröße** (Betriebsvereinbarung, sonst Standard 5) werden zu „Übrige (zusammengefasst)“ zusammengelegt; ist auch diese Gruppe zu klein, wird sie nicht ausgewiesen.
- Arbeiten im Zeitraum insgesamt weniger Personen als die Mindestgruppe, gibt es **keine** Auswertung.
- **CSV für den Betriebsrat** exportiert genau diese Gruppenwerte (Semikolon, UTF-8, Excel-tauglich).
- **Jetzt prüfen** startet die ArbZG-Prüfung für einen Zeitraum (Recht „anlegen“). Automatisch läuft sie täglich als Hintergrundauftrag **ArbZG-Prüfung der Stempelzeiten** über die letzten 14 Tage.

## Geprüfte Regeln
| Regel | Grundlage | Schwere |
|---|---|---|
| Arbeitszeit über 8 Stunden | § 3 Satz 2 ArbZG | Warnung – Ausgleich auf durchschnittlich 8 h binnen 6 Monaten nötig |
| Arbeitszeit über 10 Stunden | § 3 ArbZG | Verstoß |
| Ruhezeit unter 11 Stunden zum Vortag | § 5 ArbZG | Verstoß |
| Ruhepause unter 30 min (mehr als 6 h) bzw. 45 min (mehr als 9 h) | § 4 ArbZG | Verstoß |
| Mehr als 6 Stunden ohne Pause | § 4 Satz 3 ArbZG | Verstoß |
| Arbeit an Sonntagen / Feiertagen | § 9 ArbZG | Warnung – Ausnahme (§§ 10, 13) und Ersatzruhetag (§ 11) prüfen |

So wird gerechnet: Ein Arbeitstag ist das Datum des **Kommens** (Nachtschichten zählen zum Beginntag). Lücken zwischen zwei Anwesenheiten zählen als Pause, wenn sie mindestens **15 Minuten** dauern. Offene Anwesenheiten (noch kein Gehen) werden erst nach dem Gehen geprüft. Feiertage kommen aus dem **Betriebskalender** und den gesetzlichen Feiertagen des eingestellten Bundeslands. Ist in der Betriebsvereinbarung eine **feste Pausenregelung** aktiviert, wird die gesetzliche Mindestpause pauschal abgezogen und die Pausenregeln gelten als eingehalten.

Nach einer Korrektur verschwinden **offene** Befunde, die nicht mehr zutreffen, beim nächsten Prüflauf; bereits bewertete Befunde bleiben erhalten.

## Befunde je Mitarbeiter (Zweckbindung)
Die **[Befunde](url:zeiterfassung:verstoesse)**, die Tagesübersicht eines Mitarbeiters und das **[Korrekturprotokoll](url:zeiterfassung:korrekturen)** enthalten personenbezogene Daten. Sie erfordern

1. das Recht **„lesen“ im Modul „Personenbezogene Zeitdaten“** (eigenes Recht, nicht im Recht „Zeiterfassung“ enthalten) und
2. die Angabe eines **Zwecks** vor jedem Aufruf: Arbeitszeitkontrolle, Lohnabrechnung, Klärung/Korrektur, Auskunft an den Mitarbeiter oder – nur wenn die Betriebsvereinbarung es erlaubt – Leistungsbeurteilung.

Jeder Aufruf wird mit Benutzer, Zeitpunkt, Zweck, Bereich und betroffenem Mitarbeiter im **[Zugriffsprotokoll](url:zeiterfassung:zugriffe)** festgehalten. Das Protokoll kann der Betriebsrat (Recht „lesen“ Zeiterfassung) einsehen; es ist unveränderlich.

**Bewerten:** Zu jedem Befund kann eine Stellungnahme erfasst werden – **Begründet (Ausnahme)**, z. B. Notfall nach § 14 ArbZG, oder **Erledigt** mit der ergriffenen Maßnahme (Recht „aendern“). Eine Stellungnahme ist Pflicht; der Befund selbst bleibt bestehen.

## Korrekturen und Nachträge
Kommen/Gehen-Zeiten korrigieren oder nachtragen Sie in der Tagesübersicht des Mitarbeiters (Rechte **„BDE ändern“** und **„Personenbezogene Zeitdaten lesen“**); Auftragsstempelungen wie bisher in der Produktion. Jede Korrektur verlangt einen **Grund** und wird mit Vorher/Nachher, Benutzer und Zeitpunkt im Korrekturprotokoll gespeichert. Die Einträge sind über eine **Prüfsummen-Kette** verbunden und auf Datenbankebene gegen Ändern und Löschen geschützt (GoBD). **Kette prüfen** im Korrekturprotokoll bzw. `erp_pruefen` meldet jede Manipulation.

## Meine Arbeitszeiten
Unter **[Meine Arbeitszeiten](url:zeiterfassung:meine_zeiten)** (Seitenmenü, für jeden angemeldeten Benutzer) sehen Mitarbeiter mit verknüpftem Personalstamm ihre eigenen Arbeitstage mit Beginn, Ende, Arbeitszeit, Pausen und Hinweisen sowie alle Korrekturen an ihren Zeitbuchungen (Auskunft nach Art. 15 DSGVO). Ein Zweck oder Zusatzrecht ist dafür nicht nötig. Am Terminal erscheinen nach dem Kommen/Gehen Hinweise zu kurzer Ruhezeit oder langer Arbeitszeit (abschaltbar in der Betriebsvereinbarung) – eine Buchung wird dadurch nie verhindert.

## Betriebsvereinbarung
Unter **[Betriebsvereinbarungen](url:zeiterfassung:vereinbarungen)** hinterlegen Sie die mit dem Betriebsrat vereinbarten Regeln:

| Feld | Bedeutung |
|---|---|
| Gültig ab / bis | Zeitraum; leer = unbefristet |
| Leistungsprofile zulässig | Nur dann ist der Leistungsgrad-Verlauf je Mitarbeiter abrufbar (§ 87 Abs. 1 Nr. 6 BetrVG) |
| Warnungen am Terminal | Hinweise zu Ruhezeit/Arbeitszeit beim Stempeln |
| Feste Pausenregelung | Pausen werden pauschal abgezogen statt gestempelt |
| Mindestgruppengröße | Anonymisierung der Gruppenauswertung (mindestens 2) |
| Aufbewahrungsfristen | Monate für Anwesenheiten (mind. 24, § 16 Abs. 2 ArbZG), Befunde, Zugriffs- und Korrekturprotokoll; 0 = keine Löschung |

Eine Vereinbarung wird als **Entwurf** angelegt und mit **In Kraft setzen** (Recht „freigeben“) wirksam; eine bisher gültige endet dabei automatisch. In Kraft gesetzte Vereinbarungen sind **unveränderlich** – für Änderungen legen Sie mit **Neue Fassung** einen Entwurf mit den bisherigen Werten an. Ohne gültige Vereinbarung gilt: keine Leistungsprofile, keine automatische Löschung, Mindestgruppe 5, Terminal-Hinweise an.

## Löschfristen
Der Hintergrundauftrag **Löschfristen Zeitdaten** löscht täglich abgeschlossene Anwesenheiten, Befunde, Zugriffs- und Korrekturprotokoll, deren Aufbewahrungsfrist abgelaufen ist. **[Löschläufe](url:zeiterfassung:loeschlaeufe)** zeigt die Stichtage, eine **Vorschau** der betroffenen Anzahl und den Nachweis jedes Laufs (nur Anzahlen, keine Personendaten). Auftragsstempelungen bleiben als Kalkulations- und Lohngrundlage erhalten. Ohne gültige Betriebsvereinbarung wird nichts gelöscht.

## Rechte
- Modul **Zeiterfassung**: „lesen“ = Übersicht, CSV, Vereinbarungen, Protokolle; „anlegen“ = Prüflauf starten, Entwurf anlegen; „aendern“ = Entwürfe bearbeiten, Befunde bewerten; „freigeben“ = Vereinbarung in Kraft setzen/beenden; „loeschen“ = Entwürfe löschen, Löschlauf starten.
- Modul **Personenbezogene Zeitdaten**: „lesen“ = Befunde je Mitarbeiter, Tagesübersicht, Korrekturprotokoll, Leistungsprofil (jeweils mit Zweck und Protokoll).
- Profil **Betriebsrat**: nur „lesen“ Zeiterfassung – also Gruppenwerte, Vereinbarungen und Protokolle, keine Einzeldaten.
