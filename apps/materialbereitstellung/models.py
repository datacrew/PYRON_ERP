"""Materialbereitstellung für die Fertigung (P6 Feature A5).

Datenmodell:

* ``Bereitstellort`` – Ziel der Bereitstellung an der Linie bzw. am Arbeitsplatz (Produktionsversorgung). Jeder
  Bereitstellort ist ein Lagerort (optional mit Lagerplatz) des bestehenden Lagers; bereitgestelltes Material bleibt
  damit Lagerbestand und ist im Lagerjournal nachvollziehbar.
* ``Bereitstellliste`` – Bereitstellauftrag je Fertigungsauftrag mit Nummer (Nummernkreis ``BEREITSTELLUNG``),
  Bedarfstermin und Status-Workflow Offen → In Kommissionierung → Bereitgestellt → Quittiert (bzw. Storniert).
* ``Bereitstellposition`` – Materialposition aus dem Auftragsmaterial (Stückliste, erste Ebene) mit dem Bedarf zum
  Anlagezeitpunkt und – nach der Quittierung – der von der Produktion bestätigten Menge.
* ``Bereitstellbuchung`` – unveränderliches Bereitstelljournal. Jede Buchung verweist auf genau eine Lagerbewegung
  des Lagerjournals (Umbuchung Lager → Bereitstellort, Rücklagerung, Verbrauch über die Materialentnahme der
  Produktion). Bereitgestellte, verbrauchte und rückgelagerte Mengen werden **immer aus diesem Journal berechnet**
  und nirgends redundant gespeichert.

Bestände werden ausschließlich über ``apps.lager.services.buchen`` bzw. ``apps.produktion.services.
material_entnehmen`` verändert – das Modul bucht nie direkt auf Bestandstabellen. Quittierte und stornierte Listen
sind per PostgreSQL-Trigger unveränderlich (Migration 0002), das Bereitstelljournal ist nur fortschreibbar.
"""
import hashlib
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.lager.models import Charge, Lagerbewegung, Lagerort, Lagerplatz
from apps.produktion.models import FAMaterial, Fertigungsauftrag, Materialentnahme
from apps.stammdaten.models import Arbeitsplatz, Artikel

NULL = Decimal(0)


class BereitstellungFehler(Exception):
    """Fachlicher Fehler der Materialbereitstellung (z. B. Status passt nicht, Charge fehlt)."""


class Bereitstellort(models.Model):
    """Bereitstellfläche an Linie/Arbeitsplatz (Produktionsversorgung) = Lagerort (+ optional Lagerplatz)."""

    code = models.CharField("Code", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    lagerort = models.ForeignKey(Lagerort, on_delete=models.PROTECT, related_name="+", verbose_name="Lagerort",
                                 help_text="Lagerort der Bereitstellfläche (z. B. „PV“ Produktionsversorgung). "
                                           "Bereitgestelltes Material wird dorthin umgebucht.")
    lagerplatz = models.ForeignKey(Lagerplatz, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                   verbose_name="Lagerplatz", help_text="Optional: Platz innerhalb des Lagerorts.")
    arbeitsplatz = models.ForeignKey(Arbeitsplatz, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", verbose_name="Arbeitsplatz",
                                     help_text="Wird für Aufträge vorgeschlagen, deren erster Arbeitsgang an "
                                               "diesem Arbeitsplatz läuft.")
    linie = models.ForeignKey("hallenmonitor.Produktionslinie", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="+", verbose_name="Produktionslinie",
                              help_text="Wird vorgeschlagen, wenn der erste Arbeitsgang an einem Arbeitsplatz "
                                        "dieser Linie läuft.")
    standard = models.BooleanField("Standard", default=False,
                                   help_text="Vorschlag, wenn kein Arbeitsplatz/keine Linie passt.")
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Bereitstellort"
        verbose_name_plural = "Bereitstellorte"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.bezeichnung}"

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.lagerplatz_id and self.lagerort_id and self.lagerplatz.lagerort_id != self.lagerort_id:
            raise ValidationError({"lagerplatz": "Der Lagerplatz gehört nicht zum gewählten Lagerort."})

    @property
    def ziel_text(self):
        return str(self.lagerplatz) if self.lagerplatz_id else self.lagerort.code


class Bereitstellliste(models.Model):
    """Bereitstellauftrag je Fertigungsauftrag (Kommissionierung Lager → Linie/Arbeitsplatz)."""

    class Status(models.TextChoices):
        OFFEN = "OFFEN", "Offen"
        KOMMISSIONIERUNG = "KOMMISSIONIERUNG", "In Kommissionierung"
        BEREITGESTELLT = "BEREITGESTELLT", "Bereitgestellt"
        QUITTIERT = "QUITTIERT", "Quittiert"
        STORNIERT = "STORNIERT", "Storniert"

    AKTIVE_STATI = [Status.OFFEN, Status.KOMMISSIONIERUNG, Status.BEREITGESTELLT]
    KOMMISSIONIERBAR = [Status.OFFEN, Status.KOMMISSIONIERUNG]

    nummer = models.CharField("Nummer", max_length=40, unique=True)
    fertigungsauftrag = models.ForeignKey(Fertigungsauftrag, on_delete=models.PROTECT,
                                          related_name="bereitstelllisten", verbose_name="Fertigungsauftrag")
    bereitstellort = models.ForeignKey(Bereitstellort, on_delete=models.PROTECT, related_name="listen",
                                       verbose_name="Bereitstellort")
    # Ziel wird bei der Anlage festgehalten, damit spätere Änderungen am Bereitstellort die Liste nicht verändern
    ziel_lagerort = models.ForeignKey(Lagerort, on_delete=models.PROTECT, related_name="+",
                                      verbose_name="Ziel-Lagerort")
    ziel_lagerplatz = models.ForeignKey(Lagerplatz, null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="+", verbose_name="Ziel-Lagerplatz")
    bedarfstermin = models.DateField("Bedarfstermin",
                                     help_text="Spätester Termin, an dem das Material an der Linie sein muss.")
    status = models.CharField("Status", max_length=16, choices=Status.choices, default=Status.OFFEN)
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)
    erstellt_am = models.DateTimeField("Angelegt am", auto_now_add=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", verbose_name="Angelegt von")
    bereitgestellt_am = models.DateTimeField("Bereitgestellt am", null=True, blank=True)
    bereitgestellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                           on_delete=models.PROTECT, related_name="+",
                                           verbose_name="Bereitgestellt von")
    quittiert_am = models.DateTimeField("Quittiert am", null=True, blank=True)
    quittiert_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="+", verbose_name="Quittiert von")
    quittung_bemerkung = models.CharField("Bemerkung zur Quittierung", max_length=300, blank=True)
    mit_abweichung = models.BooleanField("Mit Abweichung quittiert", default=False)
    storniert_am = models.DateTimeField("Storniert am", null=True, blank=True)
    storniert_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="+", verbose_name="Storniert von")
    storno_grund = models.CharField("Stornogrund", max_length=300, blank=True)
    inhalt = models.TextField("Festgeschriebener Inhalt", blank=True, editable=False,
                              help_text="Bei der Quittierung festgeschriebene Positionen (Bedarf, bereitgestellt, "
                                        "quittiert); Grundlage der Prüfsumme.")
    pruefsumme = models.CharField("Prüfsumme (SHA-256)", max_length=64, blank=True, editable=False)

    class Meta:
        verbose_name = "Bereitstellliste"
        verbose_name_plural = "Bereitstelllisten"
        ordering = ["bedarfstermin", "nummer"]
        indexes = [models.Index(fields=["status", "bedarfstermin"], name="mb_liste_status_termin")]

    def __str__(self):
        return f"{self.nummer} ({self.fertigungsauftrag.nummer})"

    @property
    def ist_aktiv(self):
        return self.status in self.AKTIVE_STATI

    @property
    def ist_kommissionierbar(self):
        return self.status in self.KOMMISSIONIERBAR

    @property
    def ueberfaellig(self):
        return self.status in self.KOMMISSIONIERBAR and self.bedarfstermin < timezone.localdate()

    @property
    def ziel_text(self):
        return str(self.ziel_lagerplatz) if self.ziel_lagerplatz_id else self.ziel_lagerort.code

    @staticmethod
    def pruefsumme_berechnen(inhalt):
        return hashlib.sha256((inhalt or "").encode("utf-8")).hexdigest()


class Bereitstellposition(models.Model):
    """Materialposition einer Bereitstellliste. Mengen der Bewegungen kommen aus dem Bereitstelljournal."""

    liste = models.ForeignKey(Bereitstellliste, on_delete=models.CASCADE, related_name="positionen",
                              verbose_name="Bereitstellliste")
    position = models.PositiveIntegerField("Pos.")
    fa_material = models.ForeignKey(FAMaterial, on_delete=models.PROTECT, related_name="bereitstellpositionen",
                                    verbose_name="Auftragsmaterial")
    artikel = models.ForeignKey(Artikel, on_delete=models.PROTECT, related_name="+", verbose_name="Material")
    bedarf_menge = models.DecimalField("Bedarf", max_digits=14, decimal_places=3)
    quittiert_menge = models.DecimalField("Quittiert", max_digits=14, decimal_places=3, null=True, blank=True)

    class Meta:
        verbose_name = "Bereitstellposition"
        verbose_name_plural = "Bereitstellpositionen"
        ordering = ["liste", "position"]
        constraints = [models.UniqueConstraint(fields=["liste", "position"], name="mb_position_eindeutig")]

    def __str__(self):
        return f"{self.liste.nummer}/{self.position} {self.artikel.artikelnummer}"

    @property
    def code(self):
        """Barcode-Inhalt der Position auf der Bereitstellliste."""
        return f"BSP-{self.pk}"


class Bereitstellbuchung(models.Model):
    """Unveränderliches Bereitstelljournal; jede Zeile verweist auf die zugehörige Lagerbewegung."""

    class Art(models.TextChoices):
        BEREITSTELLUNG = "BEREITSTELLUNG", "Bereitstellung (Lager → Linie)"
        RUECKLAGERUNG = "RUECKLAGERUNG", "Rücklagerung (Linie → Lager)"
        VERBRAUCH = "VERBRAUCH", "Verbrauch (Materialentnahme zum Auftrag)"

    position = models.ForeignKey(Bereitstellposition, on_delete=models.PROTECT, related_name="buchungen",
                                 verbose_name="Position")
    art = models.CharField("Art", max_length=14, choices=Art.choices)
    menge = models.DecimalField("Menge", max_digits=14, decimal_places=3)
    charge = models.ForeignKey(Charge, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                               verbose_name="Charge")
    von_lagerort = models.ForeignKey(Lagerort, on_delete=models.PROTECT, related_name="+", verbose_name="Von")
    von_lagerplatz = models.ForeignKey(Lagerplatz, null=True, blank=True, on_delete=models.PROTECT,
                                       related_name="+", verbose_name="Von Platz")
    nach_lagerort = models.ForeignKey(Lagerort, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                      verbose_name="Nach")
    nach_lagerplatz = models.ForeignKey(Lagerplatz, null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="+", verbose_name="Nach Platz")
    lagerbewegung = models.OneToOneField(Lagerbewegung, on_delete=models.PROTECT, related_name="+",
                                         verbose_name="Lagerbewegung")
    materialentnahme = models.OneToOneField(Materialentnahme, null=True, blank=True, on_delete=models.PROTECT,
                                            related_name="+", verbose_name="Materialentnahme")
    gescannt = models.BooleanField("Per Barcode erfasst", default=False)
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True, db_index=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="+", verbose_name="Benutzer")

    class Meta:
        verbose_name = "Bereitstellbuchung"
        verbose_name_plural = "Bereitstelljournal"
        ordering = ["zeitpunkt", "pk"]

    def __str__(self):
        return f"{self.position} {self.get_art_display()} {self.menge}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise BereitstellungFehler("Bereitstellbuchungen sind unveränderlich – bitte eine Rücklagerung buchen.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise BereitstellungFehler("Bereitstellbuchungen dürfen nicht gelöscht werden.")

    @property
    def von_text(self):
        return str(self.von_lagerplatz) if self.von_lagerplatz_id else self.von_lagerort.code

    @property
    def nach_text(self):
        if not self.nach_lagerort_id:
            return f"Verbrauch {self.position.liste.fertigungsauftrag.nummer}"
        return str(self.nach_lagerplatz) if self.nach_lagerplatz_id else self.nach_lagerort.code
