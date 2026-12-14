"""Demo-Daten für Stücklistenrevisionen & Änderungswesen (P5 E7; nur Test-/Vorführsysteme, nach erp_demodaten).
Mehrfach ausführbar: legt nur an, was noch fehlt.

* F-5010 Antriebseinheit: freigegebener Änderungsantrag (Stückliste + Arbeitsplan), gültig ab heute + 14 Tage
  (beantragt von „produktion“, freigegeben von „meister“ – Vier-Augen-Prinzip).
* F-5000 Lagerbock: beantragter Änderungsantrag (wartet auf Freigabe).
* H-2010 Welle: Änderungsantrag im Entwurf (Arbeitsplan)."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.aenderungswesen import services
from apps.aenderungswesen.models import Aenderungsantrag
from apps.stammdaten.models import Artikel


def _benutzer(name):
    User = get_user_model()
    return User.objects.filter(username=name).first() or User.objects.filter(is_superuser=True).order_by("pk").first()


class Command(BaseCommand):
    help = ("Legt Demo-Daten für das Änderungswesen an: einen freigegebenen Änderungsantrag mit künftiger "
            "Gültigkeit, einen beantragten und einen Entwurf.")

    @transaction.atomic
    def handle(self, *args, **opts):
        antragsteller, freigeber = _benutzer("produktion"), _benutzer("meister")
        heute = timezone.localdate()
        art = {a.artikelnummer: a for a in Artikel.objects.filter(artikelnummer__in=["F-5000", "F-5010", "H-2010",
                                                                                      "R-1020"])}
        angelegt = 0

        def vorhanden(titel):
            return Aenderungsantrag.objects.filter(titel=titel).exists()

        # 1) F-5010: freigegeben, gültig in 14 Tagen
        titel = "Zusätzliche Befestigungsschrauben (Kundenwunsch)"
        if "F-5010" in art and not vorhanden(titel):
            a = services.antrag_anlegen(art["F-5010"], titel, stueckliste=True, arbeitsplan=True,
                                        benutzer=antragsteller, grund="KUNDE", prioritaet="HOCH",
                                        referenz="Kundenanfrage KA-2026-118", gueltig_ab=heute + timedelta(days=14),
                                        beschreibung="Befestigung der Antriebseinheit mit 3 statt 2 Schrauben; "
                                                     "Montagezeit entsprechend angepasst.")
            pos = a.stueckliste_neu.positionen.filter(komponente__artikelnummer="R-1020").first()
            if pos:
                services.position_speichern(a, komponente=pos.komponente, menge=pos.menge + 1, pos_id=pos.pk,
                                            position=pos.position, bemerkung="ECO: +1 Schraube",
                                            benutzer=antragsteller)
            elif "R-1020" in art:
                services.position_speichern(a, komponente=art["R-1020"], menge=D("3"), benutzer=antragsteller)
            ag = a.arbeitsplan_neu.arbeitsgaenge.order_by("-position").first()
            if ag:
                services.arbeitsgang_speichern(a, ag_id=ag.pk, position=ag.position, bezeichnung=ag.bezeichnung,
                                               arbeitsplatz=ag.arbeitsplatz, ruestzeit_min=ag.ruestzeit_min,
                                               stueckzeit_min=ag.stueckzeit_min + D("1.5"),
                                               lohngruppe=ag.lohngruppe, lohnart=ag.lohnart, benutzer=antragsteller)
            else:
                services.arbeitsgang_speichern(a, bezeichnung="Endmontage", stueckzeit_min=D("12"),
                                               benutzer=antragsteller)
            services.beantragen(a, benutzer=antragsteller, text="Bitte zum Monatswechsel umstellen.")
            if freigeber and freigeber != antragsteller:
                services.freigeben(a, benutzer=freigeber, text="Geprüft – Kosten und Montagezeit freigegeben.")
            angelegt += 1

        # 2) F-5000: beantragt
        titel = "Blechzuschnitt durch Laserteil ersetzen"
        if "F-5000" in art and not vorhanden(titel) and not Aenderungsantrag.objects.filter(
                artikel=art["F-5000"], status__in=Aenderungsantrag.OFFENE_STATI).exists():
            a = services.antrag_anlegen(art["F-5000"], titel, benutzer=antragsteller, grund="KOSTEN",
                                        referenz="Zeichnung LB-200 Index C",
                                        beschreibung="Basismenge 2 Stück je Fertigungslos; Blechzuschnitt wird "
                                                     "künftig als Laserteil gefertigt.")
            services.antrag_bearbeiten(a, basismenge=D("2"), benutzer=antragsteller)
            services.beantragen(a, benutzer=antragsteller)
            angelegt += 1

        # 3) H-2010: Entwurf (Arbeitsplan)
        titel = "Drehbearbeitung mit neuem Werkzeug"
        if "H-2010" in art and not vorhanden(titel) and not Aenderungsantrag.objects.filter(
                artikel=art["H-2010"], status__in=Aenderungsantrag.OFFENE_STATI).exists():
            a = services.antrag_anlegen(art["H-2010"], titel, stueckliste=False, arbeitsplan=True,
                                        benutzer=antragsteller, grund="FERTIGUNG", prioritaet="NIEDRIG",
                                        gueltig_ab_charge="CH-2027-0001",
                                        beschreibung="Vorgabezeit sinkt durch Wendeschneidplatten.")
            ag = a.arbeitsplan_neu.arbeitsgaenge.order_by("position").first()
            if ag:
                services.arbeitsgang_speichern(a, ag_id=ag.pk, position=ag.position, bezeichnung=ag.bezeichnung,
                                               arbeitsplatz=ag.arbeitsplatz, ruestzeit_min=ag.ruestzeit_min,
                                               stueckzeit_min=max(ag.stueckzeit_min - D("0.5"), D("0")),
                                               lohngruppe=ag.lohngruppe, lohnart=ag.lohnart, benutzer=antragsteller)
            angelegt += 1

        self.stdout.write(self.style.SUCCESS(
            f"Demodaten Änderungswesen bereit: {angelegt} Änderungsantrag/-anträge neu, "
            f"{Aenderungsantrag.objects.count()} insgesamt."))
