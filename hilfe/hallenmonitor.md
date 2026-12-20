---
titel: Produktions-Dashboards – Hallenmonitore je Produktionslinie
bereich: Produktion
modul: hallenmonitor
seiten: hallenmonitor:*
stichworte: Hallenmonitor, Produktions-Dashboard, Dashboard, Andon, Bildschirm, Kiosk, Produktionslinie, Linie, laufender Auftrag, nächster Auftrag, Soll, Ist, Fortschritt, Material, Fehlteile, Arbeitsanweisung, Prüfmittel, Prüfung, Wartung, Störung, Kennzahlen, Vorlage, Vorschau, Freigabe, Version, Datenstand, Aktualisierung
reihenfolge: 40
---
Ein **Hallenmonitor** zeigt auf einem Bildschirm in der Fertigung, was an einer Produktionslinie gerade passiert: laufende und nächste Aufträge mit Soll/Ist und Fortschritt, Materialhinweise, Kennzahlen, Arbeitsanweisungen, fällige Prüfungen und Wartungen. Die Daten kommen aus dem ERP, zum Beispiel aus den Rückmeldungen am Terminal. Eine Maschinenanbindung ist nicht nötig.

## Einrichten in vier Schritten

1. **Produktionslinie anlegen:** **Produktions-Dashboards → Linien → Neu**. Wählen Sie die Arbeitsplätze der Linie. Optional tragen Sie einen **Prüfmittel-Standort** ein, z. B. „Halle 1“. Dann erscheinen Prüfmittel, deren Standort diesen Text enthält.
2. **Monitor anlegen:** Schaltfläche **+ Monitor** auf der Übersicht, dann Code, Bezeichnung und Linie angeben, optional eine Vorlage wählen. Der Code ist Teil der Adresse, z. B. `/hallenmonitor/anzeige/linie-1/`.
3. **Konfigurieren:** Auf der Seite **Konfiguration** legen Sie Folgendes fest:
   - **Anzeigen (Widgets):** ein-/ausschalten, Position (Reihenfolge) und Breite im Raster.
   - **Einstellungen je Anzeige:** Anzahl Zeilen, Schwellenwerte (z. B. Ausschussanteil, Termintreue), Auswahl der Kennzahlen.
   - **Layout und Filter:** Spalten, Vorschauzeitraum in Tagen, Arbeitsplätze (leer = alle der Linie).
   - **Aktualisierungsintervall** in Sekunden (15 bis 3600).

   **Entwurf speichern** ändert den Hallenmonitor noch nicht.
4. **Vorschau ansehen und freigeben:** **Vorschau** zeigt den Entwurf mit Live-Daten. Mit dem Recht *Freigeben* klicken Sie danach auf der Konfigurationsseite auf **Entwurf freigeben**. Der Hallenmonitor übernimmt die neue Version bei der nächsten Aktualisierung.

## Versionen und Rückkehr

Jede Freigabe wird als Version gespeichert (wer, wann, Kommentar) und kann nicht mehr geändert werden.

- **Entwurf verwerfen:** Der Entwurf wird auf die zuletzt freigegebene Version zurückgesetzt.
- **Wiederherstellen** bei einer älteren Version: Diese Fassung wird als neue Version wieder freigegeben. Die Historie bleibt vollständig.

## Vorlagen

**Als Vorlage speichern** übernimmt den aktuellen Entwurf als Vorlage, entweder nur für diese Linie (mit Arbeitsplatzfilter) oder für alle Linien. Neue Monitore lassen sich aus einer Vorlage anlegen. Vorlagen einer anderen Linie werden abgelehnt.

## Der Hallenmonitor

- Die Seite läuft im Vollbild (Taste F11 im Browser) und aktualisiert sich selbst.
- Oben rechts stehen die Uhr, **Abgefragt** (letzte erfolgreiche Abfrage) und der **Datenstand**, also der Zeitpunkt des jüngsten angezeigten Datensatzes.
- **Aktualisierung fehlgeschlagen:** Ist der Server nicht erreichbar oder die Anmeldung abgelaufen, erscheint eine rote Meldung mit Uhrzeit. Die Anzeige bleibt auf dem letzten Stand und wird abgeblendet. Bei abgelaufener Anmeldung melden Sie sich am Bildschirm neu an.
- Kann eine einzelne Anzeige nicht geladen werden, zeigt nur diese Karte einen Fehler. Die anderen bleiben aktuell.
- **Fehlende Daten** zeigt der Monitor als „–“ oder als Hinweis, nie als 0. Beispiel: ein Arbeitsgang ohne Rückmeldung, oder „zu wenig Daten“ bei Kennzahlen.

## Was die Anzeigen zeigen

| Anzeige | Inhalt |
|---|---|
| **Laufende Aufträge** | laufende und unterbrochene Arbeitsgänge je Arbeitsplatz: Soll, Ist (Gutmenge), Ausschuss, Fortschritt, Termin; Warnung über dem Ausschuss-Schwellenwert |
| **Nächste Aufträge** | offene Arbeitsgänge im Vorschauzeitraum in der Reihenfolge der Planung |
| **Materialhinweise** | Material, das für laufende und nächste Aufträge fehlt oder knapp ist (freier Lagerbestand gegen offenen Bedarf) |
| **Kennzahlen** | Auftragsfortschritt, Ausschussquote, Termintreue usw. je Arbeitsplatz, gerechnet wie auf der Seite **Kennzahlen**; werden höchstens alle paar Minuten neu berechnet, die Uhrzeit steht darunter |
| **Arbeitsanweisungen** | gültige Hinweise für die Linie, ihre Arbeitsplätze und die laufenden Erzeugnisse (**Produktions-Dashboards → Arbeitsanweisungen**) |
| **Fällige Prüfungen** | Prüfmittel am Standort der Linie, die überfällig, gesperrt oder bald fällig sind |
| **Wartung und Störungen** | offene Störmeldungen, fällige Wartungsaufträge und geplante Ausfallzeiten der Arbeitsplätze |

## Datenschutz

Der Hallenmonitor zeigt **keine personenbezogenen Daten**: keine Mitarbeiternamen, keine Melder oder Verantwortlichen und keinen Leistungsgrad. Ausgewertet werden nur Aufträge, Arbeitsplätze und Material.

## Rechte

| Recht *Produktions-Dashboards* | erlaubt |
|---|---|
| **Lesen** | Übersicht und Hallenmonitore ansehen |
| **Anlegen** | Linien, Monitore, Vorlagen und Arbeitsanweisungen anlegen |
| **Ändern** | Konfiguration bearbeiten, Vorschau, Entwurf verwerfen |
| **Freigeben** | Entwurf freigeben, ältere Version wiederherstellen |
| **Löschen** | Linien, Monitore, Vorlagen und Arbeitsanweisungen löschen |

Jede Anzeige braucht zusätzlich das Leserecht ihres Fachmoduls, z. B. *Instandhaltung* für „Wartung und Störungen“. Fehlt es, wird die Anzeige ausgeblendet und unten steht ein Hinweis.

Für Bildschirme in der Halle gibt es das Profil **Hallenmonitor**. Es darf nur lesen, und zwar nur die Module, die der Monitor braucht. Legen Sie dafür einen eigenen Benutzer an, z. B. „monitor-linie1“.
