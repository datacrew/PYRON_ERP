"""Fotos zu Aufträgen (UI-Modernisierung, Punkt 5).

Bewusst NICHT im DMS: Das DMS ist revisionssicher (GoBD, WORM – Versionen sind unveränderbar, Dokumente nicht
löschbar). Dokumentationsfotos können aber Personen zeigen und müssen auf Verlangen gelöscht werden können
(DSGVO Art. 17). Deshalb ein eigenes, schlankes Anhangmodell:

* Zuordnung generisch über ContentType – freigeschaltet sind nur die Ziele in ``apps.core.fotos.ZIELE``
  (Vertriebsauftrag, Fertigungsauftrag), jeweils mit den Rechten des zugehörigen Moduls.
* Dateien liegen unter ``MEDIA_ROOT/auftragsfotos/JJJJ/MM/`` (von backup.sh/restore.sh mit erfasst) und werden nie
  direkt vom Webserver ausgeliefert, sondern nur über die rechtegeprüfte Ansicht ``core:foto_datei``.
* Beim Hochladen wird jedes Bild mit Pillow geprüft und neu gespeichert – EXIF-Daten (GPS, Gerät, Zeit) fallen weg.
* Anlegen und Löschen landen automatisch im Audit-Log (apps/core/signals.py), beim Löschen werden die Dateien
  mit entfernt.
"""
import uuid

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db import models


def _ablage(instanz, dateiname, unterordner="auftragsfotos"):
    from django.utils import timezone
    endung = dateiname.rsplit(".", 1)[-1].lower() if "." in dateiname else "jpg"
    return f"{unterordner}/{timezone.now():%Y/%m}/{uuid.uuid4().hex}.{endung}"


def foto_pfad(instanz, dateiname):
    return _ablage(instanz, dateiname)


def vorschau_pfad(instanz, dateiname):
    return _ablage(instanz, dateiname, "auftragsfotos/vorschau")


class Auftragsfoto(models.Model):
    content_type = models.ForeignKey(ContentType, on_delete=models.PROTECT, related_name="+",
                                     verbose_name="Objektart")
    objekt_id = models.PositiveBigIntegerField("Objekt-ID")
    datei = models.FileField("Bild", upload_to=foto_pfad, max_length=255)
    vorschau = models.FileField("Vorschaubild", upload_to=vorschau_pfad, max_length=255)
    dateiname = models.CharField("Ursprünglicher Dateiname", max_length=255)
    mime = models.CharField("Dateityp", max_length=50)
    groesse = models.PositiveIntegerField("Größe (Bytes)")
    breite = models.PositiveIntegerField("Breite (px)")
    hoehe = models.PositiveIntegerField("Höhe (px)")
    beschreibung = models.CharField("Beschreibung", max_length=200, blank=True)
    hochgeladen_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+", verbose_name="Hochgeladen von")
    hochgeladen_am = models.DateTimeField("Hochgeladen am", auto_now_add=True)

    class Meta:
        verbose_name = "Auftragsfoto"
        verbose_name_plural = "Auftragsfotos"
        ordering = ["hochgeladen_am", "pk"]
        indexes = [models.Index(fields=["content_type", "objekt_id"], name="core_foto_objekt_idx")]

    def __str__(self):
        return f"Foto {self.dateiname} ({self.content_type.model} {self.objekt_id})"

    def dateien_loeschen(self):
        """Entfernt Bild und Vorschau aus dem Speicher (nach dem Löschen der Zeile, siehe signals in fotos.py)."""
        for feld in (self.datei, self.vorschau):
            if feld and feld.name:
                try:
                    feld.storage.delete(feld.name)
                except OSError:
                    pass
