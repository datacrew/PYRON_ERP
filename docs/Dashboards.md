# Konfigurierbare Produktions-Dashboards / Hallenmonitore (P6 / Feature A2)

App `apps/hallenmonitor`, Menü **Produktions-Dashboards** (`/hallenmonitor/`). Diese Seite ist die
Entwicklerdoku: Aufbau, Widgets registrieren, Datenquellen, Rechte und Tests. Die Bedienung für Anwender steht in
`hilfe/hallenmonitor.md`, Betrieb und Update in `deploy/INSTALLATION.md`, Abschnitt 49.

## 1. Überblick

Ein **Hallenmonitor** ist ein Vollbild-Bildschirm in der Fertigung. Er gehört zu genau einer **Produktionslinie**,
also einer Gruppe von Arbeitsplätzen. Alle Anzeigen beziehen sich nur auf diese Arbeitsplätze. Mehrere Linien und
mehrere Monitore je Linie lassen sich unabhängig voneinander konfigurieren.

| Modell | Zweck |
|---|---|
| `Produktionslinie` | Code, Bezeichnung, Arbeitsplätze (M:N zu `stammdaten.Arbeitsplatz`), Prüfmittel-Standort |
| `Monitor` | `entwurf` (wird bearbeitet), `konfiguration` (zuletzt freigegeben, wird angezeigt), `version` |
| `MonitorVersion` | jede Freigabe als unveränderliche Version (`save()`/`delete()` auf bestehenden Zeilen werfen `HallenmonitorFehler`) |
| `Vorlage` | wiederverwendbare Konfiguration je Linie oder für alle Linien |
| `Arbeitsanweisung` | kurzer Hinweistext je Linie, Arbeitsplatz oder Erzeugnis, optional mit DMS-Dokument und Gültigkeit |

Ablauf (`services.py`):

1. `monitor_anlegen()` erzeugt einen Entwurf aus einer Vorlage oder der Standardkonfiguration
   (`konfiguration.standard()`). Der Monitor ist danach **noch nicht freigegeben** und zeigt nur einen Hinweis.
2. `entwurf_speichern()` prüft die Konfiguration mit `konfiguration.normalisieren()` und speichert sie nur ohne
   Fehler.
3. **Vorschau** (`/hallenmonitor/monitore/<code>/vorschau/`) rendert den Entwurf mit Live-Daten.
4. `freigeben()` legt eine neue `MonitorVersion` an. Der Hallenmonitor zeigt die neue Fassung bei der nächsten
   Aktualisierung.
5. `verwerfen()` setzt den Entwurf auf die freigegebene Fassung zurück. `wiederherstellen(version)` gibt eine
   frühere Version erneut frei, und zwar als **neue** Version. Die Historie bleibt also vollständig.

### Konfiguration (JSON)

```json
{
  "aktualisierung_s": 60,
  "spalten": 3,
  "horizont_tage": 7,
  "arbeitsplaetze": [],
  "widgets": [
    {"code": "laufender_auftrag", "breite": 2, "einstellungen": {"anzahl": 4, "warnung_ausschuss_prozent": 5}}
  ]
}
```

| Schlüssel | Bedeutung | Grenzen (Standard) |
|---|---|---|
| `aktualisierung_s` | Intervall der automatischen Aktualisierung | 15–3600 s (60) |
| `spalten` | Spalten des Rasters (Layout) | 1–4 (3) |
| `horizont_tage` | Vorschauzeitraum für nächste Aufträge, Prüfungen, Wartungen | 1–60 Tage (7) |
| `arbeitsplaetze` | Filter: Teilmenge der Arbeitsplätze der Linie, leer = alle | nur Arbeitsplätze der Linie |
| `widgets` | Reihenfolge = Anzeige; `breite` 1 bis `spalten`; `einstellungen` je Widget | höchstens 12 Widgets |

`normalisieren(roh, linie)` liefert immer eine vollständige Konfiguration und eine Liste deutscher Fehlermeldungen.
Ungültige Werte werden durch Standardwerte ersetzt, unbekannte Widgets entfernt. Gespeichert wird nur ohne Fehler.
Beim Anzeigen und Wiederherstellen werden veraltete Konfigurationen still bereinigt, etwa wenn ein Widget entfernt
wurde.

### Anzeige und Aktualisierung

- `anzeige/<code>/` liefert die Vollbildseite (eigenes Layout `hallenmonitor/monitor.html`, dunkles Thema, ohne
  Menü). Sie zeigt **Abgefragt** (Zeitpunkt der Abfrage), **Datenstand** (jüngster angezeigter Datensatz über alle
  Widgets) und das Intervall.
- `anzeige/<code>/daten/` liefert JSON mit dem HTML-Fragment der Karten, `abgefragt`, `datenstand`, `fehler`
  (Anzahl fehlgeschlagener Widgets), `version` und `aktualisierung_s`. Das Skript der Seite fragt im Intervall ab.
  Schlägt eine Abfrage fehl (Server nicht erreichbar, Sitzung abgelaufen = 401, Recht entzogen = 403, Monitor
  zurückgezogen = 404), bleibt der letzte Stand stehen. Eine rote Meldung „Aktualisierung fehlgeschlagen … Stand
  von …“ wird eingeblendet und die Karten werden abgeblendet.
- Die Antworten tragen `Cache-Control: no-cache` (`never_cache`).
- Der Monitor braucht **keine Maschinenanbindung**. Alle Daten stammen aus dem ERP: Rückmeldungen (Terminal oder
  manuell), Fertigungsaufträge, Lager, Instandhaltung, Prüfmittel und Kennzahlenbibliothek.

## 2. Mitgelieferte Widgets (`standard_widgets.py`)

| Code | Inhalt | Quellmodule (Leserecht) | Parameter |
|---|---|---|---|
| `laufender_auftrag` | laufende/unterbrochene Arbeitsgänge: Soll, Ist, Ausschuss, Fortschritt, Termin | produktion | `anzahl`, `warnung_ausschuss_prozent` |
| `naechste_auftraege` | offene Arbeitsgänge im Vorschauzeitraum (Plan-Start, sonst Endtermin) | produktion | `anzahl` |
| `materialhinweise` | offener Materialbedarf laufender/nächster Aufträge gegen freien Bestand (kumuliert in Auftragsreihenfolge) | produktion, lager | `nur_fehlteile`, `reserve_prozent`, `anzahl` |
| `kennzahlen` | Kennzahlen der Bibliothek je Arbeitsplatz mit Status, Datenstand und Schwellenwerten | produktion, kennzahlen | `kennzahlen`, `zeitraum_tage`, `max_arbeitsplaetze`, `schwelle_ausschuss`, `schwelle_termintreue`, `cache_minuten` |
| `arbeitsanweisungen` | gültige Anweisungen der Linie, ihrer Arbeitsplätze und der laufenden/nächsten Erzeugnisse | hallenmonitor | `anzahl` |
| `pruefungen` | Prüfmittel am Standort der Linie: überfällig, gesperrt, bald fällig oder im Vorschauzeitraum fällig | pruefmittel | `anzahl` |
| `wartung` | offene Störmeldungen, fällige Wartungsaufträge, geplante Ausfallzeiten | instandhaltung | `anzahl` |

Fehlende Daten werden nie als 0 angezeigt. Ohne Rückmeldung zeigen Ist, Ausschuss und Fortschritt „–“ mit
Tooltip „Noch keine Rückmeldung“. Kennzahlen mit „zu wenig Daten“ zeigen „–“ und ein Badge. Leere Bereiche
zeigen einen Hinweistext.

### Kennzahlen kommen aus der Bibliothek

Das Widget `kennzahlen` rechnet **nicht selbst**. Es ruft je Arbeitsplatz
`apps.kennzahlen.registry.berechnen(schluessel, KennzahlFilter.standard(heute, tage=…, arbeitsplatz=pk),
cache=True)` auf. Kennzahlenseite, REST-API und Monitor liefern deshalb bei gleichem Filter denselben Wert. Der
Test `test_kennzahlen_aus_bibliothek` prüft das. Auch der Fortschrittsbalken im Widget „Laufende Aufträge“ nutzt
die Bibliotheksformel `formeln.fortschritt`, die Ausschussquote `formeln.quote`.

Je Arbeitsplatz und Kennzahl fällt eine Abfrage an. Damit eine Aktualisierung im Abfragebudget bleibt, hält das
Widget das Gesamtergebnis zusätzlich `cache_minuten` lang im Django-Cache vor (Standard 5, 0–15). Der Schlüssel
lautet `hallenmonitor:kennzahlen:<tag>:<tage>:<arbeitsplätze>:<kennzahlen>`. Unter der Tabelle stehen der
Berechnungszeitpunkt („berechnet 10:15 Uhr“) und der Datenstand. `cache_minuten = 0` rechnet bei jeder
Aktualisierung neu und überschreitet dann bei mehreren Arbeitsplätzen das Abfragebudget.

### Datenschutz

Widgets fragen **keine personenbezogenen Daten** ab und zeigen keine an: keine Mitarbeiter aus Rückmeldungen, keine
Melder von Störungen, keine Verantwortlichen von Prüfmitteln und keinen Leistungsgrad. Der Test
`test_keine_personenbezogenen_daten` prüft, dass weder Namen noch Personalnummern der Mitarbeiter noch der Name
des Störungsmelders im Monitor stehen. Neue Widgets müssen diese Regel einhalten.

## 3. Neues Widget registrieren

Ein Widget besteht aus einer Datenfunktion und einem Template. Eigene Widgets eines Fachmoduls gehören in
`apps/<app>/hallenmonitor_widgets.py`. Die Registry lädt diese Datei beim ersten Zugriff automatisch
(`autodiscover_modules`). Mitgelieferte Widgets stehen in `apps/hallenmonitor/standard_widgets.py`.

```python
# apps/qualitaet/hallenmonitor_widgets.py
from apps.hallenmonitor.widgets import Parameter, monitor_widget


@monitor_widget(
    "offene_sperren", "Gesperrte Bestände",
    template="qualitaet/hallenmonitor_sperren.html",
    beschreibung="Gesperrte Bestände der Erzeugnisse, die an der Linie laufen.",  # erscheint in der Konfiguration
    icon="bi-lock",
    module=("qualitaet", "lager"),       # Leserechte, die der anzeigende Benutzer zusätzlich braucht
    breite=1,                            # Standardbreite im Raster
    parameter=(
        Parameter("anzahl", "Anzahl Zeilen", standard=5, minimum=1, maximum=20),
        Parameter("nur_kritisch", "Nur kritische", "janein", standard=False),
    ),
)
def offene_sperren(k, e):
    """k = MonitorKontext, e = geprüfte Einstellungen (Standardwerte gesetzt)."""
    from apps.hallenmonitor.standard_widgets import laufende_arbeitsgaenge

    artikel = {ag.auftrag.artikel_id for ag in laufende_arbeitsgaenge(k)}   # gemeinsame Abfrage, einmal je Aktualisierung
    zeilen = list(...filter(artikel_id__in=artikel)[:e["anzahl"]])          # konstante Zahl an Abfragen
    return {"zeilen": zeilen, "datenstand": max((z.geaendert_am for z in zeilen), default=None)}
```

```django
{# templates/qualitaet/hallenmonitor_sperren.html – bekommt Rückgabe + w (Widget), e (Einstellungen), k (Kontext) #}
{% if zeilen %}<ul class="list-unstyled hm-liste mb-0">{% for z in zeilen %}<li>…</li>{% endfor %}</ul>
{% else %}{% include "hallenmonitor/widgets/_leer.html" with text="Keine gesperrten Bestände." %}{% endif %}
```

Danach erscheint das Widget automatisch in der Konfiguration, inklusive Eingabefeldern für alle Parameter. Weiterer
Code ist nicht nötig.

**Kontext `MonitorKontext`** (`widgets.py`): `monitor`, `linie`, `arbeitsplatz_ids` (bereits nach Linie und Filter
eingeschränkt), `arbeitsplaetze` (`[(pk, code, bezeichnung)]`), `horizont_tage`, `heute`, `jetzt`, `user`,
`request`, `vorschau` und `einmal(schluessel, funktion)` für Abfragen, die mehrere Widgets brauchen.
`standard_widgets.laufende_arbeitsgaenge(k)` und `naechste_arbeitsgaenge(k)` sind schon so zwischengespeichert.

**Parametertypen:** `ganzzahl`, `dezimal` (mit `minimum`/`maximum`; Komma und Punkt erlaubt), `janein`, `auswahl`
und `mehrfach` (mit `auswahl=((wert, text), ...)`). Ungültige Eingaben erzeugen eine deutsche Fehlermeldung und
werden nicht gespeichert.

**Regeln für Widgets:**

- Nur über `k.arbeitsplatz_ids` bzw. `k.linie` filtern. Sonst sieht eine Linie die Daten einer anderen.
- Konstante Zahl an Abfragen (`select_related`, Aggregate), keine Abfragen in Template-Schleifen. Das Budget der
  ganzen Aktualisierung liegt bei ≤ 15 Abfragen.
- Fehlende Werte als `None` bzw. leere Liste zurückgeben. Das Template zeigt „–“ bzw. `_leer.html`, niemals 0.
- `datenstand` (aware `datetime`) zurückgeben, wenn das Widget zeitbezogene Daten zeigt. Er fließt in
  „Datenstand“ der Kopfzeile ein.
- Kennzahlen immer über `apps.kennzahlen.registry.berechnen()`, keine eigene Formel. Fehlt eine Kennzahl, wird
  sie in der Bibliothek ergänzt (`docs/Kennzahlen.md`, Abschnitt 3.1).
- Keine personenbezogenen Daten (siehe oben).
- Ausnahmen müssen nicht abgefangen werden. `widgets.rendern()` protokolliert sie (Logger `erp.hallenmonitor`)
  und zeigt eine Fehlerkarte. Die übrigen Widgets bleiben aktuell, `fehler` im JSON zählt die Fehlerkarten.

## 4. Rechte und Menü

Rechte-Modul **Produktions-Dashboards** (Code `hallenmonitor`), registriert über `erp_modul` in
`apps/hallenmonitor/apps.py`. Der Modulabgleich legt es beim `migrate` an.

| Aktion | erlaubt |
|---|---|
| lesen | Übersicht und Hallenmonitor anzeigen |
| anlegen | Linien, Monitore, Vorlagen, Arbeitsanweisungen anlegen; Entwurf als Vorlage speichern |
| aendern | Entwurf bearbeiten (Widgets, Layout, Filter, Schwellenwerte, Intervall), Vorschau, Entwurf verwerfen |
| freigeben | Entwurf freigeben, frühere Version wiederherstellen |
| loeschen | Linien, Monitore, Vorlagen, Arbeitsanweisungen löschen |

Zusätzlich braucht jedes Widget die Leserechte seiner Quellmodule (`module=`). Fehlt eines, wird das Widget für
diesen Benutzer **ausgeblendet** und unten steht „n Anzeige(n) ausgeblendet – fehlendes Leserecht auf das
Quellmodul“. Kennzahlen mit eigenem `modul` blendet `registry.sichtbar(user)` aus. DMS-Links in
Arbeitsanweisungen erscheinen nur mit DMS-Leserecht.

Standardprofile (`apps/core/profile.py`):

| Profil | Rechte `hallenmonitor` |
|---|---|
| Administrator, Fertigungsleitung | alle |
| Arbeitsvorbereitung | lesen, anlegen, ändern (keine Freigabe) |
| Leitung | lesen, freigeben |
| Produktion, Instandhaltung, Qualitätsbeauftragter, Nur Lesen | lesen |
| **Hallenmonitor** (neu) | lesen + Leserecht auf produktion, kennzahlen, lager, instandhaltung, pruefmittel – sonst nichts |

Das Profil **Hallenmonitor** ist für Kiosk-Benutzer am Bildschirm gedacht. Es kann nichts ändern und sieht nur die
Quellmodule der Standard-Widgets.

## 5. Datenquellen (gelesene Tabellen)

| Widget | Tabellen |
|---|---|
| laufender_auftrag, naechste_auftraege | `produktion_faarbeitsgang`, `produktion_fertigungsauftrag`, `stammdaten_artikel`, `stammdaten_arbeitsplatz`, `produktion_rueckmeldung` (nur `Max(zeitpunkt)`) |
| materialhinweise | `produktion_famaterial`, `lager_bestand` (Bestandsart frei) |
| kennzahlen | über `apps.kennzahlen` (siehe `docs/Kennzahlen.md`) |
| arbeitsanweisungen | `hallenmonitor_arbeitsanweisung`, `dms_dokument` (nur Titel/Link) |
| pruefungen | `pruefmittel_pruefmittel` (Standort enthält `Produktionslinie.pruefmittel_standort`) |
| wartung | `instandhaltung_stoermeldung`, `instandhaltung_wartungsauftrag`, `produktion_ausfallzeit` |

Die Widgets schreiben nicht. Geschrieben wird nur in die Tabellen der App (`hallenmonitor_*`).

## 6. Tests

`apps/hallenmonitor/tests.py` (Basis: Demodaten und zwei Linien `L1` mit DR-1/MP-3/SP-1 und `L2` mit
EP-63/TS-2/EG-1, beide mit freigegebenem Monitor):

- Konfiguration: Grenzen, unbekannte Widgets, Arbeitsplatzfilter nur der eigenen Linie, Parametertypen,
  Formularauswertung.
- Freigabe: Versionen unveränderlich, Vorschau zeigt den Entwurf, Anzeige die Freigabe, Verwerfen,
  Wiederherstellen als neue Version, nicht freigegebene oder inaktive Monitore, Vorlagen (fremde Linie abgelehnt).
- Linien: zwei Linien unabhängig (andere Konfiguration, keine fremden Aufträge), Filter innerhalb der Linie, Linie
  ohne Arbeitsplätze.
- Rechte: ohne Recht 403 bzw. Anmeldung, JSON 401/403 mit Meldung, lesen/ändern/freigeben getrennt, Widget ohne
  Quellrecht ausgeblendet, Profil „Hallenmonitor“, Menü.
- Anzeige: Datenstand, fehlerhaftes Widget isoliert, keine personenbezogenen Daten, fehlende Daten „–“,
  Materialhinweis, Arbeitsanweisung (Gültigkeit), Prüfmittel nach Standort, Kennzahlen identisch mit der
  Bibliothek, **Abfragebudget ≤ 15** für Monitor, Aktualisierung und Übersicht.
- Erweiterbarkeit: `test_eigenes_widget_registrieren` registriert ein Widget wie in Abschnitt 3.

Ein neues Widget bekommt mindestens einen Test, der die Daten an einer Linie prüft, eine Linie ohne passende
Daten (Hinweis statt 0) und das Ausblenden ohne Quellrecht. Läuft es in der Standardkonfiguration, deckt
`test_abfragebudget` das Budget mit ab.

```bash
python manage.py test apps.hallenmonitor --noinput   # seriell
```

## 7. Performance (gemessen mit den Demodaten, Linie mit 3 Arbeitsplätzen, alle 7 Widgets)

| Aufruf | Abfragen | p50 | p95 |
|---|---|---|---|
| Hallenmonitor `anzeige/<code>/` | 12 | 20 ms | 22 ms |
| Aktualisierung `anzeige/<code>/daten/` | 12 | 19 ms | 20 ms |
| Übersicht `/hallenmonitor/` | 5 | 5 ms | 6 ms |
| Aktualisierung bei leerem Cache (alle `cache_minuten` einmal, nach Neustart) | 31 | 45 ms | 48 ms |

Gemessen mit dem Django-Testclient (60 Aufrufe, lokale PostgreSQL). Bei leerem Cache kommen zu den Kennzahlen
(je Arbeitsplatz und Kennzahl eine Abfrage) noch Rechte- und Stammdaten-Cache hinzu. Das passiert höchstens alle
`cache_minuten` Minuten je Monitor.

## 8. Gewählte Defaults und Grenzen

- Ein Monitor gehört zu genau einer Linie. Ein Arbeitsplatz darf mehreren Linien angehören.
- Prüfmittel haben keinen Bezug zu Arbeitsplätzen. Die Zuordnung läuft deshalb über den Standorttext
  (`pruefmittel_standort`, Teiltext, Groß-/Kleinschreibung egal). Ohne Eintrag zeigt das Widget einen Hinweis.
- Kennzahlen je Arbeitsplatz, höchstens 8 Zeilen (Standard 4). Zeitraum Standard 7 Tage bis heute.
- Aktualisierung per Abfrage im Intervall (kein WebSocket). Bootstrap wird wie im übrigen ERP per CDN geladen.
- Keine REST-API (der Monitor nutzt seine eigene JSON-Aktualisierung). `docs/schema.yml` ist deshalb unverändert.
- Keine Maschinendaten (OPC UA/MQTT). Mit einer späteren Anbindung kommt ein neues Widget dazu.
