---
titel: Energie & Medien – Verbrauch erfassen und zuordnen
bereich: Produktion
modul: energie
seiten: energie:*
stichworte: Energie, Energieverbrauch, Medien, Medienverbrauch, Strom, Gas, Erdgas, Wasser, Druckluft, Wärme, Fernwärme, Stickstoff, kWh, m³, Nm³, Zähler, Zählerstand, Ablesung, Messstelle, Messgerät, Versorgerrechnung, Rechnung, Schätzung, geschätzt, Berechnung, Nennleistung, Laufzeit, Lastfaktor, Umrechnungsfaktor, Zuordnung, Aufteilung, Vorgabezeit, Gutmenge, Fertigungsauftrag, Arbeitsplatz, Anlage, Verbrauch je Stück, Verrechnungspreis, Storno, Nachhaltigkeit, CO2
reihenfolge: 55
---
Unter **Energie & Medien** erfassen Sie den Verbrauch von Strom, Gas, Wasser, Druckluft, Wärme und weiteren
Medien – **je Fertigungsauftrag, Arbeitsplatz oder Anlage**. Jede Erfassung hält fest, **in welcher Einheit**,
**woher der Wert stammt** (Datenquelle) und **wie er zugeordnet wurde** (Zuordnungsmethode). **Schätzungen** sind
immer als solche gekennzeichnet (gelbes Schild „Schätzung“) und nennen ihre Grundlage.

> Erfasste Werte sind **unveränderlich**. Ist etwas falsch, **stornieren** Sie die Erfassung mit Grund und erfassen
> sie neu. So bleibt jeder Wert nachvollziehbar. Es entstehen keine Buchungen.

## Verbrauch erfassen

Über **Erfassen** wählen Sie eine von drei Arten:

| Art | Angaben | Datenquelle | Schätzung? |
|---|---|---|---|
| Verbrauch erfassen (Menge) | Medium, Menge, Datenquelle *mobiles Messgerät*, *Versorgerrechnung* oder *Schätzung* | wie gewählt | bei *Schätzung* immer; sonst, wenn „Wert ist geschätzt“ angehakt ist (z. B. Abschlagsrechnung) |
| Zählerstand ablesen | Messstelle, neuer Stand (alter Stand nur bei der ersten Ablesung) | Zählerablesung | nein |
| Aus Nennleistung berechnen | Medium in kWh/MWh, Nennleistung (kW), Laufzeit (h), Lastfaktor (%) | Berechnung | **immer** – die Formel wird als Grundlage gespeichert |

Immer anzugeben sind der **Zeitraum** (von – bis, nicht in der Zukunft) und mindestens ein **Bezug**:
Fertigungsauftrag, Arbeitsplatz oder Anlage. Bei einer Zählerablesung übernimmt das ERP den Bezug der Messstelle,
wenn Sie keinen eigenen wählen. Bei Schätzungen ist eine **Grundlage** Pflicht, z. B. „Vorjahreswert“,
„Typenschild“, „Vergleichsmaschine“.

**Zählerablesung:** Verbrauch = (neuer Stand − alter Stand) × Umrechnungsfaktor der Messstelle. Der alte Stand und
der Beginn des Zeitraums werden aus der letzten Ablesung übernommen. Weicht ein eingegebener alter Stand davon ab
(z. B. Zählertausch), erscheint ein Hinweis – begründen Sie das in der Bemerkung.

**Doppelerfassung:** Gibt es für denselben Bezug und dasselbe Medium bereits eine Erfassung mit überlappendem
Zeitraum, weist das ERP darauf hin. Das ist zulässig (z. B. Haupt- und Unterzähler), sonst eine davon stornieren.

## Auf Fertigungsaufträge aufteilen

Verbrauch, der an einem **Arbeitsplatz** oder einer **Anlage** gemessen wurde, lässt sich auf die Aufträge verteilen:
Erfassung öffnen → **Auf Aufträge aufteilen**.

- **Nach Vorgabezeit**: Das ERP schlägt alle Aufträge mit Rückmeldungen am Arbeitsplatz im Zeitraum vor, mit
  Vorgabezeit in Stunden (Rüstzeit + Stückzeit × Gutmenge). Die **gesamte** Menge wird anteilig verteilt.
- **Nach Gutmenge**: wie oben, mit der Gutmenge als Schlüssel.
- **Manuell**: Sie tragen die Menge je Auftrag selbst ein; die Summe darf den noch nicht aufgeteilten Rest nicht
  übersteigen. Mehrere manuelle Schritte sind möglich.

Aufteilungen erhalten eigene Nummern, übernehmen Datenquelle und Schätzkennzeichen und verweisen auf die
Quellerfassung. In Summen zählt der Verbrauch **nicht doppelt**. Wird die Quellerfassung storniert, werden ihre
Aufteilungen mit storniert; eine einzelne Aufteilung zu stornieren gibt ihren Anteil wieder frei.

## Auswertung

Die **Auswertung** zeigt für einen Zeitraum (Erfassungen zählen nach ihrem Ende „bis“):

- **je Medium**: Gesamtverbrauch, davon gemessen und geschätzt, **Schätzanteil** in %, davon auf Aufträge
  aufgeteilt und – wenn beim Medium ein Verrechnungspreis hinterlegt ist – Kosten als Richtwert,
- **je Arbeitsplatz** und **je Anlage**,
- **je Fertigungsauftrag** (direkt erfasst und aufgeteilt) mit **Verbrauch je Gutstück**.

Die Sichten lassen sich nicht addieren: eine Erfassung mit Auftrag und Arbeitsplatz erscheint in beiden.

## Medien und Messstellen

- **Medien** (Recht *ändern*): Code, Bezeichnung, **Einheit**, optional Verrechnungspreis. Ausgeliefert werden Strom
  (kWh), Erdgas (m³), Wasser (m³), Druckluft (Nm³) und Wärme (kWh). Code und Einheit sind nach der ersten Erfassung
  fest; nicht mehr benötigte Medien deaktivieren.
- **Messstellen** (Recht *ändern*): Zähler mit Zählernummer, Medium, Bezug (Arbeitsplatz/Anlage), Einbauort und
  **Umrechnungsfaktor** (z. B. Wandlerfaktor; Gas in kWh: Brennwert × Zustandszahl). Medium und Faktor sind nach der
  ersten Erfassung fest – bei Zählertausch eine neue Messstelle anlegen. Das Feld *externe Kennung* ist für eine
  spätere automatische Messwertübernahme vorgesehen.

Das **Protokoll** zeigt, wer wann erfasst, aufgeteilt, storniert oder Medien und Messstellen geändert hat.

## Grenzen

- Messwerte werden noch **manuell** erfasst; die automatische Übernahme (z. B. aus MES/OPC UA) ist vorgesehen.
- Zeiträume werden nicht auf Monate verteilt – eine Erfassung zählt vollständig zum Monat ihres Endes.
- Keine Buchung in der Finanzbuchhaltung und keine Übernahme in die Nachkalkulation; Kosten sind ein Richtwert.

## Rechte

| Recht | Bedeutung |
|---|---|
| Energie & Medien – lesen | Erfassungen, Auswertung, Medien, Messstellen und Protokoll ansehen |
| Energie & Medien – anlegen | Verbrauch erfassen und auf Aufträge aufteilen |
| Energie & Medien – ändern | Medien und Messstellen pflegen |
| Energie & Medien – löschen | Erfassungen stornieren (mit Grund) |
