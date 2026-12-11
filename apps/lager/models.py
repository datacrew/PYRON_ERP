"""Lager: Lagerorte/-plätze, Chargen, Bestände, unveränderliches Bewegungsjournal, Inventur.

Bestände werden ausschließlich über `apps.lager.services.buchen()` verändert. Jede Veränderung erzeugt
eine Lagerbewegung; diese ist im Code und per PostgreSQL-Trigger gegen Änderung/Löschung geschützt.
Bewertung: gleitender Durchschnittspreis je Artikel (über alle Lagerorte, inkl. Sperrbestand).
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.stammdaten.models import Artikel, Geschaeftspartner


class LagerFehler(Exception):
    """Fachlicher Fehler bei einer Lagerbuchung (z. B. Bestand nicht ausreichend, Charge fehlt)."""


class Bestandsart(models.TextChoices):
    FREI = "FREI", "Frei verfügbar"
    GESPERRT = "GESPERRT", "Sperrbestand (QS)"


class Lagerort(models.Model):
    code = models.CharField("Kürzel", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    beschreibung = models.TextField("Beschreibung", blank=True)
    ist_wareneingang = models.BooleanField("Standard für Wareneingang", default=False)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Lagerort"
        verbose_name_plural = "Lagerorte"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.bezeichnung}"


class Lagerplatz(models.Model):
    lagerort = models.ForeignKey(Lagerort, on_delete=models.CASCADE, related_name="plaetze", verbose_name="Lagerort")
    code = models.CharField("Platz", max_length=30)
    bezeichnung = models.CharField("Bezeichnung", max_length=100, blank=True)
    zone = models.CharField("Zone", max_length=20, blank=True, db_index=True,
                            help_text="Zählzone für die Inventur (z. B. Regalgang „A“). Leer = ohne Zone.")
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Lagerplatz"
        verbose_name_plural = "Lagerplätze"
        ordering = ["lagerort__code", "code"]
        constraints = [models.UniqueConstraint(fields=["lagerort", "code"], name="lager_platz_eindeutig")]

    def __str__(self):
        return f"{self.lagerort.code}/{self.code}"


class Charge(models.Model):
    """Charge bzw. Seriennummer (Feature 7: Seriennummer = Charge mit `art=SERIENNUMMER`, Bestand höchstens 1).

    `gesperrt` ist der aktuelle Qualitätsstatus; jede Sperre/Freigabe wird unveränderlich im ChargenProtokoll
    festgehalten. Gesperrte Chargen können nicht aus dem freien Bestand entnommen werden."""

    class Art(models.TextChoices):
        CHARGE = "CHARGE", "Charge"
        SERIENNUMMER = "SERIENNUMMER", "Seriennummer"

    artikel = models.ForeignKey(Artikel, on_delete=models.PROTECT, related_name="chargen", verbose_name="Artikel")
    chargennummer = models.CharField("Chargennummer", max_length=50)
    art = models.CharField("Art", max_length=12, choices=Art.choices, default=Art.CHARGE)
    gesperrt = models.BooleanField("Gesperrt (Qualität)", default=False, editable=False)
    sperrgrund = models.CharField("Sperrgrund", max_length=300, blank=True, editable=False)
    gesperrt_am = models.DateTimeField("Gesperrt am", null=True, blank=True, editable=False)
    gesperrt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="Gesperrt von", editable=False)
    lieferant = models.ForeignKey(Geschaeftspartner, null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="chargen", verbose_name="Lieferant",
                                  limit_choices_to={"ist_lieferant": True})
    lieferantencharge = models.CharField("Lieferantencharge", max_length=50, blank=True)
    herstelldatum = models.DateField("Herstelldatum", null=True, blank=True)
    mhd = models.DateField("Mindesthaltbarkeit", null=True, blank=True)
    bemerkung = models.CharField("Bemerkung", max_length=200, blank=True)
    erstellt_am = models.DateTimeField("Angelegt am", auto_now_add=True)

    class Meta:
        verbose_name = "Charge"
        verbose_name_plural = "Chargen"
        ordering = ["artikel__artikelnummer", "chargennummer"]
        constraints = [models.UniqueConstraint(fields=["artikel", "chargennummer"], name="lager_charge_eindeutig")]

    def __str__(self):
        return f"{self.chargennummer} ({self.artikel.artikelnummer})"

    @property
    def abgelaufen(self):
        return bool(self.mhd and self.mhd < timezone.localdate())

    @property
    def resttage(self):
        return (self.mhd - timezone.localdate()).days if self.mhd else None

    @property
    def status_text(self):
        if self.gesperrt:
            return "gesperrt"
        return "abgelaufen" if self.abgelaufen else "frei"


class ChargenProtokoll(models.Model):
    """Unveränderliches Protokoll der Chargensperren und -freigaben (GoBD)."""

    class Aktion(models.TextChoices):
        GESPERRT = "GESPERRT", "Gesperrt"
        ENTSPERRT = "ENTSPERRT", "Entsperrt"

    charge = models.ForeignKey(Charge, on_delete=models.PROTECT, related_name="protokoll", verbose_name="Charge")
    aktion = models.CharField("Aktion", max_length=10, choices=Aktion.choices)
    grund = models.CharField("Grund", max_length=300)
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="+", verbose_name="Benutzer")

    class Meta:
        verbose_name = "Chargenprotokoll"
        verbose_name_plural = "Chargenprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.charge.chargennummer}: {self.get_aktion_display()}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise LagerFehler("Protokolleinträge sind unveränderlich.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise LagerFehler("Protokolleinträge dürfen nicht gelöscht werden.")


class ArtikelLager(models.Model):
    """Dispositions- und Bewertungsdaten eines Artikels (1:1 zum Artikelstamm)."""

    artikel = models.OneToOneField(Artikel, on_delete=models.PROTECT, related_name="lagerdaten",
                                   verbose_name="Artikel")
    mindestbestand = models.DecimalField("Mindestbestand", max_digits=14, decimal_places=3, default=0,
                                         help_text="Sicherheitsbestand – Unterschreitung ist kritisch.")
    meldebestand = models.DecimalField("Meldebestand", max_digits=14, decimal_places=3, default=0,
                                       help_text="Bei Unterschreitung (inkl. offener Bestellungen) Bestellvorschlag.")
    bestellmenge = models.DecimalField("Standard-Bestellmenge", max_digits=14, decimal_places=3, default=0)
    wiederbeschaffungszeit_tage = models.PositiveIntegerField("Wiederbeschaffungszeit (Tage)", default=0)
    bevorzugter_lieferant = models.ForeignKey(Geschaeftspartner, null=True, blank=True, on_delete=models.SET_NULL,
                                              verbose_name="Bevorzugter Lieferant",
                                              limit_choices_to={"ist_lieferant": True})
    standard_lagerort = models.ForeignKey(Lagerort, null=True, blank=True, on_delete=models.SET_NULL,
                                          verbose_name="Standard-Lagerort")
    qs_pflicht = models.BooleanField("Wareneingangsprüfung erforderlich", default=False,
                                     help_text="Wareneingänge werden zunächst in den Sperrbestand gebucht.")
    durchschnittspreis = models.DecimalField("Gleitender Durchschnittspreis", max_digits=14, decimal_places=4,
                                             default=0, editable=False)
    bestand_gesamt = models.DecimalField("Gesamtbestand", max_digits=14, decimal_places=3, default=0,
                                         editable=False)

    class Meta:
        verbose_name = "Dispositionsdaten"
        verbose_name_plural = "Dispositionsdaten"
        ordering = ["artikel__artikelnummer"]

    def __str__(self):
        return f"Disposition {self.artikel.artikelnummer}"

    @property
    def bestandswert(self):
        return (self.bestand_gesamt * self.durchschnittspreis).quantize(Decimal("0.01"))


class Bestand(models.Model):
    artikel = models.ForeignKey(Artikel, on_delete=models.PROTECT, related_name="bestaende", verbose_name="Artikel")
    lagerort = models.ForeignKey(Lagerort, on_delete=models.PROTECT, related_name="bestaende",
                                 verbose_name="Lagerort")
    lagerplatz = models.ForeignKey(Lagerplatz, null=True, blank=True, on_delete=models.PROTECT,
                                   verbose_name="Lagerplatz")
    charge = models.ForeignKey(Charge, null=True, blank=True, on_delete=models.PROTECT, related_name="bestaende",
                               verbose_name="Charge")
    bestandsart = models.CharField("Bestandsart", max_length=10, choices=Bestandsart.choices,
                                   default=Bestandsart.FREI)
    menge = models.DecimalField("Menge", max_digits=14, decimal_places=3, default=0)
    aktualisiert = models.DateTimeField("Zuletzt bewegt", auto_now=True)

    class Meta:
        verbose_name = "Bestand"
        verbose_name_plural = "Bestände"
        ordering = ["artikel__artikelnummer", "lagerort__code"]
        constraints = [
            models.UniqueConstraint(fields=["artikel", "lagerort", "lagerplatz", "charge", "bestandsart"],
                                    name="lager_bestand_eindeutig", nulls_distinct=False),
            models.CheckConstraint(condition=Q(menge__gte=0), name="lager_bestand_nicht_negativ"),
        ]

    def __str__(self):
        return f"{self.artikel.artikelnummer} @ {self.lagerplatz or self.lagerort.code}: {self.menge}"


class Lagerbewegung(models.Model):
    """Unveränderliches Bewegungsjournal. Korrekturen nur über Gegenbuchungen."""

    class Art(models.TextChoices):
        ZUGANG = "ZUGANG", "Zugang"
        ABGANG = "ABGANG", "Abgang"
        UMBUCHUNG = "UMBUCHUNG", "Umbuchung"
        INVENTUR = "INVENTUR", "Inventurkorrektur"

    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True, db_index=True)
    buchungsdatum = models.DateField("Buchungsdatum", default=timezone.localdate)
    art = models.CharField("Bewegungsart", max_length=10, choices=Art.choices)
    artikel = models.ForeignKey(Artikel, on_delete=models.PROTECT, related_name="lagerbewegungen",
                                verbose_name="Artikel")
    charge = models.ForeignKey(Charge, null=True, blank=True, on_delete=models.PROTECT, verbose_name="Charge")
    menge = models.DecimalField("Menge", max_digits=14, decimal_places=3)
    von_lagerort = models.ForeignKey(Lagerort, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                     verbose_name="Von Lagerort")
    von_lagerplatz = models.ForeignKey(Lagerplatz, null=True, blank=True, on_delete=models.PROTECT,
                                       related_name="+", verbose_name="Von Platz")
    von_bestandsart = models.CharField("Von Bestandsart", max_length=10, choices=Bestandsart.choices, blank=True)
    nach_lagerort = models.ForeignKey(Lagerort, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                      verbose_name="Nach Lagerort")
    nach_lagerplatz = models.ForeignKey(Lagerplatz, null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="+", verbose_name="Nach Platz")
    nach_bestandsart = models.CharField("Nach Bestandsart", max_length=10, choices=Bestandsart.choices,
                                        blank=True)
    bewertungspreis = models.DecimalField("Bewertungspreis je Einheit", max_digits=14, decimal_places=4)
    wert = models.DecimalField("Wertänderung", max_digits=14, decimal_places=2)
    durchschnittspreis_neu = models.DecimalField("Ø-Preis danach", max_digits=14, decimal_places=4)
    bestand_neu = models.DecimalField("Gesamtbestand danach", max_digits=14, decimal_places=3)
    quelle = models.CharField("Quelle", max_length=30, default="manuell")
    quelle_id = models.PositiveBigIntegerField("Quell-ID", null=True, blank=True)
    beleg_nummer = models.CharField("Belegnummer", max_length=40, blank=True)
    grund = models.CharField("Grund / Bemerkung", max_length=300, blank=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="+", verbose_name="Benutzer")

    class Meta:
        verbose_name = "Lagerbewegung"
        verbose_name_plural = "Lagerbewegungen"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"#{self.pk} {self.get_art_display()} {self.artikel.artikelnummer} {self.menge}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise LagerFehler("Lagerbewegungen sind unveränderlich – bitte eine Gegenbuchung erfassen.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise LagerFehler("Lagerbewegungen dürfen nicht gelöscht werden.")

    @property
    def von_text(self):
        return _ort_text(self.von_lagerort, self.von_lagerplatz, self.von_bestandsart)

    @property
    def nach_text(self):
        return _ort_text(self.nach_lagerort, self.nach_lagerplatz, self.nach_bestandsart)


def _ort_text(ort, platz, art):
    if not ort:
        return ""
    text = str(platz) if platz else ort.code
    return f"{text} (gesperrt)" if art == Bestandsart.GESPERRT else text


class Inventur(models.Model):
    """Inventur (Feature B2): Stichtags- oder permanente Inventur eines Lagerorts, optional auf eine Zone bzw.
    einen Artikelnummernbereich beschränkt. Ablauf: In Zählung → Zur Freigabe → Gebucht (oder Storniert).

    Zählen (Recht lager „aendern“) und Freigeben/Buchen (Recht lager „freigeben“) sind getrennt. Alle Zählungen,
    Zweitzählungsauslöser und Freigaben stehen im unveränderlichen `InventurProtokoll`; Differenzen werden als
    Inventurkorrektur ins unveränderliche Lagerjournal gebucht (Korrekturen nur per Gegenbuchung).
    """

    class Status(models.TextChoices):
        OFFEN = "OFFEN", "In Zählung"
        FREIGABE = "FREIGABE", "Zur Freigabe"
        GEBUCHT = "GEBUCHT", "Freigegeben und gebucht"
        STORNIERT = "STORNIERT", "Storniert"

    class Art(models.TextChoices):
        STICHTAG = "STICHTAG", "Stichtagsinventur"
        PERMANENT = "PERMANENT", "Permanente Inventur"

    class Verfahren(models.TextChoices):
        FORTSCHREIBUNG = "FORTSCHREIBUNG", "Fortschreibung (Bewegungen während der Zählung verrechnen)"
        SPERRE = "SPERRE", "Buchungssperre während der Zählung"

    nummer = models.CharField("Inventurnummer", max_length=40, unique=True)
    art = models.CharField("Inventurart", max_length=10, choices=Art.choices, default=Art.STICHTAG)
    lagerort = models.ForeignKey(Lagerort, on_delete=models.PROTECT, verbose_name="Lagerort")
    zone = models.CharField("Zone", max_length=20, blank=True,
                            help_text="Nur Lagerplätze dieser Zone zählen. Leer = ganzer Lagerort.")
    artikel_praefix = models.CharField("Artikelnummer beginnt mit", max_length=40, blank=True,
                                       help_text="Optionaler Artikelbereich (z. B. für die permanente Inventur).")
    stichtag = models.DateField("Stichtag", default=timezone.localdate)
    bezeichnung = models.CharField("Bezeichnung", max_length=100, blank=True)
    verfahren = models.CharField("Bestandsbuchungen während der Zählung", max_length=15, choices=Verfahren.choices,
                                 default=Verfahren.FORTSCHREIBUNG)
    blindzaehlung = models.BooleanField("Blindzählung", default=True,
                                        help_text="Zähler sehen den Buchbestand nicht.")
    zweitzaehlung = models.BooleanField("Zweitzählung bei Abweichung", default=True)
    toleranz_prozent = models.DecimalField(
        "Toleranz für Zweitzählung (%)", max_digits=5, decimal_places=2, default=0,
        help_text="Abweichungen bis zu diesem Prozentsatz des Buchbestands lösen keine Zweitzählung aus. "
                  "0 = jede Abweichung.")
    zweitzaehlung_anderer_zaehler = models.BooleanField(
        "Zweitzählung durch andere Person", default=False,
        help_text="Die Zweitzählung muss von einer anderen Person als die Erstzählung erfasst werden.")
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.OFFEN)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="Erstellt von")
    erstellt_am = models.DateTimeField("Erstellt am", auto_now_add=True)
    abgeschlossen_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                          on_delete=models.SET_NULL, related_name="+",
                                          verbose_name="Zählung abgeschlossen von")
    abgeschlossen_am = models.DateTimeField("Zählung abgeschlossen am", null=True, blank=True)
    gebucht_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+", verbose_name="Freigegeben von")
    gebucht_am = models.DateTimeField("Freigegeben am", null=True, blank=True)
    storniert_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="Storniert von")
    storniert_am = models.DateTimeField("Storniert am", null=True, blank=True)
    storno_grund = models.CharField("Stornogrund", max_length=300, blank=True)

    class Meta:
        verbose_name = "Inventur"
        verbose_name_plural = "Inventuren"
        ordering = ["-stichtag", "-pk"]
        indexes = [models.Index(fields=["lagerort", "status"], name="lager_inv_ort_status")]

    def __str__(self):
        return f"Inventur {self.nummer}"

    @property
    def aktiv(self):
        return self.status in (self.Status.OFFEN, self.Status.FREIGABE)

    @property
    def sperrt_bewegungen(self):
        return self.aktiv and self.verfahren == self.Verfahren.SPERRE

    def deckt(self, lagerplatz_zone, artikelnummer):
        """True, wenn ein Bestand (Zone des Platzes, Artikelnummer) zum Umfang dieser Inventur gehört."""
        if self.zone and (lagerplatz_zone or "") != self.zone:
            return False
        return not self.artikel_praefix or (artikelnummer or "").startswith(self.artikel_praefix)


class Zaehlauftrag(models.Model):
    """Zählauftrag je Zone (bzw. ganzer Lagerort): Gruppe von Inventurpositionen für eine Zählperson."""

    class Status(models.TextChoices):
        OFFEN = "OFFEN", "Offen"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Abgeschlossen"

    inventur = models.ForeignKey(Inventur, on_delete=models.CASCADE, related_name="auftraege",
                                 verbose_name="Inventur")
    nummer = models.PositiveSmallIntegerField("Auftrag")
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    zone = models.CharField("Zone", max_length=20, blank=True)
    zugewiesen_an = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="Zählperson")
    status = models.CharField("Status", max_length=13, choices=Status.choices, default=Status.OFFEN)
    abgeschlossen_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                          on_delete=models.SET_NULL, related_name="+", verbose_name="Abgeschlossen von")
    abgeschlossen_am = models.DateTimeField("Abgeschlossen am", null=True, blank=True)

    class Meta:
        verbose_name = "Zählauftrag"
        verbose_name_plural = "Zählaufträge"
        ordering = ["inventur", "nummer"]
        constraints = [models.UniqueConstraint(fields=["inventur", "nummer"], name="lager_zaehlauftrag_eindeutig")]

    def __str__(self):
        return f"{self.inventur.nummer}/{self.nummer:02d} {self.bezeichnung}"


class InventurPosition(models.Model):
    """Zählposition. `istmenge` ist die maßgebliche Zählung (Zweitzählung, sonst Erstzählung);
    `soll_bei_zaehlung` hält den Buchbestand zum Zeitpunkt dieser Zählung (Basis der Fortschreibung)."""

    inventur = models.ForeignKey(Inventur, on_delete=models.CASCADE, related_name="positionen")
    zaehlauftrag = models.ForeignKey(Zaehlauftrag, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="positionen", verbose_name="Zählauftrag")
    artikel = models.ForeignKey(Artikel, on_delete=models.PROTECT, verbose_name="Artikel")
    lagerplatz = models.ForeignKey(Lagerplatz, null=True, blank=True, on_delete=models.PROTECT,
                                   verbose_name="Lagerplatz")
    charge = models.ForeignKey(Charge, null=True, blank=True, on_delete=models.PROTECT, verbose_name="Charge")
    bestandsart = models.CharField("Bestandsart", max_length=10, choices=Bestandsart.choices,
                                   default=Bestandsart.FREI)
    nachtrag = models.BooleanField("Nachtrag (beim Zählen gefunden)", default=False)
    sollmenge = models.DecimalField("Buchbestand", max_digits=14, decimal_places=3, default=0)
    zaehlung1 = models.DecimalField("Erstzählung", max_digits=14, decimal_places=3, null=True, blank=True)
    zaehlung1_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="Erstzählung von")
    zaehlung1_am = models.DateTimeField("Erstzählung am", null=True, blank=True)
    zweitzaehlung_noetig = models.BooleanField("Zweitzählung nötig", default=False)
    zaehlung2 = models.DecimalField("Zweitzählung", max_digits=14, decimal_places=3, null=True, blank=True)
    zaehlung2_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="Zweitzählung von")
    zaehlung2_am = models.DateTimeField("Zweitzählung am", null=True, blank=True)
    istmenge = models.DecimalField("Gezählt", max_digits=14, decimal_places=3, null=True, blank=True)
    soll_bei_zaehlung = models.DecimalField("Buchbestand bei Zählung", max_digits=14, decimal_places=3,
                                            null=True, blank=True)
    differenz = models.DecimalField("Gebuchte Differenz", max_digits=14, decimal_places=3, null=True, blank=True)
    bewertungspreis = models.DecimalField("Bestandspreis", max_digits=14, decimal_places=4, null=True, blank=True)
    wert_ist = models.DecimalField("Inventurwert", max_digits=14, decimal_places=2, null=True, blank=True)
    wert_differenz = models.DecimalField("Wert der Differenz", max_digits=14, decimal_places=2, null=True,
                                         blank=True)
    bewegung = models.ForeignKey(Lagerbewegung, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                 verbose_name="Korrekturbuchung")

    class Meta:
        verbose_name = "Inventurposition"
        verbose_name_plural = "Inventurpositionen"
        ordering = ["lagerplatz__code", "artikel__artikelnummer", "pk"]

    def __str__(self):
        return f"{self.inventur.nummer} {self.artikel.artikelnummer}"

    @property
    def code(self):
        """Barcode-Inhalt des Zähletiketts."""
        return f"INVP-{self.pk}"

    @property
    def abweichung(self):
        if self.istmenge is None:
            return None
        return self.istmenge - (self.soll_bei_zaehlung if self.soll_bei_zaehlung is not None else self.sollmenge)

    @property
    def offene_zaehlung(self):
        """1 oder 2 = welche Zählung als Nächstes erfasst wird; None = fertig gezählt."""
        if self.zaehlung1 is None:
            return 1
        if self.zweitzaehlung_noetig and self.zaehlung2 is None:
            return 2
        return None


class InventurProtokoll(models.Model):
    """Unveränderliches Inventurprotokoll (GoBD): jede Zählung, jeder Auslöser, jede Freigabe/Buchung.
    Geschützt im Code und per PostgreSQL-Trigger (Migration 0005)."""

    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Inventur angelegt"
        GEZAEHLT = "GEZAEHLT", "Gezählt"
        NACHTRAG = "NACHTRAG", "Position nachgetragen"
        ZWEITZAEHLUNG = "ZWEITZAEHLUNG", "Zweitzählung ausgelöst"
        AUFTRAG_FERTIG = "AUFTRAG_FERTIG", "Zählauftrag abgeschlossen"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Zählung abgeschlossen"
        ZURUECK = "ZURUECK", "Zurück in Zählung"
        GEBUCHT = "GEBUCHT", "Differenz gebucht"
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"
        STORNIERT = "STORNIERT", "Storniert"

    inventur = models.ForeignKey(Inventur, on_delete=models.PROTECT, related_name="protokoll")
    position = models.ForeignKey(InventurPosition, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="protokoll")
    aktion = models.CharField("Aktion", max_length=15, choices=Aktion.choices)
    zaehlung = models.PositiveSmallIntegerField("Zählung", null=True, blank=True)
    menge = models.DecimalField("Menge", max_digits=14, decimal_places=3, null=True, blank=True)
    sollmenge = models.DecimalField("Buchbestand", max_digits=14, decimal_places=3, null=True, blank=True)
    wert = models.DecimalField("Wert", max_digits=14, decimal_places=2, null=True, blank=True)
    text = models.CharField("Text", max_length=300, blank=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="+", verbose_name="Benutzer")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Inventurprotokoll"
        verbose_name_plural = "Inventurprotokoll"
        ordering = ["zeitpunkt", "pk"]

    def __str__(self):
        return f"{self.inventur.nummer}: {self.get_aktion_display()}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise LagerFehler("Das Inventurprotokoll ist unveränderlich.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise LagerFehler("Einträge des Inventurprotokolls dürfen nicht gelöscht werden.")
