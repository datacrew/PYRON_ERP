"""Retouren/RMA – Kundenreklamationen (P5 Feature B1).

Ablauf: Antrag (Kunde/Auftrag/Lieferschein, Positionen mit Artikel, Menge, Charge/Seriennummer, Grund) →
Genehmigung (optional über eine Freigabekette, Prozess „rma.genehmigung") → Wareneingang der Retoure (Zugang in den
Sperrbestand) → Prüfung mit Entscheidung je Position (Wiedereinlagerung, Sperrlager, Verschrottung, Nacharbeit,
Weiterleitung an den Lieferanten, Rücksendung an den Kunden) → Erledigung (Gutschrift, Ersatzlieferung, Reparatur,
Ablehnung). Jeder Schritt wird im unveränderbaren RMA-Protokoll festgehalten (PostgreSQL-Trigger, GoBD).
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.stammdaten.models import Artikel, Geschaeftspartner


class RMAFehler(Exception):
    """Fachfehler im RMA-Ablauf (Oberfläche: Meldung, API: HTTP 409)."""


class Rueckgabegrund(models.Model):
    """Katalog der Rückgabegründe (Statistik „Gründe")."""
    code = models.CharField("Kürzel", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    lieferantenbezug = models.BooleanField(
        "Typischer Lieferantenmangel", default=False,
        help_text="Vorschlag „Weiterleitung an Lieferant\" bei der Prüfung (Regress)")
    aktiv = models.BooleanField("Aktiv", default=True)
    reihenfolge = models.PositiveSmallIntegerField("Reihenfolge", default=100)

    class Meta:
        verbose_name = "Rückgabegrund"
        verbose_name_plural = "Rückgabegründe"
        ordering = ["reihenfolge", "bezeichnung"]

    def __str__(self):
        return self.bezeichnung


class Rueckgabe(models.Model):
    """RMA-Vorgang (Kundenretoure). Nummer aus dem Nummernkreis „RMA"."""

    class Status(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Angelegt (Antrag)"
        GENEHMIGT = "GENEHMIGT", "Genehmigt"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt"
        EINGEGANGEN = "EINGEGANGEN", "Ware eingegangen"
        GEPRUEFT = "GEPRUEFT", "Geprüft"
        ERLEDIGT = "ERLEDIGT", "Erledigt"
        STORNIERT = "STORNIERT", "Storniert"

    class Erledigungsart(models.TextChoices):
        GUTSCHRIFT = "GUTSCHRIFT", "Gutschrift"
        ERSATZ = "ERSATZ", "Ersatzlieferung"
        REPARATUR = "REPARATUR", "Reparatur"
        ABLEHNUNG = "ABLEHNUNG", "Ablehnung (keine Leistung)"

    OFFENE_STATI = (Status.ANGELEGT, Status.GENEHMIGT, Status.EINGEGANGEN, Status.GEPRUEFT)
    FARBEN = {"ANGELEGT": "secondary", "GENEHMIGT": "primary", "ABGELEHNT": "danger", "EINGEGANGEN": "info",
              "GEPRUEFT": "warning", "ERLEDIGT": "success", "STORNIERT": "dark"}

    nummer = models.CharField("RMA-Nummer", max_length=40, unique=True)
    kunde = models.ForeignKey(Geschaeftspartner, on_delete=models.PROTECT, related_name="rueckgaben",
                              verbose_name="Kunde", limit_choices_to={"ist_kunde": True})
    auftrag = models.ForeignKey("vertrieb.Auftrag", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="rueckgaben", verbose_name="Auftrag")
    lieferung = models.ForeignKey("vertrieb.Lieferung", null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="rueckgaben", verbose_name="Lieferschein")
    rechnung = models.ForeignKey("belege.Beleg", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                 verbose_name="Rechnung")
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.ANGELEGT,
                              db_index=True)
    datum = models.DateField("Antragsdatum", default=timezone.localdate)
    kunde_referenz = models.CharField("Reklamationsnr. des Kunden", max_length=50, blank=True)
    beschreibung = models.TextField("Reklamationsbeschreibung", blank=True)
    lieferdatum = models.DateField("Lieferdatum", null=True, blank=True)
    gewaehrleistung_bis = models.DateField("Gewährleistung bis", null=True, blank=True)
    kulanz = models.BooleanField("Kulanzfall (außerhalb der Gewährleistung)", default=False)
    lagerort = models.ForeignKey("lager.Lagerort", null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="+", verbose_name="Retourenlager")
    erledigungsart = models.CharField("Erledigungsart", max_length=12, choices=Erledigungsart.choices, blank=True)
    gutschrift = models.ForeignKey("belege.Beleg", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+", verbose_name="Gutschrift")
    ersatzauftrag = models.ForeignKey("vertrieb.Auftrag", null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="+", verbose_name="Ersatzauftrag")
    warenwert = models.DecimalField("Warenwert netto", max_digits=14, decimal_places=2, default=0)
    gutschrift_betrag = models.DecimalField("Gutschrift netto", max_digits=14, decimal_places=2, default=0)
    kosten = models.DecimalField("Interne Kosten (Prüfung, Fracht, Nacharbeit)", max_digits=12, decimal_places=2,
                                 default=0)
    ablehngrund = models.CharField("Ablehnungsgrund", max_length=300, blank=True)
    bemerkung = models.TextField("Bemerkung zur Erledigung", blank=True)
    genehmigt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="Genehmigt/abgelehnt von")
    genehmigt_am = models.DateTimeField("Genehmigt/abgelehnt am", null=True, blank=True)
    eingegangen_am = models.DateField("Ware eingegangen am", null=True, blank=True)
    geprueft_am = models.DateTimeField("Geprüft am", null=True, blank=True)
    erledigt_am = models.DateTimeField("Erledigt am", null=True, blank=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="Erstellt von")
    erstellt_am = models.DateTimeField("Erstellt am", auto_now_add=True)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Retoure (RMA)"
        verbose_name_plural = "Retouren (RMA)"
        ordering = ["-datum", "-pk"]
        indexes = [models.Index(fields=["kunde", "datum"], name="rma_kunde_datum")]

    def __str__(self):
        return f"RMA {self.nummer}"

    @property
    def farbe(self):
        return self.FARBEN.get(self.status, "secondary")

    @property
    def ist_offen(self):
        return self.status in self.OFFENE_STATI

    def delete(self, *args, **kwargs):
        raise RMAFehler("Retouren werden nie gelöscht – bitte stornieren.")


class Rueckgabeposition(models.Model):
    class Entscheidung(models.TextChoices):
        LAGER = "LAGER", "Zurück an Lager (freier Bestand)"
        SPERRLAGER = "SPERRLAGER", "Sperrlager / Quarantäne"
        VERSCHROTTUNG = "VERSCHROTTUNG", "Verschrottung"
        NACHARBEIT = "NACHARBEIT", "Nacharbeit / Reparatur"
        LIEFERANT = "LIEFERANT", "Weiterleitung an Lieferant (Regress)"
        KUNDE = "KUNDE", "Rücksendung an den Kunden"

    rueckgabe = models.ForeignKey(Rueckgabe, on_delete=models.PROTECT, related_name="positionen")
    position = models.PositiveIntegerField("Pos.", default=10)
    artikel = models.ForeignKey(Artikel, on_delete=models.PROTECT, related_name="rueckgabepositionen",
                                verbose_name="Artikel")
    menge = models.DecimalField("Menge", max_digits=12, decimal_places=3)
    einheit = models.CharField("Einheit", max_length=10, blank=True)
    charge = models.ForeignKey("lager.Charge", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                               verbose_name="Charge/Seriennummer")
    lieferposition = models.ForeignKey("vertrieb.LieferPosition", null=True, blank=True, on_delete=models.PROTECT,
                                       related_name="rueckgabepositionen", verbose_name="Lieferscheinposition")
    grund = models.ForeignKey(Rueckgabegrund, on_delete=models.PROTECT, related_name="positionen",
                              verbose_name="Rückgabegrund")
    fehlerbeschreibung = models.CharField("Fehlerbeschreibung des Kunden", max_length=300, blank=True)
    einzelpreis = models.DecimalField("Einzelpreis netto", max_digits=12, decimal_places=4, default=0)
    befund = models.TextField("Prüfbefund (QS)", blank=True)
    entscheidung = models.CharField("Entscheidung", max_length=14, choices=Entscheidung.choices, blank=True)
    lieferant = models.ForeignKey(Geschaeftspartner, null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="+", verbose_name="Lieferant (Regress)")
    abweichung = models.ForeignKey("qualitaet.Abweichung", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="rueckgabepositionen", verbose_name="Lieferantenreklamation")
    bewegung_eingang = models.ForeignKey("lager.Lagerbewegung", null=True, blank=True, on_delete=models.PROTECT,
                                         related_name="+", verbose_name="Lagerbewegung Wareneingang")
    bewegung_entscheidung = models.ForeignKey("lager.Lagerbewegung", null=True, blank=True,
                                              on_delete=models.PROTECT, related_name="+",
                                              verbose_name="Lagerbewegung Entscheidung")
    bewegung_erledigung = models.ForeignKey("lager.Lagerbewegung", null=True, blank=True, on_delete=models.PROTECT,
                                            related_name="+", verbose_name="Lagerbewegung Erledigung")

    class Meta:
        verbose_name = "RMA-Position"
        verbose_name_plural = "RMA-Positionen"
        ordering = ["rueckgabe", "position", "pk"]

    def __str__(self):
        return f"{self.rueckgabe.nummer}/{self.position} {self.artikel.artikelnummer}"

    @property
    def wert(self):
        return (self.menge * self.einzelpreis).quantize(Decimal("0.01"))


class Rueckgabeprotokoll(models.Model):
    """Unveränderbares Protokoll aller Statuswechsel und Aktionen (Trigger, nur Anfügen)."""

    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Angelegt"
        GENEHMIGT = "GENEHMIGT", "Genehmigt"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt"
        EINGANG = "EINGANG", "Wareneingang gebucht"
        BEFUND = "BEFUND", "Prüfbefund erfasst"
        GEPRUEFT = "GEPRUEFT", "Prüfung abgeschlossen"
        ERLEDIGT = "ERLEDIGT", "Erledigt"
        STORNIERT = "STORNIERT", "Storniert"
        DRUCK = "DRUCK", "Gedruckt / versendet"

    rueckgabe = models.ForeignKey(Rueckgabe, on_delete=models.PROTECT, related_name="protokoll")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)
    aktion = models.CharField("Aktion", max_length=10, choices=Aktion.choices)
    status_vorher = models.CharField("Status vorher", max_length=12, blank=True)
    status_nachher = models.CharField("Status nachher", max_length=12, blank=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="+", verbose_name="Benutzer")
    text = models.CharField("Text", max_length=500, blank=True)
    daten = models.JSONField("Daten", default=dict, blank=True)

    class Meta:
        verbose_name = "RMA-Protokolleintrag"
        verbose_name_plural = "RMA-Protokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.rueckgabe_id} {self.aktion} {self.zeitpunkt:%d.%m.%Y %H:%M}"
