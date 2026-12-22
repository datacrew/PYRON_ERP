---
titel: Datenqualität – Audit- und Datenqualitäts-Cockpit
bereich: Verwaltung
modul: datenqualitaet
seiten: datenqualitaet:*
stichworte: Datenqualität, Cockpit, Audit, Prüfung, Befund, Befunde, Stammdaten, fehlend, unvollständig, widersprüchlich, Dublette, doppelt, EAN, Einkaufspreis, Verkaufspreis, Stückliste, Arbeitsplan, Adresse, IBAN, USt-IdNr., Zahlungsbedingung, Firmendaten, Nummernkreis, Postfach, Worker, GoBD, Trigger, Hash-Kette, Prüfsumme, Integrität, erp_pruefen, zuständig, Zuständigkeit, akzeptiert, Ausnahme, behoben
reihenfolge: 94
---
Das **Datenqualitäts-Cockpit** zeigt fehlende oder widersprüchliche Stammdaten und Einstellungen und bündelt die
Ergebnisse der technischen Integritätsprüfungen (GoBD-Trigger, Hash-Ketten, Prüfsummen). Jeder **Befund** nennt die
**Ursache** – was fehlt oder widerspricht sich, welche Folgen hat das, was ist zu tun – und **verweist auf die
betroffene Stelle** (z. B. den Artikel, den Geschäftspartner oder die Firmendaten).

Das Cockpit **ändert selbst keine Daten**. Korrigiert wird immer in der betroffenen Stelle (Link im Befund);
GoBD-geschützte Daten werden nie verändert.

## Übersicht

- Oben: Zahl der offenen, kritischen, in Bearbeitung befindlichen Befunde, der Befunde **ohne Zuständigkeit** und
  der akzeptierten Ausnahmen – ein Klick filtert die Liste.
- Schaltflächen je **Bereich**: Stammdaten, Einstellungen, Integrität (GoBD).
- Filter **Status**, **Stufe** (kritisch, Warnung, Hinweis), **Prüfregel**, **Zuständig** („mir zugewiesen“,
  „niemand“ oder eine Person) und **Suche**.
- In der Liste führt der Titel zum Befund, der Link darunter direkt zur betroffenen Stelle.

Sie sehen nur Befunde aus Modulen, in denen Sie **lesen** dürfen: Stammdatenbefunde z. B. nur mit Recht
*Stammdaten*, den Befund zum Hintergrund-Worker nur mit Recht *Hintergrundaufträge*. Integritätsbefunde sehen nur
die Verwaltung und Benutzer mit Recht *Datenqualität – freigeben*.

## Befund bearbeiten

1. **Übernehmen** weist den Befund Ihnen zu und setzt ihn auf *in Bearbeitung*. Alternativ unter **Zuständig** eine
   andere Person wählen (angeboten werden nur Personen, die den Befund sehen und bearbeiten dürfen).
2. Über den Link **Betroffene Stelle** den Datensatz öffnen und korrigieren.
3. **Erneut prüfen** führt die Prüfregel sofort aus. Meldet sie den Befund nicht mehr, ist er **behoben**.

Weitere Möglichkeiten:

- **Status** *offen* bzw. *in Bearbeitung* setzen, optional mit Begründung.
- **Akzeptiert (bewusste Ausnahme)** – z. B. ein Kunde, der bewusst ohne Zahlungsbedingung geführt wird. Erfordert das
  Recht *freigeben* und eine Begründung. Akzeptierte Befunde zählen nicht mehr als offen, bleiben aber sichtbar und
  werden automatisch behoben, wenn die Ursache entfällt.
- **Notiz** für Absprachen.

*Behoben* lässt sich nicht von Hand setzen – so bleibt die Übersicht verlässlich. Taucht ein behobener Mangel wieder
auf, wird der Befund automatisch wieder geöffnet (Verlauf „Wieder aufgetreten“).

## Prüfung

Die Prüfung läuft **täglich automatisch** (Zeitplan „Datenqualität prüfen“) und auf Knopfdruck mit **Jetzt prüfen**
(Recht *ändern*). Läuft ein Hintergrund-Worker, wird die Prüfung als Auftrag eingereiht, sonst sofort ausgeführt.
**Prüfläufe** zeigt jeden Lauf mit neuen, wieder aufgetretenen, behobenen und offenen Befunden sowie Regeln, die nicht
ausgeführt werden konnten.

## Prüfregeln

**Prüfregeln** listet alle Regeln mit Beschreibung und Zahl offener Befunde.

| Bereich | Prüfregel |
|---|---|
| Stammdaten | Einkaufsartikel ohne Einkaufspreis; Verkaufsartikel ohne Verkaufspreis; Erzeugnis ohne Stückliste bzw. ohne Arbeitsplan; EAN/GTIN mehrfach vergeben; Nettogewicht größer als Bruttogewicht; Drittlandsware ohne Zolltarifnummer |
| Stammdaten | Geschäftspartner ohne Adresse; Kunde ohne Zahlungsbedingung; Lieferant ohne Bankverbindung; EU-Kunde ohne USt-IdNr.; Geschäftspartner möglicherweise doppelt; Arbeitsplatz ohne Platzkostensatz |
| Einstellungen | Firmendaten unvollständig (Anschrift, USt-IdNr./Steuernummer, IBAN); Nummernkreis fehlt; kein aktives Versandpostfach; kein aktiver Hintergrund-Worker |
| Integrität (GoBD) | GoBD-Trigger fehlt oder ist deaktiviert; Hash-Ketten und Prüfsummen von Belegen, Fibu-Buchungen, Korrekturprotokoll Zeiterfassung, Sicherheitsprotokoll, Schichtübergabebuch, Personal, Qualifikationen, Schichtplanung, Lohnvorbereitung und Materialbereitstellung |

Ein Integritätsbefund bedeutet, dass gespeicherte Daten nicht mehr zur Prüfsumme oder Verkettung passen bzw. ein
Schutz-Trigger fehlt. **Nicht korrigieren**, sondern die Ursache mit der Administration klären und dokumentieren.
Die Prüfung der Archiv-PDFs und DMS-Dateien bleibt dem Kommando `erp_pruefen` vorbehalten (siehe
[Verwaltung](hilfe:verwaltung)).

## Protokoll

**Protokoll** zeigt unveränderlich, wann ein Befund festgestellt, behoben oder wieder geöffnet wurde und wer Status,
Zuständigkeit oder Notiz geändert hat – nur für Befunde, die Sie sehen dürfen.

## Rechte

| Recht | Bedeutung |
|---|---|
| Datenqualität – lesen | Cockpit, Befunde, Prüfregeln, Prüfläufe und Protokoll ansehen |
| Datenqualität – ändern | Befunde übernehmen, zuweisen, Status und Notiz setzen, Prüfung starten |
| Datenqualität – freigeben | bewusste Ausnahmen akzeptieren, Integritätsbefunde sehen |
