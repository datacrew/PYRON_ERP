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
