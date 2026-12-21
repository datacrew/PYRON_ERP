---
titel: Personal – Personalakten, Vertragsverläufe und Personalunterlagen
bereich: Personal
modul: personal
seiten: personal:*
stichworte: Personal, Personalakte, Personalstamm, Personalstammdaten, Mitarbeiter, Vertrag, Arbeitsvertrag, Vertragsstand, Vertragsverlauf, Vertragsänderung, Entgelt, Entgeltänderung, Stundenlohn, Monatsgehalt, Lohngruppe, Mindestlohn, Eintritt, Austritt, Befristung, Probezeit, Wochenarbeitszeit, Arbeitszeitmodell, Team, Kostenstelle, Stichtag, Wissensstand, Korrektur, Freigabe, Personalunterlage, Unterlagen, Aufbewahrung, Aufbewahrungsfrist, Frist, Fristen, Arbeitserlaubnis, Änderungsprotokoll, Protokoll, Meine Personaldaten, Datenschutz
reihenfolge: 42
---
Im Modul **Personal** verwalten Sie die Personalakten Ihrer Beschäftigten: persönliche Stammdaten, den **historisierten Vertragsverlauf** (Beschäftigungszeitraum, Arbeitszeit, Team, Kostenstelle, Lohngruppe, Entgelt) und **Personalunterlagen** mit Fristen. Jede Änderung wird **unveränderlich protokolliert**.

Sie finden das Modul im Menü unter **[Personal](url:personal:index)**. Personaldaten sind besonders schutzbedürftig – das Modul sehen nur Benutzer mit dem Recht *Personal*. Entgeltangaben und Unterlagen sind zusätzlich durch eigene Rechte geschützt (siehe unten).

## Personalakte anlegen

1. Der Mitarbeiter muss im **Mitarbeiterstamm** (Stammdaten → Mitarbeiter) vorhanden sein. Die Personalnummer kommt von dort.
2. Klicken Sie auf **+ Personalakte** und wählen Sie den Mitarbeiter.
3. Erfassen Sie die persönlichen Angaben (Geburtsdatum, Anschrift, private Erreichbarkeit, Notfallkontakt).

Die Übersicht weist darauf hin, wenn aktive Mitarbeiter noch keine Personalakte haben.

Ändern Sie Stammdaten über **Stammdaten** in der Personalakte. Geben Sie optional einen **Grund** an. Vorher- und Nachher-Wert stehen im Änderungsprotokoll.

## Vertragsstände: Änderungen mit „gültig ab“

Der Vertrag wird als Folge von **Vertragsständen** geführt. Jeder Stand enthält:

- **Gültig ab** – ab diesem Tag gilt der Stand. Er gilt bis zum Tag vor dem nächsten Stand („gültig bis“ wird automatisch berechnet).
- **Art der Änderung** (Eintritt, Vertragsänderung, Entgeltänderung, Team-/Kostenstellenwechsel, Verlängerung der Befristung, Austritt) und **Quelle** (Arbeitsvertrag, Änderungsvertrag, Tarif, Betriebsvereinbarung, Gesetz, Kündigung …) mit **Beleg/Referenz**.
- **Beschäftigungszeitraum**: Eintritt, Austritt, Befristung, Probezeit.
- **Arbeitszeit**: Wochenstunden und Arbeitszeitmodell.
- **Organisation**: Team, Kostenstelle, Tätigkeit.
- **Entgelt**: Lohngruppe, Stundenlohn oder Monatsgehalt.

So erfassen Sie eine Änderung:

1. Öffnen Sie die Personalakte und klicken Sie auf **+ Vertragsänderung**. Die Werte des aktuellen Stands sind vorbelegt.
2. Setzen Sie **Gültig ab**, ändern Sie die betroffenen Felder und wählen Sie Art und Quelle.
3. **Als Entwurf speichern** oder **Speichern und freigeben**.

Ein **Entwurf** wirkt noch nicht. Erst mit der **Freigabe** erhält der Stand eine Vorgangsnummer (z. B. `PV-2027-00001`) und wird wirksam. Ab dann ist er **unveränderlich** und nicht löschbar.

Pro Tag gilt nur ein Stand. Eine zweite Änderung mit demselben „gültig ab“ erfassen Sie als Korrektur.

## Stichtag und Wissensstand

Auf der Personalakte wählen Sie oben einen **Stichtag**. Angezeigt wird der an diesem Tag gültige Stand und, ob der Mitarbeiter an diesem Tag beschäftigt war. Darunter steht der vollständige Verlauf mit „gültig ab / gültig bis“.

Mit **Wissensstand** (Datum) sehen Sie den Datenstand so, wie er am Ende dieses Tages bekannt war. Spätere Korrekturen bleiben dabei unberücksichtigt. Das beantwortet z. B. die Frage: „Mit welchem Stundenlohn wurde im März abgerechnet, bevor der Fehler korrigiert wurde?“

Auch die Übersicht hat einen Stichtag: Sie zeigt für jede Akte den an diesem Tag gültigen Stand.

## Korrektur eines freigegebenen Stands

Ein Erfassungsfehler wird nicht überschrieben:

1. Klicken Sie in der Personalakte in der Zeile des Stands auf **Korrigieren**.
2. Es entsteht ein Entwurf mit denselben Werten und demselben „gültig ab“. Korrigieren Sie die Werte und geben Sie den **Korrekturgrund** an.
3. Geben Sie die Korrektur frei.

Der ursprüngliche Stand bleibt erhalten und ist als „durch Korrektur ersetzt“ gekennzeichnet. Ab der Freigabe gilt die Korrektur für den gesamten Zeitraum des ursprünglichen Stands.

## Mindestlohn

Liegt der effektive Stundenlohn unter dem gesetzlichen Mindestlohn (Standard 13,90 €/h, Einstellung `ERP_MINDESTLOHN`), zeigt das ERP eine Warnung. Bei Monatsgehalt wird so gerechnet: Monatsgehalt ÷ (Wochenstunden × 13/3).

Freigeben können Sie einen solchen Stand nur mit einer **Begründung**, z. B. für eine Ausnahme nach § 22 MiLoG (Auszubildende, bestimmte Praktika). Die Übersicht und die Startseite weisen auf Beschäftigte unter dem Mindestlohn hin. Diese Hinweise sehen nur Benutzer mit Entgelt-Recht.

## Abgleich mit dem Mitarbeiterstamm

Nach jeder Freigabe überträgt das ERP den **heute gültigen** Stand in den Mitarbeiterstamm:

- **Lohngruppe** (Code der Lohngruppe),
- **Stundenlohn**, nur bei Entgeltart Stundenlohn (Grundlage für Akkord und Zeitauswertungen),
- **Aktiv**: nach dem Austritt wird der Mitarbeiter inaktiv.

Stände mit einem „gültig ab“ in der Zukunft wirken erst ab diesem Tag. Mit **Mitarbeiterstamm abgleichen** auf der Übersicht übernehmen Sie inzwischen fällig gewordene Stände für alle Akten. Jede Übernahme steht im Änderungsprotokoll.

## Personalunterlagen

Im Abschnitt **Unterlagen** der Personalakte laden Sie mit **Hochladen** Dateien hoch, z. B. Arbeitsverträge, Bescheinigungen oder eine Arbeitserlaubnis.

- Jede Unterlage erhält eine Nummer (`PU-…`) und eine SHA-256-Prüfsumme. Datei, Titel und Kategorie sind danach **unveränderlich**.
- **Frist / Ablaufdatum** (z. B. Ablauf der Arbeitserlaubnis) erscheint unter **[Fristen](url:personal:fristen)**, bis Sie sie als erledigt markieren.
- **Aufbewahren bis**: Bis zu diesem Datum kann die Unterlage nicht gelöscht werden. Ist das Feld leer, gilt die Unterlage als unbefristet aufzubewahren und ist nicht löschbar. Sie können die Frist verlängern, aber nicht in die Vergangenheit setzen.
- **Im Mitarbeiterbereich sichtbar**: Der Mitarbeiter sieht die Unterlage unter „Meine Personaldaten“.

Jeder Download wird protokolliert.

## Fristen

Die Seite **[Fristen](url:personal:fristen)** listet für die nächsten 60 Tage (einstellbar):

- auslaufende Befristungen,
- Ende der Probezeit,
- bevorstehende Austritte,
- offene Unterlagenfristen (nur mit Recht *Personalunterlagen*).

Die Startseite zeigt einen Hinweis, wenn in den nächsten 30 Tagen Fristen anstehen.

## Meine Personaldaten

Jeder Benutzer, der einem Mitarbeiter zugeordnet ist (Stammdaten → Mitarbeiter → Benutzer), sieht unter **[Meine Personaldaten](url:personal:meine)**:

- die eigenen Stammdaten,
- den eigenen Vertragsverlauf,
- die für ihn freigegebenen Unterlagen.

Dafür ist kein Personal-Recht nötig. Daten anderer Mitarbeiter sind dort nie sichtbar. Änderungswünsche richten Sie an die Personalabteilung; Anträge über den Mitarbeiterbereich sind noch nicht möglich.

## Änderungsprotokoll

Das **[Protokoll](url:personal:protokoll)** enthält jede Änderung: Anlage und Änderung von Akten, Entwürfe, Freigaben, Abgleiche, Hochladen, Ändern, Abrufen und Löschen von Unterlagen. Zu jedem Eintrag gehören Zeitpunkt, Benutzer, Vorher/Nachher und Grund.

Die Einträge sind durch eine Hash-Kette verbunden und auf Datenbankebene unveränderlich. `erp_pruefen` prüft die Kette. Ohne Entgelt-Recht werden Entgeltwerte im Protokoll als `***` angezeigt.

## Rechte

| Recht | Wofür |
|---|---|
| **Personal** – lesen | Übersicht, Personalakten, Verlauf, Fristen |
| **Personal** – anlegen / ändern | Akten anlegen, Stammdaten ändern, Vertragsstände als Entwurf erfassen, Korrekturen anlegen, Teams und Arbeitszeitmodelle pflegen |
| **Personal** – freigeben | Vertragsstände freigeben, Änderungsprotokoll, Abgleich mit dem Mitarbeiterstamm |
| **Personal** – löschen | Entwürfe löschen |
| **Personal – Entgelt** – lesen / ändern | Lohngruppe, Stundenlohn, Monatsgehalt sehen bzw. erfassen; Lohngruppen pflegen. Ohne dieses Recht übernimmt ein neuer Stand die Entgeltwerte des Vorgängers unverändert. |
| **Personalunterlagen** – lesen / anlegen / ändern / löschen | Unterlagen ansehen und herunterladen, hochladen, Fristen ändern, nach Ablauf der Aufbewahrung löschen |

Das Profil **Personalverwaltung** hat alle drei Rechte vollständig. **Leitung** liest Akten und Entgelt, aber keine Unterlagen. **Nur Lesen** und **Betriebsrat** haben keinen Zugriff.

## Datenschutz

- Personaldaten gehören zur KI-Datenkategorie *Personal*. Diese ist **nur für lokale KI-Anbieter** zulässig. Der KI-Assistent liest keine Personaldaten.
- Personaldaten stehen nicht im allgemeinen Audit-Log, sondern nur im Personalprotokoll.
- Vor dem Produktivbetrieb mit dem Datenschutzbeauftragten und dem Betriebsrat abstimmen: Datenschutzkonzept, Betriebsvereinbarung, Aufbewahrungs- und Löschfristen.
