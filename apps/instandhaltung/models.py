"""Instandhaltung / Wartungsplanung (P5 Feature E3).

* Objekt jeder Wartung ist ein Arbeitsplatz, eine Anlage und/oder ein Werkzeug (P6 D2, Werkzeugverwaltung).
* ``Zaehler`` / ``Zaehlerstand`` – Betriebsstunden-, Stück- oder km-Zähler je Arbeitsplatz/Anlage/Werkzeug; Ablesungen sind
  unveränderbar (Trigger) und dürfen nicht kleiner werden.
* ``Wartungsplan`` (+ ``WartungsplanTeil``) – zeitbasiert (Intervall in Tagen/Wochen/Monaten), zählerbasiert
  (Intervall in Zählereinheiten) oder beides („was zuerst eintritt"); Vorlauf, geplante Dauer, Checkliste,
  Ersatzteile, automatische Einplanung als Ausfallzeit.
* ``Stoermeldung`` – Meldung vom Werker (auch mobil), wird in einen Störungsauftrag überführt oder abgelehnt.
* ``Wartungsauftrag`` – planmäßig (aus Plan/Job), Störung oder sonstig. Ablauf Offen → Geplant (Ausfallzeit in der
  Kapazitätsplanung) → In Arbeit → Erledigt (Wartungsnachweis mit SHA-256 festgeschrieben) bzw. Storniert.
* ``Ersatzteilentnahme`` – Lagerabgang (bzw. Rückgabe als Zugang) je Auftrag, unveränderbar.
* ``IHProtokoll`` – unveränderliches Protokoll aller Aktionen.
"""
import hashlib

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


def sha256(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


class IHFehler(Exception):
    """Fachfehler (Status, Plausibilität, Bestand) mit deutscher Meldung."""


def _objekt_constraint(name):
    return models.CheckConstraint(condition=Q(arbeitsplatz__isnull=False) | Q(anlage__isnull=False)
                                  | Q(werkzeug__isnull=False), name=name)


class _Objekt(models.Model):
    """Gemeinsame Felder: Bezug auf Arbeitsplatz (Kapazität), Anlage (Anlagenbuchhaltung) und/oder Werkzeug bzw.
    Vorrichtung (Werkzeugverwaltung, P6 D2) – mindestens eines ist Pflicht."""

    arbeitsplatz = models.ForeignKey("stammdaten.Arbeitsplatz", null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", verbose_name="Arbeitsplatz",
                                     help_text="Nur mit Arbeitsplatz wirkt die Wartung als Ausfallzeit in der "
                                               "Kapazitätsplanung.")
    anlage = models.ForeignKey("anlagen.Anlage", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                               verbose_name="Anlage")
    werkzeug = models.ForeignKey("werkzeuge.Werkzeug", null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="ih_%(class)s", verbose_name="Werkzeug / Vorrichtung",
                                 help_text="Prüffristen, Wartung und Standzeit eines Werkzeugs werden hier geführt; "
                                           "die Werkzeugverwaltung liest sie.")

    class Meta:
        abstract = True

    @property
    def objekt_text(self):
        teile = []
        if self.arbeitsplatz_id:
            teile.append(f"{self.arbeitsplatz.code} {self.arbeitsplatz.bezeichnung}")
        if self.anlage_id:
            teile.append(f"Anlage {self.anlage.inventarnummer} {self.anlage.bezeichnung}")
        if self.werkzeug_id:
            teile.append(f"Werkzeug {self.werkzeug.nummer} {self.werkzeug.bezeichnung}")
        return " · ".join(teile) or "–"


class Zaehler(_Objekt):
    class Einheit(models.TextChoices):
        STUNDEN = "h", "Betriebsstunden"
        STUECK = "Stk", "Stück / Takte"
        KM = "km", "Kilometer"

    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    einheit = models.CharField("Einheit", max_length=3, choices=Einheit.choices, default=Einheit.STUNDEN)
    stand = models.DecimalField("Aktueller Stand", max_digits=14, decimal_places=2, default=0)
    stand_am = models.DateTimeField("Stand vom", null=True, blank=True)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Zähler"
        verbose_name_plural = "Zähler"
        ordering = ["bezeichnung", "pk"]
        constraints = [_objekt_constraint("ih_zaehler_objekt")]

    def __str__(self):
        return f"{self.bezeichnung} ({self.get_einheit_display()})"


class Zaehlerstand(models.Model):
    class Quelle(models.TextChoices):
        MANUELL = "MANUELL", "Manuell"
        MOBIL = "MOBIL", "Mobil / Werker"
        API = "API", "Schnittstelle"
        ERLEDIGUNG = "ERLEDIGUNG", "Bei Auftragserledigung"
        WERKZEUG = "WERKZEUG", "Werkzeugrückgabe"

    zaehler = models.ForeignKey(Zaehler, on_delete=models.PROTECT, related_name="staende")
    stand = models.DecimalField("Stand", max_digits=14, decimal_places=2)
    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now)
    quelle = models.CharField("Quelle", max_length=10, choices=Quelle.choices, default=Quelle.MANUELL)
    bemerkung = models.CharField("Bemerkung", max_length=200, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        verbose_name = "Zählerstand"
        verbose_name_plural = "Zählerstände"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.zaehler.bezeichnung}: {self.stand} am {self.zeitpunkt:%d.%m.%Y}"


class Wartungsplan(_Objekt):
    class Einheit(models.TextChoices):
        TAGE = "TAGE", "Tage"
        WOCHEN = "WOCHEN", "Wochen"
        MONATE = "MONATE", "Monate"

    code = models.CharField("Code", max_length=30, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=150)
    beschreibung = models.TextField("Beschreibung", blank=True)
    taetigkeiten = models.TextField("Checkliste (eine Tätigkeit je Zeile)", blank=True)
    intervall_wert = models.PositiveIntegerField("Zeitintervall", null=True, blank=True,
                                                 help_text="Leer = nur zählerbasiert")
    intervall_einheit = models.CharField("Einheit", max_length=6, choices=Einheit.choices, default=Einheit.MONATE)
    zaehler = models.ForeignKey(Zaehler, null=True, blank=True, on_delete=models.PROTECT, related_name="plaene",
                                verbose_name="Zähler")
    intervall_zaehler = models.DecimalField("Zählerintervall", max_digits=14, decimal_places=2, null=True,
                                            blank=True, help_text="z. B. 500 Betriebsstunden; leer = nur zeitbasiert")
    beginn = models.DateField("Erste Fälligkeit ab", default=timezone.localdate,
                              help_text="Basis für die erste zeitbasierte Fälligkeit, solange keine Ausführung "
                                        "erfasst ist.")
    letzte_ausfuehrung = models.DateField("Letzte Ausführung", null=True, blank=True)
    letzter_zaehlerstand = models.DecimalField("Zählerstand bei letzter Ausführung", max_digits=14,
                                               decimal_places=2, null=True, blank=True)
    vorlauf_tage = models.PositiveSmallIntegerField("Vorlauf (Tage)", default=7,
                                                    help_text="Auftrag wird so viele Tage vor Fälligkeit erzeugt.")
    vorlauf_zaehler = models.DecimalField("Vorlauf (Zählereinheiten)", max_digits=14, decimal_places=2, default=0)
    dauer_stunden = models.DecimalField("Geplanter Stillstand je Tag (h)", max_digits=4, decimal_places=2,
                                        null=True, blank=True, help_text="Leer = ganztägig")
    dauer_tage = models.PositiveSmallIntegerField("Dauer (Tage)", default=1)
    automatisch_einplanen = models.BooleanField(
        "Automatisch einplanen", default=False,
        help_text="Der Job plant den Auftrag direkt am Fälligkeitstag ein (Ausfallzeit in der Kapazitätsplanung).")
    verantwortlich = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                       verbose_name="Verantwortlich")
    aktiv = models.BooleanField("Aktiv", default=True)
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Wartungsplan"
        verbose_name_plural = "Wartungspläne"
        ordering = ["code"]
        constraints = [
            _objekt_constraint("ih_plan_objekt"),
            models.CheckConstraint(condition=Q(intervall_wert__gt=0)
                                   | Q(zaehler__isnull=False, intervall_zaehler__gt=0),
                                   name="ih_plan_intervall"),
            models.CheckConstraint(condition=Q(dauer_tage__gte=1), name="ih_plan_dauer"),
        ]

    def __str__(self):
        return f"{self.code} {self.bezeichnung}"

    @property
    def checkliste(self):
        return [z.strip() for z in (self.taetigkeiten or "").splitlines() if z.strip()]


class WartungsplanTeil(models.Model):
    plan = models.ForeignKey(Wartungsplan, on_delete=models.CASCADE, related_name="teile")
    artikel = models.ForeignKey("stammdaten.Artikel", on_delete=models.PROTECT, related_name="+",
                                verbose_name="Ersatzteil")
    menge = models.DecimalField("Menge", max_digits=12, decimal_places=3)

    class Meta:
        verbose_name = "Ersatzteil (Plan)"
        verbose_name_plural = "Ersatzteile (Plan)"
        ordering = ["plan", "pk"]
        constraints = [models.CheckConstraint(condition=Q(menge__gt=0), name="ih_planteil_menge"),
                       models.UniqueConstraint(fields=["plan", "artikel"], name="ih_planteil_eindeutig")]


class Prioritaet(models.TextChoices):
    NIEDRIG = "1", "Niedrig"
    MITTEL = "2", "Mittel"
    HOCH = "3", "Hoch"
    STILLSTAND = "4", "Stillstand"


class Stoermeldung(_Objekt):
    class Status(models.TextChoices):
        NEU = "NEU", "Neu"
        IN_ARBEIT = "IN_ARBEIT", "In Bearbeitung"
        BEHOBEN = "BEHOBEN", "Behoben"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt"

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    beschreibung = models.TextField("Beschreibung")
    prioritaet = models.CharField("Priorität", max_length=1, choices=Prioritaet.choices, default=Prioritaet.MITTEL)
    stillstand = models.BooleanField("Maschine steht", default=False)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.NEU)
    gemeldet_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                     verbose_name="Gemeldet von")
    gemeldet_am = models.DateTimeField("Gemeldet am", default=timezone.now)
    ablehnungsgrund = models.CharField("Ablehnungsgrund", max_length=300, blank=True)

    class Meta:
        verbose_name = "Störmeldung"
        verbose_name_plural = "Störmeldungen"
        ordering = ["-gemeldet_am", "-pk"]
        constraints = [_objekt_constraint("ih_stoerung_objekt")]
        indexes = [models.Index(fields=["status"], name="ih_stoerung_status")]

    def __str__(self):
        return f"{self.nummer} {self.beschreibung[:40]}"


class Wartungsauftrag(_Objekt):
    class Art(models.TextChoices):
        PLAN = "PLAN", "Planmäßige Wartung"
        STOERUNG = "STOERUNG", "Störungsbeseitigung"
        SONSTIG = "SONSTIG", "Sonstige Instandsetzung"

    class Status(models.TextChoices):
        OFFEN = "OFFEN", "Offen"
        GEPLANT = "GEPLANT", "Geplant"
        IN_ARBEIT = "IN_ARBEIT", "In Arbeit"
        ERLEDIGT = "ERLEDIGT", "Erledigt"
        STORNIERT = "STORNIERT", "Storniert"

    OFFENE_STATI = (Status.OFFEN, Status.GEPLANT, Status.IN_ARBEIT)

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    art = models.CharField("Art", max_length=8, choices=Art.choices, default=Art.PLAN)
    titel = models.CharField("Titel", max_length=200)
    beschreibung = models.TextField("Beschreibung", blank=True)
    plan = models.ForeignKey(Wartungsplan, null=True, blank=True, on_delete=models.PROTECT, related_name="auftraege")
    stoermeldung = models.ForeignKey(Stoermeldung, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="auftraege")
    prioritaet = models.CharField("Priorität", max_length=1, choices=Prioritaet.choices, default=Prioritaet.MITTEL)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.OFFEN)
    faellig_am = models.DateField("Fällig am", null=True, blank=True)
    faellig_zaehlerstand = models.DecimalField("Fällig bei Zählerstand", max_digits=14, decimal_places=2,
                                               null=True, blank=True)
    checkliste = models.JSONField("Checkliste", default=list, blank=True)
    # Planung (Ausfallzeit in der Kapazitätsplanung)
    geplant_von = models.DateField("Geplant von", null=True, blank=True)
    geplant_bis = models.DateField("Geplant bis", null=True, blank=True)
    stunden_je_tag = models.DecimalField("Stillstand je Tag (h)", max_digits=4, decimal_places=2, null=True,
                                         blank=True, help_text="Leer = ganztägig")
    ausfallzeit = models.OneToOneField("produktion.Ausfallzeit", null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="wartungsauftrag", verbose_name="Ausfallzeit")
    zustaendig = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                   verbose_name="Zuständig")
    begonnen_am = models.DateTimeField("Begonnen am", null=True, blank=True)
    # Erledigung / Wartungsnachweis
    erledigt_am = models.DateField("Erledigt am", null=True, blank=True)
    erledigt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                     verbose_name="Erledigt (erfasst) von")
    ausgefuehrt_von = models.CharField("Ausgeführt von (Name/Firma)", max_length=120, blank=True)
    arbeitszeit_stunden = models.DecimalField("Arbeitszeit (h)", max_digits=8, decimal_places=2, null=True,
                                              blank=True)
    zaehlerstand_erledigung = models.DecimalField("Zählerstand bei Erledigung", max_digits=14, decimal_places=2,
                                                  null=True, blank=True)
    ergebnis = models.TextField("Ergebnis / Befund", blank=True)
    nachweis = models.TextField("Wartungsnachweis", blank=True)
    nachweis_pruefsumme = models.CharField("Prüfsumme Nachweis (SHA-256)", max_length=64, blank=True)
    stornogrund = models.CharField("Stornogrund", max_length=300, blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)

    class Meta:
        verbose_name = "Wartungsauftrag"
        verbose_name_plural = "Wartungsaufträge"
        ordering = ["-erstellt_am", "-pk"]
        constraints = [
            _objekt_constraint("ih_auftrag_objekt"),
            models.CheckConstraint(condition=Q(geplant_bis__isnull=True) | Q(geplant_bis__gte=models.F("geplant_von")),
                                   name="ih_auftrag_zeitfolge"),
        ]
        indexes = [models.Index(fields=["status"], name="ih_auftrag_status")]

    def __str__(self):
        return f"{self.nummer} {self.titel}"

    @property
    def ist_offen(self):
        return self.status in self.OFFENE_STATI

    @property
    def nachweis_ok(self):
        if self.status != self.Status.ERLEDIGT:
            return None
        return sha256(self.nachweis) == self.nachweis_pruefsumme


class Ersatzteilentnahme(models.Model):
    class Art(models.TextChoices):
        ENTNAHME = "ENTNAHME", "Entnahme"
        RUECKGABE = "RUECKGABE", "Rückgabe"

    auftrag = models.ForeignKey(Wartungsauftrag, on_delete=models.PROTECT, related_name="entnahmen")
    art = models.CharField("Art", max_length=9, choices=Art.choices, default=Art.ENTNAHME)
    artikel = models.ForeignKey("stammdaten.Artikel", on_delete=models.PROTECT, related_name="+")
    charge = models.ForeignKey("lager.Charge", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    lagerort = models.ForeignKey("lager.Lagerort", on_delete=models.PROTECT, related_name="+")
    lagerplatz = models.ForeignKey("lager.Lagerplatz", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    menge = models.DecimalField("Menge", max_digits=12, decimal_places=3)
    wert = models.DecimalField("Wert (€)", max_digits=14, decimal_places=2, default=0)
    bewegung = models.ForeignKey("lager.Lagerbewegung", on_delete=models.PROTECT, related_name="+")
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now)

    class Meta:
        verbose_name = "Ersatzteilentnahme"
        verbose_name_plural = "Ersatzteilentnahmen"
        ordering = ["auftrag", "pk"]
        constraints = [models.CheckConstraint(condition=Q(menge__gt=0), name="ih_entnahme_menge")]


class IHProtokoll(models.Model):
    class Aktion(models.TextChoices):
        PLAN = "PLAN", "Wartungsplan gepflegt"
        AUFTRAG = "AUFTRAG", "Auftrag angelegt"
        GEPLANT = "GEPLANT", "Auftrag eingeplant"
        BEGONNEN = "BEGONNEN", "Arbeit begonnen"
        ENTNAHME = "ENTNAHME", "Ersatzteil entnommen"
        RUECKGABE = "RUECKGABE", "Ersatzteil zurückgegeben"
        ERLEDIGT = "ERLEDIGT", "Erledigt (Nachweis festgeschrieben)"
        STORNIERT = "STORNIERT", "Storniert"
        STOERUNG = "STOERUNG", "Störung gemeldet"
        STOERUNG_ABGELEHNT = "ABGELEHNT", "Störmeldung abgelehnt"
        ZAEHLER = "ZAEHLER", "Zählerstand erfasst"
        FAELLIGKEIT = "FAELLIG", "Fälligkeitsprüfung"

    aktion = models.CharField("Aktion", max_length=10, choices=Aktion.choices)
    auftrag = models.ForeignKey(Wartungsauftrag, null=True, blank=True, on_delete=models.PROTECT,
                                related_name="protokoll")
    plan = models.ForeignKey(Wartungsplan, null=True, blank=True, on_delete=models.PROTECT, related_name="protokoll")
    stoermeldung = models.ForeignKey(Stoermeldung, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="protokoll")
    bezug = models.CharField("Bezug", max_length=40, blank=True)
    text = models.CharField("Text", max_length=500, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)

    class Meta:
        verbose_name = "Instandhaltungsprotokoll"
        verbose_name_plural = "Instandhaltungsprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.bezug} {self.get_aktion_display()}"
