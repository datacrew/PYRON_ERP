---
titel: Stücklistenrevisionen und Änderungswesen (ECO)
bereich: Produktion
modul: aenderungswesen
seiten: aenderungswesen:*
stichworte: Änderungswesen, Änderungsmanagement, Änderungsantrag, ECO, ECR, Engineering Change, Revision, Revisionsstand, Stücklistenrevision, Arbeitsplanrevision, Stückliste, Arbeitsplan, Version, Index, Zeichnungsindex, gültig ab, Gültigkeit, Charge, Ab-Charge, Freigabe, Vier-Augen-Prinzip, beantragen, zurückweisen, ablehnen, zurückziehen, Revisionsvergleich, Vergleich, Fertigungsauftrag, Arbeitsvorbereitung, Konstruktion, GoBD, SHA-256, Änderungsprotokoll, Historie
reihenfolge: 51
---
Unter **Änderungswesen** ändern Sie Stücklisten und Arbeitspläne kontrolliert über **Änderungsanträge (ECO)**: Jede Änderung entsteht als neue **Revision** (Version + 1), wird beantragt, von einer zweiten Person **freigegeben** und gilt dann **ab einem Datum** und optional **ab einer Charge**. Neue Fertigungsaufträge verwenden automatisch die gültige Revision. Freigegebene Revisionen sind **unveränderbar**, die Änderungshistorie ist vollständig.

## Wer darf was?

| Recht im Modul „Änderungswesen" | Erlaubt | Standardprofile |
|---|---|---|
| Lesen | Übersicht, Änderungsanträge, Revisionen, Vergleich, Protokoll und PDF ansehen | alle unten genannten, Nur Lesen |
| Anlegen | Änderungsantrag anlegen, Entwurf bearbeiten, beantragen, zurückziehen | Arbeitsvorbereitung, Produktion, Qualitätsbeauftragter |
| Ändern | Entwurf eines bestehenden Antrags bearbeiten, beantragen, zurückziehen | Arbeitsvorbereitung |
| Freigeben | Antrag freigeben, ablehnen oder zur Überarbeitung zurückgeben | Fertigungsleitung, Leitung |

**Beantragen und Freigeben sind getrennte Rechte.** Zusätzlich gilt das **Vier-Augen-Prinzip**: Wer den Antrag angelegt oder beantragt hat, darf ihn nicht selbst freigeben (abschaltbar über die Einstellung `ERP_ECO_VIER_AUGEN=0`).

## Revisionen

Eine Revision ist eine Stückliste bzw. ein Arbeitsplan eines Erzeugnisses mit **Version**, **Status** und **Gültigkeit**:

| Status | Bedeutung |
|---|---|
| Ohne Änderungswesen | bisherige Stücklisten/Arbeitspläne – frei änderbar wie gewohnt |
| Entwurf (Änderungsantrag) | neue Revision in Arbeit – wird von Fertigungsaufträgen nie verwendet |
| Freigegeben | gültig ab Datum bzw. Charge, **unveränderbar und nicht löschbar** |
| Verworfen | Entwurf eines abgelehnten oder zurückgezogenen Antrags – nur Historie |

Mit dem **ersten Änderungsantrag** für ein Erzeugnis werden dessen bisherige Revisionen eingefroren (Status „Freigegeben"). Ab dann entstehen neue Stücklisten bzw. Arbeitspläne für dieses Erzeugnis nur noch über einen Änderungsantrag; in den [Stammdaten](hilfe:stammdaten) weist ein Hinweis darauf hin.

Unter [Revisionen](url:aenderungswesen:revisionen) sehen Sie je Erzeugnis alle Stände, die **heute gültige** Revision und den zugehörigen Antrag.

## Welche Revision verwendet ein Fertigungsauftrag?

Beim Anlegen eines [Fertigungsauftrags](hilfe:produktion) wird die Revision gewählt, die zum **Starttermin** (sonst Endtermin, sonst heute) gilt:

1. nur freigegebene Revisionen bzw. solche ohne Änderungswesen, nie Entwürfe,
2. „gültig ab"-Datum ist erreicht,
3. hat die Revision eine **Ab-Charge**, gilt sie nur für Aufträge mit **geplanter Charge** gleich oder nach dieser Charge (natürliche Sortierung: `CH-10` liegt nach `CH-9`); Aufträge ohne Charge verwenden weiter die vorherige Revision,
4. davon die höchste Version.

Die geplante Charge tragen Sie im Fertigungsauftrag ein. Ist ein Auftrag einmal **freigegeben**, hat er Material und Arbeitsgänge kopiert – spätere Revisionen ändern **laufende Aufträge nie**.

## Änderungsantrag – Ablauf

1. **Anlegen** (`ECO-JJJJ-nnnn`): Erzeugnis, Titel, Änderungsgrund, Priorität, Referenz (z. B. Zeichnungsindex, Kundenanfrage, 8D-Nummer) und ob **Stückliste** und/oder **Arbeitsplan** geändert werden. Die heute gültige Revision wird als Entwurf kopiert. Je Erzeugnis ist nur **ein offener Antrag** möglich.
2. **Entwurf bearbeiten**: Komponenten bzw. Arbeitsgänge hinzufügen, ändern, entfernen, Basismenge anpassen. Der **Vergleich** mit der Ausgangsrevision wird laufend angezeigt (neu / entfallen / geändert).
3. **Beantragen**: Jede Revision muss Inhalt haben und sich von der Ausgangsrevision unterscheiden. Ab jetzt ist der Entwurf gesperrt.
4. **Freigeben**: Die neuen Revisionen gelten ab „gültig ab" (leer oder Vergangenheit = ab Freigabedatum) und ggf. ab Charge. Der Freigabe-Nachweis wird mit SHA-256-Prüfsumme festgeschrieben. Ist **FA-Entwürfe umstellen** gesetzt, erhalten Fertigungsaufträge im Status *Entwurf*, für die die neue Revision zu ihrem Starttermin gilt, die neue Revision.
5. Alternativ: **Zur Überarbeitung zurückgeben** (zurück in den Entwurf, mit Begründung), **Ablehnen** (mit Begründung) oder **Zurückziehen** – Entwürfe werden dann verworfen.

Den Antrag mit Vergleich, Freigabenachweis und Protokoll erhalten Sie als **PDF**. Wartende Anträge erscheinen für Freigabeberechtigte als Hinweis auf der Startseite.

## Revisionsvergleich

Unter [Vergleich](url:aenderungswesen:vergleich) vergleichen Sie zwei beliebige Revisionen desselben Erzeugnisses – Stücklisten zeilenweise je Komponente (Menge, Position, Bemerkung, Basismenge), Arbeitspläne je Arbeitsgang (Bezeichnung, Arbeitsplatz, Rüst- und Vorgabezeit, Lohngruppe, Lohnart).

## GoBD und Protokoll

Freigegebene und verworfene Revisionen samt Komponenten und Arbeitsgängen sind in der Datenbank gegen Änderung und Löschung geschützt, ebenso freigegebene, abgelehnte und zurückgezogene Anträge; Anträge werden nie gelöscht. Jeder Schritt – Anlegen, jede Positionsänderung, Beantragen, Zurückgeben, Freigabe, umgestellte Fertigungsaufträge – steht im [Änderungsprotokoll](url:aenderungswesen:protokoll). Der Befehl `erp_pruefen` kontrolliert die Schutz-Trigger.

## REST-API

Unter `/api/v1/aenderungswesen/` stehen `antraege/` (Aktionen `position`, `position-entfernen`, `arbeitsgang`, `arbeitsgang-entfernen`, `revision-ergaenzen`, `revision-entfernen`, `beantragen`, `zurueckziehen`, `freigeben`, `ablehnen`, `zurueckweisen`, `vergleich`, `pdf`), `protokoll/`, `revisionen/?artikel=&stichtag=&charge=` (gültige Revision wie im Fertigungsauftrag), `vergleich/?stueckliste_a=&stueckliste_b=` bzw. `arbeitsplan_a`/`arbeitsplan_b` und `kennzahlen/` bereit – mit denselben Rechten wie in der Oberfläche. Fachliche Fehler liefern **409** mit `{"fehler": ...}`.
