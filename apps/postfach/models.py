"""E-Mail-Postfächer für Belegversand und Belegempfang.

Ein Postfach beschreibt eine Anbindung (klassisch SMTP/IMAP oder Microsoft 365 über die Graph-API) samt
Zugangsdaten. Geheimnisse (Passwörter, Client-Secret) werden verschlüsselt gespeichert (krypto.py) oder – für
Produktivsysteme empfohlen – aus einer Umgebungsvariablen gelesen (Feld „geheimnis_env“).
"""
import os

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from .krypto import VerschluesseltesFeld


class Postfach(models.Model):
    class Anbindung(models.TextChoices):
        SMTP_IMAP = "SMTP_IMAP", "SMTP/IMAP (klassisches Postfach)"
        M365_GRAPH = "M365_GRAPH", "Microsoft 365 / Exchange Online (Graph-API, OAuth2)"

    class Sicherheit(models.TextChoices):
        SSL = "SSL", "SSL/TLS (implizit)"
        STARTTLS = "STARTTLS", "STARTTLS"
        KEINE = "KEINE", "Unverschlüsselt (nur Test/Intranet)"

    name = models.CharField("Bezeichnung", max_length=100, unique=True)
    mandant = models.ForeignKey("core.Mandant", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="postfaecher", verbose_name="Mandant",
                                help_text="Leer = aktueller Mandant")
    anbindung = models.CharField("Anbindung", max_length=12, choices=Anbindung.choices,
                                 default=Anbindung.SMTP_IMAP)
    aktiv = models.BooleanField("Aktiv", default=True)
    fuer_versand = models.BooleanField("Für Belegversand", default=True)
    fuer_empfang = models.BooleanField("Für Belegempfang (Abruf ins DMS)", default=False)
    standard = models.BooleanField("Standard-Postfach für den Versand", default=False)

    absender_adresse = models.EmailField("Absenderadresse")
    absender_name = models.CharField("Absendername", max_length=200, blank=True)
    antwort_an = models.EmailField("Antwort an (Reply-To)", blank=True)
    bcc_kopie = models.EmailField("BCC-Kopie jeder Mail an", blank=True,
                                  help_text="z. B. Ablagepostfach der Buchhaltung")

    # Klassisches Postfach
    smtp_host = models.CharField("SMTP-Server", max_length=200, blank=True)
    smtp_port = models.PositiveIntegerField("SMTP-Port", default=587)
    smtp_sicherheit = models.CharField("SMTP-Verschlüsselung", max_length=8, choices=Sicherheit.choices,
                                       default=Sicherheit.STARTTLS)
    benutzer = models.CharField("Benutzername", max_length=320, blank=True)
    passwort = VerschluesseltesFeld("Passwort", blank=True)
    imap_host = models.CharField("IMAP-Server", max_length=200, blank=True)
    imap_port = models.PositiveIntegerField("IMAP-Port", default=993)
    imap_sicherheit = models.CharField("IMAP-Verschlüsselung", max_length=8, choices=Sicherheit.choices,
                                       default=Sicherheit.SSL)
    imap_benutzer = models.CharField("IMAP-Benutzer (falls abweichend)", max_length=320, blank=True)
    imap_passwort = VerschluesseltesFeld("IMAP-Passwort (falls abweichend)", blank=True)

    # Microsoft 365 (App-Registrierung, Client-Credentials-Flow)
    tenant_id = models.CharField("Tenant-ID (Verzeichnis-ID)", max_length=100, blank=True)
    client_id = models.CharField("Client-ID (Anwendungs-ID)", max_length=100, blank=True)
    client_secret = VerschluesseltesFeld("Client-Secret", blank=True)
    graph_postfach = models.CharField("Postfach (UPN/Adresse)", max_length=320, blank=True,
                                      help_text="Leer = Absenderadresse")

    geheimnis_env = models.CharField(
        "Geheimnis aus Umgebungsvariable", max_length=100, blank=True,
        help_text="Name einer Umgebungsvariablen (z. B. ERP_MAIL_PW_RECHNUNG), die Passwort bzw. Client-Secret "
                  "enthält – hat Vorrang vor dem gespeicherten Wert.")

    # Empfang
    ordner = models.CharField("Abrufordner", max_length=200, default="INBOX",
                              help_text="IMAP z. B. INBOX, Graph z. B. Inbox oder „Posteingang/Rechnungen“")
    zielordner = models.CharField("Ordner für verarbeitete Mails", max_length=200, blank=True,
                                  help_text="Leer = nur als gelesen markieren")
    fehlerordner = models.CharField("Ordner für Mails ohne Anhang/mit Fehler", max_length=200, blank=True)
    empfang_art = models.CharField("Dokumentart der Anhänge", max_length=4, default="ER")
    absender_filter = models.CharField("Nur Absender (kommagetrennt, auch @domain)", max_length=500, blank=True)
    max_mails = models.PositiveIntegerField("Höchstens Mails je Abruf", default=50)
    timeout = models.PositiveIntegerField("Zeitlimit (Sekunden)", default=60)

    letzter_test_am = models.DateTimeField("Letzter Verbindungstest", null=True, blank=True)
    letzter_test_ok = models.BooleanField("Letzter Test erfolgreich", null=True, blank=True)
    letzter_test_meldung = models.TextField("Ergebnis letzter Test", blank=True)
    letzter_abruf_am = models.DateTimeField("Letzter Abruf", null=True, blank=True)
    erstellt_am = models.DateTimeField("Angelegt am", default=timezone.now)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "E-Mail-Postfach"
        verbose_name_plural = "E-Mail-Postfächer"
        ordering = ["-standard", "name"]
        constraints = [models.UniqueConstraint(fields=["standard"], condition=models.Q(standard=True),
                                               name="postfach_ein_standard")]

    def __str__(self):
        return f"{self.name} <{self.absender_adresse}>"

    @property
    def ist_graph(self):
        return self.anbindung == self.Anbindung.M365_GRAPH

    def geheimnis(self):
        """Passwort bzw. Client-Secret: Umgebungsvariable (falls benannt) vor gespeichertem Wert."""
        if self.geheimnis_env:
            wert = os.environ.get(self.geheimnis_env, "")
            if wert:
                return wert
        return self.client_secret if self.ist_graph else self.passwort

    def clean(self):
        fehler = {}
        if self.ist_graph:
            for feld in ("tenant_id", "client_id"):
                if not getattr(self, feld):
                    fehler[feld] = "Für Microsoft 365 erforderlich."
        else:
            if self.fuer_versand and not self.smtp_host:
                fehler["smtp_host"] = "Für den Versand ist ein SMTP-Server nötig."
            if self.fuer_empfang and not self.imap_host:
                fehler["imap_host"] = "Für den Empfang ist ein IMAP-Server nötig."
        if self.standard and not self.fuer_versand:
            fehler["standard"] = "Standard-Postfach muss für den Versand freigegeben sein."
        if self.geheimnis_env and not self.geheimnis_env.replace("_", "").isalnum():
            fehler["geheimnis_env"] = "Nur Buchstaben, Ziffern und Unterstrich."
        if fehler:
            raise ValidationError(fehler)

    def validate_constraints(self, exclude=None):
        # Das Standard-Flag wird beim Speichern exklusiv umgesetzt (siehe views._speichern),
        # deshalb hier nicht als Formularfehler melden; die DB-Constraint bleibt als Absicherung.
        super().validate_constraints(exclude={*(exclude or ()), "standard"})

    def konfig(self):
        """Laufzeit-Konfiguration für die Provider (siehe provider.base.PostfachKonfig)."""
        from .provider.base import PostfachKonfig

        geheim = self.geheimnis()
        return PostfachKonfig(
            anbindung=self.anbindung, bezeichnung=self.name, absender=self.absender_adresse,
            absender_name=self.absender_name, antwort_an=self.antwort_an,
            smtp_host=self.smtp_host, smtp_port=self.smtp_port, smtp_sicherheit=self.smtp_sicherheit,
            smtp_benutzer=self.benutzer, smtp_passwort=geheim if not self.ist_graph else "",
            imap_host=self.imap_host, imap_port=self.imap_port, imap_sicherheit=self.imap_sicherheit,
            imap_benutzer=self.imap_benutzer or self.benutzer,
            imap_passwort=(self.imap_passwort or geheim) if not self.ist_graph else "",
            tenant_id=self.tenant_id, client_id=self.client_id, client_secret=geheim if self.ist_graph else "",
            graph_postfach=self.graph_postfach or self.absender_adresse,
            ordner=self.ordner, timeout=self.timeout)

    @classmethod
    def standard_versand(cls):
        return (cls.objects.filter(aktiv=True, fuer_versand=True, standard=True).first()
                or cls.objects.filter(aktiv=True, fuer_versand=True).order_by("name").first())
