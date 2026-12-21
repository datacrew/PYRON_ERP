# Materialbereitstellung für die Fertigung (P6 / Feature A5)

Entwickleranleitung für `apps/materialbereitstellung` (Menü **Materialbereitstellung**, `/materialbereitstellung/`).
Anwenderhilfe: `hilfe/materialbereitstellung.md`, Betrieb: `deploy/INSTALLATION.md` Abschnitt 59. Spezifikation:
`docs/Feature_Agenda_P6.md`, Abschnitt A5.

## 1. Überblick

Das Modul stellt das Material freigegebener Fertigungsaufträge **transparent an Linie bzw. Arbeitsplatz bereit**:

1. **Bereitstellliste anlegen** – je Fertigungsauftrag aus dem Auftragsmaterial (Stückliste, bei der Freigabe in
   `produktion_famaterial` übernommen); übernommen wird der offene Bedarf (Soll − entnommen) abzüglich der Mengen,
   die andere Bereitstelllisten bereits abdecken. Nummer aus dem Nummernkreis `BEREITSTELLUNG` (`BS-2026-00001`).
2. **Kommissionieren** – je Position vom gewählten Quellbestand (FEFO-Reihenfolge, wahlweise per Barcode-Scan der
   Charge) an den **Bereitstellort**: eine Umbuchung *frei → frei* über `apps.lager.services.buchen`.
3. **Bereitstellung abschließen** – das Lager meldet die Liste als bereitgestellt; Fehlmengen bleiben sichtbar.
4. **Quittieren** – Produktion (oder Lager) bestätigt den Erhalt je Position; Abweichungen zur bereitgestellten Menge
   brauchen eine Bemerkung. Die Liste wird mit Inhalt und SHA-256-Prüfsumme **festgeschrieben** (GoBD-Trigger).
5. **Verbrauch / Rücklagerung** – Material am Bereitstellort wird über die bestehende **Materialentnahme** der
   Produktion (`apps.produktion.services.material_entnehmen`) zum Auftrag verbraucht oder ins Lager zurückgebucht.

Abnahmekriterien und Umsetzung:

| Kriterium | Umsetzung |
|---|---|
| Bereitstellung und Fehlmengen je Auftrag nachvollziehbar | Liste je Auftrag mit Bedarf, bereitgestellt, verbraucht, an der Linie, Fehl-/Mehrmenge je Position; unveränderliches Bereitstelljournal mit Verweis auf die Lagerbewegung; Fehlteilübersicht je Auftrag mit Fehlbestand; quittierter Stand mit Prüfsumme |
| Chargenpflichtige Materialien rückverfolgbar | Charge wird beim Kommissionieren aus dem Quellbestand übernommen, in Bereitstellbuchung **und** Lagerbewegung gespeichert, beim Verbrauch an die Materialentnahme (`produktion_materialentnahme.charge`) weitergegeben → bestehende Chargen-Rückverfolgung (Vorwärts/Rückwärts) bleibt vollständig; Chargen der Linie im quittierten Inhalt |
| Lager- und Chargenabläufe nicht umgangen | Bestände nur über `lager.buchen` bzw. `produktion.material_entnehmen`; Lagerjournal-Trigger, Inventursperre, Chargenpflicht, Sperrbestand gelten unverändert; gesperrte/abgelaufene Chargen werden zusätzlich nicht bereitgestellt; Tests prüfen Lagerjournal, Inventursperre sowie gesperrte/abgelaufene Chargen |

## 2. Datenmodell

Migrationen: `0001_initial` (Tabellen), `0002_gobd_trigger` (PostgreSQL-Trigger), `0003_grunddaten` (Nummernkreis).

| Modell / Tabelle | Inhalt |
|---|---|
| `Bereitstellort` / `materialbereitstellung_bereitstellort` | Bereitstellfläche: `code`, `bezeichnung`, **`lagerort`** (Pflicht), `lagerplatz`, `arbeitsplatz`, `linie` (A2), `standard`, `aktiv` |
| `Bereitstellliste` / `materialbereitstellung_bereitstellliste` | `nummer`, `fertigungsauftrag`, `bereitstellort`, festgehaltenes Ziel `ziel_lagerort`/`ziel_lagerplatz`, `bedarfstermin`, `status`, Zeitpunkte/Benutzer je Schritt, `quittung_bemerkung`, `mit_abweichung`, `storno_grund`, `inhalt`, `pruefsumme` |
| `Bereitstellposition` / `materialbereitstellung_bereitstellposition` | `liste`, `position` (10, 20, …), `fa_material`, `artikel`, `bedarf_menge` (Bedarf bei Anlage), `quittiert_menge` |
| `Bereitstellbuchung` / `materialbereitstellung_bereitstellbuchung` | Journal: `art` (Bereitstellung/Rücklagerung/Verbrauch), `menge`, `charge`, von/nach Lagerort/-platz, `lagerbewegung` (1:1, Pflicht), `materialentnahme` (1:1 bei Verbrauch), `gescannt`, `zeitpunkt`, `benutzer` |

**Status-Workflow:** `OFFEN` → `KOMMISSIONIERUNG` (erste Buchung) → `BEREITGESTELLT` → `QUITTIERT`; aus den aktiven
Status jederzeit `STORNIERT` (nur ohne Material an der Linie). Eine Nachlieferung nach *Bereitgestellt* setzt die
Liste wieder auf *In Kommissionierung*.

**Mengen werden nie gespeichert, sondern immer aus dem Journal berechnet** (`services._mengen`):

| Größe | Formel |
|---|---|
| bereitgestellt | Σ Bereitstellungen − Σ Rücklagerungen |
| verbraucht | Σ Verbrauchsbuchungen |
| an der Linie | bereitgestellt − verbraucht |
| Fehlmenge | max(Bedarf − bereitgestellt, 0) |
| Mehrmenge | max(bereitgestellt − Bedarf, 0) |

**Abdeckung bei der Anlage** (`_abgedeckt`): aktive Listen decken max(Bedarf − verbraucht, an der Linie) ab,
quittierte Listen nur das noch an der Linie liegende Material – so entsteht keine doppelte Bereitstellung, und
nach Verbrauch oder Rücklagerung kann der Rest erneut auf eine neue Liste.

## 3. GoBD und Integrität

Trigger (Migration 0002, nur PostgreSQL; `erp_pruefen` prüft sie als Pflicht-Trigger, gesamt **104**):

| Trigger | Regel |
|---|---|
| `mb_liste_gobd` | quittierte/stornierte Listen unveränderlich; Nummer unveränderlich; Quittierung nur mit Inhalt und passender SHA-256-Prüfsumme; Listen mit Buchungen nicht löschbar |
| `mb_position_gobd` | Positionen quittierter/stornierter Listen unveränderlich und nicht ergänzbar; Material und Auftragsbezug einer Position unveränderlich |
| `mb_buchung_unveraenderlich` | Bereitstelljournal weder änderbar noch löschbar (Korrektur = Rücklagerung) |

Zusätzlich verbieten `Bereitstellbuchung.save()`/`delete()` Änderungen auf Modellebene. `erp_pruefen` ruft
`services.integritaet_pruefen()` (Zeile „Prüfsummen/Lagerabgleich Materialbereitstellung“): Prüfsummen aller
quittierten Listen und Abgleich jeder Bereitstellbuchung mit ihrer Lagerbewegung (Menge, Artikel, Charge).
Das Modul ist in `apps/core/signals.py` vom generischen Änderungsprotokoll ausgeschlossen (eigenes Journal, Trigger).

## 4. Lagerbezug

- **Bereitstellorte sind Lagerorte.** Bereitgestelltes Material bleibt Lagerbestand (Bestandsart *frei*) am
  Bereitstell-Lagerort; die Umbuchung hat keinen Werteffekt, Bestandsbewertung und Inventur bleiben korrekt.
- Lagerbewegungen erhalten `quelle="bereitstellung"`, `quelle_id` = Liste und `beleg_nummer` = Listennummer –
  im Lagerjournal ist jede Bewegung der Liste zugeordnet.
- **Quellen** der Kommissionierung: `produktion.entnahme_bestaende` (FEFO, ohne gesperrte Chargen) ohne Bestände an
  Bereitstell-Lagerorten; abgelaufene Chargen werden angezeigt, aber abgewiesen.
- **Fehlteilübersicht** (`fehlteiluebersicht`): je aktiver Liste die Fehlmenge, der frei verfügbare Bestand
  außerhalb der Bereitstellorte (ohne gesperrte/abgelaufene Chargen) und der echte **Fehlbestand**. Freier Bestand
  wird in Bedarfsreihenfolge zugeteilt, damit derselbe Bestand nicht mehrfach als verfügbar erscheint.
- **Verbrauch** nutzt die Bestandszeile am Bereitstellort und `material_entnehmen` → Lagerabgang, Materialentnahme
  mit Charge, Fortschritt am Auftragsmaterial wie bei der normalen Entnahme. Material, das an der Linie ohne Liste
  entnommen wird (normale Materialentnahme vom Bereitstell-Lagerort), ist im Lager korrekt, erscheint aber nicht im
  Bereitstelljournal (Liste zeigt dann zu viel „an der Linie“ → Rücklagerung scheitert sauber am Lagerbestand).

## 5. Standardwerte (ohne Rückfrage gewählt)

| Thema | Standard |
|---|---|
| Bereitstellorte | werden **nicht** automatisch angelegt; Einrichtung: eigener Lagerort (z. B. `PV-L1`), dann Bereitstellort |
| Vorschlag Bereitstellort | Arbeitsplatz des ersten Arbeitsgangs → Linie dieses Arbeitsplatzes → Standard-Bereitstellort → einziger aktiver |
| Vorschlag Bedarfstermin | wie Engpassradar: geplanter Start (Feinplanung) → Starttermin → Liefertermin → heute |
| Positionen | erste Stücklistenebene aus dem Auftragsmaterial; Positionsnummern 10, 20, … |
| Quittierung | Standardmenge = bereitgestellte Menge; Bemerkung Pflicht bei Abweichung davon; `mit_abweichung` auch bei Fehl-/Mehrmenge zum Bedarf |
| Storno | nur ohne Material an der Linie |
| Barcode | Position `BSP-<id>` (Code 128 auf dem PDF), Listennummer; Charge per Scan im Kommissionierdialog |
| Überfällig | kommissionierbare Liste mit Bedarfstermin vor heute |

## 6. Rechte und Oberfläche

Rechte-Modul `materialbereitstellung` (Modulabgleich bei `migrate`):

| Aktion | erlaubt |
|---|---|
| lesen | Listen, Fehlteile, Bereitstellorte, Journal ansehen, PDF drucken |
| anlegen | Listen und Bereitstellorte anlegen |
| aendern | kommissionieren, abschließen, zurücklagern, Bereitstellorte ändern; **Verbrauch** zusätzlich *Produktion ändern* |
| freigeben | quittieren |
| loeschen | stornieren, Bereitstellorte löschen |

Profile (`apps/core/profile.py`): Produktion lesen/anlegen/ändern/freigeben; Fertigungsleitung und Lagerist alle;
Leitung lesen/freigeben; Sachbearbeiter Einkauf und Arbeitsvorbereitung lesen; Terminal, Hallenmonitor, Betriebsrat
keine. *Nur Lesen* erhält wie überall nur *lesen*.

Seiten: Übersicht mit Filter (Status, Bereitstellort, Bedarf bis, überfällig, Suche) und „Aufträge ohne
Bereitstellung“, Fehlteilübersicht, Listendetail mit Positionen/Journal, Kommissionieren/Rücklagern/Verbrauch je
Position, Quittieren, Stornieren, PDF-Bereitstellliste mit Barcodes, Barcode-Suche, Bereitstellorte (generische
Stammdatenmaske). Keine Auswertung je Person; Benutzer erscheinen nur als Beleg-/Journalangabe.

## 7. Erweitern

- Neue Buchungsart: `Bereitstellbuchung.Art` erweitern, `_mengen` und `chargen_an_linie` anpassen, Buchung **immer**
  über einen bestehenden Lager-/Produktionsservice erzeugen und die Lagerbewegung verknüpfen.
- Nummernkreis nur über `apps.core.nummernkreise.naechste_nummer("BEREITSTELLUNG")`.
- Trigger ändern: neue Migration mit `CREATE OR REPLACE FUNCTION`, `PFLICHT_TRIGGER` in `erp_pruefen` pflegen.
- Tests: `apps/materialbereitstellung/tests.py` (Anlage, Workflow, Chargen, Inventursperre, Fehlteile, GoBD,
  Ansichten, Rechte, Registrierung).

## 8. Grenzen

- Keine Reservierung: der freie Bestand bleibt bis zur Kommissionierung für alle verfügbar (Engpassradar A4 rechnet
  unverändert ohne Bereitstellung).
- Keine automatische Listenanlage bei Freigabe, kein Nachschub-/Kanban-Steuerung, keine Wellen-/Sammelkommissionierung.
- Nur erste Stücklistenebene (Auftragsmaterial); Unteraufträge werden nicht bereitgestellt.
- Verbrauch je Position und Charge einzeln; keine Rückmeldung über Terminal/BDE.
- Kein Etikettendruck über `apps.druck`, keine REST-API, keine Benachrichtigungen.
- Trigger nur für PostgreSQL.
