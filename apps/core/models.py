from django.conf import settings
from django.contrib.auth.models import Group
from django.db import models

from .bankdaten import glaeubiger_id_validator

AKTIONEN = [
    ("lesen", "Lesen"),
    ("anlegen", "Anlegen"),
    ("aendern", "Ändern"),
    ("freigeben", "Freigeben"),
    ("loeschen", "Löschen"),
]
AKTION_CODES = [a for a, _ in AKTIONEN]


class Mandant(models.Model):
    """Firmenstammdaten (Phase 1: ein Mandant; Mehrmandantenfähigkeit siehe Roadmap)."""

    KONTENRAHMEN = [("SKR03", "SKR03 (Prozessgliederung)"), ("SKR04", "SKR04 (Abschlussgliederung)")]

    name = models.CharField("Firmenname", max_length=200)
    strasse = models.CharField("Straße", max_length=200, blank=True)
    plz = models.CharField("PLZ", max_length=10, blank=True)
    ort = models.CharField("Ort", max_length=100, blank=True)
    land = models.CharField("Land", max_length=2, default="DE")
    telefon = models.CharField("Telefon", max_length=50, blank=True)
    email = models.EmailField("E-Mail", blank=True)
    web = models.CharField("Website", max_length=200, blank=True)
    ust_id = models.CharField("USt-IdNr.", max_length=20, blank=True)
    steuernummer = models.CharField("Steuernummer", max_length=30, blank=True)
    handelsregister = models.CharField("Handelsregister", max_length=100, blank=True)
    geschaeftsfuehrer = models.CharField("Geschäftsführer", max_length=200, blank=True)
    bank = models.CharField("Bank", max_length=100, blank=True)
    iban = models.CharField("IBAN", max_length=34, blank=True)
    bic = models.CharField("BIC", max_length=11, blank=True)
    glaeubiger_id = models.CharField("Gläubiger-ID (SEPA-Lastschrift)", max_length=35, blank=True,
                                     validators=[glaeubiger_id_validator],
                                     help_text="Von der Deutschen Bundesbank vergeben, z. B. DE98ZZZ09999999999")
    kontenrahmen = models.CharField("Kontenrahmen", max_length=5, choices=KONTENRAHMEN, default="SKR03")

    class Meta:
        verbose_name = "Mandant / Firma"
        verbose_name_plural = "Mandanten / Firmen"

    def __str__(self):
        return self.name

    @classmethod
    def aktuell(cls):
        return cls.objects.order_by("pk").first()


class Modul(models.Model):
    """Registriertes ERP-Modul. Wird beim Migrieren aus den App-Konfigurationen synchronisiert."""

    code = models.SlugField("Code", unique=True)
    name = models.CharField("Name", max_length=100)
    beschreibung = models.TextField("Beschreibung", blank=True)
    icon = models.CharField("Icon (Bootstrap Icons)", max_length=50, blank=True)
    reihenfolge = models.PositiveIntegerField("Reihenfolge", default=100)
    url_name = models.CharField("URL-Name", max_length=100, blank=True)
    aktiv = models.BooleanField("Aktiv", default=True)
    pflicht = models.BooleanField("Pflichtmodul (nicht abschaltbar)", default=False)
    geplant = models.JSONField("Geplante Funktionen", default=list, blank=True)

    class Meta:
        verbose_name = "Modul"
        verbose_name_plural = "Module"
        ordering = ["reihenfolge", "name"]

    def __str__(self):
        return self.name


# ------------------------------------------------------------------ Rechte auf Basis von Django-Permissions
#
# Ein Modulrecht ist eine Django-``Permission`` am ContentType ``core.modul`` mit dem Codenamen
# ``modul_<modulcode>_<aktion>`` (z. B. ``modul_fibu_sepa_freigeben``). Rechte werden Gruppen
# (Berechtigungsprofilen) oder direkt Benutzern zugeordnet; wirksam ist die Vereinigung.
# Damit gibt es genau ein Rechtemodell – das von Django.

RECHT_PRAEFIX = "modul_"


def recht_codename(modul_code, aktion):
    return f"{RECHT_PRAEFIX}{modul_code}_{aktion}"


def recht_zerlegen(codename):
    """``modul_fibu_sepa_lesen`` → (``fibu_sepa``, ``lesen``); None bei fremden Permissions."""
    if not codename.startswith(RECHT_PRAEFIX):
        return None
    modul_code, _, aktion = codename[len(RECHT_PRAEFIX):].rpartition("_")
    return (modul_code, aktion) if modul_code and aktion in AKTION_CODES else None


class Rolle(Group):
    """Berechtigungsprofil = Django-Gruppe (Proxy, keine eigene Tabelle).

    Mitglieder: ``user.groups`` bzw. ``rolle.benutzer``; Rechte: ``rolle.permissions``.
    Zusatzangaben (Beschreibung, Standardprofil) liegen in ``GruppenProfil``.
    """

    class Meta:
        proxy = True
        verbose_name = "Berechtigungsprofil (Gruppe)"
        verbose_name_plural = "Berechtigungsprofile (Gruppen)"
        ordering = ["name"]

    @property
    def benutzer(self):
        return self.user_set

    @property
    def beschreibung(self):
        profil = getattr(self, "erp_profil", None)
        return profil.beschreibung if profil else ""


class GruppenProfil(models.Model):
    """ERP-Zusatzdaten einer Django-Gruppe."""

    gruppe = models.OneToOneField(Group, on_delete=models.CASCADE, primary_key=True,
                                  related_name="erp_profil", verbose_name="Gruppe")
    beschreibung = models.TextField("Beschreibung", blank=True)
    standard = models.BooleanField("Standardprofil", default=False,
                                   help_text="Vom System mitgeliefertes Profil (erp_profile legt es bei Bedarf neu an).")
    # Module, deren Rechte für diese Gruppe bereits festgelegt wurden. erp_profile ergänzt Standardrechte
    # nur für Module, die hier noch fehlen – bewusst entzogene Rechte kommen so nicht zurück.
    bekannte_module = models.JSONField("Bereits konfigurierte Module", default=list, blank=True)

    class Meta:
        verbose_name = "Gruppenprofil"
        verbose_name_plural = "Gruppenprofile"

    def __str__(self):
        return self.gruppe.name


class Nummernkreis(models.Model):
    """Lückenloser Nummernkreis. Vergabe ausschließlich über core.nummernkreise.naechste_nummer()."""

    code = models.SlugField("Code", max_length=50, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    praefix = models.CharField("Präfix", max_length=20, blank=True)
    jahresbezogen = models.BooleanField("Jahresbezogen (Neustart je Jahr)", default=True)
    stellen = models.PositiveSmallIntegerField("Stellen", default=5)
    naechste_nummer = models.PositiveIntegerField("Nächste Nummer", default=1)
    aktuelles_jahr = models.PositiveIntegerField("Aktuelles Jahr", null=True, blank=True)

    class Meta:
        verbose_name = "Nummernkreis"
        verbose_name_plural = "Nummernkreise"
        ordering = ["code"]

    def __str__(self):
        return f"{self.bezeichnung} ({self.code})"

    def formatieren(self, nummer, jahr):
        lfd = str(nummer).zfill(self.stellen)
        return f"{self.praefix}{jahr}-{lfd}" if self.jahresbezogen else f"{self.praefix}{lfd}"


class AuditLog(models.Model):
    AKTIONEN = [("anlegen", "Angelegt"), ("aendern", "Geändert"), ("loeschen", "Gelöscht"), ("zuordnung", "Zuordnung")]

    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True, db_index=True)
    benutzer = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, verbose_name="Benutzer"
    )
    benutzername = models.CharField("Benutzername", max_length=150, blank=True)
    aktion = models.CharField("Aktion", max_length=10, choices=AKTIONEN)
    app_label = models.CharField("Modul", max_length=50)
    modell = models.CharField("Objekttyp", max_length=100)
    objekt_id = models.CharField("Objekt-ID", max_length=50)
    objekt_text = models.CharField("Objekt", max_length=255, blank=True)
    aenderungen = models.JSONField("Änderungen", default=dict, blank=True)

    class Meta:
        verbose_name = "Audit-Log-Eintrag"
        verbose_name_plural = "Audit-Log"
        ordering = ["-zeitpunkt", "-pk"]
        indexes = [models.Index(fields=["app_label", "modell", "objekt_id"])]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.benutzername} {self.get_aktion_display()} {self.objekt_text}"


# ------------------------------------------------------------------ LDAP / Active Directory (Feature 4)

def dn_normalisieren(dn):
    """DN für Vergleiche vereinheitlichen: Kleinschreibung, keine Leerzeichen um Trennzeichen."""
    teile = [t.strip() for t in (dn or "").strip().split(",")]
    return ",".join("=".join(x.strip() for x in t.split("=", 1)) for t in teile if t).lower()


class LdapGruppenZuordnung(models.Model):
    """Bildet eine LDAP-/AD-Gruppe (DN) auf eine ERP-Gruppe (Berechtigungsprofil) ab."""

    ldap_gruppe = models.CharField(
        "LDAP-Gruppe (DN)", max_length=500,
        help_text="Vollständiger Distinguished Name, z. B. CN=ERP-Buchhaltung,OU=Gruppen,DC=firma,DC=local. "
                  "Groß-/Kleinschreibung und Leerzeichen nach Kommas spielen keine Rolle.")
    gruppe = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="ldap_zuordnungen",
                               verbose_name="ERP-Gruppe (Berechtigungsprofil)")
    aktiv = models.BooleanField("Aktiv", default=True,
                                help_text="Inaktive Zuordnungen werden bei der Anmeldung ignoriert.")
    bemerkung = models.CharField("Bemerkung", max_length=200, blank=True)

    class Meta:
        verbose_name = "LDAP-Gruppenzuordnung"
        verbose_name_plural = "LDAP-Gruppenzuordnungen"
        ordering = ["ldap_gruppe", "gruppe__name"]
        constraints = [models.UniqueConstraint(fields=["ldap_gruppe", "gruppe"], name="core_ldap_zuordnung_eindeutig")]

    def __str__(self):
        return f"{self.ldap_gruppe} → {self.gruppe}"

    def save(self, *args, **kwargs):
        self.ldap_gruppe = dn_normalisieren(self.ldap_gruppe)
        super().save(*args, **kwargs)


class LdapKonto(models.Model):
    """Kennzeichnet einen Benutzer als aus LDAP/AD stammend und hält den Stand der letzten Synchronisation."""

    benutzer = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True,
                                    related_name="ldap_konto", verbose_name="Benutzer")
    dn = models.CharField("Distinguished Name", max_length=500, blank=True)
    letzte_synchronisation = models.DateTimeField("Letzte Synchronisation", null=True, blank=True)
    ldap_gruppen = models.JSONField("LDAP-Gruppen (zuletzt gelesen)", default=list, blank=True)
    # IDs der ERP-Gruppen, die die Synchronisation selbst vergeben hat. Nur diese entfernt sie im Modus
    # „ergaenzen" wieder – manuell vergebene Gruppen bleiben erhalten.
    sync_gruppen = models.JSONField("Per LDAP vergebene ERP-Gruppen (IDs)", default=list, blank=True)
    gesperrt_durch_ldap = models.BooleanField(
        "Durch LDAP deaktiviert", default=False,
        help_text="Das Konto ist im Verzeichnis gesperrt/nicht mehr vorhanden; wird es dort wieder aktiviert, "
                  "gibt die nächste Anmeldung bzw. Synchronisation es automatisch frei.")

    class Meta:
        verbose_name = "LDAP-Konto"
        verbose_name_plural = "LDAP-Konten"

    def __str__(self):
        return self.dn or str(self.benutzer)


WIDGET_GROESSEN = [("klein", "Klein (1/3 Breite)"), ("mittel", "Mittel (1/2 Breite)"), ("gross", "Groß (volle Breite)")]


class DashboardLayout(models.Model):
    """Anordnung der Dashboard-Widgets – entweder persönlich (Benutzer) oder als Rollen-Standard (Gruppe).

    ``widgets`` ist eine geordnete Liste ``[{"code": "op_ueberfaellig", "groesse": "mittel"}, ...]``. Die Codes
    verweisen auf die Widget-Registry (``apps.core.widgets``); unbekannte oder nicht (mehr) berechtigte Widgets
    werden bei der Anzeige übersprungen. Eine Zeile je Benutzer bzw. Gruppe hält die Startseite bei einer
    einzigen Abfrage für das Layout.
    """

    benutzer = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE,
                                    related_name="dashboard_layout", verbose_name="Benutzer")
    gruppe = models.OneToOneField(Group, null=True, blank=True, on_delete=models.CASCADE,
                                  related_name="dashboard_layout", verbose_name="Gruppe (Rollen-Standard)")
    widgets = models.JSONField("Widgets (Reihenfolge und Größe)", default=list, blank=True)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)
    geaendert_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="Geändert von")

    class Meta:
        verbose_name = "Dashboard-Layout"
        verbose_name_plural = "Dashboard-Layouts"
        constraints = [models.CheckConstraint(
            condition=(models.Q(benutzer__isnull=False, gruppe__isnull=True)
                       | models.Q(benutzer__isnull=True, gruppe__isnull=False)),
            name="dashboardlayout_benutzer_oder_gruppe")]

    def __str__(self):
        return f"Dashboard {self.benutzer or self.gruppe}"


class Einfuehrung(models.Model):
    """Fortschritt der rollenbasierten Einführung (Onboarding, Feature 16) – eine Zeile je Benutzer.

    Die Zeile entsteht erst bei der ersten Aktion (Abhaken, Ausblenden); ohne Zeile gilt die Einführung als
    neu und wird auf der Startseite angeboten. ``erledigt`` enthält die Codes der abgehakten Schritte aus
    ``apps.core.onboarding.SCHRITTE``; welche Schritte ein Benutzer sieht, ergibt sich zur Laufzeit aus seinen
    Profilen und Rechten. Reine Bedienhilfe ohne Buchhaltungsbezug – Änderungen durch den Benutzer werden daher
    nicht ins Audit-Log geschrieben, das Zurücksetzen durch Administratoren schon.
    """

    benutzer = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="einfuehrung",
                                    verbose_name="Benutzer")
    erledigt = models.JSONField("Erledigte Schritte", default=list, blank=True)
    ausgeblendet = models.BooleanField("Übersprungen/ausgeblendet", default=False)
    gestartet_am = models.DateTimeField("Gestartet am", auto_now_add=True)
    abgeschlossen_am = models.DateTimeField("Abgeschlossen am", null=True, blank=True)
    zurueckgesetzt_am = models.DateTimeField("Zuletzt zurückgesetzt am", null=True, blank=True)
    zurueckgesetzt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                           related_name="+", verbose_name="Zurückgesetzt von")

    class Meta:
        verbose_name = "Einführung"
        verbose_name_plural = "Einführungen"

    def __str__(self):
        return f"Einführung {self.benutzer}"


# ------------------------------------------------------------------ Zwei-Faktor-Anmeldung & Passwortrichtlinie (P5 E10)
from .models_sicherheit import (Benutzersicherheit, PasswortHistorie, Sicherheitsprotokoll,  # noqa: E402,F401
                                Sicherheitsrichtlinie, Wiederherstellungscode, ZweiFaktorGeraet)

# ------------------------------------------------------------------ UI-Modernisierung: eigenes CSS
from .models_oberflaeche import EinmalToken, OberflaechenStil  # noqa: E402,F401

# ------------------------------------------------------------------ UI-Modernisierung: Fotos zu Aufträgen (Punkt 5)
from .models_anhang import Auftragsfoto  # noqa: E402,F401
