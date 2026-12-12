---
titel: Gefahrgut und Gefahrstoffe (ADR, Sicherheitsdatenblätter)
bereich: Einkauf & Logistik
modul: gefahrgut
seiten: gefahrgut:*
stichworte: Gefahrgut, Gefahrstoff, ADR, UN-Nummer, UN, Klasse, Nebengefahr, Verpackungsgruppe, Tunnelcode, Tunnelbeschränkungscode, Beförderungskategorie, 1000-Punkte, 1000 Punkte, Freistellung, 1.1.3.6, begrenzte Menge, LQ, freigestellte Menge, EQ, umweltgefährdend, Sicherheitsdatenblatt, SDB, Version, veraltet, Beförderungspapier, 5.4.1, Gefahrzettel, Etikett, Gefahrgutbeauftragter, Versandsperre, Dienstleister, Freigabe, CSV-Import
reihenfolge: 66
---
Unter **Gefahrgut** pflegen Sie die Gefahrgutdaten Ihrer Artikel nach **ADR**, verwalten die **Sicherheitsdatenblätter (SDB)** mit Versionsstand, prüfen Lieferscheine nach der **1000-Punkte-Regel** und erzeugen das **Beförderungspapier** nach ADR 5.4.1 als archiviertes PDF. Der Lieferschein selbst bleibt dabei unverändert.

> **Rechtlicher Hinweis:** Die Regeln entsprechen dem Stand **ADR 2025**. Die mitgelieferten UN-Einträge sind ein kleiner Auszug als Beispiel. Stammdaten, Berechnungen und Formulare **müssen vor dem Produktivbetrieb vom Gefahrgutbeauftragten geprüft** werden; die Verantwortung für die korrekte Einstufung bleibt beim Absender.

## Wer darf was?

| Recht im Modul „Gefahrgut" | Erlaubt | Standardprofile |
|---|---|---|
| Lesen | Übersicht, UN-Nummern, Gefahrgutdaten, SDB, Lieferschein-Prüfung, Beförderungspapiere, Protokoll | Gefahrgutbeauftragter, Lagerist, Vertrieb, Leitung, Nur Lesen |
| Anlegen | Beförderungspapier zu einem Lieferschein erzeugen | Gefahrgutbeauftragter, Lagerist |
| Ändern (= **Gefahrgutdaten pflegen**) | UN-Stamm inkl. CSV-Import, Gefahrgutdaten am Artikel, SDB hochladen, Dienstleister-Freigaben, SDB-Prüfung starten | Gefahrgutbeauftragter |
| Löschen | Beförderungspapier stornieren, Gefahrgutdaten eines Artikels entfernen | Gefahrgutbeauftragter |

Das Pflegen ist bewusst vom Lesen getrennt: Lager und Vertrieb sehen alle Angaben und erzeugen Papiere, ändern aber keine Einstufungen.

## UN-Nummern-Stamm

Unter [UN-Nummern](url:gefahrgut:un) liegt eine pflegbare Tabelle (Auszug ADR Tabelle A) mit UN-Nummer (genau vier Ziffern), offizieller Benennung, Klasse, Klassifizierungscode, Nebengefahren, Verpackungsgruppe, Gefahrzettel-Muster, Tunnelcode, Beförderungskategorie, LQ-Grenze, EQ-Code und Kennzeichen „umweltgefährdend". Mehrere Einträge zu einer UN-Nummer unterscheiden sich über Verpackungsgruppe und Variante. Einträge werden deaktiviert statt gelöscht.

**CSV-Import:** Die [Vorlage](url:gefahrgut:un_vorlage) zeigt die Spalten (Trenner „;" oder „,", UTF-8 oder Windows-1252). Gültige Zeilen werden angelegt bzw. aktualisiert, fehlerhafte Zeilen werden mit **Zeilennummer und Grund** aufgelistet und übersprungen.

## Gefahrgutdaten am Artikel

Unter [Gefahrgutdaten](url:gefahrgut:artikel) (oder über die Schaltfläche in der Artikelmaske) wählen Sie einen Eintrag aus dem UN-Stamm als Vorlage; die Werte am Artikel sind danach maßgeblich und können angepasst werden. Zusätzlich:

* **Nettomenge je Artikeleinheit** (Liter oder kg) – Grundlage der Punkteberechnung,
* **Bruttomasse je Einheit** (für LQ-Summen; leer = Artikelgewicht) und **Art der Verpackung**,
* **technische Benennung** – Pflicht bei N.A.G.-Einträgen,
* **LQ** (begrenzte Menge; nur wenn die Nettomenge die LQ-Grenze je Innenverpackung nicht übersteigt) oder **EQ** (freigestellte Menge; nicht bei E0).

## Sicherheitsdatenblätter

[Sicherheitsdatenblätter](url:gefahrgut:sdb) werden als PDF hochgeladen und sofort **revisionssicher im DMS archiviert** (SHA-256). Zu jeder Version erfassen Sie Versionsnummer, Ausgabedatum, Sprache und optional „Gültig bis" oder ein eigenes Überprüfungsintervall (Standard 36 Monate, Einstellung `ERP_GEFAHRGUT_SDB_MONATE`). Erfasste Versionen sind **unveränderbar** – eine neue Fassung bekommt eine neue Versionsnummer. Maßgeblich ist je Artikel die jüngste Version (Deutsch bevorzugt).

Status: **aktuell**, **bald zu prüfen** (30 Tage vorher), **veraltet** oder **fehlt**. Warnungen erscheinen

* in der [Übersicht](url:gefahrgut:index) und der SDB-Liste,
* als Hinweis auf dem Lieferschein und bei der Lieferschein-Prüfung,
* im Paketversand bei der Sendungsanlage,
* täglich über den Zeitplan **„Gefahrgut: Sicherheitsdatenblätter prüfen"** ([Hintergrundaufträge](hilfe:jobs)): Eintrag im Protokoll und E-Mail an alle Benutzer mit dem Recht „Gefahrgutdaten pflegen" (über das Standard-Versandpostfach).

## Lieferschein prüfen und 1000-Punkte-Regel

Unter [Lieferscheine](url:gefahrgut:lieferscheine) erscheinen alle Lieferscheine mit Gefahrgutpositionen. Die Prüfung zeigt je Position den Eintrag nach 5.4.1.1.1 (z. B. `UN 1263 FARBE, 3, II, (D/E)`), Anzahl, Verpackung, Menge und Punkte sowie fehlende Pflichtangaben und SDB-Warnungen.

**Berechnung nach ADR 1.1.3.6:** Punkte = Σ Menge × Faktor der Beförderungskategorie.

| Kategorie | 0 | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| Faktor | unbegrenzt (keine Freistellung) | 50 | 3 | 1 | 0 |

Beispiel: 100 l Kategorie 2 (300 Punkte) + 300 l Kategorie 3 (300 Punkte) = **600 Punkte ≤ 1000 → Freistellung greift**. Mengen als **LQ oder EQ** zählen nicht mit; die LQ-Bruttomasse wird getrennt ausgewiesen (über 8 t: Hinweis auf LQ-Kennzeichnung des Fahrzeugs). Ist Kategorie 0 enthalten, ist keine Freistellung möglich. Auch bei Freistellung bleiben Beförderungspapier und ein 2-kg-Feuerlöscher erforderlich.

## Beförderungspapier

Sind alle Pflichtangaben vorhanden (UN-Nr., Benennung, Muster, Verpackungsgruppe, Tunnelcode, Absender aus dem Mandanten, Empfänger aus dem Lieferschein), erzeugt **Beförderungspapier erzeugen** ein PDF mit Nummer `GG-JJJJ-nnnnn`, Gesamtmenge je Beförderungskategorie und Punkteergebnis. Inhalt (JSON) und PDF erhalten je eine **SHA-256-Prüfsumme**, das PDF wird im DMS archiviert. Danach ist nur noch ein **Storno mit Grund** möglich; anschließend kann ein neues Papier erzeugt werden. Das PDF kann auch über den [Druck](hilfe:druck) (Druckquelle „Beförderungspapier") ausgegeben werden.

## Gefahrgutetiketten

Über die [Etiketten](hilfe:etiketten) (Datenkontext „Gefahrgut-Kennzeichnung (ADR)") stehen Standardvorlagen bereit: **Gefahrzettel/UN-Kennzeichnung 100 × 100 mm**, **LQ-Kennzeichen 100 × 100 mm** und **UN-Kennzeichnung 100 × 50 mm**. Die Schaltfläche „Etiketten" in der Gefahrgutliste und in der Lieferschein-Prüfung öffnet den Etikettendruck mit den passenden Artikeln. Die Rauten sind vereinfachte Darstellungen mit Klassennummer – amtliche Gefahrzettel (Symbole, Farben, Mindestgröße 100 × 100 mm) bitte vor dem Einsatz prüfen.

## Paketversand: Freigabe der Dienstleister

Unter [Dienstleister-Freigaben](url:gefahrgut:freigaben) legen Sie je Versanddienstleister fest, ob Gefahrgut (volle ADR-Vorschriften), begrenzte Mengen (LQ) und/oder freigestellte Mengen (EQ) erlaubt sind. Enthält ein Lieferschein Gefahrgut und fehlt die passende Freigabe, **sperrt** der Paketversand die Sendungsanlage (Einstellung `ERP_GEFAHRGUT_VERSAND_SPERRE=0`: nur Warnung). Veraltete SDB erzeugen eine Warnung. Jede Sperre/Warnung steht im [Protokoll](url:gefahrgut:protokoll).

## GoBD und Protokoll

SDB-Versionen, Beförderungspapiere (außer dem Storno-Übergang) und das Gefahrgutprotokoll sind durch **Datenbank-Trigger** gegen Änderung und Löschung geschützt; `erp_pruefen` kontrolliert ihr Vorhandensein.

## REST-API

Unter `/api/v1/gefahrgut/` stehen `un-nummern` (inkl. `import`), `artikel`, `sdb` (Upload, `status`, `datei`), `lieferscheine` (mit `pruefung`), `punkte` (freie Berechnung), `papiere` (Erzeugen, `stornieren`, `pdf`), `freigaben` und `protokoll` bereit – mit Seitenaufteilung, Filtern und denselben Rechten wie in der Oberfläche. Fachliche Fehler liefern **409** mit `{"fehler": ...}`.
