"""Kunden-/Lieferantenportal (P5 Feature E8).

* ``PortalBenutzer`` – eigener Benutzer des Portals, getrennt von internen Django-Benutzern und Rollen. Jeder
  Portalbenutzer gehört zu genau einem Geschäftspartner (Kunde bzw. Lieferant) und sieht ausschließlich dessen
  Daten. Passwort nur als Hash (Django-Hasher), Einladung bzw. Passwort-Rücksetzung über Einmal-Token (in der
  Datenbank nur der SHA-256 des Tokens), automatische Sperre nach Fehlversuchen, manuelle Sperre/Deaktivierung.
  Portalbenutzer werden nie gelöscht (das Zugriffsprotokoll verweist auf sie).
* ``Lieferantenbestaetigung`` – Bestellbestätigung bzw. Liefertermin-Rückmeldung eines Lieferanten. Sie verändert
  die Bestellung nicht; intern wird sie übernommen (Liefertermine in die Bestellpositionen) oder verworfen. Der
  Inhalt der Rückmeldung ist per Trigger unveränderbar, entschiedene Bestätigungen insgesamt.
* ``PortalProtokoll`` – append-only Zugriffsprotokoll (Anmeldung, Ansicht, Download, Bestätigung, Verwaltung);
  UPDATE/DELETE per Trigger verboten.
"""
import hashlib

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from apps.einkauf.models import Bestellung
from apps.stammdaten.models import Geschaeftspartner

BENUTZER = settings.AUTH_USER_MODEL


def sha256(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


class PortalFehler(Exception):
    """Fachfehler im Portal bzw. in der Portalverwaltung mit deutscher Meldung."""


class PortalBenutzer(models.Model):
    class Rolle(models.TextChoices):
        KUNDE = "KUNDE", "Kunde – Belege, Auftrags- und Lieferstatus"
        KUNDE_BUCHHALTUNG = "KUNDE_BH", "Kunde – zusätzlich offene Posten"
        LIEFERANT = "LIEFERANT", "Lieferant – Bestellungen und Bestätigungen"

    class TokenArt(models.TextChoices):
        EINLADUNG = "EINLADUNG", "Einladung"
        RESET = "RESET", "Passwort-Rücksetzung"

    KUNDENROLLEN = (Rolle.KUNDE, Rolle.KUNDE_BUCHHALTUNG)

    email = models.EmailField("E-Mail (Anmeldename)", max_length=200)
    name = models.CharField("Name", max_length=200)
    rolle = models.CharField("Portalrolle", max_length=10, choices=Rolle.choices, default=Rolle.KUNDE)
    partner = models.ForeignKey(Geschaeftspartner, on_delete=models.PROTECT, related_name="portalbenutzer",
                                verbose_name="Geschäftspartner")
    passwort = models.CharField("Passwort (Hash)", max_length=128, blank=True, editable=False)
    aktiv = models.BooleanField("Aktiv", default=True,
                                help_text="Deaktivierte Portalbenutzer können sich nicht mehr anmelden.")
    gesperrt = models.BooleanField("Gesperrt", default=False)
    gesperrt_grund = models.CharField("Sperrgrund", max_length=200, blank=True)
    fehlversuche = models.PositiveSmallIntegerField("Fehlversuche in Folge", default=0, editable=False)
    gesperrt_bis = models.DateTimeField("Automatisch gesperrt bis", null=True, blank=True, editable=False)
    token_hash = models.CharField("Token (SHA-256)", max_length=64, blank=True, editable=False, db_index=True)
    token_art = models.CharField("Token-Art", max_length=10, choices=TokenArt.choices, blank=True, editable=False)
    token_ablauf = models.DateTimeField("Token gültig bis", null=True, blank=True, editable=False)
    sitzungs_version = models.PositiveIntegerField("Sitzungsversion", default=1, editable=False,
                                                   help_text="Erhöht bei Sperre/Passwortwechsel – beendet alle "
                                                             "bestehenden Portalsitzungen.")
    passwort_geaendert_am = models.DateTimeField("Passwort gesetzt am", null=True, blank=True, editable=False)
    letzte_anmeldung = models.DateTimeField("Letzte Anmeldung", null=True, blank=True, editable=False)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                     verbose_name="Angelegt von")
    erstellt_am = models.DateTimeField("Angelegt am", default=timezone.now)

    class Meta:
        verbose_name = "Portalbenutzer"
        verbose_name_plural = "Portalbenutzer"
        ordering = ["partner__name", "name", "pk"]
        constraints = [models.UniqueConstraint(Lower("email"), name="portal_email_eindeutig")]

    def __str__(self):
        return f"{self.name} <{self.email}>"

    @property
    def ist_kunde(self):
        return self.rolle in self.KUNDENROLLEN

    @property
    def ist_lieferant(self):
        return self.rolle == self.Rolle.LIEFERANT

    @property
    def darf_offene_posten(self):
        return self.rolle == self.Rolle.KUNDE_BUCHHALTUNG

    @property
    def hat_passwort(self):
        return bool(self.passwort) and not self.passwort.startswith("!")

    @property
    def automatisch_gesperrt(self):
        return bool(self.gesperrt_bis and self.gesperrt_bis > timezone.now())

    @property
    def status_text(self):
        if not self.aktiv:
            return "Deaktiviert"
        if self.gesperrt:
            return "Gesperrt"
        if self.automatisch_gesperrt:
            return "Vorübergehend gesperrt (Fehlversuche)"
        if not self.hat_passwort:
            return "Eingeladen"
        return "Aktiv"

    @property
    def status_farbe(self):
        return {"Aktiv": "success", "Eingeladen": "info", "Deaktiviert": "secondary"}.get(self.status_text, "danger")


class Lieferantenbestaetigung(models.Model):
    class Art(models.TextChoices):
        BESTAETIGT = "BESTAETIGT", "Bestellung bestätigt (Termin wie bestellt)"
        TERMIN = "TERMIN", "Bestätigt mit abweichendem Liefertermin"
        ABGELEHNT = "ABGELEHNT", "Nicht lieferbar / abgelehnt"

    class Status(models.TextChoices):
        NEU = "NEU", "Neu (ungeprüft)"
        UEBERNOMMEN = "UEBERNOMMEN", "Übernommen"
        VERWORFEN = "VERWORFEN", "Nicht übernommen"

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    bestellung = models.ForeignKey(Bestellung, on_delete=models.PROTECT, related_name="portal_bestaetigungen",
                                   verbose_name="Bestellung")
    portal_benutzer = models.ForeignKey(PortalBenutzer, on_delete=models.PROTECT, related_name="bestaetigungen",
                                        verbose_name="Portalbenutzer")
    art = models.CharField("Rückmeldung", max_length=10, choices=Art.choices, default=Art.BESTAETIGT)
    liefertermin = models.DateField("Bestätigter Liefertermin", null=True, blank=True)
    auftragsnummer_lieferant = models.CharField("Auftragsnummer des Lieferanten", max_length=60, blank=True)
    bemerkung = models.TextField("Bemerkung", max_length=1000, blank=True)
    positionen = models.JSONField("Termine je Position", default=list, blank=True,
                                  help_text="[{position_id, position, artikel, menge, liefertermin}, …]")
    status = models.CharField("Status", max_length=11, choices=Status.choices, default=Status.NEU, db_index=True)
    bearbeitet_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                       verbose_name="Bearbeitet von")
    bearbeitet_am = models.DateTimeField("Bearbeitet am", null=True, blank=True)
    bearbeitung_text = models.CharField("Vermerk", max_length=300, blank=True)
    erstellt_am = models.DateTimeField("Eingegangen am", default=timezone.now)

    class Meta:
        verbose_name = "Lieferantenbestätigung"
        verbose_name_plural = "Lieferantenbestätigungen"
        ordering = ["-erstellt_am", "-pk"]
        constraints = [models.CheckConstraint(condition=~Q(art="TERMIN") | Q(liefertermin__isnull=False)
                                              | ~Q(positionen=[]), name="portal_lb_termin_noetig")]

    def __str__(self):
        return f"{self.nummer} zu {self.bestellung.nummer}"


class PortalProtokoll(models.Model):
    class Aktion(models.TextChoices):
        ANMELDUNG = "ANMELDUNG", "Anmeldung"
        FEHLVERSUCH = "FEHLVERSUCH", "Anmeldung fehlgeschlagen"
        BLOCKIERT = "BLOCKIERT", "Anmeldung blockiert (Rate-Limit/Sperre)"
        AUTO_SPERRE = "AUTO_SPERRE", "Automatisch gesperrt (Fehlversuche)"
        ABMELDUNG = "ABMELDUNG", "Abmeldung"
        ABGELAUFEN = "ABGELAUFEN", "Sitzung abgelaufen"
        ANSICHT = "ANSICHT", "Ansicht"
        DOWNLOAD = "DOWNLOAD", "PDF-Download"
        VERWEIGERT = "VERWEIGERT", "Zugriff verweigert"
        BESTAETIGUNG = "BESTAETIGUNG", "Lieferantenbestätigung erfasst"
        PASSWORT = "PASSWORT", "Passwort gesetzt"
        RESET_ANGEFORDERT = "RESET_ANF", "Passwort-Rücksetzung angefordert"
        ANGELEGT = "ANGELEGT", "Portalbenutzer angelegt"
        EINGELADEN = "EINGELADEN", "Einladung erstellt"
        GEAENDERT = "GEAENDERT", "Portalbenutzer geändert"
        GESPERRT = "GESPERRT", "Gesperrt"
        ENTSPERRT = "ENTSPERRT", "Entsperrt"
        DEAKTIVIERT = "DEAKTIVIERT", "Deaktiviert"
        LB_UEBERNOMMEN = "LB_UEBERN", "Bestätigung übernommen"
        LB_VERWORFEN = "LB_VERWORF", "Bestätigung nicht übernommen"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now, db_index=True)
    aktion = models.CharField("Aktion", max_length=12, choices=Aktion.choices)
    portal_benutzer = models.ForeignKey(PortalBenutzer, null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="protokoll", verbose_name="Portalbenutzer")
    partner = models.ForeignKey(Geschaeftspartner, null=True, blank=True, on_delete=models.PROTECT,
                                related_name="+", verbose_name="Geschäftspartner")
    email = models.CharField("Angegebene E-Mail", max_length=200, blank=True)
    objekt = models.CharField("Objekt", max_length=120, blank=True)
    pfad = models.CharField("Pfad", max_length=250, blank=True)
    ip = models.GenericIPAddressField("IP-Adresse", null=True, blank=True)
    user_agent = models.CharField("Browser", max_length=200, blank=True)
    text = models.CharField("Text", max_length=500, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                 verbose_name="Interner Benutzer")

    class Meta:
        verbose_name = "Portal-Zugriffsprotokoll"
        verbose_name_plural = "Portal-Zugriffsprotokoll"
        ordering = ["-zeitpunkt", "-pk"]
        indexes = [models.Index(fields=["aktion", "ip", "zeitpunkt"], name="portal_prot_ratelimit")]

    def __str__(self):
        return f"{timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M} {self.get_aktion_display()} {self.objekt}"
