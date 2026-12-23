"""Datenmodell KI-Entwürfe & Aktionen (P6 B4).

* ``KiVorschlag`` – ein von der KI (oder manuell) vorbereiteter Vorschlag einer fest definierten Art. Der Inhalt ist
  nur im Status „Entwurf" änderbar; ab der Einreichung ist er per Prüfsumme und Datenbank-Trigger
  (``kia_vorschlag_schutz``, Migration 0002) eingefroren, abgeschlossene Vorschläge sind vollständig unveränderlich,
  Löschen ist nie möglich.
* ``KiAktionsProtokoll`` – unveränderliches, hash-verkettetes Protokoll jedes Schritts (Trigger
  ``kia_protokoll_unveraenderlich``). Gespeichert werden Metadaten und die SHA-256-Prüfsumme des Inhalts.
"""
import hashlib
import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


class KiAktionFehler(Exception):
    """Fachlicher Fehler (fehlendes Recht, falscher Status, Fachservice lehnt ab …) – Meldung für die Oberfläche."""


def inhalt_pruefsumme(daten):
    """SHA-256 über die kanonische JSON-Darstellung (sortierte Schlüssel)."""
    text = json.dumps(daten, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class KiVorschlag(models.Model):
    class Art(models.TextChoices):
        EMAIL_ENTWURF = "EMAIL_ENTWURF", "E-Mail-Entwurf"
        SCHICHT_ZUSAMMENFASSUNG = "SCHICHT_ZUSAMMENFASSUNG", "Zusammenfassung Schichtübergabe"
        SCHICHTBUCH_EINTRAG = "SCHICHTBUCH_EINTRAG", "Schichtbuch-Eintrag"
        AENDERUNGSANTRAG = "AENDERUNGSANTRAG", "Änderungsantrag (ECO)"

    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf (in Bearbeitung)"
        ZUR_FREIGABE = "ZUR_FREIGABE", "Zur Freigabe eingereicht"
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben (Text)"
        AUSGEFUEHRT = "AUSGEFUEHRT", "Freigegeben und ausgeführt"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt"
        VERWORFEN = "VERWORFEN", "Verworfen"

    OFFEN = (Status.ENTWURF, Status.ZUR_FREIGABE)
    ABGESCHLOSSEN = (Status.FREIGEGEBEN, Status.AUSGEFUEHRT, Status.ABGELEHNT, Status.VERWORFEN)

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    art = models.CharField("Art", max_length=30, choices=Art.choices, db_index=True)
    status = models.CharField("Status", max_length=15, choices=Status.choices, default=Status.ENTWURF,
                              db_index=True)
    titel = models.CharField("Titel", max_length=200)
    eingabe = models.JSONField("Bezüge der Eingabe", default=dict, blank=True,
                               help_text="Vom Benutzer gewählte Bezüge (z. B. Übergabe, Artikel, Schicht) – nie "
                                         "von der KI bestimmt.")
    eingabe_text = models.TextField("Eingabetext", blank=True,
                                    help_text="Freitext bzw. eingefügte E-Mail des Erstellers (nicht vertrauenswürdig).")
    vorschlag = models.JSONField("Vorschlag", default=dict, blank=True)
    inhalt_sha256 = models.CharField("SHA-256 des Inhalts", max_length=64, blank=True)
    ki_genutzt = models.BooleanField("KI genutzt", default=False)
    ki_protokoll = models.ForeignKey("ki.KiProtokoll", null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", verbose_name="KI-Übermittlung")
    anbieter_name = models.CharField("KI-Anbieter", max_length=100, blank=True)
    hinweise = models.JSONField("Hinweise", default=list, blank=True)

    erstellt_von = models.ForeignKey(BENUTZER, on_delete=models.PROTECT, related_name="+",
                                     verbose_name="Erstellt von")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    geaendert_am = models.DateTimeField("Geändert am", default=timezone.now)
    eingereicht_am = models.DateTimeField("Eingereicht am", null=True, blank=True)
    entschieden_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                        verbose_name="Entschieden von")
    entschieden_am = models.DateTimeField("Entschieden am", null=True, blank=True)
    kommentar = models.CharField("Kommentar zur Entscheidung", max_length=500, blank=True)
    ausgefuehrt_am = models.DateTimeField("Ausgeführt am", null=True, blank=True)
    ergebnis_text = models.CharField("Ergebnis", max_length=300, blank=True)
    ergebnis_url = models.CharField("Verweis auf das Ergebnis", max_length=300, blank=True)

    class Meta:
        verbose_name = "KI-Vorschlag"
        verbose_name_plural = "KI-Vorschläge"
        ordering = ["-erstellt_am", "-pk"]
        indexes = [models.Index(fields=["erstellt_von", "status"])]

    def __str__(self):
        return f"{self.nummer} – {self.titel}"

    @property
    def offen(self):
        return self.status in self.OFFEN

    def pruefsumme_berechnen(self):
        return inhalt_pruefsumme({"art": self.art, "titel": self.titel, "eingabe": self.eingabe,
                                  "vorschlag": self.vorschlag})

    def inhalt_unveraendert(self):
        return bool(self.inhalt_sha256) and self.inhalt_sha256 == self.pruefsumme_berechnen()

    def delete(self, *args, **kwargs):
        raise ValidationError("KI-Vorschläge können nicht gelöscht werden – bitte verwerfen.")


class KiAktionsProtokoll(models.Model):
    """Unveränderliches, hash-verkettetes Protokoll (``eintrag_sha256`` = SHA-256 über Vorgänger-Hash und Inhalt)."""

    class Aktion(models.TextChoices):
        ERZEUGT = "ERZEUGT", "Vorschlag erzeugt"
        BEARBEITET = "BEARBEITET", "Entwurf bearbeitet"
        EINGEREICHT = "EINGEREICHT", "Zur Freigabe eingereicht"
        WORKFLOW = "WORKFLOW", "Freigabe-Workflow gestartet"
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"
        AUSGEFUEHRT = "AUSGEFUEHRT", "Ausgeführt"
        FEHLGESCHLAGEN = "FEHLGESCHLAGEN", "Ausführung fehlgeschlagen"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt"
        VERWORFEN = "VERWORFEN", "Verworfen"
        ABGEWIESEN = "ABGEWIESEN", "Anfrage abgewiesen"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now, db_index=True)
    vorschlag = models.ForeignKey(KiVorschlag, null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="protokoll", verbose_name="Vorschlag")
    vorschlag_nummer = models.CharField("Vorschlag (Nummer)", max_length=30, blank=True)
    art = models.CharField("Art", max_length=30, blank=True, choices=KiVorschlag.Art.choices)
    aktion = models.CharField("Aktion", max_length=15, choices=Aktion.choices, db_index=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                 verbose_name="Benutzer")
    benutzer_name = models.CharField("Benutzer (Name)", max_length=150, blank=True)
    inhalt_sha256 = models.CharField("SHA-256 des Inhalts", max_length=64, blank=True)
    text = models.CharField("Beschreibung", max_length=1000, blank=True)
    vorgaenger_sha256 = models.CharField("SHA-256 des Vorgängers", max_length=64, blank=True)
    eintrag_sha256 = models.CharField("SHA-256 des Eintrags", max_length=64, blank=True)

    class Meta:
        verbose_name = "KI-Aktionsprotokoll"
        verbose_name_plural = "KI-Aktionsprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.vorschlag_nummer} {self.get_aktion_display()}"

    def hash_berechnen(self):
        daten = {"zeitpunkt": self.zeitpunkt.isoformat(), "vorschlag": self.vorschlag_nummer, "art": self.art,
                 "aktion": self.aktion, "benutzer": self.benutzer_id, "benutzer_name": self.benutzer_name,
                 "inhalt": self.inhalt_sha256, "text": self.text, "vorgaenger": self.vorgaenger_sha256}
        return inhalt_pruefsumme(daten)

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Das KI-Aktionsprotokoll ist unveränderlich.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Das KI-Aktionsprotokoll ist unveränderlich.")
