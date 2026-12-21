"""KI-Anbieter und Übermittlungsprotokoll (P6 Feature B1).

* ``KiAnbieter``: eine konfigurierte Anbindung (Ollama, OpenAI/OpenAI-kompatibel, Azure OpenAI) mit verschlüsseltem
  API-Schlüssel (oder Verweis auf eine Umgebungsvariable), freigegebenen Datenkategorien und Verbindungstest.
  Neue bzw. in den Verbindungsdaten geänderte Anbieter sind inaktiv, bis die Administration sie nach erfolgreichem
  Verbindungstest freigibt.
* ``KiProtokoll``: unveränderliches Protokoll (DB-Trigger) jeder Übermittlung bzw. abgelehnten Anfrage – nur
  Metadaten (Zweck, Kategorien, Umfang, Dauer, SHA-256 der Anfrage), **niemals** der Inhalt von Anfrage oder Antwort.
"""
import ipaddress
import os
from urllib.parse import urlparse

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from . import kategorien as K
from .krypto import VerschluesseltesFeld

STANDARD_URL = {"OLLAMA": "http://localhost:11434", "OPENAI": "https://api.openai.com/v1", "AZURE_OPENAI": ""}

# Felder, deren Änderung einen neuen Verbindungstest und eine erneute Freigabe erfordert
VERBINDUNGSFELDER = ("art", "basis_url", "modell", "api_version", "organisation", "api_schluessel", "schluessel_env",
                     "verarbeitungsort")


def _ist_lokale_adresse(host):
    if not host:
        return False
    if host in ("localhost", "ollama") or host.endswith((".local", ".lan", ".intern", ".internal", ".localdomain")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host  # einfacher Rechnername im eigenen Netz (z. B. Docker-Dienst „ollama")
    return ip.is_private or ip.is_loopback or ip.is_link_local


class KiAnbieter(models.Model):
    class Art(models.TextChoices):
        OLLAMA = "OLLAMA", "Ollama (lokal bzw. selbst betrieben)"
        OPENAI = "OPENAI", "OpenAI bzw. OpenAI-kompatibler Dienst"
        AZURE_OPENAI = "AZURE_OPENAI", "Azure OpenAI"

    class Ort(models.TextChoices):
        LOKAL = "LOKAL", "Lokal / eigenes Netz"
        EU = "EU", "Externer Dienst in der EU/im EWR"
        DRITTLAND = "DRITTLAND", "Externer Dienst außerhalb der EU (Drittland)"

    name = models.CharField("Bezeichnung", max_length=100, unique=True)
    art = models.CharField("Anbieterart", max_length=12, choices=Art.choices, default=Art.OLLAMA)
    aktiv = models.BooleanField("Freigegeben (aktiv)", default=False,
                                help_text="Nur freigegebene Anbieter erhalten Anfragen.")
    standard = models.BooleanField("Standardanbieter", default=False,
                                   help_text="Wird verwendet, wenn eine Funktion keinen Anbieter vorgibt und er die "
                                             "benötigten Datenkategorien freigegeben hat.")
    basis_url = models.CharField("Adresse (Basis-URL)", max_length=300, blank=True,
                                 help_text="Ollama: http://localhost:11434 · OpenAI: https://api.openai.com/v1 · "
                                           "Azure: https://<ressource>.openai.azure.com – leer = Standard der "
                                           "Anbieterart")
    modell = models.CharField("Modell bzw. Azure-Deployment", max_length=200,
                              help_text="z. B. llama3.1:8b (Ollama), gpt-4o-mini (OpenAI) oder der Deployment-Name "
                                        "in Azure")
    api_version = models.CharField("API-Version (nur Azure)", max_length=40, blank=True, default="2024-10-21")
    organisation = models.CharField("Organisations-ID (optional, OpenAI)", max_length=100, blank=True)
    api_schluessel = VerschluesseltesFeld("API-Schlüssel", blank=True)
    schluessel_env = models.CharField(
        "API-Schlüssel aus Umgebungsvariable", max_length=100, blank=True,
        help_text="Name einer Umgebungsvariablen (z. B. ERP_KI_OPENAI_KEY) – hat Vorrang vor dem gespeicherten "
                  "Schlüssel. Empfohlen für Produktivsysteme.")
    verarbeitungsort = models.CharField("Verarbeitungsort", max_length=10, choices=Ort.choices, default=Ort.LOKAL)
    datenkategorien = models.JSONField("Freigegebene Datenkategorien", default=list, blank=True,
                                       help_text="Nur Daten dieser Kategorien dürfen an den Anbieter übermittelt "
                                                 "werden. Leer = keine ERP-Daten.")
    avv_geprueft = models.BooleanField(
        "Auftragsverarbeitung/Datenschutz geprüft", default=False,
        help_text="Pflicht, bevor personenbezogene Kategorien an einen externen Dienst freigegeben werden "
                  "(AVV, ggf. Drittlandtransfer, Betriebsrat).")
    datenschutz_hinweis = models.TextField("Datenschutz-Notiz", blank=True,
                                           help_text="z. B. AVV vom …, Speicherdauer beim Anbieter, Opt-out Training")
    timeout = models.PositiveIntegerField("Zeitlimit (Sekunden)", default=30,
                                          validators=[MinValueValidator(1), MaxValueValidator(300)])
    max_tokens = models.PositiveIntegerField("Höchstlänge der Antwort (Tokens)", default=1024,
                                             validators=[MinValueValidator(1), MaxValueValidator(32000)])
    temperatur = models.DecimalField("Temperatur (optional)", max_digits=3, decimal_places=2, null=True, blank=True,
                                     validators=[MinValueValidator(0), MaxValueValidator(2)],
                                     help_text="Leer = Vorgabe des Modells")

    letzter_test_am = models.DateTimeField("Letzter Verbindungstest", null=True, blank=True)
    letzter_test_ok = models.BooleanField("Letzter Test erfolgreich", null=True, blank=True)
    letzter_test_meldung = models.TextField("Ergebnis letzter Test", blank=True)
    freigegeben_am = models.DateTimeField("Freigegeben am", null=True, blank=True)
    freigegeben_von = models.CharField("Freigegeben von", max_length=150, blank=True)
    erstellt_am = models.DateTimeField("Angelegt am", default=timezone.now)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "KI-Anbieter"
        verbose_name_plural = "KI-Anbieter"
        ordering = ["-standard", "name"]
        constraints = [models.UniqueConstraint(fields=["standard"], condition=models.Q(standard=True),
                                               name="ki_anbieter_ein_standard")]

    def __str__(self):
        return f"{self.name} ({self.get_art_display()})"

    # ------------------------------------------------------------------ abgeleitete Werte

    @property
    def url(self):
        return (self.basis_url or STANDARD_URL.get(self.art, "")).strip().rstrip("/")

    @property
    def extern(self):
        return self.verarbeitungsort != self.Ort.LOKAL

    def schluessel(self):
        """API-Schlüssel: Umgebungsvariable (falls benannt und gesetzt) vor gespeichertem Wert."""
        if self.schluessel_env:
            wert = os.environ.get(self.schluessel_env, "")
            if wert:
                return wert
        return self.api_schluessel

    @property
    def schluessel_quelle(self):
        if self.schluessel_env:
            return f"Umgebung {self.schluessel_env}" + ("" if os.environ.get(self.schluessel_env) else " (nicht gesetzt)")
        return "verschlüsselt gespeichert" if self.api_schluessel else ""

    def erlaubt(self, codes):
        """True, wenn alle Kategorien freigegeben sind (der Verbindungstest ist immer erlaubt)."""
        frei = set(self.datenkategorien or [])
        return all(c == K.TEST or c in frei for c in codes)

    def kategorien_namen(self):
        return [K.name(c) for c in self.datenkategorien or []]

    def konfig(self):
        from .provider import AnbieterKonfig

        return AnbieterKonfig(art=self.art, url=self.url, modell=self.modell, api_version=self.api_version,
                              organisation=self.organisation, schluessel=self.schluessel(), timeout=self.timeout)

    # ------------------------------------------------------------------ Prüfung

    def clean(self):
        fehler = {}
        url = self.url
        teile = urlparse(url) if url else None
        if self.art == self.Art.AZURE_OPENAI:
            if not self.basis_url:
                fehler["basis_url"] = "Für Azure OpenAI ist die Endpunkt-Adresse der Ressource erforderlich."
            if not self.api_version:
                fehler["api_version"] = "Für Azure OpenAI ist eine API-Version erforderlich."
        if teile is not None and (teile.scheme not in ("http", "https") or not teile.netloc):
            fehler["basis_url"] = "Bitte eine vollständige Adresse mit http:// oder https:// angeben."
        elif teile is not None:
            if teile.scheme == "http" and not _ist_lokale_adresse(teile.hostname):
                fehler["basis_url"] = ("Unverschlüsseltes http ist nur für Server im eigenen Netz erlaubt – bitte "
                                       "https verwenden.")
            if self.verarbeitungsort == self.Ort.LOKAL and not _ist_lokale_adresse(teile.hostname):
                fehler["verarbeitungsort"] = ("Die Adresse liegt nicht im eigenen Netz – Verarbeitungsort EU oder "
                                              "Drittland wählen.")
        if self.art in (self.Art.OPENAI, self.Art.AZURE_OPENAI) and not self.extern \
                and "verarbeitungsort" not in fehler and teile is not None and teile.hostname \
                and teile.hostname.endswith(("openai.com", "azure.com")):
            fehler["verarbeitungsort"] = "Dienste von OpenAI/Azure sind extern – Verarbeitungsort EU oder Drittland."
        # Externe OpenAI-/Azure-Dienste brauchen immer einen Schlüssel; lokale OpenAI-kompatible Server ggf. nicht
        if self.art != self.Art.OLLAMA and self.extern and not (self.api_schluessel or self.schluessel_env):
            fehler["api_schluessel"] = "API-Schlüssel speichern oder eine Umgebungsvariable angeben."
        if self.schluessel_env and not self.schluessel_env.replace("_", "").isalnum():
            fehler["schluessel_env"] = "Nur Buchstaben, Ziffern und Unterstrich."
        try:
            codes = K.pruefen(self.datenkategorien or [])
        except ValueError as exc:
            fehler["datenkategorien"] = str(exc)
            codes = []
        if K.TEST in codes:
            fehler["datenkategorien"] = "Die Testkategorie ist nicht freigebbar."
        if self.extern:
            nur_lokal = [K.NACH_CODE[c].name for c in codes if c in K.NACH_CODE and K.NACH_CODE[c].nur_lokal]
            personen = [K.NACH_CODE[c].name for c in codes if c in K.NACH_CODE and K.NACH_CODE[c].personenbezogen]
            if nur_lokal:
                fehler["datenkategorien"] = (f"„{', '.join(nur_lokal)}“ darf nur an lokal betriebene Anbieter "
                                             "übermittelt werden.")
            elif personen and not self.avv_geprueft:
                fehler["avv_geprueft"] = (f"Personenbezogene Kategorien ({', '.join(personen)}) an einen externen "
                                          "Dienst erst nach geprüfter Auftragsverarbeitung freigeben.")
        if fehler:
            raise ValidationError(fehler)

    def validate_constraints(self, exclude=None):
        # Das Standard-Flag wird beim Speichern exklusiv umgesetzt (views._speichern); DB-Constraint bleibt Absicherung
        super().validate_constraints(exclude={*(exclude or ()), "standard"})

    @property
    def freigebbar(self):
        return bool(self.letzter_test_ok)

    @classmethod
    def aktive(cls):
        return cls.objects.filter(aktiv=True).order_by("-standard", "name")


class KiProtokoll(models.Model):
    """Unveränderliches Übermittlungsprotokoll (Trigger ``ki_protokoll_unveraenderlich``, Migration 0002)."""

    class Status(models.TextChoices):
        OK = "OK", "Übermittelt"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt (nicht freigegeben)"
        FEHLER = "FEHLER", "Fehler / nicht erreichbar"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now, db_index=True)
    anbieter = models.ForeignKey(KiAnbieter, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="protokolle", verbose_name="Anbieter")
    anbieter_name = models.CharField("Anbieter (Name)", max_length=100, blank=True)
    art = models.CharField("Anbieterart", max_length=12, blank=True)
    modell = models.CharField("Modell", max_length=200, blank=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="+", verbose_name="Benutzer")
    benutzer_name = models.CharField("Benutzer (Name)", max_length=150, blank=True)
    zweck = models.CharField("Zweck", max_length=150)
    kategorien = models.JSONField("Datenkategorien", default=list, blank=True)
    status = models.CharField("Status", max_length=10, choices=Status.choices, db_index=True)
    meldung = models.CharField("Meldung", max_length=500, blank=True)
    dauer_ms = models.PositiveIntegerField("Dauer (ms)", null=True, blank=True)
    zeichen_gesendet = models.PositiveIntegerField("Zeichen gesendet", default=0)
    zeichen_empfangen = models.PositiveIntegerField("Zeichen empfangen", default=0)
    tokens_eingabe = models.PositiveIntegerField("Tokens Eingabe", null=True, blank=True)
    tokens_ausgabe = models.PositiveIntegerField("Tokens Ausgabe", null=True, blank=True)
    anfrage_sha256 = models.CharField("SHA-256 der Anfrage", max_length=64, blank=True,
                                      help_text="Prüfsumme der übermittelten Nachrichten – der Inhalt selbst wird "
                                                "nicht gespeichert.")

    class Meta:
        verbose_name = "KI-Übermittlung"
        verbose_name_plural = "KI-Übermittlungsprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.anbieter_name or '–'}: {self.zweck} ({self.get_status_display()})"

    def kategorien_namen(self):
        return [K.name(c) for c in self.kategorien or []]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Das KI-Übermittlungsprotokoll ist unveränderlich.")
        super().save(*args, **kwargs)
