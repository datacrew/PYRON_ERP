---
titel: KI-Assistent – Fragen an das ERP stellen (nur lesend)
bereich: Allgemein
modul: assistent
seiten: assistent:*
stichworte: KI-Assistent, Assistent, Frage, Fragen, natürliche Sprache, Chat, Quelle, Quellen, Quellenangabe, Datenstand, unsicher, nicht belegt, Anfrageprotokoll, Anfragelimit, Datenschutz, lesend
reihenfolge: 90
---
Der **KI-Assistent** beantwortet Fragen in natürlicher Sprache zur ERP-Hilfe und zu ERP-Daten, die Sie ohnehin
lesen dürfen. Jede Antwort nennt ihre **Quellen** mit Verweis auf den Datensatz und den **Datenstand**. Der Assistent
ist **rein lesend**: Er bucht nichts, ändert keinen Status und gibt nichts frei.

## Frage stellen

1. **KI-Assistent** öffnen und die Frage eingeben, z. B.
   - „Wie lege ich eine Rücksendung an?"
   - „Welche Aufträge der Linie L1 sind wegen fehlendem Material gefährdet?"
   - „Erkläre die Abweichung zwischen Vor- und Nachkalkulation von FA-2027-00012."
   - „Wie ist die Termintreue?"
2. **Fragen** klicken. Die Antwort erscheint mit Verweisen wie **[Q1]**; ein Klick springt zur Quelle in der Liste
   darunter, von dort öffnen Sie den Datensatz.

**Tipp:** Nennen Sie Belegnummern (Fertigungsauftrag, Kundenauftrag, Bestellung, Retoure, Kalkulation),
Artikelnummern, eine Produktionslinie oder einen Fachbegriff. Der Assistent sucht nach festen Regeln – er stellt
keine eigenen Datenbankabfragen.

## Was der Assistent liest

| Quelle | Voraussetzung (Leserecht) |
|---|---|
| Hilfeartikel | Artikel, die Sie in der Hilfe sehen |
| Artikel (mit Lagerbestand) | Stammdaten (Bestand nur mit Recht Lager) |
| Fertigungsaufträge | Produktion |
| Kundenaufträge | Vertrieb |
| Bestellungen | Einkauf |
| Retouren | Retouren (RMA) |
| Kalkulationen, Soll/Ist-Vergleich | Kalkulation |
| Gefährdete Aufträge | Engpassradar |
| Produktionskennzahlen | Kennzahlen |

Ohne das jeweilige Leserecht wird die Quelle **weder gelesen noch an einen KI-Dienst übermittelt**. Verweise auf
Datensätze erscheinen nur, wenn Sie die Zielseite öffnen dürfen. Inhalte aus **DMS und Postfach** liest der
Assistent nicht.

## Antwort richtig lesen

- **[Q1], [Q2] …** – die Aussage stützt sich auf diese Quelle.
- **nicht belegt** – der Absatz enthält keinen Quellenverweis; bitte anhand der Quellen prüfen.
- **(unsicher)** – die KI kennzeichnet Aussagen, die nicht aus den Quellen stammen.
- **Datenstand** – Zeitpunkt der Abfrage und der älteste Datenstand der Quellen (z. B. Cache des Engpassradars).
- Verweise auf nicht vorhandene Quellen werden entfernt und gemeldet.

Die Antwort eines Sprachmodells kann falsch sein. Maßgeblich sind immer die verlinkten Datensätze.

## Ohne KI-Dienst

Ist kein KI-Dienst freigegeben, die KI-Anbindung abgeschaltet oder darf der Dienst die Datenkategorien der Quellen
nicht erhalten, zeigt der Assistent **nur die gefundenen Quellen** an. Darf der Dienst nur einen Teil erhalten,
wird nur dieser Teil übermittelt; die übrigen Quellen stehen trotzdem in der Liste.

## Datenschutz

- Übermittelt werden nur Ihre Frage und die angezeigten Quellen – an die unter **KI-Anbindung** freigegebenen
  Anbieter und nur in den dort freigegebenen Datenkategorien. Der Hinweiskasten zeigt Anbieter und Verarbeitungsort.
- Geben Sie keine personenbezogenen Daten in die Frage ein, die nicht nötig sind.
- Jede Anfrage wird im **Anfrageprotokoll** festgehalten (Zeitpunkt, Benutzer, Status, verwendete Quellen,
  KI-Anbieter). Der Fragetext selbst wird standardmäßig **nicht** gespeichert, nur eine Prüfsumme und die Länge.
- Sie sehen Ihre eigenen Anfragen; mit dem Recht **freigeben** sieht man alle (Kontrolle/Datenschutz).

## Anfragelimit

Je Benutzer gilt ein Limit (Standard: 10 Fragen pro Minute und 200 pro Tag). Ist es erreicht, versuchen Sie es
später erneut.
