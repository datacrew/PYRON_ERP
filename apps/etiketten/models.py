"""Etiketten-Designer & Etikettendruck (P5 Feature A2).

* ``Etikettenformat`` – Größe eines Etiketts in mm, Anordnung auf Rolle oder Bogen (Spalten × Zeilen, Abstände,
  Ränder). Mitgelieferte Standardformate (``standard=True``) sind schreibgeschützt und nicht löschbar, aber kopierbar.
* ``Etikettenvorlage`` – Gestaltung (JSON mit Elementen) für einen Datenkontext (Artikel, Lagerplatz, Charge …).
  Jede inhaltliche Änderung erzeugt eine neue ``VorlagenVersion``; Standardvorlagen sind wie Standardformate
  schreibgeschützt und nur kopierbar. Vorlagen werden nicht gelöscht, sondern deaktiviert (Versionen bleiben).
* ``VorlagenVersion`` – unveränderliche Versionshistorie (Inhalt, Schema-Version, SHA-256), DB-Trigger (0002).
* ``Etikettendruck`` – unveränderliches Protokoll gedruckter/exportierter Etiketten (wer, was, wann, welche
  Vorlagenversion, welcher Druckauftrag), DB-Trigger (0002).
"""
import hashlib
from decimal import Decimal
import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL
SCHEMA_VERSION = 1


class EtikettenFehler(Exception):
    """Fachlicher Fehler im Etikettenmodul (Oberfläche: Meldung, API: HTTP 409)."""


class Kontext(models.TextChoices):
    ARTIKEL = "ARTIKEL", "Artikel"
    LAGERPLATZ = "LAGERPLATZ", "Lagerplatz"
    CHARGE = "CHARGE", "Charge / Seriennummer"
    WARENEINGANG = "WARENEINGANG", "Wareneingang"
    PACKSTUECK = "PACKSTUECK", "Packstück (Lieferschein)"
    INVENTUR = "INVENTUR", "Zähletikett (Inventur)"
    VERSAND = "VERSAND", "Versandetikett (Paketversand)"
    GEFAHRGUT = "GEFAHRGUT", "Gefahrgut-Kennzeichnung (ADR)"
    FREI = "FREI", "Frei (ohne Datenquelle)"


class Etikettenformat(models.Model):
    class Art(models.TextChoices):
        ROLLE = "ROLLE", "Rolle (ein Etikett je Seite)"
        BOGEN = "BOGEN", "Bogen (mehrere Etiketten je Seite)"

    name = models.CharField("Bezeichnung", max_length=80, unique=True)
    beschreibung = models.CharField("Beschreibung", max_length=255, blank=True)
    art = models.CharField("Art", max_length=5, choices=Art.choices, default=Art.ROLLE)
    breite_mm = models.DecimalField("Etikettbreite (mm)", max_digits=6, decimal_places=2)
    hoehe_mm = models.DecimalField("Etiketthöhe (mm)", max_digits=6, decimal_places=2)
    seite_breite_mm = models.DecimalField("Seitenbreite (mm)", max_digits=6, decimal_places=2, null=True, blank=True,
                                          help_text="Nur Bogen, z. B. 210 für A4. Bei Rollen = Etikettbreite.")
    seite_hoehe_mm = models.DecimalField("Seitenhöhe (mm)", max_digits=6, decimal_places=2, null=True, blank=True,
                                         help_text="Nur Bogen, z. B. 297 für A4.")
    spalten = models.PositiveSmallIntegerField("Spalten", default=1)
    zeilen = models.PositiveSmallIntegerField("Zeilen", default=1)
    abstand_x_mm = models.DecimalField("Abstand waagerecht (mm)", max_digits=5, decimal_places=2, default=0)
    abstand_y_mm = models.DecimalField("Abstand senkrecht (mm)", max_digits=5, decimal_places=2, default=0)
    rand_oben_mm = models.DecimalField("Rand oben (mm)", max_digits=5, decimal_places=2, default=0)
    rand_links_mm = models.DecimalField("Rand links (mm)", max_digits=5, decimal_places=2, default=0)
    standard = models.BooleanField("Standardformat", default=False, editable=False,
                                   help_text="Mitgeliefert: schreibgeschützt, nicht löschbar, aber kopierbar.")
    aktiv = models.BooleanField("Aktiv", default=True)
    angelegt_am = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "Etikettenformat"
        verbose_name_plural = "Etikettenformate"
        ordering = ["-standard", "name"]
        constraints = [
            models.CheckConstraint(condition=Q(breite_mm__gt=0) & Q(hoehe_mm__gt=0), name="etikettenformat_groesse"),
            models.CheckConstraint(condition=Q(spalten__gte=1) & Q(zeilen__gte=1), name="etikettenformat_raster"),
        ]

    def __str__(self):
        return self.name

    @property
    def ist_bogen(self):
        return self.art == self.Art.BOGEN

    @property
    def je_seite(self):
        return self.spalten * self.zeilen if self.ist_bogen else 1

    @property
    def seite(self):
        """(Breite, Höhe) der Druckseite in mm."""
        if self.ist_bogen:
            return float(self.seite_breite_mm), float(self.seite_hoehe_mm)
        return float(self.breite_mm), float(self.hoehe_mm)

    def position(self, index):
        """Linke obere Ecke (x, y) in mm des Etiketts ``index`` (0-basiert, zeilenweise) auf der Seite."""
        if not self.ist_bogen:
            return 0.0, 0.0
        sp, ze = index % self.spalten, index // self.spalten
        return (float(self.rand_links_mm) + sp * (float(self.breite_mm) + float(self.abstand_x_mm)),
                float(self.rand_oben_mm) + ze * (float(self.hoehe_mm) + float(self.abstand_y_mm)))

    def clean(self):
        if self.ist_bogen:
            if not self.seite_breite_mm or not self.seite_hoehe_mm:
                raise ValidationError("Für Bögen sind Seitenbreite und -höhe Pflicht (A4: 210 × 297 mm).")
            breite = (self.rand_links_mm + self.spalten * self.breite_mm + (self.spalten - 1) * self.abstand_x_mm)
            hoehe = (self.rand_oben_mm + self.zeilen * self.hoehe_mm + (self.zeilen - 1) * self.abstand_y_mm)
            if breite > self.seite_breite_mm + Decimal("0.5") or hoehe > self.seite_hoehe_mm + Decimal("0.5"):
                raise ValidationError(f"Die Etiketten passen nicht auf die Seite (benötigt {breite:.1f} × "
                                      f"{hoehe:.1f} mm, Seite {self.seite_breite_mm} × {self.seite_hoehe_mm} mm).")
        else:
            self.spalten = self.zeilen = 1


class Etikettenvorlage(models.Model):
    name = models.CharField("Bezeichnung", max_length=100, unique=True)
    beschreibung = models.CharField("Beschreibung", max_length=255, blank=True)
    kontext = models.CharField("Datenkontext", max_length=12, choices=Kontext.choices, default=Kontext.ARTIKEL,
                               help_text="Bestimmt, welche Variablen zur Verfügung stehen und wo die Vorlage "
                                         "angeboten wird.")
    format = models.ForeignKey(Etikettenformat, on_delete=models.PROTECT, related_name="vorlagen",
                               verbose_name="Format")
    inhalt = models.JSONField("Inhalt (aktuelle Version)", default=dict, blank=True)
    version = models.PositiveIntegerField("Aktuelle Version", default=0, editable=False)
    standard = models.BooleanField("Standardvorlage", default=False, editable=False)
    aktiv = models.BooleanField("Aktiv", default=True)
    kopie_von = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                  verbose_name="Kopie von", editable=False)
    angelegt_am = models.DateTimeField(default=timezone.now)
    geaendert_am = models.DateTimeField(default=timezone.now)
    geaendert_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                      editable=False)

    class Meta:
        verbose_name = "Etikettenvorlage"
        verbose_name_plural = "Etikettenvorlagen"
        ordering = ["kontext", "-standard", "name"]

    def __str__(self):
        return self.name


def inhalt_pruefsumme(inhalt):
    return hashlib.sha256(json.dumps(inhalt, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


class VorlagenVersion(models.Model):
    vorlage = models.ForeignKey(Etikettenvorlage, on_delete=models.PROTECT, related_name="versionen")
    version = models.PositiveIntegerField("Version")
    schema_version = models.PositiveSmallIntegerField("Schema-Version", default=SCHEMA_VERSION)
    inhalt = models.JSONField("Inhalt")
    format_name = models.CharField("Format zum Zeitpunkt", max_length=80, blank=True)
    pruefsumme = models.CharField("SHA-256", max_length=64)
    kommentar = models.CharField("Änderungskommentar", max_length=255, blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.DO_NOTHING,
                                     db_constraint=False, related_name="+")
    erstellt_am = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "Vorlagenversion"
        verbose_name_plural = "Vorlagenversionen"
        ordering = ["vorlage", "-version"]
        constraints = [models.UniqueConstraint(fields=["vorlage", "version"], name="etikett_version_eindeutig")]

    def __str__(self):
        return f"{self.vorlage} v{self.version}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise EtikettenFehler("Vorlagenversionen sind unveränderbar.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise EtikettenFehler("Vorlagenversionen sind unveränderbar.")


class Etikettendruck(models.Model):
    class Ausgabe(models.TextChoices):
        PDF = "PDF", "PDF"
        ZPL = "ZPL", "ZPL (Zebra)"

    zeitpunkt = models.DateTimeField(default=timezone.now, db_index=True)
    # Verweise ohne DB-Fremdschlüssel: reine Anfügetabelle (Trigger), Bezeichnungen werden lesbar festgehalten.
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False,
                                 related_name="+")
    vorlage = models.ForeignKey(Etikettenvorlage, null=True, blank=True, on_delete=models.DO_NOTHING,
                                db_constraint=False, related_name="drucke")
    vorlage_name = models.CharField("Vorlage", max_length=100)
    vorlage_version = models.PositiveIntegerField("Vorlagenversion")
    kontext = models.CharField("Datenkontext", max_length=12, choices=Kontext.choices)
    objekte = models.CharField("Datensätze", max_length=500, blank=True, help_text="IDs der Quelldatensätze.")
    anzahl = models.PositiveIntegerField("Anzahl Etiketten")
    startposition = models.PositiveSmallIntegerField("Startposition", default=1)
    ausgabe = models.CharField("Ausgabe", max_length=3, choices=Ausgabe.choices)
    gedruckt = models.BooleanField("An Drucker gesendet", default=False,
                                   help_text="Nein = als Datei heruntergeladen.")
    druckauftrag = models.ForeignKey("druck.Druckauftrag", null=True, blank=True, on_delete=models.DO_NOTHING,
                                     db_constraint=False, related_name="+")
    pruefsumme = models.CharField("SHA-256 der Ausgabe", max_length=64)

    class Meta:
        verbose_name = "Etikettendruck"
        verbose_name_plural = "Etikettenprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.vorlage_name} v{self.vorlage_version}: {self.anzahl} Etikett(en)"

    def save(self, *args, **kwargs):
        if self.pk:
            raise EtikettenFehler("Das Etikettenprotokoll ist unveränderbar (nur Anfügen).")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise EtikettenFehler("Das Etikettenprotokoll ist unveränderbar (nur Anfügen).")
