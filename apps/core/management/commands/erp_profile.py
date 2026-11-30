"""Vordefinierte Berechtigungsprofile (Gruppen) anlegen bzw. ergänzen – idempotent.

    python manage.py erp_profile                 # fehlende Profile/Module ergänzen
    python manage.py erp_profile --zuruecksetzen # Rechte der Standardprofile auf Vorgabe zurücksetzen
"""
from django.core.management.base import BaseCommand

from apps.core.profile import PROFILE, profile_anlegen
from apps.core.registry import module_synchronisieren


class Command(BaseCommand):
    help = "Legt die Standard-Berechtigungsprofile (Django-Gruppen) an bzw. ergänzt fehlende Modulrechte."

    def add_arguments(self, parser):
        parser.add_argument("--zuruecksetzen", action="store_true",
                            help="Rechte der Standardprofile vollständig auf die Vorgabe zurücksetzen "
                                 "(Mitglieder bleiben erhalten, eigene Profile unverändert).")

    def handle(self, *args, **opt):
        module_synchronisieren()
        neu, ergaenzt = profile_anlegen(zuruecksetzen=opt["zuruecksetzen"])
        art = "zurückgesetzt" if opt["zuruecksetzen"] else "ergänzt"
        self.stdout.write(self.style.SUCCESS(
            f"Standardprofile bereit: {len(PROFILE)} Profile, {neu} neu angelegt, {ergaenzt} {art}."))
