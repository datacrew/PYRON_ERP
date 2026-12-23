"""Energie- und Medienverbrauch (P6 Feature D6).

* ``Medium`` – Energie- bzw. Medienart (Strom, Erdgas, Wasser, Druckluft, Wärme ...) mit fester **Einheit** und
  optionalem Verrechnungspreis (Richtwert für die Kostenbewertung, keine Buchung).
* ``Messstelle`` – ein Zähler bzw. Messpunkt für ein Medium, optional einem Arbeitsplatz oder einer Anlage
  zugeordnet; liefert bei Zählerablesungen den Vorstand und den Umrechnungsfaktor. ``externe_kennung`` ist für eine
  spätere automatische Messwertübernahme (MES/OPC UA, Agenda E1/E2) vorgesehen.
* ``Erfassung`` – ein erfasster Verbrauch für einen Zeitraum mit **Bezug** (Fertigungsauftrag, Arbeitsplatz
  und/oder Anlage), **Datenquelle**, **Zuordnungsmethode** und Kennzeichen **Schätzung**. Erfassungen sind
  unveränderlich; Korrekturen laufen über Storno (mit Grund) und Neuerfassung. Aufteilungen auf
  Fertigungsaufträge verweisen auf ihre Quellerfassung und zählen in Summen nicht doppelt.
* ``Protokoll`` – unveränderliches Protokoll aller Erfassungen, Aufteilungen, Stornos und Stammdatenänderungen.

Fertigung, Stammdaten, Anlagenbuchhaltung und Instandhaltung werden nur gelesen. Es entstehen keine Buchungen.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL
NUMMERNKREIS = "ENERGIE"


class EnergieFehler(Exception):
    """Fachfehler der Energieerfassung mit deutscher Meldung."""


class Einheit(models.TextChoices):
    KWH = "kWh", "kWh (Kilowattstunden)"
    MWH = "MWh", "MWh (Megawattstunden)"
    M3 = "m³", "m³ (Kubikmeter)"
    NM3 = "Nm³", "Nm³ (Normkubikmeter)"
    LITER = "l", "l (Liter)"
    KG = "kg", "kg (Kilogramm)"
    T = "t", "t (Tonnen)"


class Medium(models.Model):
    code = models.CharField("Code", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    einheit = models.CharField("Einheit", max_length=5, choices=Einheit.choices,
                               help_text="Fest, sobald Erfassungen vorhanden sind (jede Erfassung speichert ihre "
                                         "Einheit zusätzlich).")
    preis_je_einheit = models.DecimalField("Verrechnungspreis je Einheit (€)", max_digits=12, decimal_places=5,
                                           null=True, blank=True,
                                           help_text="Optionaler Richtwert für die Kostenbewertung in der "
                                                     "Auswertung (keine Buchung). Leer = keine Kostenbewertung.")
    beschreibung = models.CharField("Beschreibung", max_length=300, blank=True)
    reihenfolge = models.PositiveSmallIntegerField("Reihenfolge", default=100)
    aktiv = models.BooleanField("Aktiv", default=True)
    erstellt_am = models.DateTimeField("Angelegt am", default=timezone.now)

    class Meta:
        verbose_name = "Medium"
        verbose_name_plural = "Medien"
        ordering = ["reihenfolge", "code"]
        constraints = [models.CheckConstraint(condition=Q(preis_je_einheit__isnull=True) | Q(preis_je_einheit__gte=0),
                                              name="en_medium_preis")]

    def __str__(self):
        return f"{self.bezeichnung} ({self.einheit})"


class Messstelle(models.Model):
    code = models.CharField("Code", max_length=30, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=150)
    medium = models.ForeignKey(Medium, on_delete=models.PROTECT, related_name="messstellen", verbose_name="Medium")
    arbeitsplatz = models.ForeignKey("stammdaten.Arbeitsplatz", null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", verbose_name="Arbeitsplatz")
    anlage = models.ForeignKey("anlagen.Anlage", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                               verbose_name="Anlage")
    standort = models.CharField("Standort / Einbauort", max_length=100, blank=True)
    zaehlernummer = models.CharField("Zählernummer", max_length=60, blank=True)
    faktor = models.DecimalField("Umrechnungsfaktor", max_digits=12, decimal_places=5, default=1,
                                 help_text="Verbrauch = (neuer Stand − alter Stand) × Faktor, z. B. Wandlerfaktor "
                                           "oder Brennwert × Zustandszahl bei Gas in kWh.")
    externe_kennung = models.CharField("Externe Kennung (für spätere automatische Messwerte)", max_length=100,
                                       blank=True,
                                       help_text="Vorgesehen für eine spätere Anbindung (z. B. MES/OPC-UA-Datenpunkt); "
                                                 "derzeit nur dokumentiert.")
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)
    aktiv = models.BooleanField("Aktiv", default=True)
    erstellt_am = models.DateTimeField("Angelegt am", default=timezone.now)

    class Meta:
        verbose_name = "Messstelle"
        verbose_name_plural = "Messstellen"
        ordering = ["code"]
        constraints = [models.CheckConstraint(condition=Q(faktor__gt=0), name="en_messstelle_faktor")]

    def __str__(self):
        return f"{self.code} {self.bezeichnung}"


class Erfassung(models.Model):
    class Datenquelle(models.TextChoices):
        ZAEHLER = "ZAEHLER", "Zählerablesung"
        MESSGERAET = "MESSGERAET", "Mobiles Messgerät"
        RECHNUNG = "RECHNUNG", "Versorgerrechnung"
        BERECHNUNG = "BERECHNUNG", "Berechnung (Nennleistung × Laufzeit)"
        SCHAETZUNG = "SCHAETZUNG", "Schätzung"
        AUTOMATISCH = "AUTOMATISCH", "Automatische Messung (vorgesehen)"

    class Zuordnung(models.TextChoices):
        DIREKT = "DIREKT", "Direkt (Messung/Erfassung am Bezugsobjekt)"
        PAUSCHAL = "PAUSCHAL", "Pauschal / Schlüssel"
        LAUFZEIT = "LAUFZEIT", "Aufteilung nach Vorgabezeit"
        MENGE = "MENGE", "Aufteilung nach Gutmenge"
        MANUELL = "MANUELL", "Aufteilung manuell"

    class Status(models.TextChoices):
        GUELTIG = "GUELTIG", "Gültig"
        STORNIERT = "STORNIERT", "Storniert"

    #: Datenquellen, die immer als Schätzung gelten
    SCHAETZQUELLEN = (Datenquelle.BERECHNUNG, Datenquelle.SCHAETZUNG)
    #: Zuordnungsmethoden einer Aufteilung (verweisen auf eine Quellerfassung)
    AUFTEILUNGEN = (Zuordnung.LAUFZEIT, Zuordnung.MENGE, Zuordnung.MANUELL)

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    medium = models.ForeignKey(Medium, on_delete=models.PROTECT, related_name="erfassungen", verbose_name="Medium")
    menge = models.DecimalField("Verbrauch", max_digits=16, decimal_places=4)
    einheit = models.CharField("Einheit", max_length=5)
    von = models.DateField("Zeitraum von")
    bis = models.DateField("Zeitraum bis")
    auftrag = models.ForeignKey("produktion.Fertigungsauftrag", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="+", verbose_name="Fertigungsauftrag")
    arbeitsplatz = models.ForeignKey("stammdaten.Arbeitsplatz", null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", verbose_name="Arbeitsplatz")
    anlage = models.ForeignKey("anlagen.Anlage", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                               verbose_name="Anlage")
    messstelle = models.ForeignKey(Messstelle, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="erfassungen", verbose_name="Messstelle")
    datenquelle = models.CharField("Datenquelle", max_length=12, choices=Datenquelle.choices)
    zuordnung = models.CharField("Zuordnungsmethode", max_length=10, choices=Zuordnung.choices,
                                 default=Zuordnung.DIREKT)
    geschaetzt = models.BooleanField("Schätzung", default=False)
    schaetzgrundlage = models.CharField("Schätz-/Berechnungsgrundlage", max_length=300, blank=True)
    stand_alt = models.DecimalField("Zählerstand alt", max_digits=16, decimal_places=4, null=True, blank=True)
    stand_neu = models.DecimalField("Zählerstand neu", max_digits=16, decimal_places=4, null=True, blank=True)
    berechnung = models.JSONField("Berechnungsangaben", default=dict, blank=True)
    quelle = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="aufteilungen",
                               verbose_name="Aufgeteilt aus")
    basiswert = models.DecimalField("Schlüsselwert", max_digits=16, decimal_places=4, null=True, blank=True,
                                    help_text="Bei Aufteilungen: Vorgabezeit (h), Gutmenge bzw. manueller Anteil.")
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.GUELTIG)
    storno_grund = models.CharField("Stornogrund", max_length=300, blank=True)
    storniert_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                      verbose_name="Storniert von")
    storniert_am = models.DateTimeField("Storniert am", null=True, blank=True)
    erfasst_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                    verbose_name="Erfasst von")
    erfasst_am = models.DateTimeField("Erfasst am", default=timezone.now)

    class Meta:
        verbose_name = "Verbrauchserfassung"
        verbose_name_plural = "Verbrauchserfassungen"
        ordering = ["-bis", "-pk"]
        indexes = [models.Index(fields=["medium", "bis"], name="en_erf_medium_bis"),
                   models.Index(fields=["status", "-bis"], name="en_erf_status_bis")]
        constraints = [
            models.CheckConstraint(condition=Q(menge__gt=0), name="en_erf_menge_positiv"),
            models.CheckConstraint(condition=Q(bis__gte=models.F("von")), name="en_erf_zeitraum"),
            models.CheckConstraint(condition=Q(auftrag__isnull=False) | Q(arbeitsplatz__isnull=False)
                                   | Q(anlage__isnull=False), name="en_erf_bezug"),
            models.CheckConstraint(condition=~Q(datenquelle__in=["BERECHNUNG", "SCHAETZUNG"]) | Q(geschaetzt=True),
                                   name="en_erf_schaetzquelle"),
            models.CheckConstraint(condition=Q(geschaetzt=False) | ~Q(schaetzgrundlage=""),
                                   name="en_erf_schaetzgrundlage"),
            models.CheckConstraint(condition=(Q(zuordnung__in=["LAUFZEIT", "MENGE", "MANUELL"]) & Q(quelle__isnull=False))
                                   | (Q(zuordnung__in=["DIREKT", "PAUSCHAL"]) & Q(quelle__isnull=True)),
                                   name="en_erf_aufteilung_quelle"),
        ]

    def __str__(self):
        return f"{self.nummer} {self.medium.bezeichnung if self.medium_id else ''}".strip()

    @property
    def ist_aufteilung(self):
        return self.quelle_id is not None

    @property
    def bezug_text(self):
        teile = []
        if self.auftrag_id:
            teile.append(f"FA {self.auftrag.nummer}")
        if self.arbeitsplatz_id:
            teile.append(f"{self.arbeitsplatz.code} {self.arbeitsplatz.bezeichnung}")
        if self.anlage_id:
            teile.append(f"Anlage {self.anlage.inventarnummer} {self.anlage.bezeichnung}")
        return " · ".join(teile) or "–"


class Protokoll(models.Model):
    class Aktion(models.TextChoices):
        ERFASST = "ERFASST", "Verbrauch erfasst"
        AUFGETEILT = "AUFGETEILT", "Auf Aufträge aufgeteilt"
        STORNIERT = "STORNIERT", "Storniert"
        MEDIUM = "MEDIUM", "Medium angelegt/geändert"
        MESSSTELLE = "MESSSTELLE", "Messstelle angelegt/geändert"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now)
    aktion = models.CharField("Aktion", max_length=10, choices=Aktion.choices)
    erfassung = models.ForeignKey(Erfassung, null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="protokoll", verbose_name="Erfassung")
    bezug = models.CharField("Bezug", max_length=60, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                 verbose_name="Benutzer")
    text = models.CharField("Text", max_length=500, blank=True)

    class Meta:
        verbose_name = "Energieprotokoll"
        verbose_name_plural = "Energieprotokoll"
        ordering = ["-zeitpunkt", "-pk"]
        indexes = [models.Index(fields=["-zeitpunkt"], name="en_prot_zeit")]

    def __str__(self):
        return f"{timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M} {self.get_aktion_display()}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise EnergieFehler("Das Energieprotokoll ist unveränderlich.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise EnergieFehler("Das Energieprotokoll kann nicht gelöscht werden.")
