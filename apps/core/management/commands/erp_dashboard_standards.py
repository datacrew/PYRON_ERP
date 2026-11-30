"""Rollen-Standard-Dashboards für die vordefinierten Profile anlegen – idempotent (Feature 14).

    python manage.py erp_dashboard_standards                 # fehlende Rollen-Standards anlegen
    python manage.py erp_dashboard_standards --zuruecksetzen # Rollen-Standards der Profile auf Vorschlag setzen
"""
from django.core.management.base import BaseCommand

from apps.core.profile import PROFIL_DASHBOARDS, dashboard_standards_anlegen


class Command(BaseCommand):
    help = "Legt Rollen-Standard-Dashboards für die Standardprofile an (bestehende bleiben unverändert)."

    def add_arguments(self, parser):
        parser.add_argument("--zuruecksetzen", action="store_true",
                            help="Rollen-Standards der Standardprofile auf den Vorschlag zurücksetzen "
                                 "(persönliche Dashboards der Benutzer bleiben unverändert).")

    def handle(self, *args, **opt):
        anzahl = dashboard_standards_anlegen(zuruecksetzen=opt["zuruecksetzen"])
        art = "gesetzt" if opt["zuruecksetzen"] else "neu angelegt"
        self.stdout.write(self.style.SUCCESS(
            f"Dashboard-Standards bereit: {len(PROFIL_DASHBOARDS)} Profile, {anzahl} Rollen-Standards {art}."))
