---
titel: Etiketten-Designer & Etikettendruck
bereich: Einkauf & Logistik
modul: etiketten
seiten: etiketten:*
stichworte: Etikett, Etiketten, Etikettendruck, Etikettendesigner, Designer, Vorlage, Etikettenvorlage, Format, Etikettenformat, Rolle, Bogen, A4-Bogen, 3 × 7, 100 × 50, 62 × 29, Barcode, Strichcode, Code-128, EAN-13, Code-39, DataMatrix, QR-Code, Artikeletikett, Lagerplatzetikett, Chargenetikett, Seriennummer, Wareneingangsetikett, Packstück, Versandetikett, Zebra, ZPL, Startposition, Logo, Variable, Version, Protokoll, GoBD
reihenfolge: 93
---
Mit dem Modul **Etiketten** gestalten Sie Etiketten im Browser und drucken sie für Artikel, Lagerplätze, Chargen und Seriennummern, Wareneingänge und Packstücke – als PDF über das Druckmodul, als PDF-Download oder als **ZPL** für Zebra-Etikettendrucker.

## Etiketten drucken

Die Schaltfläche <i class="bi bi-tag"></i> **Etikett** finden Sie direkt an den Datensätzen:

| Wo | Schaltfläche | Ergebnis |
|---|---|---|
| Stammdaten → Artikel (Bearbeiten) und Lager → Artikelbestand | **Artikeletikett** | ein Etikett je Artikel |
| Lager → Lagerorte (Bearbeiten) | **Lagerplatz-Etiketten** | ein Etikett je aktivem Lagerplatz des Lagerorts |
| Lager → Chargen (Bearbeiten und Detailansicht) | **Etikett** | Chargen- bzw. Seriennummernetikett |
| Wareneingang → Detail | **Etiketten** | ein Etikett je Wareneingangsposition |
| Vertrieb → Lieferschein | **Packstück-Etiketten** | ein Etikett je Packstück (1/n, 2/n …) |

Im Druckdialog wählen Sie

* die **Vorlage** (nur Vorlagen des passenden Datenkontexts),
* die **Anzahl je Datensatz** (z. B. 10 Artikeletiketten),
* bei A4-Bögen die **Startposition** – so verwenden Sie angebrochene Bögen weiter (1 = links oben, zeilenweise; Position 4 ist auf einem 3 × 7-Bogen das erste Etikett der zweiten Zeile),
* die **Ausgabe** PDF oder ZPL und das **Ziel**: Datei herunterladen oder einen Drucker aus dem Druckmodul.

Rechts sehen Sie eine Vorschau des ersten Etiketts mit den echten Daten. Fehler (z. B. eine EAN mit falscher Prüfziffer) werden dort angezeigt; gedruckt wird erst, wenn alle Barcodes gültig sind. Höchstens 1 000 Etiketten je Druck (einstellbar, `ERP_ETIKETTEN_MAX`).

**Zebra-/Raw-Drucker** (im Druckmodul als „Raw“ eingerichtet) erhalten automatisch ZPL. Normale Drucker erhalten PDF. Ohne Druckserver laden Sie die Datei herunter und drucken lokal.

## Formate

Unter **Etiketten → Formate** stehen die Etikettengrößen:

* **Etikett 100 × 50 mm (Rolle)** – Thermodrucker, Artikel/Packstück,
* **Etikett 62 × 29 mm (Rolle)** – kleine Rolle, Lagerplatz/Seriennummer,
* **A4-Bogen 3 × 7 (70 × 42,3 mm)** – Laserdrucker, 21 Etiketten je Bogen.

Diese Standardformate sind schreibgeschützt und nicht löschbar, lassen sich aber **kopieren** und anpassen. Ein Format hat Breite und Höhe in mm und ist eine **Rolle** (ein Etikett je Seite) oder ein **Bogen** (Seitengröße, Spalten × Zeilen, Abstände zwischen den Etiketten, Rand oben/links). Das Programm prüft, ob das Raster auf die Seite passt.

## Vorlagen und Designer

Eine **Vorlage** legt fest, was auf dem Etikett steht. Sie gehört zu einem **Datenkontext** (Artikel, Lagerplatz, Charge/Seriennummer, Wareneingang, Packstück oder frei) und einem Format. Mitgeliefert werden sieben Standardvorlagen; auch sie sind schreibgeschützt – über **Kopieren** erhalten Sie eine eigene, bearbeitbare Fassung.

Im **Designer** (Vorlage → Designer) fügen Sie Elemente hinzu:

* **Text** – frei, mit Variablen in geschweiften Klammern, z. B. `Art.-Nr. {artikelnummer}`; Schriftgröße in pt, fett, Ausrichtung, Drehung. Zu lange Texte werden automatisch bis auf die halbe Größe verkleinert.
* **Variable** – fügt `{…}` in den gewählten Text bzw. Barcode ein oder legt ein neues Textfeld an.
* **Barcode** – Code-128, EAN-13, Code-39, DataMatrix oder QR-Code; der Inhalt darf Variablen enthalten (z. B. `{artikelnummer};{charge};{mhd}`).
* **Linie** und **Rahmen** – Strichstärke in mm, Rahmen mit Eckenradius.
* **Logo/Bild** – PNG, JPEG, GIF oder SVG bis 256 KB; das Bild wird in der Vorlage gespeichert.

Elemente verschieben Sie mit Maus oder Finger (Drag & Drop), die Größe ändern Sie am runden Griff rechts unten; die Pfeiltasten verschieben um 0,5 mm (mit Umschalt 5 mm), **Entf** löscht. Rechts im Bereich **Eigenschaften** stellen Sie Position und Größe millimetergenau ein. Die Vorschau im Designer kommt vom selben Renderer wie der Druck – was Sie sehen, wird gedruckt. Der Designer arbeitet ohne Internetverbindung (keine externen Bibliotheken).

### Variablen

| Kontext | Variablen |
|---|---|
| alle | `{firma}`, `{datum}`, `{uhrzeit}` |
| Artikel | `{artikelnummer}`, `{bezeichnung}`, `{beschreibung}`, `{ean}`, `{einheit}`, `{gewicht_kg}`, `{menge}` |
| Lagerplatz | `{lagerplatz}`, `{lagerplatz_bezeichnung}`, `{lagerort}`, `{lagerort_bezeichnung}` |
| Charge/Seriennummer | Artikel-Variablen und `{charge}`, `{seriennummer}`, `{mhd}`, `{herstelldatum}`, `{lieferant}`, `{lieferantencharge}` |
| Wareneingang | wie Charge und `{menge}`, `{einheit}`, `{lagerplatz}`, `{we_nummer}`, `{we_datum}`, `{lieferschein_nr}` |
| Packstück | `{packstueck_nr}`, `{packstueck_anzahl}`, `{empfaenger_name}`, `{empfaenger_strasse}`, `{empfaenger_plz}`, `{empfaenger_ort}`, `{empfaenger_land}`, `{lieferschein}`, `{auftragsnummer}`, `{lieferdatum}`, `{gewicht_kg}` |

Unbekannte Variablen werden leer gedruckt; Vorschau und Druckdialog weisen darauf hin. `{menge}` lässt sich im Druckdialog vorgeben (Artikel, Charge).

### Barcode-Regeln

* **EAN-13**: 12 Ziffern (die Prüfziffer wird ergänzt) oder 13 Ziffern mit **richtiger** Prüfziffer – eine falsche Prüfziffer wird abgelehnt, nicht stillschweigend korrigiert.
* **Code-39**: Großbuchstaben, Ziffern, Leerzeichen und `- . $ / + %` (Kleinbuchstaben werden groß geschrieben).
* **Code-128** und **DataMatrix**: druckbare ASCII-Zeichen; Umlaute werden umgeschrieben (Ä → AE, ß → ss).
* **QR-Code**: beliebiger Text (UTF-8).

## Versionen (GoBD)

Jedes Speichern im Designer, das den Inhalt oder das Format ändert, legt eine **neue Version** an (Version, Schema-Version, Inhalt als JSON, SHA-256, Kommentar, Benutzer, Zeitpunkt). Versionen sind in der Datenbank gegen Ändern und Löschen gesperrt. In der Versionshistorie der Vorlage sehen Sie jede Version als Vorschau und können sie **wiederherstellen** – das erzeugt wiederum eine neue Version. Vorlagen werden nicht gelöscht, sondern deaktiviert.

## Etikettenprotokoll

Jeder Druck und jeder Download wird unter **Etiketten → Protokoll** festgehalten: Zeitpunkt, Benutzer, Vorlage und Version, Datenkontext und Datensätze, Anzahl, Startposition, Ausgabe (PDF/ZPL), Druckauftrag und Prüfsumme der erzeugten Datei. Das Protokoll ist eine reine Anfügetabelle.

## Rechte

| Recht | erlaubt |
|---|---|
| Etiketten drucken – lesen | Vorlagen, Formate, Vorschau und Protokoll ansehen |
| Etiketten drucken – anlegen | Etiketten erzeugen (Download); an Drucker senden zusätzlich mit Recht „Drucken – anlegen“ |
| Etikettenvorlagen – anlegen/ändern/löschen | Formate und Vorlagen pflegen, Designer, Kopieren, Wiederherstellen |

Für datenbezogene Etiketten ist außerdem das Leserecht auf die Quelle nötig (Stammdaten bzw. Lager, Wareneingang, Vertrieb). Alle Fachprofile mit Druckrecht dürfen Etiketten drucken; Vorlagen pflegen standardmäßig nur Administratoren – das Recht „Etikettenvorlagen“ kann in der Rollenverwaltung vergeben werden.

## Grenzen

* Keine Bedingungslogik („wenn MHD leer, dann …“) und kein Serienlayout über mehrere Datenquellen in einer Vorlage.
* ZPL gibt Text, Barcodes, QR-/DataMatrix-Codes, Linien und Rahmen aus; **Bilder/Logos** sind nur im PDF enthalten. Gedrehte Elemente werden im ZPL mit der Feldorientierung des Druckers gedreht und können leicht versetzt erscheinen.
* Die Schriftart ist DejaVu Sans (PDF) bzw. die Druckerschrift 0 (ZPL).
