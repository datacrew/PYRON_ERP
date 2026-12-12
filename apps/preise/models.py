"""Preise (P5 E5): Kunden-/Artikelgruppen, Preislisten mit Gültigkeit und Mengenstaffeln, Rabattmatrix und das
unveränderbare Preisprotokoll. Die Preisfindung selbst steht in ``preisfindung.py``."""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.stammdaten.models import Artikel, Geschaeftspartner

BENUTZER = settings.AUTH_USER_MODEL
PROZENT = [MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))]


class PreisFehler(Exception):
    """Fachfehler der Preispflege (→ Meldung bzw. HTTP 409)."""


def _gueltigkeit_pruefen(obj):
    if obj.gueltig_ab and obj.gueltig_bis and obj.gueltig_bis < obj.gueltig_ab:
        raise ValidationError({"gueltig_bis": "„Gültig bis“ liegt vor „Gültig ab“."})


class Kundengruppe(models.Model):
    code = models.CharField("Code", max_length=20, unique=True)
    name = models.CharField("Bezeichnung", max_length=100)
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)

    class Meta:
        verbose_name = "Kundengruppe"
        verbose_name_plural = "Kundengruppen"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} – {self.name}"


class Artikelgruppe(models.Model):
    code = models.CharField("Code", max_length=20, unique=True)
    name = models.CharField("Bezeichnung", max_length=100)
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)

    class Meta:
        verbose_name = "Artikelgruppe (Preise)"
        verbose_name_plural = "Artikelgruppen (Preise)"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} – {self.name}"


class KundengruppeZuordnung(models.Model):
    """Ein Kunde gehört höchstens einer Kundengruppe an."""
    partner = models.OneToOneField(Geschaeftspartner, on_delete=models.CASCADE, related_name="preis_kundengruppe",
                                   verbose_name="Kunde", limit_choices_to={"ist_kunde": True})
    gruppe = models.ForeignKey(Kundengruppe, on_delete=models.CASCADE, related_name="zuordnungen",
                               verbose_name="Kundengruppe")

    class Meta:
        verbose_name = "Kundengruppen-Zuordnung"
        verbose_name_plural = "Kundengruppen-Zuordnungen"
        ordering = ["gruppe__code", "partner__name"]

    def __str__(self):
        return f"{self.partner} → {self.gruppe.code}"


class ArtikelgruppeZuordnung(models.Model):
    """Ein Artikel gehört höchstens einer Preis-Artikelgruppe an."""
    artikel = models.OneToOneField(Artikel, on_delete=models.CASCADE, related_name="preis_artikelgruppe",
                                   verbose_name="Artikel")
    gruppe = models.ForeignKey(Artikelgruppe, on_delete=models.CASCADE, related_name="zuordnungen",
                               verbose_name="Artikelgruppe")

    class Meta:
        verbose_name = "Artikelgruppen-Zuordnung"
        verbose_name_plural = "Artikelgruppen-Zuordnungen"
        ordering = ["gruppe__code", "artikel__artikelnummer"]

    def __str__(self):
        return f"{self.artikel.artikelnummer} → {self.gruppe.code}"


class Preisliste(models.Model):
    """Preisliste für einen Kunden, eine Kundengruppe oder – ohne beides – für alle Kunden.

    Bei mehreren gültigen Listen derselben Ebene gewinnt die kleinere Priorität (dann die neuere Liste).
    ``rabatt_erlaubt = False`` kennzeichnet eine Nettopreisliste: die Rabattmatrix wird dann nicht angewendet."""
    code = models.CharField("Code", max_length=20, unique=True)
    name = models.CharField("Bezeichnung", max_length=100)
    partner = models.ForeignKey(Geschaeftspartner, null=True, blank=True, on_delete=models.CASCADE,
                                related_name="preislisten", verbose_name="Kunde",
                                limit_choices_to={"ist_kunde": True})
    kundengruppe = models.ForeignKey(Kundengruppe, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="preislisten", verbose_name="Kundengruppe")
    gueltig_ab = models.DateField("Gültig ab", null=True, blank=True)
    gueltig_bis = models.DateField("Gültig bis", null=True, blank=True)
    prioritaet = models.PositiveSmallIntegerField("Priorität", default=100,
                                                  help_text="Kleinere Zahl gewinnt bei mehreren gültigen Listen.")
    rabatt_erlaubt = models.BooleanField("Rabattmatrix anwenden", default=True,
                                         help_text="Aus = Nettopreisliste (keine zusätzlichen Matrix-Rabatte).")
    aktiv = models.BooleanField("Aktiv", default=True)
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)

    class Meta:
        verbose_name = "Preisliste"
        verbose_name_plural = "Preislisten"
        ordering = ["prioritaet", "code"]
        constraints = [models.CheckConstraint(
            condition=models.Q(partner__isnull=True) | models.Q(kundengruppe__isnull=True),
            name="preisliste_kunde_oder_gruppe")]

    def __str__(self):
        return f"{self.code} – {self.name}"

    def clean(self):
        _gueltigkeit_pruefen(self)
        if self.partner_id and self.kundengruppe_id:
            raise ValidationError("Eine Preisliste gilt entweder für einen Kunden oder für eine Kundengruppe.")

    @property
    def ebene(self):
        if self.partner_id:
            return f"Kunde {self.partner.name}"
        if self.kundengruppe_id:
            return f"Kundengruppe {self.kundengruppe.code}"
        return "alle Kunden"


class Preislistenposition(models.Model):
    """Staffelpreis: ab ``ab_menge`` gilt ``preis`` (netto je Verkaufseinheit)."""
    preisliste = models.ForeignKey(Preisliste, on_delete=models.CASCADE, related_name="positionen",
                                   verbose_name="Preisliste")
    artikel = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name="preislistenpositionen",
                                verbose_name="Artikel")
    ab_menge = models.DecimalField("Ab Menge", max_digits=12, decimal_places=3, default=1,
                                   validators=[MinValueValidator(Decimal("0"))])
    preis = models.DecimalField("Preis netto", max_digits=12, decimal_places=4,
                                validators=[MinValueValidator(Decimal("0"))])

    class Meta:
        verbose_name = "Preislistenposition"
        verbose_name_plural = "Preislistenpositionen"
        ordering = ["artikel__artikelnummer", "ab_menge"]
        constraints = [models.UniqueConstraint(fields=["preisliste", "artikel", "ab_menge"],
                                               name="preisliste_artikel_staffel_eindeutig")]

    def __str__(self):
        return f"{self.preisliste.code}: {self.artikel.artikelnummer} ab {Decimal(self.ab_menge).normalize():f}"


class Rabattregel(models.Model):
    """Zelle der Rabattmatrix: Kundenseite (Kunde | Kundengruppe | alle) × Artikelseite (Artikel | Artikelgruppe |
    alle), optional ab Menge und befristet. Es gilt genau eine Regel – die spezifischste (siehe preisfindung.py)."""
    partner = models.ForeignKey(Geschaeftspartner, null=True, blank=True, on_delete=models.CASCADE,
                                related_name="rabattregeln", verbose_name="Kunde",
                                limit_choices_to={"ist_kunde": True})
    kundengruppe = models.ForeignKey(Kundengruppe, null=True, blank=True, on_delete=models.CASCADE,
                                     related_name="rabattregeln", verbose_name="Kundengruppe")
    artikel = models.ForeignKey(Artikel, null=True, blank=True, on_delete=models.CASCADE,
                                related_name="rabattregeln", verbose_name="Artikel")
    artikelgruppe = models.ForeignKey(Artikelgruppe, null=True, blank=True, on_delete=models.CASCADE,
                                      related_name="rabattregeln", verbose_name="Artikelgruppe")
    ab_menge = models.DecimalField("Ab Menge", max_digits=12, decimal_places=3, default=0,
                                   validators=[MinValueValidator(Decimal("0"))])
    rabatt_prozent = models.DecimalField("Rabatt %", max_digits=5, decimal_places=2, validators=PROZENT)
    gueltig_ab = models.DateField("Gültig ab", null=True, blank=True)
    gueltig_bis = models.DateField("Gültig bis", null=True, blank=True)
    aktiv = models.BooleanField("Aktiv", default=True)
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)

    class Meta:
        verbose_name = "Rabattregel"
        verbose_name_plural = "Rabattmatrix"
        ordering = ["kundengruppe__code", "partner__name", "artikelgruppe__code", "artikel__artikelnummer",
                    "ab_menge"]
        constraints = [
            models.CheckConstraint(condition=models.Q(partner__isnull=True) | models.Q(kundengruppe__isnull=True),
                                   name="rabattregel_kunde_oder_gruppe"),
            models.CheckConstraint(condition=models.Q(artikel__isnull=True) | models.Q(artikelgruppe__isnull=True),
                                   name="rabattregel_artikel_oder_gruppe"),
        ]

    def __str__(self):
        return f"{self.kundenseite} × {self.artikelseite}: {self.rabatt_prozent} %"

    def clean(self):
        _gueltigkeit_pruefen(self)
        if self.partner_id and self.kundengruppe_id:
            raise ValidationError("Entweder Kunde oder Kundengruppe angeben, nicht beides.")
        if self.artikel_id and self.artikelgruppe_id:
            raise ValidationError("Entweder Artikel oder Artikelgruppe angeben, nicht beides.")
        if not (self.partner_id or self.kundengruppe_id or self.artikel_id or self.artikelgruppe_id):
            raise ValidationError("Eine Rabattregel braucht mindestens einen Kunden, eine Kundengruppe, einen "
                                  "Artikel oder eine Artikelgruppe.")

    @property
    def kundenseite(self):
        if self.partner_id:
            return f"Kunde {self.partner.name}"
        if self.kundengruppe_id:
            return f"Kundengruppe {self.kundengruppe.code}"
        return "alle Kunden"

    @property
    def artikelseite(self):
        if self.artikel_id:
            return f"Artikel {self.artikel.artikelnummer}"
        if self.artikelgruppe_id:
            return f"Artikelgruppe {self.artikelgruppe.code}"
        return "alle Artikel"


class Preisprotokoll(models.Model):
    """Unveränderbares Protokoll aller Preisänderungen (Anlage, Änderung, Löschung) – DB-Trigger
    ``preise_protokoll_unveraenderlich``."""

    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Angelegt"
        GEAENDERT = "GEAENDERT", "Geändert"
        GELOESCHT = "GELOESCHT", "Gelöscht"

    aktion = models.CharField("Aktion", max_length=10, choices=Aktion.choices)
    objekt = models.CharField("Objekt", max_length=40)
    objekt_id = models.BigIntegerField("Objekt-ID", null=True)
    bezug = models.CharField("Bezug", max_length=200, blank=True)
    alt = models.JSONField("Vorher", default=dict, blank=True)
    neu = models.JSONField("Nachher", default=dict, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)

    class Meta:
        verbose_name = "Preisprotokoll"
        verbose_name_plural = "Preisprotokoll"
        ordering = ["-zeitpunkt", "-pk"]
        indexes = [models.Index(fields=["objekt", "objekt_id"])]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.objekt} {self.bezug} {self.get_aktion_display()}"

    @property
    def aenderungen(self):
        """[(Feld, vorher, nachher)] nur für geänderte Felder."""
        felder = sorted(set(self.alt) | set(self.neu))
        return [(f, self.alt.get(f), self.neu.get(f)) for f in felder if self.alt.get(f) != self.neu.get(f)]
