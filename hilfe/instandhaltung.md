---
titel: Instandhaltung und Wartungsplanung
bereich: Produktion
modul: instandhaltung
seiten: instandhaltung:*
stichworte: Instandhaltung, Wartung, Wartungsplan, Wartungsauftrag, Störung, Störmeldung, Stillstand, Maschine, Anlage, Arbeitsplatz, Werkzeug, Vorrichtung, Zähler, Betriebsstunden, Zählerstand, Intervall, Fälligkeit, Vorlauf, Checkliste, Ersatzteil, Ersatzteilentnahme, Rückgabe, Ausfallzeit, Kapazität, Kapazitätsplanung, Wartungsnachweis, Nachweis, Prüfsumme, SHA-256, GoBD, Protokoll, mobil, Werker, Terminal
reihenfolge: 78
---
Unter **Instandhaltung** planen Sie wiederkehrende Wartungen Ihrer Maschinen (Arbeitsplätze), Anlagen sowie Werkzeuge und Vorrichtungen, nehmen **Störmeldungen** aus der Fertigung entgegen und arbeiten beides als **Wartungsaufträge** ab. Eingeplante Wartungen wirken als **Ausfallzeit** in der [Kapazitätsplanung](hilfe:kapazitaet), Ersatzteile werden direkt aus dem **Lager** entnommen, und jeder erledigte Auftrag erhält einen **unveränderbaren Wartungsnachweis**.

## Wer darf was?

| Recht im Modul „Instandhaltung" | Erlaubt | Standardprofile |
|---|---|---|
| Lesen | Übersicht, Aufträge, Pläne, Zähler, Protokoll ansehen; Nachweis herunterladen | alle unten genannten, Lagerist, Nur Lesen |
| Anlegen (= **Melden**) | Störung melden, Zählerstand erfassen | Terminal, Produktion, Instandhaltung, Fertigungsleitung |
| Ändern (= **Planen**) | Pläne, Zähler und Aufträge anlegen/ändern, einplanen, beginnen, Ersatzteile buchen, Störmeldung übernehmen oder ablehnen, Fälligkeiten prüfen | Instandhaltung, Fertigungsleitung |
| Freigeben (= **Erledigen**) | Auftrag erledigen und damit den Nachweis festschreiben | Instandhaltung, Fertigungsleitung, Leitung |
| Löschen (= **Stornieren**) | offenen Auftrag stornieren | Instandhaltung, Fertigungsleitung |

Melden und Planen sind bewusst getrennt: Werker am Terminal können Störungen melden, aber keine Aufträge anlegen, einplanen oder erledigen.

## Störung melden (mobil)

Die Seite [Störung melden](url:instandhaltung:melden) ist für Smartphone und Terminal gebaut (große Schaltflächen): Maschine, Anlage oder Werkzeug/Vorrichtung wählen, beschreiben, was passiert ist, und bei Bedarf **„Maschine steht"** ankreuzen – dann erhält die Meldung automatisch die Priorität **Stillstand**. Auf derselben Seite erfassen Sie Zählerstände (z. B. Betriebsstunden).

Die Instandhaltung sieht neue Meldungen in der [Übersicht](url:instandhaltung:index) und unter [Störmeldungen](url:instandhaltung:stoermeldungen) und kann sie

* **übernehmen** – es entsteht ein Störungsauftrag; steht die Maschine, wird sofort eine ganztägige Ausfallzeit für heute eingeplant, oder
* **ablehnen** – mit Begründung (z. B. Bedienfehler, doppelt gemeldet).

## Wartungspläne

Ein [Wartungsplan](url:instandhaltung:plaene) gehört zu einem Arbeitsplatz, einer Anlage und/oder einem Werkzeug bzw. einer Vorrichtung. **Nur mit Arbeitsplatz** wirkt die Wartung in der Kapazitätsplanung. Wartungspläne und Zähler (z. B. Standzeit in Hüben) für Werkzeuge legen Sie hier an; die [Werkzeugverwaltung](hilfe:werkzeuge) zeigt die nächste Fälligkeit nur an.

* **Zeitbasiert:** Intervall in Tagen, Wochen oder Monaten. Die erste Fälligkeit ist „Erste Fälligkeit ab", danach jeweils letzte Ausführung + Intervall (Monatsende wird gekappt, z. B. 31.01. + 1 Monat = 28.02.).
* **Zählerbasiert:** Zähler und Zählerintervall, z. B. alle 500 Betriebsstunden ab dem Stand der letzten Ausführung (ohne erfasste Ausführung ab Zählerstand 0).
* **Beides:** Es gilt, **was zuerst eintritt**.
* **Vorlauf:** Ein Auftrag entsteht schon so viele Tage bzw. Zählereinheiten vor der Fälligkeit.
* **Checkliste** (eine Tätigkeit je Zeile) und **Ersatzteile** werden in jeden Auftrag übernommen.
* **Automatisch einplanen:** Der Auftrag wird beim Erzeugen gleich als Ausfallzeit (Dauer in Tagen, Stillstand je Tag in Stunden; leer = ganztägig) eingeplant.

Mit **Auftrag jetzt erzeugen** erzeugen Sie einen Auftrag unabhängig von der Fälligkeit. Je Plan gibt es höchstens einen offenen Auftrag.

## Fälligkeiten prüfen (automatisch)

Der Zeitplan **„Instandhaltung: Wartungsfälligkeiten"** läuft täglich über die [Hintergrundaufträge](hilfe:jobs) und legt für alle fälligen, aktiven Pläne einen Auftrag an. In der Übersicht können Planer die Prüfung mit **Fälligkeiten jetzt prüfen** auch sofort starten. Das Ergebnis steht im [Protokoll](url:instandhaltung:protokoll).

## Wartungsaufträge abarbeiten

| Schritt | Status danach | Was passiert |
|---|---|---|
| Anlegen / aus Plan / aus Störmeldung | Offen | Nummer `WA-JJJJ-nnnnn` |
| Einplanen | Geplant | Zeitraum und Stillstand je Tag; mit Arbeitsplatz entsteht bzw. ändert sich **eine** Ausfallzeit |
| Beginnen | In Arbeit | Beginnzeit wird festgehalten |
| Ersatzteil entnehmen / zurückgeben | unverändert | Lagerabgang bzw. -zugang zum Durchschnittspreis, Beleg = Auftragsnummer |
| Erledigen | Erledigt | Wartungsnachweis mit SHA-256-Prüfsumme; Plan wird fortgeschrieben |
| Stornieren | Storniert | nur Offen/Geplant; Ausfallzeit wird entfernt |

* **Ersatzteile:** Zurückgegeben werden kann höchstens die entnommene Menge. Vor einem Storno müssen alle Teile zurückgebucht sein. Chargenpflichtige Artikel brauchen die Chargennummer.
* **Kapazität:** Wird früher erledigt als geplant, wird die Ausfallzeit auf den Erledigungstag gekürzt (bzw. entfernt, wenn noch nicht begonnen).
* **Zähler:** Beim Erledigen eines zählerbasierten Plans können Sie den aktuellen Zählerstand eintragen; er wird als Ablesung gespeichert und ist Ausgangspunkt für das nächste Intervall.

## Wartungsnachweis und GoBD

Beim Erledigen erzeugt PYRON einen Klartext-Nachweis (Objekt, Plan, Datum, Ausführender, Arbeitszeit, Zählerstand, abgehakte Checkliste, Ersatzteile, Befund) und speichert dazu die **SHA-256-Prüfsumme**. Die Datenbank verhindert danach jede Änderung oder Löschung des Auftrags; ebenso sind **Zählerablesungen, Ersatzteilbuchungen und das Protokoll** unveränderbar. Ein Zählerstand kann nicht kleiner werden; Fehlbuchungen von Ersatzteilen korrigieren Sie über eine Rückgabe.

Den Nachweis laden Sie in der Auftragsansicht als Textdatei herunter; „Prüfsumme gültig" zeigt, dass der Text unverändert ist. Der Befehl `erp_pruefen` kontrolliert, dass die Schutz-Trigger vorhanden sind.

## REST-API

Unter `/api/v1/instandhaltung/` stehen Zähler, Zählerstände, Pläne, Störmeldungen, Aufträge (mit Aktionen `einplanen`, `beginnen`, `ersatzteil`, `erledigen`, `stornieren`, `nachweis`) und das Protokoll bereit – mit denselben Rechten wie in der Oberfläche. Fachliche Fehler (z. B. Auftrag bereits erledigt) liefern **409** mit `{"fehler": …}`.
