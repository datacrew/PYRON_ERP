---
titel: Workflows / Freigabeketten
bereich: Allgemein
modul: workflows
seiten: workflows:*
stichworte: Workflow, Freigabe, Freigabekette, Genehmigung, Genehmiger, Meine Freigaben, Genehmigen, Ablehnen, Kommentar, Stufe, Betragsschwelle, Schwellwert, Vier-Augen-Prinzip, Vertretung, Urlaub, Abwesenheit, Eskalation, Frist, Erinnerung, Protokoll, Audit, Bestellfreigabe, Rechnungsfreigabe, Investitionsgenehmigung, BPM
reihenfolge: 15
---
Mit **Freigabeketten** legen Sie fest, wer Bestellungen, Eingangsrechnungen, Rechnungen im DMS und Investitionen genehmigen muss, bevor sie ausgeführt werden – mehrstufig, abhängig vom Betrag, mit Fristen, Eskalation und Vertretung. Jeder Schritt wird lückenlos protokolliert.

**Wichtig:** Solange für einen Vorgang keine **aktive** Freigabekette existiert, ändert sich nichts – Bestellungen werden wie bisher freigegeben, Rechnungen wie bisher gebucht.

## Meine Freigaben
Unter **[Meine Freigaben](url:workflows:index)** sehen Sie alle Stufen, die auf Ihre Entscheidung warten – weil Sie direkt als Genehmiger eingetragen sind, zu einem genehmigenden Profil gehören, im Fachmodul das Recht „freigeben“ haben, jemanden **vertreten** oder weil eine Stufe an Sie **eskaliert** wurde. Überfällige Stufen stehen oben.

- **Genehmigen** – optional mit Kommentar. Danach geht der Vorgang an die nächste Stufe; nach der letzten Stufe ist er genehmigt.
- **Ablehnen** – nur mit **Begründung**. Der Vorgang ist damit beendet; der Antragsteller kann nach einer Korrektur eine neue Freigabe anfordern.

Die Sammelseite **[Freigaben](url:core:freigaben)** und das Startseiten-Widget **Meine Freigaben** zeigen dieselben Aufgaben. Ist ein E-Mail-Postfach eingerichtet, erhalten Genehmiger zusätzlich eine E-Mail mit Link.

## Freigabe anfordern
Greift eine Freigabekette, zeigt die Detailseite (Bestellung, Eingangsrechnung, DMS-Prüfung, Investition) einen gelben Hinweis **Freigabe erforderlich** mit der Schaltfläche **Freigabe anfordern** (optional mit Begründung). Ein direktes Freigeben, Buchen oder Genehmigen ist dann gesperrt, bis der Vorgang genehmigt ist.

Nach der Genehmigung wird die Aktion **automatisch ausgeführt** (z. B. Bestellung freigeben mit Nummernvergabe, Rechnung buchen) – wenn das in der Kette so eingestellt ist. Sonst führt der Sachbearbeiter die Aktion wie gewohnt selbst aus. Schlägt die automatische Ausführung fehl (z. B. gesperrte Buchungsperiode), steht der Grund am Vorgang; nach Behebung können Sie unter **Vorgang → Aktion ausführen** erneut starten. Wird der Betrag nach dem Antrag **erhöht**, ist eine neue Freigabe nötig.

Laufende Vorgänge kann der Antragsteller (oder wer im Modul Workflows „freigeben“ darf) **abbrechen**.

## Freigabeketten einrichten
Unter **[Freigabeketten](url:workflows:definitionen)** (Recht „anlegen“/„aendern“ im Modul Workflows):

| Feld | Bedeutung |
|---|---|
| Prozess | Bestellfreigabe, Rechnungsfreigabe (Fibu), Rechnungsfreigabe (DMS) oder Investitionsgenehmigung |
| Gilt ab Betrag | Netto-Schwelle; leer = alle Beträge. Passen mehrere Ketten, gewinnt die mit der höchsten Schwelle |
| Nur Kostenstelle | Optional – Ketten für eine Kostenstelle haben Vorrang (Investitionen) |
| Vier-Augen-Prinzip | Antragsteller und Ersteller dürfen nicht genehmigen; eine Person genehmigt höchstens eine Stufe |
| Automatisch ausführen | Aktion nach der letzten Genehmigung selbst ausführen |

Je **Stufe**: Bezeichnung, Genehmiger (**bestimmter Benutzer**, **Profil/Gruppe** – ein Mitglied genügt – oder **wer im Fachmodul freigeben darf**), optional **Nur ab Betrag** (darunter wird die Stufe übersprungen), **Frist in Stunden** und ein **Eskalationsziel** (Benutzer oder Profil). Änderungen wirken nur auf neue Vorgänge – laufende behalten ihre Stufen. Bereits verwendete Ketten werden beim Löschen nur deaktiviert.

## Fristen und Eskalation
Der Hintergrundauftrag **Workflow-Fristen & Eskalation** prüft alle 15 Minuten die offenen Stufen. Ist die Frist überschritten, wird die Stufe an das Eskalationsziel **eskaliert** (es kann dann zusätzlich entscheiden) – ohne Eskalationsziel werden die Genehmiger **erinnert**. Jede Stufe wird genau einmal eskaliert bzw. erinnert.

## Vertretung
Unter **[Vertretungen](url:workflows:vertretungen)** tragen Sie für einen Zeitraum (z. B. Urlaub) einen Vertreter ein. Er sieht in dieser Zeit Ihre Freigaben und entscheidet „in Vertretung“ – das Protokoll vermerkt das. Vertretungen werden beendet, nicht gelöscht. Für andere Benutzer dürfen nur Workflow-Verantwortliche (Recht „aendern“) Vertretungen eintragen.

## Protokoll
Jeder Vorgang (Nummer WF-...) zeigt unter **[Vorgänge](url:workflows:vorgaenge)** alle Stufen und ein unveränderliches **Protokoll**: Antrag, Aktivierung, Genehmigung/Ablehnung mit Kommentar, Vertretung, Eskalation, Benachrichtigung und Ausführung. Einträge können weder geändert noch gelöscht werden (Datenbankschutz).

## Rechte
- Modul **Workflows**: „lesen“ = alle Vorgänge und Ketten sehen, „anlegen“/„aendern“ = Ketten pflegen, „freigeben“ = fremde Vorgänge abbrechen bzw. ausführen, „loeschen“ = unbenutzte Ketten löschen.
- **Meine Freigaben** und eigene Vertretungen stehen jedem angemeldeten Benutzer offen.
- Freigabe anfordern darf, wer im Fachmodul das passende Recht hat (Einkauf/DMS „aendern“, Fibu/Anlagen „anlegen“).
