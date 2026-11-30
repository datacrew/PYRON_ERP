"""Verbindungstest für die LDAP-/AD-Anmeldung (Feature 4) – gibt nie Passwörter aus."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.models import Rolle


class Command(BaseCommand):
    help = "Prüft die LDAP-/Active-Directory-Verbindung (Dienstkonto-Bind) und optional einen Benutzer samt Gruppenmapping."

    def add_arguments(self, parser):
        parser.add_argument("--benutzer", help="Benutzername (z. B. sAMAccountName), der im Verzeichnis gesucht wird")

    def handle(self, *args, **opt):
        if not getattr(settings, "ERP_LDAP_AKTIV", False):
            raise CommandError("LDAP ist nicht aktiv (ERP_LDAP_AKTIV=1 und ERP_LDAP_SERVER_URI setzen). "
                               "Es gilt ausschließlich die lokale Anmeldung.")
        import ldap

        from apps.core import ldap_backend
        from apps.core.ldap_sync import konto_gesperrt, pflichtgruppe_fehlt, ziel_gruppen

        suche = getattr(settings, "AUTH_LDAP_USER_SEARCH", None)
        self.stdout.write("Konfiguration:")
        for titel, wert in [
            ("Server", settings.AUTH_LDAP_SERVER_URI),
            ("StartTLS", "ja" if settings.AUTH_LDAP_START_TLS else "nein"),
            ("Zertifikatsprüfung", "ja" if settings.ERP_LDAP_ZERTIFIKAT_PRUEFEN else "NEIN (nur für Tests)"),
            ("Timeout", f"{settings.ERP_LDAP_TIMEOUT} s"),
            ("Dienstkonto", settings.AUTH_LDAP_BIND_DN or "anonym"),
            ("Passwort Dienstkonto", "gesetzt" if settings.AUTH_LDAP_BIND_PASSWORD else "nicht gesetzt"),
            ("Benutzersuche", f"{suche.base_dn} {suche.filterstr}" if suche else
             getattr(settings, "AUTH_LDAP_USER_DN_TEMPLATE", "")),
            ("Gruppen", f"{settings.ERP_LDAP_GRUPPEN_TYP}, Modus {settings.ERP_LDAP_GRUPPEN_MODUS}"),
        ]:
            self.stdout.write(f"  {titel:<22} {wert}")

        backend = ldap_backend.ErpLdapBackend()
        try:
            dauer = backend.verbindung_testen()
        except ldap.LDAPError as e:
            info = e.args[0] if e.args and isinstance(e.args[0], dict) else {}
            raise CommandError(f"Verbindung/Bind fehlgeschlagen: {type(e).__name__} – "
                               f"{info.get('desc', '')} {info.get('info', '')}".strip())
        self.stdout.write(self.style.SUCCESS(f"Verbindung und Bind erfolgreich ({dauer:.2f} s)."))

        if not opt.get("benutzer"):
            return
        ldap_backend._lokal.fehler = None
        daten = backend.verzeichnis_lesen(opt["benutzer"])
        if getattr(ldap_backend._lokal, "fehler", None):
            raise CommandError(f"Suche fehlgeschlagen: {ldap_backend._lokal.fehler}")
        if daten is None:
            raise CommandError(f"Benutzer „{opt['benutzer']}\u201c wurde im Verzeichnis nicht gefunden.")
        from apps.core.ldap_sync import _werte

        attrs = daten["attrs"]
        self.stdout.write(f"Benutzer gefunden: {daten['dn']}")
        for feld, attr in settings.AUTH_LDAP_USER_ATTR_MAP.items():
            self.stdout.write(f"  {feld:<12} ({attr}): {', '.join(_werte(attrs, attr)) or '–'}")
        gesperrt = konto_gesperrt(attrs)
        self.stdout.write(f"  Kontostatus: {gesperrt or 'aktiv'}")
        self.stdout.write(f"  LDAP-Gruppen ({len(daten['gruppen'])}):")
        for dn in daten["gruppen"]:
            self.stdout.write(f"    {dn}")
        namen = sorted(Rolle.objects.filter(pk__in=ziel_gruppen(daten["gruppen"])).values_list("name", flat=True))
        self.stdout.write(f"  ERP-Gruppen laut Mapping: {', '.join(namen) or 'keine'}")
        if pflichtgruppe_fehlt(daten["gruppen"]):
            self.stdout.write(self.style.WARNING("  Nicht Mitglied der Pflichtgruppe – Anmeldung würde abgelehnt."))
        elif gesperrt:
            self.stdout.write(self.style.WARNING("  Konto gesperrt – Anmeldung würde abgelehnt."))
        else:
            self.stdout.write(self.style.SUCCESS("  Anmeldung mit gültigem Passwort wäre möglich."))
