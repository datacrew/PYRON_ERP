---
titel: Szenarioplanung – Was-wäre-wenn für die Fertigung
bereich: Produktion
modul: szenarioplanung
seiten: szenarioplanung:*
stichworte: Szenarioplanung, Szenario, Simulation, Was-wäre-wenn, Annahme, Materialverspätung, Lieferverzug, verspätetes Material, Bestellung, Liefertermin, Zusatzschicht, Sonderschicht, Überstunden, Maschinenausfall, Ausfall, Störung, Kapazität, Auslastung, Engpass, Endtermin, gefährdet, Verschiebung, Basis, Vergleich, Entscheidung, Entscheidungsgrundlage, abschließen, verwerfen, kopieren
reihenfolge: 54
---
Die **Szenarioplanung** zeigt, was mit den offenen Fertigungsaufträgen passiert, wenn **Material später kommt**,
eine **Zusatzschicht** gefahren wird oder eine **Maschine ausfällt** – bevor Sie etwas entscheiden.

> **Alles hier ist eine Simulation.** Jede Seite trägt das gelbe Banner „SIMULATION“. Szenarien ändern **keine**
> Termine, Belegungen, Ausfallzeiten, Schichtmodelle, Bestellungen oder Buchungen. Beschlossene Maßnahmen setzen Sie
> anschließend wie gewohnt in den Fachmodulen um (z. B. Ausfallzeit in der [Kapazitätsplanung](hilfe:kapazitaet),
> Liefertermin im [Einkauf](hilfe:einkauf)).

## Szenario anlegen

1. **Neues Szenario**: Bezeichnung, Fragestellung und **Betrachtungszeitraum** angeben (vorbelegt: vier Wochen ab
   heute). Der Zeitraum bestimmt, für welche Tage die Auslastung verglichen wird – simuliert werden immer **alle**
   offenen Fertigungsaufträge.
2. **Annahmen** ergänzen (beliebig kombinierbar, höchstens 50):

| Annahme | Angaben | Wirkung in der Simulation |
|---|---|---|
| Materialverspätung | Material, Verzug in Kalendertagen, optional *nur Bestellung* | Liefertermine der offenen Bestellungen (bzw. nur der gewählten) verschieben sich; Aufträge, deren Bedarf erst durch diese Lieferung gedeckt ist, starten frühestens dann |
| Zusatzschicht | Arbeitsplatz (leer = alle aktiven), Zeitraum, zusätzliche Stunden je Tag | mehr Kapazität – auch an sonst freien Tagen |
| Maschinenausfall | Arbeitsplatz, Zeitraum, Stunden je Tag (leer = ganztägig) | weniger bzw. keine Kapazität |

3. **Simulation rechnen**.

## Ergebnis lesen

Ein **Simulationslauf** rechnet die offenen Aufträge zweimal nach denselben Regeln wie die Neuplanung der
Kapazitätsplanung: als **Basis** (heutiger Stand) und als **Szenario** (mit Ihren Annahmen). So sehen Sie nur die
Wirkung der Annahmen.

- **Kennzahlen**: simulierte Aufträge, später bzw. früher fertig, **neu gefährdete Endtermine**, nicht mehr
  gefährdete Endtermine und die größte Verschiebung in Tagen.
- **Aufträge**: Ende in Basis und Szenario, Verschiebung, Endtermin gefährdet und **Grund** (z. B. „Material … erst
  ab …“, „Kapazitätsannahme an DR-1“ oder „Folgeeffekt“, wenn ein Auftrag nur verdrängt wurde). Standardmäßig nur
  geänderte Aufträge – **Alle** zeigt die vollständige Liste.
- **Arbeitsplätze**: Kapazität, Last und Auslastung im Betrachtungszeitraum (über 85 % hoch, über 100 % überlastet).
- **Datenhinweise**: z. B. Aufträge ohne Endtermin oder ohne Arbeitsplatz, Material ohne Deckung oder Bestellungen
  ohne Liefertermin – sie schränken die Aussagekraft ein.

Die Basis ist selbst eine Simulation und kann vom aktuellen Plan in der Kapazitätsplanung abweichen, etwa wenn dort
länger nicht neu geplant wurde. Jeder Lauf bleibt unverändert gespeichert. Ändern Sie danach Annahmen oder Zeitraum,
erscheint „Annahmen seitdem geändert“ – rechnen Sie dann neu.

## Entscheiden

- **Abschließen** (Recht *freigeben*): Entscheidung bzw. Ergebnis eintragen; der aktuelle Lauf wird zur
  **Entscheidungsgrundlage**. Ein abgeschlossenes Szenario ist unveränderlich.
- **Verwerfen** (optional mit Grund) – ein verworfenes Szenario lässt sich **wieder öffnen**.
- **Kopieren** legt einen neuen Entwurf mit denselben Annahmen an, auch aus abgeschlossenen Szenarien – so lassen
  sich Varianten vergleichen.

Szenarien werden nie gelöscht. Das **Protokoll** zeigt, wer wann Annahmen geändert, gerechnet, abgeschlossen oder
verworfen hat.

## Grenzen

- Geplant wird vorwärts mit begrenzter Kapazität in der Reihenfolge der Neuplanung (Endtermin, Starttermin, Nummer).
- Material berücksichtigt freien Bestand und offene Bestellungen; Unteraufträge und Reservierungen nicht.
- Zusatzschichten zählen als Stunden je Tag – ohne Prüfung von Personal, Qualifikationen oder Schichtplan.
- Szenarien werden nicht in den Plan übernommen.

## Rechte

| Recht | Bedeutung |
|---|---|
| Szenarioplanung – lesen | Szenarien, Annahmen, Ergebnisse und Protokoll ansehen |
| Szenarioplanung – ändern | Szenarien anlegen, kopieren und bearbeiten, Annahmen pflegen, Simulation rechnen |
| Szenarioplanung – freigeben | Szenarien abschließen, verwerfen und wieder öffnen |
