"""Arbeitet die DMS-Warteschlange ab (Status „Neu“): Trennung, Texterkennung, Belegerkennung."""
from django.core.management.base import BaseCommand

from apps.core.sperre import advisory_sperre
from apps.dms import verarbeitung as V


class Command(BaseCommand):
    help = "Verarbeitet wartende DMS-Dokumente (OCR/Erkennung). Ohne Celery – z. B. per systemd-Timer."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=None, help="Höchstens N Dokumente verarbeiten.")

    def handle(self, *args, limit=None, **opts):
        # Nie parallel zum gleichen Ablauf im Job-Worker bzw. einem zweiten Timer-Lauf (Advisory-Lock)
        with advisory_sperre("dms_verarbeiten") as erhalten:
            if not erhalten:
                self.stdout.write("DMS-Warteschlange wird bereits verarbeitet (Timer oder Hintergrundauftrag) "
                                  "– übersprungen.")
                return
            self._abarbeiten(limit)

    def _abarbeiten(self, limit):
        wartend = V.warteschlange().count()
        ok, fehler = V.warteschlange_abarbeiten(limit=limit)
        self.stdout.write(self.style.SUCCESS(
            f"DMS-Warteschlange: {ok} verarbeitet, {fehler} mit Fehler, {max(wartend - ok - fehler, 0)} noch offen."))
