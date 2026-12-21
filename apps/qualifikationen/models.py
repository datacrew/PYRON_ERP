"""Datenmodell Qualifikationsmatrix und Unterweisungen (P6 C2).

* ``Qualifikation`` – Katalog: Qualifikationen, Pflichtunterweisungen und Berechtigungen (z. B. Staplerschein) mit
  Standard-Gültigkeit in Monaten (leer = unbefristet) und Vorlauf für Ablaufhinweise.
* ``Anforderung`` – welche Qualifikation ein Arbeitsplatz verlangt (Pflicht oder empfohlen, Mindestanzahl gültig
  qualifizierter Personen für die anonyme Abdeckungsanzeige).
* ``Nachweis`` – Qualifikation einer Person mit Gültigkeitszeitraum. Freigegebene Nachweise sind unveränderlich
  (Datenbank-Trigger mit Prüfsumme); Korrektur und Widerruf sind neue Nachweise mit Verweis auf den betroffenen –
  so bleiben historische Nachweise und Gültigkeitszeiträume vollständig nachvollziehbar.
* ``Schulung`` / ``Teilnahme`` – Planung und Dokumentation von Schulungen und Unterweisungen. Mit dem Abschluss
  („durchgeführt") entstehen für erfolgreiche Teilnehmende freigegebene Nachweise; Schulung und Teilnehmerliste
  sind danach unveränderlich.
* ``Qualifikationsprotokoll`` – unveränderliches Protokoll mit Hash-Kette.

Abgrenzung: Prüfmittel (Kalibrierung) und Instandhaltung (Wartung) betreffen Geräte, nicht Personen – dort gibt es
keine Überschneidung. Zeugnisse können zusätzlich als Personalunterlage (Kategorie „Zeugnis / Qualifikation“, C1)
abgelegt werden; der Nachweis hier ist die maßgebliche, fristüberwachte Angabe.
"""
import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


class QualifikationFehler(Exception):
    """Fachlicher Fehler im Qualifikationsmodul (wird dem Benutzer angezeigt)."""


class _NachweisSpeicher(FileSystemStorage):
    """Nachweisdateien unter MEDIA_ROOT/qualifikationen – nur über die rechtegeprüfte Ansicht ausgeliefert."""

    @property
    def base_location(self):
        return os.path.join(str(settings.MEDIA_ROOT), "qualifikationen")

    @property
    def location(self):
        return os.path.abspath(self.base_location)


def _speicher():
    return _NachweisSpeicher()


# ------------------------------------------------------------------ Katalog und Anforderungen

class Qualifikation(models.Model):
    class Art(models.TextChoices):
        QUALIFIKATION = "QUALIFIKATION", "Qualifikation / Schulung"
        UNTERWEISUNG = "UNTERWEISUNG", "Pflichtunterweisung"
        BERECHTIGUNG = "BERECHTIGUNG", "Berechtigung / Fahrausweis"

    code = models.CharField("Code", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=120)
    art = models.CharField("Art", max_length=14, choices=Art.choices, default=Art.QUALIFIKATION)
    gueltigkeit_monate = models.PositiveSmallIntegerField(
        "Gültigkeit (Monate)", null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(240)],
        help_text="Standard-Gültigkeit eines Nachweises ab Erwerb, z. B. 12 für die jährliche Unterweisung. "
                  "Leer = unbefristet.")
    vorlauf_tage = models.PositiveSmallIntegerField(
        "Vorlauf für Hinweise (Tage)", default=60, validators=[MaxValueValidator(730)],
        help_text="So viele Tage vor Ablauf gilt ein Nachweis als „läuft ab“ und erscheint in der Verlängerungsplanung.")
    beschreibung = models.TextField("Beschreibung / Inhalt", blank=True)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Qualifikation"
        verbose_name_plural = "Qualifikationen"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.bezeichnung}"


class Anforderung(models.Model):
    arbeitsplatz = models.ForeignKey("stammdaten.Arbeitsplatz", on_delete=models.CASCADE,
                                     related_name="qualifikationsanforderungen", verbose_name="Arbeitsplatz")
    qualifikation = models.ForeignKey(Qualifikation, on_delete=models.PROTECT, related_name="anforderungen",
                                      verbose_name="Qualifikation")
    pflicht = models.BooleanField("Pflicht", default=True,
                                  help_text="Pflicht = ohne gültigen Nachweis darf niemand dort arbeiten; sonst "
                                            "„empfohlen“ (nur informativ).")
    mindestanzahl = models.PositiveSmallIntegerField(
        "Mindestanzahl qualifizierter Personen", default=1, validators=[MaxValueValidator(99)],
        help_text="Für die Abdeckungsanzeige: so viele Personen sollen gültig qualifiziert sein (Vertretung).")
    bemerkung = models.CharField("Bemerkung", max_length=200, blank=True)

    class Meta:
        verbose_name = "Anforderung"
        verbose_name_plural = "Anforderungen je Arbeitsplatz"
        ordering = ["arbeitsplatz__code", "qualifikation__code"]
        constraints = [models.UniqueConstraint(fields=["arbeitsplatz", "qualifikation"],
                                               name="qualifikationen_anforderung_eindeutig")]

    def __str__(self):
        return f"{self.arbeitsplatz.code}: {self.qualifikation.bezeichnung}"


# ------------------------------------------------------------------ Schulungen und Unterweisungen

class Schulung(models.Model):
    class Status(models.TextChoices):
        GEPLANT = "GEPLANT", "Geplant"
        DURCHGEFUEHRT = "DURCHGEFUEHRT", "Durchgeführt"
        ABGESAGT = "ABGESAGT", "Abgesagt"

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    qualifikation = models.ForeignKey(Qualifikation, on_delete=models.PROTECT, related_name="schulungen",
                                      verbose_name="Qualifikation / Unterweisung")
    titel = models.CharField("Titel", max_length=150)
    termin = models.DateField("Termin")
    dauer_stunden = models.DecimalField("Dauer (h)", max_digits=5, decimal_places=2, null=True, blank=True,
                                        validators=[MinValueValidator(0)])
    ort = models.CharField("Ort", max_length=100, blank=True)
    referent = models.CharField("Referent/in bzw. Unterweisende/r", max_length=100, blank=True)
    inhalt = models.TextField("Inhalt / Themen", blank=True,
                              help_text="Für Unterweisungen: behandelte Gefährdungen und Schutzmaßnahmen – wird mit "
                                        "dem Abschluss festgeschrieben.")
    status = models.CharField("Status", max_length=14, choices=Status.choices, default=Status.GEPLANT)
    abgeschlossen_am = models.DateTimeField("Abgeschlossen am", null=True, blank=True)
    abgeschlossen_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    bemerkung = models.TextField("Bemerkung", blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)

    class Meta:
        verbose_name = "Schulung / Unterweisung"
        verbose_name_plural = "Schulungen und Unterweisungen"
        ordering = ["-termin", "-pk"]

    def __str__(self):
        return f"{self.nummer} {self.titel}"

    @property
    def offen(self):
        return self.status == self.Status.GEPLANT


SCHULUNGSFELDER = ["qualifikation", "titel", "termin", "dauer_stunden", "ort", "referent", "inhalt", "bemerkung"]


class Teilnahme(models.Model):
    class Ergebnis(models.TextChoices):
        ANGEMELDET = "ANGEMELDET", "Angemeldet"
        ERFOLGREICH = "ERFOLGREICH", "Teilgenommen / bestanden"
        NICHT_BESTANDEN = "NICHT_BESTANDEN", "Teilgenommen, nicht bestanden"
        NICHT_ERSCHIENEN = "NICHT_ERSCHIENEN", "Nicht erschienen"

    schulung = models.ForeignKey(Schulung, on_delete=models.CASCADE, related_name="teilnahmen",
                                 verbose_name="Schulung")
    mitarbeiter = models.ForeignKey("stammdaten.Mitarbeiter", on_delete=models.PROTECT,
                                    related_name="schulungsteilnahmen", verbose_name="Mitarbeiter")
    ergebnis = models.CharField("Ergebnis", max_length=16, choices=Ergebnis.choices, default=Ergebnis.ANGEMELDET)
    nachweis = models.OneToOneField("Nachweis", null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="teilnahme", verbose_name="Erzeugter Nachweis")
    bemerkung = models.CharField("Bemerkung", max_length=200, blank=True)

    class Meta:
        verbose_name = "Teilnahme"
        verbose_name_plural = "Teilnahmen"
        ordering = ["schulung", "mitarbeiter__nachname", "mitarbeiter__vorname"]
        constraints = [models.UniqueConstraint(fields=["schulung", "mitarbeiter"],
                                               name="qualifikationen_teilnahme_eindeutig")]

    def __str__(self):
        return f"{self.schulung.nummer}: {self.mitarbeiter}"


# ------------------------------------------------------------------ Nachweise (historisiert)

class Nachweis(models.Model):
    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"

    class Art(models.TextChoices):
        ERTEILUNG = "ERTEILUNG", "Erwerb / Verlängerung"
        KORREKTUR = "KORREKTUR", "Korrektur eines Nachweises"
        WIDERRUF = "WIDERRUF", "Widerruf / Entzug"

    class Quelle(models.TextChoices):
        SCHULUNG = "SCHULUNG", "Interne Schulung / Unterweisung"
        EXTERN = "EXTERN", "Externer Lehrgang / Prüfung"
        ZEUGNIS = "ZEUGNIS", "Zeugnis / Berufsabschluss"
        UEBERNAHME = "UEBERNAHME", "Übernahme aus Altdaten"
        KORREKTUR = "KORREKTUR", "Korrektur (Erfassungsfehler)"
        SONSTIGE = "SONSTIGE", "Sonstige"

    mitarbeiter = models.ForeignKey("stammdaten.Mitarbeiter", on_delete=models.PROTECT,
                                    related_name="qualifikationsnachweise", verbose_name="Mitarbeiter")
    qualifikation = models.ForeignKey(Qualifikation, on_delete=models.PROTECT, related_name="nachweise",
                                      verbose_name="Qualifikation")
    nummer = models.CharField("Nachweisnummer", max_length=30, unique=True, null=True, blank=True)
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.ENTWURF)
    art = models.CharField("Art", max_length=10, choices=Art.choices, default=Art.ERTEILUNG)
    quelle = models.CharField("Quelle", max_length=12, choices=Quelle.choices, default=Quelle.EXTERN)
    quelle_text = models.CharField("Beleg / Aussteller", max_length=200, blank=True,
                                   help_text="z. B. „DEKRA-Prüfbescheinigung Nr. 4711“ oder Grund des Widerrufs")
    schulung = models.ForeignKey(Schulung, null=True, blank=True, on_delete=models.PROTECT, related_name="nachweise",
                                 verbose_name="Schulung")
    erworben_am = models.DateField("Erworben am")
    gueltig_ab = models.DateField("Gültig ab")
    gueltig_bis = models.DateField("Gültig bis", null=True, blank=True,
                                   help_text="Leer = unbefristet. Vorschlag aus der Standard-Gültigkeit der "
                                             "Qualifikation.")
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)
    korrektur_von = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="folgenachweise", verbose_name="Betrifft Nachweis")
    datei = models.FileField("Datei", upload_to="%Y/", storage=_speicher, max_length=255, blank=True)
    dateiname = models.CharField("Dateiname", max_length=255, blank=True)
    mime = models.CharField("MIME-Typ", max_length=100, blank=True)
    sha256 = models.CharField("SHA-256 der Datei", max_length=64, blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    freigegeben_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    freigegeben_am = models.DateTimeField("Freigegeben am", null=True, blank=True)
    pruefsumme = models.CharField("Prüfsumme", max_length=64, blank=True)

    class Meta:
        verbose_name = "Qualifikationsnachweis"
        verbose_name_plural = "Qualifikationsnachweise"
        ordering = ["mitarbeiter", "qualifikation", "-gueltig_ab", "-pk"]
        indexes = [models.Index(fields=["qualifikation", "status", "gueltig_bis"], name="quali_nachweis_frist"),
                   models.Index(fields=["mitarbeiter", "status"], name="quali_nachweis_ma")]
        constraints = [
            models.CheckConstraint(condition=models.Q(gueltig_bis__isnull=True)
                                   | models.Q(gueltig_bis__gte=models.F("gueltig_ab")),
                                   name="qualifikationen_nachweis_bis_nach_ab"),
            models.CheckConstraint(condition=models.Q(status="ENTWURF") | (models.Q(nummer__isnull=False)
                                                                          & ~models.Q(pruefsumme="")),
                                   name="qualifikationen_nachweis_freigabe_vollstaendig"),
        ]

    def __str__(self):
        return f"{self.nummer or 'Entwurf'} – {self.qualifikation.bezeichnung} ({self.mitarbeiter.name})"

    @property
    def ist_freigegeben(self):
        return self.status == self.Status.FREIGEGEBEN


NACHWEISFELDER = ["quelle", "quelle_text", "erworben_am", "gueltig_ab", "gueltig_bis", "bemerkung"]


# ------------------------------------------------------------------ Protokoll (Hash-Kette)

class Qualifikationsprotokoll(models.Model):
    class Aktion(models.TextChoices):
        NACHWEIS_ENTWURF = "NACHWEIS_ENTWURF", "Nachweis als Entwurf gespeichert"
        NACHWEIS_GELOESCHT = "NACHWEIS_GELOESCHT", "Nachweis-Entwurf gelöscht"
        NACHWEIS_FREIGEGEBEN = "NACHWEIS_FREIGEGEBEN", "Nachweis freigegeben"
        NACHWEIS_ABGERUFEN = "NACHWEIS_ABGERUFEN", "Nachweisdatei abgerufen"
        SCHULUNG_ANGELEGT = "SCHULUNG_ANGELEGT", "Schulung geplant"
        SCHULUNG_GEAENDERT = "SCHULUNG_GEAENDERT", "Schulung/Teilnehmer geändert"
        SCHULUNG_DURCHGEFUEHRT = "SCHULUNG_DURCHGEFUEHRT", "Schulung durchgeführt"
        SCHULUNG_ABGESAGT = "SCHULUNG_ABGESAGT", "Schulung abgesagt"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now, db_index=True)
    mitarbeiter = models.ForeignKey("stammdaten.Mitarbeiter", null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="+", verbose_name="Mitarbeiter")
    aktion = models.CharField("Aktion", max_length=24, choices=Aktion.choices)
    objekt = models.CharField("Objekt", max_length=60, blank=True)
    daten = models.JSONField("Daten", default=dict, blank=True)
    grund = models.CharField("Grund", max_length=300, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    benutzername = models.CharField("Benutzername", max_length=150, blank=True)
    vorgaenger_pruefsumme = models.CharField("Prüfsumme Vorgänger", max_length=64, blank=True)
    pruefsumme = models.CharField("Prüfsumme", max_length=64)

    class Meta:
        verbose_name = "Qualifikationsprotokoll"
        verbose_name_plural = "Qualifikationsprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M} {self.get_aktion_display()}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise QualifikationFehler("Das Qualifikationsprotokoll ist unveränderlich.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise QualifikationFehler("Das Qualifikationsprotokoll ist unveränderlich.")
