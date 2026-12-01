"""Einkauf: Bestellanforderungen, Anfragen und Bestellungen an Lieferanten.

Eigene Tabellen (nicht `belege.Beleg`): Bestellungen haben einen eigenen Lebenszyklus mit Liefermengen.
Nummern werden erst bei Freigabe über `apps.core.nummernkreise.naechste_nummer()` vergeben.
"""
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.stammdaten.models import Artikel, Geschaeftspartner, Zahlungsbedingung

ZWEI = Decimal("0.01")


class EinkaufFehler(Exception):
    """Fachlicher Fehler im Einkaufs-Workflow."""


class Bestellanforderung(models.Model):
    class Status(models.TextChoices):
        OFFEN = "OFFEN", "Offen"
        BESTELLT = "BESTELLT", "In Bestellung übernommen"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt"

    nummer = models.CharField("BANF-Nr.", max_length=40, unique=True)
    artikel = models.ForeignKey(Artikel, on_delete=models.PROTECT, verbose_name="Artikel")
    menge = models.DecimalField("Menge", max_digits=14, decimal_places=3)
    bedarfstermin = models.DateField("Bedarfstermin", null=True, blank=True)
    begruendung = models.CharField("Begründung / Verwendung", max_length=300, blank=True)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.OFFEN)
    bestellposition = models.ForeignKey("BestellPosition", null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="anforderungen", verbose_name="Bestellposition")
    angefordert_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+", verbose_name="Angefordert von")
    erstellt_am = models.DateTimeField("Erstellt am", auto_now_add=True)

    class Meta:
        verbose_name = "Bestellanforderung"
        verbose_name_plural = "Bestellanforderungen"
        ordering = ["-erstellt_am"]

    def __str__(self):
        return f"BANF {self.nummer}"


class Bestellung(models.Model):
    class Typ(models.TextChoices):
        ANFRAGE = "ANFRAGE", "Anfrage"
        BESTELLUNG = "BESTELLUNG", "Bestellung"

    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        ANGEFRAGT = "ANGEFRAGT", "Angefragt"
        BESTELLT = "BESTELLT", "Bestellt"
        TEILGELIEFERT = "TEILGELIEFERT", "Teilgeliefert"
        GELIEFERT = "GELIEFERT", "Vollständig geliefert"
        STORNIERT = "STORNIERT", "Storniert"

    OFFENE_STATI = (Status.BESTELLT, Status.TEILGELIEFERT)

    typ = models.CharField("Typ", max_length=10, choices=Typ.choices, default=Typ.BESTELLUNG)
    nummer = models.CharField("Nummer", max_length=40, blank=True, db_index=True)
    status = models.CharField("Status", max_length=15, choices=Status.choices, default=Status.ENTWURF)
    lieferant = models.ForeignKey(Geschaeftspartner, on_delete=models.PROTECT, related_name="einkaufsbestellungen",
                                  verbose_name="Lieferant", limit_choices_to={"ist_lieferant": True})
    partner_daten = models.JSONField("Lieferantenanschrift (Stand Freigabe)", default=dict, blank=True)
    datum = models.DateField("Datum", default=timezone.localdate)
    liefertermin = models.DateField("Gewünschter Liefertermin", null=True, blank=True,
                                    help_text="Standard für Positionen ohne eigenen Termin.")
    lieferort = models.ForeignKey("lager.Lagerort", null=True, blank=True, on_delete=models.PROTECT,
                                  verbose_name="Lieferung an Lager")
    zahlungsbedingung = models.ForeignKey(Zahlungsbedingung, null=True, blank=True, on_delete=models.PROTECT,
                                          verbose_name="Zahlungsbedingung")
    lieferbedingung = models.CharField("Lieferbedingung", max_length=100, blank=True, default="frei Haus")
    ihre_referenz = models.CharField("Ihr Angebot / Referenz", max_length=100, blank=True)
    kopftext = models.TextField("Kopftext", blank=True)
    fusstext = models.TextField("Fußtext", blank=True)
    anfrage = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="folgebestellungen",
                                verbose_name="Aus Anfrage")
    summe_netto = models.DecimalField("Summe netto", max_digits=14, decimal_places=2, default=0)
    summe_steuer = models.DecimalField("Steuer", max_digits=14, decimal_places=2, default=0)
    summe_brutto = models.DecimalField("Summe brutto", max_digits=14, decimal_places=2, default=0)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="Erstellt von")
    erstellt_am = models.DateTimeField("Erstellt am", auto_now_add=True)
    freigegeben_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+", verbose_name="Freigegeben von")
    freigegeben_am = models.DateTimeField("Freigegeben am", null=True, blank=True)
    storniert_am = models.DateTimeField("Storniert am", null=True, blank=True)
    storno_grund = models.CharField("Stornogrund", max_length=300, blank=True)

    class Meta:
        verbose_name = "Bestellung"
        verbose_name_plural = "Bestellungen"
        ordering = ["-datum", "-pk"]
        constraints = [models.UniqueConstraint(fields=["nummer"], condition=~Q(nummer=""),
                                               name="einkauf_bestellnummer_eindeutig")]

    def __str__(self):
        return f"{self.get_typ_display()} {self.nummer or '(Entwurf #%s)' % self.pk}"

    @property
    def ist_bearbeitbar(self):
        return self.status == self.Status.ENTWURF

    @property
    def ist_offen(self):
        return self.typ == self.Typ.BESTELLUNG and self.status in self.OFFENE_STATI

    def berechne_summen(self):
        netto, steuer = Decimal(0), Decimal(0)
        for p in self.positionen.all():
            netto += p.betrag_netto
            steuer += (p.betrag_netto * p.steuersatz / 100)
        self.summe_netto = netto.quantize(ZWEI, ROUND_HALF_UP)
        self.summe_steuer = steuer.quantize(ZWEI, ROUND_HALF_UP)
        self.summe_brutto = self.summe_netto + self.summe_steuer

    def steuer_aufstellung(self):
        werte = {}
        for p in self.positionen.all():
            basis, st = werte.get(p.steuersatz, (Decimal(0), Decimal(0)))
            werte[p.steuersatz] = (basis + p.betrag_netto, st + p.betrag_netto * p.steuersatz / 100)
        return {k: (v[0].quantize(ZWEI), v[1].quantize(ZWEI, ROUND_HALF_UP)) for k, v in sorted(werte.items())}


class BestellPosition(models.Model):
    bestellung = models.ForeignKey(Bestellung, on_delete=models.CASCADE, related_name="positionen")
    position = models.PositiveIntegerField("Pos.", default=10)
    artikel = models.ForeignKey(Artikel, on_delete=models.PROTECT, related_name="bestellpositionen",
                                verbose_name="Artikel")
    bezeichnung = models.CharField("Bezeichnung", max_length=200, blank=True)
    lieferanten_artikelnummer = models.CharField("Lief.-Art.-Nr.", max_length=50, blank=True)
    menge = models.DecimalField("Menge", max_digits=14, decimal_places=3)
    einheit = models.CharField("Einheit", max_length=10, blank=True)
    einzelpreis = models.DecimalField("Einzelpreis", max_digits=14, decimal_places=4, default=0)
    rabatt_prozent = models.DecimalField("Rabatt %", max_digits=5, decimal_places=2, default=0)
    steuersatz = models.DecimalField("USt %", max_digits=5, decimal_places=2, default=19)
    liefertermin = models.DateField("Liefertermin", null=True, blank=True)
    geliefert_menge = models.DecimalField("Geliefert", max_digits=14, decimal_places=3, default=0, editable=False)
    erledigt = models.BooleanField("Restmenge abgeschlossen", default=False, editable=False,
                                   help_text="Unterlieferung akzeptiert – keine weitere Lieferung erwartet.")

    class Meta:
        verbose_name = "Bestellposition"
        verbose_name_plural = "Bestellpositionen"
        ordering = ["position", "pk"]

    def __str__(self):
        return f"{self.bestellung} Pos. {self.position}"

    @property
    def betrag_netto(self):
        return (self.menge * self.einzelpreis * (1 - self.rabatt_prozent / 100)).quantize(ZWEI, ROUND_HALF_UP)

    @property
    def nettopreis(self):
        """Einzelpreis nach Rabatt (für den Wareneingang/Preisvergleich)."""
        return (self.einzelpreis * (1 - self.rabatt_prozent / 100)).quantize(Decimal("0.0001"), ROUND_HALF_UP)

    @property
    def offen_menge(self):
        if self.erledigt:
            return Decimal(0)
        return max(self.menge - self.geliefert_menge, Decimal(0))

    @property
    def termin(self):
        return self.liefertermin or self.bestellung.liefertermin

    @property
    def ueberfaellig(self):
        return bool(self.offen_menge and self.termin and self.termin < timezone.localdate())


# ---------------------------------------------------------------- Lieferanten-Artikelstamm (Feature 6)

VIER = Decimal("0.0001")


class Lieferantenartikel(models.Model):
    """Konditionen eines Artikels bei einem Lieferanten (Lieferantenkatalog).

    Mengen, Mindestmenge, Verpackungseinheit und Staffelgrenzen gelten in der **Bestelleinheit** des Lieferanten;
    ``umrechnungsfaktor`` = Lagereinheiten (Artikeleinheit) je Bestelleinheit. Preise gelten je ``preiseinheit``
    Bestelleinheiten. Bestellpositionen werden weiterhin in der Lagereinheit geführt; der Preis wird umgerechnet.
    Mehrere Einträge je Lieferant/Artikel sind für unterschiedliche Gültigkeitszeiträume möglich.
    """

    lieferant = models.ForeignKey(Geschaeftspartner, on_delete=models.CASCADE, related_name="lieferantenartikel",
                                  verbose_name="Lieferant", limit_choices_to={"ist_lieferant": True})
    artikel = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name="lieferantenartikel",
                                verbose_name="Artikel")
    lieferanten_artikelnummer = models.CharField("Lief.-Art.-Nr.", max_length=50, blank=True, db_index=True)
    lieferanten_bezeichnung = models.CharField("Lieferanten-Bezeichnung", max_length=200, blank=True)
    einkaufspreis = models.DecimalField("Einkaufspreis", max_digits=14, decimal_places=4, default=0)
    waehrung = models.CharField("Währung", max_length=3, default="EUR")
    preiseinheit = models.DecimalField("Preiseinheit", max_digits=10, decimal_places=3, default=1)
    bestelleinheit = models.CharField("Bestelleinheit", max_length=10, blank=True)
    umrechnungsfaktor = models.DecimalField("Umrechnungsfaktor", max_digits=12, decimal_places=6, default=1)
    mindestmenge = models.DecimalField("Mindestbestellmenge", max_digits=14, decimal_places=3, default=0)
    verpackungseinheit = models.DecimalField("Verpackungseinheit / Bestellintervall", max_digits=14,
                                             decimal_places=3, default=0)
    lieferzeit_tage = models.PositiveIntegerField("Lieferzeit (Tage)", default=0)
    gueltig_ab = models.DateField("Gültig ab", null=True, blank=True)
    gueltig_bis = models.DateField("Gültig bis", null=True, blank=True)
    hauptlieferant = models.BooleanField("Hauptlieferant", default=False)
    aktiv = models.BooleanField("Aktiv", default=True)
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Lieferantenartikel"
        verbose_name_plural = "Lieferantenartikel"
        ordering = ["lieferant__name", "artikel__artikelnummer", "gueltig_ab", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["lieferant", "artikel", "gueltig_ab"], nulls_distinct=False,
                                    name="einkauf_lieferantenartikel_eindeutig"),
            models.CheckConstraint(condition=Q(umrechnungsfaktor__gt=0) & Q(preiseinheit__gt=0),
                                   name="einkauf_lieferantenartikel_faktoren_positiv"),
            models.CheckConstraint(condition=Q(gueltig_bis__isnull=True) | Q(gueltig_ab__isnull=True)
                                   | Q(gueltig_bis__gte=models.F("gueltig_ab")),
                                   name="einkauf_lieferantenartikel_zeitraum"),
        ]
        indexes = [models.Index(fields=["artikel", "hauptlieferant"], name="einkauf_la_artikel_haupt")]

    def __str__(self):
        nr = f" ({self.lieferanten_artikelnummer})" if self.lieferanten_artikelnummer else ""
        return f"{self.artikel.artikelnummer} bei {self.lieferant.name}{nr}"

    def gueltig_am(self, datum=None):
        datum = datum or timezone.localdate()
        return (self.aktiv and (self.gueltig_ab is None or self.gueltig_ab <= datum)
                and (self.gueltig_bis is None or self.gueltig_bis >= datum))

    @property
    def gueltigkeit_text(self):
        heute = timezone.localdate()
        if not self.aktiv:
            return "inaktiv"
        if self.gueltig_ab and self.gueltig_ab > heute:
            return "künftig"
        if self.gueltig_bis and self.gueltig_bis < heute:
            return "abgelaufen"
        return "gültig"

    @property
    def einheit_text(self):
        return self.bestelleinheit or self.artikel.einheit.code

    def staffelpreis_bestelleinheit(self, menge_bestelleinheit):
        """Preis je Preiseinheit für die Menge (in Bestelleinheit): höchste Staffel mit ab_menge ≤ Menge."""
        preis = self.einkaufspreis
        staffeln = sorted(self.staffeln.all(), key=lambda s: s.ab_menge)
        for s in staffeln:
            if s.ab_menge <= menge_bestelleinheit:
                preis = s.preis
        return preis

    def in_bestelleinheit(self, menge_lager):
        return Decimal(menge_lager) / self.umrechnungsfaktor

    def in_lagereinheit(self, menge_bestell):
        return (Decimal(menge_bestell) * self.umrechnungsfaktor).quantize(Decimal("0.001"), ROUND_HALF_UP)

    def preis_je_lagereinheit(self, menge_lager):
        """Netto-Einzelpreis je Lagereinheit (für die Bestellposition) zur Menge in Lagereinheit."""
        p = self.staffelpreis_bestelleinheit(self.in_bestelleinheit(menge_lager or 0))
        return (p / self.preiseinheit / self.umrechnungsfaktor).quantize(VIER, ROUND_HALF_UP)


class Lieferantenpreisstaffel(models.Model):
    lieferantenartikel = models.ForeignKey(Lieferantenartikel, on_delete=models.CASCADE, related_name="staffeln")
    ab_menge = models.DecimalField("Ab Menge", max_digits=14, decimal_places=3,
                                   help_text="In Bestelleinheit des Lieferanten.")
    preis = models.DecimalField("Preis", max_digits=14, decimal_places=4, help_text="Je Preiseinheit.")

    class Meta:
        verbose_name = "Preisstaffel"
        verbose_name_plural = "Preisstaffeln"
        ordering = ["ab_menge"]
        constraints = [models.UniqueConstraint(fields=["lieferantenartikel", "ab_menge"],
                                               name="einkauf_preisstaffel_eindeutig"),
                       models.CheckConstraint(condition=Q(ab_menge__gt=0) & Q(preis__gte=0),
                                              name="einkauf_preisstaffel_werte")]

    def __str__(self):
        return f"ab {self.ab_menge}: {self.preis}"


# ---------------------------------------------------------------- Forecasting & Bestellvorschläge (Feature 12)

class Prognoseeinstellung(models.Model):
    """Prognoseverfahren je Artikel. Ohne Eintrag gilt die Automatik (Verfahren mit der besten Prognosegüte)."""

    class Methode(models.TextChoices):
        AUTO = "AUTO", "Automatisch (beste Prognosegüte)"
        GD = "GD", "Gleitender Durchschnitt"
        ES = "ES", "Exponentielle Glättung"
        SAISON = "SAISON", "Exponentielle Glättung mit Saisonfaktor"

    artikel = models.OneToOneField(Artikel, on_delete=models.CASCADE, related_name="prognoseeinstellung",
                                   verbose_name="Artikel")
    methode = models.CharField("Verfahren", max_length=6, choices=Methode.choices, default=Methode.AUTO)
    perioden = models.PositiveSmallIntegerField(
        "Perioden (gleitender Durchschnitt)", default=3,
        validators=[MinValueValidator(1), MaxValueValidator(24)],
        help_text="Anzahl der Monate, über die der gleitende Durchschnitt gebildet wird (1–24).")
    alpha = models.DecimalField(
        "Glättungsfaktor α", max_digits=4, decimal_places=3, default=Decimal("0.300"),
        validators=[MinValueValidator(Decimal("0.01")), MaxValueValidator(Decimal("1"))],
        help_text="Gewicht des jüngsten Monats bei der exponentiellen Glättung (0,01–1). Hoch = reagiert schnell.")
    aktiv = models.BooleanField("In der Disposition berücksichtigen", default=True,
                                help_text="Aus: Für den Artikel werden weder Prognose noch Bestellvorschläge erzeugt.")
    geaendert_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="Geändert von")
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Prognoseeinstellung"
        verbose_name_plural = "Prognoseeinstellungen"

    def __str__(self):
        return f"{self.artikel.artikelnummer}: {self.get_methode_display()}"


class Prognoselauf(models.Model):
    class Quelle(models.TextChoices):
        OBERFLAECHE = "OBERFLAECHE", "Oberfläche"
        JOB = "JOB", "Hintergrundauftrag"
        BEFEHL = "BEFEHL", "Kommando erp_forecast"
        API = "API", "REST-API"

    gestartet_am = models.DateTimeField("Gestartet am", auto_now_add=True)
    beendet_am = models.DateTimeField("Beendet am", null=True, blank=True)
    gestartet_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="Gestartet von")
    quelle = models.CharField("Quelle", max_length=12, choices=Quelle.choices, default=Quelle.OBERFLAECHE)
    artikel_anzahl = models.PositiveIntegerField("Artikel", default=0)
    vorschlaege_anzahl = models.PositiveIntegerField("Bestellvorschläge", default=0)
    dauer_sekunden = models.DecimalField("Dauer (s)", max_digits=10, decimal_places=2, default=0)
    meldung = models.CharField("Meldung", max_length=300, blank=True)

    class Meta:
        verbose_name = "Prognoselauf"
        verbose_name_plural = "Prognoseläufe"
        ordering = ["-gestartet_am", "-pk"]

    def __str__(self):
        return f"Prognoselauf {timezone.localtime(self.gestartet_am):%d.%m.%Y %H:%M}"


class Prognose(models.Model):
    """Aktueller Prognosestand je Artikel (wird bei jedem Lauf überschrieben)."""

    artikel = models.OneToOneField(Artikel, on_delete=models.CASCADE, related_name="prognose", verbose_name="Artikel")
    lauf = models.ForeignKey(Prognoselauf, null=True, blank=True, on_delete=models.SET_NULL, related_name="prognosen",
                             verbose_name="Lauf")
    methode = models.CharField("Verwendetes Verfahren", max_length=6, choices=Prognoseeinstellung.Methode.choices)
    mape = models.DecimalField("Prognosegüte MAPE %", max_digits=8, decimal_places=1, null=True, blank=True,
                               help_text="Mittlerer absoluter prozentualer Fehler der Ex-post-Prognosen (kleiner = besser).")
    vergleich = models.JSONField("MAPE je Verfahren", default=dict, blank=True)
    historie = models.JSONField("Verbrauch je Monat", default=list, blank=True)
    werte = models.JSONField("Prognose je Monat", default=list, blank=True)
    monatsbedarf = models.DecimalField("Bedarf nächster Monat", max_digits=14, decimal_places=3, default=0)
    tagesbedarf = models.DecimalField("Tagesbedarf", max_digits=14, decimal_places=4, default=0)
    berechnet_am = models.DateTimeField("Berechnet am", default=timezone.now)

    class Meta:
        verbose_name = "Prognose"
        verbose_name_plural = "Prognosen"
        ordering = ["artikel__artikelnummer"]

    def __str__(self):
        return f"Prognose {self.artikel.artikelnummer}"


class Bestellvorschlag(models.Model):
    """Ergebnis der Disposition: Vorschlag, einen Artikel bei einem Lieferanten zu bestellen."""

    class Status(models.TextChoices):
        OFFEN = "OFFEN", "Offen"
        GEAENDERT = "GEAENDERT", "Geändert"
        UEBERNOMMEN = "UEBERNOMMEN", "Übernommen"
        VERWORFEN = "VERWORFEN", "Verworfen"

    BEARBEITBAR = (Status.OFFEN, Status.GEAENDERT)

    lauf = models.ForeignKey(Prognoselauf, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="vorschlaege", verbose_name="Lauf")
    artikel = models.ForeignKey(Artikel, on_delete=models.PROTECT, related_name="dispo_vorschlaege",
                                verbose_name="Artikel")
    lieferant = models.ForeignKey(Geschaeftspartner, null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="+", verbose_name="Lieferant", limit_choices_to={"ist_lieferant": True})
    menge = models.DecimalField("Menge", max_digits=14, decimal_places=3)
    menge_berechnet = models.DecimalField("Berechnete Menge", max_digits=14, decimal_places=3)
    einzelpreis = models.DecimalField("Einzelpreis", max_digits=14, decimal_places=4, null=True, blank=True)
    bedarfstermin = models.DateField("Bedarfstermin", null=True, blank=True)
    liefertermin = models.DateField("Liefertermin", null=True, blank=True)
    kritisch = models.BooleanField("Kritisch", default=False,
                                   help_text="Verfügbarer Bestand liegt bereits unter dem Sicherheitsbestand.")
    begruendung = models.TextField("Begründung", blank=True)
    details = models.JSONField("Rechenwerte", default=dict, blank=True)
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.OFFEN, db_index=True)
    erstellt_am = models.DateTimeField("Erstellt am", auto_now_add=True)
    bearbeitet_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="+", verbose_name="Bearbeitet von")
    bearbeitet_am = models.DateTimeField("Bearbeitet am", null=True, blank=True)
    verwerfgrund = models.CharField("Grund für Verwerfen", max_length=300, blank=True)
    bestellposition = models.ForeignKey(BestellPosition, null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+", verbose_name="Bestellposition")

    class Meta:
        verbose_name = "Bestellvorschlag"
        verbose_name_plural = "Bestellvorschläge"
        ordering = ["-kritisch", "bedarfstermin", "artikel__artikelnummer", "pk"]
        constraints = [models.CheckConstraint(condition=Q(menge__gt=0), name="einkauf_vorschlag_menge_positiv")]
        indexes = [models.Index(fields=["status", "lieferant"], name="einkauf_vorschlag_status_lief")]

    def __str__(self):
        return f"Bestellvorschlag {self.artikel.artikelnummer} ({self.menge})"

    @property
    def ist_bearbeitbar(self):
        return self.status in self.BEARBEITBAR

    @property
    def betrag(self):
        if self.einzelpreis is None:
            return None
        return (self.menge * self.einzelpreis).quantize(ZWEI, ROUND_HALF_UP)


class BestellvorschlagProtokoll(models.Model):
    """Unveränderliches Audit-Protokoll der Benutzeraktionen an Bestellvorschlägen."""

    class Aktion(models.TextChoices):
        GEAENDERT = "GEAENDERT", "Geändert"
        VERWORFEN = "VERWORFEN", "Verworfen"
        UEBERNOMMEN = "UEBERNOMMEN", "In Bestellentwurf übernommen"

    vorschlag = models.ForeignKey(Bestellvorschlag, on_delete=models.PROTECT, related_name="protokoll",
                                  verbose_name="Bestellvorschlag")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+", verbose_name="Benutzer")
    aktion = models.CharField("Aktion", max_length=12, choices=Aktion.choices)
    vorher = models.JSONField("Vorher", default=dict, blank=True)
    nachher = models.JSONField("Nachher", default=dict, blank=True)
    text = models.CharField("Text", max_length=300, blank=True)

    class Meta:
        verbose_name = "Protokoll Bestellvorschlag"
        verbose_name_plural = "Protokoll Bestellvorschläge"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.get_aktion_display()} – {self.vorschlag}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise EinkaufFehler("Protokolleinträge sind unveränderlich.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise EinkaufFehler("Protokolleinträge können nicht gelöscht werden.")
