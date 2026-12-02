"""Datenmodell Zeiterfassungs-Compliance (P4 Feature 11).

* ``Betriebsvereinbarung`` – Rahmen für Auswertungen: Gültigkeit, aktivierte Funktionen, Mindestgruppengröße für
  anonymisierte Auswertungen und Aufbewahrungsfristen. In Kraft gesetzte Vereinbarungen sind unveränderlich
  (nur noch beenden); Änderungen erfolgen über eine neue Fassung.
* ``Pruefungslauf`` / ``Verstoss`` – Ergebnis der Arbeitszeitgesetz-Prüfung je Mitarbeiter, Tag und Regel.
* ``Zeitkorrektur`` – unveränderliches Korrekturprotokoll aller Korrekturen und Nachträge an Stempelungen und
  Anwesenheiten mit Vorher/Nachher und Hash-Kette (GoBD).
* ``Zugriff`` – Zugriffsprotokoll personenbezogener Auswertungen (wer, wann, wozu, wessen Daten).
* ``Loeschlauf`` – Nachweis jedes Löschlaufs (nur Anzahlen und Stichtage, keine personenbezogenen Daten).

Unveränderlichkeit auf Datenbankebene: Trigger in Migration 0002 (Löschen nur innerhalb eines Löschlaufs).
"""
from datetime import date

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


class ZeitFehler(Exception):
    """Fachlicher Fehler der Zeiterfassungs-Compliance (Meldung für den Benutzer)."""


class Betriebsvereinbarung(models.Model):
    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        AKTIV = "AKTIV", "In Kraft"
        BEENDET = "BEENDET", "Beendet"

    bezeichnung = models.CharField("Bezeichnung", max_length=200)
    aktenzeichen = models.CharField("Aktenzeichen / Fassung", max_length=60, blank=True)
    gueltig_ab = models.DateField("Gültig ab")
    gueltig_bis = models.DateField("Gültig bis", null=True, blank=True, help_text="Leer = unbefristet")
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.ENTWURF)
    # aktivierte Funktionen
    leistungsprofile = models.BooleanField(
        "Leistungsprofile zulässig", default=False,
        help_text="Leistungsgrad-Verlauf je Mitarbeiter darf ausgewertet werden (§ 87 Abs. 1 Nr. 6 BetrVG)")
    terminal_warnungen = models.BooleanField(
        "Warnungen am Terminal", default=True,
        help_text="Beim Kommen/Gehen auf unterschrittene Ruhezeit bzw. lange Arbeitszeit hinweisen")
    pausen_pauschal = models.BooleanField(
        "Feste Pausenregelung", default=False,
        help_text="Pausen werden nicht gestempelt, sondern laut Vereinbarung pauschal abgezogen (§ 4 ArbZG gilt "
                  "dann als eingehalten; die gesetzliche Mindestpause wird von der Anwesenheit abgezogen)")
    mindestgruppe = models.PositiveSmallIntegerField(
        "Mindestgruppengröße", default=5,
        help_text="Aggregierte Auswertungen zeigen Gruppen mit weniger Personen nicht an (Anonymisierung)")
    # Aufbewahrungsfristen in Monaten (0 = keine automatische Löschung)
    frist_anwesenheit = models.PositiveSmallIntegerField(
        "Aufbewahrung Anwesenheiten (Monate)", default=24,
        help_text="Kommen/Gehen-Zeiten; § 16 Abs. 2 ArbZG verlangt mindestens 24 Monate")
    frist_verstoesse = models.PositiveSmallIntegerField("Aufbewahrung Verstöße (Monate)", default=24)
    frist_zugriffe = models.PositiveSmallIntegerField("Aufbewahrung Zugriffsprotokoll (Monate)", default=24)
    frist_korrekturen = models.PositiveSmallIntegerField(
        "Aufbewahrung Korrekturprotokoll (Monate)", default=72,
        help_text="Lohnunterlagen: 6 Jahre (§ 257 HGB, § 147 AO)")
    bemerkung = models.TextField("Regelungsinhalt / Bemerkung", blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField("Angelegt am", auto_now_add=True)
    in_kraft_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                     verbose_name="In Kraft gesetzt von")
    in_kraft_am = models.DateTimeField("In Kraft gesetzt am", null=True, blank=True)
    beendet_am = models.DateTimeField("Beendet am", null=True, blank=True)

    FUNKTIONEN = ("leistungsprofile", "terminal_warnungen", "pausen_pauschal")
    FRISTEN = ("frist_anwesenheit", "frist_verstoesse", "frist_zugriffe", "frist_korrekturen")

    class Meta:
        verbose_name = "Betriebsvereinbarung"
        verbose_name_plural = "Betriebsvereinbarungen"
        ordering = ["-gueltig_ab", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["status"], condition=Q(status="AKTIV"),
                                    name="zeiterfassung_bv_eine_aktive"),
            models.CheckConstraint(condition=Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=models.F("gueltig_ab")),
                                   name="zeiterfassung_bv_zeitraum"),
            models.CheckConstraint(condition=Q(mindestgruppe__gte=2), name="zeiterfassung_bv_mindestgruppe"),
        ]

    def __str__(self):
        return f"{self.bezeichnung}{f' ({self.aktenzeichen})' if self.aktenzeichen else ''}"

    def clean(self):
        if self.gueltig_bis and self.gueltig_ab and self.gueltig_bis < self.gueltig_ab:
            raise ValidationError({"gueltig_bis": "Das Ende der Gültigkeit liegt vor dem Beginn."})
        if self.mindestgruppe is not None and self.mindestgruppe < 2:
            raise ValidationError({"mindestgruppe": "Die Mindestgruppengröße muss mindestens 2 betragen."})
        if self.frist_anwesenheit and self.frist_anwesenheit < 24:
            raise ValidationError({"frist_anwesenheit": "§ 16 Abs. 2 ArbZG verlangt mindestens 24 Monate "
                                                        "(0 = keine automatische Löschung)."})

    def gilt_am(self, tag=None):
        tag = tag or timezone.localdate()
        return self.status == self.Status.AKTIV and self.gueltig_ab <= tag and (
            self.gueltig_bis is None or tag <= self.gueltig_bis)

    @property
    def abgelaufen(self):
        return bool(self.status == self.Status.AKTIV and self.gueltig_bis and self.gueltig_bis < timezone.localdate())

    def save(self, *args, **kwargs):
        if self.pk:
            alt = Betriebsvereinbarung.objects.filter(pk=self.pk).values("status").first()
            if alt and alt["status"] != self.Status.ENTWURF and not getattr(self, "_statuswechsel", False):
                raise ZeitFehler("Eine in Kraft gesetzte oder beendete Betriebsvereinbarung ist unveränderlich – "
                                 "bitte eine neue Fassung anlegen.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        aktuell = Betriebsvereinbarung.objects.filter(pk=self.pk).values_list("status", flat=True).first()
        if self.status != self.Status.ENTWURF or (aktuell and aktuell != self.Status.ENTWURF):
            raise ZeitFehler("Nur Entwürfe können gelöscht werden.")
        return super().delete(*args, **kwargs)


class Regel(models.TextChoices):
    TAG_8 = "TAG_8", "Arbeitszeit über 8 Stunden"
    TAG_10 = "TAG_10", "Arbeitszeit über 10 Stunden"
    RUHEZEIT = "RUHEZEIT", "Ruhezeit unter 11 Stunden"
    PAUSE = "PAUSE", "Ruhepause zu kurz"
    BLOCK_6 = "BLOCK_6", "Mehr als 6 Stunden ohne Pause"
    SONNTAG = "SONNTAG", "Sonntagsarbeit"
    FEIERTAG = "FEIERTAG", "Feiertagsarbeit"


PARAGRAF = {Regel.TAG_8: "§ 3 Satz 2 ArbZG", Regel.TAG_10: "§ 3 ArbZG", Regel.RUHEZEIT: "§ 5 ArbZG",
            Regel.PAUSE: "§ 4 ArbZG", Regel.BLOCK_6: "§ 4 Satz 3 ArbZG", Regel.SONNTAG: "§ 9 ArbZG",
            Regel.FEIERTAG: "§ 9 ArbZG"}


class Pruefungslauf(models.Model):
    von = models.DateField("Zeitraum von")
    bis = models.DateField("Zeitraum bis")
    gestartet_am = models.DateTimeField("Gestartet am", default=timezone.now)
    gestartet_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    beendet_am = models.DateTimeField("Beendet am", null=True, blank=True)
    tage = models.PositiveIntegerField("Geprüfte Arbeitstage", default=0)
    neu = models.PositiveIntegerField("Neue Befunde", default=0)
    entfallen = models.PositiveIntegerField("Entfallene Befunde", default=0)

    class Meta:
        verbose_name = "ArbZG-Prüflauf"
        verbose_name_plural = "ArbZG-Prüfläufe"
        ordering = ["-gestartet_am", "-pk"]

    def __str__(self):
        return f"Prüfung {self.von:%d.%m.%Y}–{self.bis:%d.%m.%Y}"


class Verstoss(models.Model):
    class Schwere(models.TextChoices):
        WARNUNG = "WARNUNG", "Warnung"
        VERSTOSS = "VERSTOSS", "Verstoß"

    class Status(models.TextChoices):
        OFFEN = "OFFEN", "Offen"
        BEGRUENDET = "BEGRUENDET", "Begründet (Ausnahme)"
        ERLEDIGT = "ERLEDIGT", "Erledigt"

    mitarbeiter = models.ForeignKey("stammdaten.Mitarbeiter", on_delete=models.PROTECT, related_name="arbzg_befunde")
    datum = models.DateField("Arbeitstag")
    regel = models.CharField("Regel", max_length=10, choices=Regel.choices)
    schwere = models.CharField("Schwere", max_length=10, choices=Schwere.choices)
    wert = models.DecimalField("Ist-Wert (h)", max_digits=6, decimal_places=2, default=0)
    grenzwert = models.DecimalField("Grenzwert (h)", max_digits=6, decimal_places=2, default=0)
    text = models.CharField("Befund", max_length=300)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.OFFEN)
    stellungnahme = models.CharField("Stellungnahme", max_length=500, blank=True)
    bearbeitet_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    bearbeitet_am = models.DateTimeField("Bearbeitet am", null=True, blank=True)
    lauf = models.ForeignKey(Pruefungslauf, null=True, blank=True, on_delete=models.SET_NULL, related_name="befunde")
    erkannt_am = models.DateTimeField("Erkannt am", default=timezone.now)

    class Meta:
        verbose_name = "ArbZG-Befund"
        verbose_name_plural = "ArbZG-Befunde"
        ordering = ["-datum", "mitarbeiter_id", "regel"]
        constraints = [models.UniqueConstraint(fields=["mitarbeiter", "datum", "regel"],
                                               name="zeiterfassung_befund_eindeutig")]
        indexes = [models.Index(fields=["datum", "regel"], name="zeit_befund_datum_regel"),
                   models.Index(fields=["status", "datum"], name="zeit_befund_status_datum")]

    def __str__(self):
        return f"{self.datum:%d.%m.%Y} {self.get_regel_display()}"

    @property
    def paragraf(self):
        return PARAGRAF.get(self.regel, "")


class _Unveraenderlich(models.Model):
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.pk:
            raise ZeitFehler(f"{self._meta.verbose_name} ist unveränderlich.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ZeitFehler(f"{self._meta.verbose_name} ist unveränderlich (Löschung nur über den Löschlauf).")


class Zeitkorrektur(_Unveraenderlich):
    class Objekt(models.TextChoices):
        STEMPELUNG = "STEMPELUNG", "Auftragsstempelung"
        ANWESENHEIT = "ANWESENHEIT", "Anwesenheit (Kommen/Gehen)"

    class Aktion(models.TextChoices):
        KORREKTUR = "KORREKTUR", "Korrektur"
        NACHTRAG = "NACHTRAG", "Nachtrag"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now)
    objekt = models.CharField("Objekt", max_length=12, choices=Objekt.choices)
    objekt_id = models.BigIntegerField("Objekt-ID")
    aktion = models.CharField("Aktion", max_length=10, choices=Aktion.choices)
    mitarbeiter = models.ForeignKey("stammdaten.Mitarbeiter", on_delete=models.PROTECT, related_name="zeitkorrekturen")
    vorher = models.JSONField("Vorher", default=dict, blank=True)
    nachher = models.JSONField("Nachher", default=dict, blank=True)
    grund = models.CharField("Grund", max_length=300)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    benutzername = models.CharField("Benutzername", max_length=150, blank=True)
    vorgaenger_pruefsumme = models.CharField("Prüfsumme Vorgänger", max_length=64, blank=True)
    pruefsumme = models.CharField("Prüfsumme", max_length=64)

    class Meta:
        verbose_name = "Zeitkorrektur"
        verbose_name_plural = "Korrekturprotokoll Zeiterfassung"
        ordering = ["-zeitpunkt", "-pk"]
        indexes = [models.Index(fields=["mitarbeiter", "zeitpunkt"], name="zeit_korr_ma_zeit")]

    def __str__(self):
        return f"{timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M} {self.get_aktion_display()} {self.get_objekt_display()}"


class Zugriff(_Unveraenderlich):
    class Bereich(models.TextChoices):
        VERSTOESSE = "VERSTOESSE", "Verstoßliste (personenbezogen)"
        TAGESUEBERSICHT = "TAGE", "Tagesübersicht Mitarbeiter"
        KORREKTUREN = "KORREKTUREN", "Korrekturprotokoll"
        LEISTUNGSPROFIL = "LEISTUNG", "Leistungsprofil"
        AKKORD = "AKKORD", "Akkord-/Lohnauswertung"
        API = "API", "REST-API (personenbezogen)"

    class Zweck(models.TextChoices):
        ARBZG = "ARBZG", "Arbeitszeitkontrolle (§ 16, § 17 ArbZG)"
        LOHN = "LOHN", "Lohnabrechnung"
        KLAERUNG = "KLAERUNG", "Klärung / Korrektur von Zeitbuchungen"
        AUSKUNFT = "AUSKUNFT", "Auskunft an den Mitarbeiter (Art. 15 DSGVO)"
        LEISTUNG = "LEISTUNG", "Leistungsbeurteilung laut Betriebsvereinbarung"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now, db_index=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    benutzername = models.CharField("Benutzername", max_length=150)
    bereich = models.CharField("Bereich", max_length=12, choices=Bereich.choices)
    zweck = models.CharField("Zweck", max_length=10, choices=Zweck.choices)
    mitarbeiter = models.ForeignKey("stammdaten.Mitarbeiter", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+", verbose_name="Betroffener Mitarbeiter",
                                    help_text="Leer = mehrere/alle Mitarbeiter")
    parameter = models.JSONField("Parameter", default=dict, blank=True)

    class Meta:
        verbose_name = "Zugriff auf personenbezogene Zeitdaten"
        verbose_name_plural = "Zugriffsprotokoll Zeitdaten"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M} {self.benutzername} {self.get_bereich_display()}"


class Loeschlauf(_Unveraenderlich):
    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now)
    benutzername = models.CharField("Ausgelöst von", max_length=150)
    stichtage = models.JSONField("Stichtage", default=dict, blank=True)
    anzahl = models.JSONField("Gelöschte Datensätze", default=dict, blank=True)
    betriebsvereinbarung = models.CharField("Grundlage", max_length=250, blank=True)

    class Meta:
        verbose_name = "Löschlauf"
        verbose_name_plural = "Löschläufe"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"Löschlauf {timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M}"

    @property
    def summe(self):
        return sum(int(v) for v in self.anzahl.values())


def monate_zurueck(tag: date, monate: int) -> date:
    """Stichtag „heute minus N Monate" (Monatsende-sicher)."""
    jahr, monat = divmod(tag.year * 12 + tag.month - 1 - monate, 12)
    monat += 1
    import calendar

    return date(jahr, monat, min(tag.day, calendar.monthrange(jahr, monat)[1]))


# Aliase für drf-spectacular (ENUM_NAME_OVERRIDES braucht modulweite Namen)
BV_STATUS = Betriebsvereinbarung.Status
BEFUND_STATUS = Verstoss.Status
