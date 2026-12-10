"""Intercompany-Buchhaltung (P4 Feature 13).

* ``Gesellschaft`` – Konzernkreis: die eigene Gesellschaft (genau eine, = Mandant dieser Installation) und die
  verbundenen Unternehmen mit Geschäftspartner, IC-Verrechnungskonten, Konsolidierungsart und Organschaft.
* ``ICVerrechnung`` – konzerninterne Leistungsverrechnung, Umlage, Darlehen/Zinsen usw.; gebucht wird über die Fibu
  (IC-Forderung bzw. IC-Verbindlichkeit gegen Erlös/Aufwand). Nummer erst beim Buchen (GoBD: keine Lücken durch
  verworfene Entwürfe); gebuchte Verrechnungen sind unveränderbar und werden nur per Gegenbuchung storniert.
* ``ICAbstimmung`` – Saldenabstimmung je Partner und Stichtag (eigener Saldo aus der Fibu gegen den Partnersaldo
  aus der Saldenbestätigung) mit Differenzanalyse; abgeschlossene Abstimmungen sind versiegelt (SHA-256).
* ``ICProtokoll`` – lückenloses Protokoll aller Aktionen (nur Anfügen).

Datenbank-Trigger (Migration 0002) sichern gebuchte Verrechnungen, abgeschlossene Abstimmungen und das Protokoll
zusätzlich zur Prüfung im Modell ab.
"""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL
NULL = Decimal("0.00")


class ICFehler(Exception):
    """Fachlicher Fehler im Intercompany-Modul (wird dem Benutzer angezeigt, API: HTTP 409)."""


class Gesellschaft(models.Model):
    class Konsolidierung(models.TextChoices):
        VOLL = "VOLL", "Vollkonsolidierung (Tochterunternehmen)"
        QUOTE = "QUOTE", "Quotenkonsolidierung (Gemeinschaftsunternehmen)"
        EQUITY = "EQUITY", "Equity-Methode (assoziiertes Unternehmen)"
        KEINE = "KEINE", "Nicht konsolidiert"

    kuerzel = models.CharField("Kürzel", max_length=12, unique=True,
                               help_text="Eindeutiges Kürzel im Konzern, z. B. „MW-DE“ – muss in allen "
                                         "PYRON-Installationen des Konzerns gleich geschrieben sein (Dateiaustausch).")
    name = models.CharField("Name", max_length=200)
    ist_eigene = models.BooleanField("Eigene Gesellschaft", default=False,
                                     help_text="Die Gesellschaft, deren Bücher in dieser Installation geführt werden.")
    partner = models.OneToOneField("stammdaten.Geschaeftspartner", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="ic_gesellschaft", verbose_name="Geschäftspartner",
                                   help_text="Kunde/Lieferant für Rechnungen an bzw. von dieser Gesellschaft.")
    land = models.CharField("Land (ISO)", max_length=2, default="DE")
    ust_id = models.CharField("USt-IdNr.", max_length=20, blank=True)
    beteiligung_prozent = models.DecimalField("Beteiligungsquote %", max_digits=6, decimal_places=2,
                                              default=Decimal("100.00"))
    konsolidierung = models.CharField("Konsolidierung", max_length=6, choices=Konsolidierung.choices,
                                      default=Konsolidierung.VOLL)
    organschaft = models.BooleanField("Umsatzsteuerliche Organschaft", default=False,
                                      help_text="Innenumsätze im Organkreis sind nicht steuerbar – Verrechnungen "
                                                "werden ohne Umsatzsteuer vorgeschlagen.")
    forderungskonto = models.ForeignKey("stammdaten.Konto", null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="+", verbose_name="IC-Forderungskonto",
                                        help_text="Leer lassen: wird beim Speichern automatisch angelegt.")
    verbindlichkeitskonto = models.ForeignKey("stammdaten.Konto", null=True, blank=True, on_delete=models.PROTECT,
                                              related_name="+", verbose_name="IC-Verbindlichkeitskonto",
                                              help_text="Leer lassen: wird beim Speichern automatisch angelegt.")
    erloeskonto = models.ForeignKey("stammdaten.Konto", null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="+", verbose_name="Standard-Erlöskonto",
                                    help_text="Vorschlag für Verrechnungen an diese Gesellschaft (leer: 8400/4400).")
    aufwandskonto = models.ForeignKey("stammdaten.Konto", null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="+", verbose_name="Standard-Aufwandskonto",
                                      help_text="Vorschlag für Verrechnungen dieser Gesellschaft an uns "
                                                "(leer: 4900/6300).")
    aktiv = models.BooleanField("Aktiv", default=True)
    bemerkung = models.TextField("Bemerkung", blank=True)
    angelegt_am = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        verbose_name = "Konzerngesellschaft"
        verbose_name_plural = "Konzerngesellschaften"
        ordering = ["-ist_eigene", "kuerzel"]
        constraints = [
            models.UniqueConstraint(fields=["ist_eigene"], condition=Q(ist_eigene=True),
                                    name="intercompany_genau_eine_eigene"),
            models.CheckConstraint(condition=Q(beteiligung_prozent__gte=0) & Q(beteiligung_prozent__lte=100),
                                   name="intercompany_beteiligung_0_100"),
        ]

    def __str__(self):
        return f"{self.kuerzel} – {self.name}"

    def clean(self):
        self.kuerzel = (self.kuerzel or "").strip().upper()
        self.land = (self.land or "").strip().upper()
        if not self.ist_eigene and not self.partner_id:
            raise ValidationError({"partner": "Für verbundene Gesellschaften bitte den Geschäftspartner wählen "
                                              "(Debitor/Kreditor für Rechnungen und Saldenabstimmung)."})
        if self.ist_eigene and self.partner_id:
            raise ValidationError({"partner": "Die eigene Gesellschaft hat keinen Geschäftspartner."})
        if self.forderungskonto_id and self.forderungskonto_id == self.verbindlichkeitskonto_id:
            raise ValidationError({"verbindlichkeitskonto": "Forderungs- und Verbindlichkeitskonto müssen sich "
                                                            "unterscheiden."})

    @property
    def ic_konten(self):
        return [k for k in (self.forderungskonto_id, self.verbindlichkeitskonto_id) if k]


class ICVerrechnung(models.Model):
    class Richtung(models.TextChoices):
        FORDERUNG = "FORDERUNG", "Wir belasten die Gesellschaft (IC-Forderung, Erlös)"
        VERBINDLICHKEIT = "VERBINDLICHKEIT", "Die Gesellschaft belastet uns (IC-Verbindlichkeit, Aufwand)"

    class Art(models.TextChoices):
        LEISTUNG = "LEISTUNG", "Leistungsverrechnung"
        UMLAGE = "UMLAGE", "Konzernumlage / Kostenumlage"
        WARE = "WARE", "Warenlieferung"
        LIZENZ = "LIZENZ", "Lizenz / Markennutzung"
        MIETE = "MIETE", "Miete / Pacht"
        DARLEHEN = "DARLEHEN", "Darlehen (Auszahlung/Tilgung)"
        ZINSEN = "ZINSEN", "Darlehenszinsen"
        SONSTIGES = "SONSTIGES", "Sonstiges"

    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        GEBUCHT = "GEBUCHT", "Gebucht"
        STORNIERT = "STORNIERT", "Storniert"

    class Herkunft(models.TextChoices):
        MANUELL = "MANUELL", "Manuell erfasst"
        IMPORT = "IMPORT", "IC-Beleg des Partners importiert"

    nummer = models.CharField("Nummer", max_length=30, unique=True, null=True, blank=True)
    gesellschaft = models.ForeignKey(Gesellschaft, on_delete=models.PROTECT, related_name="verrechnungen",
                                     verbose_name="Partnergesellschaft")
    richtung = models.CharField("Richtung", max_length=15, choices=Richtung.choices, default=Richtung.FORDERUNG)
    art = models.CharField("Art", max_length=10, choices=Art.choices, default=Art.LEISTUNG)
    datum = models.DateField("Leistungs-/Belegdatum", default=timezone.localdate)
    text = models.CharField("Buchungstext", max_length=200)
    gegenkonto = models.ForeignKey("stammdaten.Konto", on_delete=models.PROTECT, related_name="+",
                                   verbose_name="Erlös-/Aufwandskonto")
    steuerschluessel = models.CharField("Steuerschlüssel", max_length=10, blank=True,
                                        help_text="Leer = ohne Umsatzsteuer (z. B. Organschaft, Darlehen).")
    betrag_netto = models.DecimalField("Betrag netto", max_digits=14, decimal_places=2)
    betrag_steuer = models.DecimalField("Steuer", max_digits=14, decimal_places=2, default=NULL)
    betrag_brutto = models.DecimalField("Betrag brutto", max_digits=14, decimal_places=2, default=NULL)
    kostenstelle = models.CharField("Kostenstelle", max_length=20, blank=True)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.ENTWURF)
    herkunft = models.CharField("Herkunft", max_length=8, choices=Herkunft.choices, default=Herkunft.MANUELL)
    fremdreferenz = models.CharField("Nummer beim Partner", max_length=40, blank=True,
                                     help_text="IC-Belegnummer der Partnergesellschaft (bei Import automatisch).")
    import_pruefsumme = models.CharField("Prüfsumme der Importdatei", max_length=64, blank=True)
    hinweis = models.CharField("Hinweis", max_length=300, blank=True)
    buchung = models.OneToOneField("fibu.Buchung", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    storno_buchung = models.OneToOneField("fibu.Buchung", null=True, blank=True, on_delete=models.PROTECT,
                                          related_name="+")
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField(default=timezone.now, editable=False)
    gebucht_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    gebucht_am = models.DateTimeField(null=True, blank=True)
    storniert_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    storniert_am = models.DateTimeField(null=True, blank=True)
    storno_grund = models.CharField("Stornogrund", max_length=300, blank=True)

    class Meta:
        verbose_name = "IC-Verrechnung"
        verbose_name_plural = "IC-Verrechnungen"
        ordering = ["-datum", "-pk"]
        indexes = [models.Index(fields=["status", "-datum"], name="ic_verrechnung_status_datum"),
                   models.Index(fields=["gesellschaft", "datum"], name="ic_verrechnung_ges_datum")]
        constraints = [
            models.CheckConstraint(condition=Q(betrag_netto__gt=0), name="intercompany_betrag_positiv"),
            models.UniqueConstraint(fields=["gesellschaft", "fremdreferenz"],
                                    condition=Q(herkunft="IMPORT") & ~Q(status="STORNIERT"),
                                    name="intercompany_import_einmalig"),
        ]

    def __str__(self):
        return self.anzeige

    @property
    def anzeige(self):
        return self.nummer or f"Entwurf #{self.pk}"

    @property
    def vorzeichen(self):
        """+1 = Forderung (aus unserer Sicht), −1 = Verbindlichkeit."""
        return 1 if self.richtung == self.Richtung.FORDERUNG else -1

    @property
    def ist_entwurf(self):
        return self.status == self.Status.ENTWURF

    def save(self, *args, **kwargs):
        if self.pk and not getattr(self, "_ic_statuswechsel", False):
            alt = ICVerrechnung.objects.filter(pk=self.pk).values_list("status", flat=True).first()
            if alt and alt != self.Status.ENTWURF:
                raise ICFehler(f"{self.anzeige} ist {self.get_status_display().lower()} und kann nicht mehr "
                               "geändert werden (GoBD) – bitte stornieren und neu erfassen.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.status != self.Status.ENTWURF:
            raise ICFehler(f"{self.anzeige} ist gebucht bzw. storniert und kann nicht gelöscht werden (GoBD).")
        return super().delete(*args, **kwargs)


class ICAbstimmung(models.Model):
    class Status(models.TextChoices):
        OFFEN = "OFFEN", "Offen"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Abgeschlossen"

    class Ergebnis(models.TextChoices):
        OFFEN = "", "–"
        ABGESTIMMT = "ABGESTIMMT", "Abgestimmt"
        DIFFERENZ = "DIFFERENZ", "Mit Differenz abgeschlossen"

    class Quelle(models.TextChoices):
        KEINE = "", "Noch nicht erfasst"
        MANUELL = "MANUELL", "Manuell erfasst"
        IMPORT = "IMPORT", "Saldenbestätigung importiert"

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    gesellschaft = models.ForeignKey(Gesellschaft, on_delete=models.PROTECT, related_name="abstimmungen",
                                     verbose_name="Partnergesellschaft")
    stichtag = models.DateField("Stichtag")
    status = models.CharField("Status", max_length=13, choices=Status.choices, default=Status.OFFEN)
    ergebnis = models.CharField("Ergebnis", max_length=10, choices=Ergebnis.choices, blank=True, default="")
    saldo_eigen = models.DecimalField("Eigener Saldo", max_digits=14, decimal_places=2, default=NULL,
                                      help_text="Soll − Haben aller IC-Konten und Personenkonten des Partners "
                                                "(positiv = Forderung gegen den Partner).")
    saldo_partner = models.DecimalField("Saldo laut Partner", max_digits=14, decimal_places=2, null=True, blank=True,
                                        help_text="Aus Sicht des Partners (positiv = Forderung des Partners an uns).")
    partner_quelle = models.CharField("Herkunft Partnersaldo", max_length=7, choices=Quelle.choices, blank=True,
                                      default="")
    partner_belege = models.JSONField("Belegliste des Partners", default=list, blank=True)
    aufstellung = models.JSONField("Saldenaufstellung beim Abschluss", default=dict, blank=True)
    begruendung = models.TextField("Begründung der Differenz", blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField(default=timezone.now, editable=False)
    abgeschlossen_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name="+")
    abgeschlossen_am = models.DateTimeField(null=True, blank=True)
    pruefsumme = models.CharField("Siegel (SHA-256)", max_length=64, blank=True)

    class Meta:
        verbose_name = "IC-Saldenabstimmung"
        verbose_name_plural = "IC-Saldenabstimmungen"
        ordering = ["-stichtag", "gesellschaft__kuerzel"]
        constraints = [models.UniqueConstraint(fields=["gesellschaft", "stichtag"],
                                               name="intercompany_abstimmung_je_stichtag")]

    def __str__(self):
        return f"{self.nummer} ({self.gesellschaft.kuerzel}, {self.stichtag:%d.%m.%Y})"

    @property
    def differenz(self):
        """Eigener Saldo + Partnersaldo (gespiegelt): 0 = abgestimmt. ``None``, solange der Partnersaldo fehlt."""
        if self.saldo_partner is None:
            return None
        return self.saldo_eigen + self.saldo_partner

    def save(self, *args, **kwargs):
        if self.pk and not getattr(self, "_ic_abschluss", False):
            alt = ICAbstimmung.objects.filter(pk=self.pk).values_list("status", flat=True).first()
            if alt == self.Status.ABGESCHLOSSEN:
                raise ICFehler(f"Abstimmung {self.nummer} ist abgeschlossen und versiegelt (GoBD).")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.status == self.Status.ABGESCHLOSSEN:
            raise ICFehler(f"Abstimmung {self.nummer} ist abgeschlossen und kann nicht gelöscht werden (GoBD).")
        return super().delete(*args, **kwargs)


class ICProtokoll(models.Model):
    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Angelegt"
        GEAENDERT = "GEAENDERT", "Geändert"
        IMPORTIERT = "IMPORTIERT", "Importiert"
        GEBUCHT = "GEBUCHT", "Gebucht"
        STORNIERT = "STORNIERT", "Storniert"
        GELOESCHT = "GELOESCHT", "Entwurf gelöscht"
        EXPORTIERT = "EXPORTIERT", "Exportiert"
        PARTNERSALDO = "PARTNERSALDO", "Partnersaldo erfasst"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Abstimmung abgeschlossen"

    zeitpunkt = models.DateTimeField(default=timezone.now)
    # Verweise ohne DB-Fremdschlüssel (DO_NOTHING): das Protokoll ist eine reine Anfügetabelle, ein SET NULL beim
    # Löschen eines Entwurfs wäre ein UPDATE und würde vom GoBD-Trigger abgewiesen. ``objekt`` hält die Nummer fest.
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False,
                                 related_name="+")
    aktion = models.CharField(max_length=13, choices=Aktion.choices)
    gesellschaft = models.ForeignKey(Gesellschaft, null=True, blank=True, on_delete=models.DO_NOTHING,
                                     db_constraint=False, related_name="+")
    verrechnung = models.ForeignKey(ICVerrechnung, null=True, blank=True, on_delete=models.DO_NOTHING,
                                    db_constraint=False, related_name="protokoll")
    abstimmung = models.ForeignKey(ICAbstimmung, null=True, blank=True, on_delete=models.DO_NOTHING,
                                   db_constraint=False, related_name="protokoll")
    objekt = models.CharField("Vorgang", max_length=60)
    text = models.CharField(max_length=500, blank=True)

    class Meta:
        verbose_name = "IC-Protokolleintrag"
        verbose_name_plural = "IC-Protokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ICFehler("Das IC-Protokoll ist unveränderbar (nur Anfügen).")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ICFehler("Das IC-Protokoll ist unveränderbar (nur Anfügen).")
