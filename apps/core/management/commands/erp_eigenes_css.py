"""Eigenes CSS auf dem Server ein-/ausschalten (Notabschaltung, falls die Oberfläche unbedienbar ist)."""
from django.core.management.base import BaseCommand

from apps.core import oberflaeche
from apps.core.models import OberflaechenStil


class Command(BaseCommand):
    help = "Eigenes CSS anzeigen, ausschalten (--aus) oder einschalten (--an)."

    def add_arguments(self, parser):
        gruppe = parser.add_mutually_exclusive_group()
        gruppe.add_argument("--aus", action="store_true", help="eigenes CSS ausschalten")
        gruppe.add_argument("--an", action="store_true", help="eigenes CSS einschalten")

    def handle(self, *args, aus=False, an=False, **opts):
        obj = OberflaechenStil.laden()
        if aus or an:
            obj.aktiv = bool(an)
            obj.save()
            oberflaeche.cache_leeren()
        self.stdout.write(f"Eigenes CSS: {'aktiv' if obj.aktiv else 'aus'} ({len(obj.css)} Zeichen)"
                          + ("" if oberflaeche.funktion_aktiv() else " – Funktion per ERP_EIGENES_CSS=0 abgeschaltet"))
