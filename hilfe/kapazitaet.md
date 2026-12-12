---
titel: Kapazitäts- und Ressourcenplanung
bereich: Produktion
modul: produktion
seiten: produktion:kapazitaet, produktion:neuplanung, produktion:plantafel, produktion:umplanen, produktion:terminieren, produktion:betriebskalender, produktion:feiertage_uebernehmen, produktion:schichtmodell_*, produktion:kalendereintrag_*, produktion:ausfallzeit_*
stichworte: Kapazität, Auslastung, Terminierung, vorwärts, rückwärts, Plantafel, Gantt, Umplanen, Schichtmodell, Schicht, Feiertag, Betriebskalender, Betriebsruhe, Ausfallzeit, Wartung, Überlast, Plan/Ist, Effizienz
reihenfolge: 53
---
Die Kapazitätsplanung zeigt, wann welcher Arbeitsplatz mit welchen Arbeitsgängen belegt ist, und warnt vor Überlast und gefährdeten Endterminen.

## Ressourcen einrichten
1. **Arbeitsplätze** ([Stammdaten](url:stammdaten:arbeitsplatz_liste)): Art *Maschine*, *Handarbeitsplatz* oder *Personalgruppe*. Je Arbeitsplatz zusätzlich
   - **Schichtmodell** (leer = Standardmodell),
   - **Anzahl** parallel nutzbarer Plätze bzw. Personen,
   - **Effizienz** in % (100 % = Vorgabezeit wird eingehalten),
   - **Kapazität begrenzt** – nur begrenzte Arbeitsplätze werden bei Überlast auf spätere Tage verschoben.
2. **[Schichtmodelle](url:produktion:schichtmodell_liste)**: Stunden je Wochentag und Schichtbeginn. Genau ein Modell ist das *Standardmodell*.
3. **[Betriebskalender](url:produktion:betriebskalender)**: Feiertage (gesetzliche Feiertage des eingestellten Bundeslands lassen sich je Jahr übernehmen), Betriebsruhe und zusätzliche Arbeitstage mit Stunden (Sonderschicht).
4. **[Ausfallzeiten](url:produktion:ausfallzeit_liste)**: Wartung, Störung, Urlaub o. Ä. je Arbeitsplatz – ganztägig oder mit Stunden je Tag. Eingeplante Wartungs- und Störungsaufträge aus der [Instandhaltung](hilfe:instandhaltung) legen ihre Ausfallzeit automatisch an (Grund Wartung bzw. Störung) und pflegen sie beim Umplanen, Erledigen oder Stornieren.

Kapazität je Tag = Schichtstunden × Anzahl × Effizienz, abzüglich Feiertag/Betriebsruhe und Ausfallzeiten.

## Aufträge terminieren
- Im **Fertigungsauftrag** unter *Kapazitätsplanung* auf **Terminieren** klicken:
  - **Vorwärts** – ab jetzt bzw. ab Starttermin, so früh wie möglich.
  - **Rückwärts** – vom Endtermin aus, so spät wie möglich. Ist der Endtermin so nicht haltbar, wird automatisch vorwärts geplant und ein Hinweis angezeigt.
  - **Begrenzt** berücksichtigt bereits geplante Aufträge, **unbegrenzt** plant ohne Rücksicht auf andere Belegungen.
- **[Neuplanung](url:produktion:kapazitaet)** plant alle offenen Aufträge nach Endtermin neu. Bei vielen Aufträgen läuft sie im Hintergrund; das Ergebnis steht unter [Hintergrundaufträge](url:jobs:meine).
- Ist das geplante Ende später als der Endtermin, wird der Auftrag als **Termin gefährdet** markiert.

## Kapazitätsübersicht
Die [Übersicht](url:produktion:kapazitaet) zeigt die Auslastung je Arbeitsplatz und Tag oder Kalenderwoche: **gelb** über 85 %, **rot** über 100 % (oder Belastung ohne Kapazität). Ein Klick auf den Arbeitsplatz öffnet seine Plantafel ab dem gewählten Zeitraum.

## Plantafel und Umplanen
- Die [Plantafel](url:produktion:plantafel) listet die geplanten Arbeitsgänge je Arbeitsplatz mit Balken; auf dem Handy erscheinen sie als Karten.
- **Umplanen**: neuen Start und optional einen anderen Arbeitsplatz wählen und einen **Grund** angeben. Der Arbeitsgang wird standardmäßig **fixiert**, d. h. spätere Neuplanungen lassen ihn stehen. Nachfolgende Arbeitsgänge werden automatisch nachgezogen.
- Jede Umplanung wird unveränderbar protokolliert (wer, wann, alt → neu, Grund).

## Plan/Ist
Im Fertigungsauftrag vergleicht die Tabelle *Plan/Ist* je Arbeitsgang die Vorgabezeit mit der gestempelten Zeit ([BDE-Terminal](hilfe:terminal)) und zeigt Verzug gegenüber dem Planende. Der Bericht *Auslastung der Arbeitsplätze (Plan/Ist)* unter [Berichte](hilfe:reporting) wertet das je Arbeitsplatz aus.

> Die Planung rechnet im Tagesraster: Uhrzeiten sind ein Richtwert, maßgeblich ist der geplante Tag. Arbeitsgänge eines Auftrags laufen nacheinander.
