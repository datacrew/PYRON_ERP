# Kennzahlenbibliothek (P6 / Feature A1)

Dieses Dokument beschreibt die zentrale Kennzahlenbibliothek `apps/kennzahlen`: die Bestandsanalyse vor der
Umsetzung, die Definitionen der bereitgestellten Kennzahlen und die Anleitung für Entwickler.

---

## 1. Bestandsanalyse (Stand `main` vom 20.12.2026, Merge PR #43)

Geprüft wurden alle Stellen, an denen bereits Produktionskennzahlen berechnet werden. Ziel: keine zweite, parallele
Berechnung bauen, sondern vorhandene Logik in die Bibliothek überführen bzw. dort wiederverwenden.

| Fundstelle | Was wird berechnet | Formel / Datenquelle | Entscheidung für A1 |
|---|---|---|---|
| `apps/produktion/models.py` – `Fertigungsauftrag.fortschritt_prozent` | Fortschritt eines FA (Liste/Detail) | `min(gut_menge / menge × 100, 100)`, ganzzahlig; `0` bei Menge 0 | Formel nach `apps/kennzahlen/formeln.py` überführt (`fortschritt`); die Eigenschaft ruft die Bibliotheksformel auf. Kennzahl **Auftragsfortschritt** nutzt dieselbe Formel mengengewichtet. |
| `apps/produktion/models.py` – `ueberfaellig`, `termin_gefaehrdet` | Ampeln je FA (offen, Endtermin überschritten bzw. Planende nach Endtermin) | Vergleich `termin` mit heute bzw. `plan_ende` | Bleiben als Einzelampeln; Grundlage für die Kennzahl **Termintreue** ist dieselbe Feldsemantik (`termin` = Endtermin). |
| `apps/produktion/berichte.py` – `ausschuss_summen`, Bericht `produktion.ausschuss` | Ausschussquote (Cockpit, Standardbericht) | `Ausschuss / (Gut + Ausschuss) × 100` aus `Rueckmeldung` im Zeitraum (`zeitpunkt`) | Formel nach `formeln.ausschussquote` überführt; Bericht und Cockpit verwenden sie. Das Cockpit liest die Ausschussquote jetzt direkt aus der Bibliothek (gleiche Filter → gleiche Zahl wie auf der Kennzahlenseite). `ausschuss_summen` rechnet per Datenbank-Aggregat über dieselbe Abfrage wie die Kennzahl. |
| `apps/produktion/berichte.py` – `leistungsgrad_gesamt`, `leistungsgrad_arbeitsplatz`, `leistungsgrad_mitarbeiter` | Leistungsgrad (Vorgabezeit / Ist-Zeit) | Stempelungen (Ist-Minuten) und Arbeitsgänge (Vorgabe) | **Nicht** in die Bibliothek übernommen: Der Leistungsgrad beruht auf personenbezogenen Stempelungen, ist mitbestimmungspflichtig (§ 87 Abs. 1 Nr. 6 BetrVG) und bleibt bei Akkord/Zeiterfassungs-Compliance. Cockpit-Kachel unverändert. |
| `apps/produktion/services.py` – `akkord_auswertung`, `ist_kosten`, `soll_kosten` | Akkordlohn, Nachkalkulation | Stempelungen, Materialentnahmen, Sätze | Nicht übernommen (personenbezogen bzw. Kostenrechnung, keine Produktionskennzahl im Sinne von A1). |
| `apps/kalkulation/services.py` – `soll_ist` | Soll/Ist-Vergleich Kalkulation ↔ Nachkalkulation | Momentaufnahme in `Kalkulation`, Ist aus `produktion.services.ist_kosten` | Nicht übernommen (Kostenrechnung, GoBD-festgeschriebene Momentaufnahmen dürfen nicht gecacht/umgerechnet werden). |
| `apps/produktion/planung.py` – `auslastung` (Feature 8), Widget `kapazitaetsauslastung` | Kapazitätsauslastung je Arbeitsplatz (Plan) | Kapazität aus Schichtmodell/Kalender, Belastung aus `FAArbeitsgang.plan_minuten` | Bleibt in der Kapazitätsplanung (Planungswert, kein Ist-Wert); kann in A2 als weitere Kennzahl angebunden werden. |
| `apps/core/dashboard_widgets.py` – Widget `produktion` (Feature 14) | Offene FA, laufende Stempelungen, Gutmenge heute/7 Tage | Zählungen/Summen | Reine Zähler, keine Quote; unverändert. A2 kann sie über die Registry vereinheitlichen. |
| `apps/reporting/kennzahlen.py` – Management-Cockpit `_k_produktion` | Kacheln Leistungsgrad und Ausschussquote (30 Tage) | siehe oben; Cache über `apps.core.cache.kennzahl` | Ausschussquote kommt jetzt aus der Bibliothek (`kennzahlen.berechnen("ausschussquote", …)`). Gibt die Bibliothek *zu wenig Daten*, zeigt die Kachel „–“ mit Hinweis statt 0. |
| `apps/qualitaet`, `apps/pruefmittel`, `apps/vertraege`, `apps/portale`, `apps/aenderungswesen` – jeweils `KennzahlenView` | Modulkennzahlen (Lieferantenbewertung, Kalibrierung, Fristen …) | jeweils modulintern | Keine Produktionskennzahlen; bleiben in den Modulen. |

**Ergebnis:** Vor A1 gab es für die Ausschussquote zwei getrennte Rechenwege (Cockpit und Bericht, je mit eigener
`quote()`-Funktion) und für den Fortschritt nur die ganzzahlige Eigenschaft am FA. Termintreue und Durchlaufzeit gab
es noch nicht. Es gibt keine Datenbankmodelle für Kennzahlen; Berichte sind Code-Registrierungen
(`apps/reporting/registry.py`). Die Kennzahlenbibliothek folgt demselben Muster (Registry im Code, keine Tabellen).

**Datengrundlage der Produktion** (`apps/produktion/models.py`):

- `Fertigungsauftrag`: `menge`, `gut_menge` (fertig gemeldet), `termin` (Endtermin), `status`
  (`ENTWURF`, `FREIGEGEBEN`, `IN_ARBEIT`, `TEILGEFERTIGT`, `ABGESCHLOSSEN`, `STORNIERT`), `freigegeben_am`,
  `abgeschlossen_am`, `artikel`.
- `FAArbeitsgang`: `arbeitsplatz`, Mengen je Arbeitsgang.
- `Rueckmeldung`: `zeitpunkt`, `gut_menge`, `ausschuss_menge`, `nacharbeit_menge`, `ausschuss_grund`,
  `arbeitsgang → auftrag → artikel`, `arbeitsgang → arbeitsplatz`, optional `mitarbeiter` (wird von der Bibliothek
  **nie** ausgewertet).
- Es gibt keine eigene „Produktionslinie“; der Filter „Produktionslinie/Arbeitsplatz“ verwendet den Arbeitsplatz
  (`stammdaten.Arbeitsplatz`) der Arbeitsgänge.

---

## 2. Definitionen

Alle Kennzahlen liegen in der Registry `apps/kennzahlen/registry.py`; die Funktionen der Produktionskennzahlen in
`apps/kennzahlen/produktion.py`, die reinen Formeln in `apps/kennzahlen/formeln.py`. Dieselben Definitionen zeigen
die Seite **Kennzahlen** (`/kennzahlen/`) und die REST-API (`/api/v1/kennzahlen/`, Feld der Definition je Eintrag).

| Schlüssel | Name | Formel | Datenquelle | Einheit | Filter | Mindestdatenbasis | Aktualität / veraltet |
|---|---|---|---|---|---|---|---|
| `auftragsfortschritt` | Auftragsfortschritt | Mittelwert über die Aufträge von `min(Gutmenge ÷ Auftragsmenge × 100; 100)` (Formel wie `Fertigungsauftrag.fortschritt_prozent`); Aufträge mit Menge 0 zählen nicht | `Fertigungsauftrag` mit Status freigegeben / in Arbeit / teilgefertigt (mit Auftragsfilter: genau dieser Auftrag, auch abgeschlossen); Datenstand = jüngste Fertigmeldung bzw. Freigabe | % | Arbeitsplatz, Artikel, Auftrag | 1 Auftrag | Live-Momentaufnahme; Zeitraum und Stichtag wirken nicht; nie „veraltet“ |
| `ausschussquote` | Ausschussquote | `Σ Ausschuss ÷ (Σ Gut + Σ Ausschuss) × 100`; Nacharbeit zählt nicht | `Rueckmeldung` mit `zeitpunkt` im Zeitraum, alle Arbeitsgänge (wie Bericht `produktion.ausschuss` und Cockpit) | % | Zeitraum, Arbeitsplatz, Artikel, Auftrag | 1 Rückmeldung mit Menge | veraltet, wenn die jüngste Rückmeldung > 7 Tage vor dem Zeitraumende liegt |
| `termintreue` | Termintreue | `Anzahl (abgeschlossen_am ≤ termin) ÷ Anzahl abgeschlossener Aufträge mit Endtermin × 100` | `Fertigungsauftrag` Status abgeschlossen, `abgeschlossen_am` im Zeitraum, `termin` gesetzt | % | Zeitraum, Arbeitsplatz, Artikel, Auftrag | 3 Aufträge | veraltet, wenn der jüngste Abschluss > 30 Tage vor dem Zeitraumende liegt |
| `durchlaufzeit` | Durchlaufzeit | Mittelwert `(abgeschlossen_am − freigegeben_am)` in Kalendertagen | `Fertigungsauftrag` Status abgeschlossen, `abgeschlossen_am` im Zeitraum, mit Freigabedatum | Tage | Zeitraum, Arbeitsplatz, Artikel, Auftrag | 3 Aufträge | veraltet, wenn der jüngste Abschluss > 30 Tage vor dem Zeitraumende liegt |

### Ergebnis und Status

Jede Berechnung liefert ein `Ergebnis` (`apps/kennzahlen/ergebnis.py`) mit Wert, Status, Datenstand (Zeitpunkt des
jüngsten einbezogenen Datensatzes), Datenbasis (Anzahl Datensätze), Mindestdatenbasis, verwendeten Filtern,
Hinweisen, Details und Berechnungszeitpunkt.

| Status | Regel (zentral in `registry._status`) | Wert |
|---|---|---|
| `GUELTIG` – gültig | Datenbasis ≥ Mindestdatenbasis und Datenstand aktuell genug | gerundet auf 1 Nachkommastelle (`Decimal.quantize` wie die bestehenden Berichte) |
| `ZU_WENIG_DATEN` – zu wenig Daten | Datenbasis < Mindestdatenbasis oder kein Wert berechenbar | `None` / „–“ – **nie 0** |
| `VERALTET` – veraltet | jüngster Datensatz älter als `veraltet_nach_tagen` vor dem Bezugstag (Zeitraumende = `min(bis, stichtag)`) | Wert wird angezeigt, aber markiert |
| `FEHLER` – Fehler | Ausnahme in der Kennzahlfunktion; wird protokolliert (`logger.exception`) | `None` / „–“ |

Setzt der Benutzer einen Filter, den eine Kennzahl nicht unterstützt, erscheint ein Hinweis; der Filter wird für
diese Kennzahl nicht angewendet.

### Gewählte Defaults

- Zeitraum ohne Angabe: die letzten 30 Tage bis zum Stichtag (beide einschließlich); Stichtag ohne Angabe: heute.
  Höchstens 731 Tage je Abfrage.
- „Produktionslinie“ = Arbeitsplatz der Arbeitsgänge (`stammdaten.Arbeitsplatz`), da es kein eigenes
  Linienmodell gibt.
- Alle zeitabhängigen Regeln verwenden den Stichtag, nie die aktuelle Uhrzeit ⇒ **gleiche Filter + gleicher
  Datenstand = identisches Ergebnis** (Test `test_gleiche_filter_gleiches_ergebnis`). Reihenfolgen sind fest
  sortiert, Summen werden als `Decimal` gerechnet.
- Seite und API rechnen live (kein Cache). Ein optionaler Cache steht über `berechnen(..., cache=True)` bereit
  (siehe 3.4); das Management-Cockpit behält seinen bestehenden 10-Minuten-Cache.

### Performance (gemessen mit den Demodaten)

| Ansicht | Abfragen | p95 |
|---|---|---|
| `/kennzahlen/` (Seite mit Probeberechnung aller Kennzahlen) | 10 | ≈ 12 ms |
| `GET /api/v1/kennzahlen/` | 7 | ≈ 9 ms |

Die Abfragezahl ist konstant zur Datenmenge (Aggregate in der Datenbank; Test `tests_performance.py` mit
`assertNumQueries` vor und nach dem Anlegen weiterer Aufträge/Rückmeldungen). Berichte liegen weit unter 2 s; eine
Job-Queue ist nicht nötig.

### Datenschutz

Keine Kennzahl wertet einzelne Personen aus. Die Bibliothek liest weder `Rueckmeldung.mitarbeiter` noch
Stempelungen (Test `test_keine_personenbezogenen_kennzahlen` prüft das erzeugte SQL). Leistungsgrad und
Akkordauswertungen bleiben bei Akkord/Zeiterfassungs-Compliance.

---

## 3. Entwickleranleitung

### 3.1 Neue Kennzahl registrieren

Kennzahlen sind Code-Registrierungen. Eine neue Kennzahl wird in `apps/kennzahlen/produktion.py` ergänzt oder in
einem neuen Modul (z. B. `apps/kennzahlen/lager.py`), das in `registry._laden()` importiert wird:

```python
from apps.kennzahlen import formeln
from apps.kennzahlen.registry import Roh, kennzahl


@kennzahl(
    "nacharbeitsquote", "Nacharbeitsquote",
    beschreibung="Anteil der Nacharbeit an der rückgemeldeten Menge im Zeitraum.",
    formel="Σ Nacharbeit ÷ (Σ Gut + Σ Ausschuss + Σ Nacharbeit) × 100",
    datenquelle="Rueckmeldung (zeitpunkt im Zeitraum; gut_menge, ausschuss_menge, nacharbeit_menge)",
    einheit="%",
    filter=("zeitraum", "arbeitsplatz", "artikel", "auftrag"),   # Namen aus filter.FILTERARTEN
    mindestdatenbasis=5, basis_einheit="Rückmeldungen",
    aktualitaet="Live; veraltet, wenn die jüngste Rückmeldung mehr als 7 Tage vor dem Zeitraumende liegt.",
    veraltet_nach_tagen=7,          # None = nie veraltet
    # bezug=BEZUG_STICHTAG,         # „veraltet“ ab Stichtag statt ab Zeitraumende
    # nachkommastellen=1, modul="kennzahlen", bereich="Produktion"
)
def nacharbeitsquote(f):            # f = KennzahlFilter (unveränderlich, Defaults gesetzt)
    a = ...                         # EIN Aggregat in der Datenbank, keine Schleife über Datensätze
    return Roh(wert=formeln.quote(a["nacharbeit"], a["summe"]),  # None, wenn nicht berechenbar – nie 0
               basis=a["anzahl"], datenstand=a["stand"])
```

Regeln:

- Die Funktion liefert den **ungerundeten** Wert; Rundung, Status, Fehlerbehandlung macht die Registry.
- Fehlt die Grundlage, `wert=None` zurückgeben – die Registry setzt dann „zu wenig Daten“. Niemals 0 als Ersatz.
- `datenstand` = Zeitpunkt (aware `datetime`) des jüngsten einbezogenen Datensatzes, per `Max(...)` im selben
  Aggregat ermittelt. Ohne Datenstand wird eine Kennzahl mit `veraltet_nach_tagen` als „veraltet“ markiert.
- Nur über `f` filtern, nie über `timezone.now()`/`date.today()` (Determinismus).
- Vorhandene Logik wiederverwenden (z. B. `rueckmeldungen(f)`, `abgeschlossene_auftraege(f)` in
  `produktion.py`), reine Formeln in `formeln.py` ablegen und von Modellen/Berichten aus aufrufen statt sie zu
  kopieren.
- Keine personenbezogenen Kennzahlen (keine Auswertung je Mitarbeiter, keine Stempelungen).
- GoBD-relevante Daten (festgeschriebene Belege, Kalkulations-Momentaufnahmen, Fibu) werden nicht gecacht.
- Neue Filterart: in `filter.FILTERARTEN` und `KennzahlFilter` ergänzen, in `views.py`/Template und
  `api.FILTER_PARAMETER` aufnehmen.

Seite, REST-API und Definitionstabelle zeigen die neue Kennzahl ohne weiteren Code.

### 3.2 Testen

Tests nach dem Muster von `apps/kennzahlen/tests.py` (Basisklasse `Basis` mit Demodaten und Hilfen `_fa`,
`_abgeschlossen`, `_rm`, feste Daten ab `TAG = 2020-03-31`, damit keine echten Demodaten in den Zeitraum fallen):

1. **Wert und Formel** an einem kleinen, von Hand nachgerechneten Beispiel (Status `GUELTIG`, Datenstand, Basis).
2. **Zu wenig Daten**: unter der Mindestdatenbasis ist `wert is None` und Status `ZU_WENIG_DATEN`.
3. **Veraltet**: Stichtag weit nach dem jüngsten Datensatz ⇒ Status `VERALTET`.
4. **Determinismus**: zweimal mit demselben `KennzahlFilter` rechnen und `Ergebnis.vergleichswert()` vergleichen
   (alles außer dem Berechnungszeitpunkt).
5. **Filter**: jeder unterstützte Filter verändert die Datenbasis wie erwartet.
6. **Abfragen**: in `apps/kennzahlen/tests_performance.py` greift `assertNumQueries` für Seite und API – die Zahl
   darf mit der Datenmenge nicht wachsen; ≤ 15 Abfragen je Ansicht.

`test_registry_vollstaendig_dokumentiert` prüft automatisch, dass jede registrierte Kennzahl Name, Beschreibung,
Formel, Datenquelle, Einheit und Aktualität hat. Tests immer seriell: `python manage.py test apps.kennzahlen
--noinput`.

### 3.3 Rechte und Menü

- Seite und API verlangen das Recht **Kennzahlen – lesen** (Modul `kennzahlen`, registriert über `erp_modul` in
  `apps/kennzahlen/apps.py`, Menüeintrag **Kennzahlen**). Das Modul legt der bestehende Modulabgleich beim
  `migrate` (Signal `post_migrate` in `apps/core/apps.py`) an; Profilrechte setzt `erp_grunddaten`.
- Standardprofile mit Leserecht: `apps/core/profile.py` (Leitung, Produktion, Fertigungsleitung,
  Qualitätsbeauftragter, Arbeitsvorbereitung, Buchhaltung, Nur Lesen; Administrator hat alle Rechte). Weitere
  Profile über **Verwaltung → Benutzer & Rechte**.
- Braucht eine neue Kennzahl zusätzlich das Leserecht eines anderen Moduls (z. B. `fibu`), wird es über
  `modul="fibu"` angegeben: Seite und API zeigen die Kennzahl nur Benutzern mit diesem Leserecht
  (`registry.sichtbar(user)`); ohne Recht liefert `GET /api/v1/kennzahlen/<schluessel>/` 404.

### 3.4 Cache

Standard ist die Live-Berechnung. Wer eine Kennzahl häufig mit denselben Filtern abruft (Dashboards, A2), nutzt
`berechnen(schluessel, f, cache=True)`. Das läuft ausschließlich über den bestehenden Mechanismus
`apps.core.cache.kennzahl`; der Schlüssel enthält einen Versionszähler (`erp:kz:kennzahlen:version`), den
`apps/kennzahlen/signals.py` bei jedem Speichern/Löschen eines Modells der Apps in `QUELL_APPS` (derzeit
`produktion`) nach dem Commit erhöht. Liest eine neue Kennzahl aus einer weiteren App, diese App in `QUELL_APPS`
eintragen. Massen-Updates ohne Signale: `apps.kennzahlen.signals.invalidieren()` aufrufen.
