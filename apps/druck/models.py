"""Druckerverwaltung & Druckaufträge (P5 Feature A1).

* ``Drucker`` – Warteschlange eines CUPS-Servers (lokal oder entfernt) mit Papierformat, Schacht, Raw-Modus
  (Etikettendrucker mit ZPL/EPL ohne Treiber) und zuletzt abgefragtem Status.
* ``Druckregel`` – Standarddrucker je Belegart (Lieferschein, Rechnung, Mahnung, Etikett, sonstige); eine Regel mit
  Benutzer überschreibt die allgemeine Regel für diesen Benutzer.
* ``Druckauftrag`` – ein Druckvorgang mit Status (wartend → gesendet → gedruckt bzw. Fehler/abgebrochen). Der
  Druckinhalt wird als Kopie mit SHA-256-Prüfsumme abgelegt; das archivierte Original eines Belegs wird nur gelesen
  und nie verändert (GoBD). Der Versand an CUPS läuft als Auftrag der Job-Queue (``apps/jobs``).
* ``DruckProtokoll`` – lückenloses Protokoll (wer, was, wann), reine Anfügetabelle (DB-Trigger, Migration 0002).
"""
import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.db.models import Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


class DruckFehler(Exception):
    """Fachlicher Fehler im Druckmodul (wird dem Benutzer angezeigt, API: HTTP 409)."""


class _DruckSpeicher(FileSystemStorage):
    """Druckdateien unter MEDIA_ROOT/druck – nur über die rechtegeprüfte Ansicht ausgeliefert (Pfad zur Laufzeit,
    damit geänderte Einstellungen in Tests greifen)."""

    @property
    def base_location(self):
        return os.path.join(str(settings.MEDIA_ROOT), "druck")

    @property
    def location(self):
        return os.path.abspath(self.base_location)


def _speicher():
    return _DruckSpeicher()


class Belegart(models.TextChoices):
    LIEFERSCHEIN = "LIEFERSCHEIN", "Lieferschein"
    RECHNUNG = "RECHNUNG", "Rechnung"
    MAHNUNG = "MAHNUNG", "Mahnung"
    ETIKETT = "ETIKETT", "Etikett"
    SONSTIGE = "SONSTIGE", "Sonstige"


class Papierformat(models.TextChoices):
    A4 = "A4", "A4"
    A5 = "A5", "A5"
    A6 = "A6", "A6"
    LETTER = "Letter", "US Letter"
    ETIKETT_100X50 = "Custom.100x50mm", "Etikett 100 × 50 mm"
    ETIKETT_62X29 = "Custom.62x29mm", "Etikett 62 × 29 mm"
    ETIKETT_100X150 = "Custom.100x150mm", "Etikett 100 × 150 mm (Versand)"
    STANDARD = "", "Druckerstandard"


class Drucker(models.Model):
    class Status(models.TextChoices):
        UNBEKANNT = "UNBEKANNT", "Unbekannt"
        BEREIT = "BEREIT", "Bereit"
        BESCHAEFTIGT = "BESCHAEFTIGT", "Druckt"
        GESTOPPT = "GESTOPPT", "Angehalten"
        NICHT_ERREICHBAR = "NICHT_ERREICHBAR", "Nicht erreichbar"

    name = models.CharField("Bezeichnung", max_length=80, unique=True, help_text="z. B. „Versand Laser 1“.")
    warteschlange = models.CharField(
        "CUPS-Warteschlange", max_length=127,
        help_text="Name des Druckers im CUPS-Server (wie in „lpstat -p“), z. B. „Versand_Laser“.")
    standort = models.CharField("Standort", max_length=80, blank=True)
    beschreibung = models.CharField("Beschreibung", max_length=255, blank=True)
    papierformat = models.CharField("Papierformat", max_length=30, choices=Papierformat.choices, default="A4",
                                    blank=True)
    schacht = models.CharField("Schacht", max_length=40, blank=True,
                               help_text="CUPS-Option InputSlot, z. B. „Tray2“ – leer = Druckerstandard.")
    duplex = models.BooleanField("Beidseitig", default=False)
    raw = models.BooleanField("Raw-Druck (ZPL/EPL)", default=False,
                              help_text="Etikettendrucker ohne Treiber: Daten werden unverändert gesendet.")
    aktiv = models.BooleanField("Aktiv", default=True)
    status = models.CharField("Status", max_length=20, choices=Status.choices, default=Status.UNBEKANNT)
    status_text = models.CharField("Statusmeldung", max_length=255, blank=True)
    status_am = models.DateTimeField("Status abgefragt am", null=True, blank=True)
    angelegt_am = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "Drucker"
        verbose_name_plural = "Drucker"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Druckregel(models.Model):
    belegart = models.CharField("Belegart", max_length=20, choices=Belegart.choices)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.CASCADE, related_name="+",
                                 verbose_name="Benutzer",
                                 help_text="Leer = Standard für alle; mit Benutzer = Überschreibung für ihn.")
    drucker = models.ForeignKey(Drucker, on_delete=models.CASCADE, related_name="regeln")
    kopien = models.PositiveSmallIntegerField("Kopien", default=1)
    schacht = models.CharField("Schacht", max_length=40, blank=True,
                               help_text="Überschreibt den Schacht des Druckers, z. B. Briefpapier aus „Tray1“.")

    class Meta:
        verbose_name = "Druckregel"
        verbose_name_plural = "Druckregeln"
        ordering = ["belegart", "benutzer__username"]
        constraints = [
            models.UniqueConstraint(fields=["belegart"], condition=Q(benutzer=None), name="druckregel_standard"),
            models.UniqueConstraint(fields=["belegart", "benutzer"], name="druckregel_benutzer"),
            models.CheckConstraint(condition=Q(kopien__gte=1) & Q(kopien__lte=99), name="druckregel_kopien"),
        ]

    def __str__(self):
        return f"{self.get_belegart_display()} → {self.drucker}" + (f" ({self.benutzer})" if self.benutzer else "")


class Druckauftrag(models.Model):
    class Status(models.TextChoices):
        WARTEND = "WARTEND", "Wartend"
        GESENDET = "GESENDET", "Gesendet"
        GEDRUCKT = "GEDRUCKT", "Gedruckt"
        FEHLER = "FEHLER", "Fehler"
        ABGEBROCHEN = "ABGEBROCHEN", "Abgebrochen"

    OFFEN = (Status.WARTEND, Status.GESENDET)
    WIEDERHOLBAR = (Status.FEHLER, Status.ABGEBROCHEN)

    belegart = models.CharField("Belegart", max_length=20, choices=Belegart.choices)
    titel = models.CharField("Titel", max_length=200)
    quelle = models.CharField("Quelle", max_length=30, blank=True, help_text="z. B. beleg, mahnung, raw.")
    quelle_id = models.PositiveBigIntegerField("Quell-ID", null=True, blank=True)
    drucker = models.ForeignKey(Drucker, on_delete=models.PROTECT, related_name="auftraege")
    kopien = models.PositiveSmallIntegerField("Kopien", default=1)
    schacht = models.CharField("Schacht", max_length=40, blank=True)
    papierformat = models.CharField("Papierformat", max_length=30, blank=True)
    raw = models.BooleanField("Raw-Druck", default=False)
    datei = models.FileField("Druckdatei", storage=_speicher, upload_to="%Y/%m", max_length=255)
    dateiname = models.CharField("Dateiname", max_length=200)
    inhaltstyp = models.CharField("Inhaltstyp", max_length=60, default="application/pdf")
    pruefsumme = models.CharField("SHA-256", max_length=64)
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.WARTEND,
                              db_index=True)
    cups_auftrag = models.CharField("CUPS-Auftrags-ID", max_length=60, blank=True)
    fehler = models.TextField("Fehler", blank=True)
    versuche = models.PositiveSmallIntegerField("Versuche", default=0)
    job = models.ForeignKey("jobs.Job", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                            verbose_name="Job")
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField(default=timezone.now, db_index=True)
    gesendet_am = models.DateTimeField(null=True, blank=True)
    abgeschlossen_am = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Druckauftrag"
        verbose_name_plural = "Druckaufträge"
        ordering = ["-erstellt_am", "-pk"]
        indexes = [models.Index(fields=["quelle", "quelle_id"], name="druck_auftrag_quelle")]
        constraints = [models.CheckConstraint(condition=Q(kopien__gte=1) & Q(kopien__lte=99),
                                              name="druckauftrag_kopien")]

    def __str__(self):
        return f"Druckauftrag #{self.pk} {self.titel}"

    @property
    def offen(self):
        return self.status in self.OFFEN

    @property
    def wiederholbar(self):
        return self.status in self.WIEDERHOLBAR


class DruckProtokoll(models.Model):
    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Druck angefordert"
        GESENDET = "GESENDET", "An CUPS gesendet"
        GEDRUCKT = "GEDRUCKT", "Gedruckt"
        FEHLER = "FEHLER", "Fehler"
        ABGEBROCHEN = "ABGEBROCHEN", "Abgebrochen"
        WIEDERHOLT = "WIEDERHOLT", "Wiederholt"
        DRUCKER = "DRUCKER", "Drucker geändert"
        REGEL = "REGEL", "Druckregel geändert"

    zeitpunkt = models.DateTimeField(default=timezone.now, db_index=True)
    # Verweise ohne DB-Fremdschlüssel (DO_NOTHING): reine Anfügetabelle, ein SET NULL beim Löschen wäre ein UPDATE
    # und würde vom Trigger abgewiesen. ``objekt`` hält die Bezeichnung lesbar fest.
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False,
                                 related_name="+")
    aktion = models.CharField(max_length=12, choices=Aktion.choices)
    auftrag = models.ForeignKey(Druckauftrag, null=True, blank=True, on_delete=models.DO_NOTHING,
                                db_constraint=False, related_name="protokoll")
    drucker = models.ForeignKey(Drucker, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False,
                                related_name="+")
    objekt = models.CharField("Vorgang", max_length=200)
    text = models.CharField(max_length=500, blank=True)

    class Meta:
        verbose_name = "Druckprotokoll-Eintrag"
        verbose_name_plural = "Druckprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise DruckFehler("Das Druckprotokoll ist unveränderbar (nur Anfügen).")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise DruckFehler("Das Druckprotokoll ist unveränderbar (nur Anfügen).")
