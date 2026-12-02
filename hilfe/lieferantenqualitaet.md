---
titel: Lieferantenqualität und Abweichungsmanagement
bereich: Einkauf & Logistik
modul: qualitaet
seiten: qualitaet:*
stichworte: Lieferantenbewertung, Scorecard, Termintreue, Liefertreue, Mengentreue, Qualitätsquote, Preistreue, ppm, A-Lieferant, B-Lieferant, C-Lieferant, Abweichung, Reklamation, Lieferantenreklamation, 8D, Ursache, Korrekturmaßnahme, Sperre, Lieferantensperre, bedingte Freigabe, verschärfte Prüfung
reihenfolge: 32
---
Die Lieferantenqualität bewertet Ihre Lieferanten automatisch aus den gebuchten Wareneingängen und führt Abweichungen (Lieferantenreklamationen) bis zum Abschluss nach dem 8D-Schema.

## Scorecard
Die **[Scorecard](url:qualitaet:index)** zeigt für einen Zeitraum (Standard: die letzten 12 Monate) je Lieferant:

| Kennzahl | Bedeutung |
|---|---|
| **Termintreue** | Anteil der Lieferpositionen, die im Zeitfenster *Solltermin − 5 bis + 2 Tage* eingegangen sind. Solltermin ist der Liefertermin der Bestellposition, sonst der Bestellung. Positionen ohne Termin zählen nicht. |
| **Mengentreue** | Anteil der Lieferpositionen, deren Menge höchstens 5 % von der offenen Bestellmenge abweicht. |
| **Qualitätsquote** | Anteil der Lieferpositionen ohne QS-Sperre und ohne Abweichung der Art Qualität, Papiere oder Verpackung. |
| **Preistreue** | Anteil der Lieferpositionen, deren Lieferscheinpreis nicht über dem Bestellpreis liegt. |
| **ppm** | fehlerhafte Menge je Million gelieferter Teile (gesperrte bzw. laut Abweichung betroffene Menge). |

Eine **Lieferposition** ist eine Bestellposition in einem Wareneingang. Die **Punkte** sind der gewichtete Mittelwert der vier Quoten (Standard: Termin 30 %, Menge 20 %, Qualität 40 %, Preis 10 %) abzüglich eines **Abzugs** für Abweichungen im Zeitraum: gering 0, mittel 2, kritisch 5 Punkte, zusammen höchstens 20.

- **Klasse A** (ab 90 Punkten): bevorzugter Lieferant
- **Klasse B** (ab 75 Punkten): Lieferant mit Verbesserungsbedarf
- **Klasse C** (unter 75 Punkten): kritischer Lieferant
- **–**: im Zeitraum keine Lieferungen

Ein Klick auf den Lieferanten öffnet die **Lieferantenseite** mit Monatsverlauf der letzten 12 Monate, Abweichungen, festgeschriebenen Bewertungen und dem Protokoll. Gewichte, Toleranzen und Klassengrenzen stellt die Administration über die Einstellungen `ERP_LQ_*` ein.

> Die Scorecard wird immer live berechnet. Für Lieferantengespräche und Audits wird sie **festgeschrieben** (siehe unten).

## Abweichung erfassen
Eine Abweichung erfassen Sie am schnellsten direkt im [Wareneingang](hilfe:wareneingang): auf der Detailseite **Abweichung erfassen** bzw. an der Position. Lieferant, Bestellung, Artikel und Charge werden dann übernommen. Alternativ über **[Abweichungen](url:qualitaet:abweichungen) → Neue Abweichung**.

- **Art**: Qualitätsmangel, Mengen-, Termin- oder Preisabweichung, Papiere/Kennzeichnung, Verpackung/Transportschaden, Sonstiges.
- **Schwere**: *gering* (nur zur Information, kein Punktabzug), *mittel*, *kritisch*.
- **Forderung** an den Lieferanten: Ersatzlieferung, Gutschrift, Nacharbeit, Rücksendung, Sonderfreigabe oder nur Information.
- Interne **Folgekosten** und die **Gutschrift/Belastung** des Lieferanten erscheinen im Bericht *Abweichungen nach Lieferant und Art*.

Wird im Wareneingang eine Position bei der **Qualitätsprüfung gesperrt**, legt das System automatisch eine Abweichung (Qualitätsmangel, Schwere mittel) an. Sie müssen sie nur noch ergänzen.

## Ablauf (8D)
1. **Offen** – D2 Problembeschreibung und D3 Sofortmaßnahme erfassen.
2. **An Lieferant melden** – setzt die Antwortfrist (Standard 14 Tage). Das **Reklamations-PDF** (8D-Bericht) senden Sie dem Lieferanten.
3. **Maßnahmen in Umsetzung** – sobald der Lieferant die Ursache (D4) genannt hat.
4. **Abschließen** – bei Schwere *mittel* und *kritisch* sind Ursache (D4) und Korrekturmaßnahme (D5/D6) Pflicht, bei *kritisch* zusätzlich die Wirksamkeitsprüfung (D8).

Abgeschlossene Abweichungen lassen sich mit Begründung **wiedereröffnen**. Fehlerhaft erfasste Abweichungen werden mit Begründung **storniert** – gelöscht wird nichts. Jede Änderung wird feldgenau und unveränderbar protokolliert (wer, wann, vorher/nachher).

Überfällige Antwortfristen sind in der Liste rot markiert. Abweichungen im Status *Maßnahmen* erscheinen außerdem unter [Offene Freigaben](url:core:freigaben).

## Lieferantenstatus
Auf der Lieferantenseite pflegen Benutzer mit dem Recht *Freigeben* den Qualitätsstatus:

- **Freigegeben** – normaler Lieferant.
- **Bedingt freigegeben** – Beobachtung; die Bestellung zeigt einen Hinweis.
- **Gesperrt** – Bestellungen an diesen Lieferanten können nicht freigegeben werden. **Anfragen bleiben möglich.**
- **Verschärfte Eingangsprüfung** – jede Wareneingangsposition des Lieferanten geht zuerst in die Qualitätsprüfung.

Bedingte Freigabe und Sperre brauchen eine Begründung; eine **Wiedervorlage** (nächste Überprüfung) ist möglich.

## Bewertung festschreiben
Unter **Festschreiben** auf der [Scorecard](url:qualitaet:index) wird die Bewertung aller Lieferanten mit Lieferungen im Zeitraum als unveränderlicher Stand gespeichert, samt Gewichten und Toleranzen zum Zeitpunkt des Festschreibens. Ein Zeitraum kann je Lieferant nur einmal festgeschrieben werden; das Ende darf nicht in der Zukunft liegen. Die Liste finden Sie unter **[Festgeschriebene Bewertungen](url:qualitaet:bewertungen)**.

Erhält ein Lieferant dabei **Klasse C**, wird er automatisch *bedingt freigegeben* und unter *verschärfte Eingangsprüfung* gestellt (abschaltbar über `ERP_LQ_C_VERSCHAERFT`). Gesperrte Lieferanten bleiben gesperrt.

## Rechte
| Recht | erlaubt |
|---|---|
| Lesen | Scorecard, Lieferantenseiten, Abweichungen, Bewertungen und Protokoll ansehen |
| Anlegen | Abweichungen erfassen (z. B. Lager bei der Wareneingangsprüfung) |
| Ändern | Abweichungen bearbeiten, melden, Maßnahmen dokumentieren |
| Freigeben | Abweichungen abschließen/wiedereröffnen, Lieferantenstatus ändern, Bewertungen festschreiben |
| Löschen | Abweichungen stornieren |

## Auswertungen und Schnittstelle
- Dashboard-Kachel **Lieferantenqualität**: offene und überfällige Abweichungen, C-Lieferanten, Sperren.
- Berichte *Lieferanten-Scorecard (Qualität)* und *Abweichungen nach Lieferant und Art* unter [Berichte](url:reporting:index) – mit Export nach Excel.
- REST-API unter `/api/v1/qualitaet/` (Abweichungen mit Workflow, Kennzahlen, Bewertungen, Lieferantenstatus).
