"""Anlagenbuchhaltung und Investitionsplanung (P3 Feature 2).

* ``Anlagenklasse`` – Vorgaben je Anlagenart (Bestands-/AfA-Konto, Nutzungsdauer, Methode).
* ``Anlage`` – Anlagegut mit Anschaffung, AfA-Parametern, gebuchter AfA (``afa_bis``/``afa_kumuliert``) und Abgang.
* ``AfaLauf``/``AfaPosition`` – monatlicher AfA-Lauf mit Sammelbuchung in der Fibu (GoBD: unveränderlich,
  Korrektur nur per Storno des jeweils letzten Laufs).
* ``Investition`` – Investitionsplan je Jahr/Kostenstelle mit Genehmigungsworkflow und Plan/Ist-Vergleich.
* ``Anlagenprotokoll`` – unveränderliches Audit-Protokoll.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.stammdaten.models import Geschaeftspartner, Konto

NULL = Decimal("0.00")
BENUTZER = settings.AUTH_USER_MODEL


class AnlagenFehler(Exception):
    """Fachlicher Fehler der Anlagenbuchhaltung (wird dem Benutzer angezeigt, API: 409)."""


class Methode(models.TextChoices):
    LINEAR = "LINEAR", "Linear (§ 7 Abs. 1 EStG)"
    DEGRESSIV = "DEGRESSIV", "Degressiv mit Wechsel zu linear (§ 7 Abs. 2 EStG)"
    GWG = "GWG", "Geringwertiges Wirtschaftsgut – Sofortabschreibung (§ 6 Abs. 2 EStG)"
    SAMMELPOSTEN = "SAMMELPOSTEN", "Sammelposten – 5 Jahre (§ 6 Abs. 2a EStG)"
    KEINE = "KEINE", "Keine planmäßige AfA (z. B. Grundstück, Anlage im Bau)"


METHODE_KURZ = {"LINEAR": "linear", "DEGRESSIV": "degressiv", "GWG": "GWG", "SAMMELPOSTEN": "Sammelposten",
                "KEINE": "keine AfA"}


class Anlagenklasse(models.Model):
    code = models.CharField("Code", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=120)
    bestandskonto = models.ForeignKey(Konto, on_delete=models.PROTECT, related_name="+",
                                      verbose_name="Bestandskonto (Anlagenkonto)")
    afa_konto = models.ForeignKey(Konto, on_delete=models.PROTECT, related_name="+", verbose_name="AfA-Konto")
    methode = models.CharField("Standard-Methode", max_length=12, choices=Methode.choices, default=Methode.LINEAR)
    nutzungsdauer_monate = models.PositiveSmallIntegerField(
        "Standard-Nutzungsdauer (Monate)", default=60, help_text="Laut amtlicher AfA-Tabelle, z. B. 156 = 13 Jahre.")
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Anlagenklasse"
        verbose_name_plural = "Anlagenklassen"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} – {self.bezeichnung}"


class Investition(models.Model):
    class Status(models.TextChoices):
        GEPLANT = "GEPLANT", "Geplant"
        GENEHMIGT = "GENEHMIGT", "Genehmigt"
        BESTELLT = "BESTELLT", "Bestellt"
        AKTIVIERT = "AKTIVIERT", "Aktiviert"
        VERWORFEN = "VERWORFEN", "Verworfen"

    class Prioritaet(models.TextChoices):
        HOCH = "1", "Hoch (zwingend / Ersatz)"
        MITTEL = "2", "Mittel (Erweiterung)"
        NIEDRIG = "3", "Niedrig (wünschenswert)"

    OFFENE_STATI = (Status.GEPLANT, Status.GENEHMIGT, Status.BESTELLT)
    BUDGET_STATI = (Status.GENEHMIGT, Status.BESTELLT, Status.AKTIVIERT)

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    titel = models.CharField("Titel", max_length=200)
    beschreibung = models.TextField("Beschreibung / Begründung", blank=True)
    jahr = models.PositiveSmallIntegerField("Planjahr")
    monat = models.PositiveSmallIntegerField("Geplanter Monat", null=True, blank=True,
                                             choices=[(m, f"{m:02d}") for m in range(1, 13)])
    kostenstelle = models.CharField("Kostenstelle", max_length=20, blank=True)
    klasse = models.ForeignKey(Anlagenklasse, null=True, blank=True, on_delete=models.PROTECT,
                               related_name="investitionen", verbose_name="Anlagenklasse")
    planbetrag = models.DecimalField("Planbetrag netto", max_digits=14, decimal_places=2)
    prioritaet = models.CharField("Priorität", max_length=1, choices=Prioritaet.choices, default=Prioritaet.MITTEL)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.GEPLANT)
    verantwortlich = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                       verbose_name="Verantwortlich")
    bestellung = models.ForeignKey("einkauf.Bestellung", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="investitionen", verbose_name="Bestellung")
    genehmigt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    genehmigt_am = models.DateTimeField("Genehmigt am", null=True, blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Investition (Plan)"
        verbose_name_plural = "Investitionsplan"
        ordering = ["-jahr", "monat", "prioritaet", "nummer"]
        indexes = [models.Index(fields=["jahr", "status"], name="anlagen_inv_jahr_status")]

    def __str__(self):
        return f"{self.nummer} {self.titel}"

    @property
    def ist_bearbeitbar(self):
        return self.status == self.Status.GEPLANT


class Anlage(models.Model):
    class Status(models.TextChoices):
        AKTIV = "AKTIV", "Aktiv"
        ABGEGANGEN = "ABGEGANGEN", "Abgegangen"

    class Abgangsart(models.TextChoices):
        VERKAUF = "VERKAUF", "Verkauf"
        VERSCHROTTUNG = "VERSCHROTTUNG", "Verschrottung / Entsorgung"
        SONSTIGES = "SONSTIGES", "Sonstiger Abgang (Diebstahl, Untergang, Entnahme)"

    inventarnummer = models.CharField("Inventarnummer", max_length=30, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=200)
    klasse = models.ForeignKey(Anlagenklasse, on_delete=models.PROTECT, related_name="anlagen",
                               verbose_name="Anlagenklasse")
    bestandskonto = models.ForeignKey(Konto, on_delete=models.PROTECT, related_name="+",
                                      verbose_name="Bestandskonto")
    kostenstelle = models.CharField("Kostenstelle", max_length=20, blank=True)
    standort = models.CharField("Standort", max_length=100, blank=True)
    seriennummer = models.CharField("Serien-/Fahrgestellnummer", max_length=60, blank=True)
    bemerkung = models.TextField("Bemerkung", blank=True)
    # Anschaffung
    anschaffungsdatum = models.DateField("Anschaffungsdatum")
    anschaffungskosten = models.DecimalField("Anschaffungskosten netto", max_digits=14, decimal_places=2)
    lieferant = models.ForeignKey(Geschaeftspartner, null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="+", verbose_name="Lieferant")
    eingangsrechnung = models.ForeignKey("fibu.Eingangsrechnung", null=True, blank=True, on_delete=models.PROTECT,
                                         related_name="anlagen", verbose_name="Eingangsrechnung")
    bestellung = models.ForeignKey("einkauf.Bestellung", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="anlagen", verbose_name="Bestellung")
    investition = models.ForeignKey(Investition, null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="anlagen", verbose_name="Investition (Plan)")
    # Abschreibung
    methode = models.CharField("AfA-Methode", max_length=12, choices=Methode.choices)
    nutzungsdauer_monate = models.PositiveSmallIntegerField("Nutzungsdauer (Monate)", default=0)
    degressiv_satz = models.DecimalField("Degressiver Satz %", max_digits=5, decimal_places=2, null=True,
                                         blank=True)
    uebernahme_bis = models.DateField("AfA außerhalb gebucht bis", null=True, blank=True)
    afa_uebernahme = models.DecimalField("Übernommene kumulierte AfA", max_digits=14, decimal_places=2,
                                         default=NULL)
    # Gebuchter Stand (Services pflegen beides in derselben Transaktion wie die Fibu-Buchung)
    afa_bis = models.DateField("AfA gebucht bis", null=True, blank=True)
    afa_kumuliert = models.DecimalField("Kumulierte AfA", max_digits=14, decimal_places=2, default=NULL)
    # Abgang
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.AKTIV)
    abgangsdatum = models.DateField("Abgangsdatum", null=True, blank=True)
    abgangsart = models.CharField("Abgangsart", max_length=15, choices=Abgangsart.choices, blank=True)
    erloes = models.DecimalField("Veräußerungserlös netto", max_digits=14, decimal_places=2, default=NULL)
    abgang_afa = models.DecimalField("AfA im Abgangsjahr bis Abgang", max_digits=14, decimal_places=2, default=NULL)
    abgang_restbuchwert = models.DecimalField("Restbuchwert bei Abgang", max_digits=14, decimal_places=2,
                                              default=NULL)
    abgang_buchung = models.ForeignKey("fibu.Buchung", null=True, blank=True, on_delete=models.PROTECT,
                                       related_name="+", verbose_name="Abgangsbuchung")
    afa_bis_vor_abgang = models.DateField(null=True, blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Anlage"
        verbose_name_plural = "Anlagen"
        ordering = ["inventarnummer"]
        indexes = [models.Index(fields=["status", "klasse"], name="anlagen_status_klasse"),
                   models.Index(fields=["anschaffungsdatum"], name="anlagen_anschaffung")]

    def __str__(self):
        return f"{self.inventarnummer} {self.bezeichnung}"

    @property
    def methode_kurz(self):
        return METHODE_KURZ.get(self.methode, self.methode)

    @property
    def buchwert(self):
        if self.status == self.Status.ABGEGANGEN:
            return NULL
        return self.anschaffungskosten - self.afa_kumuliert

    @property
    def stammdaten_gesperrt(self):
        """Bewertungsrelevante Felder sind gesperrt, sobald AfA gebucht oder die Anlage abgegangen ist."""
        return self.status != self.Status.AKTIV or self.afa_positionen.filter(lauf__status="GEBUCHT").exists()


class AfaLauf(models.Model):
    class Status(models.TextChoices):
        GEBUCHT = "GEBUCHT", "Gebucht"
        STORNIERT = "STORNIERT", "Storniert"

    jahr = models.PositiveSmallIntegerField("Jahr")
    monat = models.PositiveSmallIntegerField("Monat")
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.GEBUCHT)
    summe = models.DecimalField("Summe AfA", max_digits=14, decimal_places=2, default=NULL)
    anzahl = models.PositiveIntegerField("Anlagen", default=0)
    buchung = models.ForeignKey("fibu.Buchung", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                verbose_name="Fibu-Buchung")
    gebucht_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    gebucht_am = models.DateTimeField("Gebucht am", default=timezone.now)
    storno_buchung = models.ForeignKey("fibu.Buchung", null=True, blank=True, on_delete=models.PROTECT,
                                       related_name="+", verbose_name="Stornobuchung")
    storniert_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    storniert_am = models.DateTimeField("Storniert am", null=True, blank=True)
    storno_grund = models.CharField("Stornogrund", max_length=250, blank=True)

    class Meta:
        verbose_name = "AfA-Lauf"
        verbose_name_plural = "AfA-Läufe"
        ordering = ["-jahr", "-monat", "-pk"]
        constraints = [models.UniqueConstraint(fields=["jahr", "monat"], condition=Q(status="GEBUCHT"),
                                               name="anlagen_afalauf_monat_eindeutig")]

    def __str__(self):
        return f"AfA-Lauf {self.monat:02d}/{self.jahr}"

    def delete(self, *args, **kwargs):
        raise AnlagenFehler("AfA-Läufe können nicht gelöscht werden – Korrektur per Storno.")


class AfaPosition(models.Model):
    lauf = models.ForeignKey(AfaLauf, on_delete=models.PROTECT, related_name="positionen")
    anlage = models.ForeignKey(Anlage, on_delete=models.PROTECT, related_name="afa_positionen")
    von = models.DateField("Von (Monatsanfang)")
    bis = models.DateField("Bis (Monatsende)")
    betrag = models.DecimalField("AfA", max_digits=14, decimal_places=2)
    buchwert_vorher = models.DecimalField("Buchwert vorher", max_digits=14, decimal_places=2)
    buchwert_nachher = models.DecimalField("Buchwert nachher", max_digits=14, decimal_places=2)
    afa_bis_vorher = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name = "AfA-Position"
        verbose_name_plural = "AfA-Positionen"
        ordering = ["lauf", "anlage__inventarnummer"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise AnlagenFehler("AfA-Positionen sind unveränderlich.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AnlagenFehler("AfA-Positionen können nicht gelöscht werden.")


class Anlagenprotokoll(models.Model):
    """Unveränderliches Audit-Protokoll (Anlagen, AfA-Läufe, Investitionen)."""

    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Angelegt"
        GEAENDERT = "GEAENDERT", "Geändert"
        AFA = "AFA", "AfA gebucht"
        AFA_STORNO = "AFA_STORNO", "AfA storniert"
        ABGANG = "ABGANG", "Abgang gebucht"
        ABGANG_STORNO = "ABGANG_STORNO", "Abgang storniert"
        STATUS = "STATUS", "Status geändert"

    anlage = models.ForeignKey(Anlage, null=True, blank=True, on_delete=models.PROTECT, related_name="protokoll")
    investition = models.ForeignKey(Investition, null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="protokoll")
    lauf = models.ForeignKey(AfaLauf, null=True, blank=True, on_delete=models.PROTECT, related_name="protokoll")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    aktion = models.CharField("Aktion", max_length=15, choices=Aktion.choices)
    text = models.CharField("Text", max_length=300, blank=True)
    daten = models.JSONField("Daten", default=dict, blank=True)

    class Meta:
        verbose_name = "Anlagenprotokoll"
        verbose_name_plural = "Anlagenprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.get_aktion_display()}: {self.text}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise AnlagenFehler("Protokolleinträge sind unveränderlich.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AnlagenFehler("Protokolleinträge können nicht gelöscht werden.")
