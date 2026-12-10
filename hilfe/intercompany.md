---
titel: Intercompany-Buchhaltung (Konzernverrechnung)
bereich: Finanzen
modul: intercompany
seiten: intercompany:*
stichworte: Intercompany, IC, Konzern, verbundene Unternehmen, Tochtergesellschaft, Muttergesellschaft, Schwestergesellschaft, Konzernverrechnung, Umlage, Konzernumlage, Leistungsverrechnung, Verrechnungspreis, Darlehen, Cash-Pooling, Zinsen, Saldenabstimmung, Saldenbestätigung, Differenz, Eliminierung, Konsolidierung, Schuldenkonsolidierung, Aufwands- und Ertragskonsolidierung, Organschaft, Reverse Charge, Belegaustausch, GoBD
reihenfolge: 47
---
Die **Intercompany-Buchhaltung** bildet Leistungs- und Geldbeziehungen zwischen den Gesellschaften eines Konzerns ab: Sie buchen **IC-Verrechnungen** (Leistungen, Umlagen, Waren, Lizenzen, Mieten, Darlehen, Zinsen) auf eigene IC-Konten je Partnergesellschaft, tauschen die Belege per **Datei** mit der Partnergesellschaft aus, stimmen die **Salden zum Stichtag** ab und erhalten eine **Eliminierungsliste** als Vorbereitung der Konsolidierung.

Jede Gesellschaft führt ihre Bücher in **ihrer eigenen PYRON-Installation** (eigener Mandant). Die Gesellschaften erkennen sich gegenseitig am **Kürzel** – es muss deshalb in allen Installationen identisch geschrieben sein.

## 1. Gesellschaften anlegen
Unter **[Gesellschaften](url:intercompany:gesellschaften)** (Recht „anlegen") erfassen Sie die verbundenen Unternehmen. Beim ersten Aufruf wird die **eigene Gesellschaft** automatisch aus den Firmendaten (Mandant) angelegt – prüfen Sie ihr Kürzel und stimmen Sie es mit den Partnern ab.

| Feld | Bedeutung |
|---|---|
| Kürzel | Eindeutige Kurzbezeichnung, z. B. `MW-PL` – identisch in allen Installationen |
| Geschäftspartner | Pflicht für verbundene Gesellschaften: der Debitor/Kreditor der Gesellschaft. Normale Rechnungen und Zahlungen über dessen Personenkonten zählen ebenfalls zum IC-Saldo |
| Land | ISO-Code (DE, AT, PL …) – steuert den Steuerschlüssel-Vorschlag |
| Konsolidierung | Voll-, Quotenkonsolidierung, Equity-Methode oder keine – bestimmt die Quote in der Eliminierungsliste |
| Organschaft | Umsatzsteuerliche Organschaft: Innenumsätze sind nicht steuerbar, es wird keine USt vorgeschlagen |
| IC-Konten | Bleiben die Felder leer, eröffnet PYRON je Gesellschaft ein **Forderungskonto** (SKR03 ab 1310, SKR04 ab 1260, Bilanzposition „Forderungen gegen verbundene Unternehmen") und ein **Verbindlichkeitskonto** (SKR03 ab 0700, SKR04 ab 3400, „Verbindlichkeiten gegenüber verbundenen Unternehmen") |
| Erlös-/Aufwandskonto | Optionale Vorgaben für neue Verrechnungen; sonst 8400/4400 (Erlöse) bzw. 4900/6300 (Aufwand) |

**Hinweis:** Die vorgeschlagenen Kontonummern sind Standardbereiche. Stimmen Sie sie vor dem ersten Buchen mit Ihrem Steuerberater ab – bereits belegte Nummern werden übersprungen, ein manuell angelegtes Konto kann jederzeit in der Gesellschaft hinterlegt werden.

## 2. IC-Verrechnungen erfassen und buchen
Unter **[Verrechnungen](url:intercompany:verrechnungen)** → **Neue Verrechnung** wählen Sie Gesellschaft, **Richtung** und **Art**:

- **Forderung** – wir belasten die Partnergesellschaft: *IC-Forderungskonto (brutto) an Erlöskonto (netto) + Umsatzsteuer*.
- **Verbindlichkeit** – die Partnergesellschaft belastet uns: *Aufwandskonto (netto) + Vorsteuer an IC-Verbindlichkeitskonto (brutto)*.

Konto und Steuerschlüssel werden vorgeschlagen (Feld leer lassen bzw. „Automatisch vorschlagen"):

| Fall | Vorschlag |
|---|---|
| Darlehen, Zinsen, Organschaft | ohne Umsatzsteuer (Darlehen gegen Bankkonto, Zinsen auf Zinsertrag/-aufwand) |
| Partner im Inland | U19 bzw. V19 |
| EU-Ausland, Waren | innergemeinschaftliche Lieferung (IGL) bzw. Erwerb (IGE19) |
| EU-Ausland, sonstige Leistung | Ausgang nicht steuerbar, Eingang Reverse Charge (RC19) |
| Drittland | Ausfuhr (AUS) bei Waren, sonst ohne Schlüssel |

Die Vorschläge sind vereinfachte Regeln – prüfen Sie Sonderfälle (z. B. Grundstücksleistungen, Verrechnungspreisdokumentation) im Einzelfall.

Die Verrechnung wird zunächst als **Entwurf** gespeichert und kann geändert oder gelöscht werden. Erst **Buchen** (Recht „freigeben", mit Sicherheitsabfrage) vergibt die Nummer **IC-JJJJ-nnnnn** und bucht in die Finanzbuchhaltung. Danach ist die Verrechnung **unveränderbar** (GoBD, zusätzlich durch einen Datenbank-Trigger geschützt). Fehler korrigieren Sie mit **Stornieren** – mit Pflicht-Begründung und Gegenbuchung; der Beleg bleibt als „storniert" erhalten.

Zahlungen und Verrechnungen zwischen den Gesellschaften buchen Sie wie gewohnt in der **Fibu** (z. B. Bankimport) direkt auf das IC-Konto bzw. das Personenkonto des Partners – sie fließen automatisch in Salden und Abstimmung ein.

## 3. Belegaustausch mit der Partnergesellschaft
Unter **[Belegaustausch](url:intercompany:austausch)**:

1. **Exportieren** – gebuchte Verrechnungen an eine Gesellschaft für einen Zeitraum als JSON-Datei (oder einzeln auf der Detailseite: **IC-Beleg exportieren**). Die Datei enthält eine **SHA-256-Prüfsumme**.
2. Die Datei per E-Mail oder Austauschordner an die Partnergesellschaft senden.
3. Die Partnergesellschaft **importiert** die Datei in ihrer PYRON-Installation. PYRON prüft Prüfsumme, Empfänger und Absender und legt die Belege **gespiegelt** als **Entwurf** an (unsere Forderung wird dort zur Verbindlichkeit). Die Belegnummer des Absenders steht als **Partnernummer** am Entwurf; bereits importierte Belege werden als Dublette übersprungen. Weicht der Bruttobetrag nach dem eigenen Steuerschlüssel ab, erscheint ein Hinweis.
4. Entwürfe prüfen (Konto, Steuerschlüssel, Kostenstelle) und **buchen**.

Veränderte oder unvollständige Dateien werden mit „Prüfsumme ungültig" abgewiesen.

## 4. Saldenabstimmung
Unter **[Saldenabstimmung](url:intercompany:abstimmungen)** legen Sie je Partner eine Abstimmung zum Stichtag an (Nummer **ICA-JJJJ-nnnn**). PYRON ermittelt den **eigenen Saldo** aus der Fibu (IC-Konten und Personenkonten des Partners; positiv = Forderung gegen den Partner).

Den **Saldo laut Partner** erfassen Sie manuell (aus Sicht des Partners, also mit umgekehrtem Vorzeichen) oder Sie **importieren die Saldenbestätigung** des Partners (Export über **Saldenbestätigung exportieren** auf der Detailseite der Gegenseite). Die **Differenz** = eigener Saldo + Partnersaldo ist bei vollständiger Abstimmung 0.

Mit importierter Belegliste zeigt die **Differenzanalyse**, welche Belege übereinstimmen, in welchen Beträgen sie abweichen und welche nur bei einer Seite gebucht sind; der Rest stammt aus direkten Fibu-Buchungen (z. B. Zahlungen).

**Abschließen** (Recht „freigeben", mit Sicherheitsabfrage) friert Salden und Aufstellung ein und **versiegelt** die Abstimmung mit einer SHA-256-Prüfsumme. Bei einer Differenz ist eine **Begründung** Pflicht. Abgeschlossene Abstimmungen sind unveränderbar; die Detailseite zeigt, ob das Siegel noch gültig ist.

## 5. Eliminierungsliste
Die **[Eliminierungsliste](url:intercompany:eliminierung)** bereitet die Konsolidierung vor: je Partnergesellschaft die IC-Forderungen und -Verbindlichkeiten zum Stichtag (Schuldenkonsolidierung) und die Innenumsätze bzw. den Innenaufwand im Zeitraum (Aufwands- und Ertragskonsolidierung), gewichtet mit der Quote aus der Konsolidierungsart (Vollkonsolidierung 100 %, Quotenkonsolidierung = Beteiligungsquote, Equity/keine = 0 %). Die Konsolidierungsbuchungen selbst erfolgen im Konsolidierungswerkzeug bzw. beim Steuerberater.

## Dashboard und Berichte
Das Dashboard-Widget **Intercompany** zeigt IC-Forderungen und -Verbindlichkeiten, offene Abstimmungen mit Differenz und nicht gebuchte Entwürfe. Unter **Berichte** stehen drei Standardberichte mit Export nach Excel, CSV und PDF bereit: **IC-Salden je Gesellschaft** (Stichtag), **Eliminierungsliste** (Zeitraum) und **IC-Verrechnungen nach Gesellschaft und Art** (Zeitraum).

## Protokoll und GoBD
Das **[Protokoll](url:intercompany:protokoll)** hält jede Aktion unveränderlich fest (Anlage, Änderung, Import, Export, Buchung, Storno, Partnersaldo, Abschluss, Löschung von Entwürfen). Gebuchte Verrechnungen, abgeschlossene Abstimmungen und Protokolleinträge sind in der Datenbank gegen Änderungen geschützt.

## Rechte
| Recht im Modul Intercompany | erlaubt |
|---|---|
| lesen | Übersicht, Listen, Exporte, Eliminierungsliste, Protokoll |
| anlegen | Gesellschaften, Verrechnungen, Abstimmungen anlegen, Dateien importieren |
| aendern | Entwürfe und Gesellschaften ändern, Partnersaldo manuell erfassen, eigenen Saldo aktualisieren |
| freigeben | Buchen, Stornieren, Abstimmungen abschließen |
| loeschen | Entwürfe und offene Abstimmungen löschen |

Standardmäßig hat das Profil **Buchhaltung** alle Rechte, die **Leitung** lesen und freigeben.
