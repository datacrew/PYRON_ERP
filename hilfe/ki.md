---
titel: KI-Anbindung – Anbieter einrichten, testen und freigeben
bereich: Verwaltung
modul: ki
seiten: ki:*
stichworte: KI, künstliche Intelligenz, LLM, Sprachmodell, Ollama, OpenAI, Azure, ChatGPT, GPT, Anbieter, API-Schlüssel, Verbindungstest, Freigabe, deaktivieren, Datenkategorien, Datenschutz, AVV, Auftragsverarbeitung, Protokoll, Übermittlung
reihenfolge: 89
---
Unter **KI-Anbindung** richtet die Administration ein, welche KI-Dienste (Sprachmodelle) PYRON ERP nutzen darf und
**welche Daten** an sie übermittelt werden dürfen. Die Anbindung ist die Grundlage für spätere KI-Funktionen
(z. B. einen Assistenten). Das ERP funktioniert **auch ohne KI vollständig** – fällt ein KI-Dienst aus, laufen alle
anderen Funktionen normal weiter.

## Anbieterarten

| Art | Wofür? |
|---|---|
| **Ollama** | Sprachmodell auf einem eigenen Server im Firmennetz. Daten verlassen das Haus nicht. Meist ohne Schlüssel. |
| **OpenAI** | Dienst von OpenAI oder ein OpenAI-kompatibler Server (z. B. vLLM, LM Studio). Braucht bei OpenAI einen API-Schlüssel. |
| **Azure OpenAI** | OpenAI-Modelle in einer eigenen Azure-Ressource (Region wählbar, z. B. EU). Braucht Endpunkt, Deployment-Name und Schlüssel. |

## Anbieter einrichten

1. **Anbieter anlegen** wählen, Bezeichnung und Anbieterart wählen.
2. **Verbindung:** Adresse (leer = Standard der Art), Modell bzw. bei Azure den Deployment-Namen. Den API-Schlüssel
   eintragen – er wird verschlüsselt gespeichert und nie wieder angezeigt. Leer lassen beim Bearbeiten heißt:
   gespeicherten Schlüssel behalten. Alternativ den Namen einer Umgebungsvariablen angeben (empfohlen für den
   Produktivbetrieb; die IT hinterlegt den Schlüssel dann auf dem Server).
3. **Datenschutz & freigegebene Daten:** Verarbeitungsort angeben (Lokal, EU, Drittland) und die
   **Datenkategorien** ankreuzen, die übermittelt werden dürfen. Ohne Haken wird gar nichts übermittelt – nur der
   Verbindungstest ist möglich.
4. Speichern. Der Anbieter ist zunächst **nicht freigegeben**.
5. In der Liste **Verbindung testen** wählen. Der Test sendet eine feste Prüffrage ohne ERP-Daten.
6. Ist der Test erfolgreich, **Freigeben**. Erst dann erhält der Anbieter Anfragen.

Unter **Erweitert** stehen Zeitlimit (Standard 30 Sekunden), Höchstlänge der Antwort und Temperatur – die
Vorgaben passen in den meisten Fällen.

**Standardanbieter:** Er wird verwendet, wenn eine Funktion keinen bestimmten Anbieter vorgibt und er die
benötigten Kategorien freigegeben hat. Sonst nimmt das ERP den ersten freigegebenen Anbieter, der alle benötigten
Kategorien erlaubt.

## Datenkategorien und Datenschutz

Die Übersicht zeigt eine Matrix, welcher Anbieter welche Kategorie erhalten darf. Es gelten feste Regeln:

- **Personenbezogene Kategorien** (Belege, Geschäftspartner, Finanzen, Dokumente & E-Mails) dürfen an externe
  Dienste (EU oder Drittland) erst freigegeben werden, wenn **Auftragsverarbeitung/Datenschutz geprüft** bestätigt
  ist. Klären Sie das vorher mit dem Datenschutz (Vertrag zur Auftragsverarbeitung, ggf. Drittlandtransfer) und,
  wo nötig, mit dem Betriebsrat.
- **Personal, Zeiten & Lohndaten** sind nur für **lokal betriebene** Anbieter freigebbar.
- Externe Dienste nur über **https**. Unverschlüsseltes http ist nur für Server im eigenen Netz erlaubt.

Fordert eine Funktion Daten einer nicht freigegebenen Kategorie an, wird **nichts übermittelt**; die Ablehnung
erscheint im Protokoll.

## Ändern, deaktivieren, löschen

- Ändern Sie **Verbindungsdaten** (Art, Adresse, Modell, API-Version, Organisation, Schlüssel, Umgebungsvariable
  oder Verarbeitungsort), wird der Anbieter automatisch **deaktiviert**. Danach erneut testen und freigeben.
- **Deaktivieren** stoppt sofort jede Übermittlung an diesen Anbieter.
- **Löschen** ist nur möglich, solange noch nichts übermittelt wurde. Sonst wird der Anbieter deaktiviert, damit
  das Protokoll vollständig bleibt.

## Störungen

Antwortet ein Dienst nicht (Zeitüberschreitung, Server nicht erreichbar, Überlast), meldet die KI-Funktion das
sofort, und der Anbieter wird für **eine Minute übersprungen**, damit niemand wiederholt warten muss. In der Liste
steht dann „gestört“. Ein erfolgreicher Test hebt die Sperre auf. Bei „Zugangsdaten abgelehnt“ oder „nicht
gefunden“ bitte Schlüssel, Modell bzw. Deployment-Name prüfen.

Die IT kann die KI-Anbindung im Notfall für das ganze System abschalten. Dann erscheint oben ein Hinweis, und es
werden keine Daten übermittelt.

## Übermittlungsprotokoll

Das **Protokoll** zeigt jede Übermittlung, jeden Fehler und jede abgelehnte Anfrage mit Zeitpunkt, Anbieter, Modell,
Benutzer, Zweck, Datenkategorien, Dauer und Umfang. Der **Inhalt** von Anfragen und Antworten wird bewusst **nicht**
gespeichert, nur eine Prüfsumme. Einträge können nicht geändert oder gelöscht werden. Filter: Suche, Status,
Anbieter, Zeitraum.

## Rechte

- **KI-Anbindung – lesen:** Anbieterliste (ohne Schlüssel) und Protokoll ansehen. Enthalten im Profil Leitung.
- **KI-Anbindung – freigeben:** Anbieter anlegen, ändern, testen, freigeben und deaktivieren.
- **KI-Anbindung – löschen:** Anbieter löschen.

Das Profil Administrator hat alle Rechte. Die übrigen Profile, auch „Nur Lesen“, erhalten das Modul nicht.
