"""Misst Antwortzeit (p50/p95) und Query-Anzahl der wichtigsten Seiten/Endpunkte.

Beispiel (Lastdaten-DB):
    POSTGRES_DB=erp_last python manage.py erp_performance_messen --wiederholungen 20 --json vorher.json

Die Ausgabe ist eine Markdown-Tabelle für docs/PERFORMANCE.md. Gemessen wird prozessintern (Django-Test-Client)
als Superuser; Netzwerk/Proxy sind nicht enthalten.
"""
import json

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.test import Client
from django.test.utils import override_settings

from apps.core.performance import MESSPUNKTE, budget_ok, messen


class Command(BaseCommand):
    help = "Misst p50/p95-Antwortzeiten und Query-Anzahl der wichtigsten Seiten (Markdown-Ausgabe)."

    def add_arguments(self, parser):
        parser.add_argument("--wiederholungen", type=int, default=20)
        parser.add_argument("--benutzer", default="", help="Benutzername (Standard: erster aktiver Superuser)")
        parser.add_argument("--json", dest="json_datei", default="", help="Ergebnisse zusätzlich als JSON-Datei speichern")
        parser.add_argument("--nur", default="", help="Nur Messpunkte, deren Bezeichnung diesen Text enthält")

    def handle(self, *args, wiederholungen, benutzer, json_datei, nur, **opts):
        User = get_user_model()
        user = (User.objects.filter(username=benutzer).first() if benutzer
                else User.objects.filter(is_superuser=True, is_active=True).order_by("pk").first())
        if not user:
            raise CommandError("Kein Benutzer für die Messung gefunden (Superuser anlegen oder --benutzer angeben).")
        from apps.belege.models import Beleg

        beleg = (Beleg.objects.filter(nummer__startswith="LAST-").order_by("pk").first()
                 or Beleg.objects.order_by("pk").first())
        client = Client()
        client.force_login(user)
        ergebnisse = []
        # Test-Client benötigt „testserver“ in ALLOWED_HOSTS; Debug-Toolbar würde die Messung verfälschen
        with override_settings(ALLOWED_HOSTS=["*"], DEBUG_TOOLBAR_CONFIG={"SHOW_TOOLBAR_CALLBACK": lambda r: False}):
            for name, url, art in MESSPUNKTE:
                if nur and nur.lower() not in name.lower():
                    continue
                if "{beleg}" in url:
                    if not beleg:
                        continue
                    url = url.format(beleg=beleg.pk)
                e = messen(client, url, wiederholungen=wiederholungen)
                e.update(name=name, url=url, art=art, ok=budget_ok(art, e))
                ergebnisse.append(e)
                self.stderr.write(f"  {name}: {e['p95']:.0f} ms p95, {e['queries']} Queries")
        self.stdout.write(f"Datenbank: {settings.DATABASES['default']['NAME']} · Benutzer: {user.username} · "
                          f"{wiederholungen} Wiederholungen je Messpunkt\n")
        self.stdout.write("| Seite / Endpunkt | Art | Status | Queries | p50 (ms) | p95 (ms) | Budget |")
        self.stdout.write("|---|---|---:|---:|---:|---:|---|")
        for e in ergebnisse:
            self.stdout.write(f"| {e['name']} | {e['art']} | {e['status']} | {e['queries']} | {e['p50']:.0f} | "
                              f"{e['p95']:.0f} | {'✅' if e['ok'] else '❌'} |")
        if json_datei:
            with open(json_datei, "w", encoding="utf-8") as f:
                json.dump(ergebnisse, f, ensure_ascii=False, indent=2)
