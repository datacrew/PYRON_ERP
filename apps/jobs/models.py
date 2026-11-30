"""Datenmodell der Job-Queue: Job, Zeitplan, Worker."""
import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.db.models import Q
from django.utils import timezone


class _JobSpeicher(FileSystemStorage):
    """Ergebnisdateien unter MEDIA_ROOT/jobs – nie direkt ausgeliefert, nur über die rechtegeprüfte Ansicht.

    Der Pfad wird bei jedem Zugriff aus MEDIA_ROOT gebildet (nicht beim Import), damit geänderte Einstellungen
    (z. B. in Tests) greifen."""

    @property
    def base_location(self):
        return os.path.join(str(settings.MEDIA_ROOT), "jobs")

    @property
    def location(self):
        return os.path.abspath(self.base_location)


def _speicher():
    return _JobSpeicher()


class Zeitplan(models.Model):
    """Wiederkehrender Job: wird alle ``intervall_minuten`` vom Worker eingereiht."""

    name = models.CharField("Bezeichnung", max_length=100, unique=True)
    typ = models.CharField("Auftragsart", max_length=60)
    parameter = models.JSONField("Parameter", default=dict, blank=True,
                                 help_text="Zusätzliche Angaben für die Auftragsart (JSON), in der Regel leer.")
    intervall_minuten = models.PositiveIntegerField(
        "Intervall (Minuten)", default=5, help_text="Abstand zwischen zwei Läufen, z. B. 5 für alle fünf Minuten, "
                                                    "1440 für täglich.")
    aktiv = models.BooleanField("Aktiv", default=False,
                                help_text="Nur aktive Zeitpläne werden vom Worker ausgeführt.")
    naechster_lauf = models.DateTimeField("Nächster Lauf", default=timezone.now)
    letzter_lauf = models.DateTimeField("Letzter Lauf", null=True, blank=True)
    letzter_job = models.ForeignKey("Job", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                    verbose_name="Letzter Auftrag")
    beschreibung = models.CharField("Beschreibung", max_length=255, blank=True)

    class Meta:
        verbose_name = "Zeitplan"
        verbose_name_plural = "Zeitpläne"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Job(models.Model):
    class Status(models.TextChoices):
        WARTEND = "WARTEND", "Wartend"
        LAEUFT = "LAEUFT", "Läuft"
        ERLEDIGT = "ERLEDIGT", "Erledigt"
        FEHLER = "FEHLER", "Fehlgeschlagen"
        ABGEBROCHEN = "ABGEBROCHEN", "Abgebrochen"

    AKTIV = (Status.WARTEND, Status.LAEUFT)
    ENDE = (Status.ERLEDIGT, Status.FEHLER, Status.ABGEBROCHEN)

    typ = models.CharField("Auftragsart", max_length=60, db_index=True)
    titel = models.CharField("Titel", max_length=200)
    parameter = models.JSONField("Parameter", default=dict, blank=True)
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.WARTEND)
    prioritaet = models.SmallIntegerField("Priorität", default=100, help_text="Kleinere Zahl = früher an der Reihe")
    geplant_fuer = models.DateTimeField("Frühestens ab", default=timezone.now)
    versuche = models.PositiveSmallIntegerField("Versuche", default=0)
    max_versuche = models.PositiveSmallIntegerField("Max. Versuche", default=3)
    eindeutig = models.CharField("Eindeutigkeitsschlüssel", max_length=120, blank=True,
                                 help_text="Solange ein Auftrag mit diesem Schlüssel wartet oder läuft, wird kein "
                                           "zweiter eingereiht.")
    fortschritt = models.PositiveSmallIntegerField("Fortschritt (%)", default=0)
    fortschritt_text = models.CharField("Fortschritt", max_length=200, blank=True)
    ergebnis = models.JSONField("Ergebnis", default=dict, blank=True)
    fehler = models.TextField("Fehler", blank=True)
    datei = models.FileField("Ergebnisdatei", storage=_speicher, upload_to="%Y/%m/", blank=True, max_length=255)
    dateiname = models.CharField("Dateiname", max_length=200, blank=True)
    abbruch_angefordert = models.BooleanField("Abbruch angefordert", default=False)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="erp_jobs", verbose_name="Erstellt von")
    zeitplan = models.ForeignKey(Zeitplan, null=True, blank=True, on_delete=models.SET_NULL, related_name="jobs",
                                 verbose_name="Zeitplan")
    erneut_von = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                   verbose_name="Wiederholung von")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    gestartet_am = models.DateTimeField("Gestartet am", null=True, blank=True)
    beendet_am = models.DateTimeField("Beendet am", null=True, blank=True)
    heartbeat_am = models.DateTimeField("Lebenszeichen", null=True, blank=True)
    worker = models.CharField("Worker", max_length=120, blank=True)

    class Meta:
        verbose_name = "Hintergrundauftrag"
        verbose_name_plural = "Hintergrundaufträge"
        ordering = ["-erstellt_am", "-pk"]
        indexes = [
            # Abholen des nächsten Jobs: nur wartende, nach Priorität und Fälligkeit
            models.Index(fields=["prioritaet", "geplant_fuer", "id"], name="jobs_wartend_idx",
                         condition=Q(status="WARTEND")),
            models.Index(fields=["status", "-erstellt_am"], name="jobs_status_idx"),
            models.Index(fields=["erstellt_von", "-erstellt_am"], name="jobs_benutzer_idx"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["eindeutig"], name="jobs_eindeutig_aktiv",
                                    condition=Q(status__in=["WARTEND", "LAEUFT"]) & ~Q(eindeutig="")),
            models.CheckConstraint(condition=Q(fortschritt__lte=100), name="jobs_fortschritt_max"),
        ]

    def __str__(self):
        return f"#{self.pk} {self.titel}"

    @property
    def aktiv(self):
        return self.status in self.AKTIV

    @property
    def laufzeit(self):
        if not self.gestartet_am:
            return None
        return (self.beendet_am or timezone.now()) - self.gestartet_am

    def darf_sehen(self, user):
        from apps.core.permissions import hat_recht

        return user.is_authenticated and (self.erstellt_von_id == user.pk or hat_recht(user, "jobs", "lesen"))

    def darf_datei(self, user):
        from apps.core.permissions import hat_recht

        return bool(self.datei) and user.is_authenticated and (
            self.erstellt_von_id == user.pk or hat_recht(user, "jobs", "freigeben"))

    def darf_steuern(self, user):
        """Abbrechen/erneut ausführen: eigene Aufträge oder Recht „aendern“ im Modul jobs."""
        from apps.core.permissions import hat_recht

        return user.is_authenticated and (self.erstellt_von_id == user.pk or hat_recht(user, "jobs", "aendern"))


class Worker(models.Model):
    """Lebenszeichen der laufenden Worker-Prozesse (für Gesundheitsprüfung und Übersicht)."""

    name = models.CharField("Name", max_length=120, unique=True)
    rechner = models.CharField("Rechner", max_length=120, blank=True)
    pid = models.PositiveIntegerField("Prozess-ID", null=True, blank=True)
    gestartet_am = models.DateTimeField("Gestartet am", default=timezone.now)
    heartbeat_am = models.DateTimeField("Lebenszeichen", default=timezone.now)
    aktueller_job = models.ForeignKey(Job, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                      verbose_name="Aktueller Auftrag")
    verarbeitet = models.PositiveIntegerField("Verarbeitete Aufträge", default=0)
    beendet = models.BooleanField("Beendet", default=False)

    class Meta:
        verbose_name = "Worker"
        verbose_name_plural = "Worker"
        ordering = ["-heartbeat_am"]

    def __str__(self):
        return self.name
