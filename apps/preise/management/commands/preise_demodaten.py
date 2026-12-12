"""Demo-Daten für Preise (P5 E5; nur Test-/Vorführsysteme, nach erp_demodaten). Mehrfach ausführbar."""
from decimal import Decimal as D

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.preise.models import (Artikelgruppe, ArtikelgruppeZuordnung, Kundengruppe, KundengruppeZuordnung,
                                Preisliste, Preislistenposition, Rabattregel)
from apps.stammdaten.models import Artikel, Geschaeftspartner


class Command(BaseCommand):
    help = ("Legt Demo-Preisdaten an: Kundengruppen HANDEL/OEM, Artikelgruppe FERTIG, eine Gruppen-Preisliste mit "
            "Staffeln, eine allgemeine Aktionsliste (netto) und Rabattregeln.")

    @transaction.atomic
    def handle(self, *args, **opts):
        handel, _ = Kundengruppe.objects.get_or_create(code="HANDEL", defaults={"name": "Fachhandel"})
        Kundengruppe.objects.get_or_create(code="OEM", defaults={"name": "Erstausrüster"})
        fertig, _ = Artikelgruppe.objects.get_or_create(code="FERTIG", defaults={"name": "Fertigerzeugnisse"})
        kunden = list(Geschaeftspartner.objects.filter(ist_kunde=True).order_by("pk")[:3])
        for k in kunden[1:]:
            KundengruppeZuordnung.objects.get_or_create(partner=k, defaults={"gruppe": handel})
        artikel = list(Artikel.objects.filter(artikelnummer__in=["F-5000", "F-5010"]))
        for a in artikel:
            ArtikelgruppeZuordnung.objects.get_or_create(artikel=a, defaults={"gruppe": fertig})
        pl, _ = Preisliste.objects.get_or_create(code="PL-HANDEL", defaults={
            "name": "Händlerpreise", "kundengruppe": handel, "prioritaet": 10})
        for a in artikel:
            basis = a.verkaufspreis or D("10")
            for menge, faktor in ((1, D("0.95")), (10, D("0.92")), (50, D("0.88"))):
                Preislistenposition.objects.get_or_create(preisliste=pl, artikel=a, ab_menge=menge,
                                                          defaults={"preis": (basis * faktor).quantize(D("0.01"))})
        Preisliste.objects.get_or_create(code="PL-AKTION", defaults={
            "name": "Aktionspreise (netto)", "prioritaet": 50, "rabatt_erlaubt": False,
            "bemerkung": "Beispiel einer Nettopreisliste für alle Kunden ohne Positionen."})
        Rabattregel.objects.get_or_create(kundengruppe=handel, artikelgruppe=fertig, ab_menge=D("20"),
                                          defaults={"rabatt_prozent": D("3")})
        Rabattregel.objects.get_or_create(kundengruppe=handel, artikel=None, artikelgruppe=None, ab_menge=D("0"),
                                          defaults={"rabatt_prozent": D("2")})
        self.stdout.write(self.style.SUCCESS(
            f"Preis-Demodaten: {Preisliste.objects.count()} Preislisten, "
            f"{Preislistenposition.objects.count()} Staffelpreise, {Rabattregel.objects.count()} Rabattregeln."))
