"""Synchronisiert vorhandene LDAP-Benutzer (Attribute, Sperrstatus, Gruppen) ohne Anmeldung – optional als Trockenlauf.

Neue Benutzer werden bewusst nicht importiert: Sie entstehen bei ihrer ersten Anmeldung.
Sicherheitsregel: Bei einem technischen LDAP-Fehler bricht der Lauf ab, bevor Benutzer deaktiviert werden.
"""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Gleicht LDAP-Benutzer mit dem Verzeichnis ab (Name/E-Mail, Sperre, Gruppenmapping). --trocken zeigt nur an."

    def add_arguments(self, parser):
        parser.add_argument("--trocken", action="store_true", help="Nur anzeigen, nichts ändern")
        parser.add_argument("--benutzer", nargs="*", help="Nur diese Benutzer (Standard: alle LDAP-Benutzer)")

    def handle(self, *args, **opt):
        if not getattr(settings, "ERP_LDAP_AKTIV", False):
            raise CommandError("LDAP ist nicht aktiv (ERP_LDAP_AKTIV=1) – nichts zu synchronisieren.")
        import ldap

        from apps.core import ldap_backend
        from apps.core.ldap_sync import (_werte, entsperren_falls_ldap, konto_gesperrt, sperren,
                                         synchronisieren)

        trocken = opt["trocken"]
        backend = ldap_backend.ErpLdapBackend()
        try:
            backend.verbindung_testen()
        except ldap.LDAPError as e:
            raise CommandError(f"LDAP nicht erreichbar ({type(e).__name__}) – Abbruch, es wurde nichts geändert.")

        benutzer = get_user_model().objects.filter(ldap_konto__isnull=False).order_by("username")
        if opt.get("benutzer"):
            benutzer = benutzer.filter(username__in=opt["benutzer"])
        praefix = "[Trockenlauf] " if trocken else ""
        zaehler = {"geprueft": 0, "geaendert": 0, "gesperrt": 0}
        for user in benutzer:
            zaehler["geprueft"] += 1
            ldap_backend._lokal.fehler = None
            daten = backend.verzeichnis_lesen(user.username)
            if getattr(ldap_backend._lokal, "fehler", None):
                raise CommandError(f"Suche nach {user.username} fehlgeschlagen ({ldap_backend._lokal.fehler}) – "
                                   "Abbruch, damit keine Benutzer irrtümlich deaktiviert werden.")
            grund = "nicht mehr im Verzeichnis" if daten is None else konto_gesperrt(daten["attrs"])
            if grund:
                if user.is_active:
                    zaehler["gesperrt"] += 1
                    self.stdout.write(f"{praefix}{user.username}: wird deaktiviert – {grund}")
                    if not trocken:
                        sperren(user, grund)
                continue
            aenderungen = []
            for feld, attr in settings.AUTH_LDAP_USER_ATTR_MAP.items():
                neu = (_werte(daten["attrs"], attr) or [None])[0]
                if neu is not None and getattr(user, feld) != neu:
                    aenderungen.append(f"{feld}: „{getattr(user, feld)}\u201c → „{neu}\u201c")
                    setattr(user, feld, neu)
            plan = synchronisieren(user, daten["dn"], daten["attrs"], daten["gruppen"], trocken=True)
            if plan["dazu"]:
                aenderungen.append("Gruppen hinzu: " + ", ".join(plan["dazu"]))
            if plan["weg"]:
                aenderungen.append("Gruppen entfernt: " + ", ".join(plan["weg"]))
            wieder_aktiv = not user.is_active and user.ldap_konto.gesperrt_durch_ldap
            if wieder_aktiv:
                aenderungen.append("wird wieder aktiviert (im Verzeichnis freigegeben)")
            if aenderungen:
                zaehler["geaendert"] += 1
                self.stdout.write(f"{praefix}{user.username}: " + "; ".join(aenderungen))
            if not trocken:
                with transaction.atomic():
                    if not user.is_active:
                        entsperren_falls_ldap(user)
                    user.save()
                    synchronisieren(user, daten["dn"], daten["attrs"], daten["gruppen"])
        self.stdout.write(self.style.SUCCESS(
            f"{praefix}{zaehler['geprueft']} LDAP-Benutzer geprüft, {zaehler['geaendert']} mit Änderungen, "
            f"{zaehler['gesperrt']} zu deaktivieren{' (nichts gespeichert)' if trocken else ''}."))
