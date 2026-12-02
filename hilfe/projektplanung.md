---
titel: Projektplanung
bereich: Produktion
modul: projekte
seiten: projekte:*
stichworte: Projekt, Projektplanung, Projektleitung, Phase, Arbeitspaket, Meilenstein, Gantt, Zeitplan, Balkenplan, Fortschritt, Vorgänger, Verschieben, Budget, Ist, Obligo, Plan/Ist, Kostenart, Stunden, Stundensatz, Projektbuchung, Storno, Kundenauftrag, Deckungsbeitrag, Ampel, Abschluss
reihenfolge: 78
---
Die Projektplanung bündelt Termine und Kosten eines Vorhabens – z. B. eines Kundenprojekts mit Konstruktion, Fertigung und Montage oder eines internen Vorhabens. Projekte bestehen aus **Phasen** (Arbeitspaketen) und **Meilensteinen**, werden als **Gantt-Diagramm** dargestellt und vergleichen das **Budget je Kostenart** laufend mit den **Ist-Kosten** aus Einkauf, Finanzbuchhaltung und Produktion.

## Projekt anlegen
Unter **[Projekte](url:projekte:index) → Neues Projekt** erfassen Sie Titel, Laufzeit (Start und geplantes Ende), optional Kunde, **Kundenauftrag**, Kostenstelle und Projektleitung sowie das Budget getrennt nach **Material**, **Fremdleistung**, **Personal** und **Sonstiges** (netto). Die Projektnummer (PRJ-…) vergibt das System.

Mit einem Kundenauftrag wird der Kunde automatisch übernommen, der **Auftragswert** angezeigt (Deckungsbeitrag = Auftragswert − Ist) und die Fertigungsaufträge der Auftragspositionen fließen automatisch in die Ist-Kosten ein. Ein Auftrag gehört höchstens zu einem Projekt.

## Phasen und Meilensteine
- **Phasen** haben einen Zeitraum innerhalb der Projektlaufzeit, einen Fortschritt (0–100 %) und optional einen **Vorgänger**: dann beginnt die Phase frühestens am Ende des Vorgängers (Ende-Anfang-Beziehung). Zirkuläre Abhängigkeiten werden abgelehnt.
- **Meilensteine** sind Stichtage, optional einer Phase zugeordnet. Mit **Erreicht** melden Sie sie (Datum heute, Verzug wird protokolliert). Ein irrtümlich gemeldeter Meilenstein kann mit Begründung wieder geöffnet werden.
- **Verschieben** verschiebt das ganze Projekt mit allen Phasen und offenen Meilensteinen um eine Anzahl Tage (negativ = früher) – praktisch, wenn sich der Starttermin ändert.

Der **Projektfortschritt** ist der nach Dauer gewichtete Mittelwert der Phasen. Daneben steht der zeitliche **Plan-Fortschritt** (Anteil der verstrichenen Laufzeit).

## Gantt-Ansicht
Die Projektseite zeigt den Zeitplan: oben der Projektbalken, darunter die Phasen; der dunkle Anteil eines Balkens ist der Fortschritt, Rauten sind Meilensteine (grün = erreicht, rot = überfällig), die rote Linie ist heute. Unter **[Gantt (Portfolio)](url:projekte:gantt)** sehen Sie alle gefilterten Projekte nebeneinander – die Balkenfarbe entspricht der Terminampel.

Das Diagramm passt sich der Bildschirmbreite an (Wochen, Monate oder Quartale je nach Zeitraum). Auf dem Smartphone steht die Bezeichnung über dem Balken; es muss nicht seitlich gescrollt werden.

## Budget vs. Ist
| Quelle | Ist | Obligo |
|---|---|---|
| Zugeordnete **Bestellung** | nicht stornierte Eingangsrechnungen zur Bestellung | Bestellwert abzüglich berechneter Rechnungen (bestellt/geliefert) |
| Zugeordnete **Eingangsrechnung** (ohne Bestellbezug) | Rechnungsbetrag netto | – |
| **Fertigungsauftrag** (zugeordnet oder aus dem Kundenauftrag) | Material = Entnahmen; Personal = Lohn + Arbeitsplatzkosten der Stempelzeiten | – |
| **Projektbuchung** | Betrag bzw. Stunden × Stundensatz | – |

Belege ordnen Sie auf der Projektseite mit **Beleg zuordnen** zu (Belegnummer, die Eingabe schlägt offene Belege vor). Ein Beleg kann nur einem Projekt zugeordnet sein; eine Rechnung, deren Bestellung bereits zugeordnet ist, wird nicht doppelt gezählt.

**Projektbuchungen** erfassen Kosten ohne Beleg im ERP (z. B. Reisekosten) oder **Stunden**: ohne Betrag rechnet das System Stunden × Stundensatz des Projekts (leer = Standard `ERP_PROJEKTE_STUNDENSATZ`, Vorgabe 65 €). Buchungen sind unveränderlich; Korrekturen erfolgen per **Storno** (Gegenbuchung mit Grund).

Die **Budgetampel** wird gelb, sobald Ist + Obligo die Warnschwelle erreichen (`ERP_PROJEKTE_BUDGET_WARNUNG_PROZENT`, Vorgabe 90 %), und rot ab 100 %. Die **Terminampel** ist rot bei überfälligen Meilensteinen oder überschrittenem Endtermin, gelb bei mehr als 15 Prozentpunkten Rückstand gegenüber dem Plan-Fortschritt.

## Status und Abschluss
1. **Geplant** – Budget mit Änderungsrecht frei änderbar.
2. **Aktiv** (Projekt starten) – Budgetänderungen nur noch mit Freigaberecht, jede Änderung wird mit alt/neu protokolliert. **Pausieren** (mit Grund) und **Fortsetzen** sind jederzeit möglich.
3. **Abgeschlossen** – erst, wenn alle Meilensteine erreicht oder entfernt sind. Budget, Ist, Obligo und Stunden werden im Protokoll **festgeschrieben**; danach sind keine Änderungen mehr möglich.
4. **Abgebrochen** – mit Grund. Abgeschlossene und abgebrochene Projekte lassen sich mit Begründung **wieder aufnehmen**.

Alle Änderungen stehen im unveränderlichen **Protokoll** der Projektseite (GoBD: Protokoll und Buchungen sind in der Datenbank gegen Änderung und Löschung geschützt).

## Rechte
| Recht | erlaubt |
|---|---|
| Lesen | Projekte, Gantt, Budget vs. Ist und Protokoll ansehen |
| Anlegen | Projekte anlegen |
| Ändern | Projekte, Phasen und Meilensteine bearbeiten, Belege zuordnen, Kosten/Stunden buchen, starten, pausieren, fortsetzen, verschieben |
| Freigeben | Budget nach dem Start ändern, abschließen, abbrechen, wiederaufnehmen |
| Löschen | Buchungen stornieren, Zuordnungen lösen, Phasen und Meilensteine entfernen |

## Auswertungen und Schnittstelle
- Dashboard-Kachel **Projekte**: offene Projekte mit Termin- und Budgetampel, überfällige Meilensteine.
- Bericht *Projekte Budget vs. Ist* unter [Berichte](url:reporting:index) – mit Export nach Excel.
- REST-API unter `/api/v1/projekte/` (Projekte mit Kennzahlen und Workflow, Phasen, Meilensteine, Zuordnungen, Buchungen mit Storno).
