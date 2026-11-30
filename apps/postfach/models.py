"""E-Mail-Postfächer für Belegversand und Belegempfang.

Ein Postfach beschreibt eine Anbindung (klassisch SMTP/IMAP oder Microsoft 365 über die Graph-API) samt
Zugangsdaten. Geheimnisse (Passwörter, Client-Secret) werden verschlüsselt gespeichert (krypto.py) oder – für
Produktivsysteme empfohlen – aus einer Umgebungsvariablen gelesen (Feld „geheimnis_env“).
"""
import os

from django.conf import settings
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


# ====================================================================== Belegversand

BELEGARTEN = [
    ("ANGEBOT", "Angebot"), ("AUFTRAG", "Auftragsbestätigung"), ("LIEFERSCHEIN", "Lieferschein"),
    ("RECHNUNG", "Rechnung"), ("GUTSCHRIFT", "Gutschrift"), ("ANFRAGE", "Anfrage (Einkauf)"),
    ("BESTELLUNG", "Bestellung (Einkauf)"), ("WARENEINGANG", "Wareneingangsbeleg"), ("MAHNUNG", "Mahnung"),
]


class EmailVorlage(models.Model):
    """Betreff und Text je Belegart. Platzhalter in Django-Template-Syntax, z. B. {{ nummer }}."""

    belegart = models.CharField("Belegart", max_length=20, choices=BELEGARTEN, unique=True, null=True, blank=True,
                                help_text="Leer = Rückfallvorlage für alle Belegarten ohne eigene Vorlage")
    betreff = models.CharField("Betreff", max_length=250)
    text = models.TextField("Text")
    postfach = models.ForeignKey(Postfach, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                 verbose_name="Absender-Postfach", help_text="Leer = Standard-Postfach")
    cc = models.CharField("CC (immer)", max_length=500, blank=True, help_text="Mehrere Adressen mit Komma trennen")
    bcc = models.CharField("BCC (immer)", max_length=500, blank=True)
    aktiv = models.BooleanField("Aktiv", default=True)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "E-Mail-Vorlage"
        verbose_name_plural = "E-Mail-Vorlagen"
        ordering = ["belegart"]

    def __str__(self):
        return self.get_belegart_display() if self.belegart else "Rückfallvorlage (alle Belegarten)"

    def clean(self):
        from .versand import PLATZHALTER, VorlageFehler, rendern

        beispiel = {k: f"[{k}]" for k in PLATZHALTER}
        fehler = {}
        for feld in ("betreff", "text"):
            try:
                rendern(getattr(self, feld), beispiel)
            except VorlageFehler as exc:
                fehler[feld] = str(exc)
        if fehler:
            raise ValidationError(fehler)

    @classmethod
    def fuer(cls, belegart):
        return (cls.objects.filter(aktiv=True, belegart=belegart).first()
                or cls.objects.filter(aktiv=True, belegart__isnull=True).first())


class Versand(models.Model):
    """Versandprotokoll – ein Datensatz je Zustellversuch.

    Unveränderbar (DB-Trigger, Migration 0003): Löschen ist verboten; einzig der Übergang WARTET → GESENDET/FEHLER
    (Status, Fehlertext, Zeitpunkt, Message-ID des Servers) ist erlaubt. Ein Wiederholversuch erzeugt einen neuen
    Datensatz mit Verweis auf den fehlgeschlagenen Vorgänger, sodass die Historie vollständig erhalten bleibt.
    """

    class Status(models.TextChoices):
        WARTET = "WARTET", "Wird gesendet"
        GESENDET = "GESENDET", "Gesendet"
        FEHLER = "FEHLER", "Fehler"

    erstellt_am = models.DateTimeField("Zeitpunkt", default=timezone.now, db_index=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                 verbose_name="Benutzer")
    benutzer_name = models.CharField("Benutzer (Name)", max_length=150, blank=True)
    postfach = models.ForeignKey(Postfach, on_delete=models.PROTECT, related_name="versendungen",
                                 verbose_name="Postfach")
    absender = models.CharField("Absender", max_length=254)
    objekt_typ = models.ForeignKey("contenttypes.ContentType", on_delete=models.PROTECT, verbose_name="Objekttyp")
    objekt_id = models.PositiveBigIntegerField("Objekt-ID")
    belegart = models.CharField("Belegart", max_length=20, choices=BELEGARTEN)
    belegnummer = models.CharField("Belegnummer", max_length=60)
    partner = models.ForeignKey("stammdaten.Geschaeftspartner", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="email_versendungen", verbose_name="Geschäftspartner")
    an = models.TextField("An")
    cc = models.TextField("CC", blank=True)
    bcc = models.TextField("BCC", blank=True)
    betreff = models.CharField("Betreff", max_length=250)
    text = models.TextField("Text")
    anhaenge = models.JSONField("Anhänge", default=list, blank=True,
                                help_text="[{name, groesse, sha256}] – Prüfsummen der versendeten Dateien")
    message_id = models.CharField("Message-ID", max_length=250, unique=True)
    sammelversand = models.CharField("Sammelversand", max_length=60, blank=True, db_index=True,
                                     help_text="z. B. Nummer des Mahnlaufs")
    wiederholung_von = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT,
                                            related_name="wiederholung", verbose_name="Wiederholung von")
    versuch = models.PositiveSmallIntegerField("Versuch", default=1)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.WARTET, db_index=True)
    fehler = models.TextField("Fehlermeldung", blank=True)
    voruebergehend = models.BooleanField("Vorübergehender Fehler", default=False,
                                         help_text="Automatischer Wiederholversuch sinnvoll")
    gesendet_am = models.DateTimeField("Gesendet am", null=True, blank=True)

    class Meta:
        verbose_name = "E-Mail-Versand"
        verbose_name_plural = "Versandprotokoll"
        ordering = ["-erstellt_am", "-pk"]
        indexes = [models.Index(fields=["objekt_typ", "objekt_id"], name="postfach_versand_objekt")]

    def __str__(self):
        return f"{self.get_belegart_display()} {self.belegnummer} → {self.an} ({self.get_status_display()})"

    @property
    def wiederholbar(self):
        return self.status == self.Status.FEHLER and not Versand.objects.filter(wiederholung_von=self).exists()

    def empfaenger(self):
        return [a for a in (self.an + "," + self.cc).split(",") if a.strip()]
