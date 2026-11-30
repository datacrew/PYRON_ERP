"""Leert den ERP-Cache (Rechte/Menü, Oberflächen-Stammdaten, Dashboard-Kennzahlen).

Nötig z. B. nach Rechteänderungen direkt in der Datenbank (ohne Django) oder nach einem Restore.
Belege, Buchungen und Archiv liegen nie im Cache – sie sind von diesem Befehl nicht betroffen.
"""
from django.conf import settings
from django.core.management.base import BaseCommand

from apps.core.cache import alles_leeren


class Command(BaseCommand):
    help = "Leert den ERP-Cache (Rechte, Menü, Stammdaten-Lookups, Kennzahlen)."

    def handle(self, *args, **options):
        alles_leeren()
        self.stdout.write(self.style.SUCCESS(f"Cache geleert (Backend: {settings.ERP_CACHE_BACKEND})."))
