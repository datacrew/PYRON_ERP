"""Zoll-Stammdaten & Einfuhr-Referenzkalkulation (P5 Feature C1).

* ``Zollsatz``: Zollsatz je Warennummer (Präfix, 2–10 Ziffern) und Ursprungsland (leer = alle Drittländer,
  „erga omnes“) mit Gültigkeitszeitraum. Änderungen wirken nie rückwirkend: ein neuer Satz beginnt frühestens heute
  und beendet den bisherigen automatisch; ein bereits wirksamer Satz ist in seinen Werten unveränderbar
  (Datenbank-Trigger ``zoll_zollsatz_historie``).
* ``Einfuhrkalkulation`` / ``Einfuhrkalkulationsposition``: gespeicherte Referenzkalkulation (Zollwert, Zoll,
  Einfuhrumsatzsteuer, Nebenkosten → Einstandspreis) mit eingefrorenen Sätzen. Nur Anfügen (Trigger
  ``zoll_kalkulation_unveraenderlich``). Die Werte sind Referenzwerte und **kein Zollbescheid**.
"""
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from apps.stammdaten.models import Artikel, Geschaeftspartner, laendercode_pruefen

REFERENZ_HINWEIS = ("Referenzkalkulation – unverbindliche Schätzung auf Basis gepflegter Referenzsätze, "
                    "kein Zollbescheid und keine Zollanmeldung.")
WARENNUMMER_MUSTER = re.compile(r"^\d{2,10}$")
# EU-Mitgliedstaaten (ISO) – Warenverkehr innerhalb der EU ist keine Einfuhr (nur Hinweis in der Kalkulation)
EU_LAENDER = frozenset("AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split())


class ZollFehler(Exception):
    """Fachfehler (Gültigkeit, fehlender Satz, Rückwirkung) mit deutscher Meldung."""


def warennummer_pruefen(wert):
    if not WARENNUMMER_MUSTER.match(wert or ""):
        raise ValidationError("Warennummer: 2 bis 10 Ziffern (Kapitel, Position, KN-8 oder TARIC-10).")


class Zollsatz(models.Model):
    warennummer = models.CharField("Warennummer", max_length=10, validators=[warennummer_pruefen], db_index=True,
                                   help_text="Gilt für alle Zolltarifnummern, die mit diesen Ziffern beginnen; "
                                             "die längste Übereinstimmung gewinnt.")
    ursprungsland = models.CharField("Ursprungsland (ISO)", max_length=2, blank=True,
                                     validators=[laendercode_pruefen],
                                     help_text="Leer = gilt für alle Drittländer (erga omnes).")
    drittlandszollsatz = models.DecimalField("Drittlandszollsatz %", max_digits=6, decimal_places=3)
    praeferenzzollsatz = models.DecimalField("Präferenzzollsatz %", max_digits=6, decimal_places=3, null=True,
                                             blank=True, help_text="Leer = keine Präferenz für dieses Land.")
    eust_satz = models.DecimalField("EUSt-Satz %", max_digits=5, decimal_places=2, default=19)
    gueltig_ab = models.DateField("Gültig ab")
    gueltig_bis = models.DateField("Gültig bis", null=True, blank=True)
    quelle = models.CharField("Quelle", max_length=200, blank=True, help_text="z. B. „EZT-Online, Abruf 01.12.2026“")
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)
    erfasst_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+", verbose_name="Erfasst von")
    erfasst_am = models.DateTimeField("Erfasst am", auto_now_add=True)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Zollsatz"
        verbose_name_plural = "Zollsätze"
        ordering = ["warennummer", "ursprungsland", "-gueltig_ab"]
        constraints = [
            models.UniqueConstraint(fields=["warennummer", "ursprungsland", "gueltig_ab"],
                                    name="zoll_zollsatz_eindeutig"),
            models.CheckConstraint(condition=Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=F("gueltig_ab")),
                                   name="zoll_zollsatz_zeitraum"),
            models.CheckConstraint(condition=Q(drittlandszollsatz__gte=0) & Q(eust_satz__gte=0)
                                   & (Q(praeferenzzollsatz__isnull=True) | Q(praeferenzzollsatz__gte=0)),
                                   name="zoll_zollsatz_nicht_negativ"),
        ]

    def __str__(self):
        land = self.ursprungsland or "alle Drittländer"
        return f"{self.warennummer} / {land}: {self.drittlandszollsatz} % ab {self.gueltig_ab:%d.%m.%Y}"

    def satz_fuer(self, praeferenz):
        """(Satz %, präferenziell?) – Präferenzsatz nur, wenn gepflegt und Ursprungsnachweis vorliegt."""
        if praeferenz and self.praeferenzzollsatz is not None:
            return self.praeferenzzollsatz, True
        return self.drittlandszollsatz, False


class Einfuhrkalkulation(models.Model):
    class Aufteilung(models.TextChoices):
        WERT = "WERT", "nach Warenwert"
        GEWICHT = "GEWICHT", "nach Bruttogewicht"

    bezeichnung = models.CharField("Bezeichnung", max_length=200, blank=True)
    bestellung = models.ForeignKey("einkauf.Bestellung", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="einfuhrkalkulationen", verbose_name="Bestellung")
    lieferant = models.ForeignKey(Geschaeftspartner, null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="einfuhrkalkulationen", verbose_name="Lieferant")
    stichtag = models.DateField("Stichtag der Zollsätze")
    waehrung = models.CharField("Währung", max_length=3, default="EUR")
    kurs = models.DecimalField("Kurs (Fremdwährung je 1 EUR)", max_digits=12, decimal_places=6, default=1)
    aufteilung = models.CharField("Aufteilung der Kopfkosten", max_length=10, choices=Aufteilung.choices,
                                  default=Aufteilung.WERT)
    fracht_grenze = models.DecimalField("Fracht bis EU-Grenze (EUR)", max_digits=14, decimal_places=2, default=0)
    versicherung = models.DecimalField("Versicherung (EUR)", max_digits=14, decimal_places=2, default=0)
    fracht_inland = models.DecimalField("Fracht ab EU-Grenze bis Bestimmungsort (EUR)", max_digits=14,
                                        decimal_places=2, default=0)
    nebenkosten = models.DecimalField("Sonstige Nebenkosten (EUR)", max_digits=14, decimal_places=2, default=0)
    # Summen (beim Speichern berechnet und eingefroren)
    warenwert_eur = models.DecimalField("Warenwert (EUR)", max_digits=14, decimal_places=2, default=0)
    zollwert = models.DecimalField("Zollwert", max_digits=14, decimal_places=2, default=0)
    zoll = models.DecimalField("Zoll", max_digits=14, decimal_places=2, default=0)
    eust_bemessung = models.DecimalField("EUSt-Bemessungsgrundlage", max_digits=14, decimal_places=2, default=0)
    eust = models.DecimalField("Einfuhrumsatzsteuer", max_digits=14, decimal_places=2, default=0)
    einstandswert = models.DecimalField("Einstandswert", max_digits=14, decimal_places=2, default=0)
    referenzwert = models.BooleanField("Referenzwert (kein Zollbescheid)", default=True, editable=False)
    bemerkung = models.TextField("Bemerkung", blank=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="Erstellt von")
    erstellt_am = models.DateTimeField("Erstellt am", auto_now_add=True)

    class Meta:
        verbose_name = "Einfuhrkalkulation"
        verbose_name_plural = "Einfuhrkalkulationen"
        ordering = ["-erstellt_am", "-pk"]
        constraints = [models.CheckConstraint(condition=Q(referenzwert=True), name="zoll_kalkulation_referenz"),
                       models.CheckConstraint(condition=Q(kurs__gt=0), name="zoll_kalkulation_kurs_positiv")]

    def __str__(self):
        return f"Einfuhrkalkulation {self.nummer}"

    @property
    def nummer(self):
        return f"EK-{self.pk:05d}" if self.pk else "neu"

    @property
    def hinweis(self):
        return REFERENZ_HINWEIS


class Einfuhrkalkulationsposition(models.Model):
    kalkulation = models.ForeignKey(Einfuhrkalkulation, on_delete=models.PROTECT, related_name="positionen")
    position = models.PositiveIntegerField("Pos.")
    artikel = models.ForeignKey(Artikel, null=True, blank=True, on_delete=models.PROTECT,
                                related_name="einfuhrkalkulationen", verbose_name="Artikel")
    bestellposition = models.ForeignKey("einkauf.BestellPosition", null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="einfuhrkalkulationen", verbose_name="Bestellposition")
    bezeichnung = models.CharField("Bezeichnung", max_length=200)
    menge = models.DecimalField("Menge", max_digits=14, decimal_places=3)
    warenwert = models.DecimalField("Warenwert (Rechnungswährung)", max_digits=14, decimal_places=2)
    warenwert_eur = models.DecimalField("Warenwert (EUR)", max_digits=14, decimal_places=2)
    bruttogewicht_kg = models.DecimalField("Bruttogewicht gesamt (kg)", max_digits=14, decimal_places=3, null=True,
                                           blank=True)
    warennummer = models.CharField("Warennummer", max_length=11, blank=True)
    ursprungsland = models.CharField("Ursprungsland", max_length=2, blank=True)
    praeferenz = models.BooleanField("Präferenz angewendet", default=False)
    zollsatz = models.ForeignKey(Zollsatz, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                 verbose_name="Zollsatz (Stammdaten)")
    zollsatz_manuell = models.BooleanField("Satz manuell vorgegeben", default=False)
    zollsatz_prozent = models.DecimalField("Zollsatz %", max_digits=6, decimal_places=3)
    eust_satz = models.DecimalField("EUSt-Satz %", max_digits=5, decimal_places=2)
    anteil_fracht_grenze = models.DecimalField("Anteil Fracht bis Grenze", max_digits=14, decimal_places=2)
    anteil_versicherung = models.DecimalField("Anteil Versicherung", max_digits=14, decimal_places=2)
    anteil_fracht_inland = models.DecimalField("Anteil Fracht ab Grenze", max_digits=14, decimal_places=2)
    anteil_nebenkosten = models.DecimalField("Anteil Nebenkosten", max_digits=14, decimal_places=2)
    zollwert = models.DecimalField("Zollwert", max_digits=14, decimal_places=2)
    zoll = models.DecimalField("Zoll", max_digits=14, decimal_places=2)
    eust_bemessung = models.DecimalField("EUSt-Bemessungsgrundlage", max_digits=14, decimal_places=2)
    eust = models.DecimalField("Einfuhrumsatzsteuer", max_digits=14, decimal_places=2)
    einstandswert = models.DecimalField("Einstandswert", max_digits=14, decimal_places=2)
    einstandspreis = models.DecimalField("Einstandspreis je Einheit", max_digits=14, decimal_places=4)

    class Meta:
        verbose_name = "Einfuhrkalkulationsposition"
        verbose_name_plural = "Einfuhrkalkulationspositionen"
        ordering = ["kalkulation", "position"]
        constraints = [models.UniqueConstraint(fields=["kalkulation", "position"], name="zoll_position_eindeutig"),
                       models.CheckConstraint(condition=Q(menge__gt=0), name="zoll_position_menge_positiv")]
        indexes = [models.Index(fields=["artikel", "-kalkulation"], name="zoll_pos_artikel_idx")]

    def __str__(self):
        return f"{self.kalkulation.nummer}/{self.position} {self.bezeichnung}"
