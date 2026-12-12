---
titel: Paketversand (DHL, DPD, UPS, GLS) und Versandetiketten
bereich: Einkauf & Logistik
modul: paketversand
seiten: paketversand:*
stichworte: Paketversand, Versanddienstleister, Paketdienst, DHL, DPD, UPS, GLS, Versandetikett, Paketschein, Label, Sendungsnummer, Sendungsverfolgung, Tracking, Packstück, Paket, Storno, ZPL, Zebra, Etikettendrucker, Sandbox, Mock, Zugangsdaten
reihenfolge: 46
---
Mit dem Modul **Paketversand** melden Sie Lieferscheine direkt bei einem Paketdienst an: PYRON übermittelt Empfänger und Packstücke, erhält die **Sendungsnummer** und das **Versandetikett** (PDF oder ZPL), druckt es über das Druckmodul und fragt die **Sendungsverfolgung** ab. Jede Anlage, jedes Etikett (mit Prüfsumme), jeder Druck, jede Statusabfrage, jedes Storno und jeder Schnittstellenfehler steht im unveränderbaren **Versandprotokoll**.

Die Touren- und Ladeplanung für den eigenen Fuhrpark finden Sie weiterhin unter **Versand** (siehe Hilfe „Versand und Tourenplanung“).

## Ablauf

| Schritt | Status danach | Recht im Modul „Paketversand“ | Was passiert |
|---|---|---|---|
| Sendung anlegen | Angelegt | Anlegen | Daten an den Dienstleister, Sendungsnummer, Packstücke, Versandetikett |
| Etikett drucken / als gedruckt vermerken | Etikett gedruckt | Anlegen (+ Druck *anlegen*) | Druckauftrag über das Druckmodul |
| Sendungsverfolgung abfragen | Unterwegs / Zugestellt / Zustellproblem | Anlegen | neue Ereignisse, Status wird abgeleitet |
| Stornieren | Storniert | Löschen | nur vor der Übergabe an den Paketdienst |

Ansehen und Etikett herunterladen erfordern nur das Recht *Lesen*; Dienstleister und Zugangsdaten pflegen erfordert *Ändern*. In den Standardprofilen darf **Lager** Sendungen anlegen, drucken und stornieren, **Vertrieb** anlegen und drucken, **Leitung** und **Nur Lesen** nur ansehen.

## Sendung anlegen

Am einfachsten direkt am Lieferschein: **Vertrieb → Lieferschein → Paketsendung**. Die Schaltfläche erscheint ab dem Status *Kommissioniert* bis *Verladen*. Alternativ unter **Paketversand → Neue Sendung** die Lieferscheinnummer eingeben oder einen der angezeigten versandfähigen Lieferscheine wählen.

Vorbelegt werden:

* **Empfänger** aus der Lieferanschrift des Lieferscheins – Sie können ihn für die Sendung abweichend erfassen (z. B. Adresszusatz, E-Mail für die Zustellbenachrichtigung). Der Lieferschein selbst wird dabei nicht geändert.
* **Packstücke** mit dem Gewicht des Lieferscheins, gleichmäßig verteilt; reicht das Höchstgewicht des Dienstleisters (Standard 31,5 kg) nicht, werden entsprechend mehr Packstücke vorgeschlagen. Mit **Anzahl** und **Übernehmen** ändern Sie die Zahl der Zeilen (bis 20 in der Oberfläche, 99 über die API); Maße sind optional.

Je Lieferschein gibt es höchstens **eine aktive Sendung**. Eine neue Sendung ist erst möglich, wenn die alte storniert ist.

Vor dem Senden wird die Adresse geprüft (Name, Straße mit Hausnummer, PLZ passend zum Land, Ort, ISO-Ländercode). Lehnt PYRON oder der Paketdienst die Adresse ab, erscheint **„Adresse ungültig: …“** mit allen Mängeln, es wird keine Sendung angelegt und der Fehler steht im Protokoll. Antwortet der Paketdienst nicht rechtzeitig, erscheint **„Zeitüberschreitung“** – einfach später erneut versuchen.

## Versandetikett und Druck

Liefert der Paketdienst ein eigenes Etikett (DHL, DPD, UPS, GLS mit echter Schnittstelle), wird es unverändert gespeichert. Im **Mock-/Sandbox-Betrieb** erzeugt PYRON das Etikett über die Etikettenvorlage **„Versandetikett 100 × 150“** (Etiketten-Modul, Kontext *Versandetikett*) – ein Etikett je Packstück mit Absender, Empfänger, Sendungs- und Paketnummer als Barcode und Packstück „1/n“. Eine eigene Vorlage können Sie je Dienstleister hinterlegen.

* **PDF** – für Laser- oder Etikettendrucker mit Treiber.
* **ZPL** – für Zebra-Etikettendrucker (203 dpi); wird nur an Drucker gesendet, die im Druckmodul als *Raw* gekennzeichnet sind.

**Etikett drucken** sendet das Etikett an den Drucker der Druckregel für die Belegart **„Etikett“** (Druck → Druckregeln). Ohne Druckregel laden Sie das Etikett herunter und vermerken es nach dem Druck mit **Als gedruckt vermerken**. Beim Abruf wird die gespeicherte SHA-256-Prüfsumme kontrolliert – eine veränderte Datei wird erkannt.

## Sendungsverfolgung

**Status abfragen** fragt den aktuellen Stand beim Paketdienst ab; neue Ereignisse werden angefügt (nie geändert) und der Status abgeleitet: *Unterwegs*, *Zugestellt* oder *Zustellproblem*. Für alle offenen Sendungen gleichzeitig gibt es den Befehl `python manage.py paketversand_verfolgen` (z. B. stündlich per Cron). Der Link zur Sendungsverfolgung des Paketdienstes steht auf der Detailseite.

Im Mock-Betrieb wird die Verfolgung simuliert: angekündigt, nach einer Stunde unterwegs, nach 24 Stunden zugestellt.

## Storno

Ein Storno ist nur möglich, solange die Sendung *Angelegt* oder *Etikett gedruckt* ist, und erfordert einen Grund. PYRON storniert die Sendung zuerst beim Paketdienst; lehnt dieser ab, bleibt die Sendung unverändert und der Fehler steht im Protokoll. Sendungen werden nie gelöscht.

## Dienstleister und Zugangsdaten

Unter **Paketversand → Dienstleister** sind DHL, DPD, UPS und GLS vorbereitet – alle zunächst mit dem Adapter **Mock** (ohne Verbindung, für Test und Schulung) und **Sandbox** an. Für den Echtbetrieb:

1. Zugangsdaten beim Paketdienst beantragen (Geschäftskundenportal bzw. Entwicklerportal).
2. Zugangsdaten hinterlegen – empfohlen als Umgebungsvariablen auf dem Server (`ERP_VERSAND_DHL_PASSWORT` usw., siehe Installationsanleitung), alternativ im Formular. Passwörter, API-Schlüssel und -Geheimnisse werden **verschlüsselt** gespeichert, nie wieder angezeigt und nie protokolliert; ein leeres Feld lässt den gespeicherten Wert unverändert. Die Übersicht zeigt nur die Herkunft (*Umgebung*, *gespeichert* oder *–*).
3. Adapter auf den Dienstleister umstellen, mit **Sandbox** testen, danach Sandbox ausschalten.

| Dienstleister | Benötigte Zugangsdaten |
|---|---|
| DHL (Parcel DE Shipping API v2) | Benutzername, Passwort, API-Schlüssel, Abrechnungsnummer (14-stellig) |
| DPD (Cloud Webservice) | Cloud-User-ID (Benutzername), User-Token (API-Geheimnis), Partner-Token (API-Schlüssel) |
| UPS (Shipping API, OAuth) | Client-ID (API-Schlüssel), Client-Secret (API-Geheimnis), Shipper Number (Kundennummer) |
| GLS (ShipIT) | Benutzername, Passwort, Contact-ID (Kundennummer) |

## Protokoll

**Paketversand → Protokoll** listet alle Vorgänge mit Zeitpunkt, Benutzer, Sendungsnummer und Prüfsumme; filterbar nach Aktion, Zeitraum und Suchbegriff. Das Protokoll, die Packstücke und die Verfolgungsereignisse sind per Datenbank-Trigger unveränderbar; Sendungsnummer und Etikett einer Sendung sind nach dem ersten Setzen fest.

## Grenzen

* Die Schnittstellen zu DHL, DPD, UPS und GLS sind gegen nachgebildete Antworten getestet – vor dem Echtbetrieb mit den eigenen Zugangsdaten in der Sandbox abnehmen.
* DHL: je Packstück eine Sendung (Sendungsnummer = erstes Packstück).
* Keine Zoll-/Exportdokumente, keine Rücksendeetiketten, keine Abholaufträge; Sendungsverfolgung nur per Abfrage (keine Webhooks).
* Die REST-API steht unter `/api/v1/paketversand/` zur Verfügung.
