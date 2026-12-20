"""Schichtübergabebuch (P6 A3): offene Punkte, Störungen und Besonderheiten strukturiert an die Folgeschicht übergeben.

* ``Schicht``             – Schichtdefinition mit Uhrzeiten (Früh/Spät/Nacht als Standard); Folgeschicht = nächste
  aktive Schicht in der Reihenfolge (zyklisch).
* ``Linienzuordnung``     – welche Benutzer welche Produktionslinien betreuen (Grundlage der Sichtbarkeit).
* ``Eintrag``             – ein Punkt des Schichtbuchs (logische Klammer über alle Versionen) mit Nummer aus dem
  Nummernkreis ``SCHICHTBUCH``, aktuellem Bearbeitungsstatus und aktueller Zuständigkeit.
* ``EintragVersion``      – Inhalt eines Eintrags. Nach der Freigabe unveränderlich (GoBD-analog, Datenbank-Trigger
  mit SHA-256-Prüfsumme); Korrekturen sind neue Versionen mit Verweis auf den Vorgänger.
* ``Verlauf``             – unveränderliches Protokoll je Eintrag (Freigabe, Korrektur, Status, Zuständigkeit,
  Kommentar, Lesebestätigung).
* ``Lesebestaetigung``    – „gelesen“ je Benutzer und freigegebener Version (nur, wenn angefordert).
* ``Uebergabe``           – Übergabe einer Schicht (je Linie oder linienübergreifend) an die Folgeschicht. Beim
  Abschluss werden die offenen und erledigten Punkte als ``UebergabePunkt`` festgeschrieben (Nummernkreis
  ``SCHICHTUEBERGABE``, Prüfsumme über den Inhalt); danach unveränderlich.
* ``UebergabeBestaetigung`` – Übernahme der Übergabe durch die Folgeschicht (je Benutzer, unveränderlich).

Personenbezogene Daten beschränken sich auf Ersteller, Zuständige und Lesebestätigungen, die für die
Nachvollziehbarkeit nötig sind. Auswertungen je Person (Anzahl, Dauer, Ranglisten) gibt es bewusst nicht.
"""
import hashlib
from datetime import datetime, timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL
TRENNER = "\x1f"  # Feldtrenner der Prüfsumme (identisch im Datenbank-Trigger: chr(31))


class SchichtbuchFehler(Exception):
    """Fachfehler mit deutscher Meldung."""


class Kategorie(models.TextChoices):
    STOERUNG = "STOERUNG", "Störung"
    MATERIAL = "MATERIAL", "Material"
    QUALITAET = "QUALITAET", "Qualität"
    AUFGABE = "AUFGABE", "Offene Aufgabe"
    INFO = "INFO", "Information"


class Schicht(models.Model):
    code = models.CharField("Code", max_length=10, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=50)
    beginn = models.TimeField("Beginn")
    ende = models.TimeField("Ende", help_text="Ende vor Beginn = Schicht endet am Folgetag (z. B. Nachtschicht).")
    reihenfolge = models.PositiveSmallIntegerField("Reihenfolge", default=1,
                                                   help_text="Bestimmt die Folgeschicht (nach der letzten folgt "
                                                             "wieder die erste).")
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Schicht"
        verbose_name_plural = "Schichten"
        ordering = ["reihenfolge", "beginn", "code"]
        constraints = [models.CheckConstraint(condition=~Q(beginn=models.F("ende")),
                                              name="schichtbuch_schicht_dauer")]

    def __str__(self):
        return f"{self.bezeichnung} ({self.beginn:%H:%M}–{self.ende:%H:%M})"

    @property
    def ueber_mitternacht(self):
        return self.ende < self.beginn

    def zeitraum(self, datum):
        """Beginn und Ende (zeitzonenbewusst) der Schicht, die am ``datum`` beginnt."""
        tz = timezone.get_current_timezone()
        start = timezone.make_aware(datetime.combine(datum, self.beginn), tz)
        ende = timezone.make_aware(datetime.combine(datum + timedelta(days=self.ueber_mitternacht), self.ende), tz)
        return start, ende


class Linienzuordnung(models.Model):
    benutzer = models.ForeignKey(BENUTZER, on_delete=models.CASCADE, related_name="schichtbuch_linien",
                                 verbose_name="Benutzer")
    linie = models.ForeignKey("hallenmonitor.Produktionslinie", on_delete=models.CASCADE,
                              related_name="schichtbuch_zuordnungen", verbose_name="Produktionslinie")

    class Meta:
        verbose_name = "Linienzuordnung"
        verbose_name_plural = "Linienzuordnungen"
        ordering = ["linie__code", "benutzer__username"]
        constraints = [models.UniqueConstraint(fields=["benutzer", "linie"], name="schichtbuch_zuordnung_eindeutig")]

    def __str__(self):
        return f"{self.benutzer.get_username()} → {self.linie.code}"


class Eintrag(models.Model):
    class Status(models.TextChoices):
        OFFEN = "OFFEN", "Offen"
        IN_ARBEIT = "IN_ARBEIT", "In Bearbeitung"
        ERLEDIGT = "ERLEDIGT", "Erledigt"

    nummer = models.CharField("Nummer", max_length=30, unique=True, null=True, blank=True,
                              help_text="Wird bei der ersten Freigabe aus dem Nummernkreis „SCHICHTBUCH“ vergeben.")
    status = models.CharField("Bearbeitungsstatus", max_length=10, choices=Status.choices, default=Status.OFFEN)
    verantwortlich = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                       verbose_name="Zuständig")
    erledigt_am = models.DateTimeField("Erledigt am", null=True, blank=True)
    aktuelle_version = models.ForeignKey("EintragVersion", null=True, blank=True, on_delete=models.PROTECT,
                                         related_name="+", verbose_name="Gültige Version")
    angelegt_am = models.DateTimeField("Angelegt am", default=timezone.now)
    angelegt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                     verbose_name="Angelegt von")
    freigegeben_am = models.DateTimeField("Erstmals freigegeben am", null=True, blank=True)

    class Meta:
        verbose_name = "Schichtbuch-Eintrag"
        verbose_name_plural = "Schichtbuch-Einträge"
        ordering = ["-freigegeben_am", "-pk"]
        indexes = [models.Index(fields=["status"], name="schichtbuch_eintrag_status")]

    def __str__(self):
        v = self.aktuelle_version
        return f"{self.nummer or 'Entwurf'} {v.titel if v else ''}".strip()

    @property
    def ist_freigegeben(self):
        return self.aktuelle_version_id is not None


class EintragVersion(models.Model):
    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"

    eintrag = models.ForeignKey(Eintrag, on_delete=models.CASCADE, related_name="versionen")
    version = models.PositiveIntegerField("Version", default=1)
    vorgaenger = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                   verbose_name="Vorgängerversion")
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.ENTWURF)
    kategorie = models.CharField("Kategorie", max_length=10, choices=Kategorie.choices)
    titel = models.CharField("Titel", max_length=150)
    text = models.TextField("Beschreibung", blank=True)
    datum = models.DateField("Schichtdatum", help_text="Tag, an dem die Schicht beginnt.")
    schicht = models.ForeignKey(Schicht, on_delete=models.PROTECT, related_name="+", verbose_name="Schicht")
    linie = models.ForeignKey("hallenmonitor.Produktionslinie", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="+", verbose_name="Produktionslinie")
    arbeitsplatz = models.ForeignKey("stammdaten.Arbeitsplatz", null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", verbose_name="Arbeitsplatz")
    fertigungsauftrag = models.ForeignKey("produktion.Fertigungsauftrag", null=True, blank=True,
                                          on_delete=models.PROTECT, related_name="+",
                                          verbose_name="Fertigungsauftrag")
    wartungsauftrag = models.ForeignKey("instandhaltung.Wartungsauftrag", null=True, blank=True,
                                        on_delete=models.PROTECT, related_name="+", verbose_name="Wartungsauftrag")
    stoermeldung = models.ForeignKey("instandhaltung.Stoermeldung", null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", verbose_name="Störmeldung")
    lesebestaetigung = models.BooleanField("Lesebestätigung anfordern", default=False,
                                           help_text="Folgeschicht und Zuständige bestätigen, dass sie den Punkt "
                                                     "gelesen haben.")
    korrekturgrund = models.CharField("Korrekturgrund", max_length=300, blank=True)
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                     verbose_name="Erstellt von")
    freigegeben_am = models.DateTimeField("Freigegeben am", null=True, blank=True)
    freigegeben_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                        verbose_name="Freigegeben von")
    pruefsumme = models.CharField("Prüfsumme (SHA-256)", max_length=64, blank=True)

    class Meta:
        verbose_name = "Eintragsversion"
        verbose_name_plural = "Eintragsversionen"
        ordering = ["eintrag", "-version"]
        constraints = [
            models.UniqueConstraint(fields=["eintrag", "version"], name="schichtbuch_version_eindeutig"),
            # höchstens ein offener Entwurf (Erfassung oder Korrektur) je Eintrag
            models.UniqueConstraint(fields=["eintrag"], condition=Q(status="ENTWURF"),
                                    name="schichtbuch_ein_entwurf"),
        ]

    def __str__(self):
        return f"{self.eintrag.nummer or 'Entwurf'} v{self.version} {self.titel}"

    @property
    def ist_freigegeben(self):
        return self.status == self.Status.FREIGEGEBEN

    def pruefsumme_berechnen(self):
        """SHA-256 über alle Inhaltsfelder – muss exakt dem Ausdruck im Trigger ``schichtbuch_version_gobd`` entsprechen."""
        def t(wert):
            return "" if wert is None else str(wert)

        teile = [t(self.eintrag_id), t(self.version), t(self.vorgaenger_id), self.kategorie, self.titel, self.text,
                 self.datum.isoformat() if self.datum else "", t(self.schicht_id), t(self.linie_id),
                 t(self.arbeitsplatz_id), t(self.fertigungsauftrag_id), t(self.wartungsauftrag_id),
                 t(self.stoermeldung_id), "1" if self.lesebestaetigung else "0", self.korrekturgrund,
                 t(self.erstellt_von_id)]
        return hashlib.sha256(TRENNER.join(teile).encode("utf-8")).hexdigest()

    def save(self, *args, **kwargs):
        if self.pk and EintragVersion.objects.filter(pk=self.pk, status=self.Status.FREIGEGEBEN).exists():
            raise SchichtbuchFehler("Freigegebene Einträge sind unveränderlich – bitte eine Korrektur anlegen.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.ist_freigegeben:
            raise SchichtbuchFehler("Freigegebene Einträge können nicht gelöscht werden.")
        return super().delete(*args, **kwargs)


class Verlauf(models.Model):
    class Art(models.TextChoices):
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"
        KORRIGIERT = "KORRIGIERT", "Korrigiert (neue Version)"
        STATUS = "STATUS", "Status geändert"
        ZUSTAENDIG = "ZUSTAENDIG", "Zuständigkeit geändert"
        KOMMENTAR = "KOMMENTAR", "Kommentar"
        GELESEN = "GELESEN", "Gelesen"

    eintrag = models.ForeignKey(Eintrag, on_delete=models.PROTECT, related_name="verlauf")
    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                 verbose_name="Benutzer")
    art = models.CharField("Art", max_length=12, choices=Art.choices)
    version = models.PositiveIntegerField("Version", null=True, blank=True)
    alt = models.CharField("Vorher", max_length=150, blank=True)
    neu = models.CharField("Nachher", max_length=150, blank=True)
    text = models.TextField("Kommentar", blank=True)

    class Meta:
        verbose_name = "Schichtbuch-Verlauf"
        verbose_name_plural = "Schichtbuch-Verlauf"
        ordering = ["zeitpunkt", "pk"]

    def __str__(self):
        return f"{self.eintrag.nummer} {self.get_art_display()}"


class Lesebestaetigung(models.Model):
    version = models.ForeignKey(EintragVersion, on_delete=models.PROTECT, related_name="lesebestaetigungen")
    benutzer = models.ForeignKey(BENUTZER, on_delete=models.PROTECT, related_name="+", verbose_name="Benutzer")
    zeitpunkt = models.DateTimeField("Gelesen am", default=timezone.now)

    class Meta:
        verbose_name = "Lesebestätigung"
        verbose_name_plural = "Lesebestätigungen"
        ordering = ["zeitpunkt", "pk"]
        constraints = [models.UniqueConstraint(fields=["version", "benutzer"], name="schichtbuch_gelesen_eindeutig")]

    def __str__(self):
        return f"{self.version} gelesen von {self.benutzer.get_username()}"


class Uebergabe(models.Model):
    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Übergeben"

    nummer = models.CharField("Nummer", max_length=30, unique=True, null=True, blank=True)
    datum = models.DateField("Schichtdatum")
    schicht = models.ForeignKey(Schicht, on_delete=models.PROTECT, related_name="+", verbose_name="Übergebende Schicht")
    linie = models.ForeignKey("hallenmonitor.Produktionslinie", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="+", verbose_name="Produktionslinie",
                              help_text="Leer = linienübergreifende Übergabe (alle Punkte).")
    folgeschicht = models.ForeignKey(Schicht, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                     verbose_name="Folgeschicht")
    folgedatum = models.DateField("Datum der Folgeschicht", null=True, blank=True)
    bemerkung = models.TextField("Bemerkung zur Übergabe", blank=True)
    status = models.CharField("Status", max_length=14, choices=Status.choices, default=Status.ENTWURF)
    seit = models.DateTimeField("Erledigte Punkte seit", null=True, blank=True)
    inhalt = models.TextField("Festgeschriebener Inhalt (JSON)", blank=True)
    pruefsumme = models.CharField("Prüfsumme (SHA-256)", max_length=64, blank=True)
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                     verbose_name="Erstellt von")
    abgeschlossen_am = models.DateTimeField("Übergeben am", null=True, blank=True)
    abgeschlossen_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT,
                                          related_name="+", verbose_name="Übergeben von")

    class Meta:
        verbose_name = "Schichtübergabe"
        verbose_name_plural = "Schichtübergaben"
        ordering = ["-datum", "-schicht__reihenfolge", "-pk"]
        constraints = [models.UniqueConstraint(fields=["datum", "schicht", "linie"], nulls_distinct=False,
                                               name="schichtbuch_uebergabe_eindeutig")]

    def __str__(self):
        linie = self.linie.code if self.linie_id else "alle Linien"
        return f"{self.nummer or 'Entwurf'} {self.datum:%d.%m.%Y} {self.schicht.bezeichnung} ({linie})"

    @property
    def ist_abgeschlossen(self):
        return self.status == self.Status.ABGESCHLOSSEN

    def save(self, *args, **kwargs):
        if self.pk and Uebergabe.objects.filter(pk=self.pk, status=self.Status.ABGESCHLOSSEN).exists():
            raise SchichtbuchFehler("Abgeschlossene Übergaben sind unveränderlich.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.ist_abgeschlossen:
            raise SchichtbuchFehler("Abgeschlossene Übergaben können nicht gelöscht werden.")
        return super().delete(*args, **kwargs)


class UebergabePunkt(models.Model):
    class Art(models.TextChoices):
        OFFEN = "OFFEN", "Offen – an Folgeschicht"
        ERLEDIGT = "ERLEDIGT", "In der Schicht erledigt"

    uebergabe = models.ForeignKey(Uebergabe, on_delete=models.PROTECT, related_name="punkte")
    eintrag = models.ForeignKey(Eintrag, on_delete=models.PROTECT, related_name="uebergabepunkte")
    version = models.ForeignKey(EintragVersion, on_delete=models.PROTECT, related_name="+")
    art = models.CharField("Art", max_length=10, choices=Art.choices)
    neu = models.BooleanField("Neu in dieser Schicht", default=False)
    status = models.CharField("Status bei Übergabe", max_length=10, choices=Eintrag.Status.choices)
    verantwortlich = models.CharField("Zuständig bei Übergabe", max_length=150, blank=True)

    class Meta:
        verbose_name = "Übergabepunkt"
        verbose_name_plural = "Übergabepunkte"
        ordering = ["uebergabe", "art", "pk"]

    def __str__(self):
        return f"{self.uebergabe.nummer}: {self.version}"


class UebergabeBestaetigung(models.Model):
    uebergabe = models.ForeignKey(Uebergabe, on_delete=models.PROTECT, related_name="bestaetigungen")
    benutzer = models.ForeignKey(BENUTZER, on_delete=models.PROTECT, related_name="+", verbose_name="Benutzer")
    zeitpunkt = models.DateTimeField("Übernommen am", default=timezone.now)

    class Meta:
        verbose_name = "Übernahmebestätigung"
        verbose_name_plural = "Übernahmebestätigungen"
        ordering = ["zeitpunkt", "pk"]
        constraints = [models.UniqueConstraint(fields=["uebergabe", "benutzer"],
                                               name="schichtbuch_uebernahme_eindeutig")]

    def __str__(self):
        return f"{self.uebergabe} übernommen von {self.benutzer.get_username()}"
