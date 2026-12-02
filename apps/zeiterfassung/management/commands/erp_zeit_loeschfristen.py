"""Löschfristen für personenbezogene Zeitdaten anwenden (laut aktiver Betriebsvereinbarung) – Alternative zum
Zeitplan: ``python manage.py erp_zeit_loeschfristen [--trocken]``."""
from django.core.management.base import BaseCommand, CommandError

from apps.zeiterfassung import services
from apps.zeiterfassung.models import ZeitFehler


class Command(BaseCommand):
    help = "Löscht Zeitdaten nach Ablauf der Aufbewahrungsfristen der aktiven Betriebsvereinbarung."

    def add_arguments(self, parser):
        parser.add_argument("--trocken", action="store_true", help="Nur zählen, nichts löschen")

    def handle(self, *args, **opt):
        try:
            erg = services.loeschlauf(trocken=opt["trocken"])
        except ZeitFehler as exc:
            raise CommandError(str(exc)) from exc
        anzahl = erg if opt["trocken"] else erg.anzahl
        text = ", ".join(f"{k}: {v}" for k, v in anzahl.items()) or "keine Fristen hinterlegt"
        self.stdout.write(self.style.SUCCESS(("Trockenlauf – würde löschen: " if opt["trocken"] else "Gelöscht: ")
                                             + text))
