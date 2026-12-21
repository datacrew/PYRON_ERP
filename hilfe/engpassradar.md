---
titel: Engpassradar – gefährdete Fertigungsaufträge früh erkennen
bereich: Produktion
modul: engpassradar
seiten: engpassradar:*
stichworte: Engpassradar, Engpass, Radar, gefährdet, Fertigungsauftrag, Material, Fehlmenge, Fehlteile, Bestellung, Liefertermin, Kapazität, Überlast, Ausfallzeit, Störung, Störmeldung, Freigabe, Entwurf, Änderungsantrag, ECO, Termin, Endtermin, Puffer, Kundentermin, Planrückstand, veraltet, unvollständig, Datenstand, Datenquelle
reihenfolge: 42
---
Das **Engpassradar** zeigt Fertigungsaufträge, die durch fehlendes Material, Kapazitätskonflikte, offene Freigaben
oder knappe Termine gefährdet sind. Zu jedem Engpass sehen Sie die **Ursache**, die **Datenquelle** mit Verweis und
den **Datenstand**. Das Radar zeigt nur an und **verändert keine Planungsdaten**.

## Filter

- **Von / Bis:** Zeitraum, in dem die Aufträge beginnen oder laufen (Standard: heute plus 14 Tage, höchstens 90
  Tage). Überfällige Aufträge erscheinen immer.
- **Linie:** nur Aufträge mit Arbeitsgängen an Arbeitsplätzen dieser Produktionslinie.
- **Auftrag / Erzeugnis:** Teil der FA-Nummer, Artikelnummer oder Bezeichnung.
- **Ursache** und **Schwere:** z. B. nur Materialengpässe oder nur kritische Aufträge.
- **Nur meine Aufträge:** von Ihnen angelegte oder freigegebene Aufträge sowie Aufträge zu Kundenaufträgen, für die
  Sie zuständig sind.
- **Auch Aufträge ohne Befund:** zeigt zusätzlich alle geprüften Aufträge ohne Engpass.

## Ursachen

| Ursache | Was wird geprüft? |
|---|---|
| **Material** | Reicht der freie Lagerbestand für den offenen Bedarf (in Bedarfsreihenfolge über alle offenen Aufträge)? Kommen offene Bestellungen rechtzeitig? Endet ein Unterauftrag vor dem Bedarf? |
| **Kapazität** | Liegt ein Arbeitsgang an Tagen mit Überlast (über 100 %) oder ohne Kapazität, z. B. wegen einer Ausfallzeit? Gibt es eine offene Störmeldung am Arbeitsplatz? |
| **Freigabe** | Ist der Auftrag noch im Entwurf, obwohl er bald starten soll? Gibt es einen offenen Änderungsantrag zum Erzeugnis? |
| **Termin** | Ist der Endtermin überschritten? Endet die Planung nach dem End- oder Kundenliefertermin bzw. mit zu wenig Puffer (Standard 2 Tage)? Hängt ein Arbeitsgang dem Plan hinterher? |

**Kritisch** (rot) heißt: Der Termin ist ohne Gegenmaßnahme nicht zu halten. **Warnung** (gelb) heißt: knapp oder
abhängig von einer anderen Stelle, z. B. einer späten Bestellung.

## Datenquelle und Datenstand

Unter jedem Befund steht, woher die Information stammt, z. B. „Lagerbestand (frei) und offene Bestellungen“ oder
„Kapazitätsplanung (Belegungen, Schichtmodell, Betriebskalender, Ausfallzeiten)“. Die Verweise führen direkt zur
Quelle – zum Artikel im Lager, zur Bestellung, zur Kapazitätsübersicht, zum Kundenauftrag oder zum
Änderungsantrag. Verweise erscheinen nur, wenn Sie im jeweiligen Modul lesen dürfen.

## Unvollständige und veraltete Daten

Fehlende Angaben werden nie als 0 gewertet, sondern grau gekennzeichnet:

- **Daten unvollständig:** z. B. kein Endtermin, Auftrag nicht terminiert, Arbeitsgang ohne Arbeitsplatz,
  Kundenauftrag oder Bestellung ohne Liefertermin. Die betroffene Prüfung ist dann nicht möglich.
- **Veraltet:** z. B. die Terminierung ist älter als 7 Tage oder die Deckung beruht auf einer überfälligen
  Bestellung. Neu terminieren bzw. den Liefertermin mit dem Lieferanten klären.

## Stand und Neu berechnen

Das Ergebnis wird bis zu zwei Minuten zwischengespeichert. Oben steht der **Stand** der Berechnung. Mit **Neu
berechnen** wird sofort neu ausgewertet, z. B. nach einer Umplanung oder einem Wareneingang.

## Datenschutz

Das Radar wertet Aufträge aus, keine Personen. Namen werden nicht angezeigt; „Nur meine Aufträge“ nutzt Ihre
Anmeldung nur zum Filtern.

## Rechte

Zum Öffnen brauchen Sie das Recht **Engpassradar – lesen**. Es ist in den Profilen Produktion, Fertigungsleitung,
Arbeitsvorbereitung, Sachbearbeiter Einkauf, Vertrieb, Leitung, Nur Lesen und Administrator enthalten.
