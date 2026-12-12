---
titel: Umsatzsteuer-Voranmeldung, Zusammenfassende Meldung und OSS
bereich: Finanzen
modul: ustva
seiten: ustva:*
stichworte: Umsatzsteuer, Umsatzsteuer-Voranmeldung, UStVA, Voranmeldung, Vorsteuer, Zahllast, Überschuss, Kennzahl, Kz 81, Kz 86, Kz 41, Kz 66, Kz 83, ELSTER, ERiC, XML, CSV, Zusammenfassende Meldung, ZM, BZSt, BZStOnline, innergemeinschaftliche Lieferung, sonstige Leistung, Dreiecksgeschäft, USt-IdNr., OSS, One-Stop-Shop, Fernverkauf, Mitgliedstaat, Steuerberater, Freigabe, Abgabe, Festschreibung, Korrektur, berichtigte Anmeldung, Dauerfristverlängerung, Frist, Steuernummer, Testmerker
reihenfolge: 77
---
Unter **Umsatzsteuer-Meldungen** erstellen Sie die **Umsatzsteuer-Voranmeldung (UStVA)**, die **Zusammenfassende Meldung (ZM)** und – falls Sie am Verfahren teilnehmen – die **OSS-Meldung**. Alle Werte stammen aus den Buchungen der Finanzbuchhaltung: Maßgeblich sind der **Steuerschlüssel** der Buchungszeile und das **Belegdatum** im Meldezeitraum.

> **Wichtig:** PYRON übermittelt **nichts** an das Finanzamt oder das Bundeszentralamt für Steuern. Sie erhalten Dateien (ELSTER-XML, CSV), die Ihr Steuerberater mit seiner Software übermittelt bzw. die Sie im Portal (ELSTER, BZStOnline) hochladen. Stimmen Sie das Dateiformat vor der ersten echten Meldung mit Ihrem Steuerberater ab; bis dahin bleibt der **Testmerker** eingeschaltet.

## Wer darf was?

| Recht im Modul „Umsatzsteuer-Meldungen" | Erlaubt | Standardprofile |
|---|---|---|
| Lesen | Meldungen, Fristen, Protokoll ansehen; Dateien herunterladen | Buchhaltung, Leitung |
| Anlegen | Meldung erzeugen, neu berechnen, Korrektur anlegen | Buchhaltung |
| Freigeben | Freigabe des Steuerberaters erfassen oder zurücknehmen, Meldung abgeben | Buchhaltung, Leitung |
| Ändern | Einstellungen und Steuerschlüssel-Zuordnungen | Buchhaltung |
| Löschen | Entwurf verwerfen | Buchhaltung |

Alle anderen Profile sehen das Modul nicht.

## Fristen

Die Seite **Fristen** zeigt je Meldungsart die letzten sechs abgelaufenen Zeiträume mit Abgabefrist und vorhandenen Meldungen. Überfällige Zeiträume ohne abgegebene Meldung sind rot markiert.

* **UStVA:** 10. des Folgemonats, mit **Dauerfristverlängerung** einen Monat später.
* **ZM:** 25. des Folgemonats.
* **OSS:** letzter Tag des Monats nach dem Quartal.

Fällt eine Frist auf ein Wochenende, verschiebt sie sich auf den Montag. **Feiertage werden nicht berücksichtigt.** Die Sondervorauszahlung bei Dauerfristverlängerung (Kz 39) berechnet PYRON nicht.

## Ablauf

| Schritt | Status danach | Was passiert |
|---|---|---|
| Meldung erzeugen | Entwurf | Werte werden aus der Fibu berechnet; beliebig oft **Neu berechnen** oder **Verwerfen** |
| Freigabe erfassen | Vom Steuerberater freigegeben | Name, Datum und Vermerk des Steuerberaters; Werte werden neu berechnet, geprüft und eingefroren |
| Abgeben & festschreiben | Abgegeben | Exportdateien werden erzeugt, mit Prüfsumme archiviert und können nicht mehr geändert werden |

**Meldung erzeugen:** Wählen Sie Art, Jahr und Monat bzw. Quartal. Ob monatlich oder vierteljährlich gemeldet wird, richtet sich nach den Einstellungen; die OSS-Meldung ist immer vierteljährlich. Je Art und Zeitraum gibt es genau eine Originalmeldung. Erzeugen Sie einen Zeitraum erneut, wird der vorhandene Entwurf neu berechnet.

**Prüfung:** Auf der Detailseite sehen Sie die Prüfergebnisse. **Fehler** (rot) verhindern die Freigabe, zum Beispiel eine fehlende Steuernummer, eine fehlende oder deutsche USt-IdNr. in der ZM oder ein Zeitraum, der noch nicht beendet ist. **Warnungen** (gelb) weisen auf Nullmeldungen, noch nicht gesperrte Buchungsperioden oder Rundungsabweichungen hin.

**Freigabe:** Sobald Ihr Steuerberater die Werte bestätigt hat (z. B. per E-Mail), erfassen Sie unter **Freigabe erfassen** seinen Namen, das Datum und einen Vermerk. Ändert sich danach etwas in der Finanzbuchhaltung, erscheint ein Hinweis und die Abgabe ist gesperrt: **Freigabe zurücknehmen** (mit Grund), neu berechnen und erneut freigeben lassen.

**Abgabe:** **Abgeben & festschreiben** erzeugt die endgültigen Dateien. Optional erfassen Sie das Übermittlungsdatum und das Transferticket bzw. die Eingangsbestätigung. Danach ist die Meldung unveränderbar und kann nicht gelöscht werden – das stellt die Datenbank sicher.

## Die Meldungen im Einzelnen

### Umsatzsteuer-Voranmeldung

Jeder Steuerschlüssel der Fibu trägt seine Kennzahlen, zum Beispiel:

| Steuerschlüssel | Kennzahl(en) |
|---|---|
| U19 – Umsatzsteuer 19 % | Kz 81 |
| U7 – Umsatzsteuer 7 % | Kz 86 |
| IGL – innergemeinschaftliche Lieferung | Kz 41 |
| AUS – steuerfreie Ausfuhr | Kz 43 |
| IGE19 / IGE7 – innergemeinschaftlicher Erwerb | Kz 89 bzw. 93, Vorsteuer Kz 61 |
| RC19 – Steuerschuldnerschaft des Leistungsempfängers (§ 13b) | Kz 84, Steuer Kz 85, Vorsteuer Kz 67 |
| V19 / V7 – Vorsteuer | Kz 66 |

**Rundung:** Bemessungsgrundlagen werden auf volle Euro **abgerundet** (1.000,99 € → 1.000 €). Die Steuer zu Kz 81, 86, 89 und 93 berechnet PYRON wie ELSTER aus der gerundeten Bemessungsgrundlage (1.000 € × 19 % = 190,00 €). Weicht die gebuchte Steuer um mehr als 1 € ab, erscheint eine Warnung. Alle anderen Steuerbeträge (z. B. Kz 85, 66, 61, 67) werden centgenau übernommen.

**Kz 83** ist die verbleibende Vorauszahlung: Umsatzsteuer minus Vorsteuer. Ein negativer Wert bedeutet einen Überschuss (Erstattung).

### Zusammenfassende Meldung

Die ZM enthält je USt-IdNr. des Kunden die Summe der Umsätze in vollen Euro, getrennt nach Art: **L** (innergemeinschaftliche Warenlieferung), **S** (sonstige Leistung nach § 3a Abs. 2 UStG) und **D** (Dreiecksgeschäft). Der Kunde wird aus der Buchungszeile bzw. der Debitorenzeile derselben Buchung ermittelt; pflegen Sie daher die **USt-IdNr. am Geschäftspartner**. Gutschriften mindern den Betrag.

### OSS-Meldung

Fernverkäufe an Privatkunden in anderen EU-Staaten melden Sie über den One-Stop-Shop. Dazu legen Sie in der Fibu je Land und Steuersatz einen Steuerschlüssel an (Art „Umsatzsteuer") und ordnen ihm unter **Steuerschlüssel** das **OSS-Land** zu. Diese Umsätze erscheinen dann in der OSS-Meldung je Mitgliedstaat und Steuersatz – und nicht mehr in der UStVA. Die OSS-Meldung steht nur zur Verfügung, wenn in den Einstellungen die **OSS-Teilnahme** aktiviert ist.

## Steuerschlüssel zuordnen

Unter **Steuerschlüssel** sehen Sie alle Schlüssel des Kontenrahmens mit ihren Kennzahlen und legen fest:

* **ZM-Art** (L, S oder D) – Schlüssel der Art „innergemeinschaftliche Lieferung" gelten ohne Zuordnung automatisch als „L".
* **OSS-Land** – nur für Umsatzsteuer-Schlüssel.

Ein Schlüssel kann nicht gleichzeitig ZM- und OSS-relevant sein. Jede Änderung steht im Protokoll.

## Korrekturmeldung

Stellt sich nach der Abgabe ein Fehler heraus (z. B. eine nachgebuchte Rechnung), öffnen Sie die abgegebene Meldung und wählen **Korrektur anlegen** mit Grund. Es entsteht ein neuer Entwurf mit den vollständigen, neu berechneten Werten des Zeitraums – bei der UStVA als **berichtigte Anmeldung (Kz 10 = 1)**. Die Korrektur durchläuft denselben Ablauf (Freigabe, Abgabe). Die ursprüngliche Meldung bleibt unverändert erhalten. Je Zeitraum kann nur eine Meldung gleichzeitig offen sein.

Hat sich die Fibu seit der Abgabe geändert, weist die Detailseite der abgegebenen Meldung darauf hin.

## Dateien

| Meldung | XML | CSV |
|---|---|---|
| UStVA | ELSTER-XML „Anmeldungssteuern" (Datenteil für ERiC bzw. die Steuerberater-Software) | Kennzahlenliste (Semikolon) |
| ZM | strukturierte XML-Datei | Importformat für BZStOnline (Komma, Kopfzeile) |
| OSS | strukturierte XML-Datei | je Mitgliedstaat und Steuersatz (Semikolon) |

Vor der Abgabe laden Sie eine **Vorschau** (Dateiname beginnt mit „VORSCHAU_"). Nach der Abgabe erhalten Sie immer die archivierte Datei; ihre SHA-256-Prüfsumme wird bei jedem Abruf kontrolliert. Jeder Download steht im Protokoll.

## Einstellungen

* **Steuernummer** im 13-stelligen ELSTER-Format, z. B. `9181081508155` (Trennzeichen werden entfernt).
* **UStVA vierteljährlich**, **Dauerfristverlängerung**, **ZM vierteljährlich**, **OSS-Teilnahme**.
* **Steuerberater** und Beraternummer.
* **Testmerker** – eingeschaltet lassen, bis Ihr Steuerberater das Format abgenommen hat.

Die eigene **USt-IdNr.** pflegen Sie unter **Verwaltung → Firmendaten**; sie ist für ZM und OSS Pflicht.

## Protokoll und GoBD

Das **Protokoll** hält jede Aktion mit Benutzer und Zeitpunkt fest: Anlage, Neuberechnung, Freigabe (mit Steuerberater und Prüfsumme der Werte), Rücknahme, Abgabe (mit Prüfsummen der Dateien), Korrektur, Verwerfen, Download sowie Änderungen an Einstellungen und Zuordnungen. Einträge können weder geändert noch gelöscht werden. Abgegebene Meldungen sind samt Dateien festgeschrieben und archiviert.
