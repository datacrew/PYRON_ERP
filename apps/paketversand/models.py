"""Paketversand über Versanddienstleister (P5 Feature E1).

* ``Versanddienstleister`` – DHL, DPD, UPS, GLS mit austauschbarem Adapter (``MOCK`` = Sandbox ohne Netz, Standard).
  Zugangsdaten werden mit Fernet verschlüsselt gespeichert (``apps.postfach.krypto``) oder – empfohlen – aus
  Umgebungsvariablen ``ERP_VERSAND_<CODE>_<FELD>`` gelesen; sie erscheinen nie im Klartext in Oberfläche/API/Log.
* ``Sendung`` – eine Sendung je Lieferschein (Versandauftrag beim Dienstleister) mit Sendungsnummer, Versandetikett
  (PDF/ZPL, SHA-256) und Status. Der Lieferschein selbst wird nie verändert (GoBD); Empfänger, Gewicht und Referenz
  werden als Kopie in der Sendung geführt.
* ``Packstueck`` – Packstücke der Sendung (1..n) mit Gewicht, Maßen und Paketnummer.
* ``Trackingereignis`` – Ereignisse der Sendungsverfolgung (nur Anfügen).
* ``Versandprotokoll`` – unveränderbares Protokoll aller Anlagen, Etiketten (mit Prüfsumme), Drucke, Statusabfragen,
  Stornos, Fehler und Zugangsdatenänderungen.

Datenbank-Trigger (Migration 0002): Protokoll, Trackingereignisse und Packstücke sind unveränderbar; Sendungen sind
nicht löschbar, Sendungsnummer und Etikett-Prüfsumme sind nach dem ersten Setzen fest, eine stornierte Sendung bleibt
storniert.
"""
import os

from django.conf import settings
from django.db import models

from apps.postfach.krypto import VerschluesseltesFeld


class PaketversandFehler(Exception):
    """Fachfehler im Paketversand (Oberfläche: Meldung, API: HTTP 409)."""


class AdresseUngueltig(PaketversandFehler):
    """Die Empfängeradresse ist unvollständig oder wurde vom Dienstleister abgelehnt."""


class Zeitueberschreitung(PaketversandFehler):
    """Der Dienstleister hat nicht rechtzeitig geantwortet (``ERP_VERSAND_TIMEOUT``)."""


class DienstleisterFehler(PaketversandFehler):
    """Technischer oder fachlicher Fehler der Dienstleister-Schnittstelle (Verbindung, Anmeldung, Antwort)."""


class Etikettformat(models.TextChoices):
    PDF = "PDF", "PDF (Laserdrucker / Etikett 100 × 150 mm)"
    ZPL = "ZPL", "ZPL (Zebra-Etikettendrucker, 203 dpi)"


class Versanddienstleister(models.Model):
    class Adapter(models.TextChoices):
        MOCK = "MOCK", "Mock / Sandbox (ohne Verbindung, Standard)"
        DHL = "DHL", "DHL Parcel DE Shipping API v2"
        DPD = "DPD", "DPD Cloud Webservice"
        UPS = "UPS", "UPS Shipping API (OAuth)"
        GLS = "GLS", "GLS ShipIT"

    ZUGANGSFELDER = ("benutzername", "passwort", "api_schluessel", "api_geheimnis", "kundennummer",
                     "abrechnungsnummer")

    code = models.CharField("Kürzel", max_length=10, unique=True, help_text="z. B. DHL, DPD, UPS, GLS.")
    name = models.CharField("Name", max_length=80)
    adapter = models.CharField("Adapter", max_length=6, choices=Adapter.choices, default=Adapter.MOCK,
                               help_text="„Mock“ erzeugt Sendungsnummern und Etiketten lokal ohne Verbindung "
                                         "(Test/Schulung). Echte Adapter senden an die Schnittstelle des "
                                         "Dienstleisters.")
    sandbox = models.BooleanField("Sandbox/Testsystem", default=True,
                                  help_text="Echte Adapter verwenden die Test-URL des Dienstleisters.")
    api_url = models.URLField("Abweichende API-URL", blank=True,
                              help_text="Leer = Standard-URL des Adapters (Sandbox bzw. Produktion).")
    benutzername = models.CharField("Benutzername", max_length=100, blank=True)
    passwort = VerschluesseltesFeld("Passwort", blank=True)
    api_schluessel = VerschluesseltesFeld("API-Schlüssel / Client-ID", blank=True)
    api_geheimnis = VerschluesseltesFeld("API-Geheimnis / Client-Secret / Token", blank=True)
    kundennummer = models.CharField("Kunden-/Kontonummer", max_length=40, blank=True,
                                    help_text="DHL: EKP, UPS: Shipper Number, GLS: Contact-ID, DPD: Kundennummer.")
    abrechnungsnummer = models.CharField("Abrechnungsnummer", max_length=40, blank=True,
                                         help_text="DHL: 14-stellige Abrechnungsnummer (EKP + Verfahren + Teilnahme).")
    produkt = models.CharField("Standardprodukt", max_length=30, blank=True,
                               help_text="z. B. DHL „V01PAK“, UPS „11“ (Standard), DPD „CL“, GLS „PARCEL“.")
    etikett_format = models.CharField("Etikettformat", max_length=3, choices=Etikettformat.choices,
                                      default=Etikettformat.PDF)
    etikettenvorlage = models.ForeignKey(
        "etiketten.Etikettenvorlage", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        limit_choices_to={"kontext": "VERSAND"}, verbose_name="Etikettenvorlage (A2)",
        help_text="Für lokal erzeugte Etiketten (Mock bzw. Dienstleister ohne eigenes Etikett). Leer = "
                  "Standardvorlage „Versandetikett 100 × 150“.")
    tracking_url = models.CharField("Link zur Sendungsverfolgung", max_length=200, blank=True,
                                    help_text="Platzhalter {nummer}, z. B. https://www.dhl.de/de/privatkunden/"
                                              "pakete-empfangen/verfolgen.html?piececode={nummer}")
    max_gewicht_kg = models.DecimalField("Höchstgewicht je Packstück (kg)", max_digits=6, decimal_places=2,
                                         default=31.5)
    aktiv = models.BooleanField("Aktiv", default=True)
    reihenfolge = models.PositiveSmallIntegerField("Reihenfolge", default=10)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Versanddienstleister"
        verbose_name_plural = "Versanddienstleister"
        ordering = ["reihenfolge", "code"]

    def __str__(self):
        return self.name

    def env_name(self, feld):
        return f"ERP_VERSAND_{self.code.upper()}_{feld.upper()}"

    def zugang(self, feld):
        """Zugangswert: Umgebungsvariable ``ERP_VERSAND_<CODE>_<FELD>`` hat Vorrang vor dem gespeicherten Wert."""
        if feld not in self.ZUGANGSFELDER:
            raise KeyError(feld)
        return os.environ.get(self.env_name(feld), "") or (getattr(self, feld) or "")

    def zugang_quelle(self, feld):
        """→ „Umgebung“, „gespeichert“ oder „–“ (ohne den Wert preiszugeben)."""
        if os.environ.get(self.env_name(feld)):
            return "Umgebung"
        return "gespeichert" if getattr(self, feld) else "–"

    @property
    def zugang_vollstaendig(self):
        if self.adapter == self.Adapter.MOCK:
            return True
        pflicht = {"DHL": ("benutzername", "passwort", "api_schluessel", "abrechnungsnummer"),
                   "DPD": ("benutzername", "api_geheimnis"), "UPS": ("api_schluessel", "api_geheimnis", "kundennummer"),
                   "GLS": ("benutzername", "passwort", "kundennummer")}.get(self.adapter, ())
        return all(self.zugang(f) for f in pflicht)

    def link(self, nummer):
        return self.tracking_url.replace("{nummer}", nummer) if self.tracking_url and nummer else ""


class Sendung(models.Model):
    class Status(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Angelegt (Etikett erzeugt)"
        GEDRUCKT = "GEDRUCKT", "Etikett gedruckt"
        UNTERWEGS = "UNTERWEGS", "Unterwegs"
        ZUGESTELLT = "ZUGESTELLT", "Zugestellt"
        PROBLEM = "PROBLEM", "Zustellproblem"
        STORNIERT = "STORNIERT", "Storniert"

    AKTIVE_STATI = (Status.ANGELEGT, Status.GEDRUCKT, Status.UNTERWEGS, Status.PROBLEM)
    STORNIERBAR = (Status.ANGELEGT, Status.GEDRUCKT)
    FARBEN = {"ANGELEGT": "secondary", "GEDRUCKT": "info", "UNTERWEGS": "primary", "ZUGESTELLT": "success",
              "PROBLEM": "warning", "STORNIERT": "dark"}

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    lieferung = models.ForeignKey("vertrieb.Lieferung", on_delete=models.PROTECT, related_name="sendungen",
                                  verbose_name="Lieferschein")
    dienstleister = models.ForeignKey(Versanddienstleister, on_delete=models.PROTECT, related_name="sendungen",
                                      verbose_name="Versanddienstleister")
    adapter = models.CharField("Adapter", max_length=6, choices=Versanddienstleister.Adapter.choices)
    sandbox = models.BooleanField("Testsendung (Mock/Sandbox)", default=True)
    produkt = models.CharField("Produkt", max_length=30, blank=True)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.ANGELEGT,
                              db_index=True)
    referenz = models.CharField("Referenz", max_length=50, blank=True, help_text="Lieferscheinnummer.")
    empfaenger_name = models.CharField("Empfänger", max_length=200)
    empfaenger_zusatz = models.CharField("Adresszusatz", max_length=100, blank=True)
    empfaenger_strasse = models.CharField("Straße und Hausnummer", max_length=200)
    empfaenger_plz = models.CharField("PLZ", max_length=10)
    empfaenger_ort = models.CharField("Ort", max_length=100)
    empfaenger_land = models.CharField("Land (ISO)", max_length=2, default="DE")
    empfaenger_email = models.EmailField("E-Mail (Zustellbenachrichtigung)", blank=True)
    empfaenger_telefon = models.CharField("Telefon", max_length=40, blank=True)
    gewicht_kg = models.DecimalField("Gesamtgewicht (kg)", max_digits=10, decimal_places=3, default=0)
    sendungsnummer = models.CharField("Sendungsnummer", max_length=60, blank=True, db_index=True)
    etikett = models.FileField("Versandetikett", upload_to="paketversand/%Y/%m/", blank=True)
    etikett_format = models.CharField("Etikettformat", max_length=3, choices=Etikettformat.choices,
                                      default=Etikettformat.PDF)
    etikett_sha256 = models.CharField("SHA-256 des Etiketts", max_length=64, blank=True)
    etikett_quelle = models.CharField("Etikett erzeugt durch", max_length=20, blank=True,
                                      help_text="„Dienstleister“ oder „A2-Vorlage“.")
    tracking_status = models.CharField("Letzter Verfolgungsstand", max_length=200, blank=True)
    tracking_aktualisiert = models.DateTimeField("Verfolgung abgefragt am", null=True, blank=True)
    zugestellt_am = models.DateTimeField("Zugestellt am", null=True, blank=True)
    storniert_am = models.DateTimeField("Storniert am", null=True, blank=True)
    storno_grund = models.CharField("Stornogrund", max_length=300, blank=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", verbose_name="Erstellt von")
    erstellt_am = models.DateTimeField("Erstellt am", auto_now_add=True)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Sendung"
        verbose_name_plural = "Sendungen"
        ordering = ["-erstellt_am", "-pk"]

    def __str__(self):
        return self.nummer

    @property
    def farbe(self):
        return self.FARBEN.get(self.status, "secondary")

    @property
    def aktiv(self):
        return self.status in self.AKTIVE_STATI

    @property
    def stornierbar(self):
        return self.status in self.STORNIERBAR

    @property
    def tracking_link(self):
        return self.dienstleister.link(self.sendungsnummer)

    @property
    def etikett_dateiname(self):
        return f"Versandetikett_{self.nummer}.{self.etikett_format.lower()}"


class Packstueck(models.Model):
    sendung = models.ForeignKey(Sendung, on_delete=models.PROTECT, related_name="packstuecke",
                                verbose_name="Sendung")
    lfd_nr = models.PositiveSmallIntegerField("Packstück-Nr.")
    gewicht_kg = models.DecimalField("Gewicht (kg)", max_digits=8, decimal_places=3)
    laenge_cm = models.PositiveSmallIntegerField("Länge (cm)", null=True, blank=True)
    breite_cm = models.PositiveSmallIntegerField("Breite (cm)", null=True, blank=True)
    hoehe_cm = models.PositiveSmallIntegerField("Höhe (cm)", null=True, blank=True)
    inhalt = models.CharField("Inhalt", max_length=100, blank=True)
    paketnummer = models.CharField("Paketnummer (Sendungsverfolgung)", max_length=60, blank=True)

    class Meta:
        verbose_name = "Packstück"
        verbose_name_plural = "Packstücke"
        ordering = ["sendung", "lfd_nr"]
        constraints = [models.UniqueConstraint(fields=["sendung", "lfd_nr"], name="paketversand_packstueck_nr")]

    def __str__(self):
        return f"{self.sendung_id}/{self.lfd_nr}"

    @property
    def masse(self):
        if self.laenge_cm and self.breite_cm and self.hoehe_cm:
            return f"{self.laenge_cm} × {self.breite_cm} × {self.hoehe_cm} cm"
        return ""


class Trackingereignis(models.Model):
    class Status(models.TextChoices):
        ANGEKUENDIGT = "ANGEKUENDIGT", "Elektronisch angekündigt"
        UNTERWEGS = "UNTERWEGS", "Unterwegs"
        ZUSTELLUNG = "ZUSTELLUNG", "In Zustellung"
        ZUGESTELLT = "ZUGESTELLT", "Zugestellt"
        PROBLEM = "PROBLEM", "Zustellproblem"
        RUECKLAUF = "RUECKLAUF", "Rücklauf an Absender"

    sendung = models.ForeignKey(Sendung, on_delete=models.PROTECT, related_name="ereignisse")
    zeitpunkt = models.DateTimeField("Zeitpunkt")
    status = models.CharField("Status", max_length=12, choices=Status.choices)
    code = models.CharField("Code des Dienstleisters", max_length=40, blank=True)
    text = models.CharField("Text", max_length=300, blank=True)
    ort = models.CharField("Ort", max_length=100, blank=True)
    erfasst_am = models.DateTimeField("Erfasst am", auto_now_add=True)

    class Meta:
        verbose_name = "Trackingereignis"
        verbose_name_plural = "Trackingereignisse"
        ordering = ["-zeitpunkt", "-pk"]
        constraints = [models.UniqueConstraint(fields=["sendung", "zeitpunkt", "status", "code"],
                                               name="paketversand_ereignis_eindeutig")]

    def __str__(self):
        return f"{self.sendung_id} {self.status} {self.zeitpunkt:%d.%m.%Y %H:%M}"


class Versandprotokoll(models.Model):
    """Unveränderbares Protokoll (Trigger, nur Anfügen)."""

    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Sendung angelegt"
        ETIKETT = "ETIKETT", "Etikett erzeugt / abgerufen"
        DRUCK = "DRUCK", "Etikett gedruckt"
        TRACKING = "TRACKING", "Status abgefragt"
        STORNIERT = "STORNIERT", "Storniert"
        FEHLER = "FEHLER", "Fehler der Schnittstelle"
        ZUGANG = "ZUGANG", "Dienstleister/Zugangsdaten geändert"

    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)
    aktion = models.CharField("Aktion", max_length=10, choices=Aktion.choices)
    lieferung = models.ForeignKey("vertrieb.Lieferung", null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="+", verbose_name="Lieferschein")
    sendung = models.ForeignKey(Sendung, null=True, blank=True, on_delete=models.PROTECT, related_name="protokoll")
    dienstleister = models.ForeignKey(Versanddienstleister, null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="+")
    sendungsnummer = models.CharField("Sendungsnummer", max_length=60, blank=True)
    pruefsumme = models.CharField("SHA-256", max_length=64, blank=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="+", verbose_name="Benutzer")
    text = models.CharField("Text", max_length=500, blank=True)
    daten = models.JSONField("Daten", default=dict, blank=True)

    class Meta:
        verbose_name = "Versandprotokolleintrag"
        verbose_name_plural = "Versandprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.aktion} {self.sendungsnummer} {self.zeitpunkt:%d.%m.%Y %H:%M}"
