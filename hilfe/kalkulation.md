---
titel: Kalkulation – BAB, Zuschlagssätze, Vor- und Angebotskalkulation
bereich: Finanzen
modul: kalkulation
seiten: kalkulation:*
stichworte: Kalkulation, Kostenrechnung, Controlling, BAB, Betriebsabrechnungsbogen, Kostenstelle, Kostenart, Vorkostenstelle, Hauptkostenstelle, Umlage, Stufenleiterverfahren, Gleichungsverfahren, Verteilungsschlüssel, Leistungsbeziehung, Zuschlagssatz, MGK, FGK, VwGK, VtGK, Gemeinkosten, Einzelkosten, Stundensatz, Maschinenstundensatz, Platzkosten, Vorkalkulation, Angebotskalkulation, Selbstkosten, Herstellkosten, Gewinnaufschlag, Skonto, Rabatt, Listenpreis, Soll/Ist, Nachkalkulation, festschreiben
reihenfolge: 77
---
Unter **Kalkulation** ermitteln Sie aus den Ist-Kosten der Finanzbuchhaltung Ihre **Zuschlagssätze** (Betriebsabrechnungsbogen, kurz BAB), pflegen **Stundensätze** je Arbeitsplatz und kalkulieren damit Artikel, Fertigungsaufträge und Angebote. Ein **Soll/Ist-Vergleich** zeigt, wie gut die Vorkalkulation zur Nachkalkulation des Fertigungsauftrags passt.

> **Hinweis:** Wie Kostenstellen, Schlüssel und Umlageverfahren für Ihren Betrieb aussehen sollen, stimmen Sie am besten einmal mit Ihrem Steuerberater bzw. Controlling ab. Das ERP rechnet nach den üblichen Lehrbuchverfahren.

## Einrichtung (Grundlagen)

Unter **Kalkulation → Grundlagen** (Recht *ändern*) legen Sie einmalig an:

1. **Kostenstellen** – je Stelle Nummer, Bezeichnung, **Bereich** und Reihenfolge:
   - *Vorkostenstellen* (z. B. Energie, Instandhaltung) werden auf andere Stellen **umgelegt**.
   - *Hauptkostenstellen* gehören zu einem der vier Bereiche **Material, Fertigung, Verwaltung, Vertrieb**. Aus ihnen entstehen die Zuschlagssätze.
   - Die **Reihenfolge** bestimmt beim Stufenleiterverfahren, welche Vorkostenstelle zuerst umgelegt wird.
2. **Kostenarten** – je Kostenart ein **Kontenbereich der Fibu** (z. B. 4100 bis 4199, gleiche Stellenzahl) und die Art:
   - *Gemeinkosten* werden im BAB auf die Kostenstellen verteilt.
   - *Einzelkosten Fertigungsmaterial* und *Einzelkosten Fertigungslohn* bilden die Basis für MGK und FGK.
   - Ohne Kontenbereich zählen nur die von Hand erfassten Kosten.
3. **Verteilungsschlüssel** – Anteile (Gewichte) einer Gemeinkostenart je Kostenstelle, z. B. m² für Miete oder Köpfe für Gehälter. Die Gewichte werden automatisch auf 100 % umgerechnet.
4. **Leistungsbeziehungen** – welche Menge (kWh, Stunden …) eine Vorkostenstelle im Monat an andere Kostenstellen abgibt.

## Betriebsabrechnungsbogen (BAB)

Unter **Kalkulation → BAB** legen Sie je **Monat** eine Periode an und wählen das Umlageverfahren:

| Verfahren | So wird gerechnet | Wann sinnvoll |
|---|---|---|
| **Stufenleiterverfahren** | Vorkostenstellen werden nacheinander umgelegt (Reihenfolge der Kostenstellen). Leistungen an bereits umgelegte Stellen bleiben unberücksichtigt. | Einfach, wenn wenig gegenseitiger Leistungsaustausch besteht |
| **Gleichungsverfahren** | Alle Vorkostenstellen werden gleichzeitig (simultan) über ein Gleichungssystem verrechnet, auch gegenseitige Leistungen. | Genau, wenn sich Vorkostenstellen gegenseitig beliefern |

So entsteht der BAB:

1. **Primärkosten:** Für jede Kostenart wird der Saldo (Soll − Haben) der Fibu-Konten mit **Belegdatum im Monat** ermittelt. Buchungen aus anderen Monaten zählen nicht (Periodenabgrenzung).
2. **Zusätzliche Kosten** (z. B. kalkulatorische Abschreibungen oder Zinsen) erfassen Sie in der Periode mit oder ohne Kostenstelle. Ohne Kostenstelle gilt der Verteilungsschlüssel der Kostenart.
3. **Verteilung** der Gemeinkosten auf die Kostenstellen (centgenau), dann **Umlage** der Vorkostenstellen.
4. **Zuschlagssätze:**
   - MGK = Gemeinkosten Material ÷ Materialeinzelkosten
   - FGK = Gemeinkosten Fertigung ÷ Fertigungslöhne
   - VwGK bzw. VtGK = Gemeinkosten Verwaltung bzw. Vertrieb ÷ Herstellkosten des Umsatzes

Materialeinzelkosten und Fertigungslöhne kommen aus den Einzelkostenarten oder werden unter *Einstellungen* der Periode von Hand eingetragen. Dort tragen Sie auch die **Bestandsveränderung** ein (Mehrung positiv): Herstellkosten des Umsatzes = Herstellkosten der Erzeugung − Mehrung.

Mit **Neu berechnen** übernimmt der BAB geänderte Buchungen und Grundlagen. **Abschließen** (Recht *freigeben*) berechnet ein letztes Mal, speichert das Ergebnis mit Prüfsumme und **sperrt die Periode**. Zukünftige Monate können nicht abgeschlossen werden. Mit **Sätze übernehmen** werden die vier Zuschlagssätze eines abgeschlossenen BAB als neue Sätze angelegt, standardmäßig gültig ab dem 1. des Folgemonats.

## Zuschlags- und Stundensätze

Unter **Kalkulation → Sätze** sehen Sie alle Sätze mit **Gültigkeitszeitraum**:

- **Zuschlagssätze** MGK, FGK, VwGK und VtGK in Prozent, von Hand oder aus dem BAB.
- **Stundensätze je Arbeitsplatz:** Maschinen-/Platzkostensatz in €/h und optional ein Lohnsatz. Ohne Lohnsatz gilt wie in der Fertigung der Durchschnittslohn der Lohngruppe des Arbeitsgangs. Gibt es keinen Stundensatz, wird der Platzkostensatz aus dem Arbeitsplatz-Stamm verwendet (mit Hinweis).

Ein neuer Satz „ab Datum“ beendet einen unbefristeten Vorgänger automatisch am Vortag. Überschneidungen werden abgewiesen. Ein Satz, der in einer **festgeschriebenen** Kalkulation verwendet wurde, lässt sich weder ändern noch löschen. Legen Sie stattdessen einen neuen Satz mit späterem Beginn an.

## Kalkulation

Unter **Kalkulation → Kalkulationen → Neu** wählen Sie die Art:

- **Vorkalkulation Artikel:** Material aus der aktiven Stückliste (erste Ebene), Zeiten aus dem aktiven Arbeitsplan. Handelsware ohne Stückliste wird mit dem Einkaufspreis gerechnet.
- **Vorkalkulation Fertigungsauftrag:** Material und Arbeitsgänge des Auftrags, Menge = Auftragsmenge.
- **Angebotskalkulation:** wie die Artikelkalkulation, zusätzlich mit Kunde, Gewinnaufschlag, Kundenskonto und Kundenrabatt.

Es gelten die Sätze, die am **Stichtag** gültig sind (leer = heute). Das Schema:

| Zeile | Rechnung |
|---|---|
| Materialkosten | Materialeinzelkosten + MGK |
| Fertigungskosten | Fertigungslöhne + Rest-FGK (auf Lohn) + Maschinenkosten (Stunden × Maschinensatz) + Sondereinzelkosten der Fertigung |
| **Herstellkosten** | Materialkosten + Fertigungskosten |
| **Selbstkosten** | Herstellkosten + VwGK + VtGK + Sondereinzelkosten des Vertriebs |
| Barverkaufspreis | Selbstkosten + Gewinnaufschlag |
| Zielverkaufspreis | Barverkaufspreis + Skonto (im Hundert) |
| **Listenverkaufspreis netto** | Zielverkaufspreis + Rabatt (im Hundert) |

Jede Zeile wird gesamt und je Stück angezeigt, darunter Material, Arbeitsgänge und die verwendeten Sätze. **Neu berechnen** übernimmt geänderte Sätze und Stammdaten (nur im Entwurf). **Kopieren** erzeugt eine neue Kalkulation mit Stichtag heute.

### Festschreiben

**Festschreiben** (Recht *freigeben*) speichert die Kalkulation samt allen verwendeten Sätzen als Momentaufnahme mit Prüfsumme. Danach ist sie unveränderbar und nicht löschbar. Spätere Satzänderungen wirken **nicht zurück**.

### Soll/Ist-Vergleich

Bei einer Kalkulation zu einem **Fertigungsauftrag** sehen Sie den Vergleich mit der Nachkalkulation:

- **Ist:** Materialentnahmen, Ist-Zeiten aus den Stempelungen (BDE/Akkord) mit Lohnsatz und dem Platzkostensatz des Arbeitsplatzes.
- **Soll:** wird auf die Gutmenge (Auftrag abgeschlossen) bzw. auf die Auftragsmenge skaliert.
- **Gemeinkosten im Ist** werden mit den Sätzen der Vorkalkulation gerechnet. Abweichungen sind in € und % ausgewiesen.

## Rechte

| Recht | Erlaubt |
|---|---|
| lesen | BAB, Sätze, Kalkulationen und Soll/Ist ansehen |
| anlegen | Kalkulation erstellen, bearbeiten und neu berechnen; BAB-Periode anlegen und berechnen |
| ändern | **Sätze pflegen**: Grundlagen, Zuschlags- und Stundensätze, zusätzliche Kosten |
| freigeben | BAB abschließen, Sätze übernehmen, Kalkulation festschreiben |
| löschen | Entwürfe löschen |

Standardprofile: Buchhaltung alle Rechte, Leitung lesen und freigeben, Vertrieb lesen und anlegen (Angebote), Einkauf und Produktion lesen.

## Häufige Fragen

**Warum ist ein Zuschlagssatz 0 %?** Zum Stichtag gibt es keinen gültigen Satz. Die Kalkulation zeigt dann einen Hinweis. Legen Sie den Satz unter *Sätze* an oder übernehmen Sie ihn aus einem BAB.

**Warum wurden Kosten einer Vorkostenstelle nicht umgelegt?** Für die Stelle fehlen Leistungsbeziehungen an andere Stellen. Der BAB zeigt einen Hinweis mit dem Betrag.

**Ich habe einen Fehler in einem abgeschlossenen BAB entdeckt.** Abgeschlossene Perioden sind gesperrt (GoBD). Korrigieren Sie die Sätze über einen neuen Satz mit späterem Beginn und vermerken Sie den Grund in der Bemerkung.
