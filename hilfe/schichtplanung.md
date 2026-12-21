---
titel: Schichtplanung – Schicht- und Personalplanung, Abwesenheiten, Schichttausch, Mein Dienstplan
bereich: Personal
modul: schichtplanung
seiten: schichtplanung:*
stichworte: Schichtplan, Schichtplanung, Dienstplan, Personalplanung, Einsatzplanung, Schicht, Frühschicht, Spätschicht, Nachtschicht, Wechselschicht, Schichtmodell, Schichtrhythmus, Mindestbesetzung, Besetzung, Bedarf, Linie, Arbeitsplatz, Abwesenheit, Urlaub, Urlaubsantrag, Krank, Arbeitsunfähigkeit, Freizeitausgleich, Schichttausch, Tausch, Arbeitszeitgesetz, ArbZG, Ruhezeit, Höchstarbeitszeit, Sonntagsarbeit, Feiertagsarbeit, Pause, Freigabe, Version, Soll/Ist, Mein Dienstplan, Aushang, Druck
reihenfolge: 44
---
Im Modul **Schichtplanung** planen Sie, wer an welchem Tag in welcher Schicht an welcher Linie arbeitet. Der Plan wird gegen die Mindestbesetzung, das Arbeitszeitgesetz, Abwesenheiten und – falls die Qualifikationsmatrix genutzt wird – die Pflichtqualifikationen der Arbeitsplätze geprüft und anschließend freigegeben. Ein freigegebener Plan ist unveränderlich; Änderungen laufen über einen Schichttausch oder eine neue Planversion.

Sie finden das Modul im Menü unter **[Schichtplanung](url:schichtplanung:index)**. Ihre eigenen Schichten sehen alle Mitarbeitenden mit verknüpftem Benutzerkonto unter **[Mein Dienstplan](url:schichtplanung:mein)**.

## Grunddaten

Die **Schichten** (Früh, Spät, Nacht mit Beginn und Ende) stammen aus dem [Schichtübergabebuch](url:schichtbuch:schichten_liste), die **Linien** und ihre Arbeitsplätze aus dem [Hallenmonitor](url:hallenmonitor:linien_liste). Feiertage kommen aus dem gesetzlichen Kalender (`ERP_FEIERTAGE_LAND`) und dem Betriebskalender der Produktion; Tage der Betriebsruhe gelten als arbeitsfrei.

Unter *Grunddaten* pflegen Sie:

- **[Mindestbesetzung](url:schichtplanung:bedarf_liste)** – je Linie und Schicht (optional je Arbeitsplatz) die Mindestzahl an Personen und die Wochentage, an denen sie gilt. „Auch an Feiertagen“ ist für durchlaufende Anlagen gedacht.
- **[Schichtmodelle](url:schichtplanung:modelle_liste)** – wiederkehrende Folgen von Schichtcodes, z. B. `F,F,F,F,F,-,-,S,S,S,S,S,-,-` für Wechselschicht Früh/Spät im Zweiwochenrhythmus (`-` = frei). Die Grunddaten enthalten drei Beispiele (F5, WS2, 3S).
- **[Zuordnungen](url:schichtplanung:zuordnungen_liste)** – welche Person nach welchem Modell an welcher Linie (und ggf. welchem Arbeitsplatz) arbeitet. „Gültig ab“ ist Tag 1 der Folge – für einen Wochenrhythmus einen Montag wählen.

## Plan erstellen

1. **[Neuer Plan](url:schichtplanung:plan_neu)**: Linie und Zeitraum (höchstens 62 Tage) wählen. Die Nummer (SP-…) kommt aus dem Nummernkreis.
2. **Aus Schichtmodellen erzeugen** legt die Einsätze aller Zuordnungen der Linie an. Übersprungen werden freie Tage der Folge, Betriebsruhe, Feiertage (außer es gibt eine Mindestbesetzung „auch an Feiertagen“ für die Schicht), genehmigte Abwesenheiten und bereits vorhandene Einsätze.
3. **Einsätze erfassen** ergänzt einzelne Personen für einen oder mehrere Tage (Wochenende auf Wunsch ausgelassen). Einsätze eines Entwurfs lassen sich wieder entfernen.

Das Raster zeigt je Tag und Schicht die eingeplanten Personen und „anwesend / Mindestbesetzung“; rot hinterlegt ist eine Unterschreitung. Bei genehmigter Abwesenheit steht nur **„abwesend“** – Art und Grund erscheinen im Plan, in den Warnungen und im Druck bewusst nicht.

## Prüfen und freigeben

**Prüfen** setzt den Plan auf *Geprüft* und listet alle Warnungen. Jede Warnung nennt die Regel bzw. den Paragraphen:

| Regel | Prüfung |
|---|---|
| Mindestbesetzung | weniger anwesende Personen als hinterlegt (je Linie/Schicht bzw. Arbeitsplatz) |
| § 3 ArbZG | geplante Arbeitszeit eines Tages über 10 Stunden (nach Abzug der Mindestpause) |
| § 3 Satz 2 ArbZG | über 8 Stunden – nur zulässig mit Ausgleich auf 8 Stunden im Durchschnitt von 6 Monaten |
| § 4 ArbZG | Hinweis: Schichten über 6 Stunden brauchen Ruhepausen (30 bzw. 45 Minuten) |
| § 5 ArbZG | weniger als 11 Stunden Ruhezeit zwischen zwei Schichten, z. B. Spät → Früh |
| § 9 ArbZG | Arbeit an Sonn- oder Feiertagen (auch angebrochen, z. B. Nachtschicht Samstag auf Sonntag) |
| Abwesenheit | eingeplant trotz genehmigter Abwesenheit (offene Anträge als Hinweis) |
| Doppeleinsatz / Überschneidung | dieselbe Person am selben Tag in einem anderen freigegebenen Plan bzw. sich überschneidende Schichten |
| Pflichtqualifikation | am Arbeitsplatz fehlt ein gültiger Pflichtnachweis aus der Qualifikationsmatrix |

Die Warnungen sind **keine Sperre** und **ersetzen keine rechtliche Prüfung**. Nicht abgedeckt sind u. a. der Ausgleichszeitraum, tarifliche Abweichungen (§ 7 ArbZG), Ausnahmen nach §§ 10–15 ArbZG, Jugendarbeitsschutz und Mutterschutz.

**Freigeben** (Recht *freigeben*) ist nur nach einer Prüfung möglich; jede spätere Änderung setzt den Plan auf *Entwurf* zurück. Gibt es Warnungen, muss bestätigt werden, dass sie geprüft wurden; eine Bemerkung zur Freigabe wird protokolliert. Je Linie und Tag kann nur ein Plan freigegeben sein. Mit der Freigabe erhält der Plan eine SHA-256-Prüfsumme und ist auch auf Datenbankebene gesperrt.

**Neue Version** legt zu einem freigegebenen Plan einen Entwurf mit allen (ggf. getauschten) Einsätzen an. Wird er freigegeben, wird der Vorgänger auf *Ersetzt* gesetzt; offene Tauschanträge des Vorgängers werden zurückgezogen.

Die **Druckansicht** eignet sich für den Aushang; nicht freigegebene Pläne sind dort als solche gekennzeichnet.

## Schichttausch

In einem freigegebenen Plan beantragen Sie über das Symbol ⇄ in der Einsatzliste einen Tausch: Wer übernimmt die Schicht? Vor der Entscheidung prüft das System Ruhezeit, Höchstarbeitszeit, Sonn-/Feiertag, Abwesenheiten, Doppeleinsätze und Qualifikationen der übernehmenden Person. Genehmigen (bei Warnungen mit Bestätigung) oder Ablehnen (mit Begründung) darf, wer das Recht *freigeben* hat. Der Plan selbst bleibt unverändert; Raster, Mein Dienstplan und Soll/Ist zeigen die übernehmende Person. Je Einsatz ist ein Tausch möglich – weitere Änderungen über eine neue Version.

## Abwesenheiten

Unter **[Abwesenheiten](url:schichtplanung:abwesenheiten)** werden Urlaub, Arbeitsunfähigkeit, Schulung/Dienstreise, Freizeitausgleich und sonstige Abwesenheiten erfasst (Recht *Schichtplanung – Abwesenheiten*). Ein Eintrag ist zunächst *beantragt*; wer dort *freigeben* darf, genehmigt oder lehnt ab (Ablehnung mit Begründung) und kann gleich bei der Erfassung genehmigen. Überschneidende Abwesenheiten derselben Person werden abgewiesen. Ist die Person in einem freigegebenen Plan eingeplant, zeigt die Abwesenheit diese Einsätze als Hinweis – der Ersatz wird über einen Schichttausch oder eine neue Planversion geregelt.

Bei Arbeitsunfähigkeit **keine Diagnose** eintragen – die Art genügt.

## Soll/Ist

Für freigegebene Pläne vergleicht **Soll/Ist** (Recht *freigeben*) die geplanten Stunden mit der Zeiterfassung (Kommen/Gehen, abzüglich Pausen) – nur für vergangene Tage und **zusammengefasst je Tag und Schicht**: eingeplant, erschienen, abwesend, Soll- und Ist-Stunden. Werte je Person werden nicht ausgewiesen. Jeder Abruf wird protokolliert.

## Mein Dienstplan

Unter **[Mein Dienstplan](url:schichtplanung:mein)** sieht jede Person ihre Schichten aus freigegebenen Plänen (eine Woche zurück bis acht Wochen voraus, inklusive genehmigter Tausche), die eigenen Abwesenheiten mit Art und Status und die eigenen Tauschanträge – nur lesend, ohne Modulrecht. Voraussetzung ist die Verknüpfung von Benutzerkonto und Mitarbeiter im Mitarbeiterstamm.

## Rechte und Protokoll

| Recht *Schichtplanung* | erlaubt |
|---|---|
| lesen | Pläne, Raster, Warnungen, Tausch und Grunddaten einsehen, Druckansicht |
| anlegen | Pläne anlegen, Einsätze erfassen und erzeugen, prüfen, Schichttausch beantragen und zurückziehen |
| ändern | Planköpfe und Grunddaten bearbeiten, neue Version anlegen |
| freigeben | Pläne freigeben, Tausch genehmigen/ablehnen, Soll/Ist, Protokoll einsehen |
| löschen | Plan-Entwürfe und Einsätze von Entwürfen entfernen, Grunddaten löschen |

| Recht *Schichtplanung – Abwesenheiten* | erlaubt |
|---|---|
| lesen | Abwesenheiten mit Art und Grund einsehen |
| anlegen / ändern | Abwesenheiten erfassen, beantragte bearbeiten, stornieren |
| freigeben | Abwesenheiten genehmigen oder ablehnen |

Standardprofile: *Fertigungsleitung* alle Rechte *Schichtplanung*, aber keine Abwesenheiten (sieht im Plan nur „abwesend“); *Personalverwaltung* beide Module vollständig; *Leitung* lesen und freigeben bzw. Abwesenheiten lesen. *Nur Lesen*, *Produktion*, *Terminal*, *Hallenmonitor* und *Betriebsrat* haben keinen Zugriff.

Das **[Protokoll](url:schichtplanung:protokoll)** verzeichnet jede Planänderung, Prüfung, Freigabe, Version, jeden Tausch, jede Abwesenheit (nur Personalnummer, Zeitraum und Status – ohne Art und Grund) und jeden Soll/Ist-Abruf unveränderlich mit Hash-Kette. `erp_pruefen` prüft Kette und Plan-Prüfsummen.

## Datenschutz und Mitbestimmung

Schichtpläne, Abwesenheiten und der Soll/Ist-Vergleich sind Beschäftigtendaten (Art. 88 DSGVO, § 26 BDSG). Die Einführung unterliegt der Mitbestimmung des Betriebsrats (§ 87 Abs. 1 Nr. 2 und Nr. 6 BetrVG: Lage der Arbeitszeit, technische Einrichtungen zur Leistungs- und Verhaltenskontrolle) – bitte vor dem Produktivbetrieb eine Betriebsvereinbarung abschließen und die Datenschutz-Folgenabschätzung prüfen. Das Modul bietet bewusst **keine Auswertungen je Person** (keine Fehlzeiten-, Krankheits- oder Tauschstatistik). Schichtplanungsdaten werden nicht an externe KI-Anbieter übermittelt.
