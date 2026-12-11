"""Kalkulation (P5 Feature D1): Betriebsabrechnungsbogen (BAB), Zuschlags- und Stundensätze, Vor- und
Angebotskalkulation.

* ``Kostenstelle`` – Vorkostenstellen (werden umgelegt) und Hauptkostenstellen der vier Zuschlagsbereiche Material,
  Fertigung, Verwaltung und Vertrieb. Die Nummer entspricht den Kostenstellen-Feldern in Arbeitsplatz, Anlage, Projekt.
* ``Kostenart`` – Kontenbereich der Fibu (z. B. 4100–4199). Einzelkosten (Fertigungsmaterial, Fertigungslohn) bilden
  die Zuschlagsbasis, Gemeinkosten werden über den ``Verteilungsschluessel`` auf Kostenstellen verteilt.
* ``Leistungsbeziehung`` – Leistungsmengen einer Vorkostenstelle an andere Kostenstellen (Basis der Umlage nach
  Stufenleiter- oder Gleichungsverfahren).
* ``BABPeriode`` – Monats-BAB. Das Ergebnis wird als kanonisches JSON samt Eingangsdaten gespeichert; abgeschlossene
  Perioden sind per PostgreSQL-Trigger mit SHA-256-Prüfsumme gesperrt (GoBD).
* ``BABKostenzeile`` – zusätzlich erfasste Kosten der Periode (z. B. kalkulatorische Abschreibungen/Zinsen).
* ``Zuschlagssatz`` / ``Stundensatz`` – Sätze mit Gültigkeitszeitraum; keine Rückwirkung, weil festgeschriebene
  Kalkulationen die verwendeten Sätze als Momentaufnahme enthalten.
* ``Kalkulation`` – Vorkalkulation (Artikel oder Fertigungsauftrag) bzw. Angebotskalkulation mit Gewinnaufschlag,
  Kundenskonto und -rabatt. Festgeschriebene Kalkulationen sind unveränderbar (Trigger, Prüfsumme).
"""
import hashlib
import json
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class KalkulationFehler(Exception):
    """Fachfehler (Status, Plausibilität, Zeitraum) mit deutscher Meldung."""


def json_kanonisch(daten):
    """Stabile JSON-Darstellung (sortierte Schlüssel, Decimal als Zeichenkette) – Grundlage der Prüfsumme."""
    return json.dumps(daten, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      default=lambda o: str(o) if isinstance(o, Decimal) else o.isoformat())


def sha256(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


class Bereich(models.TextChoices):
    VORKOSTENSTELLE = "VORKOSTENSTELLE", "Vorkostenstelle (wird umgelegt)"
    MATERIAL = "MATERIAL", "Material"
    FERTIGUNG = "FERTIGUNG", "Fertigung"
    VERWALTUNG = "VERWALTUNG", "Verwaltung"
    VERTRIEB = "VERTRIEB", "Vertrieb"


HAUPTBEREICHE = [Bereich.MATERIAL, Bereich.FERTIGUNG, Bereich.VERWALTUNG, Bereich.VERTRIEB]


class Kostenstelle(models.Model):
    nummer = models.CharField("Nummer", max_length=20, unique=True,
                              help_text="Wie in Arbeitsplatz, Anlage oder Projekt erfasst, z. B. 1000.")
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    bereich = models.CharField("Bereich", max_length=20, choices=Bereich.choices)
    reihenfolge = models.PositiveIntegerField("Reihenfolge (Stufenleiter)", default=10,
                                              help_text="Vorkostenstellen werden in dieser Reihenfolge umgelegt.")
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Kostenstelle"
        verbose_name_plural = "Kostenstellen"
        ordering = ["reihenfolge", "nummer"]

    def __str__(self):
        return f"{self.nummer} {self.bezeichnung}"

    @property
    def ist_vorkostenstelle(self):
        return self.bereich == Bereich.VORKOSTENSTELLE


class Kostenart(models.Model):
    class Art(models.TextChoices):
        MATERIAL_EK = "MATERIAL_EK", "Einzelkosten Fertigungsmaterial (Basis MGK)"
        LOHN_EK = "LOHN_EK", "Einzelkosten Fertigungslohn (Basis FGK)"
        GEMEINKOSTEN = "GEMEINKOSTEN", "Gemeinkosten (BAB)"

    nummer = models.CharField("Nummer", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    art = models.CharField("Art", max_length=20, choices=Art.choices, default=Art.GEMEINKOSTEN)
    konto_von = models.CharField("Konto von", max_length=10, blank=True,
                                 help_text="Fibu-Kontenbereich (gleiche Stellenzahl wie die Konten); leer = nur "
                                           "manuell erfasste Kosten.")
    konto_bis = models.CharField("Konto bis", max_length=10, blank=True)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Kostenart"
        verbose_name_plural = "Kostenarten"
        ordering = ["nummer"]
        constraints = [models.CheckConstraint(condition=Q(konto_von="", konto_bis="") | (~Q(konto_von="")
                                                                                       & ~Q(konto_bis="")),
                                              name="kalkulation_kostenart_bereich_vollstaendig")]

    def __str__(self):
        return f"{self.nummer} {self.bezeichnung}"

    def clean(self):
        from django.core.exceptions import ValidationError
        if bool(self.konto_von) != bool(self.konto_bis):
            raise ValidationError("Kontenbereich vollständig (von und bis) oder gar nicht angeben.")
        if self.konto_von and (len(self.konto_von) != len(self.konto_bis) or self.konto_von > self.konto_bis):
            raise ValidationError("„Konto von“ muss kleiner/gleich „Konto bis“ sein (gleiche Stellenzahl).")


class Verteilungsschluessel(models.Model):
    """Anteil einer Gemeinkostenart je Kostenstelle (Gewichte, werden auf 100 % normiert)."""
    kostenart = models.ForeignKey(Kostenart, on_delete=models.CASCADE, related_name="schluessel")
    kostenstelle = models.ForeignKey(Kostenstelle, on_delete=models.PROTECT, related_name="schluessel")
    anteil = models.DecimalField("Anteil (Gewicht)", max_digits=12, decimal_places=4,
                                 validators=[MinValueValidator(Decimal("0.0001"))])

    class Meta:
        verbose_name = "Verteilungsschlüssel"
        verbose_name_plural = "Verteilungsschlüssel"
        ordering = ["kostenart__nummer", "kostenstelle__reihenfolge", "kostenstelle__nummer"]
        constraints = [models.UniqueConstraint(fields=["kostenart", "kostenstelle"],
                                               name="kalkulation_schluessel_eindeutig"),
                       models.CheckConstraint(condition=Q(anteil__gt=0), name="kalkulation_schluessel_positiv")]


class Leistungsbeziehung(models.Model):
    """Leistungsmenge (z. B. kWh, Reparaturstunden) einer Vorkostenstelle an eine andere Kostenstelle je Monat."""
    von = models.ForeignKey(Kostenstelle, on_delete=models.PROTECT, related_name="leistungen_ab",
                            verbose_name="Leistende Vorkostenstelle",
                            limit_choices_to={"bereich": Bereich.VORKOSTENSTELLE})
    an = models.ForeignKey(Kostenstelle, on_delete=models.PROTECT, related_name="leistungen_an",
                           verbose_name="Empfangende Kostenstelle")
    menge = models.DecimalField("Leistungsmenge je Monat", max_digits=14, decimal_places=3,
                                validators=[MinValueValidator(Decimal("0.001"))])
    einheit = models.CharField("Einheit", max_length=20, blank=True)

    class Meta:
        verbose_name = "Leistungsbeziehung"
        verbose_name_plural = "Leistungsbeziehungen"
        ordering = ["von__reihenfolge", "von__nummer", "an__reihenfolge", "an__nummer"]
        constraints = [models.UniqueConstraint(fields=["von", "an"], name="kalkulation_leistung_eindeutig"),
                       models.CheckConstraint(condition=~Q(von=models.F("an")), name="kalkulation_leistung_nicht_selbst"),
                       models.CheckConstraint(condition=Q(menge__gt=0), name="kalkulation_leistung_positiv")]


class BABPeriode(models.Model):
    class Verfahren(models.TextChoices):
        STUFENLEITER = "STUFENLEITER", "Stufenleiterverfahren"
        GLEICHUNG = "GLEICHUNG", "Gleichungsverfahren (simultan)"

    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Abgeschlossen"

    jahr = models.PositiveIntegerField("Jahr", validators=[MinValueValidator(2000), MaxValueValidator(2100)])
    monat = models.PositiveSmallIntegerField("Monat", validators=[MinValueValidator(1), MaxValueValidator(12)])
    verfahren = models.CharField("Umlageverfahren", max_length=20, choices=Verfahren.choices,
                                 default=Verfahren.STUFENLEITER)
    status = models.CharField("Status", max_length=20, choices=Status.choices, default=Status.ENTWURF)
    bestandsveraenderung = models.DecimalField(
        "Bestandsveränderung fertige/unfertige Erzeugnisse (€)", max_digits=14, decimal_places=2, default=0,
        help_text="Mehrung positiv, Minderung negativ: Herstellkosten des Umsatzes = HK der Erzeugung − Mehrung.")
    basis_material = models.DecimalField("Materialeinzelkosten (manuell, €)", max_digits=14, decimal_places=2,
                                         null=True, blank=True, help_text="Leer = aus Fibu-Kostenarten.")
    basis_lohn = models.DecimalField("Fertigungslöhne (manuell, €)", max_digits=14, decimal_places=2, null=True,
                                     blank=True, help_text="Leer = aus Fibu-Kostenarten.")
    ergebnis_json = models.TextField("Ergebnis (JSON)", blank=True)
    pruefsumme = models.CharField("Prüfsumme SHA-256", max_length=64, blank=True)
    berechnet_am = models.DateTimeField("Berechnet am", null=True, blank=True)
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="Erstellt von")
    abgeschlossen_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name="+", verbose_name="Abgeschlossen von")
    abgeschlossen_am = models.DateTimeField("Abgeschlossen am", null=True, blank=True)

    class Meta:
        verbose_name = "BAB-Periode"
        verbose_name_plural = "BAB-Perioden"
        ordering = ["-jahr", "-monat"]
        constraints = [models.UniqueConstraint(fields=["jahr", "monat"], name="kalkulation_bab_periode_eindeutig")]

    def __str__(self):
        return f"BAB {self.monat:02d}/{self.jahr}"

    @property
    def bezeichnung(self):
        return f"{self.monat:02d}/{self.jahr}"

    @property
    def ist_entwurf(self):
        return self.status == self.Status.ENTWURF

    @property
    def ergebnis(self):
        return json.loads(self.ergebnis_json) if self.ergebnis_json else None

    @property
    def pruefsumme_ok(self):
        if not self.pruefsumme:
            return None
        return sha256(self.ergebnis_json) == self.pruefsumme


class BABKostenzeile(models.Model):
    periode = models.ForeignKey(BABPeriode, on_delete=models.CASCADE, related_name="kostenzeilen")
    kostenart = models.ForeignKey(Kostenart, on_delete=models.PROTECT, related_name="+")
    kostenstelle = models.ForeignKey(Kostenstelle, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                     help_text="Leer = nach Verteilungsschlüssel der Kostenart (nur Gemeinkosten).")
    betrag = models.DecimalField("Betrag (€)", max_digits=14, decimal_places=2)
    text = models.CharField("Text", max_length=200, blank=True)

    class Meta:
        verbose_name = "Zusätzliche Kosten"
        verbose_name_plural = "Zusätzliche Kosten"
        ordering = ["kostenart__nummer", "pk"]


class Satzart(models.TextChoices):
    MGK = "MGK", "Materialgemeinkosten"
    FGK = "FGK", "Fertigungsgemeinkosten"
    VWGK = "VWGK", "Verwaltungsgemeinkosten"
    VTGK = "VTGK", "Vertriebsgemeinkosten"


class Zuschlagssatz(models.Model):
    art = models.CharField("Zuschlag", max_length=4, choices=Satzart.choices)
    satz = models.DecimalField("Satz (%)", max_digits=8, decimal_places=4, validators=[MinValueValidator(0)])
    gueltig_ab = models.DateField("Gültig ab")
    gueltig_bis = models.DateField("Gültig bis", null=True, blank=True, help_text="Leer = unbefristet.")
    quelle = models.ForeignKey(BABPeriode, null=True, blank=True, on_delete=models.PROTECT, related_name="saetze",
                               verbose_name="Aus BAB-Periode")
    bemerkung = models.CharField("Bemerkung", max_length=200, blank=True)
    geaendert_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+")
    geaendert_am = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Zuschlagssatz"
        verbose_name_plural = "Zuschlagssätze"
        ordering = ["art", "-gueltig_ab"]
        constraints = [models.UniqueConstraint(fields=["art", "gueltig_ab"], name="kalkulation_zuschlag_eindeutig"),
                       models.CheckConstraint(condition=Q(gueltig_bis__isnull=True)
                                              | Q(gueltig_bis__gte=models.F("gueltig_ab")),
                                              name="kalkulation_zuschlag_zeitraum")]

    def __str__(self):
        return f"{self.get_art_display()} {self.satz} % ab {self.gueltig_ab:%d.%m.%Y}"


class Stundensatz(models.Model):
    arbeitsplatz = models.ForeignKey("stammdaten.Arbeitsplatz", on_delete=models.PROTECT, related_name="stundensaetze")
    maschinensatz = models.DecimalField("Maschinen-/Platzkostensatz (€/h)", max_digits=10, decimal_places=2,
                                        validators=[MinValueValidator(0)])
    lohnsatz = models.DecimalField("Lohnsatz (€/h)", max_digits=10, decimal_places=2, null=True, blank=True,
                                   validators=[MinValueValidator(0)],
                                   help_text="Leer = Durchschnitt der Mitarbeiter der Lohngruppe (wie Fertigung).")
    gueltig_ab = models.DateField("Gültig ab")
    gueltig_bis = models.DateField("Gültig bis", null=True, blank=True)
    bemerkung = models.CharField("Bemerkung", max_length=200, blank=True)
    geaendert_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+")
    geaendert_am = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Stundensatz"
        verbose_name_plural = "Stundensätze"
        ordering = ["arbeitsplatz__code", "-gueltig_ab"]
        constraints = [models.UniqueConstraint(fields=["arbeitsplatz", "gueltig_ab"],
                                               name="kalkulation_stundensatz_eindeutig"),
                       models.CheckConstraint(condition=Q(gueltig_bis__isnull=True)
                                              | Q(gueltig_bis__gte=models.F("gueltig_ab")),
                                              name="kalkulation_stundensatz_zeitraum")]

    def __str__(self):
        return f"{self.arbeitsplatz.code}: {self.maschinensatz} €/h ab {self.gueltig_ab:%d.%m.%Y}"


class Kalkulation(models.Model):
    class Art(models.TextChoices):
        ARTIKEL = "ARTIKEL", "Vorkalkulation Artikel"
        FA = "FA", "Vorkalkulation Fertigungsauftrag"
        ANGEBOT = "ANGEBOT", "Angebotskalkulation"

    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        FESTGESCHRIEBEN = "FESTGESCHRIEBEN", "Festgeschrieben"

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    art = models.CharField("Art", max_length=10, choices=Art.choices, default=Art.ARTIKEL)
    status = models.CharField("Status", max_length=20, choices=Status.choices, default=Status.ENTWURF)
    artikel = models.ForeignKey("stammdaten.Artikel", on_delete=models.PROTECT, related_name="kalkulationen")
    fertigungsauftrag = models.ForeignKey("produktion.Fertigungsauftrag", null=True, blank=True,
                                          on_delete=models.PROTECT, related_name="kalkulationen")
    kunde = models.ForeignKey("stammdaten.Geschaeftspartner", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="kalkulationen")
    bezeichnung = models.CharField("Bezeichnung", max_length=200, blank=True)
    menge = models.DecimalField("Menge", max_digits=12, decimal_places=3, default=1,
                                validators=[MinValueValidator(Decimal("0.001"))])
    stichtag = models.DateField("Stichtag der Sätze")
    sek_fertigung = models.DecimalField("Sondereinzelkosten der Fertigung (€)", max_digits=12, decimal_places=2,
                                        default=0, validators=[MinValueValidator(0)])
    sek_vertrieb = models.DecimalField("Sondereinzelkosten des Vertriebs (€)", max_digits=12, decimal_places=2,
                                       default=0, validators=[MinValueValidator(0)])
    gewinn_prozent = models.DecimalField("Gewinnaufschlag (%)", max_digits=6, decimal_places=2, default=0,
                                         validators=[MinValueValidator(-100), MaxValueValidator(1000)])
    skonto_prozent = models.DecimalField("Kundenskonto (%)", max_digits=5, decimal_places=2, default=0,
                                         validators=[MinValueValidator(0), MaxValueValidator(50)])
    rabatt_prozent = models.DecimalField("Kundenrabatt (%)", max_digits=5, decimal_places=2, default=0,
                                         validators=[MinValueValidator(0), MaxValueValidator(90)])
    ergebnis_json = models.TextField("Ergebnis (JSON)", blank=True)
    pruefsumme = models.CharField("Prüfsumme SHA-256", max_length=64, blank=True)
    selbstkosten = models.DecimalField("Selbstkosten gesamt (€)", max_digits=14, decimal_places=2, default=0)
    angebotspreis = models.DecimalField("Listenverkaufspreis netto gesamt (€)", max_digits=14, decimal_places=2,
                                        default=0)
    bemerkung = models.TextField("Bemerkung", blank=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    erstellt_am = models.DateTimeField(auto_now_add=True)
    festgeschrieben_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                            on_delete=models.SET_NULL, related_name="+")
    festgeschrieben_am = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Kalkulation"
        verbose_name_plural = "Kalkulationen"
        ordering = ["-pk"]
        indexes = [models.Index(fields=["status", "art"], name="kalkulation_status_art_idx")]

    def __str__(self):
        return f"{self.nummer} {self.artikel.artikelnummer}"

    @property
    def ist_entwurf(self):
        return self.status == self.Status.ENTWURF

    @property
    def ergebnis(self):
        return json.loads(self.ergebnis_json) if self.ergebnis_json else None

    @property
    def pruefsumme_ok(self):
        if not self.pruefsumme:
            return None
        return sha256(self.ergebnis_json) == self.pruefsumme
