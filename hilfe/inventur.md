---
titel: Inventur (Stichtag, permanent, Zählung mit Scanner)
bereich: Einkauf & Logistik
modul: lager
seiten: lager:inventur*
stichworte: Inventur, Stichtagsinventur, permanente Inventur, Zählauftrag, Zählliste, Zone, Blindzählung, Zweitzählung, Nachzählung, Toleranz, Buchungssperre, Fortschreibung, Freigabe, Inventurdifferenz, Bewertung, Bestandspreis, Inventurprotokoll, Zähletikett, Barcode, Scanner, Charge, Seriennummer, GoBD
reihenfolge: 41
---
Unter **Lager → [Inventur](url:lager:inventur_liste)** zählen Sie Bestände als **Stichtagsinventur** (ganzer Lagerort zum Stichtag) oder als **permanente Inventur** (laufend, z. B. je Zone oder Artikelbereich). Gezählt wird in **Zählaufträgen** je Zone – am PC oder mobil mit Barcode-Scanner. Differenzen werden erst nach der **Freigabe** gebucht, zum Bestandspreis bewertet und im unveränderbaren **Inventurprotokoll** festgehalten.

## Ablauf

| Schritt | Status danach | Wer (Recht im Modul „Lager") | Was passiert |
|---|---|---|---|
| Inventur anlegen | In Zählung | Anlegen | Zählliste aus den Buchbeständen, Zählaufträge je Zone |
| Zählen / Nachtragen | In Zählung | Ändern | Erst- und ggf. Zweitzählung je Position, gefundene Ware nachtragen |
| Zählauftrag abschließen | In Zählung | Ändern | nur wenn alle Positionen des Auftrags gezählt sind |
| Zählung abschließen | Zur Freigabe | Ändern | alle Positionen gezählt, keine Zweitzählung offen |
| Zurückweisen | In Zählung | Freigeben | z. B. für Nachzählungen; mit Begründung |
| Freigeben | Freigegeben und gebucht | Freigeben | Bewertung und Buchung der Differenzen ins Lagerjournal |
| Stornieren | Storniert | Löschen | nur solange nichts gebucht ist; Inventuren werden nie gelöscht |

**Zählen und Freigeben sind getrennte Rechte.** Im Standardprofil *Lagerist* sind beide enthalten; wenn Zähler nicht freigeben sollen, entziehen Sie der Rolle das Recht „Freigeben" im Modul Lager (Verwaltung → Rechte).

## Inventur anlegen

**Neue Inventur** und dann:

- **Lagerort** und **Stichtag**, optional eine **Zone** (nur Lagerplätze dieser Zone) und einen **Artikelbereich** („Artikelnummer beginnt mit") – typisch für die permanente Inventur.
- **Inventurart:** Stichtag oder permanent. Bei der Stichtagsinventur wird mit dem Stichtag gebucht, bei der permanenten Inventur mit dem Freigabedatum.
- **Zählaufträge je Zone:** Für jede Zone der Lagerplätze entsteht ein eigener Zählauftrag, den Sie einer Zählperson zuweisen können. Die Zonen pflegen Sie am Lagerplatz (Admin → Lagerort → Lagerplätze, Feld „Zone").
- **Bestandsbuchungen während der Zählung** (siehe unten): Fortschreibung oder Buchungssperre.
- **Blindzählung**, **Zweitzählung**, **Toleranz** und „Zweitzählung durch andere Person".

Für denselben Lagerort darf keine zweite laufende Inventur mit überlappendem Umfang (Zone/Artikelbereich) existieren.

## Zählen – am PC oder mobil mit Scanner

Die Seite **Zählen** ist für Smartphone, Tablet und Handscanner gebaut (große Schaltflächen, eine Position pro Karte):

1. Zählauftrag wählen (oder „alle").
2. Im Feld **Scannen** den Barcode lesen – das Feld steht nach jeder Buchung wieder im Fokus. Erkannt werden das **Zähletikett** (`INVP-…`), der **Lagerplatz**, die **Artikelnummer bzw. EAN**, die **Charge** und die **Seriennummer**.
3. Menge eingeben und **Speichern**. Ein Seriennummern-Scan zählt direkt 1 Stück.

Handscanner arbeiten als Tastatur („Keyboard-Wedge") und schicken nach dem Code ein Enter. Eine Kamera-Erkennung im Browser gibt es nicht.

**Chargen und Seriennummern** werden je Position gezählt (jede Charge/Seriennummer ist eine eigene Zeile). Finden Sie Ware, die nicht in der Liste steht, tragen Sie sie mit **Nachtrag** ein (Artikel, Lagerplatz, Charge, Menge) – der Buchbestand dafür ist 0.

**Zähletiketten:** Auf der Inventurseite drucken Sie über **Zähletiketten** (gesamt oder je Zählauftrag) Etiketten je Position (Datenkontext „Zähletikett (Inventur)", Standardvorlage mit Barcode `INVP-…`, Lagerplatz, Artikel, Charge). Die Vorlage passen Sie im [Etiketten-Designer](hilfe:etiketten) an.

## Blind- und Zweitzählung

- **Blindzählung** (Standard: an): Zähler sehen den Buchbestand nicht. Buchbestand, Abweichung, Bewertung und der CSV-Export sind während der Zählung nur für Personen mit dem Recht *Freigeben* sichtbar.
- **Zweitzählung** (Standard: an): Weicht die Erstzählung vom Buchbestand um mehr als die **Toleranz** ab (Standard 0 % = jede Abweichung), wird die Position automatisch zur Zweitzählung markiert. Die Zweitzählung gilt als Ergebnis. Optional muss sie eine andere Person erfassen.

## Buchungssperre oder Fortschreibung

Je Inventur wählen Sie, wie mit Bewegungen während der Zählung umgegangen wird:

- **Fortschreibung** (Standard): Lagerbuchungen laufen normal weiter. Beim Zählen wird der damalige Buchbestand gemerkt; gebucht wird *Zählung − Buchbestand bei Zählung*. Bewegungen nach der Zählung bleiben dadurch korrekt erhalten.
- **Buchungssperre:** Für Artikel im Umfang der Inventur (Lagerort, Zone, Artikelbereich) sind Zu-, Ab- und Umbuchungen bis zur Freigabe oder zum Storno gesperrt. Gebucht wird gegen den aktuellen Bestand.

## Freigabe, Bewertung und Protokoll

- **Bewertung:** Die Seite **Bewertung** zeigt je Position Buchbestand, Zählung, Differenz, **Bestandspreis** (gleitender Durchschnittspreis, ersatzweise Einkaufspreis) sowie Inventurwert und Differenzwert – auch als CSV.
- **Freigabe:** bucht jede Differenz als *Inventurkorrektur* ins Lagerjournal (Quelle „Inventur", Belegnummer = Inventurnummer) und friert den Bestandspreis ein. Danach sind Inventur und Positionen **festgeschrieben** – auch die Datenbank verhindert jede Änderung.
- **Inventurprotokoll:** Jede Zählung, Zweitzählungsauslösung, jeder Nachtrag, Abschluss, jede Zurückweisung, Buchung und Freigabe steht mit Benutzer und Zeitpunkt im unveränderbaren Protokoll (Seite **Protokoll**, CSV-Export für Prüfer).

> Korrekturen nach der Freigabe erfolgen nur über eine neue Inventur oder eine Lagerbuchung (Gegenbuchung) – nie durch Ändern der Inventur.

## Schnittstelle

Über die REST-API (`/api/v1/inventuren/`, `/api/v1/inventurpositionen/`, `/api/v1/inventurprotokoll/`) können MDE-Geräte oder andere Systeme Inventuren anlegen, zählen, abschließen und freigeben – mit denselben Rechten und Regeln wie in der Oberfläche.
