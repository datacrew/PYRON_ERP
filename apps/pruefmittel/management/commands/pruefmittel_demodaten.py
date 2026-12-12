"""Demo-Daten für Prüfmittel & QS-Dokumentation (P5 E6; nur Test-/Vorführsysteme, nach erp_demodaten).
Mehrfach ausführbar: legt nur an, was noch fehlt."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.pruefmittel import services
from apps.pruefmittel.models import AchtDReport, Erstmusterbericht, Pruefmittel
from apps.stammdaten.models import Artikel, Geschaeftspartner

PRUEFMITTEL = [
    # bezeichnung, art, intervall, letzte Kalibrierung vor Tagen (None = nie), Ergebnis
    ("Messschieber 0–150 mm digital", "MESSMITTEL", 12, 350, "IO"),
    ("Bügelmessschraube 25–50 mm", "MESSMITTEL", 12, 60, "IO_JUSTIERT"),
    ("Grenzlehrdorn Ø 10 H7", "LEHRE", 24, 200, "IO"),
    ("Drehmomentschlüssel 20–100 Nm", "PRUEFGERAET", 12, 30, "NIO"),
    ("Höhenmessgerät 600 mm", "MESSMITTEL", 12, None, None),
]


class Command(BaseCommand):
    help = ("Legt Demo-Daten für Prüfmittel an: fünf Prüfmittel mit Kalibriernachweisen (bald fällig, gesperrt, "
            "nie kalibriert), einen offenen 8D-Report und einen Erstmusterprüfbericht mit Merkmalen.")

    @transaction.atomic
    def handle(self, *args, **opts):
        benutzer = get_user_model().objects.filter(is_superuser=True).order_by("pk").first()
        heute = timezone.localdate()
        mittel = {}
        for bez, art, intervall, vor_tagen, ergebnis in PRUEFMITTEL:
            pm = Pruefmittel.objects.filter(bezeichnung=bez).first()
            if pm is None:
                pm = services.pruefmittel_anlegen(benutzer=benutzer, bezeichnung=bez, art=art,
                                                  intervall_monate=intervall, standort="QS-Labor",
                                                  hersteller="Mustermann Messtechnik")
                if vor_tagen is not None:
                    services.kalibrieren(pm, datum=heute - timedelta(days=vor_tagen), ergebnis=ergebnis,
                                         durchgefuehrt_von="Kalibrierlabor Süd (DAkkS)",
                                         zertifikat_nr=f"DAkkS-{pm.nummer}", normal="Endmaßsatz K1",
                                         messwerte="Prüfpunkte 10 / 50 / 100 mm innerhalb Toleranz"
                                         if ergebnis != "NIO" else "Abweichung +4 % bei 60 Nm",
                                         benutzer=benutzer)
            mittel[bez] = pm

        if not AchtDReport.objects.exists():
            kunde = Geschaeftspartner.objects.filter(ist_kunde=True).order_by("pk").first()
            artikel = Artikel.objects.order_by("pk").first()
            r = services.achtd_anlegen(benutzer=benutzer, titel="Grat an Bohrung Ø 10", art="KUNDE", partner=kunde,
                                       artikel=artikel, referenz="Kunden-Reklamation 4711",
                                       zieltermin=heute + timedelta(days=21))
            services.achtd_bearbeiten(r, {"d1_team": "Qualität (Teamleitung), Fertigung, Arbeitsvorbereitung",
                                          "d2_problem": "12 von 200 Teilen mit Grat an der Querbohrung.",
                                          "d3_sofort": "Bestand 100 % geprüft, Ersatzlieferung veranlasst."},
                                      benutzer=benutzer)
            services.achtd_weiter(r, benutzer=benutzer)
            services.achtd_weiter(AchtDReport.objects.get(pk=r.pk), benutzer=benutzer)

        if not Erstmusterbericht.objects.exists():
            artikel = Artikel.objects.order_by("pk").first()
            if artikel is not None:
                b = services.empb_anlegen(benutzer=benutzer, artikel=artikel, zeichnung="Z-1001 Rev. B",
                                          pruef_datum=heute)
                ms, bms = mittel[PRUEFMITTEL[0][0]], mittel[PRUEFMITTEL[1][0]]
                services.merkmal_hinzufuegen(b, benutzer, merkmal="Länge", sollwert=D("120"),
                                             toleranz_unten=D("-0.2"), toleranz_oben=D("0.2"), einheit="mm",
                                             istwert=D("120.08"), pruefmittel=ms)
                services.merkmal_hinzufuegen(b, benutzer, merkmal="Durchmesser Zapfen", sollwert=D("30"),
                                             toleranz_unten=D("-0.02"), toleranz_oben=D("0"), einheit="mm",
                                             istwert=D("29.99"), pruefmittel=bms)
                services.merkmal_hinzufuegen(b, benutzer, merkmal="Oberfläche", art="ATTRIBUTIV",
                                             vorgabe="gratfrei, ohne Riefen")
        self.stdout.write(self.style.SUCCESS(
            f"Prüfmittel-Demodaten: {Pruefmittel.objects.count()} Prüfmittel, {AchtDReport.objects.count()} "
            f"8D-Reports, {Erstmusterbericht.objects.count()} Erstmusterprüfberichte."))
