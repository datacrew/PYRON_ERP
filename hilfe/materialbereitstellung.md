---
titel: Materialbereitstellung – Material für Fertigungsaufträge bereitstellen und quittieren
bereich: Produktion
modul: materialbereitstellung
seiten: materialbereitstellung:*
stichworte: Materialbereitstellung, Bereitstellung, Bereitstellliste, Pickliste, Kommissionierung, kommissionieren, Bereitstellort, Linie, Arbeitsplatz, Produktionsversorgung, Fehlteile, Fehlmenge, Fehlbestand, Quittierung, quittieren, Abweichung, Mehrmenge, Rücklagerung, Verbrauch, Materialentnahme, Charge, MHD, Barcode, Scanner, Bedarfstermin, überfällig, Storno
reihenfolge: 43
---
Die **Materialbereitstellung** bringt das Material eines Fertigungsauftrags vom Lager an die Linie bzw. den
Arbeitsplatz. Jeder Schritt ist eine Buchung des bestehenden Lagers – im Lagerjournal und in der
Chargenrückverfolgung bleibt alles nachvollziehbar.

## Ablauf

1. **Bereitstellliste anlegen** (Recht *anlegen*): unter **Neue Bereitstellliste** einen freigegebenen
   Fertigungsauftrag wählen – oder in der Übersicht bei „Aufträge ohne Bereitstellung“ auf *Liste anlegen*
   klicken. Bereitstellort und Bedarfstermin werden vorgeschlagen (Arbeitsplatz bzw. Linie des ersten Arbeitsgangs,
   geplanter Start). Übernommen wird das noch offene Auftragsmaterial, das keine andere Liste abdeckt.
2. **Kommissionieren** (Recht *ändern*): je Position auf das Symbol *Kommissionieren* klicken, Menge eingeben und einen
   Quellbestand wählen (älteste bzw. zuerst ablaufende Charge steht oben) – oder die **Charge scannen**. Das Material
   wird an den Bereitstellort umgebucht. Teilmengen und mehrere Chargen sind möglich.
3. **Bereitstellung abschließen**: wenn alles (oder so viel wie möglich) an der Linie ist. Fehlmengen bleiben sichtbar.
4. **Quittieren** (Recht *freigeben*, Produktion oder Lager): je Position die erhaltene Menge bestätigen.
   Vorbelegt ist die bereitgestellte Menge; weicht Ihre Menge ab, ist eine **Bemerkung Pflicht**. Danach ist die
   Liste festgeschrieben und kann nicht mehr geändert werden.
5. **Verbrauch** (zusätzlich Recht *Produktion – ändern*): Material am Bereitstellort wird als Materialentnahme zum
   Auftrag gebucht – mit Charge, wie bei der normalen Entnahme.
6. **Rücklagerung**: nicht benötigtes Material vom Bereitstellort zurück in einen Lagerort buchen.

## Mengen auf der Liste

| Spalte | Bedeutung |
|---|---|
| Bedarf | offener Bedarf des Auftrags beim Anlegen der Liste |
| Bereitgestellt | an die Linie gebracht abzüglich Rücklagerungen |
| Verbraucht | als Materialentnahme zum Auftrag gebucht |
| An der Linie | bereitgestellt − verbraucht |
| Fehlmenge | Bedarf − bereitgestellt (wenn positiv) |
| Frei im Lager | frei verfügbarer Bestand außerhalb der Bereitstellorte (aktive Listen) |
| Quittiert | bei der Quittierung bestätigte Menge, Abweichung als Markierung |

Die **Fehlteilübersicht** zeigt je Auftrag, was noch fehlt, wie viel davon frei im Lager liegt und ob ein echter
**Fehlbestand** besteht (dann hilft nur Nachschub, z. B. eine Bestellung).

## Gut zu wissen

- **Gesperrte und abgelaufene Chargen** werden nicht bereitgestellt; Bestände an Bereitstellorten sind keine Quelle.
- Läuft im Lager eine **Inventur**, sind Buchungen auf den betroffenen Lagerorten gesperrt – auch hier.
- **Stornieren** (Recht *löschen*) geht nur, solange kein Material dieser Liste mehr an der Linie liegt.
- **Barcodes:** Die gedruckte Liste (*PDF*) enthält je Position einen Barcode. Scannen Sie ihn im Feld *Barcode*
  der Übersicht, öffnet sich direkt die Kommissionierung der Position.
- **Bereitstellorte** (Menüpunkt in der Kopfleiste) richtet die Lagerleitung ein: jeder Bereitstellort gehört zu
  einem eigenen Lagerort (z. B. „PV-L1“ für Linie 1).
- Es gibt keine Auswertungen je Person.
