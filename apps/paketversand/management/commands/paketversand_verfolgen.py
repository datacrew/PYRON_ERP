"""Sendungsverfolgung für alle offenen Paketsendungen abrufen (für Cron, z. B. stündlich).

    python manage.py paketversand_verfolgen
    python manage.py paketversand_verfolgen --limit 100
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Ruft die Sendungsverfolgung aller offenen Paketsendungen bei den Versanddienstleistern ab."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=500, help="Höchstens so viele Sendungen je Lauf (Standard 500)")

    def handle(self, *args, limit=500, **options):
        from apps.paketversand.services import verfolgen_alle

        ok, fehler = verfolgen_alle(limit=limit)
        for f in fehler:
            self.stderr.write(f"  Fehler: {f}")
        self.stdout.write(self.style.SUCCESS(f"{ok} Sendung(en) aktualisiert, {len(fehler)} Fehler."))
