---
titel: Bank und Kontoauszüge
bereich: Finanzen
modul: fibu_bank
seiten: fibu:bank*
stichworte: Bank, Kontoauszug, CAMT, MT940, Import, Zuordnung, Ausgleich, Bankkonto
reihenfolge: 71
---
Kontoauszüge werden importiert und die Umsätze den offenen Posten zugeordnet.

## Auszug importieren
1. [Bank](url:fibu:bank) öffnen und die Datei (CAMT.053 oder MT940) hochladen.
2. Doppelte Umsätze werden beim Import erkannt und übersprungen.

## Umsätze zuordnen
- **Automatisch**: Die Zuordnung sucht anhand von Rechnungsnummer, Betrag und Partner passende offene Posten.
- **Manuell**: Nicht erkannte Umsätze öffnen und den offenen Posten oder ein Gegenkonto wählen.
- Mit der Zuordnung entsteht die Ausgleichsbuchung in der Finanzbuchhaltung.

> Bankkonten mit IBAN und Buchungskonto werden unter [Bankkonten](url:fibu:bankkonten_liste) gepflegt.
