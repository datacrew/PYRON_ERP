---
titel: Vertragsverwaltung mit Fristen
bereich: Verwaltung
modul: vertraege
seiten: vertraege:*
stichworte: Vertrag, Verträge, Vertragsverwaltung, Vertragsmanagement, Kundenvertrag, Lieferantenvertrag, Rahmenvertrag, Wartungsvertrag, Servicevertrag, Mietvertrag, Leasing, Lizenz, SaaS, Versicherung, NDA, Laufzeit, Erstlaufzeit, Mindestlaufzeit, Kündigung, Kündigungsfrist, Kündigungstermin, kündigen, Verlängerung, Verlängerungsautomatik, stillschweigende Verlängerung, Wiedervorlage, Frist, Fristen, Fristenkalender, Erinnerung, Vertragsende, Nachtrag, Version, Versionshistorie, Freigabe, Workflow, DMS, Vertragsdokument, Jahreswert, GoBD, SHA-256, Änderungsprotokoll
reihenfolge: 53
---
Unter **Verträge** verwalten Sie Kunden-, Lieferanten- und sonstige Verträge (z. B. Miete, Versicherung) mit Laufzeit, Kündigungsfrist und Verlängerungsautomatik. PYRON ERP berechnet daraus die **Fristen** – letzter Kündigungstag, automatische Verlängerung, Vertragsende, Wiedervorlage –, zeigt sie im **Fristenkalender** und erinnert die Verantwortlichen rechtzeitig. Jede Änderung erzeugt eine neue **Version**, die Historie ist vollständig.

## Wer darf was?

| Recht im Modul „Verträge" | Erlaubt | Standardprofile |
|---|---|---|
| Lesen | Übersicht, Vertragsliste, Details, Versionen, Fristenkalender, Protokoll und PDF ansehen | alle unten genannten, Leitung, Buchhaltung, Nur Lesen |
| Anlegen | Vertrag erfassen, Dokumente hochladen bzw. verknüpfen | Vertragsverwaltung, Sachbearbeiter Einkauf, Vertrieb |
| Ändern | Vertrag bearbeiten (Nachtrag), kündigen, verlängern, beenden, Fristen anlegen und erledigen, Vertragsarten pflegen | Vertragsverwaltung, Sachbearbeiter Einkauf, Vertrieb |
| Freigeben | Vertragsentwurf freigeben (aktiv setzen) | Vertragsverwaltung, Leitung |
| Löschen | Vertragsentwurf stornieren | Vertragsverwaltung |

Verträge werden **nie gelöscht** – Entwürfe werden storniert, laufende Verträge gekündigt bzw. beendet.

### Vertrauliche Verträge

Mit dem Häkchen **Vertraulich** ist ein Vertrag – samt Fristen, Versionen, PDF, Protokoll und Kennzahlen – nur noch für den **Verantwortlichen**, den **Ersteller**, Mitglieder der ausgewählten **berechtigten Gruppen** und Administratoren sichtbar. Alle anderen sehen ihn weder in Listen noch im Fristenkalender oder in der REST-API (Detailaufrufe liefern „nicht gefunden“). Berechtigte Gruppen lassen sich nur bei vertraulichen Verträgen wählen; jede Änderung der Gruppen wird als neue Version festgeschrieben. Das Leserecht im Modul bleibt Voraussetzung. Mit dem Vertrag verknüpfte DMS-Dokumente unterliegen zusätzlich den Rechten des DMS.

## Vertrag erfassen

Über [Neuer Vertrag](url:vertraege:neu) legen Sie einen Vertrag an; er erhält die Nummer `V-JJJJ-nnnn` und beginnt als **Entwurf**:

* **Typ**: Kundenvertrag, Lieferantenvertrag oder sonstiger Vertrag. Kunden- und Lieferantenverträge brauchen einen [Geschäftspartner](hilfe:stammdaten), der als Kunde bzw. Lieferant gekennzeichnet ist; bei sonstigen Verträgen genügt ein Freitext (z. B. Vermieter).
* **Vertragsart** (Rahmen-, Liefer-, Wartungsvertrag, Lizenz, Miete, Versicherung, NDA …) – unter [Vertragsarten](url:vertraege:arten) erweiterbar.
* **Beginn**, **Erstlaufzeit** in Monaten bzw. **Laufzeitende** (leer = unbefristet) und optional eine **Mindestlaufzeit**.
* **Kündigungsfrist** (Tage, Wochen oder Monate) und bei unbefristeten Verträgen die **Ausrichtung** (jederzeit, zum Monats-, Quartals-, Halbjahres- oder Jahresende).
* **Verlängerungsautomatik**: Ohne Kündigung verlängert sich der Vertrag am Laufzeitende um die angegebenen Monate.
* **Betrag** mit Währung und Zahlungsrhythmus (einmalig, monatlich, vierteljährlich, halbjährlich, jährlich) – daraus ergibt sich der **Jahreswert**.
* **Verantwortlicher** (erhält die Erinnerungen), **Vorlauf für Erinnerungen** in Tagen sowie eine optionale **Wiedervorlage** mit Text.

## Fristen

Die automatischen Fristen werden bei jeder Änderung und täglich neu berechnet:

| Vertrag | Frist |
|---|---|
| befristet mit Verlängerungsautomatik | **Letzter Kündigungstag** (Laufzeitende minus Kündigungsfrist) und **automatische Verlängerung** am Laufzeitende |
| befristet ohne Verlängerung | **Vertragsende** – Anschluss rechtzeitig prüfen |
| unbefristet mit Mindestlaufzeit | letzter Kündigungstag zum Ende der Mindestlaufzeit |
| gekündigt | **Vertragsende** zum Kündigungstermin |
| Wiedervorlage gesetzt | **Wiedervorlage** am angegebenen Tag |

Endet die Kündigungsfrist an einem Monatsletzten, zählt die Frist ebenfalls zum Monatsletzten (z. B. 3 Monate zum 31.12. → letzter Kündigungstag 30.09.). Zusätzlich legen Sie in der Vertragsansicht **eigene Fristen** an (sonstige Frist oder Wiedervorlage). Eine Frist wird ab „Erinnern ab" (Datum minus Vorlauf) als fällig angezeigt; mit **Erledigt** und optionaler Bemerkung schließen Sie sie ab.

## Fristenkalender und Erinnerung

Der [Fristenkalender](url:vertraege:kalender) zeigt alle offenen Fristen als Liste **„Fällig"** (überfällig und im Erinnerungszeitraum) oder als **Monatsansicht**, filterbar nach Vertragstyp und „nur meine Verträge". Die Ampel zeigt rot = überfällig, gelb = im Erinnerungszeitraum, grün = später.

Der Hintergrundjob **„Verträge: Fristenüberwachung"** ([Jobs](hilfe:jobs), täglich) erledigt automatisch:

1. Verträge mit Verlängerungsautomatik, deren Laufzeitende überschritten ist, werden **verlängert** (Version + Protokoll).
2. Abgelaufene Verträge ohne Verlängerung und gekündigte Verträge nach dem Kündigungstermin werden **beendet**.
3. Für neu fällige Fristen geht **einmal** eine Sammel-E-Mail an den Verantwortlichen (sonst an den Ersteller) über das Versandpostfach des [Postfachs](hilfe:postfach); abschaltbar mit `ERP_VERTRAEGE_MAIL=0`. Außerdem erscheinen fällige Fristen als Hinweis auf der Startseite und das Ereignis `vertraege.frist_faellig` wird ausgelöst.

## Freigabe

Ein Entwurf wird mit **Freigeben** aktiv. Die Freigabe schreibt einen Nachweis mit den wesentlichen Vertragsdaten, Freigeber und Zeitpunkt samt **SHA-256-Prüfsumme** fest. Ist unter [Workflows](hilfe:workflows) eine Freigabekette für den Prozess **„Vertragsfreigabe“** (`vertraege.freigabe`) aktiv – z. B. ab einem Jahreswert –, ist die Freigabe erst nach genehmigtem Workflow möglich; der Workflow wird direkt in der Vertragsansicht gestartet.

## Kündigen, verlängern, beenden

* **Kündigen**: wer kündigt (wir, Vertragspartner, einvernehmlich), Eingangsdatum und Grund. PYRON ERP schlägt den nächstmöglichen fristgerechten Termin vor; ein früheres Ende ist nur einvernehmlich (Aufhebung) möglich. Der Vertrag bleibt bis zum Kündigungstermin „gekündigt" und wird dann automatisch beendet.
* **Verlängern**: Laufzeitende manuell um eine Anzahl Monate fortschreiben.
* **Beenden**: Vertrag sofort bzw. zu einem Datum beenden (z. B. Aufhebungsvertrag).

## Dokumente (DMS)

In der Vertragsansicht laden Sie Vertragsdokumente hoch (Dokumentart „Vertrag", mit dem Vertragspartner verknüpft, Volltextsuche/OCR im [DMS](hilfe:dms)) oder verknüpfen ein vorhandenes DMS-Dokument über seine Nummer. „Verknüpfung entfernen" löst nur die Zuordnung – das Dokument bleibt im DMS erhalten.

## Versionen, GoBD und Protokoll

Jede Änderung der Vertragsdaten (Nachtrag), jede Freigabe, Kündigung, Verlängerung und Beendigung erzeugt eine neue **Version** mit vollständigem Vertragsstand, Liste der Änderungen (alt → neu) und SHA-256-Prüfsumme, die an die Vorversion gekettet ist. Unter **Versionen** sehen Sie jeden Stand und den Unterschied zur Vorversion. Versionen und Protokolleinträge sind in der Datenbank gegen Änderung und Löschung geschützt, Verträge gegen Löschung; beendete und stornierte Verträge sind unveränderbar. Alle Schritte stehen im [Vertragsprotokoll](url:vertraege:protokoll); der Befehl `erp_pruefen` kontrolliert die Schutz-Trigger.

Das **Vertragsblatt** (PDF) enthält Stammdaten, Fristen, Dokumente, Freigabenachweis und Versionen.

## REST-API

Unter `/api/v1/vertraege/` stehen `vertraege/` (Anlegen, Ändern per PATCH mit `anlass`, Aktionen `freigeben`, `kuendigen`, `verlaengern`, `beenden`, `stornieren`, `fristen` (GET/POST), `versionen`, `dokumente` (GET/POST), `pdf`), `fristen/?faellig=true` (Aktion `erledigen`), `arten/`, `protokoll/` und `kennzahlen/` bereit – mit denselben Rechten wie in der Oberfläche. Fachliche Fehler liefern **409** mit `{"fehler": ...}`.
