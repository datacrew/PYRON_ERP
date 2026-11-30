"""Einführung (Onboarding, Feature 16) für mehrere Benutzer zurücksetzen – z. B. nach neuen Hilfeinhalten.

    python manage.py erp_einfuehrung_zuruecksetzen --benutzer mmeier --benutzer hschulz
    python manage.py erp_einfuehrung_zuruecksetzen --gruppe Buchhaltung
    python manage.py erp_einfuehrung_zuruecksetzen --alle
    python manage.py erp_einfuehrung_zuruecksetzen --alle --nur-anzeigen    # nur auflisten, nichts ändern

Jeder Reset wird im Audit-Log vermerkt (Benutzer „System“).
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.core import onboarding


class Command(BaseCommand):
    help = "Setzt die Einführung ausgewählter Benutzer zurück; sie erscheint dann wieder auf deren Startseite."

    def add_arguments(self, parser):
        parser.add_argument("--benutzer", action="append", default=[], metavar="NAME",
                            help="Benutzername (mehrfach möglich).")
        parser.add_argument("--gruppe", action="append", default=[], metavar="NAME",
                            help="Alle aktiven Mitglieder dieser Gruppe bzw. dieses Profils (mehrfach möglich).")
        parser.add_argument("--alle", action="store_true", help="Alle aktiven Benutzer.")
        parser.add_argument("--nur-anzeigen", action="store_true", help="Betroffene Benutzer nur auflisten.")

    def handle(self, *args, **opt):
        User = get_user_model()
        if not (opt["benutzer"] or opt["gruppe"] or opt["alle"]):
            raise CommandError("Bitte --benutzer NAME, --gruppe NAME oder --alle angeben.")
        qs = User.objects.filter(is_active=True)
        if not opt["alle"]:
            from django.db.models import Q

            qs = qs.filter(Q(username__in=opt["benutzer"]) | Q(groups__name__in=opt["gruppe"])).distinct()
            unbekannt = set(opt["benutzer"]) - set(qs.values_list("username", flat=True))
            if unbekannt:
                raise CommandError(f"Unbekannte oder inaktive Benutzer: {', '.join(sorted(unbekannt))}")
        benutzer = list(qs.order_by("username"))
        for b in benutzer:
            if not opt["nur_anzeigen"]:
                onboarding.zuruecksetzen(b, None)
            self.stdout.write(f"  {b.username}")
        art = "würden zurückgesetzt" if opt["nur_anzeigen"] else "zurückgesetzt"
        self.stdout.write(self.style.SUCCESS(f"Einführung für {len(benutzer)} Benutzer {art}."))
