---
titel: Qualifikationen – Qualifikationsmatrix, Nachweise, Schulungen und Unterweisungen
bereich: Personal
modul: qualifikationen
seiten: qualifikationen:*
stichworte: Qualifikation, Qualifikationen, Qualifikationsmatrix, Matrix, Unterweisung, Pflichtunterweisung, Arbeitsschutz, Schulung, Schulungen, Lehrgang, Weiterbildung, Nachweis, Zertifikat, Bescheinigung, Berechtigung, Fahrausweis, Stapler, Staplerschein, Ersthelfer, Brandschutzhelfer, Gültigkeit, Ablauf, Ablaufdatum, Frist, Fristen, Verlängerung, Auffrischung, Anforderung, Arbeitsplatz, Abdeckung, Mindestanzahl, Unterschriftenliste, Teilnehmerliste, Widerruf, Korrektur, Meine Qualifikationen, Hallenmonitor, Terminal
reihenfolge: 43
---
Im Modul **Qualifikationen** sehen Sie, welche Qualifikationen, Pflichtunterweisungen und Berechtigungen an den Arbeitsplätzen verlangt werden, wer sie mit gültigem Nachweis besitzt und wann sie ablaufen. Schulungen und Unterweisungen planen und dokumentieren Sie direkt hier – die Nachweise entstehen beim Abschluss automatisch.

Sie finden das Modul im Menü unter **[Qualifikationen](url:qualifikationen:index)**. Qualifikationsdaten sind Beschäftigtendaten – das Modul sehen nur Benutzer mit dem Recht *Qualifikationen*. Ihre eigenen Nachweise sehen Sie unter **[Meine Qualifikationen](url:qualifikationen:meine)**.

## Grunddaten: Katalog und Anforderungen

Unter **Grunddaten → [Qualifikationskatalog](url:qualifikationen:katalog_liste)** pflegen Sie, was nachgewiesen werden kann:

- **Art**: *Qualifikation / Schulung* (z. B. Ersthelfer), *Pflichtunterweisung* (z. B. jährliche Arbeitsschutzunterweisung) oder *Berechtigung / Fahrausweis* (z. B. Staplerschein).
- **Gültigkeit (Monate)**: Standard-Gültigkeit eines neuen Nachweises. Leer bedeutet unbefristet.
- **Vorlauf (Tage)**: so viele Tage vor dem Ablauf gilt ein Nachweis als „läuft ab“ und erscheint in den Fristen.

Bei der Einrichtung ist ein Beispielkatalog angelegt (Arbeitsschutzunterweisung 12 Monate, Ersthelfer 24 Monate, Staplerschein unbefristet mit jährlicher Unterweisung, Brandschutzhelfer 36 Monate). Das sind **übliche Richtwerte** – passen Sie sie an Ihre Gefährdungsbeurteilung und die Vorgaben Ihrer Berufsgenossenschaft an.

Unter **Grunddaten → [Anforderungen je Arbeitsplatz](url:qualifikationen:anforderungen_liste)** legen Sie fest, welcher Arbeitsplatz welche Qualifikation verlangt:

- **Pflicht** oder nur empfohlen. Pflichtanforderungen zählen für die Matrix, die Abdeckung, den Hallenmonitor und das Terminal.
- **Mindestanzahl**: wie viele gültig qualifizierte Personen es für den Arbeitsplatz mindestens geben soll.

## Nachweise erfassen

1. Klicken Sie auf **+ Nachweis** (oder in der Matrix auf eine nicht gültige Zelle – Mitarbeiter und Qualifikation sind dann vorbelegt).
2. Wählen Sie die **Quelle** (externer Lehrgang, Zeugnis, Übernahme aus Altdaten …) und tragen Sie unter **Beleg / Aussteller** z. B. die Bescheinigungsnummer ein.
3. **Erworben am** und **Gültig ab** setzen. **Gültig bis** können Sie leer lassen: dann wird es aus der Standard-Gültigkeit der Qualifikation berechnet (unbefristete Qualifikationen bleiben ohne Ablaufdatum).
4. Optional den **Scan der Bescheinigung** hochladen (PDF oder Bild, höchstens 20 MB).
5. **Als Entwurf speichern** oder **Speichern und freigeben**.

Ein **Entwurf** zählt noch nicht. Erst mit der **Freigabe** erhält der Nachweis eine Nummer (z. B. `QN-2027-00001`) und wird wirksam. Ab dann ist er **unveränderlich** und nicht löschbar – auch nicht direkt in der Datenbank.

Eine **Verlängerung** ist einfach ein neuer Nachweis mit neuem Zeitraum. Der alte Nachweis bleibt als Historie erhalten.

### Korrektur und Widerruf

Fehler in einem freigegebenen Nachweis korrigieren Sie mit **Korrektur** auf der Nachweisseite: Es entsteht ein neuer Entwurf mit den bisherigen Werten. Ändern Sie die falschen Angaben, geben Sie den **Korrekturgrund** an und geben Sie frei. Der korrigierte Nachweis ersetzt den alten; der alte bleibt auf der Mitarbeiterseite sichtbar (durchgestrichen, „ersetzt“) und nachvollziehbar.

Mit **Widerruf** entziehen Sie eine Qualifikation ab einem Datum (z. B. Fahrerlaubnis entzogen). Bis zum Tag davor bleibt der Nachweis gültig. Ein Grund ist Pflicht.

## Qualifikationsmatrix

Die **[Matrix](url:qualifikationen:index)** zeigt aktive Mitarbeiter (Zeilen) gegen Qualifikationen (Spalten):

- **gültig** (grün, mit Ablaufmonat), **läuft ab** (gelb, im Vorlauf), **abgelaufen** (rot), **kein Nachweis** (–, rot bei einer Pflichtanforderung des gefilterten Arbeitsplatzes). Ein Kalendersymbol bedeutet: Eine Schulung ist bereits geplant.
- Filtern Sie nach **Arbeitsplatz** (nur dessen Anforderungen, Pflicht markiert), nach **Team** (laut aktuellem Vertragsstand im Modul Personal), nach Namen oder Personalnummer und nach einem **Stichtag** – so sehen Sie auch, wie der Stand an einem früheren oder künftigen Tag war bzw. sein wird.
- Mit Arbeitsplatzfilter zeigt die Spalte **Einsetzbar**, ob alle Pflichtanforderungen erfüllt sind.

Die Seite **[Abdeckung](url:qualifikationen:abdeckung)** zeigt je Arbeitsplatz und Anforderung nur Zahlen: wie viele Personen einsetzbar sind, wie viele davon bald ablaufen, und eine Ampel (*ok*, *knapp*, *unterdeckt*) gegenüber der Mindestanzahl.

## Fristen und Verlängerungsplanung

Die Seite **[Fristen](url:qualifikationen:fristen)** listet alle Nachweise aktiver Mitarbeiter, die im Vorlauf ablaufen oder bereits abgelaufen sind (ohne neueren Nachweis). Sie können einen eigenen Vorlauf in Tagen und eine Qualifikation wählen. Ist bereits eine Schulung geplant, steht der Termin dabei; sonst planen Sie mit **Schulung planen** direkt eine Auffrischung für die betroffenen Personen.

Auf der Startseite erscheinen Hinweise, wenn Nachweise abgelaufen sind, in den nächsten 30 Tagen ablaufen oder ein Arbeitsplatz unter der Mindestanzahl liegt.

## Schulungen und Unterweisungen

1. Unter **[Schulungen](url:qualifikationen:schulungen)** → **Schulung planen**: Qualifikation (was mit erfolgreicher Teilnahme nachgewiesen wird), Titel, Termin, Dauer, Ort, Referent/in, Inhalt und die **Teilnehmenden** wählen. Die Schulung erhält eine Nummer (z. B. `SCH-2027-00001`).
2. Bis zum Abschluss können Sie Termin und Teilnehmerliste ändern oder die Schulung mit Grund **absagen**.
3. Drucken Sie die **Unterschriftenliste** für die Unterweisung (mit Inhalt, Unterweisender Person und Unterschriftsfeldern).
4. Nach der Durchführung (frühestens am Schulungstag): **Als durchgeführt abschließen** und je Person das Ergebnis wählen (*teilgenommen / bestanden*, *nicht bestanden*, *nicht erschienen*).

Für jede erfolgreiche Teilnahme entsteht automatisch ein freigegebener Nachweis (gültig ab Schulungstag, Ablauf nach Standard-Gültigkeit). Danach sind Schulung und Teilnehmerliste unveränderlich. Bewahren Sie die unterschriebene Liste auf oder laden Sie den Scan als Nachweisdatei bzw. Personalunterlage hoch.

## Produktion: Hallenmonitor und Terminal

In der Produktion erscheint **nur das Nötigste**:

- **Hallenmonitor**: Das Widget *Qualifikationsabdeckung* zeigt je Arbeitsplatz der Linie nur die **Anzahl** einsetzbarer Personen gegen die Mindestanzahl – **ohne Namen**. Standardmäßig nur knappe und unterdeckte Anforderungen.
- **Stempel-Terminal**: Stempelt sich jemand an einem Arbeitsgang an, für dessen Arbeitsplatz eine Pflichtqualifikation fehlt, abgelaufen ist oder bald abläuft, sieht **nur diese Person** nach der Buchung einen kurzen Hinweis. Die Buchung wird **nie verhindert** – über den Einsatz entscheiden die Vorgesetzten.

## Meine Qualifikationen

Unter **[Meine Qualifikationen](url:qualifikationen:meine)** sieht jede Person ihre eigenen freigegebenen Nachweise mit Status und Ablaufdatum, die eigenen Nachweisdateien und geplante Schulungen. Dafür ist kein Modulrecht nötig; der Benutzer muss im Mitarbeiterstamm zugeordnet sein.

## Rechte und Protokoll

| Recht | erlaubt |
|---|---|
| lesen | Matrix, Abdeckung, Fristen, Nachweise und Schulungen einsehen, Nachweisdateien abrufen (protokolliert) |
| anlegen | Nachweis-Entwürfe erfassen, Schulungen planen, Katalogeinträge und Anforderungen anlegen |
| ändern | Katalog und Anforderungen pflegen, Entwürfe und geplante Schulungen bearbeiten, Schulungen absagen |
| freigeben | Nachweise freigeben, korrigieren, widerrufen; Schulungen abschließen; Protokoll einsehen |
| löschen | Nachweis-Entwürfe sowie unbenutzte Katalogeinträge und Anforderungen löschen |

Standardprofile: *Personalverwaltung* alle Rechte, *Fertigungsleitung* lesen bis freigeben, *Qualitätsbeauftragter* lesen, anlegen, ändern, *Leitung* lesen und freigeben. *Nur Lesen*, *Produktion*, *Terminal*, *Hallenmonitor* und *Betriebsrat* haben keinen Zugriff.

Das **[Protokoll](url:qualifikationen:protokoll)** verzeichnet jede Erfassung, Freigabe, Löschung eines Entwurfs, jeden Dateiabruf und jede Schulungsänderung unveränderlich mit Hash-Kette. `erp_pruefen` prüft Kette und Prüfsummen.

## Datenschutz

Qualifikationsdaten werden nicht an externe KI-Anbieter übermittelt. Die Matrix dient der Arbeitssicherheit und Einsatzplanung, nicht der Leistungs- oder Verhaltenskontrolle; die Einführung ist mit dem Betriebsrat abzustimmen.
