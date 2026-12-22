---
titel: Werkzeugverwaltung – Werkzeuge, Vorrichtungen und Formen verwalten und reservieren
bereich: Produktion
modul: werkzeuge
seiten: werkzeuge:*
stichworte: Werkzeug, Werkzeuge, Vorrichtung, Vorrichtungen, Form, Gesenk, Betriebsmittel, Werkzeugverwaltung, Einsatzort, Stammplatz, Lager, Arbeitsplatz, extern, Ausgabe, Rückgabe, Umsetzung, Zustand, Verschleiß, defekt, Reparatur, Sperre, gesperrt, ausmustern, Reservierung, reservieren, Verfügbarkeit, Fertigungsauftrag, Prüffrist, Wartung, Standzeit, Standmenge, Hübe, Zähler, Störung, Protokoll, Scan, Kundenwerkzeug
reihenfolge: 45
---
Die **Werkzeugverwaltung** zeigt, wo sich jedes Werkzeug, jede Vorrichtung und jede Form befindet, in welchem Zustand
es ist und für welche Aufträge es reserviert ist. **Prüffristen, Wartung und Standzeit pflegt die Instandhaltung** –
hier werden sie nur angezeigt und bei der Ausgabe geprüft.

## Werkzeugliste

- Kennzahlen oben: Bestand, im Lager verfügbar, im Einsatz, extern, gesperrt, defekt/in Reparatur.
- Filter nach Art, Einsatzort, Zustand und Status. Ausgemusterte Werkzeuge sind ausgeblendet (Status → *Alle*).
- **Scanner:** Werkzeugnummer in die Suche scannen – bei exakter Nummer öffnet sich direkt das Werkzeug.
- Spalte **Wartung**: grün = in Ordnung, gelb = Frist bald fällig oder offene Wartung/Störung, rot = Frist
  überschritten oder Standmenge erreicht (Ausgabe gesperrt).

## Werkzeug anlegen

**Neu** öffnet die Stammdaten. Ohne eigene Nummer vergibt das System die nächste Nummer (WZ-00001 …). Optional:
Werkzeugtyp (Lagerartikel der Art „Werkzeug"), Erzeugnis, Hersteller/Typ, Seriennummer, Zeichnung, Eigentümer
(Kundenwerkzeug), Anlage (Inventar), **Stammplatz** im Lager und **Standmenge** (z. B. Hübe bis zur Überholung).
Einsatzort, Zustand und Sperre werden nicht in den Stammdaten, sondern über die **Aktionen** geändert.

## Reservieren

1. Im Werkzeug **Reservieren** wählen – oder im Fertigungsauftrag unter *Werkzeuge und Vorrichtungen* **Werkzeug
   reservieren** (öffnet die Verfügbarkeit mit vorbelegtem Auftrag).
2. Fertigungsauftrag (Nummer) und optional Arbeitsgang angeben; ohne Auftrag einen **Zweck** eintragen
   (z. B. Musterteile). Zeitraum von/bis (ganze Tage).
3. Überschneidet sich der Zeitraum mit einer anderen Reservierung, wird abgelehnt. Ist eine Frist überschritten oder
   das Werkzeug defekt, wird trotzdem reserviert, aber ein **Hinweis** angezeigt – vor der Ausgabe klären.

Reservierungen ändern oder stornieren (mit Grund): **Reservierungen** → *Ändern*. Ausgegebene Reservierungen
werden mit der Rückgabe erledigt.

## Verfügbarkeit

Zeitraum wählen (Standard 14 Tage, höchstens 92 Tage). Jede Zeile zeigt Einsatzort, Zustand, Wartungsampel, die
Reservierungen im Zeitraum und ob das Werkzeug **frei** ist. Mit Recht *anlegen* direkt **Reservieren**.

## Ausgabe, Umsetzung, Rückgabe

| Aktion | Wann | Hinweis |
|---|---|---|
| **Ausgeben** | Werkzeug ist im Lager | mit Reservierung (Arbeitsplatz wird übernommen) oder ohne – dann darf heute keine andere Reservierung bestehen; gesperrt bei Status *Gesperrt*, Zustand *Defekt/In Reparatur*, überschrittener Frist oder erreichter Standmenge |
| **Umsetzen** | Werkzeug ist an einem Arbeitsplatz | neuer Arbeitsplatz |
| **Extern übergeben** | Werkzeug ist im Lager | z. B. Härterei, Reparatur, Kunde; optional neuer Zustand |
| **Ins Lager zurückgeben** | vom Arbeitsplatz oder von extern | Zustand, **Nutzung seit Ausgabe** (wird auf den Standzeitzähler der Instandhaltung gebucht) und optional Störmeldung |
| **Zustand erfassen** | jederzeit | Gut, Verschleiß, Defekt, In Reparatur |

## Störung, Sperre, Ausmusterung

- **Störung melden** (jeder mit Leserecht): legt eine Störmeldung in der Instandhaltung an.
- **Sperren** mit Grund (Recht *freigeben*): gesperrte Werkzeuge können nicht reserviert oder ausgegeben werden.
- **Ausmustern** mit Grund: nur im Lager und ohne aktive Reservierung, **endgültig**. Wartungspläne in der
  Instandhaltung danach dort deaktivieren.

## Prüffristen und Standzeit

Im Werkzeug zeigt der Kasten *Prüffristen und Standzeit* die Wartungspläne, den Zählerstand und offene Vorgänge aus
der Instandhaltung. Mit Recht in der Instandhaltung legen die Schaltflächen **Wartungsplan** und **Zähler** dort
direkt einen Eintrag für dieses Werkzeug an. Messende Prüfmittel (Kalibrierung) gehören in das Modul
**Prüfmittel**, Verbrauchswerkzeuge mit Mengenbestand (Wendeplatten, Bohrer) bleiben **Lagerartikel**.

## Protokoll

Jede Aktion wird unveränderlich protokolliert – mit Einsatzort und Zustand vorher/nachher, Auftrag und Benutzer.
Werkzeuge und Reservierungen werden nie gelöscht.
