"""Lieferantenqualität & Abweichungsmanagement (Feature 9).

* ``Lieferantenstatus``     – Qualitätsfreigabe je Lieferant (freigegeben / bedingt / gesperrt) und verschärfte
                              Eingangsprüfung. Ohne Eintrag gilt ein Lieferant als freigegeben.
* ``Abweichung``            – Abweichungsbericht bzw. Lieferantenreklamation mit 8D-Feldern (D2–D8) und Workflow
                              OFFEN → GEMELDET → MASSNAHMEN → ABGESCHLOSSEN (bzw. STORNIERT). Abgeschlossene und
                              stornierte Abweichungen sind schreibgeschützt; Wiedereröffnen nur über den Service.
* ``Lieferantenbewertung``  – festgeschriebene Bewertung (Scorecard) eines Lieferanten für einen Zeitraum;
                              unveränderlich (Code-Schutz und Datenbank-Trigger).
* ``Qualitaetsprotokoll``   – unveränderliches Audit-Protokoll aller Aktionen (Code-Schutz und Datenbank-Trigger).

Die laufenden Kennzahlen werden nicht gespeichert, sondern aus Wareneingängen und Abweichungen berechnet
(``apps.qualitaet.bewertung``); nur das Festschreiben erzeugt einen Snapshot.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.stammdaten.models import Artikel, Geschaeftspartner


class QualitaetFehler(Exception):
    """Fachlicher Fehler im Modul Lieferantenqualität."""


class Lieferantenstatus(models.Model):
    class Status(models.TextChoices):
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"
        BEDINGT = "BEDINGT", "Bedingt freigegeben (Beobachtung)"
        GESPERRT = "GESPERRT", "Gesperrt"

    lieferant = models.OneToOneField(Geschaeftspartner, on_delete=models.PROTECT, related_name="qualitaetsstatus",
                                     verbose_name="Lieferant")
    status = models.CharField("Qualitätsstatus", max_length=12, choices=Status.choices, default=Status.FREIGEGEBEN,
                              help_text="Gesperrte Lieferanten können nicht bestellt werden (Anfragen bleiben "
                                        "möglich); bedingt freigegebene werden in der Bestellung markiert.")
    verschaerfte_pruefung = models.BooleanField(
        "Verschärfte Eingangsprüfung", default=False,
        help_text="Jede Wareneingangsposition dieses Lieferanten geht in den Sperrbestand und muss geprüft werden.")
    grund = models.CharField("Begründung", max_length=300, blank=True)
    naechste_pruefung = models.DateField("Nächste Überprüfung", null=True, blank=True,
                                         help_text="Wiedervorlage, z. B. Ende der Beobachtungszeit.")
    geaendert_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="Geändert von")
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Lieferantenstatus"
        verbose_name_plural = "Lieferantenstatus"
        ordering = ["lieferant__name"]

    def __str__(self):
        return f"{self.lieferant.name}: {self.get_status_display()}"

    @property
    def farbe(self):
        return {"FREIGEGEBEN": "success", "BEDINGT": "warning", "GESPERRT": "danger"}[self.status]


class Abweichung(models.Model):
    class Art(models.TextChoices):
        QUALITAET = "QUALITAET", "Qualitätsmangel"
        MENGE = "MENGE", "Mengenabweichung"
        TERMIN = "TERMIN", "Terminabweichung"
        PREIS = "PREIS", "Preisabweichung"
        DOKUMENTE = "DOKUMENTE", "Papiere / Kennzeichnung"
        VERPACKUNG = "VERPACKUNG", "Verpackung / Transportschaden"
        SONSTIGE = "SONSTIGE", "Sonstige Abweichung"

    class Schwere(models.TextChoices):
        GERING = "GERING", "Gering"
        MITTEL = "MITTEL", "Mittel"
        KRITISCH = "KRITISCH", "Kritisch"

    class Status(models.TextChoices):
        OFFEN = "OFFEN", "Offen"
        GEMELDET = "GEMELDET", "An Lieferant gemeldet"
        MASSNAHMEN = "MASSNAHMEN", "Maßnahmen in Umsetzung"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Abgeschlossen"
        STORNIERT = "STORNIERT", "Storniert"

    class Forderung(models.TextChoices):
        KEINE = "KEINE", "Nur zur Information"
        ERSATZ = "ERSATZ", "Ersatzlieferung"
        GUTSCHRIFT = "GUTSCHRIFT", "Gutschrift / Preisminderung"
        NACHARBEIT = "NACHARBEIT", "Nacharbeit durch Lieferant"
        RUECKSENDUNG = "RUECKSENDUNG", "Rücksendung"
        SONDERFREIGABE = "SONDERFREIGABE", "Sonderfreigabe (Verwendung trotz Abweichung)"

    OFFENE_STATI = (Status.OFFEN, Status.GEMELDET, Status.MASSNAHMEN)
    # Arten, die die Qualitätsnote einer Lieferposition belasten (Termin/Menge/Preis werden aus dem WE gemessen)
    QUALITAETS_ARTEN = (Art.QUALITAET, Art.DOKUMENTE, Art.VERPACKUNG)

    nummer = models.CharField("Nummer", max_length=40, unique=True)
    lieferant = models.ForeignKey(Geschaeftspartner, on_delete=models.PROTECT, related_name="abweichungen",
                                  verbose_name="Lieferant", limit_choices_to={"ist_lieferant": True})
    art = models.CharField("Art", max_length=12, choices=Art.choices, default=Art.QUALITAET)
    schwere = models.CharField("Schwere", max_length=10, choices=Schwere.choices, default=Schwere.MITTEL,
                               help_text="Mittel und kritisch mindern die Lieferantenbewertung (Abzug) und "
                                         "verlangen vor dem Abschluss Ursache und Korrekturmaßnahme.")
    status = models.CharField("Status", max_length=14, choices=Status.choices, default=Status.OFFEN)
    titel = models.CharField("Kurzbeschreibung", max_length=200)
    beschreibung = models.TextField("Problembeschreibung (D2)", blank=True,
                                    help_text="Was, wo, wann, wie viel – möglichst messbar.")
    wareneingang = models.ForeignKey("wareneingang.Wareneingang", null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="abweichungen", verbose_name="Wareneingang")
    we_position = models.ForeignKey("wareneingang.WEPosition", null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="abweichungen", verbose_name="Wareneingangsposition")
    bestellung = models.ForeignKey("einkauf.Bestellung", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="abweichungen", verbose_name="Bestellung")
    artikel = models.ForeignKey(Artikel, null=True, blank=True, on_delete=models.PROTECT, related_name="abweichungen",
                                verbose_name="Artikel")
    charge = models.ForeignKey("lager.Charge", null=True, blank=True, on_delete=models.PROTECT,
                               related_name="abweichungen", verbose_name="Charge / Seriennummer")
    menge_betroffen = models.DecimalField("Betroffene Menge", max_digits=14, decimal_places=3, null=True, blank=True)
    einheit = models.CharField("Einheit", max_length=10, blank=True)
    forderung = models.CharField("Forderung an den Lieferanten", max_length=16, choices=Forderung.choices,
                                 default=Forderung.ERSATZ)
    lieferant_referenz = models.CharField("Reklamationsnr. des Lieferanten", max_length=50, blank=True)
    erkannt_am = models.DateField("Festgestellt am", default=timezone.localdate)
    frist_antwort = models.DateField("Antwortfrist Lieferant", null=True, blank=True,
                                     help_text="Wird beim Melden vorbelegt, falls leer.")
    sofortmassnahme = models.TextField("Sofortmaßnahme (D3)", blank=True,
                                       help_text="z. B. Sperrbestand, Sortierung, Ersatzlieferung angefordert")
    ursache = models.TextField("Ursache (D4)", blank=True, help_text="Ursachenanalyse des Lieferanten")
    korrekturmassnahme = models.TextField("Korrekturmaßnahme (D5/D6)", blank=True,
                                          help_text="Abgestellte Ursache und Umsetzung")
    vorbeugemassnahme = models.TextField("Vorbeugemaßnahme (D7)", blank=True)
    wirksamkeit = models.TextField("Wirksamkeitsprüfung / Abschluss (D8)", blank=True)
    kosten = models.DecimalField("Interne Folgekosten (€)", max_digits=12, decimal_places=2, default=0,
                                 help_text="Sortier-, Prüf-, Nacharbeits- und Ausfallkosten")
    gutschrift = models.DecimalField("Gutschrift / Belastung Lieferant (€)", max_digits=12, decimal_places=2,
                                     default=0)
    automatisch = models.BooleanField("Automatisch aus QS-Sperre", default=False, editable=False)
    gemeldet_am = models.DateTimeField("Gemeldet am", null=True, blank=True, editable=False)
    abgeschlossen_am = models.DateTimeField("Abgeschlossen am", null=True, blank=True, editable=False)
    abgeschlossen_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name="+", verbose_name="Abgeschlossen von", editable=False)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="Erstellt von", editable=False)
    erstellt_am = models.DateTimeField("Erstellt am", auto_now_add=True)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Abweichung"
        verbose_name_plural = "Abweichungen"
        ordering = ["-erkannt_am", "-pk"]
        indexes = [models.Index(fields=["status", "lieferant"], name="qualitaet_abw_status_lief"),
                   models.Index(fields=["lieferant", "erkannt_am"], name="qualitaet_abw_lief_datum"),
                   models.Index(fields=["frist_antwort"], condition=Q(status__in=["OFFEN", "GEMELDET", "MASSNAHMEN"]),
                                name="qualitaet_abw_frist_offen")]
        constraints = [models.CheckConstraint(condition=Q(kosten__gte=0) & Q(gutschrift__gte=0),
                                              name="qualitaet_abw_betraege_positiv"),
                       models.CheckConstraint(condition=Q(menge_betroffen__isnull=True) | Q(menge_betroffen__gt=0),
                                              name="qualitaet_abw_menge_positiv")]

    def __str__(self):
        return f"Abweichung {self.nummer}"

    @property
    def ist_offen(self):
        return self.status in self.OFFENE_STATI

    @property
    def ist_bearbeitbar(self):
        return self.ist_offen

    @property
    def ueberfaellig(self):
        return bool(self.ist_offen and self.frist_antwort and self.frist_antwort < timezone.localdate())

    @property
    def farbe(self):
        return {"GERING": "secondary", "MITTEL": "warning", "KRITISCH": "danger"}[self.schwere]

    def save(self, *args, **kwargs):
        # Schreibschutz: abgeschlossene/stornierte Abweichungen ändert nur der Service (Wiedereröffnen mit Protokoll)
        if self.pk and not getattr(self, "_status_wechsel", False):
            alt = type(self).objects.filter(pk=self.pk).values_list("status", flat=True).first()
            if alt in (self.Status.ABGESCHLOSSEN, self.Status.STORNIERT):
                raise QualitaetFehler(f"{self} ist {dict(self.Status.choices)[alt].lower()} und schreibgeschützt.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise QualitaetFehler("Abweichungen werden nicht gelöscht – bitte stornieren.")


class Lieferantenbewertung(models.Model):
    """Festgeschriebene Bewertung (Snapshot) – Grundlage für Lieferantengespräche und Audits."""

    class Klasse(models.TextChoices):
        A = "A", "A – bevorzugter Lieferant"
        B = "B", "B – Lieferant mit Verbesserungsbedarf"
        C = "C", "C – kritischer Lieferant"
        KEINE = "-", "Keine Bewertung (keine Lieferungen)"

    lieferant = models.ForeignKey(Geschaeftspartner, on_delete=models.PROTECT, related_name="lieferantenbewertungen",
                                  verbose_name="Lieferant")
    von = models.DateField("Zeitraum von")
    bis = models.DateField("Zeitraum bis")
    lieferungen = models.PositiveIntegerField("Lieferpositionen", default=0)
    termintreue = models.DecimalField("Termintreue %", max_digits=5, decimal_places=1, null=True, blank=True)
    mengentreue = models.DecimalField("Mengentreue %", max_digits=5, decimal_places=1, null=True, blank=True)
    qualitaet = models.DecimalField("Qualitätsquote %", max_digits=5, decimal_places=1, null=True, blank=True)
    preistreue = models.DecimalField("Preistreue %", max_digits=5, decimal_places=1, null=True, blank=True)
    ppm = models.PositiveIntegerField("Fehlerquote (ppm)", null=True, blank=True)
    abweichungen = models.PositiveIntegerField("Abweichungen", default=0)
    abzug = models.DecimalField("Abzug (Punkte)", max_digits=5, decimal_places=1, default=0)
    punkte = models.DecimalField("Gesamtpunkte", max_digits=5, decimal_places=1, null=True, blank=True)
    klasse = models.CharField("Klasse", max_length=1, choices=Klasse.choices, default=Klasse.KEINE)
    details = models.JSONField("Berechnungsgrundlage", default=dict, blank=True,
                               help_text="Gewichte, Toleranzen und Zählwerte zum Zeitpunkt des Festschreibens")
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="Festgeschrieben von")
    erstellt_am = models.DateTimeField("Festgeschrieben am", auto_now_add=True)

    class Meta:
        verbose_name = "Lieferantenbewertung"
        verbose_name_plural = "Lieferantenbewertungen"
        ordering = ["-bis", "lieferant__name", "pk"]
        constraints = [models.UniqueConstraint(fields=["lieferant", "von", "bis"], name="qualitaet_bewertung_eindeutig"),
                       models.CheckConstraint(condition=Q(bis__gte=models.F("von")), name="qualitaet_bewertung_zeitraum")]
        indexes = [models.Index(fields=["von", "bis"], name="qualitaet_bew_zeitraum")]

    def __str__(self):
        return f"Bewertung {self.lieferant.name} {self.von:%d.%m.%Y}–{self.bis:%d.%m.%Y}: {self.klasse}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise QualitaetFehler("Festgeschriebene Bewertungen sind unveränderlich.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise QualitaetFehler("Festgeschriebene Bewertungen können nicht gelöscht werden.")


class Qualitaetsprotokoll(models.Model):
    """Unveränderliches Audit-Protokoll (Abweichungen, Lieferantenstatus, Bewertungen)."""

    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Angelegt"
        GEAENDERT = "GEAENDERT", "Geändert"
        STATUS = "STATUS", "Status geändert"
        LIEFERANTENSTATUS = "LIEFERANTENSTATUS", "Lieferantenstatus geändert"
        BEWERTUNG = "BEWERTUNG", "Bewertung festgeschrieben"

    lieferant = models.ForeignKey(Geschaeftspartner, on_delete=models.PROTECT, related_name="+",
                                  verbose_name="Lieferant")
    abweichung = models.ForeignKey(Abweichung, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="protokoll", verbose_name="Abweichung")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+", verbose_name="Benutzer")
    aktion = models.CharField("Aktion", max_length=20, choices=Aktion.choices)
    vorher = models.JSONField("Vorher", default=dict, blank=True)
    nachher = models.JSONField("Nachher", default=dict, blank=True)
    text = models.CharField("Text", max_length=300, blank=True)

    class Meta:
        verbose_name = "Qualitätsprotokoll"
        verbose_name_plural = "Qualitätsprotokoll"
        ordering = ["-zeitpunkt", "-pk"]
        indexes = [models.Index(fields=["lieferant", "-zeitpunkt"], name="qualitaet_prot_lief")]

    def __str__(self):
        return f"{self.get_aktion_display()} – {self.lieferant}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise QualitaetFehler("Protokolleinträge sind unveränderlich.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise QualitaetFehler("Protokolleinträge können nicht gelöscht werden.")
