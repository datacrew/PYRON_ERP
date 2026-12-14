"""Vertragsverwaltung mit Fristen (P5 Feature E9).

* ``Vertragsart`` – Stammdaten (Rahmen-, Wartungs-, Miet-/Leasing-, Lizenz-, Dienstleistungsvertrag …).
* ``Vertrag`` – Kunden-, Lieferanten- oder sonstiger Vertrag mit Laufzeit (Beginn/Ende bzw. Erstlaufzeit),
  Mindestlaufzeit, Kündigungsfrist, Verlängerungsautomatik, Wert, Verantwortlichem und Status
  Entwurf → Aktiv (Freigabe, optional über Workflow) → Gekündigt → Beendet (bzw. Storniert aus dem Entwurf).
  Vertrauliche Verträge sehen nur Verantwortliche, Ersteller, Mitglieder der berechtigten Gruppen und Administratoren.
  Verträge sind nicht löschbar; beendete und stornierte Verträge sind per Trigger unveränderbar, die Freigabe
  verlangt einen Nachweis mit passender SHA-256-Prüfsumme.
* ``VertragVersion`` – unveränderliche Versionshistorie: jede Änderung (Anlage, Bearbeitung, Freigabe, Kündigung,
  Verlängerung, Beendigung) schreibt einen vollständigen Stand als kanonisches JSON mit Hashkette
  (SHA-256 über Vorgänger-Prüfsumme + Inhalt; per Trigger geprüft).
* ``Vertragsfrist`` – Kündigungs-, Verlängerungs-, End-, Wiedervorlage- und sonstige Termine mit Erinnerungsdatum;
  automatische Fristen werden aus den Vertragsdaten berechnet, manuelle bleiben erhalten.
* ``VertragDokument`` – Verknüpfung zu DMS-Dokumenten (Vertragsurkunde, Nachträge, Korrespondenz).
* ``VertragProtokoll`` – unveränderliches Änderungsprotokoll.
"""
import hashlib
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.stammdaten.models import Geschaeftspartner

BENUTZER = settings.AUTH_USER_MODEL


def sha256(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


class VertragFehler(Exception):
    """Fachfehler der Vertragsverwaltung (Status, Pflichtangaben, Fristen) mit deutscher Meldung."""


class Vertragstyp(models.TextChoices):
    KUNDE = "KUNDE", "Kundenvertrag"
    LIEFERANT = "LIEFERANT", "Lieferantenvertrag"
    SONSTIG = "SONSTIG", "Sonstiger Vertrag"


class Vertragsart(models.Model):
    code = models.CharField("Kürzel", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    typ = models.CharField("Üblicher Vertragstyp", max_length=10, choices=Vertragstyp.choices, blank=True,
                           help_text="Vorbelegung beim Anlegen (leer = beliebig)")
    beschreibung = models.CharField("Beschreibung", max_length=300, blank=True)
    aktiv = models.BooleanField("Aktiv", default=True)
    sortierung = models.PositiveIntegerField("Sortierung", default=100)

    class Meta:
        verbose_name = "Vertragsart"
        verbose_name_plural = "Vertragsarten"
        ordering = ["sortierung", "bezeichnung"]

    def __str__(self):
        return self.bezeichnung


class Vertrag(models.Model):
    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        AKTIV = "AKTIV", "Aktiv"
        GEKUENDIGT = "GEKUENDIGT", "Gekündigt (läuft aus)"
        BEENDET = "BEENDET", "Beendet"
        STORNIERT = "STORNIERT", "Storniert"

    class Fristeinheit(models.TextChoices):
        TAGE = "TAGE", "Tage"
        WOCHEN = "WOCHEN", "Wochen"
        MONATE = "MONATE", "Monate"

    class Ausrichtung(models.TextChoices):
        JEDERZEIT = "JEDERZEIT", "jederzeit"
        MONATSENDE = "MONATSENDE", "zum Monatsende"
        QUARTALSENDE = "QUARTALSENDE", "zum Quartalsende"
        HALBJAHRESENDE = "HALBJAHRESENDE", "zum Halbjahresende"
        JAHRESENDE = "JAHRESENDE", "zum Jahresende"

    class Rhythmus(models.TextChoices):
        EINMALIG = "EINMALIG", "einmalig (Gesamtwert)"
        MONATLICH = "MONATLICH", "monatlich"
        QUARTAL = "QUARTAL", "vierteljährlich"
        HALBJAHR = "HALBJAHR", "halbjährlich"
        JAEHRLICH = "JAEHRLICH", "jährlich"

    class Kuendiger(models.TextChoices):
        EIGEN = "EIGEN", "durch uns"
        PARTNER = "PARTNER", "durch den Vertragspartner"
        EINVERNEHMLICH = "EINVERNEHMLICH", "einvernehmlich (Aufhebung)"

    LAUFENDE_STATI = (Status.AKTIV, Status.GEKUENDIGT)
    ENDSTATI = (Status.BEENDET, Status.STORNIERT)
    ZAHLUNGEN_JE_JAHR = {"MONATLICH": 12, "QUARTAL": 4, "HALBJAHR": 2, "JAEHRLICH": 1}

    nummer = models.CharField("Vertragsnummer", max_length=30, unique=True)
    titel = models.CharField("Bezeichnung", max_length=200)
    typ = models.CharField("Vertragstyp", max_length=10, choices=Vertragstyp.choices, default=Vertragstyp.LIEFERANT)
    art = models.ForeignKey(Vertragsart, on_delete=models.PROTECT, related_name="vertraege",
                            verbose_name="Vertragsart")
    partner = models.ForeignKey(Geschaeftspartner, null=True, blank=True, on_delete=models.PROTECT,
                                related_name="vertraege", verbose_name="Vertragspartner",
                                help_text="Pflicht bei Kunden- und Lieferantenverträgen")
    partner_text = models.CharField("Vertragspartner (Freitext)", max_length=200, blank=True,
                                    help_text="Für sonstige Verträge ohne Geschäftspartner, z. B. Vermieter, "
                                              "Versicherung, Behörde")
    referenz = models.CharField("Vertragsnummer des Partners", max_length=100, blank=True)
    beschreibung = models.TextField("Gegenstand / Beschreibung", blank=True)
    beginn = models.DateField("Vertragsbeginn")
    laufzeit_monate = models.PositiveIntegerField(
        "Erstlaufzeit (Monate)", null=True, blank=True,
        help_text="Leer und ohne Vertragsende = unbefristet. Ohne Vertragsende wird das Ende aus Beginn + "
                  "Erstlaufzeit berechnet.")
    ende = models.DateField("Laufzeitende", null=True, blank=True,
                            help_text="Ende der aktuellen Laufzeit (bei Verlängerung wird es fortgeschrieben)")
    mindestlaufzeit_monate = models.PositiveIntegerField(
        "Mindestlaufzeit (Monate)", null=True, blank=True,
        help_text="Bei unbefristeten Verträgen frühestens nach Ablauf kündbar")
    kuendigungsfrist_wert = models.PositiveIntegerField("Kündigungsfrist", default=3)
    kuendigungsfrist_einheit = models.CharField("Einheit", max_length=6, choices=Fristeinheit.choices,
                                                default=Fristeinheit.MONATE)
    kuendigung_ausrichtung = models.CharField(
        "Kündbar (unbefristet)", max_length=14, choices=Ausrichtung.choices, default=Ausrichtung.MONATSENDE,
        help_text="Termin, zu dem ein unbefristeter Vertrag gekündigt werden kann. Befristete Verträge sind zum "
                  "Laufzeitende kündbar.")
    automatische_verlaengerung = models.BooleanField(
        "Verlängert sich automatisch", default=False,
        help_text="Ohne fristgerechte Kündigung verlängert sich die Laufzeit zum Laufzeitende automatisch")
    verlaengerung_monate = models.PositiveIntegerField("Verlängerung um (Monate)", default=12)
    wert = models.DecimalField("Betrag (netto)", max_digits=14, decimal_places=2, default=Decimal("0.00"),
                               help_text="Betrag je Zahlung gemäß Zahlungsrhythmus; bei „einmalig“ Gesamtwert")
    waehrung = models.CharField("Währung", max_length=3, default="EUR")
    zahlungsrhythmus = models.CharField("Zahlungsrhythmus", max_length=10, choices=Rhythmus.choices,
                                        default=Rhythmus.MONATLICH)
    verantwortlich = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="vertraege_verantwortlich", verbose_name="Verantwortlich")
    vertraulich = models.BooleanField(
        "Vertraulich", default=False,
        help_text="Nur für Verantwortliche, Ersteller, Mitglieder berechtigter Gruppen und Administratoren sichtbar")
    gruppen = models.ManyToManyField("auth.Group", blank=True, related_name="+", verbose_name="Berechtigte Gruppen",
                                     help_text="Gruppen, die einen vertraulichen Vertrag sehen dürfen")
    erinnerung_tage = models.PositiveIntegerField(
        "Erinnerung (Tage vorher)", default=30,
        help_text="So viele Tage vor einer Frist erinnert die Fristenüberwachung den Verantwortlichen")
    wiedervorlage = models.DateField("Wiedervorlage", null=True, blank=True)
    wiedervorlage_text = models.CharField("Wiedervorlage-Grund", max_length=200, blank=True)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.ENTWURF)
    gekuendigt_am = models.DateField("Kündigung zugegangen am", null=True, blank=True)
    gekuendigt_durch = models.CharField("Gekündigt", max_length=14, choices=Kuendiger.choices, blank=True)
    kuendigung_zum = models.DateField("Kündigung wirksam zum", null=True, blank=True)
    kuendigung_grund = models.CharField("Kündigungsgrund", max_length=300, blank=True)
    beendet_am = models.DateField("Beendet am", null=True, blank=True)
    freigegeben_am = models.DateTimeField("Freigegeben am", null=True, blank=True)
    freigegeben_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+", verbose_name="Freigegeben von")
    nachweis = models.TextField("Freigabe-Nachweis", blank=True)
    nachweis_pruefsumme = models.CharField("Prüfsumme (SHA-256)", max_length=64, blank=True)
    version = models.PositiveIntegerField("Version", default=1)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                     verbose_name="Angelegt von")
    erstellt_am = models.DateTimeField("Angelegt am", default=timezone.now)
    geaendert_am = models.DateTimeField("Geändert am", default=timezone.now)

    class Meta:
        verbose_name = "Vertrag"
        verbose_name_plural = "Verträge"
        ordering = ["-erstellt_am", "-pk"]
        indexes = [models.Index(fields=["status", "ende"], name="vt_status_ende"),
                   models.Index(fields=["partner", "status"], name="vt_partner_status")]
        constraints = [
            models.CheckConstraint(condition=Q(ende__isnull=True) | Q(ende__gte=models.F("beginn")),
                                   name="vt_ende_nach_beginn"),
            models.CheckConstraint(condition=Q(typ="SONSTIG") | Q(partner__isnull=False),
                                   name="vt_partner_noetig"),
        ]

    def __str__(self):
        return f"{self.nummer} {self.titel}"

    @property
    def partner_name(self):
        return self.partner.name if self.partner_id else (self.partner_text or "–")

    @property
    def bearbeitbar(self):
        return self.status in (self.Status.ENTWURF, self.Status.AKTIV, self.Status.GEKUENDIGT)

    @property
    def unbefristet(self):
        return self.ende is None

    @property
    def kuendigungsfrist_text(self):
        if not self.kuendigungsfrist_wert:
            return "ohne Frist"
        einheit = self.get_kuendigungsfrist_einheit_display()
        if self.kuendigungsfrist_wert == 1:
            einheit = {"TAGE": "Tag", "WOCHEN": "Woche", "MONATE": "Monat"}[self.kuendigungsfrist_einheit]
        ziel = "zum Laufzeitende" if self.ende else self.get_kuendigung_ausrichtung_display()
        return f"{self.kuendigungsfrist_wert} {einheit} {ziel}"

    @property
    def jahreswert(self):
        """Jährlicher Vertragswert (bei „einmalig“ der Gesamtwert) – für Kennzahlen und Workflow-Betrag."""
        return (self.wert or Decimal("0")) * self.ZAHLUNGEN_JE_JAHR.get(self.zahlungsrhythmus, 1)

    @property
    def nachweis_ok(self):
        if not self.nachweis_pruefsumme:
            return None
        return sha256(self.nachweis) == self.nachweis_pruefsumme


class VertragVersion(models.Model):
    vertrag = models.ForeignKey(Vertrag, on_delete=models.PROTECT, related_name="versionen", verbose_name="Vertrag")
    version = models.PositiveIntegerField("Version")
    anlass = models.CharField("Anlass", max_length=200)
    aenderungen = models.JSONField("Geänderte Felder", default=list, blank=True)
    inhalt = models.TextField("Vertragsstand (kanonisches JSON)")
    vorgaenger_pruefsumme = models.CharField("Prüfsumme Vorgänger", max_length=64, blank=True)
    pruefsumme = models.CharField("Prüfsumme (SHA-256)", max_length=64)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now)

    class Meta:
        verbose_name = "Vertragsversion"
        verbose_name_plural = "Vertragsversionen"
        ordering = ["vertrag", "-version"]
        constraints = [models.UniqueConstraint(fields=["vertrag", "version"], name="vt_version_eindeutig")]

    def __str__(self):
        return f"{self.vertrag_id} v{self.version}"

    @property
    def pruefsumme_ok(self):
        return sha256(self.vorgaenger_pruefsumme + self.inhalt) == self.pruefsumme


class Vertragsfrist(models.Model):
    class Art(models.TextChoices):
        KUENDIGUNG = "KUENDIGUNG", "Kündigungsfrist"
        VERLAENGERUNG = "VERLAENGERUNG", "Automatische Verlängerung"
        ENDE = "ENDE", "Vertragsende"
        MINDESTLAUFZEIT = "MINDESTLAUFZEIT", "Ende der Mindestlaufzeit"
        WIEDERVORLAGE = "WIEDERVORLAGE", "Wiedervorlage"
        SONSTIG = "SONSTIG", "Sonstige Frist"

    vertrag = models.ForeignKey(Vertrag, on_delete=models.CASCADE, related_name="fristen", verbose_name="Vertrag")
    art = models.CharField("Art", max_length=15, choices=Art.choices)
    datum = models.DateField("Fristdatum")
    bezeichnung = models.CharField("Bezeichnung", max_length=200)
    erinnern_ab = models.DateField("Erinnern ab")
    automatisch = models.BooleanField("Automatisch berechnet", default=True)
    erinnert_am = models.DateTimeField("Erinnert am", null=True, blank=True)
    erledigt = models.BooleanField("Erledigt", default=False)
    erledigt_am = models.DateTimeField("Erledigt am", null=True, blank=True)
    erledigt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)

    class Meta:
        verbose_name = "Vertragsfrist"
        verbose_name_plural = "Vertragsfristen"
        ordering = ["datum", "pk"]
        indexes = [models.Index(fields=["erledigt", "datum"], name="vt_frist_offen_datum")]

    def __str__(self):
        return f"{self.datum:%d.%m.%Y} {self.bezeichnung}"

    def ampel(self, heute=None):
        heute = heute or timezone.localdate()
        if self.erledigt:
            return "erledigt"
        if self.datum < heute:
            return "ueberfaellig"
        if self.erinnern_ab <= heute:
            return "bald"
        return "ok"


class VertragDokument(models.Model):
    vertrag = models.ForeignKey(Vertrag, on_delete=models.PROTECT, related_name="dokumente", verbose_name="Vertrag")
    dokument = models.ForeignKey("dms.Dokument", on_delete=models.PROTECT, related_name="vertraege",
                                 verbose_name="DMS-Dokument")
    bemerkung = models.CharField("Bemerkung", max_length=200, blank=True)
    verknuepft_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    verknuepft_am = models.DateTimeField("Verknüpft am", default=timezone.now)

    class Meta:
        verbose_name = "Vertragsdokument"
        verbose_name_plural = "Vertragsdokumente"
        ordering = ["-verknuepft_am", "-pk"]
        constraints = [models.UniqueConstraint(fields=["vertrag", "dokument"], name="vt_dokument_eindeutig")]

    def __str__(self):
        return f"{self.vertrag_id} ↔ {self.dokument_id}"


class VertragProtokoll(models.Model):
    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Vertrag angelegt"
        GEAENDERT = "GEAENDERT", "Vertrag geändert"
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"
        GEKUENDIGT = "GEKUENDIGT", "Gekündigt"
        VERLAENGERT = "VERLAENGERT", "Verlängert"
        BEENDET = "BEENDET", "Beendet"
        STORNIERT = "STORNIERT", "Storniert"
        FRIST = "FRIST", "Frist angelegt/erledigt"
        ERINNERT = "ERINNERT", "Erinnerung versendet"
        DOKUMENT = "DOKUMENT", "Dokument verknüpft/entfernt"
        PRUEFLAUF = "PRUEFLAUF", "Fristenprüfung"

    aktion = models.CharField("Aktion", max_length=12, choices=Aktion.choices)
    vertrag = models.ForeignKey(Vertrag, null=True, blank=True, on_delete=models.PROTECT, related_name="protokoll",
                                verbose_name="Vertrag")
    bezug = models.CharField("Bezug", max_length=40, blank=True)
    text = models.CharField("Text", max_length=500, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)

    class Meta:
        verbose_name = "Vertragsprotokoll"
        verbose_name_plural = "Vertragsprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.bezug} {self.get_aktion_display()}"
