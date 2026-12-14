"""Zwei-Faktor-Anmeldung & Passwortrichtlinie (P5 E10) – Datenmodell im Modul Core.

* ``Sicherheitsrichtlinie``: genau ein Datensatz (pk=1) mit Passwortrichtlinie, Sperre nach Fehlversuchen und
  2FA-Pflicht (Superuser und/oder Gruppen, Übergangsfrist). Startwerte kommen aus den Einstellungen
  (``ERP_PASSWORT_*``, ``ERP_ANMELDUNG_*``, ``ERP_2FA_*``), danach pflegt die Verwaltung sie in der Oberfläche.
* ``Benutzersicherheit``: Zustand je Benutzer (Fehlversuche, Sperre, Passwortalter, Beginn der 2FA-Pflicht).
* ``PasswortHistorie``: die letzten Passwort-Hashes (keine Wiederverwendung der letzten N Passwörter).
* ``ZweiFaktorGeraet``: TOTP-Authenticator; das Geheimnis liegt nur verschlüsselt (Fernet, Schlüssel per HKDF aus
  ``ERP_2FA_SCHLUESSEL`` bzw. ``SECRET_KEY``) in der Datenbank.
* ``Wiederherstellungscode``: einmalig verwendbare Codes, nur als gesalzener SHA-256 gespeichert.
* ``Sicherheitsprotokoll``: unveränderliches Protokoll (append-only per PostgreSQL-Trigger) mit Hash-Kette.
"""
from django.conf import settings
from django.contrib.auth.models import Group
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


class Sicherheitsrichtlinie(models.Model):
    passwort_min_laenge = models.PositiveSmallIntegerField(
        "Mindestlänge Passwort", default=12, validators=[MinValueValidator(8), MaxValueValidator(128)])
    passwort_zeichenklassen = models.PositiveSmallIntegerField(
        "Mindestanzahl Zeichenklassen", default=3, validators=[MinValueValidator(1), MaxValueValidator(4)],
        help_text="Aus Kleinbuchstaben, Großbuchstaben, Ziffern und Sonderzeichen.")
    passwort_historie = models.PositiveSmallIntegerField(
        "Passwort-Historie", default=5, validators=[MaxValueValidator(24)],
        help_text="Die letzten N Passwörter dürfen nicht wiederverwendet werden (0 = aus).")
    passwort_max_alter_tage = models.PositiveSmallIntegerField(
        "Maximales Passwortalter (Tage)", default=0, validators=[MaxValueValidator(3650)],
        help_text="Nach Ablauf muss das Passwort bei der Anmeldung geändert werden (0 = kein Ablauf, Empfehlung "
                  "von BSI und NIST: nur bei Verdacht auf Kompromittierung wechseln).")
    sperre_fehlversuche = models.PositiveSmallIntegerField(
        "Sperre nach Fehlversuchen", default=5, validators=[MinValueValidator(3), MaxValueValidator(50)],
        help_text="Fehlgeschlagene Anmeldungen in Folge (Passwort oder zweiter Faktor) bis zur Sperre.")
    sperre_minuten = models.PositiveSmallIntegerField(
        "Sperrdauer (Minuten)", default=15, validators=[MinValueValidator(1), MaxValueValidator(1440)])
    zwei_faktor_superuser = models.BooleanField("2FA-Pflicht für Systemadministratoren", default=True)
    zwei_faktor_gruppen = models.ManyToManyField(
        Group, blank=True, related_name="+", verbose_name="2FA-Pflicht für Gruppen",
        help_text="Mitglieder dieser Berechtigungsprofile müssen die Zwei-Faktor-Anmeldung einrichten.")
    zwei_faktor_frist_tage = models.PositiveSmallIntegerField(
        "Übergangsfrist 2FA (Tage)", default=14, validators=[MaxValueValidator(365)],
        help_text="Ab der ersten Anmeldung mit Pflicht; danach ist nur noch die Einrichtung möglich (0 = sofort).")
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)
    geaendert_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                      verbose_name="Geändert von")

    class Meta:
        verbose_name = "Sicherheitsrichtlinie"
        verbose_name_plural = "Sicherheitsrichtlinie"

    def __str__(self):
        return "Sicherheitsrichtlinie"


class Benutzersicherheit(models.Model):
    benutzer = models.OneToOneField(BENUTZER, on_delete=models.CASCADE, primary_key=True,
                                    related_name="erp_sicherheit", verbose_name="Benutzer")
    passwort_geaendert_am = models.DateTimeField("Passwort geändert am", null=True, blank=True)
    muss_passwort_aendern = models.BooleanField("Passwortwechsel bei nächster Anmeldung", default=False)
    fehlversuche = models.PositiveSmallIntegerField("Fehlversuche in Folge", default=0)
    letzter_fehlversuch = models.DateTimeField("Letzter Fehlversuch", null=True, blank=True)
    gesperrt_bis = models.DateTimeField("Gesperrt bis", null=True, blank=True)
    zwei_faktor_pflicht_seit = models.DateTimeField(
        "2FA-Pflicht seit", null=True, blank=True, help_text="Beginn der Übergangsfrist (erste Anmeldung mit Pflicht).")
    letzte_anmeldung_ip = models.GenericIPAddressField("Letzte Anmeldung von IP", null=True, blank=True)

    class Meta:
        verbose_name = "Benutzersicherheit"
        verbose_name_plural = "Benutzersicherheit"

    def __str__(self):
        return f"Sicherheit {self.benutzer_id}"

    @property
    def gesperrt(self):
        return bool(self.gesperrt_bis and self.gesperrt_bis > timezone.now())


class PasswortHistorie(models.Model):
    benutzer = models.ForeignKey(BENUTZER, on_delete=models.CASCADE, related_name="erp_passwort_historie",
                                 verbose_name="Benutzer")
    passwort_hash = models.CharField("Passwort-Hash", max_length=256)
    erstellt_am = models.DateTimeField("Gesetzt am", default=timezone.now)

    class Meta:
        verbose_name = "Passwort-Historie"
        verbose_name_plural = "Passwort-Historie"
        ordering = ["-erstellt_am", "-pk"]


class ZweiFaktorGeraet(models.Model):
    benutzer = models.ForeignKey(BENUTZER, on_delete=models.CASCADE, related_name="erp_zwei_faktor_geraete",
                                 verbose_name="Benutzer")
    name = models.CharField("Bezeichnung", max_length=80, default="Authenticator-App")
    geheimnis = models.TextField("TOTP-Geheimnis (verschlüsselt)", editable=False)
    erstellt_am = models.DateTimeField("Angelegt am", default=timezone.now)
    bestaetigt_am = models.DateTimeField("Eingerichtet am", null=True, blank=True)
    zuletzt_benutzt_am = models.DateTimeField("Zuletzt benutzt", null=True, blank=True)
    letzter_zeitschritt = models.BigIntegerField("Letzter Zeitschritt", default=0,
                                                 help_text="Schutz gegen Wiederverwendung eines Codes.")

    class Meta:
        verbose_name = "Zwei-Faktor-Gerät"
        verbose_name_plural = "Zwei-Faktor-Geräte"
        ordering = ["erstellt_am", "pk"]

    def __str__(self):
        return self.name


class Wiederherstellungscode(models.Model):
    benutzer = models.ForeignKey(BENUTZER, on_delete=models.CASCADE, related_name="erp_wiederherstellungscodes",
                                 verbose_name="Benutzer")
    salz = models.CharField("Salz", max_length=32)
    code_hash = models.CharField("Code-Hash (SHA-256)", max_length=64)
    erstellt_am = models.DateTimeField("Erzeugt am", default=timezone.now)
    benutzt_am = models.DateTimeField("Verwendet am", null=True, blank=True)

    class Meta:
        verbose_name = "Wiederherstellungscode"
        verbose_name_plural = "Wiederherstellungscodes"
        ordering = ["pk"]


class Sicherheitsprotokoll(models.Model):
    class Ereignis(models.TextChoices):
        ANMELDUNG = "ANMELDUNG", "Anmeldung"
        ABMELDUNG = "ABMELDUNG", "Abmeldung"
        FEHLVERSUCH = "FEHLVERSUCH", "Anmeldung fehlgeschlagen"
        BLOCKIERT = "BLOCKIERT", "Anmeldung blockiert (Konto gesperrt)"
        SPERRE = "SPERRE", "Automatisch gesperrt (Fehlversuche)"
        ENTSPERRT = "ENTSPERRT", "Sperre aufgehoben"
        ZF_OK = "ZF_OK", "Zweiter Faktor bestätigt"
        ZF_FEHLER = "ZF_FEHLER", "Zweiter Faktor falsch"
        ZF_EINGERICHTET = "ZF_EINGER", "2FA-Gerät eingerichtet"
        ZF_ENTFERNT = "ZF_ENTF", "2FA-Gerät entfernt"
        ZF_RESET = "ZF_RESET", "2FA durch Verwaltung zurückgesetzt"
        CODE_BENUTZT = "CODE_BENUTZT", "Wiederherstellungscode verwendet"
        CODES_NEU = "CODES_NEU", "Wiederherstellungscodes neu erzeugt"
        PW_GEAENDERT = "PW_GEAENDERT", "Passwort geändert"
        PW_GESETZT = "PW_GESETZT", "Passwort durch Verwaltung gesetzt"
        PW_ERZWUNGEN = "PW_ERZWUNGEN", "Passwortwechsel angeordnet"
        PW_ABGELAUFEN = "PW_ABGELAUF", "Passwort abgelaufen"
        ZF_FRIST = "ZF_FRIST", "2FA-Übergangsfrist abgelaufen"
        API_ABGELEHNT = "API_ABGEL", "API-Anmeldung abgelehnt"
        TOKEN = "TOKEN", "API-Token abgerufen"
        RICHTLINIE = "RICHTLINIE", "Sicherheitsrichtlinie geändert"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now, db_index=True)
    ereignis = models.CharField("Ereignis", max_length=12, choices=Ereignis.choices)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                 verbose_name="Benutzer")
    benutzername = models.CharField("Benutzername", max_length=150, blank=True, db_index=True)
    ausgefuehrt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+", verbose_name="Ausgeführt von")
    ausgefuehrt_von_name = models.CharField("Ausgeführt von (Name)", max_length=150, blank=True)
    anmeldeweg = models.CharField("Anmeldeweg", max_length=20, blank=True)
    ip = models.GenericIPAddressField("IP-Adresse", null=True, blank=True)
    user_agent = models.CharField("Browser", max_length=200, blank=True)
    text = models.CharField("Text", max_length=500, blank=True)
    vorgaenger_hash = models.CharField("Hash Vorgänger", max_length=64, blank=True)
    hash = models.CharField("Hash (SHA-256)", max_length=64, unique=True)

    class Meta:
        verbose_name = "Sicherheitsprotokoll"
        verbose_name_plural = "Sicherheitsprotokoll"
        ordering = ["-zeitpunkt", "-pk"]
        indexes = [models.Index(fields=["ereignis", "zeitpunkt"], name="core_sichprot_ereignis")]

    def __str__(self):
        return f"{timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M} {self.get_ereignis_display()} {self.benutzername}"
