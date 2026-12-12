"""Prüfmittel & Qualitätsdokumentation (P5 Feature E6).

* ``Pruefmittel`` – Mess- und Prüfmittel mit Kalibrierintervall (Monate) und Warnvorlauf; die nächste Fälligkeit
  ergibt sich aus der letzten erfolgreichen Kalibrierung. Überfällige Prüfmittel sperrt der Job
  ``pruefmittel.faelligkeit``; eine Kalibrierung „nicht i. O." sperrt sofort.
* ``Kalibrierung`` – Kalibriernachweis (Datum, Ergebnis, Messwerte, Dienstleister, Zertifikat) mit SHA-256,
  per Trigger unveränderbar und nicht löschbar.
* ``AchtDReport`` – 8D-Report (D1–D8) mit Statuskette, verknüpft mit einer Lieferantenreklamation
  (``qualitaet.Abweichung``) und/oder Kundenreklamation (``rma.Rueckgabe``); abgeschlossen bzw. storniert
  unveränderbar.
* ``Erstmusterbericht`` (+ ``EmpbMerkmal``) – Erstmusterprüfbericht mit Merkmalen (Soll/Toleranz/Ist, Prüfmittel)
  und Entscheidung freigegeben / bedingt freigegeben / abgelehnt; abgeschlossen unveränderbar.
* ``PMProtokoll`` – unveränderliches Protokoll aller Aktionen.
"""
import hashlib
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


def sha256(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


class PMFehler(Exception):
    """Fachfehler (Status, Pflichtangaben, Plausibilität) mit deutscher Meldung."""


class _Nachweis(models.Model):
    nachweis = models.TextField("Nachweis", blank=True)
    nachweis_pruefsumme = models.CharField("Prüfsumme (SHA-256)", max_length=64, blank=True)

    class Meta:
        abstract = True

    @property
    def nachweis_ok(self):
        if not self.nachweis_pruefsumme:
            return None
        return sha256(self.nachweis) == self.nachweis_pruefsumme


# ------------------------------------------------------------------ Prüfmittel

class Pruefmittel(models.Model):
    class Art(models.TextChoices):
        MESSMITTEL = "MESSMITTEL", "Messmittel (Messschieber, Bügelmessschraube …)"
        LEHRE = "LEHRE", "Lehre / Normal"
        PRUEFGERAET = "PRUEFGERAET", "Prüfgerät / Prüfstand"
        MESSMASCHINE = "MESSMASCHINE", "Koordinatenmessgerät"
        SONSTIG = "SONSTIG", "Sonstiges"

    class Status(models.TextChoices):
        AKTIV = "AKTIV", "Aktiv"
        GESPERRT = "GESPERRT", "Gesperrt"
        AUSGEMUSTERT = "AUSGEMUSTERT", "Ausgemustert"

    nummer = models.CharField("Prüfmittelnummer", max_length=30, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=150)
    art = models.CharField("Art", max_length=12, choices=Art.choices, default=Art.MESSMITTEL)
    hersteller = models.CharField("Hersteller", max_length=100, blank=True)
    typ = models.CharField("Typ / Modell", max_length=100, blank=True)
    seriennummer = models.CharField("Seriennummer", max_length=60, blank=True)
    messbereich = models.CharField("Messbereich / Genauigkeit", max_length=100, blank=True)
    standort = models.CharField("Standort", max_length=100, blank=True)
    verantwortlich = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                       verbose_name="Verantwortlich")
    intervall_monate = models.PositiveSmallIntegerField("Kalibrierintervall (Monate)", default=12)
    warn_tage = models.PositiveSmallIntegerField("Warnung (Tage vor Fälligkeit)", default=30)
    extern = models.BooleanField("Externe Kalibrierung", default=False,
                                 help_text="Kalibrierung durch einen akkreditierten Dienstleister (DAkkS).")
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.AKTIV)
    sperrgrund = models.CharField("Sperrgrund", max_length=300, blank=True)
    letzte_kalibrierung = models.DateField("Letzte Kalibrierung", null=True, blank=True)
    naechste_faelligkeit = models.DateField("Nächste Kalibrierung fällig", null=True, blank=True,
                                            help_text="Ohne Kalibrierung: erste Fälligkeit (leer = sofort fällig).")
    bemerkung = models.TextField("Bemerkung", blank=True)
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Prüfmittel"
        verbose_name_plural = "Prüfmittel"
        ordering = ["nummer"]
        constraints = [models.CheckConstraint(condition=Q(intervall_monate__gte=1), name="pm_intervall_min")]
        indexes = [models.Index(fields=["status", "naechste_faelligkeit"], name="pm_status_faellig")]

    def __str__(self):
        return f"{self.nummer} {self.bezeichnung}"

    def ampel(self, heute=None):
        """``ausgemustert`` · ``gesperrt`` · ``ueberfaellig`` · ``bald`` · ``ok``."""
        heute = heute or timezone.localdate()
        if self.status == self.Status.AUSGEMUSTERT:
            return "ausgemustert"
        if self.status == self.Status.GESPERRT:
            return "gesperrt"
        if self.naechste_faelligkeit is None or self.naechste_faelligkeit < heute:
            return "ueberfaellig"
        if self.naechste_faelligkeit <= heute + timedelta(days=self.warn_tage):
            return "bald"
        return "ok"

    @property
    def ampel_heute(self):
        return self.ampel()

    def verwendbar(self, heute=None):
        return self.ampel(heute) in ("ok", "bald")


class Kalibrierung(_Nachweis):
    class Ergebnis(models.TextChoices):
        IO = "IO", "i. O."
        IO_JUSTIERT = "IO_JUSTIERT", "i. O. nach Justierung"
        NIO = "NIO", "nicht i. O."

    nummer = models.CharField("Nachweisnummer", max_length=30, unique=True)
    pruefmittel = models.ForeignKey(Pruefmittel, on_delete=models.PROTECT, related_name="kalibrierungen")
    datum = models.DateField("Kalibriert am")
    ergebnis = models.CharField("Ergebnis", max_length=11, choices=Ergebnis.choices)
    durchgefuehrt_von = models.CharField("Durchgeführt von (Name / Dienstleister)", max_length=150)
    zertifikat_nr = models.CharField("Zertifikat-/Kalibrierschein-Nr.", max_length=80, blank=True)
    normal = models.CharField("Verwendetes Normal / Referenz", max_length=150, blank=True)
    messwerte = models.TextField("Messwerte / Abweichungen", blank=True)
    bemerkung = models.TextField("Bemerkung", blank=True)
    naechste_faelligkeit = models.DateField("Nächste Fälligkeit", null=True, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                 verbose_name="Erfasst von")
    erfasst_am = models.DateTimeField("Erfasst am", default=timezone.now)

    class Meta:
        verbose_name = "Kalibriernachweis"
        verbose_name_plural = "Kalibriernachweise"
        ordering = ["-datum", "-pk"]

    def __str__(self):
        return f"{self.nummer} {self.pruefmittel.nummer} {self.datum:%d.%m.%Y}"

    @property
    def bestanden(self):
        return self.ergebnis != self.Ergebnis.NIO


# ------------------------------------------------------------------ 8D-Report

class AchtDReport(_Nachweis):
    class Art(models.TextChoices):
        KUNDE = "KUNDE", "Kundenreklamation"
        LIEFERANT = "LIEFERANT", "Lieferantenreklamation"
        INTERN = "INTERN", "Interner Fehler"

    class Status(models.TextChoices):
        D2 = "D2", "D1/D2 Team & Problembeschreibung"
        D3 = "D3", "D3 Sofortmaßnahmen"
        D4 = "D4", "D4 Ursachenanalyse"
        D5 = "D5", "D5/D6 Abstellmaßnahmen & Umsetzung"
        D7 = "D7", "D7 Vorbeugung"
        D8 = "D8", "D8 Abschluss vorbereiten"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Abgeschlossen"
        STORNIERT = "STORNIERT", "Storniert"

    KETTE = ["D2", "D3", "D4", "D5", "D7", "D8"]
    # Pflichtfelder, die beim Verlassen einer Stufe gefüllt sein müssen
    PFLICHT = {"D2": ("d1_team", "d2_problem"), "D3": ("d3_sofort",), "D4": ("d4_ursache",),
               "D5": ("d5_massnahmen", "d6_umsetzung"), "D7": ("d7_vorbeugung",), "D8": ("d8_abschluss",)}
    OFFENE_STATI = tuple(KETTE)

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    titel = models.CharField("Titel", max_length=200)
    art = models.CharField("Art", max_length=9, choices=Art.choices, default=Art.KUNDE)
    status = models.CharField("Status", max_length=13, choices=Status.choices, default=Status.D2)
    abweichung = models.ForeignKey("qualitaet.Abweichung", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="achtd_reports", verbose_name="Lieferantenreklamation")
    rueckgabe = models.ForeignKey("rma.Rueckgabe", null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="achtd_reports", verbose_name="Kundenreklamation (RMA)")
    partner = models.ForeignKey("stammdaten.Geschaeftspartner", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="+", verbose_name="Kunde / Lieferant")
    artikel = models.ForeignKey("stammdaten.Artikel", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="+", verbose_name="Artikel")
    referenz = models.CharField("Referenz des Kunden/Lieferanten", max_length=80, blank=True)
    teamleiter = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                   verbose_name="Teamleiter")
    eroeffnet_am = models.DateField("Eröffnet am", default=timezone.localdate)
    zieltermin = models.DateField("Zieltermin", null=True, blank=True)
    d1_team = models.TextField("D1 Team", blank=True, help_text="Teammitglieder mit Funktion (eine Person je Zeile).")
    d2_problem = models.TextField("D2 Problembeschreibung", blank=True,
                                  help_text="Was, wo, wann, wie viele? (5W2H / Ist–Ist-nicht)")
    d3_sofort = models.TextField("D3 Sofortmaßnahmen", blank=True,
                                 help_text="Eindämmung: Sperrung, Sortierung, Nacharbeit – mit Wirksamkeit.")
    d4_ursache = models.TextField("D4 Grundursache", blank=True,
                                  help_text="Ursache für Entstehen und Nichtentdecken (z. B. Ishikawa, 5×Warum).")
    d5_massnahmen = models.TextField("D5 Geplante Abstellmaßnahmen", blank=True)
    d6_umsetzung = models.TextField("D6 Umsetzung & Wirksamkeitsnachweis", blank=True)
    d7_vorbeugung = models.TextField("D7 Vorbeugemaßnahmen", blank=True,
                                     help_text="Übertragung auf ähnliche Produkte/Prozesse, FMEA, Lessons Learned.")
    d8_abschluss = models.TextField("D8 Abschluss / Würdigung des Teams", blank=True)
    abgeschlossen_am = models.DateField("Abgeschlossen am", null=True, blank=True)
    abgeschlossen_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name="+", verbose_name="Abgeschlossen von")
    stornogrund = models.CharField("Stornogrund", max_length=300, blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)

    class Meta:
        verbose_name = "8D-Report"
        verbose_name_plural = "8D-Reports"
        ordering = ["-eroeffnet_am", "-pk"]
        indexes = [models.Index(fields=["status"], name="pm_8d_status")]

    def __str__(self):
        return f"{self.nummer} {self.titel}"

    @property
    def ist_offen(self):
        return self.status in self.OFFENE_STATI

    @property
    def stufe_index(self):
        return self.KETTE.index(self.status) if self.status in self.KETTE else len(self.KETTE)

    def fehlende_pflichtfelder(self, bis_status=None):
        """Leere Pflichtfelder aller Stufen bis einschließlich ``bis_status`` (Standard: aktuelle Stufe)."""
        bis = self.KETTE.index(bis_status or self.status)
        fehlend = []
        for stufe in self.KETTE[:bis + 1]:
            for feld in self.PFLICHT[stufe]:
                if not (getattr(self, feld) or "").strip():
                    fehlend.append(self._meta.get_field(feld).verbose_name)
        return fehlend


# ------------------------------------------------------------------ Erstmusterprüfbericht

class Erstmusterbericht(_Nachweis):
    class Richtung(models.TextChoices):
        LIEFERANT = "LIEFERANT", "Wareneingang – Erstmuster des Lieferanten"
        KUNDE = "KUNDE", "Bemusterung an den Kunden"

    class Anlass(models.TextChoices):
        NEUTEIL = "NEUTEIL", "Neuteil"
        AENDERUNG = "AENDERUNG", "Produkt-/Zeichnungsänderung"
        LIEFERANT = "LIEFERANT", "Lieferanten- oder Standortwechsel"
        VERFAHREN = "VERFAHREN", "Verfahrens-/Werkzeugänderung"
        UNTERBRECHUNG = "UNTERBRECHUNG", "Lieferunterbrechung > 12 Monate"
        SONSTIG = "SONSTIG", "Sonstiges"

    class Status(models.TextChoices):
        OFFEN = "OFFEN", "In Prüfung"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Abgeschlossen"
        STORNIERT = "STORNIERT", "Storniert"

    class Entscheidung(models.TextChoices):
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"
        BEDINGT = "BEDINGT", "Bedingt freigegeben"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt – Nachbemusterung"

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    artikel = models.ForeignKey("stammdaten.Artikel", on_delete=models.PROTECT, related_name="+",
                                verbose_name="Artikel")
    richtung = models.CharField("Richtung", max_length=9, choices=Richtung.choices, default=Richtung.LIEFERANT)
    partner = models.ForeignKey("stammdaten.Geschaeftspartner", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="+", verbose_name="Lieferant / Kunde")
    anlass = models.CharField("Anlass", max_length=13, choices=Anlass.choices, default=Anlass.NEUTEIL)
    zeichnung = models.CharField("Zeichnungsnummer", max_length=80, blank=True)
    zeichnung_index = models.CharField("Änderungsindex", max_length=20, blank=True)
    muster_menge = models.DecimalField("Anzahl Muster", max_digits=10, decimal_places=0, default=1)
    los = models.CharField("Los / Charge der Muster", max_length=60, blank=True)
    abweichung = models.ForeignKey("qualitaet.Abweichung", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="erstmusterberichte", verbose_name="Zugehörige Reklamation")
    pruefer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                verbose_name="Prüfer")
    pruef_datum = models.DateField("Prüfdatum", default=timezone.localdate)
    status = models.CharField("Status", max_length=13, choices=Status.choices, default=Status.OFFEN)
    entscheidung = models.CharField("Entscheidung", max_length=11, choices=Entscheidung.choices, blank=True)
    begruendung = models.TextField("Begründung / Auflagen", blank=True)
    bemerkung = models.TextField("Bemerkung", blank=True)
    abgeschlossen_am = models.DateField("Entschieden am", null=True, blank=True)
    abgeschlossen_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name="+", verbose_name="Entschieden von")
    stornogrund = models.CharField("Stornogrund", max_length=300, blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)

    class Meta:
        verbose_name = "Erstmusterprüfbericht"
        verbose_name_plural = "Erstmusterprüfberichte"
        ordering = ["-pruef_datum", "-pk"]
        constraints = [models.CheckConstraint(condition=Q(muster_menge__gte=1), name="pm_empb_muster_min")]
        indexes = [models.Index(fields=["status"], name="pm_empb_status")]

    def __str__(self):
        return f"{self.nummer} {self.artikel.artikelnummer}"

    @property
    def ist_offen(self):
        return self.status == self.Status.OFFEN


class EmpbMerkmal(models.Model):
    class Art(models.TextChoices):
        VARIABEL = "VARIABEL", "Messend (Soll/Toleranz)"
        ATTRIBUTIV = "ATTRIBUTIV", "Attributiv (i. O./n. i. O.)"

    class Ergebnis(models.TextChoices):
        OFFEN = "OFFEN", "Offen"
        IO = "IO", "i. O."
        NIO = "NIO", "n. i. O."

    bericht = models.ForeignKey(Erstmusterbericht, on_delete=models.CASCADE, related_name="merkmale")
    position = models.PositiveSmallIntegerField("Pos.")
    merkmal = models.CharField("Merkmal", max_length=200)
    art = models.CharField("Art", max_length=10, choices=Art.choices, default=Art.VARIABEL)
    sollwert = models.DecimalField("Sollwert", max_digits=14, decimal_places=4, null=True, blank=True)
    toleranz_unten = models.DecimalField("Toleranz unten", max_digits=14, decimal_places=4, null=True, blank=True,
                                         help_text="Abweichung nach unten, z. B. -0,05")
    toleranz_oben = models.DecimalField("Toleranz oben", max_digits=14, decimal_places=4, null=True, blank=True,
                                        help_text="Abweichung nach oben, z. B. 0,05")
    einheit = models.CharField("Einheit", max_length=20, blank=True)
    vorgabe = models.CharField("Vorgabe (attributiv)", max_length=200, blank=True)
    istwert = models.DecimalField("Istwert", max_digits=14, decimal_places=4, null=True, blank=True)
    befund = models.CharField("Befund", max_length=200, blank=True)
    pruefmittel = models.ForeignKey(Pruefmittel, null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="merkmale", verbose_name="Prüfmittel")
    ergebnis = models.CharField("Ergebnis", max_length=5, choices=Ergebnis.choices, default=Ergebnis.OFFEN)

    class Meta:
        verbose_name = "EMPB-Merkmal"
        verbose_name_plural = "EMPB-Merkmale"
        ordering = ["bericht", "position", "pk"]
        constraints = [models.UniqueConstraint(fields=["bericht", "position"], name="pm_merkmal_pos_eindeutig")]

    def __str__(self):
        return f"{self.position}. {self.merkmal}"

    @property
    def untergrenze(self):
        if self.sollwert is None:
            return None
        return self.sollwert + (self.toleranz_unten or 0)

    @property
    def obergrenze(self):
        if self.sollwert is None:
            return None
        return self.sollwert + (self.toleranz_oben or 0)


# ------------------------------------------------------------------ Protokoll

class PMProtokoll(models.Model):
    class Aktion(models.TextChoices):
        PRUEFMITTEL = "PRUEFMITTEL", "Prüfmittel gepflegt"
        KALIBRIERUNG = "KALIBRIERUNG", "Kalibrierung erfasst"
        GESPERRT = "GESPERRT", "Prüfmittel gesperrt"
        ENTSPERRT = "ENTSPERRT", "Prüfmittel entsperrt"
        AUSGEMUSTERT = "AUSGEMUSTERT", "Prüfmittel ausgemustert"
        FAELLIGKEIT = "FAELLIGKEIT", "Fälligkeitsprüfung"
        ACHTD = "ACHTD", "8D-Report bearbeitet"
        ACHTD_STATUS = "ACHTD_STATUS", "8D-Statuswechsel"
        ACHTD_ABSCHLUSS = "ACHTD_ABSCHL", "8D-Report abgeschlossen"
        EMPB = "EMPB", "EMPB bearbeitet"
        EMPB_ENTSCHEIDUNG = "EMPB_ENTSCH", "EMPB entschieden"
        STORNIERT = "STORNIERT", "Storniert"

    aktion = models.CharField("Aktion", max_length=12, choices=Aktion.choices)
    pruefmittel = models.ForeignKey(Pruefmittel, null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="protokoll")
    achtd = models.ForeignKey(AchtDReport, null=True, blank=True, on_delete=models.PROTECT, related_name="protokoll")
    empb = models.ForeignKey(Erstmusterbericht, null=True, blank=True, on_delete=models.PROTECT,
                             related_name="protokoll")
    bezug = models.CharField("Bezug", max_length=40, blank=True)
    text = models.CharField("Text", max_length=500, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)

    class Meta:
        verbose_name = "Prüfmittel-/QS-Protokoll"
        verbose_name_plural = "Prüfmittel-/QS-Protokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.bezug} {self.get_aktion_display()}"
