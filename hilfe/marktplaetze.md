---
titel: Shops & Marktplätze (Shopify, Amazon, eBay)
bereich: Vertrieb
modul: shopapi
seiten: shopapi:*
stichworte: Shopify, Amazon, eBay, Marktplatz, Onlineshop, Verkaufskanal, SKU, Zuordnung, Klärfall, Bestandsabgleich, Versandmeldung, Trackingnummer, Webhook, Synchronisation
reihenfolge: 62
---
Über **Shops & Marktplätze** ruft das ERP Bestellungen aus Shopify, Amazon (Selling Partner API), eBay oder einer eigenen REST-Schnittstelle ab und legt daraus Kundenaufträge an. Bestände und Versandmeldungen mit Trackingnummer gehen an den Kanal zurück. Shops, die Bestellungen selbst per Shop-API senden, verwalten Sie weiterhin unter [Onlineshops](url:vertrieb:shops).

## Kanal einrichten
1. [Neuer Kanal](url:shopapi:kanal_neu) öffnen, Bezeichnung und Kanaltyp wählen.
2. Unter **Verbindung** die Angaben des Kanals eintragen: Shopify: Shop-Adresse und Location-ID; Amazon: Seller-ID, LWA-Client-ID und Marktplatz-ID; eBay: App-ID und Marktplatz, z. B. EBAY_DE; REST: Basisadresse.
3. Unter **Zugangsdaten** Token und Secrets eintragen. Sie werden verschlüsselt gespeichert und nie wieder angezeigt. Leer lassen bedeutet „unverändert". Empfohlen ist ein **Präfix für Umgebungsvariablen**, die Werte liegen dann nur auf dem Server (Einrichtung: Installationsanleitung, Abschnitt 20).
4. Unter **Abbildung im ERP** festlegen: Sammelkunde (leer = je Käufer ein eigener Kunde), Artikel für Versandkosten, Zahlungsbedingung, ob Preise brutto geliefert werden und ob Aufträge sofort bestätigt werden.
5. Speichern und **Verbindung testen**. Das Ergebnis steht am Kanal und im [Protokoll](url:shopapi:laeufe).

## Bestellungen
- Der Zeitplan **„Marktplätze & Shops synchronisieren"** (Hintergrundaufträge) prüft alle 5 Minuten, welche Kanäle fällig sind. Die Intervalle legen Sie je Kanal fest. Am Kanal können Sie den Abruf jederzeit manuell anstoßen.
- Jede Bestellung wird **genau einmal** übernommen. Maßgeblich ist die Bestell-ID des Kanals. Erneutes Abrufen oder Webhooks erzeugen keine Dubletten.
- Bruttopreise werden je Steuersatz auf netto umgerechnet. Rabatte werden als Rabatt-% übernommen, Versandkosten als eigene Position. **Marktplatzgebühren** stehen an der Bestellung und in der Auftragsbemerkung. Sie werden nicht gebucht.
- Kunden werden über die E-Mail-Adresse bzw. Name und PLZ gefunden, sonst neu angelegt. Eine abweichende Lieferadresse wird in den Auftrag übernommen.
- Stornierte und bei Amazon vom Versand durch Amazon (FBA) erfüllte Bestellungen werden nicht übernommen.

## Artikel-Zuordnung und Klärfälle
- Eine SKU, die einer Artikelnummer entspricht, wird automatisch zugeordnet. Abweichende SKUs pflegen Sie unter [Zuordnungen](url:shopapi:zuordnungen).
- Kann eine Bestellung nicht übernommen werden, etwa wegen unbekannter SKU, fehlendem Versandartikel oder Fremdwährung, wartet sie **in Klärung**, und es entsteht ein [Klärfall](url:shopapi:klaerfaelle). Bei unbekannten SKUs ordnen Sie den Artikel direkt im Klärfall zu. Wartende Bestellungen werden dann sofort bzw. beim nächsten Lauf übernommen.
- Wird eine bereits übernommene Bestellung im Kanal storniert, entsteht ebenfalls ein Klärfall. Der Auftrag wird nicht automatisch geändert.

## Bestand und Versand
- Gemeldet wird der **frei verfügbare Bestand** (optional nur ein Lagerort) abzüglich offener Auftragsmengen und abzüglich des **Sicherheitspuffers** des Kanals, abgerundet und nie negativ. Normalerweise werden nur Änderungen gemeldet, der **Vollabgleich** meldet alle Zuordnungen.
- Nach dem Buchen des Warenausgangs entsteht eine [Versandmeldung](url:shopapi:versandmeldungen). Tragen Sie dort die Trackingnummer ein, die Meldung wird dann im Hintergrund übertragen. Ist am Kanal „Auch ohne Trackingnummer melden" gesetzt, geht die Meldung sofort raus.
- Bei Rate-Limits oder Verbindungsfehlern wird automatisch mit wachsender Wartezeit wiederholt. Abgelehnte Meldungen erscheinen als Klärfall.

## Shopify-Webhook (optional)
Mit hinterlegtem Webhook-Geheimnis zeigt der Kanal die Webhook-Adresse an. In Shopify für die Themen `orders/create` und `orders/updated` eintragen. Nur Aufrufe mit gültiger Signatur werden angenommen. Der regelmäßige Abruf bleibt als Absicherung aktiv.

## Rechte
Modul **Shops & Marktplätze**: *lesen* = ansehen, *anlegen* = Kanäle und Zuordnungen anlegen, *ändern* = bearbeiten, synchronisieren, Klärfälle erledigen, Trackingnummern erfassen, *löschen* = Kanäle und Zuordnungen löschen. Kanäle mit übernommenen Bestellungen können nur deaktiviert werden.
