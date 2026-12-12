"""Umsatzsteuer-Meldungen (P5 Feature E2): Umsatzsteuer-Voranmeldung (UStVA), Zusammenfassende Meldung (ZM) und
OSS-Meldung (One-Stop-Shop, je Mitgliedstaat) aus der Finanzbuchhaltung.

* ``UStEinstellung`` – Steuernummer im ELSTER-Format, Voranmeldungszeitraum, Dauerfristverlängerung, ZM-Zeitraum,
  OSS-Teilnahme, Steuerberater, Testmerker.
* ``Steuerzuordnung`` – ergänzt einen Fibu-Steuerschlüssel um die ZM-Art (L/S/D) bzw. das OSS-Bestimmungsland.
  Ohne Zuordnung gilt: Art „IGL“ → ZM-Art „L“ (innergemeinschaftliche Lieferung).
* ``UStMeldung`` – eine Meldung je Art und Zeitraum (Original oder Korrektur). Ablauf Entwurf → Freigabe durch den
  Steuerberater (dokumentiert) → Abgabe (Exportdateien mit SHA-256 archiviert, per Trigger festgeschrieben).
* ``UStMeldezeile`` – Kennzahl (UStVA), Partner-USt-IdNr. (ZM) bzw. Land/Steuersatz (OSS).
* ``UStProtokoll`` – unveränderliches Protokoll aller Aktionen.

Keine Direktübermittlung (kein ERiC) in v1: Die Dateien werden über die Steuerberater-Software bzw. die Portale
(ELSTER, BZStOnline) übermittelt. Formate vor dem Produktivbetrieb mit dem Steuerberater abstimmen.
"""
import hashlib

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models

from apps.zoll.models import EU_LAENDER

OSS_LAENDER = sorted(EU_LAENDER - {"DE"})
STEUERNUMMER13 = RegexValidator(r"^\d{13}$", "Steuernummer im 13-stelligen ELSTER-Format (ohne Trennzeichen).")


def sha256(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


class UStFehler(Exception):
    """Fachfehler (Status, Plausibilität, Zeitraum) mit deutscher Meldung."""


class UStEinstellung(models.Model):
    """Einstellungen (genau ein Datensatz, ``laden()``)."""

    steuernummer = models.CharField("Steuernummer (ELSTER-Format, 13 Ziffern)", max_length=13, blank=True,
                                    validators=[STEUERNUMMER13],
                                    help_text="Bundeseinheitliches Format: Finanzamtsnummer (4) + 0 + Bezirk/"
                                              "Unterscheidungsnummer (8), z. B. 9181081508155.")
    voranmeldung_quartal = models.BooleanField("UStVA vierteljährlich (statt monatlich)", default=False)
    dauerfristverlaengerung = models.BooleanField("Dauerfristverlängerung (Frist + 1 Monat)", default=False)
    zm_quartal = models.BooleanField("ZM vierteljährlich (innergem. Lieferungen ≤ 50.000 € je Quartal)",
                                     default=False)
    oss_teilnahme = models.BooleanField("Teilnahme am OSS-Verfahren (EU-Regelung)", default=False)
    berater_name = models.CharField("Steuerberater (Kanzlei)", max_length=120, blank=True)
    berater_nummer = models.CharField("Beraternummer", max_length=20, blank=True)
    testmerker = models.BooleanField("Testmerker in der ELSTER-Datei setzen", default=True,
                                     help_text="Bis zur Abstimmung mit dem Steuerberater eingeschaltet lassen.")
    geaendert_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="Geändert von")
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "USt-Einstellung"
        verbose_name_plural = "USt-Einstellungen"

    def __str__(self):
        return "Einstellungen Umsatzsteuer-Meldungen"

    @classmethod
    def laden(cls):
        return cls.objects.order_by("pk").first() or cls.objects.create()


class Steuerzuordnung(models.Model):
    class ZMArt(models.TextChoices):
        KEINE = "", "keine ZM"
        LIEFERUNG = "L", "L – Innergemeinschaftliche Warenlieferung"
        SONSTIGE = "S", "S – Sonstige Leistung (§ 3a Abs. 2 UStG)"
        DREIECK = "D", "D – Innergemeinschaftliches Dreiecksgeschäft"

    steuerschluessel = models.OneToOneField("fibu.Steuerschluessel", on_delete=models.CASCADE,
                                            related_name="ust_zuordnung", verbose_name="Steuerschlüssel")
    zm_art = models.CharField("ZM-Art", max_length=1, choices=ZMArt.choices, blank=True)
    oss_land = models.CharField("OSS-Bestimmungsland", max_length=2, blank=True,
                                choices=[("", "kein OSS")] + [(x, x) for x in OSS_LAENDER],
                                help_text="Umsätze mit diesem Schlüssel gehen in die OSS-Meldung, nicht in die UStVA.")
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Steuerschlüssel-Zuordnung"
        verbose_name_plural = "Steuerschlüssel-Zuordnungen"

    def __str__(self):
        return f"{self.steuerschluessel.code}: ZM {self.zm_art or '–'} / OSS {self.oss_land or '–'}"


class UStMeldung(models.Model):
    class Art(models.TextChoices):
        USTVA = "USTVA", "Umsatzsteuer-Voranmeldung"
        ZM = "ZM", "Zusammenfassende Meldung"
        OSS = "OSS", "OSS-Meldung"

    class Zeitraumtyp(models.TextChoices):
        MONAT = "MONAT", "Monat"
        QUARTAL = "QUARTAL", "Quartal"

    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        FREIGEGEBEN = "FREIGEGEBEN", "Vom Steuerberater freigegeben"
        ABGEGEBEN = "ABGEGEBEN", "Abgegeben"

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    art = models.CharField("Art", max_length=5, choices=Art.choices)
    jahr = models.PositiveIntegerField("Jahr")
    zeitraumtyp = models.CharField("Zeitraum", max_length=7, choices=Zeitraumtyp.choices)
    periode = models.PositiveSmallIntegerField("Monat bzw. Quartal")
    von = models.DateField("Von")
    bis = models.DateField("Bis")
    korrektur_von = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="korrekturen", verbose_name="Korrigiert Meldung")
    korrekturgrund = models.CharField("Grund der Korrektur", max_length=300, blank=True)
    status = models.CharField("Status", max_length=11, choices=Status.choices, default=Status.ENTWURF, db_index=True)
    anzahl_zeilen = models.PositiveIntegerField("Zeilen", default=0)
    summe_bemessung = models.DecimalField("Summe Bemessungsgrundlagen (€)", max_digits=16, decimal_places=2,
                                          default=0)
    summe_steuer = models.DecimalField("Summe Steuer bzw. Zahllast (€)", max_digits=16, decimal_places=2, default=0,
                                       help_text="UStVA: Kz 83 (− = Überschuss); OSS: Steuer gesamt; ZM: 0.")
    anzahl_buchungszeilen = models.PositiveIntegerField("Ausgewertete Buchungszeilen", default=0)
    werte_pruefsumme = models.CharField("SHA-256 der Werte", max_length=64, blank=True)
    berechnet_am = models.DateTimeField("Berechnet am", null=True, blank=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="Erstellt von")
    erstellt_am = models.DateTimeField("Erstellt am", auto_now_add=True)
    # Freigabe durch den Steuerberater (dokumentiert)
    stb_name = models.CharField("Freigegeben durch (Steuerberater)", max_length=120, blank=True)
    stb_datum = models.DateField("Freigabe am", null=True, blank=True)
    stb_vermerk = models.CharField("Vermerk zur Freigabe", max_length=500, blank=True)
    freigabe_erfasst_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                             on_delete=models.SET_NULL, related_name="+",
                                             verbose_name="Freigabe erfasst von")
    freigabe_erfasst_am = models.DateTimeField("Freigabe erfasst am", null=True, blank=True)
    # Abgabe (festgeschrieben)
    abgegeben_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="Abgegeben von")
    abgegeben_am = models.DateTimeField("Abgegeben (festgeschrieben) am", null=True, blank=True)
    uebermittelt_am = models.DateField("Übermittelt am", null=True, blank=True)
    transferticket = models.CharField("Transferticket / Eingangsbestätigung", max_length=60, blank=True)
    dateiname = models.CharField("Dateiname (ohne Endung)", max_length=60, blank=True)
    xml_datei = models.TextField("XML-Datei", blank=True)
    csv_datei = models.TextField("CSV-Datei", blank=True)
    pruefsumme_xml = models.CharField("SHA-256 XML", max_length=64, blank=True)
    pruefsumme_csv = models.CharField("SHA-256 CSV", max_length=64, blank=True)

    class Meta:
        verbose_name = "Umsatzsteuer-Meldung"
        verbose_name_plural = "Umsatzsteuer-Meldungen"
        ordering = ["-jahr", "-von", "art", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["art", "jahr", "zeitraumtyp", "periode"],
                                    condition=models.Q(korrektur_von__isnull=True), name="ust_ein_original_je_zeitraum"),
            models.CheckConstraint(condition=models.Q(periode__gte=1, periode__lte=12), name="ust_periode_1_12"),
            models.CheckConstraint(condition=models.Q(von__lte=models.F("bis")), name="ust_von_vor_bis"),
        ]

    def __str__(self):
        return f"{self.nummer} {self.get_art_display()} {self.zeitraum_text}"

    @property
    def zeitraum_text(self):
        if self.zeitraumtyp == self.Zeitraumtyp.QUARTAL:
            return f"Q{self.periode}/{self.jahr}"
        return f"{self.periode:02d}/{self.jahr}"

    @property
    def ist_entwurf(self):
        return self.status == self.Status.ENTWURF

    @property
    def ist_abgegeben(self):
        return self.status == self.Status.ABGEGEBEN

    @property
    def ist_korrektur(self):
        return self.korrektur_von_id is not None

    @property
    def pruefsummen_ok(self):
        if not self.ist_abgegeben:
            return None
        return sha256(self.xml_datei) == self.pruefsumme_xml and sha256(self.csv_datei) == self.pruefsumme_csv


class UStMeldezeile(models.Model):
    meldung = models.ForeignKey(UStMeldung, on_delete=models.CASCADE, related_name="zeilen")
    nr = models.PositiveIntegerField("Nr.")
    kennzahl = models.CharField("Kennzahl", max_length=4, blank=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=200, blank=True)
    land = models.CharField("Land", max_length=2, blank=True)
    ust_id = models.CharField("USt-IdNr.", max_length=20, blank=True)
    partner = models.ForeignKey("stammdaten.Geschaeftspartner", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="+", verbose_name="Partner")
    zm_art = models.CharField("ZM-Art", max_length=1, blank=True)
    satz = models.DecimalField("Steuersatz %", max_digits=5, decimal_places=2, null=True, blank=True)
    bemessung = models.DecimalField("Bemessungsgrundlage exakt (€)", max_digits=16, decimal_places=2, null=True,
                                    blank=True)
    wert = models.DecimalField("Gemeldeter Wert (€)", max_digits=16, decimal_places=2, default=0,
                               help_text="UStVA/ZM: Bemessungsgrundlage in vollen Euro bzw. Steuer in Cent.")
    steuer = models.DecimalField("Steuer (€)", max_digits=16, decimal_places=2, null=True, blank=True)
    anzahl = models.PositiveIntegerField("Buchungszeilen", default=0)

    class Meta:
        verbose_name = "Meldezeile"
        verbose_name_plural = "Meldezeilen"
        ordering = ["meldung", "nr"]
        constraints = [models.UniqueConstraint(fields=["meldung", "nr"], name="ust_zeile_nr_eindeutig")]

    def __str__(self):
        return f"{self.meldung.nummer}/{self.nr} {self.kennzahl or self.ust_id or self.land}"


class UStProtokoll(models.Model):
    class Aktion(models.TextChoices):
        ERSTELLT = "ERSTELLT", "Erstellt"
        BERECHNET = "BERECHNET", "Neu berechnet"
        FREIGEGEBEN = "FREIGEGEBEN", "Freigabe Steuerberater"
        FREIGABE_ZURUECK = "FREIGABE_ZURUECK", "Freigabe zurückgenommen"
        ABGEGEBEN = "ABGEGEBEN", "Abgegeben und festgeschrieben"
        KORREKTUR = "KORREKTUR", "Korrektur angelegt"
        VERWORFEN = "VERWORFEN", "Entwurf verworfen"
        EXPORT = "EXPORT", "Datei heruntergeladen"
        EINSTELLUNG = "EINSTELLUNG", "Einstellung/Zuordnung geändert"

    meldung = models.ForeignKey(UStMeldung, null=True, blank=True, on_delete=models.SET_NULL, related_name="protokoll")
    meldung_nummer = models.CharField("Meldung", max_length=30, blank=True)
    aktion = models.CharField("Aktion", max_length=16, choices=Aktion.choices)
    text = models.CharField("Text", max_length=500, blank=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+", verbose_name="Benutzer")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)

    class Meta:
        verbose_name = "USt-Protokolleintrag"
        verbose_name_plural = "USt-Protokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.meldung_nummer} {self.get_aktion_display()}"
