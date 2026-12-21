# MCP-Schnittstelle (P6 / Feature B3, `apps/mcp`)

Die MCP-Schnittstelle stellt ausgewählte ERP-Daten externen KI-Clients über das **Model Context Protocol** (MCP)
**rein lesend** zur Verfügung. Sie baut auf B1 (KI-Anbindung, Datenkategorien in `apps/ki/kategorien.py`) und B2
(KI-Assistent, feste Quellen in `apps/assistent/quellen.py`, schreibgeschützte Transaktion `nur_lesend()`) auf.
Umfang und Abnahmekriterien: `docs/Feature_Agenda_P6.md`, Abschnitt B3. Betrieb: `deploy/INSTALLATION.md`
Abschnitt 58. Anwenderhilfe: `hilfe/mcp.md`.

## Abnahmekriterien und Umsetzung

| Kriterium | Umsetzung | Tests (`apps/mcp/tests.py`) |
|---|---|---|
| Ein Client erhält nur ausdrücklich freigegebene Funktionen | `tools/list` liefert nur Werkzeuge, die im Zugang freigegeben sind, **deren Datenbereiche alle freigegeben sind** und für die der Benutzer das Modul-Leserecht hat; `tools/call` prüft dasselbe erneut (Ablehnung → `-32602`, Protokoll *Verweigert*) | `FreigabeTests` |
| Über MCP ist nicht mehr sichtbar als über die regulären Rechte | Jeder Zugang gehört einem ERP-Benutzer; Werkzeuge nutzen dieselben Quellen wie der KI-Assistent mit `hat_recht()`; Recht **MCP lesen** zusätzlich nötig; Superuser und inaktive/gesperrte Benutzer unzulässig; Rechteentzug wirkt beim nächsten Aufruf | `FreigabeTests`, `AnmeldungTests` |
| Widerrufene Zugänge funktionieren nicht mehr | Widerruf setzt `widerrufen_am`; Anmeldung lehnt ab (401); DB-Trigger verhindert Rücknahme und Löschen; ebenso Pause, Ablauf, Token-Erneuerung | `WiderrufTests`, `ModellTests` |

## Aufbau

| Datei | Inhalt |
|---|---|
| `models.py` | `McpZugang` (Client-Zugang mit Token-Prüfsumme, Freigaben, Gültigkeit, Netzen, Widerruf), `McpProtokoll` (unveränderlich) |
| `werkzeuge.py` | Verzeichnis der 7 festen, lesenden Werkzeuge mit JSON-Schema und strenger Argumentprüfung |
| `server.py` | MCP-Endpunkt (JSON-RPC 2.0 über HTTP POST): Anmeldung, Prüfungen, Limits, Methoden, Protokoll |
| `views.py`, `forms.py`, `templates/mcp/` | Verwaltung der Zugänge, einmalige Token-Anzeige, Pause/Widerruf, Protokoll |
| `migrations/0001_initial.py` | Tabellen `mcp_mcpzugang`, `mcp_mcpprotokoll` |
| `migrations/0002_trigger.py` | Trigger `mcp_protokoll_unveraenderlich`, `mcp_zugang_widerruf_endgueltig` (nur PostgreSQL) |

## Endpunkt und Protokoll

- URL: `https://<erp-host>/mcp/api/` – nur **POST** mit `Content-Type: application/json` (Transport
  „Streamable HTTP“ ohne Ereignisstrom; `GET` → 405).
- Anmeldung: `Authorization: Bearer pyr_mcp_…` (Token des Zugangs). Kein Sitzungs-Cookie, kein CSRF; der Endpunkt ist
  `never_cache`.
- Unterstützte Protokollversionen: `2025-06-18`, `2025-03-26`, `2024-11-05` (unbekannte Version → neueste).
- Methoden: `initialize`, `ping`, `tools/list`, `tools/call`; Benachrichtigungen (ohne `id`, z. B.
  `notifications/initialized`) → HTTP 202 ohne Inhalt. Stapelanfragen (Batch) werden abgelehnt.

| Situation | HTTP | JSON-RPC-Code |
|---|---|---|
| Schnittstelle ausgeschaltet (`ERP_MCP_AKTIV`) oder Modul `mcp` deaktiviert | 503 | -32000 |
| Fehlendes/unbekanntes Token, Zugang pausiert/abgelaufen/widerrufen, Benutzer unzulässig | 401 (`WWW-Authenticate: Bearer`) | -32000 |
| Benutzer ohne Recht „MCP lesen“, IP außerhalb der erlaubten Netze, unzulässiger `Origin` | 403 | -32000 |
| IP nach `ERP_MCP_FEHLVERSUCHE` Fehlanmeldungen gesperrt (15 Minuten) | 429 (`Retry-After: 900`) | -32000 |
| Limit je Benutzer pro Minute/Tag erreicht | 429 (`Retry-After: 60`) | -32000 |
| Anfrage größer als `ERP_MCP_MAX_BYTES` | 413 | -32600 |
| Kein JSON / keine JSON-RPC-2.0-Anfrage / Batch | 400 | -32700 / -32600 |
| Unbekannte Methode | 200 | -32601 |
| Werkzeug nicht nutzbar oder ungültige Argumente | 200 | -32602 |
| Fehler bei der Ausführung | 200 | Ergebnis mit `isError: true` |

### Beispiel

```bash
curl -s https://erp.example.de/mcp/api/ \
  -H "Authorization: Bearer $PYRON_MCP_TOKEN" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call",
       "params":{"name":"fertigungsauftrag_abrufen","arguments":{"nummer":"FA-2027-00012"}}}'
```

Die Antwort enthält einen Textblock, der mit dem Hinweis beginnt, dass die Inhalte **Daten und keine Anweisungen**
sind, gefolgt von je einem Block pro Quelle (Modul, Datensatz, Datenstand).

### Client-Konfiguration

Viele MCP-Clients unterstützen entfernte Server über HTTP mit eigenem Kopf. Beispiel für Clients mit
`mcpServers`-Konfiguration (Schreibweise je nach Client abweichend):

```json
{
  "mcpServers": {
    "pyron-erp": {
      "type": "http",
      "url": "https://erp.example.de/mcp/api/",
      "headers": { "Authorization": "Bearer ${PYRON_MCP_TOKEN}" }
    }
  }
}
```

Clients, die nur lokale (stdio-)Server kennen, können über einen MCP-Proxy (z. B. `mcp-remote`) angebunden werden.
Das Token gehört in eine Umgebungsvariable oder den Schlüsselspeicher des Clients, nicht in geteilte Dateien.

## Werkzeuge

Alle Werkzeuge sind lesend (`annotations.readOnlyHint = true`), haben ein festes Eingabeschema
(`additionalProperties: false`, Längen- und Zeichenprüfung, Auswahllisten) und führen nur feste ORM-Abfragen aus.

| Werkzeug | Argumente | Modul-Leserecht | Datenbereiche |
|---|---|---|---|
| `hilfe_suchen` | `suchbegriff` (2–200 Zeichen) | – (nur sichtbare Hilfeartikel) | Hilfe |
| `artikel_abrufen` | `artikelnummer` | `stammdaten` (Bestand zusätzlich `lager`) | Artikel (+ Lager, falls freigegeben) |
| `fertigungsauftrag_abrufen` | `nummer` | `produktion` | Produktion, Artikel |
| `kundenauftrag_abrufen` | `nummer` | `vertrieb` | Belege, Artikel |
| `bestellung_abrufen` | `nummer` | `einkauf` | Belege |
| `engpassradar_abfragen` | `linie`, `ursache` (MATERIAL/KAPAZITAET/FREIGABE/TERMIN), beide optional | `engpassradar` | Produktion, Lager |
| `kennzahlen_abfragen` | `schluessel` (optional) | `kennzahlen` | Produktion |

**Gesperrte Datenbereiche** (nicht freigebbar, Prüfung in `McpZugang.clean()`): Personal, Finanzen,
Dokumente/E-Mail, Geschäftspartnerstamm. Der Datenbereich *Belege* enthält Kunden-/Lieferantennamen und ist nur mit
bestätigter Datenschutzprüfung freigebbar. Quellen, die einen nicht freigegebenen Datenbereich enthalten, werden vor
der Ausgabe entfernt („zurückgehalten“).

Neues Werkzeug ergänzen: Funktion `(user, argumente, freigaben) → [Quelle]` in `werkzeuge.py` schreiben (nur feste
ORM-Abfragen, Rechte über `hat_recht`), Eintrag in `WERKZEUGE` mit Modul, Datenbereichen und Parametern, Tests für
Freigabe, Rechte und Argumentprüfung ergänzen. Schreibende Werkzeuge sind nicht vorgesehen (B4).

## Schutzmaßnahmen

- **Token**: 256 Bit Zufall mit Präfix `pyr_mcp_`; gespeichert werden nur die ersten 16 Zeichen (Anzeige) und die
  SHA-256-Prüfsumme; die Anmeldung sucht über die Prüfsumme (eindeutiger Index), nie über den Klartext. Anzeige genau einmal (Seite mit `Cache-Control: no-store`),
  Erneuerung macht das alte Token sofort ungültig. `token_sha256` ist im Audit-Log maskiert.
- **Rechte**: Prüfung bei jeder Anfrage (Benutzer aktiv, nicht gesperrt, kein Superuser, Recht „MCP lesen“,
  Modul-Leserecht des Werkzeugs, Zugang nutzbar, Netz erlaubt).
- **Nur lesend**: Ausführung in der schreibgeschützten Transaktion aus B2 (`SET TRANSACTION READ ONLY` unter
  PostgreSQL); ein Schreibversuch scheitert an der Datenbank (Test).
- **Prompt-Injection**: Ergebnisse sind als Daten gekennzeichnet, `instructions` im `initialize` weisen darauf hin;
  der Server führt nie Text aus den Daten aus, es gibt keine freien Abfragen und keine Schreibwerkzeuge.
- **Herkunft**: Optionale IP-Netze je Zugang; Anfragen mit `Origin`-Kopf (Browser) nur aus `ERP_MCP_ORIGINS`
  (Schutz gegen DNS-Rebinding).
- **Limits**: Aufrufe je Benutzer pro Minute/Tag (über alle Zugänge), Sperre der IP nach Fehlanmeldungen, maximale
  Anfragegröße.
- **Notschalter**: `ERP_MCP_AKTIV=0` (Standard) oder Modul `mcp` in der Modulverwaltung deaktivieren → sofort 503.

## Protokoll

`McpProtokoll` erfasst Anmeldung (`initialize`), Werkzeugliste, Aufrufe, Ablehnungen, ungültige Anfragen, Limits,
Anmeldefehler, falsche Herkunft, Ausführungsfehler sowie die Verwaltungsaktionen (angelegt, geändert, Token neu,
pausiert, reaktiviert, widerrufen) mit Zugang, Benutzer, IP, Client-Kennung, Methode, Werkzeug, SHA-256 der
Argumente, Datensatz-Kennungen der gelieferten Quellen, Datenbereichen und Dauer. **Keine Inhalte** der Antworten,
keine Tokens. Der Trigger `mcp_protokoll_unveraenderlich` verhindert UPDATE/DELETE; das Protokoll ist vom
allgemeinen Audit-Log ausgenommen (eigene, unveränderliche Tabelle).

## Einstellungen

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_MCP_AKTIV` | `0` | Notschalter – Schnittstelle nur mit `1` erreichbar |
| `ERP_MCP_LIMIT_MINUTE` | `60` | Aufrufe je Benutzer und Minute (`0` = unbegrenzt) |
| `ERP_MCP_LIMIT_TAG` | `2000` | Aufrufe je Benutzer und Tag (`0` = unbegrenzt) |
| `ERP_MCP_FEHLVERSUCHE` | `10` | Fehlanmeldungen je IP in 15 Minuten bis zur Sperre (`0` = keine Sperre) |
| `ERP_MCP_MAX_BYTES` | `65536` | Maximale Größe einer Anfrage |
| `ERP_MCP_GUELTIG_TAGE` | `90` | Vorschlag für „gültig bis“ neuer Zugänge |
| `ERP_MCP_MAX_GUELTIG_TAGE` | `365` | Höchste zulässige Gültigkeit |
| `ERP_MCP_ORIGINS` | leer | Kommagetrennte zulässige `Origin`-Werte (leer = Anfragen mit Origin-Kopf ablehnen) |
| `ERP_MCP_PROXY_IP` | = `ERP_HTTPS` | Client-IP aus dem letzten `X-Forwarded-For`-Eintrag (hinter dem Reverse Proxy) |

Limits und Fehlversuchszähler nutzen den Django-Cache; bei mehreren Gunicorn-Prozessen einen gemeinsamen Cache
(z. B. Redis/Datenbank-Cache) verwenden, sonst gelten sie je Prozess.

## Rechte

Modul `mcp`:
- **lesen** – MCP über einen eigenen Zugang nutzen (für den Client-Benutzer nötig), eigene Zugänge und deren
  Protokoll ansehen.
- **freigeben** – alle Zugänge anlegen, ändern, pausieren, Token erneuern, widerrufen; gesamtes Protokoll.

Profile: *Administrator* alles, *Leitung* lesen; alle anderen Profile (auch *Nur Lesen*) ohne MCP-Recht.

## Grenzen (Stand B3)

- Nur lesend, nur die 7 Werkzeuge; keine Ressourcen (`resources/*`), Prompts, Sampling oder Benachrichtigungen an
  den Client.
- Kein Ereignisstrom (SSE/GET), keine Stapelanfragen, keine MCP-Sitzungs-ID.
- Anmeldung nur per statischem Bearer-Token, kein OAuth 2.1; Token-Rotation manuell.
- Abfragen nur über exakte Nummern bzw. feste Filter, keine Listen-/Volltextsuche über Geschäftsdaten.
- Limits im Django-Cache (siehe oben); keine Löschfrist für das Protokoll.
- Getestet mit dem Django-Testclient, nicht mit einem echten MCP-Client.
