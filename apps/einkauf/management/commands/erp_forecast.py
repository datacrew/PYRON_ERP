"""Prognoselauf: Verbrauchsprognosen und Bestellvorschläge berechnen (Forecasting, Feature 12).

    python manage.py erp_forecast                        # alle Artikel, sofort
    python manage.py erp_forecast --artikel R-1010 R-1020
    python manage.py erp_forecast --hintergrund          # als Hintergrundauftrag in die Job-Queue
Offene (unbearbeitete) Vorschläge werden ersetzt; geänderte und kürzlich verworfene bleiben unberührt.
"""
from django.core.management.base import BaseCommand, CommandError

from apps.stammdaten.models import Artikel


class Command(BaseCommand):
    help = "Berechnet Verbrauchsprognosen und Bestellvorschläge (Disposition)."

    def add_arguments(self, parser):
        parser.add_argument("--artikel", nargs="+", help="Nur diese Artikelnummern rechnen")
        parser.add_argument("--hintergrund", action="store_true", help="Als Hintergrundauftrag einreihen")

    def handle(self, *args, artikel=None, hintergrund=False, **options):
        from apps.einkauf import disposition
        from apps.einkauf.models import Prognoselauf

        ids = None
        if artikel:
            gefunden = dict(Artikel.objects.filter(artikelnummer__in=artikel).values_list("artikelnummer", "pk"))
            fehlend = sorted(set(artikel) - set(gefunden))
            if fehlend:
                raise CommandError(f"Unbekannte Artikelnummer(n): {', '.join(fehlend)}")
            ids = list(gefunden.values())
        if hintergrund:
            from apps.jobs.models import Zeitplan
            from apps.jobs.queue import einreihen

            # Ohne Benutzer gilt der Lauf als Systemlauf; dafür wird der (ggf. inaktive) Standard-Zeitplan verknüpft.
            zeitplan = Zeitplan.objects.filter(typ="einkauf.prognoselauf").order_by("pk").first()
            if zeitplan is None:
                from apps.jobs.queue import standard_zeitplaene_anlegen

                standard_zeitplaene_anlegen()
                zeitplan = Zeitplan.objects.filter(typ="einkauf.prognoselauf").order_by("pk").first()
            job, neu = einreihen("einkauf.prognoselauf", {"artikel": ids or []}, titel="Prognoselauf (Kommando)",
                                 eindeutig="einkauf.prognoselauf", zeitplan=zeitplan)
            self.stdout.write(self.style.SUCCESS(
                f"Hintergrundauftrag #{job.pk} {'eingereiht' if neu else 'läuft bereits'}."))
            return
        lauf = disposition.lauf(artikel_ids=ids, quelle=Prognoselauf.Quelle.BEFEHL,
                                fortschritt=lambda p, t="": self.stdout.write(f"  {p:3d} % {t}") if options.get(
                                    "verbosity", 1) > 1 else None)
        self.stdout.write(self.style.SUCCESS(f"{lauf.meldung} Dauer {lauf.dauer_sekunden} s."))
