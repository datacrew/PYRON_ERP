from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.ki import kategorien as K


class AssistentAnfrage(models.Model):
    """Unveränderliches Anfrageprotokoll des Assistenten (Trigger ``assistent_anfrage_unveraenderlich``, Migration
    0002). Gespeichert werden Metadaten, eine SHA-256-Prüfsumme der Frage und die Kennungen der verwendeten Quellen –
    der Fragetext nur bei ``ERP_ASSISTENT_FRAGEN_SPEICHERN=1``, der Antworttext nie."""

    class Status(models.TextChoices):
        BEANTWORTET = "BEANTWORTET", "Beantwortet (KI)"
        OHNE_KI = "OHNE_KI", "Quellen ohne KI-Antwort"
        KEINE_QUELLEN = "KEINE_QUELLEN", "Keine passenden Quellen"
        LIMIT = "LIMIT", "Abgewiesen (Anfragelimit)"
        ABGELEHNT = "ABGELEHNT", "Abgewiesen (ungültige Frage)"
        FEHLER = "FEHLER", "Fehler"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now, db_index=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="+", verbose_name="Benutzer")
    benutzer_name = models.CharField("Benutzer (Name)", max_length=150, blank=True)
    status = models.CharField("Status", max_length=15, choices=Status.choices, db_index=True)
    frage_sha256 = models.CharField("SHA-256 der Frage", max_length=64, blank=True)
    frage_zeichen = models.PositiveIntegerField("Länge der Frage (Zeichen)", default=0)
    frage = models.TextField("Frage", blank=True,
                             help_text="Nur gefüllt, wenn ERP_ASSISTENT_FRAGEN_SPEICHERN=1 gesetzt ist.")
    quellen = models.JSONField("Verwendete Quellen", default=list, blank=True,
                               help_text="Art, Modul und Kennung (z. B. Belegnummer) – keine Inhalte.")
    module = models.JSONField("Gelesene Module", default=list, blank=True)
    kategorien = models.JSONField("An die KI übermittelte Datenkategorien", default=list, blank=True)
    ki_genutzt = models.BooleanField("KI genutzt", default=False)
    unsicher = models.BooleanField("Antwort enthält unbelegte Aussagen", default=False)
    ki_protokoll = models.ForeignKey("ki.KiProtokoll", null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", verbose_name="KI-Übermittlung")
    anbieter_name = models.CharField("KI-Anbieter", max_length=100, blank=True)
    meldung = models.CharField("Meldung", max_length=500, blank=True)
    dauer_ms = models.PositiveIntegerField("Dauer (ms)", null=True, blank=True)

    class Meta:
        verbose_name = "Assistent-Anfrage"
        verbose_name_plural = "Anfrageprotokoll KI-Assistent"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.benutzer_name or '–'} ({self.get_status_display()})"

    def kategorien_namen(self):
        return [K.name(c) for c in self.kategorien or []]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Das Anfrageprotokoll des KI-Assistenten ist unveränderlich.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Das Anfrageprotokoll des KI-Assistenten ist unveränderlich.")
