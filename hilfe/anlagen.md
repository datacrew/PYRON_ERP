---
titel: Anlagen & Investitionen
bereich: Finanzen
modul: anlagen
seiten: anlagen:*
stichworte: Anlage, Anlagevermögen, Anlagenbuchhaltung, Inventarnummer, AfA, Abschreibung, linear, degressiv, GWG, geringwertiges Wirtschaftsgut, Sammelposten, Poolabschreibung, Nutzungsdauer, AfA-Tabelle, AfA-Lauf, Anlagenspiegel, Abgang, Verkauf, Verschrottung, Restbuchwert, Investition, Investitionsplan, Budget, Genehmigung, Kostenstelle
reihenfolge: 75
---
Die Anlagenbuchhaltung führt Ihr Anlagevermögen mit Abschreibungsplan, bucht die AfA monatlich in die Finanzbuchhaltung und erstellt den Anlagenspiegel. Die Investitionsplanung sammelt geplante Anschaffungen je Jahr und Kostenstelle, lässt sie genehmigen und vergleicht Plan und Ist.

## Anlage aktivieren
Am schnellsten aus der gebuchten [Eingangsrechnung](hilfe:fibu): **Als Anlage aktivieren** übernimmt Lieferant, Rechnungsdatum, Nettobetrag und – falls vorhanden – die Bestellung. Alternativ über **[Anlagen](url:anlagen:index) → Neue Anlage** oder aus einer genehmigten Investition (**Als Anlage aktivieren** auf der Investitionsseite).

- **Anlagenklasse** schlägt Bestandskonto, AfA-Methode und Nutzungsdauer vor (Standardklassen nach amtlicher AfA-Tabelle, pflegbar unter [Anlagenklassen](url:anlagen:klassen)).
- **AfA-Methode „automatisch“**: Anschaffungskosten bis 800 € netto → **GWG** (Sofortabschreibung im Anschaffungsmonat), sonst die Methode der Klasse.
- **Sammelposten** (250–1.000 €): ein Fünftel je Jahr, jeweils im Dezember gebucht. Ein Einzelabgang wird nicht gebucht – der Sammelposten wird unabhängig vom Ausscheiden über 5 Jahre aufgelöst (§ 6 Abs. 2a EStG).
- **Degressiv** ist nur für Anschaffungen in einem steuerlich zulässigen Zeitraum erlaubt (07/2025–12/2027: höchstens das Dreifache des linearen Satzes, maximal 30 %). Sobald linear günstiger ist, wechselt der Plan automatisch zu linear.
- Die AfA läuft **monatsgenau pro rata**: der Anschaffungsmonat zählt voll.

Die **Anschaffungskosten bucht die Aktivierung nicht** – sie stehen bereits über die Eingangsrechnung auf dem Bestandskonto (Kontierung der Rechnung auf das Anlagenkonto). Unter *Erweiterte Optionen* übernehmen Sie Altanlagen: **AfA außerhalb gebucht bis** und **Übernommene kumulierte AfA** aus dem Altsystem; der Restbuchwert wird über die Restnutzungsdauer verteilt.

Sobald für eine Anlage AfA gebucht wurde, sind die Bewertungsfelder (Klasse, Konto, Datum, Betrag, Methode, Nutzungsdauer) gesperrt. Bezeichnung, Kostenstelle, Standort und Bemerkung bleiben änderbar.

## AfA-Lauf
Unter **[AfA-Lauf](url:anlagen:afa)** sehen Sie für einen Monat die fällige AfA je Anlage – nicht gebuchte Vormonate werden **nachgeholt**. **Buchen** erzeugt eine Sammelbuchung zum Monatsende (AfA-Konto an Bestandskonto, je Kontenpaar eine Zeile). Je Monat ist nur ein Lauf möglich, zukünftige Monate nicht. Ein Lauf kann mit Begründung **storniert** werden (Gegenbuchung), aber nur der jeweils letzte. Die Dashboard-Kachel erinnert, wenn der Vormonat noch offen ist.

## Abgang
Auf der Anlagenseite bucht **Abgang** (nicht bei Sammelposten) Verkauf, Verschrottung, Entnahme oder Verlust: zuerst die AfA bis zum Abgangsmonat, dann den Restbuchwert auf *Anlagenabgänge Restbuchwert* (SKR03 2310, SKR04 6895). Der **Erlös** wird nur informativ gespeichert – die Ausgangsrechnung schreiben Sie wie gewohnt im Vertrieb. Ein Abgang lässt sich mit Begründung stornieren (Gegenbuchung).

## Anlagenspiegel
Der **[Anlagenspiegel](url:anlagen:spiegel)** zeigt je Klasse Anschaffungskosten am Jahresanfang, Zugänge, Abgänge, kumulierte AfA, AfA des Jahres und die Buchwerte. Grundlage ist die **gebuchte** AfA, damit der Spiegel zur Finanzbuchhaltung passt.

## Investitionsplanung
Unter **[Investitionen](url:anlagen:investitionen)** planen Sie Anschaffungen mit Planjahr, Monat, Kostenstelle, Anlagenklasse, Planbetrag und Priorität. Der Ablauf:

1. **Geplant** – erfasst, noch änderbar.
2. **Genehmigt** – durch einen Benutzer mit dem Recht *Freigeben*. Nach dem **Vier-Augen-Prinzip** darf niemand die eigene Investition genehmigen (abschaltbar über `ERP_ANLAGEN_VIER_AUGEN`). Eine genehmigte Investition kann mit Begründung **zurückgestellt** (zurück in die Planung) oder – wie eine geplante – **verworfen** werden; verworfene lassen sich wieder aufnehmen.
3. **Bestellt** – optional mit Verweis auf die Bestellung.
4. **Aktiviert** – sobald eine Anlage daraus aktiviert wurde. Mehrere Anlagen je Investition sind möglich.

Die Übersicht zeigt je Kostenstelle **Plan**, **Genehmigt** und **Ist** (Anschaffungskosten der aktivierten Anlagen); Überschreitungen sind rot markiert. Die **Plan-AfA** der noch nicht aktivierten Investitionen hilft bei der Ergebnisplanung der nächsten Jahre. Investitionen zur Genehmigung erscheinen unter [Offene Freigaben](url:core:freigaben).

## Rechte
| Recht | erlaubt |
|---|---|
| Lesen | Anlagen, AfA-Plan, AfA-Läufe, Anlagenspiegel und Investitionsplan ansehen |
| Anlegen | Anlagen aktivieren, Investitionen planen |
| Ändern | Anlagen und geplante Investitionen bearbeiten, Investitionen als bestellt markieren |
| Freigeben | AfA-Läufe und Abgänge buchen, Investitionen genehmigen, zurückstellen oder verwerfen |
| Löschen | AfA-Läufe und Abgänge stornieren (Gegenbuchung, es wird nie gelöscht) |

## Auswertungen und Schnittstelle
- Dashboard-Kachel **Anlagen & Investitionen**: Bestand und Buchwert, offener AfA-Lauf, Investitionsbudget des Jahres.
- Berichte *Anlagenspiegel*, *AfA-Vorschau* und *Investitionsplan Plan/Ist* unter [Berichte](url:reporting:index) – mit Export nach Excel.
- REST-API unter `/api/v1/anlagen/` (Anlagen mit AfA-Plan und Abgang, AfA-Läufe mit Vorschau/Buchen/Storno, Investitionen mit Workflow, Anlagenklassen).
