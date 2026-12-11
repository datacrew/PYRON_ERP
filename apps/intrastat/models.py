"""Intrastat-Meldungen (P5 Feature C2): Eingang aus Wareneingängen, Versendung aus Lieferscheinen.

* ``IntrastatEinstellung`` – Melder-ID (Bundesland des Finanzamts + Steuernummer + Unterscheidungsnummer), Standards
  für Art des Geschäfts, Verkehrszweig und Bundesland, Meldeschwellen, Testkennzeichen.
* ``Intrastatmeldung`` – eine Monatsmeldung je Richtung (Original oder Berichtigung). Abgeschlossene Meldungen sind
  samt Exportdateien (INSTAT/XML, CSV) und SHA-256-Prüfsummen per PostgreSQL-Trigger unveränderbar (GoBD).
* ``Intrastatposition`` – aggregiert je Warennummer, Partnerland, Ursprungsland, Art des Geschäfts, Verkehrszweig,
  Bundesland und USt-IdNr. des Partners.
* ``Intrastatquelle`` – Einzelvorgänge (Wareneingangs- bzw. Lieferscheinposition) für die Nachvollziehbarkeit.

Keine direkte Übermittlung: Die Dateien werden manuell in IDEV hochgeladen. Formate und Schwellen sind vor dem
Produktivbetrieb mit Steuerberater/Destatis abzugleichen.
"""
import hashlib
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models

from apps.zoll.models import EU_LAENDER

# Partnerländer: EU ohne Deutschland, dazu Nordirland (XI) für Warenverkehr nach dem Brexit-Protokoll
PARTNERLAENDER = (EU_LAENDER - {"DE"}) | {"XI"}
# Länderpräfix der USt-IdNr., wo er vom ISO-Code abweicht
UST_PRAEFIX = {"GR": "EL"}

ART_DES_GESCHAEFTS = [
    ("11", "11 – Endgültiger Kauf/Verkauf"),
    ("12", "12 – Direkthandel mit/für Privatpersonen"),
    ("21", "21 – Rücksendung von Waren"),
    ("22", "22 – Ersatz für zurückgesandte Waren"),
    ("23", "23 – Ersatz für nicht zurückgesandte Waren"),
    ("31", "31 – Lieferung an/von Lager (ohne Kauf)"),
    ("32", "32 – Ansichts-/Probesendung"),
    ("33", "33 – Finanzierungsleasing"),
    ("34", "34 – Unentgeltliche Übertragung"),
    ("41", "41 – Lohnveredelung (Rückkehr vorgesehen)"),
    ("42", "42 – Lohnveredelung (keine Rückkehr)"),
    ("51", "51 – Rückkehr nach Lohnveredelung"),
    ("52", "52 – Rückkehr nach Lohnveredelung (keine Rückkehr)"),
    ("71", "71 – Zollverfahren (Überführung)"),
    ("72", "72 – Zollverfahren (Versendung)"),
    ("91", "91 – Miete, Leihe, Operating-Leasing > 24 Monate"),
    ("99", "99 – Sonstige"),
]
VERKEHRSZWEIGE = [
    ("1", "1 – Seeverkehr"), ("2", "2 – Eisenbahnverkehr"), ("3", "3 – Straßenverkehr"), ("4", "4 – Luftverkehr"),
    ("5", "5 – Postsendungen"), ("7", "7 – Feste Transporteinrichtungen"), ("8", "8 – Binnenschifffahrt"),
    ("9", "9 – Eigener Antrieb"),
]
BUNDESLAENDER = [
    ("01", "01 – Schleswig-Holstein"), ("02", "02 – Hamburg"), ("03", "03 – Niedersachsen"), ("04", "04 – Bremen"),
    ("05", "05 – Nordrhein-Westfalen"), ("06", "06 – Hessen"), ("07", "07 – Rheinland-Pfalz"),
    ("08", "08 – Baden-Württemberg"), ("09", "09 – Bayern"), ("10", "10 – Saarland"), ("11", "11 – Berlin"),
    ("12", "12 – Brandenburg"), ("13", "13 – Mecklenburg-Vorpommern"), ("14", "14 – Sachsen"),
    ("15", "15 – Sachsen-Anhalt"), ("16", "16 – Thüringen"),
]
BUNDESLAENDER_MIT_AUSLAND = BUNDESLAENDER + [("99", "99 – Ausländischer Ursprung (nur Versendung)")]

ZIFFERN2 = RegexValidator(r"^\d{2}$", "Zwei Ziffern angeben.")
ZIFFERN3 = RegexValidator(r"^\d{3}$", "Drei Ziffern angeben.")
STEUERNUMMER = RegexValidator(r"^\d{10,11}$", "Steuernummer ohne Trennzeichen, 10 oder 11 Ziffern.")


def runden(wert):
    """Auf volle Einheiten (kg bzw. €) kaufmännisch runden; Werte zwischen 0 und 1 werden zu 1 (Destatis)."""
    wert = Decimal(wert or 0)
    if wert <= 0:
        return 0
    return max(1, int(wert.quantize(Decimal(1), ROUND_HALF_UP)))


def sha256(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


class IntrastatFehler(Exception):
    """Fachfehler (Status, Plausibilität, Zeitraum) mit deutscher Meldung."""


class IntrastatEinstellung(models.Model):
    """Einstellungen (genau ein Datensatz, ``laden()``)."""

    bundesland_finanzamt = models.CharField("Bundesland-Schlüssel des Finanzamts", max_length=2, blank=True,
                                            validators=[ZIFFERN2], help_text="Erste 2 Stellen der Melder-ID, z. B. 09.")
    steuernummer = models.CharField("Steuernummer (ohne Trennzeichen)", max_length=11, blank=True,
                                    validators=[STEUERNUMMER],
                                    help_text="11-stellig; eine 10-stellige Nummer wird mit „0“ ergänzt.")
    unterscheidungsnummer = models.CharField("Unterscheidungsnummer", max_length=3, default="000",
                                             validators=[ZIFFERN3])
    region = models.CharField("Bundesland (Bestimmung/Ursprung der Ware)", max_length=2, choices=BUNDESLAENDER,
                              default="09")
    art_des_geschaefts = models.CharField("Standard: Art des Geschäfts", max_length=2, choices=ART_DES_GESCHAEFTS,
                                          default="11")
    verkehrszweig = models.CharField("Standard: Verkehrszweig", max_length=1, choices=VERKEHRSZWEIGE, default="3")
    ansprechpartner = models.CharField("Ansprechpartner", max_length=30, blank=True)
    telefon = models.CharField("Telefon", max_length=30, blank=True)
    email = models.CharField("E-Mail", max_length=30, blank=True)
    testmeldung = models.BooleanField("Testkennzeichen setzen (testIndicator)", default=True,
                                      help_text="Bis zur Abstimmung mit Destatis eingeschaltet lassen.")
    schwelle_eingang = models.DecimalField("Meldeschwelle Eingang (€/Jahr)", max_digits=14, decimal_places=2,
                                           default=Decimal("3000000"))
    schwelle_versendung = models.DecimalField("Meldeschwelle Versendung (€/Jahr)", max_digits=14, decimal_places=2,
                                              default=Decimal("1000000"))
    pflicht_eingang = models.BooleanField("Eingang immer meldepflichtig (manuell)", default=False)
    pflicht_versendung = models.BooleanField("Versendung immer meldepflichtig (manuell)", default=False)
    geaendert_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="Geändert von")
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Intrastat-Einstellung"
        verbose_name_plural = "Intrastat-Einstellungen"

    def __str__(self):
        return "Intrastat-Einstellungen"

    @classmethod
    def laden(cls):
        obj = cls.objects.order_by("pk").first()
        return obj or cls.objects.create()

    @property
    def melder_id(self):
        """16 Stellen: Bundesland (2) + Steuernummer (11) + Unterscheidungsnummer (3)."""
        stnr = self.steuernummer or ""
        if len(stnr) == 10:
            stnr += "0"
        return f"{self.bundesland_finanzamt}{stnr}{self.unterscheidungsnummer}"

    @property
    def melder_id_gueltig(self):
        mid = self.melder_id
        return len(mid) == 16 and mid.isdigit()


class Intrastatmeldung(models.Model):
    class Richtung(models.TextChoices):
        EINGANG = "EINGANG", "Eingang"
        VERSENDUNG = "VERSENDUNG", "Versendung"

    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Abgeschlossen"

    class Art(models.TextChoices):
        ORIGINAL = "ORIGINAL", "Originalmeldung"
        BERICHTIGUNG = "BERICHTIGUNG", "Berichtigungsmeldung"

    FLOW = {"EINGANG": "A", "VERSENDUNG": "D"}

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    richtung = models.CharField("Richtung", max_length=10, choices=Richtung.choices)
    jahr = models.PositiveIntegerField("Jahr")
    monat = models.PositiveSmallIntegerField("Monat")
    art = models.CharField("Art", max_length=12, choices=Art.choices, default=Art.ORIGINAL)
    berichtigt = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="berichtigungen", verbose_name="Berichtigt Meldung")
    berichtigungsgrund = models.CharField("Grund der Berichtigung", max_length=300, blank=True)
    status = models.CharField("Status", max_length=13, choices=Status.choices, default=Status.ENTWURF, db_index=True)
    anzahl_positionen = models.PositiveIntegerField("Positionen", default=0)
    summe_masse_kg = models.DecimalField("Eigenmasse gesamt (kg)", max_digits=16, decimal_places=3, default=0)
    summe_rechnungsbetrag = models.DecimalField("Rechnungsbetrag gesamt (€)", max_digits=16, decimal_places=2,
                                                default=0)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="Erstellt von")
    erstellt_am = models.DateTimeField("Erstellt am", auto_now_add=True)
    erfasst_am = models.DateTimeField("Daten erfasst am", null=True, blank=True)
    abgeschlossen_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name="+", verbose_name="Abgeschlossen von")
    abgeschlossen_am = models.DateTimeField("Abgeschlossen am", null=True, blank=True)
    dateiname = models.CharField("Dateiname (ohne Endung)", max_length=40, blank=True)
    xml_datei = models.TextField("INSTAT/XML-Datei", blank=True)
    csv_datei = models.TextField("CSV-Datei", blank=True)
    pruefsumme_xml = models.CharField("SHA-256 XML", max_length=64, blank=True)
    pruefsumme_csv = models.CharField("SHA-256 CSV", max_length=64, blank=True)

    class Meta:
        verbose_name = "Intrastat-Meldung"
        verbose_name_plural = "Intrastat-Meldungen"
        ordering = ["-jahr", "-monat", "richtung", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["richtung", "jahr", "monat"], condition=models.Q(art="ORIGINAL"),
                                    name="intrastat_ein_original_je_monat"),
            models.CheckConstraint(condition=models.Q(monat__gte=1, monat__lte=12), name="intrastat_monat_1_12"),
        ]

    def __str__(self):
        return f"{self.nummer} {self.get_richtung_display()} {self.bezugsmonat}"

    @property
    def bezugsmonat(self):
        return f"{self.jahr}-{self.monat:02d}"

    @property
    def flow_code(self):
        return self.FLOW[self.richtung]

    @property
    def ist_entwurf(self):
        return self.status == self.Status.ENTWURF

    @property
    def pruefsummen_ok(self):
        """Archivprüfung: gespeicherte Dateien passen zu den beim Abschluss berechneten Prüfsummen."""
        if self.ist_entwurf:
            return None
        return sha256(self.xml_datei) == self.pruefsumme_xml and sha256(self.csv_datei) == self.pruefsumme_csv


class Intrastatposition(models.Model):
    meldung = models.ForeignKey(Intrastatmeldung, on_delete=models.CASCADE, related_name="positionen")
    nr = models.PositiveIntegerField("Pos.")
    warennummer = models.CharField("Warennummer (KN-8)", max_length=8)
    warenbezeichnung = models.CharField("Warenbezeichnung", max_length=105, blank=True)
    partnerland = models.CharField("Partnerland", max_length=2)
    ursprungsland = models.CharField("Ursprungsland", max_length=2, blank=True)
    art_des_geschaefts = models.CharField("Art des Geschäfts", max_length=2, choices=ART_DES_GESCHAEFTS)
    verkehrszweig = models.CharField("Verkehrszweig", max_length=1, choices=VERKEHRSZWEIGE)
    region = models.CharField("Bundesland", max_length=2, choices=BUNDESLAENDER_MIT_AUSLAND)
    partner_ust_id = models.CharField("USt-IdNr. des Partners", max_length=20, blank=True)
    lieferbedingung = models.CharField("Lieferbedingung (Info)", max_length=100, blank=True)
    masse_kg = models.DecimalField("Eigenmasse (kg)", max_digits=14, decimal_places=3, default=0)
    besondere_einheit = models.CharField("Besondere Maßeinheit", max_length=10, blank=True)
    menge_besondere_einheit = models.DecimalField("Menge in besonderer Maßeinheit", max_digits=14, decimal_places=3,
                                                  null=True, blank=True)
    rechnungsbetrag = models.DecimalField("Rechnungsbetrag (€)", max_digits=14, decimal_places=2, default=0)
    statistischer_wert = models.DecimalField("Statistischer Wert (€)", max_digits=14, decimal_places=2, null=True,
                                             blank=True)
    anzahl_quellen = models.PositiveIntegerField("Vorgänge", default=0)
    manuell_geaendert = models.BooleanField("Manuell korrigiert", default=False)

    class Meta:
        verbose_name = "Intrastat-Position"
        verbose_name_plural = "Intrastat-Positionen"
        ordering = ["meldung", "nr"]
        constraints = [models.UniqueConstraint(fields=["meldung", "nr"], name="intrastat_position_nr_eindeutig")]

    def __str__(self):
        return f"{self.meldung.nummer}/{self.nr} {self.warennummer} {self.partnerland}"

    @property
    def masse_gerundet(self):
        return runden(self.masse_kg)

    @property
    def betrag_gerundet(self):
        return runden(self.rechnungsbetrag)

    @property
    def stat_wert_gerundet(self):
        return runden(self.statistischer_wert) if self.statistischer_wert is not None else None

    @property
    def menge_su_gerundet(self):
        return runden(self.menge_besondere_einheit) if self.menge_besondere_einheit is not None else None


class Intrastatquelle(models.Model):
    """Einzelvorgang einer Position (Wareneingangs- oder Lieferscheinposition)."""

    meldung = models.ForeignKey(Intrastatmeldung, on_delete=models.CASCADE, related_name="quellen")
    position = models.ForeignKey(Intrastatposition, on_delete=models.CASCADE, related_name="quellen")
    we_position = models.ForeignKey("wareneingang.WEPosition", null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="+", verbose_name="Wareneingangsposition")
    liefer_position = models.ForeignKey("vertrieb.LieferPosition", null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="+", verbose_name="Lieferscheinposition")
    datum = models.DateField("Datum")
    beleg = models.CharField("Beleg", max_length=60)
    partner = models.ForeignKey("stammdaten.Geschaeftspartner", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="+", verbose_name="Partner")
    artikel = models.ForeignKey("stammdaten.Artikel", on_delete=models.PROTECT, related_name="+",
                                verbose_name="Artikel")
    menge = models.DecimalField("Menge", max_digits=14, decimal_places=3)
    masse_kg = models.DecimalField("Eigenmasse (kg)", max_digits=14, decimal_places=3, default=0)
    betrag = models.DecimalField("Rechnungsbetrag (€)", max_digits=14, decimal_places=2, default=0)
    hinweis = models.CharField("Hinweis", max_length=200, blank=True)

    class Meta:
        verbose_name = "Intrastat-Vorgang"
        verbose_name_plural = "Intrastat-Vorgänge"
        ordering = ["position", "datum", "pk"]

    def __str__(self):
        return f"{self.beleg} {self.artikel_id}"
