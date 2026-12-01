---
titel: Forecasting und Bestellvorschläge
bereich: Einkauf
modul: einkauf
seiten: einkauf:disposition, einkauf:disposition_vorschlag, einkauf:prognoselauf, einkauf:prognose_liste, einkauf:prognose_artikel
stichworte: Prognose, Forecast, Absatzprognose, Verbrauchsprognose, gleitender Durchschnitt, exponentielle Glättung, Saison, Saisonfaktor, MAPE, Prognosegüte, Disposition, Bestellvorschlag, Sicherheitsbestand, Meldebestand, Wiederbeschaffungszeit, WBZ, Losgröße, Mindestmenge, Reichweite, kritisch
reihenfolge: 22
---
Die Disposition schätzt den künftigen Verbrauch je Artikel aus der Vergangenheit und schlägt vor, **was**, **wie viel**, **bei wem** und **bis wann** bestellt werden sollte. Sie entscheiden, welche Vorschläge als Bestellentwurf übernommen werden.

## Ablauf in Kürze
1. **[Prognoselauf starten](url:einkauf:disposition)** – oder automatisch über den Zeitplan *Prognoselauf & Bestellvorschläge* (siehe [Hintergrundaufträge](hilfe:jobs)).
2. Die **[Bestellvorschläge](url:einkauf:disposition)** prüfen: Begründung lesen, bei Bedarf Menge, Lieferant oder Preis **ändern**.
3. Passende Vorschläge markieren und **übernehmen** – je Lieferant entsteht ein **Bestellentwurf**.
4. Den Entwurf im Einkauf kontrollieren und **freigeben**; erst dabei erhält die Bestellung ihre Nummer.

Nicht gewünschte Vorschläge **verwerfen** (mit Grund). Der Artikel wird danach einige Tage (Standard 7) nicht erneut vorgeschlagen.

## Prognose
Grundlage ist der **Monatsverbrauch** der letzten 24 Monate aus den Lagerbewegungen: Abgänge durch Lieferscheine und Produktion, abzüglich Lieferschein-Stornos. Inventurdifferenzen und Umlagerungen zählen nicht als Verbrauch.

| Verfahren | Rechnung | Geeignet für |
|---|---|---|
| **Gleitender Durchschnitt** | Mittelwert der letzten *n* Monate (Standard 3) | gleichmäßigen Verbrauch |
| **Exponentielle Glättung** | jüngere Monate zählen stärker (Glättungsfaktor α, Standard 0,3) | Verbrauch mit langsamen Änderungen |
| **Saison** | exponentielle Glättung des bereinigten Verbrauchs × Saisonfaktor des Kalendermonats | wiederkehrende Jahresmuster (mind. 24 Monate Historie nötig) |
| **Automatisch** (Standard) | das Verfahren mit dem kleinsten MAPE wird genommen | die meisten Artikel |

**MAPE** (mittlerer absoluter Prozentfehler) misst die Prognosegüte: Jedes Verfahren „sagt“ die letzten 12 Monate jeweils aus den Vormonaten voraus, die Abweichung zum Ist wird gemittelt. Kleiner ist besser; unter 20 % gilt als gut, über 50 % als unsicher. Monate ohne Verbrauch fließen nicht in den MAPE ein.

Unter **[Prognosen](url:einkauf:prognose_liste)** sehen Sie alle Artikel mit Verfahren, MAPE und Monatsbedarf. Ein Klick auf den Artikel öffnet die **Prognose je Artikel** mit Diagramm (Ist und Prognose), MAPE je Verfahren und der Einstellung:
- **Verfahren** fest wählen oder *Automatisch*,
- **Perioden** für den gleitenden Durchschnitt, **α** für die Glättung,
- **In der Disposition berücksichtigen** – abschalten für Auslaufartikel oder Artikel, die Sie manuell disponieren.

Die Vorschau rechnet sofort neu; die gespeicherte Prognose ändert sich erst beim nächsten Prognoselauf.

## So entsteht ein Bestellvorschlag
Für jeden Lagerartikel (ohne Eigenfertigung – diese plant die [Produktion](hilfe:produktion)) wird gerechnet:

- **Verfügbar** = freier Bestand − Reservierungen aus offenen Kundenaufträgen − Materialbedarf offener Fertigungsaufträge − Stücklistenbedarf noch nicht eingeplanter Aufträge für Eigenfertigung + offene Bestellmengen (auch Entwürfe).
- **Bestellpunkt** = größerer Wert aus Meldebestand und *Sicherheitsbestand + Tagesbedarf × Wiederbeschaffungszeit*.
- Liegt *Verfügbar* auf oder unter dem Bestellpunkt, wird bis zum **Zielbestand** = *Sicherheitsbestand + Tagesbedarf × (Wiederbeschaffungszeit + Reichweite)* aufgefüllt (Reichweite Standard 30 Tage, mindestens bis zum Meldebestand).
- Die Menge wird auf **Bestellmenge (Losgröße)**, **Mindestmenge** des Lieferanten und **Verpackungseinheit** angehoben bzw. gerundet.
- **Kritisch** ist ein Vorschlag, wenn *Verfügbar* bereits unter dem Sicherheitsbestand liegt – solche Vorschläge stehen oben und sind rot markiert.

Die Werte kommen aus den **Lagerdaten des Artikels** (Melde-, Sicherheitsbestand, Bestellmenge, Wiederbeschaffungszeit, bevorzugter Lieferant) und aus dem [Lieferantenkatalog](hilfe:lieferantenkatalog) (Hauptlieferant, Staffelpreis, Mindestmenge, Verpackungseinheit, Lieferzeit). Ist keine Wiederbeschaffungszeit gepflegt, gilt die Lieferzeit aus dem Katalog.

Jeder Vorschlag zeigt diese Rechnung als **Begründung** in Klartext; die Detailseite listet zusätzlich alle Rechenwerte und das Protokoll.

## Ändern, übernehmen, verwerfen
- **Ändern** (Recht *Ändern* im Einkauf): Menge, Lieferant und Einzelpreis. Bei Lieferantenwechsel wird der Katalogpreis des neuen Lieferanten gezogen. Geänderte Vorschläge bleiben bei späteren Prognoseläufen unangetastet.
- **Übernehmen** (Recht *Anlegen* im Einkauf): Je Lieferant entsteht **ein** Bestellentwurf mit allen markierten Positionen. Vorschläge ohne Lieferant werden übersprungen und gemeldet.
- **Verwerfen** (Recht *Ändern*): nur mit Grund.

Jede Aktion wird **unveränderbar protokolliert** (wer, wann, vorher/nachher, Bestellentwurf). Benutzer mit reinem Leserecht sehen Vorschläge und Prognosen, können aber nichts ändern.

## Prognoselauf
- Ein Lauf berechnet Prognosen und ersetzt alle **offenen, unbearbeiteten** Vorschläge. Geänderte, übernommene und kürzlich verworfene bleiben erhalten.
- Bei vielen Artikeln (Standard ab 200) läuft er im Hintergrund; das Ergebnis steht unter [Meine Aufträge](url:jobs:meine).
- Täglich automatisch: unter [Zeitpläne](url:jobs:zeitplaene) den Zeitplan *Prognoselauf & Bestellvorschläge* aktivieren (Recht Verwaltung).

## Dashboard
Das Widget **Bestellvorschläge** zeigt die Anzahl offener und kritischer Vorschläge sowie die dringendsten Artikel. Fügen Sie es über *Dashboard anpassen* hinzu; für das Profil *Sachbearbeiter Einkauf* ist es Standard.

> Die Prognose ist ein Hilfsmittel, keine Garantie: Neue Artikel ohne Historie werden nur über Melde- und Sicherheitsbestand sowie konkrete Auftragsbedarfe disponiert. Prüfen Sie Vorschläge mit hohem MAPE besonders sorgfältig.
