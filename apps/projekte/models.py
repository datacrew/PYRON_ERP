"""Projektplanung (P3 Feature 3): Projekte mit Phasen, Meilensteinen, Gantt-Ansicht und Budget vs. Ist.

* ``Projekt`` – Kopf mit Kunde/Kundenauftrag, Kostenstelle, Laufzeit, Status-Workflow und Budget je Kostenart.
* ``Projektphase`` – Arbeitspaket mit Zeitraum, Fortschritt, optionalem Vorgänger (Ende-Anfang) und Phasenbudget.
* ``Meilenstein`` – Stichtag (optional einer Phase zugeordnet), „erreicht am“ wird protokolliert.
* ``Projektzuordnung`` – Verknüpfung vorhandener Belege als Ist-Quelle: Bestellungen (Obligo + Rechnungen),
  Eingangsrechnungen und Fertigungsaufträge (Material/Lohn/Arbeitsplatz aus Entnahmen und Stempelzeiten).
* ``Projektbuchung`` – manuelle Projektkosten/Stunden (GoBD: nur Anfügen, Korrektur per Gegenbuchung/Storno).
* ``Projektprotokoll`` – unveränderliches Audit-Protokoll inkl. festgeschriebener Kennzahlen beim Abschluss.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.stammdaten.models import Geschaeftspartner

NULL = Decimal("0.00")
BENUTZER = settings.AUTH_USER_MODEL


class ProjektFehler(Exception):
    """Fachlicher Fehler der Projektplanung (wird dem Benutzer angezeigt, API: 409)."""


class Kostenart(models.TextChoices):
    MATERIAL = "MATERIAL", "Material"
    FREMDLEISTUNG = "FREMDLEISTUNG", "Fremdleistung"
    PERSONAL = "PERSONAL", "Personal / Stunden"
    SONSTIGES = "SONSTIGES", "Sonstiges (Reisen, Gebühren …)"


KOSTENARTEN = [k for k, _ in Kostenart.choices]
BUDGETFELDER = {"MATERIAL": "budget_material", "FREMDLEISTUNG": "budget_fremdleistung",
                "PERSONAL": "budget_personal", "SONSTIGES": "budget_sonstiges"}


def _geld(name):
    return models.DecimalField(name, max_digits=14, decimal_places=2, default=NULL)


class Projekt(models.Model):
    class Status(models.TextChoices):
        GEPLANT = "GEPLANT", "Geplant"
        AKTIV = "AKTIV", "Aktiv"
        PAUSIERT = "PAUSIERT", "Pausiert"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Abgeschlossen"
        ABGEBROCHEN = "ABGEBROCHEN", "Abgebrochen"

    OFFENE_STATI = (Status.GEPLANT, Status.AKTIV, Status.PAUSIERT)

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    titel = models.CharField("Titel", max_length=200)
    beschreibung = models.TextField("Beschreibung / Ziel", blank=True)
    kunde = models.ForeignKey(Geschaeftspartner, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                              verbose_name="Kunde")
    auftrag = models.ForeignKey("vertrieb.Auftrag", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="projekte", verbose_name="Kundenauftrag")
    kostenstelle = models.CharField("Kostenstelle", max_length=20, blank=True)
    verantwortlich = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                       verbose_name="Projektleitung")
    start = models.DateField("Start")
    ende = models.DateField("Geplantes Ende")
    status = models.CharField("Status", max_length=15, choices=Status.choices, default=Status.GEPLANT)
    budget_material = _geld("Budget Material")
    budget_fremdleistung = _geld("Budget Fremdleistung")
    budget_personal = _geld("Budget Personal")
    budget_sonstiges = _geld("Budget Sonstiges")
    stundensatz = models.DecimalField("Stundensatz", max_digits=8, decimal_places=2, null=True, blank=True)
    abgeschlossen_am = models.DateTimeField("Abgeschlossen am", null=True, blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Projekt"
        verbose_name_plural = "Projekte"
        ordering = ["-start", "-pk"]
        indexes = [models.Index(fields=["status", "start"], name="projekte_status_start")]
        constraints = [
            models.CheckConstraint(condition=Q(ende__gte=models.F("start")), name="projekte_ende_nach_start",
                                   violation_error_message="Das Ende darf nicht vor dem Start liegen."),
            # Ein Kundenauftrag gehört höchstens zu einem Projekt (sonst würden seine Kosten doppelt gezählt)
            models.UniqueConstraint(fields=["auftrag"], condition=Q(auftrag__isnull=False),
                                    name="projekte_auftrag_eindeutig",
                                    violation_error_message="Der Auftrag ist bereits einem anderen Projekt zugeordnet.")]

    def __str__(self):
        return f"{self.nummer} {self.titel}"

    @property
    def budget(self):
        return sum((getattr(self, f) for f in BUDGETFELDER.values()), NULL)

    def budget_je_art(self):
        return {art: getattr(self, feld) for art, feld in BUDGETFELDER.items()}

    @property
    def ist_offen(self):
        return self.status in self.OFFENE_STATI

    @property
    def satz(self):
        """Stundensatz für manuell erfasste Stunden (Projekt, sonst ERP_PROJEKTE_STUNDENSATZ)."""
        return self.stundensatz if self.stundensatz is not None else \
            Decimal(str(settings.ERP_PROJEKTE_STUNDENSATZ)).quantize(Decimal("0.01"))


class Projektphase(models.Model):
    projekt = models.ForeignKey(Projekt, on_delete=models.CASCADE, related_name="phasen")
    reihenfolge = models.PositiveSmallIntegerField("Reihenfolge", default=10)
    name = models.CharField("Bezeichnung", max_length=120)
    beschreibung = models.TextField("Beschreibung", blank=True)
    start = models.DateField("Start")
    ende = models.DateField("Ende")
    fortschritt = models.PositiveSmallIntegerField("Fortschritt %", default=0)
    budget = _geld("Phasenbudget")
    vorgaenger = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="nachfolger",
                                   verbose_name="Vorgänger")
    verantwortlich = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                       verbose_name="Verantwortlich")

    class Meta:
        verbose_name = "Projektphase"
        verbose_name_plural = "Projektphasen"
        ordering = ["projekt", "reihenfolge", "start", "pk"]
        constraints = [models.CheckConstraint(condition=Q(ende__gte=models.F("start")), name="projekte_phase_ende",
                                             violation_error_message="Das Ende darf nicht vor dem Start liegen."),
                       models.CheckConstraint(condition=Q(fortschritt__lte=100), name="projekte_phase_fortschritt",
                                             violation_error_message="Der Fortschritt darf höchstens 100 % betragen.")]

    def __str__(self):
        return self.name

    @property
    def tage(self):
        return (self.ende - self.start).days + 1


class Meilenstein(models.Model):
    projekt = models.ForeignKey(Projekt, on_delete=models.CASCADE, related_name="meilensteine")
    phase = models.ForeignKey(Projektphase, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="meilensteine", verbose_name="Phase")
    name = models.CharField("Bezeichnung", max_length=120)
    termin = models.DateField("Termin")
    erreicht_am = models.DateField("Erreicht am", null=True, blank=True)
    beschreibung = models.TextField("Beschreibung / Abnahmekriterium", blank=True)

    class Meta:
        verbose_name = "Meilenstein"
        verbose_name_plural = "Meilensteine"
        ordering = ["projekt", "termin", "pk"]
        indexes = [models.Index(fields=["erreicht_am", "termin"], name="projekte_ms_offen")]

    def __str__(self):
        return self.name

    @property
    def zustand(self):
        """erreicht / ueberfaellig / offen."""
        if self.erreicht_am:
            return "erreicht"
        return "ueberfaellig" if self.termin < timezone.localdate() else "offen"


class Projektzuordnung(models.Model):
    """Ordnet vorhandene Belege einem Projekt als Ist-Quelle zu (je Beleg höchstens ein Projekt)."""

    class Art(models.TextChoices):
        BESTELLUNG = "BESTELLUNG", "Bestellung"
        EINGANGSRECHNUNG = "EINGANGSRECHNUNG", "Eingangsrechnung"
        FERTIGUNGSAUFTRAG = "FERTIGUNGSAUFTRAG", "Fertigungsauftrag"

    projekt = models.ForeignKey(Projekt, on_delete=models.PROTECT, related_name="zuordnungen")
    phase = models.ForeignKey(Projektphase, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                              verbose_name="Phase")
    art = models.CharField("Art", max_length=20, choices=Art.choices)
    kostenart = models.CharField("Kostenart", max_length=15, choices=Kostenart.choices, default=Kostenart.MATERIAL)
    bestellung = models.OneToOneField("einkauf.Bestellung", null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="projektzuordnung", verbose_name="Bestellung")
    eingangsrechnung = models.OneToOneField("fibu.Eingangsrechnung", null=True, blank=True,
                                            on_delete=models.PROTECT, related_name="projektzuordnung",
                                            verbose_name="Eingangsrechnung")
    fertigungsauftrag = models.OneToOneField("produktion.Fertigungsauftrag", null=True, blank=True,
                                             on_delete=models.PROTECT, related_name="projektzuordnung",
                                             verbose_name="Fertigungsauftrag")
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField("Zugeordnet am", default=timezone.now)

    class Meta:
        verbose_name = "Projektzuordnung"
        verbose_name_plural = "Projektzuordnungen"
        ordering = ["projekt", "art", "pk"]
        constraints = [models.CheckConstraint(
            condition=(Q(art="BESTELLUNG", bestellung__isnull=False, eingangsrechnung__isnull=True,
                         fertigungsauftrag__isnull=True)
                       | Q(art="EINGANGSRECHNUNG", eingangsrechnung__isnull=False, bestellung__isnull=True,
                           fertigungsauftrag__isnull=True)
                       | Q(art="FERTIGUNGSAUFTRAG", fertigungsauftrag__isnull=False, bestellung__isnull=True,
                           eingangsrechnung__isnull=True)),
            name="projekte_zuordnung_genau_ein_beleg",
            violation_error_message="Je Zuordnung genau einen Beleg passend zur Art angeben.")]

    def __str__(self):
        return f"{self.get_art_display()} {self.beleg}"

    @property
    def beleg(self):
        return self.bestellung or self.eingangsrechnung or self.fertigungsauftrag


class Projektbuchung(models.Model):
    """Manuelle Projektkosten (z. B. Reisekosten, intern erfasste Stunden). Unveränderlich; Storno erzeugt eine
    Gegenbuchung mit negativem Betrag, die auf die Originalbuchung verweist."""

    projekt = models.ForeignKey(Projekt, on_delete=models.PROTECT, related_name="buchungen")
    # PROTECT: eine Phase mit Buchungen kann nicht entfernt werden (die Buchung bleibt unverändert)
    phase = models.ForeignKey(Projektphase, null=True, blank=True, on_delete=models.PROTECT, related_name="buchungen",
                              verbose_name="Phase")
    datum = models.DateField("Datum")
    kostenart = models.CharField("Kostenart", max_length=15, choices=Kostenart.choices)
    text = models.CharField("Buchungstext", max_length=200)
    stunden = models.DecimalField("Stunden", max_digits=8, decimal_places=2, null=True, blank=True)
    betrag = models.DecimalField("Betrag netto", max_digits=14, decimal_places=2)
    storno_zu = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="storno",
                                     verbose_name="Storno zu")
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    erstellt_am = models.DateTimeField("Erfasst am", default=timezone.now)

    class Meta:
        verbose_name = "Projektbuchung"
        verbose_name_plural = "Projektbuchungen"
        ordering = ["-datum", "-pk"]

    def __str__(self):
        return f"{self.datum:%d.%m.%Y} {self.text}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ProjektFehler("Projektbuchungen sind unveränderlich – Korrektur per Storno.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ProjektFehler("Projektbuchungen können nicht gelöscht werden – Korrektur per Storno.")


class Projektprotokoll(models.Model):
    """Unveränderliches Audit-Protokoll der Projektplanung."""

    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Angelegt"
        GEAENDERT = "GEAENDERT", "Geändert"
        BUDGET = "BUDGET", "Budget geändert"
        STATUS = "STATUS", "Status geändert"
        PHASE = "PHASE", "Phase"
        MEILENSTEIN = "MEILENSTEIN", "Meilenstein"
        ZUORDNUNG = "ZUORDNUNG", "Kostenzuordnung"
        BUCHUNG = "BUCHUNG", "Kostenbuchung"
        STORNO = "STORNO", "Storno"
        ABSCHLUSS = "ABSCHLUSS", "Abschluss (Kennzahlen festgeschrieben)"

    projekt = models.ForeignKey(Projekt, on_delete=models.PROTECT, related_name="protokoll")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    aktion = models.CharField("Aktion", max_length=15, choices=Aktion.choices)
    text = models.CharField("Text", max_length=300, blank=True)
    daten = models.JSONField("Daten", default=dict, blank=True)

    class Meta:
        verbose_name = "Projektprotokoll"
        verbose_name_plural = "Projektprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.get_aktion_display()}: {self.text}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ProjektFehler("Protokolleinträge sind unveränderlich.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ProjektFehler("Protokolleinträge können nicht gelöscht werden.")
