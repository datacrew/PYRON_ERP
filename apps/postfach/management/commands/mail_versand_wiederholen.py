"""Fehlgeschlagene E-Mail-Sendungen mit vorübergehendem Fehler erneut versuchen (für systemd-Timer/Docker).

    python manage.py mail_versand_wiederholen [--max-versuche 3] [--wartezeit 10] [--trocken]
"""
from django.core.management.base import BaseCommand

from apps.postfach import versand


class Command(BaseCommand):
    help = "Wiederholt fehlgeschlagene E-Mail-Sendungen (nur vorübergehende Fehler, begrenzte Anzahl Versuche)."

    def add_arguments(self, parser):
        parser.add_argument("--max-versuche", type=int, default=3, help="Höchstzahl Versuche je Sendung (Std. 3)")
        parser.add_argument("--wartezeit", type=int, default=10,
                            help="Minuten seit dem letzten Versuch, bevor erneut gesendet wird (Std. 10)")
        parser.add_argument("--trocken", action="store_true", help="Nur anzeigen, nichts senden")

    def handle(self, *args, **opt):
        offen = versand.offene_wiederholungen(opt["max_versuche"], opt["wartezeit"])
        if opt["trocken"]:
            for v in offen:
                self.stdout.write(f"würde wiederholen: {v.get_belegart_display()} {v.belegnummer} → {v.an} "
                                  f"(Versuch {v.versuch}: {v.fehler[:80]})")
            self.stdout.write(f"{offen.count()} Sendung(en) offen.")
            return
        neu = versand.automatisch_wiederholen(opt["max_versuche"], opt["wartezeit"])
        ok = sum(1 for v in neu if v.status == v.Status.GESENDET)
        for v in neu:
            self.stdout.write(f"{v.get_belegart_display()} {v.belegnummer} → {v.an}: {v.get_status_display()}"
                              f"{' – ' + v.fehler[:120] if v.fehler else ''}")
        self.stdout.write(self.style.SUCCESS(f"{len(neu)} Wiederholung(en), davon {ok} erfolgreich."))
