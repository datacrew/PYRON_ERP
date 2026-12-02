"""Fristen der Freigabestufen prüfen (Eskalation/Erinnerung) – Alternative zum Zeitplan der Job-Queue, z. B. per
Cron/systemd-Timer: ``python manage.py erp_workflow_fristen``."""
from django.core.management.base import BaseCommand

from apps.workflows import services


class Command(BaseCommand):
    help = "Eskaliert überfällige Freigabestufen bzw. erinnert die Genehmiger (je Stufe einmal)."

    def handle(self, *args, **options):
        erg = services.fristen_pruefen()
        self.stdout.write(self.style.SUCCESS(
            f"Workflow-Fristen geprüft: {erg['eskaliert']} eskaliert, {erg['erinnert']} erinnert."))
