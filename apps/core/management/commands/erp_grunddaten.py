"""Grunddaten anlegen (idempotent): Module, Mandant, Einheiten, Steuersätze, Zahlungsbedingungen,
Kontenrahmen SKR03/SKR04 inkl. Fibu-Grunddaten, Nummernkreise, Standard-Berechtigungsprofile und Belegvorlage."""
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.core.models import Mandant, Modul, Nummernkreis, Rolle
from apps.core.profile import profile_anlegen
from apps.core.registry import module_synchronisieren

EINHEITEN = [("Stk", "Stück"), ("kg", "Kilogramm"), ("t", "Tonne"), ("m", "Meter"), ("m²", "Quadratmeter"),
             ("l", "Liter"), ("Std", "Stunde"), ("Pal", "Palette"), ("Krt", "Karton"), ("Satz", "Satz")]

STEUERSAETZE = [("UST19", "Regelsteuersatz", "19.00"), ("UST7", "Ermäßigter Steuersatz", "7.00"),
                ("IGL0", "Innergemeinschaftliche Lieferung (steuerfrei)", "0.00"),
                ("EXPORT0", "Ausfuhrlieferung Drittland (steuerfrei)", "0.00"),
                ("RC0", "Reverse Charge § 13b UStG", "0.00")]

ZAHLUNGSBEDINGUNGEN = [
    ("SOFORT", "Zahlbar sofort ohne Abzug", 0, 0, "0"),
    ("14N", "Zahlbar innerhalb 14 Tagen netto", 14, 0, "0"),
    ("30N", "Zahlbar innerhalb 30 Tagen netto", 30, 0, "0"),
    ("10S2_30N", "10 Tage 2 % Skonto, 30 Tage netto", 30, 10, "2"),
]

# Kontenrahmen SKR03/SKR04 (erweiterter Grundbestand mit Bilanz-/GuV-Zuordnung) → apps/fibu/kontenrahmen.py

NUMMERNKREISE = [
    ("PARTNER", "Geschäftspartner", "GP-", False, 5),
    ("BELEG_ANGEBOT", "Angebote", "AN-", True, 5), ("BELEG_AUFTRAG", "Auftragsbestätigungen", "AB-", True, 5),
    ("BELEG_LIEFERSCHEIN", "Lieferscheine", "LS-", True, 5), ("BELEG_RECHNUNG", "Rechnungen", "RE-", True, 5),
    ("BELEG_GUTSCHRIFT", "Gutschriften", "GS-", True, 5), ("BELEG_ANFRAGE", "Anfragen", "AF-", True, 5),
    ("BELEG_BESTELLUNG", "Bestellungen", "BE-", True, 5), ("BELEG_WARENEINGANG", "Wareneingänge", "WE-", True, 5),
    # Phase 2 – Warenfluss (eigene Tabellen, daher eigene Kreise)
    ("EK_BANF", "Bestellanforderungen", "BA-", True, 5), ("EK_ANFRAGE", "Einkaufsanfragen", "EA-", True, 5),
    ("EK_BESTELLUNG", "Einkaufsbestellungen", "EK-", True, 5),
    ("WARENEINGANG", "Wareneingangsbuchungen", "WEB-", True, 5), ("INVENTUR", "Inventuren", "INV-", True, 4),
    # Phase 3 – Fertigung
    ("FERTIGUNGSAUFTRAG", "Fertigungsaufträge", "FA-", True, 5),
    ("FERTIGUNGSCHARGE", "Fertigungschargen", "FC-", True, 5),
    # Phase 4 – Finanzbuchhaltung
    ("FIBU_BUCHUNG", "Buchungen (Journal)", "FB-", True, 6), ("FIBU_ER", "Eingangsrechnungen", "ER-", True, 5),
    ("FIBU_BANKIMPORT", "Bankimporte", "BI-", True, 4), ("FIBU_MAHNLAUF", "Mahnläufe", "ML-", True, 4),
    # SEPA-Zahlungsverkehr (Mandatsreferenz ohne Jahresbezug: muss über die Mandatslaufzeit eindeutig bleiben)
    ("SEPA_MANDAT", "SEPA-Mandatsreferenzen", "MANDAT-", False, 6),
    ("SEPA_UEBERWEISUNG", "SEPA-Überweisungsläufe", "ZL-", True, 4),
    ("SEPA_LASTSCHRIFT", "SEPA-Lastschriftläufe", "LL-", True, 4),
    ("SEPA_RUECKLAST", "SEPA-Rücklastschriften", "RL-", True, 4),
    # Phase 5 – Vertrieb und Versand
    ("VK_AUFTRAG", "Kundenaufträge", "VA-", True, 5), ("TOUR", "Versandtouren", "TO-", True, 5),
    ("EDI", "EDIFACT-Übertragungsnummern (UNB)", "", False, 8),
    # Dokumentenmanagement (DMS)
    ("DMS_DOKUMENT", "DMS-Dokumente", "DOK-", True, 5), ("DMS_STAPEL", "DMS-Verarbeitungsstapel", "ST-", True, 4),
    # Lieferantenqualität (Feature 9)
    ("QS_ABWEICHUNG", "Abweichungen / Lieferantenreklamationen", "QA-", True, 5),
    # Anlagen & Investitionsplanung (P3 Feature 2) – Inventarnummern ohne Jahresbezug (bleiben lebenslang)
    ("ANLAGE", "Anlagen (Inventarnummern)", "ANL-", False, 6), ("INVESTITION", "Investitionsplan", "IP-", True, 4),
    ("PROJEKT", "Projekte", "PRJ-", True, 4),
    ("WORKFLOW", "Freigabevorgänge (Workflows)", "WF-", True, 5),
    # Intercompany (P4 Feature 13) – Verrechnungsnummer erst beim Buchen (lückenlos)
    ("IC_VERRECHNUNG", "IC-Verrechnungen", "IC-", True, 5), ("IC_ABSTIMMUNG", "IC-Saldenabstimmungen", "ICA-", True, 4),
    # Retouren/RMA (P5 Feature B1)
    ("RMA", "Retouren (RMA)", "RMA-", True, 5),
    # Paketversand (P5 Feature E1)
    ("SEND", "Paketversand – Sendungen", "SEND-", True, 5),
    # Personalstammdaten und Vertragsverläufe (P6 Feature C1)
    ("PERSONALVORGANG", "Personal – Vertragsstände", "PV-", True, 5),
    ("PERSONALUNTERLAGE", "Personalunterlagen", "PU-", True, 5),
    # Qualifikationsmatrix und Unterweisungen (P6 Feature C2)
    ("QUALINACHWEIS", "Qualifikationsnachweise", "QN-", True, 5),
    ("SCHULUNG", "Schulungen und Unterweisungen", "SCH-", True, 5),
    # Schicht- und Personalplanung (P6 Feature C3)
    ("SCHICHTPLAN", "Schichtpläne", "SP-", True, 5),
    # Lohnvorbereitung und externe Übergabe (P6 Feature C4)
    ("LOHNPERIODE", "Lohnperioden", "LP-", True, 5),
    ("LOHNUEBERGABE", "Lohnübergaben", "LU-", True, 5),
    # Szenarioplanung (P6 Feature D5)
    ("SZENARIO", "Szenarien (Szenarioplanung)", "SZ-", True, 4),
    # P6 D6: Energie- und Medienerfassungen (inkl. Aufteilungen auf Fertigungsaufträge)
    ("ENERGIE", "Energie- und Medienerfassungen", "EN-", True, 5),
    # P6 B4: KI-Vorschläge (Entwürfe und freigabepflichtige Aktionen)
    ("KIVORSCHLAG", "KI-Vorschläge", "KV-", True, 5),
]


class Command(BaseCommand):
    help = "Legt die Grunddaten des ERP an bzw. ergänzt fehlende Einträge (idempotent)."

    @transaction.atomic
    def handle(self, *args, **options):
        from apps.belege.models import BelegVorlage
        from apps.stammdaten.models import Einheit, Konto, Steuersatz, Zahlungsbedingung

        module_synchronisieren()
        if not Mandant.objects.exists():
            Mandant.objects.create(name="Musterwerk GmbH", strasse="Industriestraße 12", plz="70565",
                                   ort="Stuttgart", telefon="+49 711 123456-0", email="info@musterwerk.example",
                                   ust_id="DE123456789", handelsregister="HRB 123456, Amtsgericht Stuttgart",
                                   geschaeftsfuehrer="Erika Mustermann", bank="Musterbank Stuttgart",
                                   iban="DE02120300000000202051", bic="BYLADEM1001")
        for code, bez in EINHEITEN:
            Einheit.objects.get_or_create(code=code, defaults={"bezeichnung": bez})
        for code, bez, satz in STEUERSAETZE:
            Steuersatz.objects.get_or_create(code=code, defaults={"bezeichnung": bez, "satz": Decimal(satz)})
        for code, bez, netto, sk_tage, sk in ZAHLUNGSBEDINGUNGEN:
            Zahlungsbedingung.objects.get_or_create(code=code, defaults={
                "bezeichnung": bez, "tage_netto": netto, "skonto_tage": sk_tage, "skonto_prozent": Decimal(sk)})
        from apps.fibu.kontenrahmen import grunddaten_anlegen as fibu_grunddaten

        fibu_grunddaten()
        for code, bez, praefix, jahr, stellen in NUMMERNKREISE:
            Nummernkreis.objects.get_or_create(code=code, defaults={
                "bezeichnung": bez, "praefix": praefix, "jahresbezogen": jahr, "stellen": stellen})
        # Anlagen: Standard-Anlagenklassen zum Kontenrahmen des Mandanten (bestehende Klassen bleiben unverändert)
        from apps.anlagen.services import grunddaten_anlegen as anlagen_grunddaten

        anlagen_grunddaten()
        # Standard-Berechtigungsprofile (Django-Gruppen) – siehe apps/core/profile.py
        profile_anlegen()
        # P5 E10: 2FA-Pflichtgruppen (ERP_2FA_GRUPPEN) zuordnen, solange die Richtlinie unbearbeitet ist
        from apps.core.sicherheit import pflichtgruppen_ergaenzen

        pflichtgruppen_ergaenzen()
        # Mitgelieferte Zeitpläne der Hintergrundaufträge (Timer-Ersatz zunächst inaktiv) – apps/jobs/queue.py
        from apps.jobs.queue import standard_zeitplaene_anlegen

        standard_zeitplaene_anlegen()
        # Kapazitätsplanung: Feiertagsvorlage (ERP_FEIERTAGE_LAND) für Jahre ohne jeden Kalendereintrag –
        # bewusst gelöschte Feiertage werden so bei späteren Läufen nicht wieder angelegt.
        from apps.produktion.kalender import feiertage_uebernehmen
        from apps.produktion.models import Betriebskalender

        heute = timezone.localdate()
        for jahr in (heute.year, heute.year + 1):
            if not Betriebskalender.objects.filter(datum__year=jahr).exists():
                feiertage_uebernehmen(jahr)
        if not BelegVorlage.objects.exists():
            html = (settings.BASE_DIR / "templates/belege/pdf/standard.html").read_text(encoding="utf-8")
            BelegVorlage.objects.create(name="Standard DIN 5008", belegart="", html=html)
        if not BelegVorlage.objects.filter(belegart="LIEFERSCHEIN").exists():
            html = (settings.BASE_DIR / "templates/belege/pdf/lieferschein.html").read_text(encoding="utf-8")
            BelegVorlage.objects.create(name="Lieferschein ohne Preise", belegart="LIEFERSCHEIN", html=html)
        self.stdout.write(self.style.SUCCESS(
            f"Grunddaten bereit: {Modul.objects.count()} Module, {Konto.objects.count()} Konten, "
            f"{Nummernkreis.objects.count()} Nummernkreise, {Rolle.objects.count()} Gruppen/Profile."))
