# Schichtübergabebuch (P6 / Feature A3)

App `apps/schichtbuch`, Menü **Schichtübergabebuch** (`/schichtbuch/`). Diese Seite ist die Entwicklerdoku: Aufbau,
Datenmodell, Service-Schnittstelle, Sichtbarkeit, GoBD-Schutz, Rechte und Tests. Die Bedienung für Anwender steht in
`hilfe/schichtuebergabebuch.md`, Betrieb und Update in `deploy/INSTALLATION.md`, Abschnitt 50.

Das Modul baut auf A2 auf: Produktionslinien (`hallenmonitor.Produktionslinie` mit ihren Arbeitsplätzen) sind die
Grundlage für Zuordnung und Sichtbarkeit.

## 1. Überblick

| Modell | Zweck |
|---|---|
| `Schicht` | Schichtdefinition (Code, Bezeichnung, Beginn, Ende, Reihenfolge, aktiv). Ende < Beginn = endet am Folgetag. |
| `Linienzuordnung` | Benutzer ↔ Produktionslinie; Grundlage der Sichtbarkeit für Nicht-Schichtleiter |
| `Eintrag` | logische Klammer eines Punktes: Nummer (`SB-JJJJ-xxxxx`), Bearbeitungsstatus, Zuständigkeit, gültige Version |
| `EintragVersion` | Inhalt (Kategorie, Titel, Text, Schichtdatum, Schicht, Linie, Arbeitsplatz, FA, WA, Störmeldung, Lesebestätigung). Entwurf → freigegeben (unveränderlich, SHA-256) |
| `Verlauf` | unveränderliches Protokoll je Eintrag: Freigabe, Korrektur, Status, Zuständigkeit, Kommentar, Gelesen |
| `Lesebestaetigung` | „gelesen“ je Benutzer und **Version** |
| `Uebergabe` | Übergabe einer Schicht (je Linie oder linienübergreifend); Entwurf → abgeschlossen (Nummer `SU-JJJJ-xxxxx`, JSON-Inhalt, SHA-256) |
| `UebergabePunkt` | festgeschriebener Punkt einer Übergabe: Version, Art (offen/erledigt), „neu“, Status und Zuständigkeit zum Übergabezeitpunkt |
| `UebergabeBestaetigung` | Übernahme durch die Folgeschicht (je Benutzer) |

Kategorien (`models.Kategorie`): `STOERUNG`, `MATERIAL`, `QUALITAET`, `AUFGABE` (offene Aufgabe), `INFO`.
Bearbeitungsstatus (`Eintrag.Status`): `OFFEN`, `IN_ARBEIT`, `ERLEDIGT`.

### Lebenszyklus eines Eintrags

1. `entwurf_anlegen(daten, user)` – `Eintrag` ohne Nummer plus `EintragVersion` 1 im Status `ENTWURF`. Nur der
   Ersteller sieht und bearbeitet den Entwurf.
2. `entwurf_speichern(version, daten, user)` – ändert den Entwurf; geprüft wird der zusammengeführte Stand
   (übergebene Felder plus bisherige Werte), z. B. „Arbeitsplatz gehört zur Linie“.
3. `freigeben(version, user)` – nur der Ersteller. Bei der ersten Freigabe wird die Nummer über
   `apps.core.nummernkreise.naechste_nummer("SCHICHTBUCH", …)` vergeben, die Prüfsumme berechnet und die Version
   als `aktuelle_version` gesetzt. Kategorie `INFO` wird dabei sofort `ERLEDIGT`.
4. `korrektur_anlegen(eintrag, user, korrekturgrund)` – neue Version als Entwurf (Kopie der gültigen Version,
   `vorgaenger` gesetzt). Höchstens ein Entwurf je Eintrag (Constraint `schichtbuch_ein_entwurf`). Die Freigabe der
   Korrektur verlangt einen Korrekturgrund und protokolliert `KORRIGIERT`.
5. `bearbeiten(eintrag, user, status=None, verantwortlich=False, kommentar="")` – Status und/oder Zuständigkeit
   ändern bzw. kommentieren. `verantwortlich=False` heißt „unverändert“, `None` „niemand“. Jede Änderung erzeugt
   einen `Verlauf`-Eintrag mit altem und neuem Wert.
6. `lesen_bestaetigen(eintrag, user)` – nur, wenn die gültige Version eine Lesebestätigung anfordert; idempotent.
   Weil die Bestätigung an der Version hängt, ist sie nach einer Korrektur erneut nötig.
7. `entwurf_loeschen(version, user)` – nur Entwürfe; Ersteller oder Recht „löschen“.

Alle Funktionen werfen bei fachlichen Fehlern `SchichtbuchFehler` mit deutscher Meldung. Die Views zeigen diese
Meldung im Formular bzw. als Nachricht an.

### Schichten

* `aktuelle_schicht(jetzt=None)` → `(Schicht, Schichtdatum)`. Eine Nachtschicht nach Mitternacht gehört zum
  Schichtdatum des Vortags.
* `folgeschicht(schicht, datum)` → nächste aktive Schicht nach `reihenfolge`; nach der letzten folgt die erste am
  nächsten Tag.
* Migration `0003_grunddaten` legt Früh (F, 06–14), Spät (S, 14–22) und Nacht (N, 22–06) sowie die Nummernkreise
  `SCHICHTBUCH` (SB-) und `SCHICHTUEBERGABE` (SU-) an (jeweils `get_or_create`, vorhandene Daten bleiben).
* Die Schichten sind bewusst unabhängig vom Schichtmodell der Kapazitätsplanung.

### Übergaben

1. `uebergabe_anlegen(datum, schicht, linie, user, bemerkung)` – eine Übergabe je Schichtdatum, Schicht und Linie
   (`linie=None` = linienübergreifend; Constraint mit `nulls_distinct=False`).
2. `punkte_ermitteln(uebergabe)` → `(seit, [(art, neu, eintrag)])` – Live-Vorschau:
   * **offen**: alle freigegebenen Einträge der Linie mit Status ≠ `ERLEDIGT`,
   * **erledigt**: Einträge, deren `erledigt_am >= seit`,
   * `seit` = Abschlusszeitpunkt der letzten abgeschlossenen Übergabe derselben Linie, sonst Beginn der
     übergebenden Schicht,
   * `neu` = erstmals freigegeben seit `seit`.
   Zur Linie gehört ein Eintrag, wenn seine Linie passt **oder** sein Arbeitsplatz zur Linie gehört (`_linien_q`).
3. `uebergabe_abschliessen(uebergabe, user)` – schreibt die Punkte als `UebergabePunkt` fest (Version, Status und
   Zuständigkeit zum Zeitpunkt), bestimmt Folgeschicht und Folgedatum, vergibt die Nummer
   (`naechste_nummer("SCHICHTUEBERGABE", datum)`), erzeugt `inhalt` (kanonisches JSON, `sort_keys`, kompakte
   Trenner) und `pruefsumme = sha256(inhalt)`.
4. `uebernahme_bestaetigen(uebergabe, user)` – Übernahme durch die Folgeschicht, idempotent je Benutzer.

## 2. Sichtbarkeit (Abnahmekriterium „nur relevante Übergaben“)

| Wer | sieht |
|---|---|
| Schichtleitung (Recht `schichtbuch.freigeben`) | alle freigegebenen Einträge und alle Übergaben |
| übrige Benutzer mit Leserecht | Einträge ihrer Linien (über `Linienzuordnung`, direkt oder über einen Arbeitsplatz der Linie), Einträge ohne Linie und ohne Arbeitsplatz, selbst angelegte und ihnen zugewiesene Einträge; Übergaben ihrer Linien, linienübergreifende und selbst angelegte Übergaben |
| nur der Ersteller | Entwürfe (Erfassung und Korrektur) |

* `eintraege_sichtbar(user)`, `uebergaben_sichtbar(user)` und `darf_sehen(user, eintrag)` sind die einzigen
  Stellen der Regel. Die Views liefern für nicht sichtbare Datensätze **404** (keine Aussage über die Existenz).
* In einer sichtbaren Übergabe werden Punkte ausgeblendet, die der Benutzer nicht sehen darf; die Seite nennt deren
  Anzahl.
* Die Linienzuordnungen werden je Request am Benutzerobjekt zwischengespeichert (`user._schichtbuch_linien`).

## 3. GoBD-analoger Schutz

Doppelt abgesichert: in Python (`save()`/`delete()` werfen `SchichtbuchFehler`) und in PostgreSQL (Migration
`0002_gobd_trigger`):

| Trigger | Tabelle | Wirkung |
|---|---|---|
| `schichtbuch_version_gobd` | `schichtbuch_eintragversion` | freigegebene Versionen weder änderbar noch löschbar; bei Freigabe muss die Prüfsumme passen |
| `schichtbuch_eintrag_gobd` | `schichtbuch_eintrag` | Eintrag mit freigegebener Version nicht löschbar; Nummer unveränderlich |
| `schichtbuch_verlauf_unveraenderlich` | `schichtbuch_verlauf` | nur Anlage |
| `schichtbuch_lesebestaetigung_unveraenderlich` | `schichtbuch_lesebestaetigung` | nur Anlage |
| `schichtbuch_uebernahme_unveraenderlich` | `schichtbuch_uebergabebestaetigung` | nur Anlage |
| `schichtbuch_uebergabe_gobd` | `schichtbuch_uebergabe` | abgeschlossene Übergaben unveränderlich/unlöschbar; Prüfsumme muss zum Inhalt passen |
| `schichtbuch_punkt_gobd` | `schichtbuch_uebergabepunkt` | Punkte einer abgeschlossenen Übergabe weder ergänz-, änder- noch löschbar |

**Prüfsumme einer Version** (`EintragVersion.pruefsumme_berechnen`, identisch im Trigger): SHA-256 über die mit
`chr(31)` verbundenen Werte in dieser Reihenfolge:

```
eintrag_id, version, vorgaenger_id, kategorie, titel, text, datum (JJJJ-MM-TT), schicht_id, linie_id,
arbeitsplatz_id, fertigungsauftrag_id, wartungsauftrag_id, stoermeldung_id, lesebestaetigung ("1"/"0"),
korrekturgrund, erstellt_von_id
```

`NULL` wird als Leerstring eingesetzt. Wer ein Inhaltsfeld ergänzt, muss Python-Methode, Trigger (neue Migration)
und `services.INHALTSFELDER` gemeinsam ändern; bestehende Prüfsummen bleiben nur gültig, wenn das neue Feld nicht in
die Prüfsumme eingeht.

`Eintrag.status`, `verantwortlich` und `erledigt_am` sind bewusst **änderbar**: Sie sind Bearbeitungsstand, kein
Inhalt. Jede Änderung wird im unveränderlichen `Verlauf` protokolliert.

`erp_pruefen` prüft die sieben Trigger auf Vorhandensein und Aktivität und rechnet alle Prüfsummen nach
(`services.integritaet_pruefen()`, Ausgabe „Prüfsummen Schichtübergabebuch: n geprüft, m Fehler“).
`Verlauf` und `Lesebestaetigung` sind in `apps/core/signals.py` vom allgemeinen Audit-Log ausgenommen, weil sie
selbst Protokolle sind.

## 4. Oberfläche, Rechte und Menü

| URL-Name | Pfad | Recht |
|---|---|---|
| `schichtbuch:index` | `/schichtbuch/` | lesen |
| `schichtbuch:eintrag_neu` | `eintraege/neu/` (Vorbelegung über `?linie=`, `kategorie=`, `fa=`, `wa=`, `sm=`) | anlegen |
| `schichtbuch:eintrag` | `eintraege/<pk>/` | lesen |
| `schichtbuch:entwurf` / `freigeben` / `entwurf_loeschen` | `eintraege/<pk>/…` | anlegen |
| `schichtbuch:korrektur` / `bearbeiten` | `eintraege/<pk>/…` | ändern |
| `schichtbuch:gelesen` | `eintraege/<pk>/gelesen/` | lesen |
| `schichtbuch:uebergaben` / `uebergabe` / `uebergabe_uebernehmen` | `uebergaben/…` | lesen |
| `schichtbuch:uebergabe_neu` / `uebergabe_abschliessen` / `uebergabe_loeschen` | `uebergaben/…` | anlegen (Löschen fremder Entwürfe: löschen) |
| `schichtbuch:schichten_*`, `schichtbuch:linienzuordnungen_*` | generische Pflege | jeweiliges Recht **und** freigeben |

Modul `schichtbuch` (`apps.py`: Icon `bi-journal-check`, Reihenfolge 29) wurde zusammen mit den Views registriert.
Standardprofile (`apps/core/profile.py`):

| Profil | Rechte |
|---|---|
| Leitung | lesen, freigeben |
| Fertigungsleitung | alle |
| Produktion, Instandhaltung, Qualitätsbeauftragter | lesen, anlegen, ändern |
| Nur Lesen | lesen (automatisch) |
| Terminal, Hallenmonitor | keine |

Weitere Profile erhalten das Modul über die Benutzerverwaltung.

## 5. Verknüpfungen

`EintragVersion` verweist (optional, `PROTECT`) auf `produktion.Fertigungsauftrag`, `instandhaltung.Wartungsauftrag`
und `instandhaltung.Stoermeldung`. Die Detailseite verlinkt FA (`produktion:detail`) und WA
(`instandhaltung:auftrag_detail`); für Störmeldungen gibt es keine Detailseite. Die Auswahl im Formular zeigt nur offene
Vorgänge (FA in `OFFENE_STATI`, WA nicht erledigt/storniert, Störmeldungen neu/in Arbeit); bei Korrekturen bleiben
bereits verknüpfte, inzwischen abgeschlossene Vorgänge wählbar.

## 6. Datenschutz

Personenbezug nur, wo er für die Nachvollziehbarkeit nötig ist (Ersteller, Zuständige, Lesebestätigung, Übernahme).
Es gibt keine Auswertungen je Person (keine Zählungen, Dauern, Ranglisten). Ein Test stellt sicher, dass Views und
Services keine Aggregationen dieser Art enthalten.

## 7. Tests

`apps/schichtbuch/tests.py` (27 Tests): Erfassung/Freigabe/Nummer, Korrektur als Version, Unveränderlichkeit
(Python **und** Trigger per SQL), Status/Zuständigkeit/Kommentar mit Verlauf, Lesebestätigung je Version,
Verknüpfungen, Schicht- und Folgeschichtlogik inkl. Nacht, Übergabe mit offenen/erledigten/neuen Punkten und
Übernahme, Sichtbarkeit (Linie, Arbeitsplatz der Linie, eigene/zugewiesene, 404), Rechte und Profile, Oberfläche,
Integritätsprüfung.

```bash
python manage.py test apps.schichtbuch --noinput
```

Außerdem sind die Seiten in `apps/core/tests_performance.py` (Query-Budget) und `tests_ui/mobil_check.py`
eingetragen; der Hilfeartikel wird von `apps/core/tests_hilfe.py` geprüft.

## 8. Gewählte Standardwerte und Grenzen

**Standardwerte:** Dreischichtmodell Früh/Spät/Nacht; Nummern SB-/SU- jahresbezogen; Information ist mit der Freigabe
erledigt; Folgeschicht nach Reihenfolge; erledigte Punkte seit der letzten Übergabe derselben Linie; Übergabe ohne
Linie = linienübergreifend; Lesebestätigung optional je Eintrag.

**Grenzen:** keine Benachrichtigung (Push/E-Mail), keine REST-API, kein Druck/PDF der Übergabe, keine
Personalplanung (C3), Trigger nur für PostgreSQL, Sichtbarkeit setzt gepflegte Linienzuordnungen voraus, Status und
Zuständigkeit werden protokolliert, aber nicht versioniert.
