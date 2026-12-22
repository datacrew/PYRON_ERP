"""Ausschuss- und Nacharbeitsanalyse (P6 Feature D1).

Datenmodell:

* ``Fehlerart`` – Fehlerkatalog. Jede Fehlerart verfeinert genau einen der festen Ausschussgründe der Rückmeldung
  (``produktion.Rueckmeldung.Grund``: Material, Maß, Bearbeitung, Einrichten, Beschädigung, Sonstiges). Code und
  Grund sind unveränderlich, sobald Befunde auf die Fehlerart verweisen (Trigger, Migration 0002).
* ``Befund`` – strukturierte Klärung **einer** Rückmeldung mit Ausschuss und/oder Nacharbeit: Fehlerart, Ursache,
  Maßnahme sowie optional Verknüpfung mit einem 8D-Report (``pruefmittel.AchtDReport``) bzw. einer
  Lieferantenreklamation (``qualitaet.Abweichung``). Der Befund enthält **keine Mengen** – Gut-, Ausschuss- und
  Nacharbeitsmenge, Auftrag, Arbeitsgang, Arbeitsplatz und Zeitpunkt kommen immer aus der Rückmeldung (keine
  Doppelführung mit der bestehenden Qualitäts- und Rückmeldeerfassung). Abgeschlossene Befunde sind per Trigger
  unveränderlich; Befunde werden nie gelöscht.
* ``Befundprotokoll`` – unveränderliches Protokoll aller Änderungen an Befunden (nur fortschreibbar).

Personenbezug: Die Rückmeldung kennt den Mitarbeiter – dieses Feld wird vom Modul weder gelesen noch angezeigt.
Benutzer an Befund und Protokoll dienen nur der Nachvollziehbarkeit und werden nie ausgewertet.
"""
from django.conf import settings
from django.db import models

from apps.produktion.models import Rueckmeldung

BENUTZER = settings.AUTH_USER_MODEL


class AusschussFehler(Exception):
    """Fachlicher Fehler der Ausschussanalyse (deutsche Meldung)."""


class Fehlerart(models.Model):
    code = models.CharField("Code", max_length=20, unique=True,
                            help_text="Kurzzeichen, z. B. „MASS-UEBER“. Unveränderlich, sobald Befunde darauf "
                                      "verweisen.")
    bezeichnung = models.CharField("Bezeichnung", max_length=120)
    grund = models.CharField("Ausschussgrund", max_length=15, choices=Rueckmeldung.Grund.choices,
                             help_text="Grund der Rückmeldung, den diese Fehlerart verfeinert. Bei Rückmeldungen mit "
                                       "Ausschuss muss der Grund der Fehlerart zum Grund der Rückmeldung passen.")
    beschreibung = models.TextField("Beschreibung / Erkennungsmerkmale", blank=True)
    reihenfolge = models.PositiveIntegerField("Reihenfolge", default=100)
    aktiv = models.BooleanField("Aktiv", default=True,
                                help_text="Inaktive Fehlerarten stehen für neue Befunde nicht mehr zur Auswahl.")

    class Meta:
        verbose_name = "Fehlerart"
        verbose_name_plural = "Fehlerarten"
        ordering = ["grund", "reihenfolge", "code"]

    def __str__(self):
        return f"{self.code} {self.bezeichnung}"


class Befund(models.Model):
    class Status(models.TextChoices):
        OFFEN = "OFFEN", "In Klärung"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Abgeschlossen"

    rueckmeldung = models.OneToOneField(Rueckmeldung, on_delete=models.PROTECT, related_name="befund",
                                        verbose_name="Rückmeldung")
    fehlerart = models.ForeignKey(Fehlerart, on_delete=models.PROTECT, related_name="befunde",
                                  verbose_name="Fehlerart")
    ursache = models.TextField("Ursache", blank=True,
                               help_text="Festgestellte Ursache (z. B. 5×Warum). Pflicht vor dem Abschluss.")
    massnahme = models.TextField("Maßnahme", blank=True,
                                 help_text="Sofort- bzw. Abstellmaßnahme, Verbleib der Teile (verschrottet, "
                                           "nachgearbeitet, Sonderfreigabe …).")
    achtd = models.ForeignKey("pruefmittel.AchtDReport", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="ausschussbefunde", verbose_name="8D-Report")
    abweichung = models.ForeignKey("qualitaet.Abweichung", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="ausschussbefunde", verbose_name="Lieferantenreklamation")
    status = models.CharField("Status", max_length=13, choices=Status.choices, default=Status.OFFEN)
    erstellt_am = models.DateTimeField("Erfasst am", auto_now_add=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                     verbose_name="Erfasst von")
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)
    abgeschlossen_am = models.DateTimeField("Abgeschlossen am", null=True, blank=True)
    abgeschlossen_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT,
                                          related_name="+", verbose_name="Abgeschlossen von")

    class Meta:
        verbose_name = "Ausschussbefund"
        verbose_name_plural = "Ausschussbefunde"
        ordering = ["-rueckmeldung__zeitpunkt", "-pk"]
        indexes = [models.Index(fields=["status"], name="ausschuss_befund_status")]

    def __str__(self):
        return f"Befund {self.rueckmeldung.arbeitsgang.code} ({self.fehlerart.code})"

    @property
    def ist_offen(self):
        return self.status == self.Status.OFFEN

    def delete(self, *args, **kwargs):
        raise AusschussFehler("Ausschussbefunde werden nicht gelöscht – bitte korrigieren bzw. wiedereröffnen.")


class Befundprotokoll(models.Model):
    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Angelegt"
        GEAENDERT = "GEAENDERT", "Geändert"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Abgeschlossen"
        WIEDEREROEFFNET = "WIEDEREROEFFNET", "Wiedereröffnet"
        ACHTD = "ACHTD", "8D-Report angelegt"

    befund = models.ForeignKey(Befund, on_delete=models.PROTECT, related_name="protokoll", verbose_name="Befund")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                 verbose_name="Benutzer")
    aktion = models.CharField("Aktion", max_length=15, choices=Aktion.choices)
    aenderungen = models.JSONField("Änderungen", default=dict, blank=True,
                                   help_text="{Feld: [vorher, nachher]} in Textform")
    text = models.CharField("Text", max_length=500, blank=True)

    class Meta:
        verbose_name = "Befundprotokoll"
        verbose_name_plural = "Befundprotokoll"
        ordering = ["zeitpunkt", "pk"]

    def __str__(self):
        return f"{self.get_aktion_display()} – {self.befund_id}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise AusschussFehler("Protokolleinträge sind unveränderlich.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AusschussFehler("Protokolleinträge können nicht gelöscht werden.")
