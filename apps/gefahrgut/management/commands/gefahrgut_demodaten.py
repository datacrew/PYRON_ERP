"""Demo-Daten für das Gefahrgutmodul (nur Test-/Vorführsysteme, nach erp_demodaten)."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.gefahrgut import services as S
from apps.gefahrgut.models import ArtikelGefahrgut, Befoerderungspapier, DienstleisterFreigabe, Sicherheitsdatenblatt, UNNummer


def _pdf(text):
    from weasyprint import HTML

    return HTML(string=f"<h1>Sicherheitsdatenblatt (Demo)</h1><p>{text}</p>").write_pdf()


class Command(BaseCommand):
    help = "Legt Demo-Gefahrgutdaten an: zwei Gefahrgutartikel, SDB (aktuell/veraltet), Freigabe, ein Beförderungspapier."

    def handle(self, *args, **opts):
        from apps.paketversand.models import Versanddienstleister
        from apps.stammdaten.models import Artikel

        admin = get_user_model().objects.filter(is_superuser=True).order_by("pk").first()
        heute = timezone.localdate()
        artikel = list(Artikel.objects.filter(artikelnummer="F-5000")) + list(
            Artikel.objects.exclude(artikelnummer="F-5000").order_by("pk")[:1])
        for a, un, veraltet in zip(artikel, ("1203", "1263"), (False, True)):
            if not ArtikelGefahrgut.objects.filter(artikel=a).exists():
                g = ArtikelGefahrgut(artikel=a)
                g.von_un_eintrag(UNNummer.objects.filter(un_nummer=un).order_by("pk").first())
                g.menge_je_einheit, g.verpackung = D("5"), "Kanister 3H1"
                S.artikel_speichern(g, benutzer=admin)
            if not Sicherheitsdatenblatt.objects.filter(artikel=a).exists():
                datum = heute - timedelta(days=4 * 365 if veraltet else 60)
                S.sdb_anlegen(a, _pdf(a.bezeichnung), f"SDB_{a.artikelnummer}.pdf", version="1.0",
                              ausgabedatum=datum, benutzer=admin)
        dhl = Versanddienstleister.objects.filter(code="DHL").first()
        if dhl:
            DienstleisterFreigabe.objects.get_or_create(dienstleister=dhl, defaults={"gefahrgut_erlaubt": True, "lq_erlaubt": True})
        if not Befoerderungspapier.objects.exists():
            for lf in S.lieferungen_mit_gefahrgut()[:1]:
                S.papier_erzeugen(lf, benutzer=admin)
        self.stdout.write(f"Gefahrgut-Demodaten bereit: {ArtikelGefahrgut.objects.count()} Artikel, "
                          f"{Sicherheitsdatenblatt.objects.count()} SDB, {Befoerderungspapier.objects.count()} Papiere.")
