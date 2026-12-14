"""Demo-Daten für das Kunden-/Lieferantenportal (P5 E8; nur Test-/Vorführsysteme, nach erp_demodaten).
Mehrfach ausführbar: legt nur an, was noch fehlt.

* Kundenportal: „einkauf@mueller.example“ (Müller Maschinenbau, Rolle Kunde mit Buchhaltung) und
  „service@weber.example“ (Autoteile Weber, Rolle Kunde).
* Lieferantenportal: „vertrieb@schmidt.example“ (Stahlhandel Schmidt) – mit einer offenen Bestätigung, falls eine
  bestellte Bestellung dieses Lieferanten existiert – und „verkauf@becker.example“ (Normteile Becker, nur
  eingeladen, Passwort noch nicht gesetzt).

Alle Benutzer mit Passwort erhalten das Demo-Passwort ``Portal!Demo2026``. Nicht für Produktivsysteme."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.einkauf.models import Bestellung
from apps.portale import services
from apps.portale.models import Lieferantenbestaetigung, PortalBenutzer
from apps.stammdaten.models import Geschaeftspartner

DEMO_PASSWORT = "Portal!Demo2026"
BENUTZER = [
    # E-Mail, Name, Partner, Rolle, Passwort setzen
    ("einkauf@mueller.example", "Sabine Beispiel", "Müller Maschinenbau GmbH", PortalBenutzer.Rolle.KUNDE_BUCHHALTUNG, True),
    ("service@weber.example", "Jonas Weber", "Autoteile Weber AG", PortalBenutzer.Rolle.KUNDE, True),
    ("vertrieb@schmidt.example", "Karl Schmidt", "Stahlhandel Schmidt GmbH", PortalBenutzer.Rolle.LIEFERANT, True),
    ("verkauf@becker.example", "Petra Becker", "Normteile Becker KG", PortalBenutzer.Rolle.LIEFERANT, False),
]


class Command(BaseCommand):
    help = ("Legt Demo-Portalbenutzer für Kunden- und Lieferantenportal an (Demo-Passwort Portal!Demo2026) und "
            "eine offene Lieferantenbestätigung.")

    @transaction.atomic
    def handle(self, *args, **opts):
        admin = get_user_model().objects.filter(is_superuser=True).order_by("pk").first()
        neu = 0
        for email, name, partnername, rolle, mit_passwort in BENUTZER:
            partner = Geschaeftspartner.objects.filter(name=partnername).first()
            if partner is None or PortalBenutzer.objects.filter(email__iexact=email).exists():
                continue
            pb, _, _ = services.benutzer_anlegen(partner, email, name, rolle, benutzer=admin, einladen=False)
            if mit_passwort:
                services.passwort_setzen(pb, DEMO_PASSWORT)
            else:
                services.token_erzeugen(pb, PortalBenutzer.TokenArt.EINLADUNG)
            neu += 1

        lb_neu = 0
        pb = PortalBenutzer.objects.filter(email="vertrieb@schmidt.example", aktiv=True).first()
        if pb and not Lieferantenbestaetigung.objects.filter(portal_benutzer=pb).exists():
            b = (services.bestellungen_fuer(pb).filter(status__in=[Bestellung.Status.BESTELLT,
                                                                   Bestellung.Status.TEILGELIEFERT])
                 .order_by("pk").first())
            if b:
                services.bestaetigung_erfassen(pb, b, "TERMIN", liefertermin=timezone.localdate() + timedelta(days=21),
                                               auftragsnummer="AB-SCH-4711",
                                               bemerkung="Material kommt eine Woche später vom Walzwerk.")
                lb_neu = 1

        self.stdout.write(self.style.SUCCESS(
            f"Demodaten Portal bereit: {neu} Portalbenutzer neu, {lb_neu} Lieferantenbestätigung neu "
            f"({PortalBenutzer.objects.count()} Portalbenutzer insgesamt). Anmeldung unter /portal/ mit "
            f"{DEMO_PASSWORT}."))
