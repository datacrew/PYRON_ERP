"""Datenmodell Lohnvorbereitung und externe Übergabe (P6 C4).

Die Lohnvorbereitung bereitet freigegebene Arbeitszeiten, Zuschläge, Akkorddaten, genehmigte Abwesenheiten und
manuell erfasste Prämien je Monat auf, prüft sie gegen den gesetzlichen Mindestlohn des jeweiligen Zeitraums und
übergibt sie nach Freigabe an das Lohnbüro bzw. den Steuerberater. **Es wird keine Lohnabrechnung erstellt** (keine
Lohnsteuer, keine Sozialversicherung, keine Nettobeträge) – die Beträge dienen nur der Plausibilitäts- und
Mindestlohnprüfung.

* ``Mindestlohnsatz``  – zeitlich gültige Regelstände (gültig ab → €/h) mit Quelle und Freigabe; freigegebene Sätze
  sind unveränderlich (Datenbank-Trigger). Es gibt keinen globalen Festwert.
* ``Lohnart``          – Bewegungsarten (Stunden, Zuschläge, Akkord, Fehlzeiten, Prämien) mit Lohnartennummer im
  Zielsystem und fachlich freigegebener Regel zur Anrechenbarkeit auf den Mindestlohn. Nachtzuschläge sind nie
  anrechenbar (Prüfung im Formular und Datenbank-Constraint).
* ``Exportprofil``     – konfigurierbares Übergabeformat (CSV oder DATEV-LODAS-ähnliche ASCII-Importdatei).
* ``Erfassung``        – manuell erfasste Bewegungen eines Monats (Prämien, Zulagen, Korrekturen).
* ``Lohnperiode``      – ein Monat mit Status Offen → Ermittelt → Geprüft → Freigegeben (Vier-Augen-Prinzip)
  (→ Ersetzt durch eine Korrekturversion). Freigegebene Perioden sind unveränderlich (Trigger, Prüfsumme).
* ``Lohnposition``     – eine Bewegung je Person und Lohnart (Momentaufnahme der Lohnart-Regel bei der Ermittlung).
* ``Personenergebnis`` – Stunden, berücksichtigte Entgeltbestandteile und Ergebnis der Mindestlohnprüfung je Person.
* ``Uebergabe``        – explizit freigegebene, unveränderlich archivierte Exportdatei mit SHA-256.
* ``Lohnprotokoll``    – unveränderliches Protokoll mit Hash-Kette.
"""
import os

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


class LohnFehler(Exception):
    """Fachlicher Fehler der Lohnvorbereitung (wird dem Benutzer angezeigt)."""


class _LohnSpeicher(FileSystemStorage):
    """Exportdateien unter MEDIA_ROOT/lohnvorbereitung – nie direkt vom Webserver, nur über die rechtegeprüfte
    Ansicht ausgeliefert (Pfad zur Laufzeit, damit geänderte Einstellungen in Tests greifen)."""

    @property
    def base_location(self):
        return os.path.join(str(settings.MEDIA_ROOT), "lohnvorbereitung")

    @property
    def location(self):
        return os.path.abspath(self.base_location)


def _speicher():
    return _LohnSpeicher()


class _Freigabestatus(models.TextChoices):
    ENTWURF = "ENTWURF", "Entwurf"
    FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"


# ------------------------------------------------------------------ Regelstände und Grunddaten

class Mindestlohnsatz(models.Model):
    Status = _Freigabestatus

    gueltig_ab = models.DateField("Gültig ab", unique=True)
    betrag = models.DecimalField("Mindestlohn (€/h brutto)", max_digits=6, decimal_places=2,
                                 validators=[MinValueValidator(0)])
    quelle = models.CharField("Quelle", max_length=300,
                              help_text="Rechtsgrundlage, z. B. „Fünfte Mindestlohnanpassungsverordnung (MiLoV5), "
                                        "BGBl. 2025 I Nr. 268“.")
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.ENTWURF)
    erfasst_am = models.DateTimeField("Erfasst am", default=timezone.now)
    erfasst_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    freigegeben_am = models.DateTimeField("Freigegeben am", null=True, blank=True)
    freigegeben_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    pruefsumme = models.CharField("Prüfsumme", max_length=64, blank=True)

    class Meta:
        verbose_name = "Mindestlohnsatz"
        verbose_name_plural = "Mindestlohnsätze (Regelstände)"
        ordering = ["-gueltig_ab"]
        constraints = [models.CheckConstraint(condition=Q(status="ENTWURF") | ~Q(pruefsumme=""),
                                              name="lohnvorbereitung_mindestlohn_freigabe_vollstaendig")]

    def __str__(self):
        return f"ab {self.gueltig_ab:%d.%m.%Y}: {self.betrag:.2f} €/h"

    @property
    def freigegeben(self):
        return self.status == self.Status.FREIGEGEBEN


class Lohnart(models.Model):
    class Kategorie(models.TextChoices):
        STUNDEN = "STUNDEN", "Arbeitsstunden (Stundenlohn)"
        GEHALT = "GEHALT", "Monatsgehalt"
        AKKORD = "AKKORD", "Akkordmehrverdienst"
        NACHT = "NACHT", "Nachtzuschlag"
        SONNTAG = "SONNTAG", "Sonntagszuschlag"
        FEIERTAG = "FEIERTAG", "Feiertagszuschlag"
        URLAUB = "URLAUB", "Fehlzeit Urlaub"
        KRANK = "KRANK", "Fehlzeit Arbeitsunfähigkeit"
        SCHULUNG = "SCHULUNG", "Fehlzeit Schulung / Dienstreise"
        AUSGLEICH = "AUSGLEICH", "Fehlzeit Freizeitausgleich"
        SONSTIGE = "SONSTIGE", "Fehlzeit sonstige Abwesenheit"
        PRAEMIE = "PRAEMIE", "Prämie / Zulage (manuell)"

    class Einheit(models.TextChoices):
        STUNDEN = "STD", "Stunden"
        TAGE = "TAGE", "Tage"
        EURO = "EUR", "Euro"

    # Kategorien, die die Ermittlung automatisch erzeugt (je Kategorie genau eine aktive Lohnart)
    AUTOMATISCH = ("STUNDEN", "GEHALT", "AKKORD", "NACHT", "SONNTAG", "FEIERTAG", "URLAUB", "KRANK", "SCHULUNG",
                   "AUSGLEICH", "SONSTIGE")
    ZUSCHLAEGE = ("NACHT", "SONNTAG", "FEIERTAG")
    FEHLZEITEN = ("URLAUB", "KRANK", "SCHULUNG", "AUSGLEICH", "SONSTIGE")
    # Felder, deren Änderung eine erneute fachliche Freigabe der Regel verlangt
    REGELFELDER = ("kategorie", "einheit", "zuschlag_prozent", "anrechenbar", "anrechenbar_begruendung",
                   "export_schluessel", "aktiv")

    code = models.CharField("Code", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    kategorie = models.CharField("Kategorie", max_length=10, choices=Kategorie.choices)
    einheit = models.CharField("Einheit der Übergabe", max_length=4, choices=Einheit.choices, default=Einheit.STUNDEN)
    zuschlag_prozent = models.DecimalField("Zuschlag (%)", max_digits=6, decimal_places=2, default=0,
                                           validators=[MinValueValidator(0)],
                                           help_text="Nur für Zuschläge: Prozent vom Stundenlohn je Zuschlagsstunde.")
    anrechenbar = models.BooleanField(
        "Auf den Mindestlohn anrechenbar", default=False,
        help_text="Fachlich freigegebene Regel je Zulagenart. Nachtzuschläge sind nie anrechenbar "
                  "(§ 6 Abs. 5 ArbZG, BAG 5 AZR 135/16).")
    anrechenbar_begruendung = models.CharField("Begründung der Anrechenbarkeit", max_length=300, blank=True)
    export_schluessel = models.CharField(
        "Lohnartennummer im Zielsystem", max_length=10, blank=True,
        help_text="Lohnart beim Lohnbüro (z. B. LODAS). Leer = wird nicht übergeben, nur angezeigt.")
    aktiv = models.BooleanField("Aktiv", default=True)
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)
    regel_freigegeben_am = models.DateTimeField("Regel freigegeben am", null=True, blank=True)
    regel_freigegeben_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT,
                                              related_name="+", verbose_name="Regel freigegeben von")

    class Meta:
        verbose_name = "Lohnart"
        verbose_name_plural = "Lohnarten"
        ordering = ["export_schluessel", "code"]
        constraints = [
            models.CheckConstraint(condition=~(Q(kategorie="NACHT") & Q(anrechenbar=True)),
                                   name="lohnvorbereitung_nacht_nicht_anrechenbar"),
            models.UniqueConstraint(fields=["kategorie"], condition=Q(aktiv=True) & ~Q(kategorie="PRAEMIE"),
                                    name="lohnvorbereitung_lohnart_kategorie_eindeutig"),
        ]

    def __str__(self):
        return f"{self.export_schluessel or '–'} {self.bezeichnung}"

    @property
    def regel_freigegeben(self):
        return self.regel_freigegeben_am is not None

    def clean(self):
        if self.kategorie == self.Kategorie.NACHT and self.anrechenbar:
            raise ValidationError({"anrechenbar": "Nachtzuschläge sind nicht auf den Mindestlohn anrechenbar."})
        if self.kategorie in self.FEHLZEITEN and self.anrechenbar:
            raise ValidationError({"anrechenbar": "Fehlzeiten fließen nicht in die Mindestlohnprüfung ein."})
        if self.anrechenbar and not self.anrechenbar_begruendung and self.kategorie not in ("STUNDEN", "GEHALT"):
            raise ValidationError({"anrechenbar_begruendung": "Bitte die fachliche Grundlage der Anrechenbarkeit "
                                                              "angeben."})
        if self.kategorie not in self.ZUSCHLAEGE and self.zuschlag_prozent:
            raise ValidationError({"zuschlag_prozent": "Ein Prozentsatz ist nur bei Zuschlägen zulässig."})


class Exportprofil(models.Model):
    class Format(models.TextChoices):
        CSV = "CSV", "CSV (Semikolon, eine Zeile je Bewegung)"
        LODAS = "LODAS", "DATEV-LODAS-ähnliche ASCII-Importdatei (Bewegungsdaten)"

    class Kodierung(models.TextChoices):
        UTF8_BOM = "utf-8-sig", "UTF-8 mit BOM"
        UTF8 = "utf-8", "UTF-8"
        CP1252 = "cp1252", "Windows-1252 (ANSI)"

    bezeichnung = models.CharField("Bezeichnung", max_length=100, unique=True)
    format = models.CharField("Format", max_length=6, choices=Format.choices, default=Format.CSV)
    empfaenger = models.CharField("Empfänger", max_length=200, blank=True,
                                  help_text="z. B. Steuerbüro oder Lohnabrechnungsdienst (nur zur Dokumentation).")
    trennzeichen = models.CharField("Feldtrennzeichen", max_length=1, default=";")
    dezimalkomma = models.BooleanField("Dezimalkomma", default=True)
    kodierung = models.CharField("Zeichenkodierung", max_length=10, choices=Kodierung.choices,
                                 default=Kodierung.UTF8_BOM)
    beraternummer = models.CharField("Beraternummer", max_length=10, blank=True, help_text="Nur LODAS.")
    mandantennummer = models.CharField("Mandantennummer", max_length=10, blank=True, help_text="Nur LODAS.")
    bs_stunden = models.CharField("Bearbeitungsschlüssel Stunden", max_length=4, default="1",
                                  help_text="Nur LODAS – Werte mit dem Lohnbüro abstimmen.")
    bs_tage = models.CharField("Bearbeitungsschlüssel Tage", max_length=4, default="2", help_text="Nur LODAS.")
    bs_betrag = models.CharField("Bearbeitungsschlüssel Betrag", max_length=4, default="4", help_text="Nur LODAS.")
    mit_kostenstelle = models.BooleanField("Kostenstelle übergeben", default=True)
    aktiv = models.BooleanField("Aktiv", default=True)
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)

    class Meta:
        verbose_name = "Exportprofil"
        verbose_name_plural = "Exportprofile (Übergabeformate)"
        ordering = ["bezeichnung"]

    def __str__(self):
        return f"{self.bezeichnung} ({self.get_format_display()})"

    def clean(self):
        if self.trennzeichen in ('"', ",", ".") or self.trennzeichen.isalnum():
            raise ValidationError({"trennzeichen": "Bitte „;“, „|“ oder ein Tabulatorzeichen verwenden."})


class Erfassung(models.Model):
    """Manuell erfasste Bewegung eines Monats (z. B. Prämie, Erschwerniszulage, Korrektur eines Vormonats)."""

    monat = models.DateField("Monat", help_text="Erster Tag des Abrechnungsmonats.")
    mitarbeiter = models.ForeignKey("stammdaten.Mitarbeiter", on_delete=models.PROTECT, related_name="lohnerfassungen",
                                    verbose_name="Mitarbeiter")
    lohnart = models.ForeignKey(Lohnart, on_delete=models.PROTECT, related_name="erfassungen", verbose_name="Lohnart",
                                limit_choices_to={"kategorie": "PRAEMIE"})
    menge = models.DecimalField("Menge", max_digits=9, decimal_places=2, default=0)
    betrag = models.DecimalField("Betrag (€)", max_digits=10, decimal_places=2, null=True, blank=True)
    bemerkung = models.CharField("Begründung / Beleg", max_length=300)
    erfasst_am = models.DateTimeField("Erfasst am", default=timezone.now)
    erfasst_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        verbose_name = "Manuelle Bewegung"
        verbose_name_plural = "Manuelle Bewegungen (Prämien, Zulagen)"
        ordering = ["-monat", "mitarbeiter__personalnummer", "pk"]

    def __str__(self):
        return f"{self.monat:%m/%Y} {self.mitarbeiter}: {self.lohnart.bezeichnung}"


ERFASSUNGSFELDER = ["monat", "mitarbeiter", "lohnart", "menge", "betrag", "bemerkung"]


# ------------------------------------------------------------------ Lohnperiode und Ergebnisse

class Lohnperiode(models.Model):
    class Status(models.TextChoices):
        OFFEN = "OFFEN", "Offen"
        ERMITTELT = "ERMITTELT", "Ermittelt"
        GEPRUEFT = "GEPRUEFT", "Geprüft"
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"
        ERSETZT = "ERSETZT", "Ersetzt (Korrekturversion)"

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    monat = models.DateField("Monat", help_text="Erster Tag des Abrechnungsmonats.")
    version = models.PositiveSmallIntegerField("Version", default=1)
    vorgaenger = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="nachfolger", verbose_name="Korrigiert Periode")
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.OFFEN)
    korrekturgrund = models.CharField("Grund der Korrektur", max_length=300, blank=True)
    bemerkung = models.TextField("Bemerkung", blank=True)
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    ermittelt_am = models.DateTimeField("Ermittelt am", null=True, blank=True)
    ermittelt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    geprueft_am = models.DateTimeField("Geprüft am", null=True, blank=True)
    geprueft_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    freigegeben_am = models.DateTimeField("Freigegeben am", null=True, blank=True)
    freigegeben_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    ersetzt_am = models.DateTimeField("Ersetzt am", null=True, blank=True)
    pruefsumme = models.CharField("Prüfsumme", max_length=64, blank=True)

    class Meta:
        verbose_name = "Lohnperiode"
        verbose_name_plural = "Lohnperioden"
        ordering = ["-monat", "-version"]
        constraints = [
            models.UniqueConstraint(fields=["monat", "version"], name="lohnvorbereitung_periode_monat_version"),
            models.CheckConstraint(condition=Q(status__in=["OFFEN", "ERMITTELT", "GEPRUEFT"]) | ~Q(pruefsumme=""),
                                   name="lohnvorbereitung_periode_freigabe_vollstaendig"),
        ]

    def __str__(self):
        return f"{self.nummer} {self.monat:%m/%Y} (V{self.version})"

    @property
    def bearbeitbar(self):
        return self.status in (self.Status.OFFEN, self.Status.ERMITTELT, self.Status.GEPRUEFT)

    @property
    def bis(self):
        from calendar import monthrange

        return self.monat.replace(day=monthrange(self.monat.year, self.monat.month)[1])


class Lohnposition(models.Model):
    class Quelle(models.TextChoices):
        ZEITERFASSUNG = "ZEIT", "Zeiterfassung (Anwesenheiten)"
        VERTRAG = "VERTRAG", "Vertragsstand (Personalakte)"
        AKKORD = "AKKORD", "Akkordauswertung (Stempelungen)"
        ABWESENHEIT = "ABW", "Genehmigte Abwesenheiten (Schichtplanung)"
        MANUELL = "MANUELL", "Manuelle Erfassung"

    periode = models.ForeignKey(Lohnperiode, on_delete=models.CASCADE, related_name="positionen")
    mitarbeiter = models.ForeignKey("stammdaten.Mitarbeiter", on_delete=models.PROTECT, related_name="+")
    lohnart = models.ForeignKey(Lohnart, on_delete=models.PROTECT, related_name="+")
    # Momentaufnahme der Lohnart-Regel bei der Ermittlung (spätere Änderungen der Lohnart wirken nicht zurück)
    lohnart_schluessel = models.CharField("Lohnartennummer", max_length=10, blank=True)
    lohnart_bezeichnung = models.CharField("Lohnart", max_length=100)
    kategorie = models.CharField("Kategorie", max_length=10, choices=Lohnart.Kategorie.choices)
    einheit = models.CharField("Einheit", max_length=4, choices=Lohnart.Einheit.choices)
    anrechenbar = models.BooleanField("Auf Mindestlohn angerechnet", default=False)
    menge = models.DecimalField("Menge", max_digits=9, decimal_places=2, default=0)
    satz = models.DecimalField("Satz (€)", max_digits=9, decimal_places=4, null=True, blank=True)
    betrag = models.DecimalField("Betrag (€)", max_digits=10, decimal_places=2, null=True, blank=True)
    kostenstelle = models.CharField("Kostenstelle", max_length=20, blank=True)
    quelle = models.CharField("Quelle", max_length=8, choices=Quelle.choices)
    erlaeuterung = models.CharField("Erläuterung", max_length=300, blank=True)

    class Meta:
        verbose_name = "Lohnposition"
        verbose_name_plural = "Lohnpositionen"
        ordering = ["mitarbeiter__personalnummer", "lohnart_schluessel", "pk"]
        indexes = [models.Index(fields=["periode", "mitarbeiter"], name="lohnposition_periode_ma")]

    def __str__(self):
        return f"{self.mitarbeiter}: {self.lohnart_bezeichnung} {self.menge}"

    @property
    def uebergabewert(self):
        return self.betrag if self.einheit == Lohnart.Einheit.EURO else self.menge


class Personenergebnis(models.Model):
    class Status(models.TextChoices):
        OK = "OK", "In Ordnung"
        HINWEIS = "HINWEIS", "Hinweis"
        VERSTOSS = "VERSTOSS", "Mindestlohn unterschritten"
        AUSGENOMMEN = "AUSGENOMMEN", "Mindestlohn gilt ggf. nicht"

    periode = models.ForeignKey(Lohnperiode, on_delete=models.CASCADE, related_name="ergebnisse")
    mitarbeiter = models.ForeignKey("stammdaten.Mitarbeiter", on_delete=models.PROTECT, related_name="+")
    beschaeftigungsart = models.CharField("Beschäftigungsart", max_length=30, blank=True)
    entgeltart = models.CharField("Entgeltart", max_length=30, blank=True)
    stunden = models.DecimalField("Tatsächliche Arbeitsstunden", max_digits=8, decimal_places=2, default=0)
    stunden_quelle = models.CharField("Herkunft der Stunden", max_length=100, blank=True)
    akkord_stunden = models.DecimalField("davon im Akkord", max_digits=8, decimal_places=2, default=0)
    entgelt_gesamt = models.DecimalField("Entgelt gesamt (€)", max_digits=10, decimal_places=2, default=0)
    entgelt_anrechenbar = models.DecimalField("Anrechenbares Entgelt (€)", max_digits=10, decimal_places=2, default=0)
    mindestlohn_soll = models.DecimalField("Mindestlohn-Soll (€)", max_digits=10, decimal_places=2, default=0)
    mindestlohnsatz = models.CharField("Angewandte Regelstände", max_length=200, blank=True)
    stundenlohn_effektiv = models.DecimalField("Effektiver Stundenlohn (€/h)", max_digits=8, decimal_places=2,
                                               null=True, blank=True)
    differenz = models.DecimalField("Differenz zum Mindestlohn (€)", max_digits=10, decimal_places=2, default=0,
                                    help_text="Negativ = Aufstockung nötig.")
    status = models.CharField("Ergebnis", max_length=12, choices=Status.choices, default=Status.OK)
    hinweise = models.JSONField("Hinweise", default=list, blank=True)
    tage = models.JSONField("Stunden je Tag", default=list, blank=True)
    vermerk = models.CharField("Klärungsvermerk", max_length=500, blank=True)

    class Meta:
        verbose_name = "Prüfergebnis je Person"
        verbose_name_plural = "Prüfergebnisse je Person"
        ordering = ["mitarbeiter__personalnummer"]
        constraints = [models.UniqueConstraint(fields=["periode", "mitarbeiter"],
                                               name="lohnvorbereitung_ergebnis_eindeutig")]

    def __str__(self):
        return f"{self.periode.nummer} {self.mitarbeiter}: {self.get_status_display()}"


class Uebergabe(models.Model):
    nummer = models.CharField("Nummer", max_length=30, unique=True)
    periode = models.ForeignKey(Lohnperiode, on_delete=models.PROTECT, related_name="uebergaben")
    profil = models.ForeignKey(Exportprofil, on_delete=models.PROTECT, related_name="uebergaben")
    format = models.CharField("Format", max_length=6, choices=Exportprofil.Format.choices)
    profil_daten = models.JSONField("Profileinstellungen bei der Übergabe", default=dict)
    datei = models.FileField("Exportdatei", upload_to="uebergaben/%Y/", storage=_speicher, max_length=255)
    dateiname = models.CharField("Dateiname", max_length=150)
    sha256 = models.CharField("SHA-256", max_length=64)
    groesse = models.PositiveIntegerField("Größe (Byte)", default=0)
    zeilen = models.PositiveIntegerField("Übergebene Bewegungen", default=0)
    nicht_uebergeben = models.PositiveIntegerField("Nicht übergebene Positionen (ohne Lohnartennummer)", default=0)
    bestaetigung = models.CharField("Bestätigung", max_length=300)
    freigegeben_am = models.DateTimeField("Freigegeben am", default=timezone.now)
    freigegeben_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    freigegeben_von_name = models.CharField("Freigegeben von", max_length=150)

    class Meta:
        verbose_name = "Übergabe"
        verbose_name_plural = "Übergaben an das Lohnbüro"
        ordering = ["-freigegeben_am", "-pk"]

    def __str__(self):
        return f"{self.nummer} ({self.periode.nummer})"

    def save(self, *args, **kwargs):
        if self.pk:
            raise LohnFehler("Übergaben sind unveränderlich archiviert.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise LohnFehler("Übergaben sind unveränderlich archiviert.")


# ------------------------------------------------------------------ Protokoll (Hash-Kette)

class Lohnprotokoll(models.Model):
    class Aktion(models.TextChoices):
        PERIODE_ANGELEGT = "PERIODE_ANGELEGT", "Periode angelegt"
        ERMITTELT = "ERMITTELT", "Daten ermittelt"
        VERMERK = "VERMERK", "Klärungsvermerk erfasst"
        GEPRUEFT = "GEPRUEFT", "Prüfung abgeschlossen"
        FREIGEGEBEN = "FREIGEGEBEN", "Periode freigegeben"
        KORREKTUR = "KORREKTUR", "Korrekturversion angelegt"
        ERSETZT = "ERSETZT", "Periode durch Korrektur ersetzt"
        GELOESCHT = "GELOESCHT", "Offene Periode gelöscht"
        UEBERGABE = "UEBERGABE", "Übergabe freigegeben und archiviert"
        DOWNLOAD = "DOWNLOAD", "Exportdatei abgerufen"
        MINDESTLOHN = "MINDESTLOHN", "Mindestlohnsatz erfasst/freigegeben/gelöscht"
        LOHNART = "LOHNART", "Lohnart geändert/freigegeben"
        ERFASSUNG = "ERFASSUNG", "Manuelle Bewegung erfasst/gelöscht"
        ABWEICHUNG = "ABWEICHUNG", "Abgleich mit aktuellen Quelldaten"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now, db_index=True)
    # DO_NOTHING ohne Datenbank-Fremdschlüssel: das Protokoll überdauert gelöschte offene Perioden
    periode = models.ForeignKey(Lohnperiode, null=True, blank=True, on_delete=models.DO_NOTHING, related_name="+",
                                db_constraint=False, verbose_name="Periode")
    aktion = models.CharField("Aktion", max_length=20, choices=Aktion.choices)
    objekt = models.CharField("Objekt", max_length=60, blank=True)
    daten = models.JSONField("Daten", default=dict, blank=True)
    grund = models.CharField("Grund", max_length=300, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    benutzername = models.CharField("Benutzername", max_length=150, blank=True)
    vorgaenger_pruefsumme = models.CharField("Prüfsumme Vorgänger", max_length=64, blank=True)
    pruefsumme = models.CharField("Prüfsumme", max_length=64)

    class Meta:
        verbose_name = "Lohnprotokoll"
        verbose_name_plural = "Lohnprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M} {self.get_aktion_display()}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise LohnFehler("Das Lohnprotokoll ist unveränderlich.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise LohnFehler("Das Lohnprotokoll ist unveränderlich.")
