---
titel: Hintergrundaufträge und Zeitpläne
bereich: Verwaltung
modul:
seiten: jobs:*
stichworte: Job, Auftrag, Hintergrund, Worker, Zeitplan, Export, asynchron, Warteschlange, Timer
reihenfolge: 95
---
Langlaufende Arbeiten erledigt das ERP im Hintergrund. Sie können währenddessen weiterarbeiten. Dazu gehören große Berichtsexporte, der Belegempfang per E-Mail und die Texterkennung im DMS.

## Meine Aufträge
Unter [Meine Aufträge](url:jobs:meine) im Seitenmenü sehen Sie alle Aufträge, die Sie gestartet haben, mit Status und Fortschritt. Die Detailseite aktualisiert sich selbst. Ist ein Auftrag erledigt, laden Sie dort die Ergebnisdatei herunter.

- **Wartend**: Der Auftrag steht in der Warteschlange und wird gleich bearbeitet.
- **Läuft**: Der Auftrag wird gerade bearbeitet. Mit **Abbrechen** fordern Sie einen Abbruch an.
- **Erledigt** oder **Fehlgeschlagen**: Bei einem Fehler steht der Grund auf der Detailseite. Mit **Erneut ausführen** starten Sie eine Kopie, der alte Eintrag bleibt erhalten.

Erledigte Aufträge werden nach 30 Tagen gelöscht, fehlgeschlagene nach 90 Tagen. Die Ergebnisdateien werden dabei mitgelöscht.

## Berichte im Hintergrund exportieren
Im Bericht finden Sie neben Excel, CSV und PDF die Schaltfläche **Im Hintergrund**. Damit wird die Datei als Auftrag erstellt. Braucht ein Bericht erfahrungsgemäß länger als zwei Sekunden, läuft jeder Export automatisch im Hintergrund. Die Seite weist Sie dann darauf hin. Die Datei können nur Sie selbst herunterladen.

## Übersicht und Zeitpläne (Administration)
- Die [Übersicht aller Aufträge](url:jobs:liste) braucht das Leserecht im Modul „Hintergrundaufträge“. Sie zeigt außerdem, ob ein Worker-Dienst läuft. Ohne Worker bleiben Aufträge im Status „Wartend“.
- Unter [Zeitpläne](url:jobs:zeitplaene) (Recht „Freigeben“) legen Sie fest, welche Abläufe in welchem Abstand automatisch starten. **Jetzt ausführen** reiht einen Lauf sofort ein.
- Die Zeitpläne für Belegempfang, Versandwiederholung und DMS-Eingang sind anfangs **inaktiv**, weil diese Abläufe bisher über Systemdienste (Timer) laufen. Aktivieren Sie einen Zeitplan erst, wenn der zugehörige Timer abgeschaltet ist. Laufen beide doch einmal gleichzeitig, verhindert eine Sperre, dass doppelt gearbeitet wird.

## Rechte
| Recht im Modul „Hintergrundaufträge“ | erlaubt |
|---|---|
| ohne Recht | eigene Aufträge sehen, abbrechen, erneut ausführen und herunterladen |
| Lesen | alle Aufträge und Worker sehen |
| Ändern | fremde Aufträge abbrechen bzw. erneut ausführen |
| Freigeben | Ergebnisdateien fremder Aufträge herunterladen, Zeitpläne pflegen |
