"""Übernimmt die gesetzlichen Feiertage eines Jahres in den Betriebskalender (Kapazitätsplanung, Feature 8).

    python manage.py erp_feiertage                 # laufendes und nächstes Jahr, Land aus ERP_FEIERTAGE_LAND
    python manage.py erp_feiertage --jahr 2028 --land BW
Vorhandene Einträge bleiben unverändert (idempotent).
"""
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.produktion.kalender import LAENDER, feiertage_uebernehmen


class Command(BaseCommand):
    help = "Legt gesetzliche Feiertage (Standard: Bayern) im Betriebskalender an."

    def add_arguments(self, parser):
        parser.add_argument("--jahr", type=int, action="append", help="Jahr (mehrfach möglich)")
        parser.add_argument("--land", default=None, help=f"Bundesland: {', '.join(LAENDER)}")

    def handle(self, *args, jahr=None, land=None, **options):
        jahre = jahr or [timezone.localdate().year, timezone.localdate().year + 1]
        for j in jahre:
            try:
                n = feiertage_uebernehmen(j, land)
            except ValueError as exc:
                raise CommandError(str(exc)) from exc
            self.stdout.write(self.style.SUCCESS(f"{j}: {n} Feiertag(e) neu im Betriebskalender."))
