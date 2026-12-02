"""ArbZG-Prüflauf – Alternative zum Zeitplan der Job-Queue, z. B. per Cron/systemd-Timer:
``python manage.py erp_arbzg_pruefen [--von JJJJ-MM-TT] [--bis JJJJ-MM-TT]``."""
from datetime import date

from django.core.management.base import BaseCommand, CommandError

from apps.zeiterfassung import services
from apps.zeiterfassung.models import ZeitFehler


class Command(BaseCommand):
    help = "Prüft die Stempelzeiten auf Verstöße gegen das Arbeitszeitgesetz und gleicht die Befunde ab."

    def add_arguments(self, parser):
        parser.add_argument("--von", type=date.fromisoformat, help="Beginn (Standard: heute minus "
                                                                   "ERP_ZEIT_PRUEFUNG_TAGE)")
        parser.add_argument("--bis", type=date.fromisoformat, help="Ende (Standard: heute)")

    def handle(self, *args, **opt):
        try:
            lauf = services.pruefung_ausfuehren(opt.get("von"), opt.get("bis"))
        except ZeitFehler as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(
            f"ArbZG-Prüfung {lauf.von:%d.%m.%Y}–{lauf.bis:%d.%m.%Y}: {lauf.tage} Arbeitstag(e), {lauf.neu} neu, "
            f"{lauf.entfallen} entfallen."))
