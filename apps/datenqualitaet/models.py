"""Audit- und Datenqualitäts-Cockpit (P6 Feature D4).

* ``Befund`` – ein Hinweis einer Prüfregel zu genau einer betroffenen Stelle (z. B. „Artikel ohne Einkaufspreis“ zu
  Artikel 42). Titel, Ursache und Verweis werden bei jedem Prüflauf aus der Regel fortgeschrieben; meldet die Regel
  den Befund nicht mehr, wird er automatisch als behoben gekennzeichnet. Zuständigkeit, Bearbeitungsstatus und Notiz
  führt das Cockpit selbst.
* ``Lauf`` – ein Prüflauf mit Summen (unveränderlich, Trigger).
* ``Protokoll`` – unveränderliches Protokoll der Statuswechsel, Zuweisungen und Notizen (Trigger).

Es werden keine Nummern vergeben (Befunde sind keine Belege) – der Nummernkreis bleibt unberührt.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


class DQFehler(Exception):
    """Fachfehler des Datenqualitäts-Cockpits mit deutscher Meldung."""


class Stufe(models.TextChoices):
    KRITISCH = "danger", "Kritisch"
    WARNUNG = "warning", "Warnung"
    HINWEIS = "info", "Hinweis"


STUFE_RANG = {Stufe.KRITISCH: 0, Stufe.WARNUNG: 1, Stufe.HINWEIS: 2}


class Bereich(models.TextChoices):
    STAMMDATEN = "STAMMDATEN", "Stammdaten"
    EINSTELLUNGEN = "EINSTELLUNGEN", "Einstellungen"
    INTEGRITAET = "INTEGRITAET", "Integrität (GoBD)"


class Status(models.TextChoices):
    OFFEN = "OFFEN", "Offen"
    IN_BEARBEITUNG = "IN_BEARBEITUNG", "In Bearbeitung"
    AKZEPTIERT = "AKZEPTIERT", "Akzeptiert (bewusste Ausnahme)"
    BEHOBEN = "BEHOBEN", "Behoben"


STATUS_AKTIV = (Status.OFFEN, Status.IN_BEARBEITUNG)


class Befund(models.Model):
    regel = models.CharField("Prüfregel", max_length=60)
    schluessel = models.CharField("Befundschlüssel", max_length=160, unique=True,
                                  help_text="Eindeutig je Regel und betroffener Stelle, z. B. „artikel_ohne_ek:42“.")
    bereich = models.CharField("Bereich", max_length=15, choices=Bereich.choices)
    quellmodul = models.CharField("Quellmodul", max_length=50,
                                  help_text="Rechte-Modul der betroffenen Stelle; nur wer dort lesen darf, sieht den "
                                            "Befund.")
    stufe = models.CharField("Stufe", max_length=10, choices=Stufe.choices, default=Stufe.WARNUNG)
    titel = models.CharField("Titel", max_length=200)
    ursache = models.CharField("Ursache", max_length=500)
    url = models.CharField("Verweis", max_length=300, blank=True)
    objekt_text = models.CharField("Betroffene Stelle", max_length=200, blank=True)
    status = models.CharField("Status", max_length=15, choices=Status.choices, default=Status.OFFEN)
    zustaendig = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="dq_befunde", verbose_name="Zuständig")
    notiz = models.TextField("Notiz", blank=True)
    erstmals_am = models.DateTimeField("Erstmals festgestellt", default=timezone.now)
    zuletzt_am = models.DateTimeField("Zuletzt festgestellt", default=timezone.now)
    behoben_am = models.DateTimeField("Behoben am", null=True, blank=True)
    geaendert_am = models.DateTimeField("Bearbeitet am", null=True, blank=True)

    class Meta:
        verbose_name = "Befund"
        verbose_name_plural = "Befunde"
        ordering = ["-zuletzt_am", "-pk"]
        indexes = [models.Index(fields=["status", "bereich"], name="dq_befund_status"),
                   models.Index(fields=["zustaendig", "status"], name="dq_befund_zustaendig"),
                   models.Index(fields=["regel"], name="dq_befund_regel")]

    def __str__(self):
        return f"{self.titel} – {self.objekt_text}" if self.objekt_text else self.titel

    @property
    def aktiv(self):
        return self.status in STATUS_AKTIV

    @property
    def stufe_rang(self):
        return STUFE_RANG.get(self.stufe, 9)


class _Unveraenderlich(models.Model):
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.pk:
            raise DQFehler(f"{self._meta.verbose_name} ist unveränderlich.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise DQFehler(f"{self._meta.verbose_name} kann nicht gelöscht werden.")


class Lauf(_Unveraenderlich):
    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                 verbose_name="Ausgelöst von")
    regeln = models.PositiveIntegerField("Geprüfte Regeln", default=0)
    neu = models.PositiveIntegerField("Neue Befunde", default=0)
    wieder = models.PositiveIntegerField("Wieder aufgetreten", default=0)
    behoben = models.PositiveIntegerField("Behoben", default=0)
    offen = models.PositiveIntegerField("Offen nach Lauf", default=0)
    fehler = models.JSONField("Regelfehler", default=list, blank=True)
    dauer_ms = models.PositiveIntegerField("Dauer (ms)", default=0)

    class Meta:
        verbose_name = "Prüflauf"
        verbose_name_plural = "Prüfläufe"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"Prüflauf {timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M}"


class Protokoll(_Unveraenderlich):
    class Aktion(models.TextChoices):
        NEU = "NEU", "Festgestellt"
        WIEDER = "WIEDER", "Wieder aufgetreten"
        BEHOBEN = "BEHOBEN", "Behoben (Regel meldet ihn nicht mehr)"
        STATUS = "STATUS", "Status geändert"
        ZUWEISUNG = "ZUWEISUNG", "Zuständigkeit geändert"
        NOTIZ = "NOTIZ", "Notiz geändert"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now)
    befund = models.ForeignKey(Befund, on_delete=models.PROTECT, related_name="protokoll", verbose_name="Befund")
    aktion = models.CharField("Aktion", max_length=10, choices=Aktion.choices)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                 verbose_name="Benutzer")
    vorher = models.CharField("Vorher", max_length=150, blank=True)
    nachher = models.CharField("Nachher", max_length=150, blank=True)
    text = models.CharField("Text", max_length=500, blank=True)

    class Meta:
        verbose_name = "Datenqualitätsprotokoll"
        verbose_name_plural = "Datenqualitätsprotokoll"
        ordering = ["-zeitpunkt", "-pk"]
        indexes = [models.Index(fields=["-zeitpunkt"], name="dq_prot_zeit")]

    def __str__(self):
        return f"{timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M} {self.get_aktion_display()}"
