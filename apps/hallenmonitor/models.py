"""Produktions-Dashboards (P6 A2): Produktionslinien, Hallenmonitore mit Entwurf/Freigabe/Versionen, Vorlagen und
Arbeitsanweisungen.

* ``Produktionslinie`` – fasst Arbeitsplätze zusammen (Grundlage aller Datenfilter eines Monitors).
* ``Monitor``          – ein Hallenmonitor. ``entwurf`` wird bearbeitet und in der Vorschau geprüft; angezeigt wird
  immer ``konfiguration`` (die zuletzt freigegebene Fassung, ``version``).
* ``MonitorVersion``   – jede Freigabe als unveränderliche Version (Rückkehr zu früheren Fassungen).
* ``Vorlage``          – wiederverwendbare Konfiguration je Produktionslinie (oder für alle Linien).
* ``Arbeitsanweisung`` – kurzer Hinweistext je Linie, Arbeitsplatz oder Erzeugnis, optional mit DMS-Dokument.

Die Konfiguration ist JSON; Aufbau und Prüfung in ``konfiguration.py``.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


class HallenmonitorFehler(Exception):
    """Fachfehler mit deutscher Meldung."""


class Produktionslinie(models.Model):
    code = models.CharField("Code", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    beschreibung = models.TextField("Beschreibung", blank=True)
    arbeitsplaetze = models.ManyToManyField("stammdaten.Arbeitsplatz", blank=True, related_name="produktionslinien",
                                            verbose_name="Arbeitsplätze",
                                            help_text="Arbeitsplätze bzw. Maschinen dieser Linie. Alle Anzeigen "
                                                      "des Monitors beziehen sich nur auf diese Arbeitsplätze.")
    pruefmittel_standort = models.CharField(
        "Prüfmittel-Standort", max_length=100, blank=True,
        help_text="Prüfmittel, deren Standort diesen Text enthält, erscheinen im Widget „Fällige Prüfungen“. "
                  "Leer = keine Prüfmittel anzeigen.")
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Produktionslinie"
        verbose_name_plural = "Produktionslinien"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.bezeichnung}"


class Monitor(models.Model):
    code = models.SlugField("Code", max_length=40, unique=True,
                            help_text="Teil der Adresse des Hallenmonitors, z. B. „linie-1“ → /hallenmonitor/linie-1/")
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    linie = models.ForeignKey(Produktionslinie, on_delete=models.PROTECT, related_name="monitore",
                              verbose_name="Produktionslinie")
    entwurf = models.JSONField("Entwurf", default=dict, blank=True)
    konfiguration = models.JSONField("Freigegebene Konfiguration", default=dict, blank=True)
    version = models.PositiveIntegerField("Freigegebene Version", default=0)
    freigegeben_am = models.DateTimeField("Freigegeben am", null=True, blank=True)
    freigegeben_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                        verbose_name="Freigegeben von")
    entwurf_geaendert_am = models.DateTimeField("Entwurf geändert am", null=True, blank=True)
    entwurf_geaendert_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL,
                                              related_name="+", verbose_name="Entwurf geändert von")
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Hallenmonitor"
        verbose_name_plural = "Hallenmonitore"
        ordering = ["linie__code", "code"]

    def __str__(self):
        return f"{self.bezeichnung} ({self.linie.code})"

    @property
    def ist_freigegeben(self):
        return self.version > 0

    @property
    def hat_entwurf(self):
        """Entwurf weicht von der freigegebenen Konfiguration ab (noch nicht freigegebene Änderungen)."""
        return bool(self.entwurf) and self.entwurf != self.konfiguration


class MonitorVersion(models.Model):
    """Freigegebene Fassung einer Monitor-Konfiguration – unveränderlich (Nachvollziehbarkeit, Rückkehr)."""

    monitor = models.ForeignKey(Monitor, on_delete=models.CASCADE, related_name="versionen")
    version = models.PositiveIntegerField("Version")
    konfiguration = models.JSONField("Konfiguration")
    freigegeben_am = models.DateTimeField("Freigegeben am", default=timezone.now)
    freigegeben_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                        verbose_name="Freigegeben von")
    kommentar = models.CharField("Kommentar", max_length=300, blank=True)

    class Meta:
        verbose_name = "Monitor-Version"
        verbose_name_plural = "Monitor-Versionen"
        ordering = ["monitor", "-version"]
        constraints = [models.UniqueConstraint(fields=["monitor", "version"], name="hallenmonitor_version_eindeutig")]

    def __str__(self):
        return f"{self.monitor.code} v{self.version}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise HallenmonitorFehler("Freigegebene Versionen können nicht geändert werden.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise HallenmonitorFehler("Freigegebene Versionen können nicht einzeln gelöscht werden.")


class Vorlage(models.Model):
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    linie = models.ForeignKey(Produktionslinie, null=True, blank=True, on_delete=models.CASCADE,
                              related_name="vorlagen", verbose_name="Produktionslinie",
                              help_text="Leer = Vorlage für alle Linien")
    konfiguration = models.JSONField("Konfiguration", default=dict)
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        verbose_name = "Monitor-Vorlage"
        verbose_name_plural = "Monitor-Vorlagen"
        ordering = ["linie__code", "bezeichnung"]

    def __str__(self):
        return f"{self.bezeichnung} ({self.linie.code if self.linie_id else 'alle Linien'})"


class Arbeitsanweisung(models.Model):
    titel = models.CharField("Titel", max_length=150)
    text = models.TextField("Anweisung", help_text="Kurzer, in der Halle lesbarer Text (Sicherheits-, Rüst- oder "
                                                   "Qualitätshinweis).")
    linie = models.ForeignKey(Produktionslinie, null=True, blank=True, on_delete=models.CASCADE,
                              related_name="arbeitsanweisungen", verbose_name="Produktionslinie")
    arbeitsplatz = models.ForeignKey("stammdaten.Arbeitsplatz", null=True, blank=True, on_delete=models.CASCADE,
                                     related_name="+", verbose_name="Arbeitsplatz")
    artikel = models.ForeignKey("stammdaten.Artikel", null=True, blank=True, on_delete=models.CASCADE,
                                related_name="+", verbose_name="Erzeugnis",
                                help_text="Anzeige, solange ein Auftrag für dieses Erzeugnis an der Linie läuft oder "
                                          "als Nächstes ansteht.")
    dokument = models.ForeignKey("dms.Dokument", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                 verbose_name="Dokument (DMS)",
                                 help_text="Optional: ausführliche Anweisung im DMS (Link nur mit DMS-Leserecht).")
    gueltig_ab = models.DateField("Gültig ab", null=True, blank=True)
    gueltig_bis = models.DateField("Gültig bis", null=True, blank=True)
    wichtig = models.BooleanField("Hervorheben", default=False)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Arbeitsanweisung"
        verbose_name_plural = "Arbeitsanweisungen"
        ordering = ["-wichtig", "titel", "pk"]
        constraints = [
            models.CheckConstraint(condition=Q(linie__isnull=False) | Q(arbeitsplatz__isnull=False)
                                   | Q(artikel__isnull=False), name="hallenmonitor_anweisung_bezug"),
            models.CheckConstraint(condition=Q(gueltig_bis__isnull=True) | Q(gueltig_ab__isnull=True)
                                   | Q(gueltig_bis__gte=models.F("gueltig_ab")), name="hallenmonitor_anweisung_zeit"),
        ]

    def __str__(self):
        return self.titel
