"""Benachrichtigungszentrale (P6 Feature D3).

* ``Benachrichtigung`` – ein Hinweis für genau einen Empfänger (Fehlteil, Freigabe, Wartung, Störung, Werkzeug,
  Prüfmittel, Qualifikation, Vertragsfrist, Schichtbuch). Inhalt, Stufe und Zuständigkeit werden ausschließlich aus
  dem Quellmodul abgeleitet (``quellen.py``) und beim Abgleich fortgeschrieben – die Zentrale führt keine eigenen
  Fachdaten. Meldet die Quelle den Vorgang nicht mehr, wird der Hinweis automatisch als erledigt gekennzeichnet;
  Empfänger können Hinweise zusätzlich als gelesen markieren oder für sich ausblenden (persönlicher Status).
* ``Einstellung`` – persönliche Einstellungen je Benutzer: abbestellte Quellen, „nur mir zugewiesene“, E-Mail-
  Zusammenfassung und Zeitpunkt des letzten Abgleichs.
* ``Protokoll`` – unveränderliches Protokoll der Abgleichläufe und der manuellen Aktionen (Trigger).

Es werden keine Nummern vergeben (Hinweise sind keine Belege) – der Nummernkreis bleibt unberührt.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


class BNFehler(Exception):
    """Fachfehler der Benachrichtigungszentrale mit deutscher Meldung."""


class Stufe(models.TextChoices):
    DANGER = "danger", "Dringend"
    WARNING = "warning", "Bald fällig"
    INFO = "info", "Information"


STUFE_RANG = {Stufe.DANGER: 0, Stufe.WARNING: 1, Stufe.INFO: 2}


class Benachrichtigung(models.Model):
    class Erledigung(models.TextChoices):
        AUTOMATISCH = "AUTOMATISCH", "Vorgang erledigt (Quelle meldet ihn nicht mehr)"
        KEIN_RECHT = "KEIN_RECHT", "Kein Recht mehr auf die Quelle"
        MANUELL = "MANUELL", "Vom Empfänger ausgeblendet"

    empfaenger = models.ForeignKey(BENUTZER, on_delete=models.CASCADE, related_name="benachrichtigungen",
                                   verbose_name="Empfänger")
    quelle = models.CharField("Quelle", max_length=30)
    kategorie = models.CharField("Kategorie", max_length=30)
    schluessel = models.CharField("Vorgangsschlüssel", max_length=120,
                                  help_text="Eindeutig je Vorgang in der Quelle, z. B. „wartung:42“.")
    stufe = models.CharField("Stufe", max_length=10, choices=Stufe.choices, default=Stufe.INFO)
    titel = models.CharField("Titel", max_length=200)
    text = models.CharField("Text", max_length=500, blank=True)
    url = models.CharField("Link", max_length=300, blank=True)
    zustaendig_text = models.CharField("Zuständig", max_length=150, blank=True)
    mir_zugewiesen = models.BooleanField("Mir zugewiesen", default=False)
    faellig_am = models.DateField("Fällig am", null=True, blank=True)
    erstmals_am = models.DateTimeField("Erstmals gemeldet", default=timezone.now)
    aktualisiert_am = models.DateTimeField("Zuletzt gemeldet", default=timezone.now)
    gelesen_am = models.DateTimeField("Gelesen am", null=True, blank=True)
    erledigt_am = models.DateTimeField("Erledigt am", null=True, blank=True)
    erledigung = models.CharField("Erledigung", max_length=12, choices=Erledigung.choices, blank=True)

    class Meta:
        verbose_name = "Benachrichtigung"
        verbose_name_plural = "Benachrichtigungen"
        ordering = ["erledigt_am", "-erstmals_am", "-pk"]
        constraints = [models.UniqueConstraint(fields=["empfaenger", "schluessel"], name="bn_empfaenger_schluessel")]
        indexes = [models.Index(fields=["empfaenger", "erledigt_am", "gelesen_am"], name="bn_empfaenger_offen"),
                   models.Index(fields=["schluessel"], name="bn_schluessel")]

    def __str__(self):
        return f"{self.empfaenger} · {self.titel}"

    @property
    def offen(self):
        return self.erledigt_am is None

    @property
    def stufe_rang(self):
        return STUFE_RANG.get(self.stufe, 9)


class Einstellung(models.Model):
    benutzer = models.OneToOneField(BENUTZER, on_delete=models.CASCADE, related_name="benachrichtigung_einstellung")
    quellen_aus = models.JSONField("Abbestellte Quellen", default=list, blank=True)
    nur_zugewiesen = models.BooleanField(
        "Nur mir zugewiesene Hinweise", default=False,
        help_text="Hinweise ohne Zuständigkeit bzw. mit anderer Zuständigkeit werden nicht angezeigt. "
                  "Freigaben und eigene Qualifikationen sind immer persönlich.")
    mail = models.BooleanField(
        "E-Mail-Zusammenfassung", default=False,
        help_text="Neue dringende Hinweise, die Ihnen zugewiesen sind, zusätzlich per E-Mail (über das Standard-"
                  "Versandpostfach).")
    abgeglichen_am = models.DateTimeField("Letzter Abgleich", null=True, blank=True)

    class Meta:
        verbose_name = "Benachrichtigungseinstellung"
        verbose_name_plural = "Benachrichtigungseinstellungen"

    def __str__(self):
        return f"Einstellungen {self.benutzer}"


class Protokoll(models.Model):
    class Aktion(models.TextChoices):
        ABGLEICH = "ABGLEICH", "Abgleich"
        GELESEN = "GELESEN", "Als gelesen markiert"
        AUSGEBLENDET = "AUSGEBLENDET", "Ausgeblendet"
        WIEDER = "WIEDER", "Wieder eingeblendet"
        EINSTELLUNG = "EINSTELLUNG", "Einstellungen geändert"
        MAIL = "MAIL", "E-Mail-Zusammenfassung"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now)
    aktion = models.CharField("Aktion", max_length=12, choices=Aktion.choices)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                 verbose_name="Ausgelöst von")
    empfaenger = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                   verbose_name="Empfänger")
    neu = models.PositiveIntegerField("Neu", default=0)
    aktualisiert = models.PositiveIntegerField("Aktualisiert", default=0)
    erledigt = models.PositiveIntegerField("Erledigt", default=0)
    text = models.CharField("Text", max_length=500, blank=True)

    class Meta:
        verbose_name = "Benachrichtigungsprotokoll"
        verbose_name_plural = "Benachrichtigungsprotokoll"
        ordering = ["-zeitpunkt", "-pk"]
        indexes = [models.Index(fields=["-zeitpunkt"], name="bn_prot_zeit")]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.get_aktion_display()}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise BNFehler("Protokolleinträge sind unveränderlich.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise BNFehler("Protokolleinträge können nicht gelöscht werden.")
