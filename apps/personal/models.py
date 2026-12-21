"""Datenmodell Personalstammdaten und Vertragsverläufe (P6 C1).

* ``Personalakte`` – 1:1 zum Mitarbeiterstamm (``stammdaten.Mitarbeiter``, Personalnummer kommt von dort) mit den
  persönlichen Stammdaten. Änderungen werden mit Vorher/Nachher im Personalprotokoll festgehalten.
* ``Vertragsstand`` – historisierter Vertrags-/Entgeltstand mit „gültig ab" und Quelle der Änderung. Ein Stand gilt
  bis zum Tag vor dem nächsten wirksamen Stand (``gültig bis`` wird abgeleitet, nie gespeichert). Freigegebene
  Stände sind unveränderlich (Datenbank-Trigger mit Prüfsumme); Korrekturen sind neue Stände mit Verweis auf den
  ersetzten Stand – so bleibt auch nachvollziehbar, welcher Stand zu welchem Zeitpunkt bekannt war.
* ``Personalunterlage`` – Datei unveränderlich (SHA-256), Fristen- und Aufbewahrungsverwaltung.
* ``Personalprotokoll`` – unveränderliches Änderungsprotokoll mit Hash-Kette.
* ``Team``, ``Arbeitszeitmodell``, ``Lohngruppe`` – Grunddaten.
"""
import os
from decimal import Decimal

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


class PersonalFehler(Exception):
    """Fachlicher Fehler im Personalmodul (wird dem Benutzer angezeigt)."""


class _PersonalSpeicher(FileSystemStorage):
    """Personalunterlagen unter MEDIA_ROOT/personal – nie direkt vom Webserver, nur über die rechtegeprüfte Ansicht
    ausgeliefert (Pfad zur Laufzeit, damit geänderte Einstellungen in Tests greifen)."""

    @property
    def base_location(self):
        return os.path.join(str(settings.MEDIA_ROOT), "personal")

    @property
    def location(self):
        return os.path.abspath(self.base_location)


def _speicher():
    return _PersonalSpeicher()


# ------------------------------------------------------------------ Grunddaten

class Team(models.Model):
    code = models.CharField("Code", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    leitung = models.ForeignKey("stammdaten.Mitarbeiter", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+", verbose_name="Teamleitung")
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Team"
        verbose_name_plural = "Teams"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.bezeichnung}"


class Arbeitszeitmodell(models.Model):
    code = models.CharField("Code", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    wochenstunden = models.DecimalField("Regelarbeitszeit (h/Woche)", max_digits=5, decimal_places=2,
                                        validators=[MinValueValidator(0), MaxValueValidator(60)])
    arbeitstage = models.DecimalField("Arbeitstage je Woche", max_digits=3, decimal_places=1, default=Decimal("5"),
                                      validators=[MinValueValidator(0), MaxValueValidator(7)])
    urlaubstage = models.PositiveSmallIntegerField("Urlaubstage je Jahr", default=30)
    schichtmodell = models.ForeignKey("stammdaten.Schichtmodell", null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="+", verbose_name="Schichtmodell")
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Arbeitszeitmodell"
        verbose_name_plural = "Arbeitszeitmodelle"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.bezeichnung} ({self.wochenstunden:g} h)"


class Lohngruppe(models.Model):
    code = models.CharField("Code", max_length=20, unique=True,
                            help_text="Wird beim Abgleich in das Feld „Lohngruppe“ des Mitarbeiterstamms übernommen.")
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    richtwert = models.DecimalField("Richtwert Stundenlohn (€/h)", max_digits=8, decimal_places=2, null=True,
                                    blank=True, help_text="Optionaler Orientierungswert, z. B. aus dem Tarif.")
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Lohngruppe"
        verbose_name_plural = "Lohngruppen"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.bezeichnung}"


# ------------------------------------------------------------------ Personalakte

class Personalakte(models.Model):
    mitarbeiter = models.OneToOneField("stammdaten.Mitarbeiter", on_delete=models.PROTECT,
                                       related_name="personalakte", verbose_name="Mitarbeiter")
    geburtsdatum = models.DateField("Geburtsdatum", null=True, blank=True)
    strasse = models.CharField("Straße und Hausnummer", max_length=120, blank=True)
    plz = models.CharField("PLZ", max_length=10, blank=True)
    ort = models.CharField("Ort", max_length=80, blank=True)
    land = models.CharField("Land", max_length=2, default="DE")
    telefon = models.CharField("Telefon (privat)", max_length=40, blank=True)
    email = models.EmailField("E-Mail (privat)", blank=True)
    notfallkontakt = models.CharField("Notfallkontakt", max_length=200, blank=True)
    bemerkung = models.TextField("Bemerkung", blank=True)
    angelegt_am = models.DateTimeField("Angelegt am", auto_now_add=True)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Personalakte"
        verbose_name_plural = "Personalakten"
        ordering = ["mitarbeiter__personalnummer"]

    def __str__(self):
        return str(self.mitarbeiter)


STAMMFELDER = ["geburtsdatum", "strasse", "plz", "ort", "land", "telefon", "email", "notfallkontakt", "bemerkung"]


# ------------------------------------------------------------------ Vertragsstand (historisiert)

class Vertragsstand(models.Model):
    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"

    class Art(models.TextChoices):
        EINTRITT = "EINTRITT", "Eintritt / Erstvertrag"
        AENDERUNG = "AENDERUNG", "Vertragsänderung"
        ENTGELT = "ENTGELT", "Entgeltänderung"
        VERSETZUNG = "VERSETZUNG", "Team-/Kostenstellenwechsel"
        VERLAENGERUNG = "VERLAENGERUNG", "Verlängerung der Befristung"
        AUSTRITT = "AUSTRITT", "Austritt"
        KORREKTUR = "KORREKTUR", "Korrektur eines Stands"

    class Quelle(models.TextChoices):
        ARBEITSVERTRAG = "ARBEITSVERTRAG", "Arbeitsvertrag"
        AENDERUNGSVERTRAG = "AENDERUNGSVERTRAG", "Änderungsvertrag / Zusatzvereinbarung"
        TARIF = "TARIF", "Tarifvertrag / Tariferhöhung"
        BETRIEBSVEREINBARUNG = "BETRIEBSVEREINBARUNG", "Betriebsvereinbarung"
        GESETZ = "GESETZ", "Gesetzliche Änderung (z. B. Mindestlohn)"
        KUENDIGUNG = "KUENDIGUNG", "Kündigung / Aufhebungsvertrag"
        KORREKTUR = "KORREKTUR", "Korrektur (Erfassungsfehler)"
        UEBERNAHME = "UEBERNAHME", "Übernahme aus Altdaten"
        SONSTIGE = "SONSTIGE", "Sonstige"

    class Beschaeftigungsart(models.TextChoices):
        VOLLZEIT = "VOLLZEIT", "Vollzeit"
        TEILZEIT = "TEILZEIT", "Teilzeit"
        MINIJOB = "MINIJOB", "Geringfügig beschäftigt"
        AUSZUBILDENDER = "AUSZUBILDENDER", "Auszubildende/r"
        WERKSTUDENT = "WERKSTUDENT", "Werkstudent/in"
        PRAKTIKANT = "PRAKTIKANT", "Praktikant/in"
        AUSHILFE = "AUSHILFE", "Aushilfe"

    class Entgeltart(models.TextChoices):
        STUNDENLOHN = "STUNDENLOHN", "Stundenlohn"
        MONATSGEHALT = "MONATSGEHALT", "Monatsgehalt"

    # Beschäftigungsarten, für die der gesetzliche Mindestlohn regelmäßig nicht gilt (§ 22 MiLoG) – nur Hinweis
    OHNE_MINDESTLOHN = {Beschaeftigungsart.AUSZUBILDENDER, Beschaeftigungsart.PRAKTIKANT}

    akte = models.ForeignKey(Personalakte, on_delete=models.PROTECT, related_name="vertragsstaende",
                             verbose_name="Personalakte")
    nummer = models.CharField("Vorgangsnummer", max_length=30, unique=True, null=True, blank=True)
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.ENTWURF)
    gueltig_ab = models.DateField("Gültig ab")
    art = models.CharField("Art der Änderung", max_length=14, choices=Art.choices, default=Art.AENDERUNG)
    quelle = models.CharField("Quelle der Änderung", max_length=22, choices=Quelle.choices,
                              default=Quelle.ARBEITSVERTRAG)
    quelle_text = models.CharField("Beleg / Referenz", max_length=200, blank=True,
                                   help_text="z. B. „Änderungsvertrag vom 01.03.2027“ oder Aktenzeichen")
    beschaeftigungsart = models.CharField("Beschäftigungsart", max_length=16, choices=Beschaeftigungsart.choices,
                                          default=Beschaeftigungsart.VOLLZEIT)
    eintritt = models.DateField("Eintritt")
    austritt = models.DateField("Austritt", null=True, blank=True)
    befristet_bis = models.DateField("Befristet bis", null=True, blank=True)
    probezeit_bis = models.DateField("Probezeit bis", null=True, blank=True)
    wochenstunden = models.DecimalField("Wochenarbeitszeit (h)", max_digits=5, decimal_places=2,
                                        validators=[MinValueValidator(0), MaxValueValidator(60)])
    arbeitszeitmodell = models.ForeignKey(Arbeitszeitmodell, null=True, blank=True, on_delete=models.PROTECT,
                                          related_name="+", verbose_name="Arbeitszeitmodell")
    team = models.ForeignKey(Team, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                             verbose_name="Team")
    kostenstelle = models.ForeignKey("kalkulation.Kostenstelle", null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", verbose_name="Kostenstelle")
    taetigkeit = models.CharField("Tätigkeit / Funktion", max_length=100, blank=True)
    lohngruppe = models.ForeignKey(Lohngruppe, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                   verbose_name="Lohngruppe")
    entgeltart = models.CharField("Entgeltart", max_length=12, choices=Entgeltart.choices,
                                  default=Entgeltart.STUNDENLOHN)
    stundenlohn = models.DecimalField("Stundenlohn (€/h)", max_digits=8, decimal_places=2, null=True, blank=True,
                                      validators=[MinValueValidator(0)])
    monatsgehalt = models.DecimalField("Monatsgehalt brutto (€)", max_digits=10, decimal_places=2, null=True,
                                       blank=True, validators=[MinValueValidator(0)])
    mindestlohn_begruendung = models.CharField(
        "Begründung Mindestlohn-Unterschreitung", max_length=300, blank=True,
        help_text="Nur nötig, wenn der effektive Stundenlohn unter dem gesetzlichen Mindestlohn liegt "
                  "(z. B. Ausnahme nach § 22 MiLoG).")
    bemerkung = models.TextField("Bemerkung", blank=True)
    korrektur_von = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="korrekturen", verbose_name="Korrigiert Stand")
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    freigegeben_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    freigegeben_am = models.DateTimeField("Freigegeben am", null=True, blank=True)
    pruefsumme = models.CharField("Prüfsumme", max_length=64, blank=True)

    class Meta:
        verbose_name = "Vertragsstand"
        verbose_name_plural = "Vertragsstände"
        ordering = ["akte", "-gueltig_ab", "-freigegeben_am", "-pk"]
        indexes = [models.Index(fields=["akte", "status", "gueltig_ab"], name="personal_stand_akte_ab")]
        constraints = [
            models.CheckConstraint(condition=models.Q(austritt__isnull=True) | models.Q(austritt__gte=models.F("eintritt")),
                                   name="personal_stand_austritt_nach_eintritt"),
            models.CheckConstraint(condition=models.Q(status="ENTWURF") | (models.Q(nummer__isnull=False)
                                                                          & ~models.Q(pruefsumme="")),
                                   name="personal_stand_freigabe_vollstaendig"),
        ]

    def __str__(self):
        return f"{self.nummer or 'Entwurf'} – {self.akte.mitarbeiter.name} ab {self.gueltig_ab:%d.%m.%Y}"

    @property
    def ist_freigegeben(self):
        return self.status == self.Status.FREIGEGEBEN

    @property
    def effektiver_stundenlohn(self):
        """Stundenlohn bzw. Monatsgehalt / (Wochenstunden × 13/3) – Grundlage der Mindestlohnprüfung."""
        if self.entgeltart == self.Entgeltart.STUNDENLOHN:
            return self.stundenlohn
        if self.monatsgehalt is None or not self.wochenstunden:
            return None
        return (self.monatsgehalt / (self.wochenstunden * Decimal(13) / Decimal(3))).quantize(Decimal("0.01"))

    @property
    def unter_mindestlohn(self):
        wert = self.effektiver_stundenlohn
        return wert is not None and wert < settings.ERP_MINDESTLOHN


# Felder, die ein Vertragsstand fachlich festhält (Formular, Vorgänger-Übernahme, Prüfsumme)
VERTRAGSFELDER = ["gueltig_ab", "art", "quelle", "quelle_text", "beschaeftigungsart", "eintritt", "austritt",
                  "befristet_bis", "probezeit_bis", "wochenstunden", "arbeitszeitmodell", "team", "kostenstelle",
                  "taetigkeit", "bemerkung"]
ENTGELTFELDER = ["lohngruppe", "entgeltart", "stundenlohn", "monatsgehalt", "mindestlohn_begruendung"]


# ------------------------------------------------------------------ Personalunterlagen

class Personalunterlage(models.Model):
    class Kategorie(models.TextChoices):
        VERTRAG = "VERTRAG", "Arbeitsvertrag / Änderungsvertrag"
        PERSONALBOGEN = "PERSONALBOGEN", "Personalbogen"
        BESCHEINIGUNG = "BESCHEINIGUNG", "Bescheinigung / Nachweis"
        QUALIFIKATION = "QUALIFIKATION", "Zeugnis / Qualifikation"
        AUFENTHALT = "AUFENTHALT", "Aufenthalts-/Arbeitserlaubnis"
        ABMAHNUNG = "ABMAHNUNG", "Abmahnung"
        KORRESPONDENZ = "KORRESPONDENZ", "Schriftverkehr"
        SONSTIGES = "SONSTIGES", "Sonstiges"

    akte = models.ForeignKey(Personalakte, on_delete=models.PROTECT, related_name="unterlagen",
                             verbose_name="Personalakte")
    nummer = models.CharField("Nummer", max_length=30, unique=True)
    kategorie = models.CharField("Kategorie", max_length=14, choices=Kategorie.choices)
    titel = models.CharField("Titel", max_length=150)
    datei = models.FileField("Datei", upload_to="%Y/", storage=_speicher, max_length=255)
    dateiname = models.CharField("Dateiname", max_length=255)
    mime = models.CharField("MIME-Typ", max_length=100, blank=True)
    groesse = models.PositiveBigIntegerField("Größe (Byte)", default=0)
    sha256 = models.CharField("SHA-256", max_length=64)
    frist = models.DateField("Frist / Ablaufdatum", null=True, blank=True,
                             help_text="z. B. Ablauf einer Arbeitserlaubnis oder Wiedervorlage")
    frist_erledigt = models.BooleanField("Frist erledigt", default=False)
    aufbewahren_bis = models.DateField("Aufbewahren bis", null=True, blank=True,
                                       help_text="Leer = unbefristet. Löschen ist erst nach Ablauf möglich; die Frist "
                                                 "kann nicht in die Vergangenheit gesetzt werden.")
    fuer_mitarbeiter = models.BooleanField("Im Mitarbeiterbereich sichtbar", default=False,
                                           help_text="Der Mitarbeiter sieht die Unterlage unter „Meine Personaldaten“.")
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)
    hochgeladen_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    hochgeladen_am = models.DateTimeField("Hochgeladen am", default=timezone.now)

    class Meta:
        verbose_name = "Personalunterlage"
        verbose_name_plural = "Personalunterlagen"
        ordering = ["-hochgeladen_am", "-pk"]

    def __str__(self):
        return f"{self.nummer} {self.titel}"


UNTERLAGE_AENDERBAR = ["frist", "frist_erledigt", "aufbewahren_bis", "fuer_mitarbeiter", "bemerkung"]


# ------------------------------------------------------------------ Änderungsprotokoll (Hash-Kette)

class Personalprotokoll(models.Model):
    class Aktion(models.TextChoices):
        AKTE_ANGELEGT = "AKTE_ANGELEGT", "Personalakte angelegt"
        AKTE_GEAENDERT = "AKTE_GEAENDERT", "Stammdaten geändert"
        ENTWURF = "ENTWURF", "Vertragsstand als Entwurf gespeichert"
        ENTWURF_GELOESCHT = "ENTWURF_GELOESCHT", "Entwurf gelöscht"
        FREIGEGEBEN = "FREIGEGEBEN", "Vertragsstand freigegeben"
        ABGLEICH = "ABGLEICH", "Mitarbeiterstamm abgeglichen"
        UNTERLAGE_NEU = "UNTERLAGE_NEU", "Unterlage hochgeladen"
        UNTERLAGE_GEAENDERT = "UNTERLAGE_GEAENDERT", "Unterlage geändert"
        UNTERLAGE_ABGERUFEN = "UNTERLAGE_ABGERUFEN", "Unterlage abgerufen"
        UNTERLAGE_GELOESCHT = "UNTERLAGE_GELOESCHT", "Unterlage gelöscht"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now, db_index=True)
    akte = models.ForeignKey(Personalakte, on_delete=models.PROTECT, related_name="protokoll",
                             verbose_name="Personalakte")
    aktion = models.CharField("Aktion", max_length=20, choices=Aktion.choices)
    objekt = models.CharField("Objekt", max_length=60, blank=True)
    vorher = models.JSONField("Vorher", default=dict, blank=True)
    nachher = models.JSONField("Nachher", default=dict, blank=True)
    grund = models.CharField("Grund", max_length=300, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    benutzername = models.CharField("Benutzername", max_length=150, blank=True)
    vorgaenger_pruefsumme = models.CharField("Prüfsumme Vorgänger", max_length=64, blank=True)
    pruefsumme = models.CharField("Prüfsumme", max_length=64)

    class Meta:
        verbose_name = "Personalprotokoll"
        verbose_name_plural = "Änderungsprotokoll Personal"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M} {self.get_aktion_display()}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise PersonalFehler("Das Personalprotokoll ist unveränderlich.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PersonalFehler("Das Personalprotokoll ist unveränderlich.")
