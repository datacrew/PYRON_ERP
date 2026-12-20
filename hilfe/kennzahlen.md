---
titel: Kennzahlen – Auftragsfortschritt, Ausschussquote, Termintreue, Durchlaufzeit
bereich: Produktion
modul: kennzahlen
seiten: kennzahlen:*
stichworte: Kennzahlen, KPI, Kennzahlenbibliothek, Auftragsfortschritt, Fortschritt, Ausschussquote, Ausschuss, Termintreue, Liefertreue, Durchlaufzeit, Datenstand, veraltet, zu wenig Daten, Mindestdatenbasis, Probeberechnung, Arbeitsplatz, Produktionslinie, Dashboard, Cockpit
reihenfolge: 39
---
Unter **Kennzahlen** finden Sie alle zentral definierten Produktionskennzahlen. Dieselben Zahlen verwenden Management-Cockpit, Berichte und künftige Dashboards. So zeigt jede Stelle im ERP bei gleichen Filtern denselben Wert.

## Die Seite im Überblick

- **Probeberechnung:** Mit den Filtern oben rechnen Sie alle Kennzahlen sofort neu aus.
- **Ergebnis:** Je Kennzahl sehen Sie den Wert, den Status, den Datenstand, die Datenbasis und Hinweise.
- **Definitionen:** Darunter steht für jede Kennzahl, *wie* sie gerechnet wird: Formel, Datenquelle, unterstützte Filter, Mindestdatenbasis und Aktualität.

## Filter

| Filter | Bedeutung | Ohne Angabe |
|---|---|---|
| **Von / Bis** | Zeitraum, beide Tage einschließlich | die letzten 30 Tage bis zum Stichtag |
| **Stichtag** | Bezugstag. Der Zeitraum endet höchstens am Stichtag; „veraltet“ wird ab hier gerechnet. | heute |
| **Arbeitsplatz** | Produktionslinie bzw. Arbeitsplatz der Arbeitsgänge | alle |
| **Artikel** | Erzeugnis des Fertigungsauftrags | alle |
| **Fertigungsauftrag** | genau ein Auftrag | alle |

Ein Zeitraum darf höchstens zwei Jahre umfassen. Ungültige Eingaben werden rot markiert, und es wird nichts berechnet.

## Status eines Ergebnisses

| Status | Bedeutung | Wert |
|---|---|---|
| **gültig** | Genug aktuelle Daten vorhanden. | wird angezeigt |
| **zu wenig Daten** | Die Mindestdatenbasis ist nicht erreicht, z. B. weniger als 3 abgeschlossene Aufträge für die Termintreue. | „–“, **nie 0** |
| **veraltet** | Der jüngste einbezogene Datensatz ist älter als erlaubt, z. B. die letzte Rückmeldung liegt mehr als 7 Tage vor dem Zeitraumende. | wird angezeigt, aber gelb markiert |
| **Fehler** | Die Berechnung ist fehlgeschlagen. Der Fehler wird protokolliert; bitte die Administration informieren. | „–“ |

Der **Datenstand** ist der Zeitpunkt des jüngsten Datensatzes, der in die Kennzahl eingeflossen ist. Die **Datenbasis** gibt an, wie viele Datensätze das waren.

## Die Kennzahlen

| Kennzahl | Formel | Datenquelle |
|---|---|---|
| **Auftragsfortschritt** | Mittelwert über die offenen Aufträge von min(Gutmenge ÷ Auftragsmenge × 100; 100) | Fertigungsaufträge (freigegeben, in Arbeit, teilgefertigt). Es handelt sich um eine Momentaufnahme; Zeitraum und Stichtag wirken nicht. |
| **Ausschussquote** | Ausschuss ÷ (Gutmenge + Ausschuss) × 100; Nacharbeit zählt nicht | Rückmeldungen im Zeitraum, wie im Bericht „Ausschussquote“ und im Cockpit |
| **Termintreue** | Aufträge mit Abschluss ≤ Endtermin ÷ abgeschlossene Aufträge mit Endtermin × 100 | Im Zeitraum abgeschlossene Fertigungsaufträge. Aufträge ohne Endtermin werden nicht bewertet. |
| **Durchlaufzeit** | Mittelwert (Abschluss − Freigabe) in Kalendertagen | Im Zeitraum abgeschlossene Fertigungsaufträge mit Freigabedatum |

Mit Auftragsfilter zeigt der **Auftragsfortschritt** genau diesen Auftrag, auch wenn er schon abgeschlossen ist. Der Wert entspricht dem Fortschrittsbalken am Fertigungsauftrag.

## Datenschutz

Die Kennzahlen werten **keine einzelnen Mitarbeiter** aus. Personenbezogene Auswertungen bleiben in Akkord und Zeiterfassung und erfordern dort eigene Rechte. Dazu gehört zum Beispiel der Leistungsgrad je Mitarbeiter.

## Rechte

Für die Seite und die REST-Schnittstelle `/api/v1/kennzahlen/` brauchen Sie das Recht **Kennzahlen – lesen**. In den Standardprofilen haben es Leitung, Produktion, Fertigungsleitung, Qualitätsbeauftragter, Arbeitsvorbereitung, Buchhaltung, „Nur Lesen“ und Administrator.
