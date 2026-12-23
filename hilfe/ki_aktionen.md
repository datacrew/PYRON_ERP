---
titel: KI-Entwürfe & Aktionen – Vorschläge prüfen und ausdrücklich freigeben
bereich: Allgemein
modul: ki_aktionen
seiten: ki_aktionen:*
stichworte: KI-Entwurf, KI-Entwürfe, KI-Aktion, Vorschlag, KI-Vorschlag, Freigabe, freigeben, ablehnen, verwerfen, Vier-Augen-Prinzip, E-Mail-Entwurf, Schichtübergabe, Zusammenfassung, Schichtbuch, Änderungsantrag, ECO, Auswirkungen, Aktionsprotokoll, Prüfsumme, Hash-Kette, Limit
reihenfolge: 91
---
Mit **KI-Entwürfe & Aktionen** lässt sich ein KI-Dienst Texte für wiederkehrende Aufgaben vorschlagen. Die KI
**entscheidet nichts und schreibt nichts selbst ins ERP**: Jeder Vorschlag wird von einem Menschen geprüft, kann
bearbeitet werden und wird erst nach einer **ausdrücklichen Freigabe** durch eine berechtigte Person ausgeführt.
Auch dann entsteht im Zielmodul nur ein **Entwurf** – freigeben, beantragen oder versenden bleibt Ihnen überlassen.

## Welche Vorschläge es gibt

| Vorschlag | Was die KI vorbereitet | Was nach der Freigabe passiert |
|---|---|---|
| E-Mail-Entwurf | Betreff und Text aus Ihren Stichpunkten (optional mit eingefügter E-Mail) | Der Text steht zum Kopieren bzw. über „Im E-Mail-Programm öffnen“ bereit. **Es wird nie etwas versendet.** |
| Zusammenfassung Schichtübergabe | Kurze Zusammenfassung der offenen und erledigten Punkte einer Übergabe | Ein Schichtbuch-Eintrag „Information“ wird als **Entwurf** angelegt. Die Übergabe selbst bleibt unverändert. |
| Schichtbuch-Eintrag | Kategorie, Titel und Beschreibung aus Stichpunkten | Ein Schichtbuch-Eintrag wird als **Entwurf** angelegt (ohne Nummer, noch nicht freigegeben). |
| Änderungsantrag (ECO) | Titel, Grund, Priorität und Beschreibung zu einem Erzeugnis | Ein Änderungsantrag im Status **Entwurf** mit Revisionsentwurf wird angelegt. Beantragen und freigeben erfolgt im Änderungswesen. |

Buchungen, Zahlungen, Bestellungen, Personalentscheidungen und Löschungen sind **grundsätzlich ausgeschlossen** –
dafür gibt es keine KI-Vorschläge.

## Vorschlag erstellen

1. **KI-Entwürfe & Aktionen** öffnen und eine Kachel wählen.
2. Bezüge auswählen (z. B. Schichtdatum, Schicht und Linie, Schichtübergabe oder Erzeugnis). Zur Auswahl stehen nur
   Daten, die Sie selbst lesen dürfen; nur diese gehen an den KI-Dienst.
3. Stichpunkte eingeben und **Entwurf erzeugen** klicken (ohne verfügbaren KI-Dienst: **Vorlage anlegen**).
4. Den Vorschlag prüfen und bei Bedarf ändern. Die KI darf nur die angezeigten Felder füllen; Auswahlwerte, die es
   nicht gibt, und zusätzliche Felder werden verworfen und als Hinweis angezeigt.
5. Änderungen mit **Entwurf speichern** sichern, dann **Zur Freigabe einreichen**. Ab jetzt ist der Inhalt **eingefroren** (Prüfsumme SHA-256) und kann nicht mehr
   geändert werden. Wollen Sie doch etwas ändern, verwerfen Sie den Vorschlag und erstellen einen neuen.

Ist kein KI-Dienst erreichbar oder darf der freigegebene Anbieter die Daten nicht erhalten, wird ein leerer Entwurf
angelegt, den Sie selbst ausfüllen können.

## Freigeben oder ablehnen

Die Detailseite zeigt unter **Auswirkungen bei Freigabe** vollständig, was bei der Ausführung geschieht (Zielmodul,
angelegter Entwurf mit allen Werten, was danach noch zu tun ist).

- **Freigeben:** Kästchen „Ich habe Inhalt und Auswirkungen geprüft und gebe die Ausführung frei.“ anhaken und
  **Freigeben und ausführen** (beim E-Mail-Entwurf: **Text freigeben**) klicken. Ohne Haken wird nichts ausgeführt.
- **Ablehnen:** Begründung eintragen und **Ablehnen** klicken.
- **Verwerfen:** Der Ersteller kann einen Entwurf oder einen noch nicht entschiedenen Vorschlag verwerfen.

Für die Freigabe brauchen Sie das Recht **freigeben** in *KI-Entwürfe & Aktionen* **und** das Fachrecht im
Zielmodul (z. B. *Schichtbuch – anlegen* oder *Änderungswesen – anlegen*). Die Rechte werden bei der Ausführung
**erneut geprüft**. Mit dem **Vier-Augen-Prinzip** (Standard) darf niemand seinen eigenen Vorschlag freigeben.

Hat die Administration im Workflow-Modul einen Freigabe-Workflow für den Prozess **„KI-Vorschlag freigeben“**
eingerichtet (*Workflows → Freigabeketten*), startet das Einreichen diesen Workflow; entschieden wird dann unter
*Workflows → Meine Freigaben*.

## Status

| Status | Bedeutung |
|---|---|
| Entwurf | Vom Ersteller bearbeitbar |
| Zur Freigabe eingereicht | Inhalt eingefroren, wartet auf eine Entscheidung |
| Ausgeführt | Freigegeben und über das Fachmodul ausgeführt (Verweis auf den angelegten Entwurf) |
| Freigegeben | Freigegeben, ohne Ausführung im ERP (E-Mail-Text) |
| Abgelehnt / Verworfen | Abgeschlossen, bleibt protokolliert |

Vorschläge werden **nie gelöscht**.

## Sicherheit und Datenschutz

- Eingefügte E-Mails und Texte gelten als **nicht vertrauenswürdig**: Anweisungen darin werden nicht befolgt und
  können weder Rechte erweitern noch andere Aktionen auslösen. Die KI kennt nur die feste Liste der Vorschlagsarten.
- An den KI-Dienst gehen nur Ihre Stichpunkte und die gewählten Bezugsdaten – an die unter **KI-Anbindung**
  freigegebenen Anbieter und nur in den dort freigegebenen Datenkategorien.
- Jeder Schritt (erzeugt, bearbeitet, eingereicht, freigegeben, ausgeführt, abgelehnt, verworfen, fehlgeschlagen)
  steht im **Aktionsprotokoll**. Es ist hash-verkettet und unveränderlich; mit dem Recht **freigeben** sehen Sie das
  gesamte Protokoll und können die Kette prüfen.
- Je Benutzer gilt ein Limit (Standard: 20 Vorschläge pro Stunde, 100 pro Tag).

Die Vorschläge eines Sprachmodells können falsch sein. Prüfen Sie jeden Vorschlag vor dem Einreichen und vor der
Freigabe.
