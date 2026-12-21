"""Datenmodell Schicht- und Personalplanung (P6 C3).

Wiederverwendet werden die Schichten des Schichtübergabebuchs (``schichtbuch.Schicht``: Früh/Spät/Nacht), die
Produktionslinien des Hallenmonitors (``hallenmonitor.Produktionslinie`` mit ihren Arbeitsplätzen), Feiertage und
Betriebsruhe aus dem Betriebskalender bzw. ``zeiterfassung.arbzg.feiertage`` und die Qualifikationsmatrix (C2).

* ``Bedarf``           – Mindestbesetzung je Linie, Schicht und Wochentag, optional je Arbeitsplatz (dann wird dort
  auch die Pflichtqualifikation geprüft).
* ``Schichtmodell``    – wiederkehrender Rhythmus als Folge von Schichtcodes („F,F,F,F,F,-,-“ …).
* ``Modellzuordnung``  – welche Person ab wann nach welchem Modell auf welcher Linie arbeitet.
* ``Plan``             – Schichtplan einer Linie für einen Zeitraum mit Status Entwurf → Geprüft → Freigegeben
  (→ Ersetzt durch eine neue Version). Freigegebene Pläne sind unveränderlich (Datenbank-Trigger, Prüfsumme).
* ``Einsatz``          – eine Person in einer Schicht an einem Tag (optional an einem Arbeitsplatz).
* ``Abwesenheit``      – Urlaub, Krankheit, Schulung usw. mit Antrag und Genehmigung. Art und Grund sieht nur, wer
  das Recht „Schichtplanung – Abwesenheiten“ hat.
* ``Tausch``           – Schichttausch eines freigegebenen Einsatzes mit Genehmigung; der Einsatz selbst bleibt
  unverändert, die Anzeige berücksichtigt den genehmigten Tausch.
* ``Schichtplanprotokoll`` – unveränderliches Protokoll mit Hash-Kette.

Auswertungen je Person (Ranglisten, Fehlzeitenquoten) gibt es bewusst nicht; der Soll/Ist-Vergleich ist je Tag und
Schicht zusammengefasst.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL
FREI = "-"  # Kennzeichen „frei“ in der Folge eines Schichtmodells
WOCHENTAGE = ("mo", "di", "mi", "do", "fr", "sa", "so")
WOCHENTAG_TEXT = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")


class SchichtplanFehler(Exception):
    """Fachlicher Fehler der Schichtplanung (wird dem Benutzer angezeigt)."""


# ------------------------------------------------------------------ Grunddaten

class Bedarf(models.Model):
    linie = models.ForeignKey("hallenmonitor.Produktionslinie", on_delete=models.CASCADE,
                              related_name="schichtbedarfe", verbose_name="Produktionslinie")
    schicht = models.ForeignKey("schichtbuch.Schicht", on_delete=models.PROTECT, related_name="bedarfe",
                                verbose_name="Schicht")
    arbeitsplatz = models.ForeignKey("stammdaten.Arbeitsplatz", null=True, blank=True, on_delete=models.CASCADE,
                                     related_name="schichtbedarfe", verbose_name="Arbeitsplatz",
                                     help_text="Leer = Bedarf für die ganze Linie. Mit Arbeitsplatz wird zusätzlich "
                                               "die Pflichtqualifikation (Qualifikationsmatrix) geprüft.")
    mindestbesetzung = models.PositiveSmallIntegerField("Mindestbesetzung (Personen)", default=1,
                                                        validators=[MinValueValidator(1), MaxValueValidator(99)])
    mo = models.BooleanField("Montag", default=True)
    di = models.BooleanField("Dienstag", default=True)
    mi = models.BooleanField("Mittwoch", default=True)
    do = models.BooleanField("Donnerstag", default=True)
    fr = models.BooleanField("Freitag", default=True)
    sa = models.BooleanField("Samstag", default=False)
    so = models.BooleanField("Sonntag", default=False)
    an_feiertagen = models.BooleanField("Auch an Feiertagen", default=False,
                                        help_text="Sonst gilt der Bedarf an Feiertagen und Tagen der Betriebsruhe "
                                                  "nicht.")
    aktiv = models.BooleanField("Aktiv", default=True)
    bemerkung = models.CharField("Bemerkung", max_length=200, blank=True)

    class Meta:
        verbose_name = "Besetzungsbedarf"
        verbose_name_plural = "Besetzungsbedarf je Linie und Schicht"
        ordering = ["linie__code", "schicht__reihenfolge", "arbeitsplatz__code"]
        constraints = [
            models.UniqueConstraint(fields=["linie", "schicht", "arbeitsplatz"],
                                    name="schichtplanung_bedarf_eindeutig"),
            models.UniqueConstraint(fields=["linie", "schicht"], condition=Q(arbeitsplatz__isnull=True),
                                    name="schichtplanung_bedarf_linie_eindeutig"),
        ]

    def __str__(self):
        ort = self.arbeitsplatz.code if self.arbeitsplatz_id else self.linie.code
        return f"{ort} / {self.schicht.bezeichnung}: {self.mindestbesetzung}"

    def gilt_an(self, tag):
        return getattr(self, WOCHENTAGE[tag.weekday()])

    @property
    def wochentage_text(self):
        return ", ".join(t for t, f in zip(WOCHENTAG_TEXT, WOCHENTAGE) if getattr(self, f)) or "–"


class Schichtmodell(models.Model):
    code = models.CharField("Code", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    folge = models.CharField(
        "Folge", max_length=500,
        help_text="Schichtcodes je Tag, durch Komma getrennt; „-“ = frei. Beispiel Wechselschicht über zwei Wochen: "
                  "F,F,F,F,F,-,-,S,S,S,S,S,-,-. Die Folge beginnt am „gültig ab“ der Zuordnung und wiederholt sich.")
    aktiv = models.BooleanField("Aktiv", default=True)
    bemerkung = models.CharField("Bemerkung", max_length=200, blank=True)

    class Meta:
        verbose_name = "Schichtmodell"
        verbose_name_plural = "Schichtmodelle"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.bezeichnung}"

    @property
    def codes(self):
        return [c.strip().upper() for c in self.folge.split(",") if c.strip()]

    def clean(self):
        from apps.schichtbuch.models import Schicht

        codes = self.codes
        if not codes:
            raise ValidationError({"folge": "Bitte mindestens einen Tag angeben."})
        if len(codes) > 84:
            raise ValidationError({"folge": "Die Folge darf höchstens 84 Tage (12 Wochen) lang sein."})
        bekannt = {c.upper() for c in Schicht.objects.values_list("code", flat=True)}
        unbekannt = sorted({c for c in codes if c != FREI and c not in bekannt})
        if unbekannt:
            raise ValidationError({"folge": f"Unbekannte Schichtcodes: {', '.join(unbekannt)}. Erlaubt sind "
                                            f"{', '.join(sorted(bekannt))} und „-“ (frei)."})
        self.folge = ",".join(codes)


class Modellzuordnung(models.Model):
    mitarbeiter = models.ForeignKey("stammdaten.Mitarbeiter", on_delete=models.CASCADE,
                                    related_name="schichtmodelle", verbose_name="Mitarbeiter")
    modell = models.ForeignKey(Schichtmodell, on_delete=models.PROTECT, related_name="zuordnungen",
                               verbose_name="Schichtmodell")
    linie = models.ForeignKey("hallenmonitor.Produktionslinie", on_delete=models.CASCADE,
                              related_name="schichtmodell_zuordnungen", verbose_name="Produktionslinie")
    arbeitsplatz = models.ForeignKey("stammdaten.Arbeitsplatz", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="Arbeitsplatz (optional)")
    gueltig_ab = models.DateField("Gültig ab", help_text="Tag 1 der Folge.")
    gueltig_bis = models.DateField("Gültig bis", null=True, blank=True)

    class Meta:
        verbose_name = "Schichtmodell-Zuordnung"
        verbose_name_plural = "Schichtmodell-Zuordnungen"
        ordering = ["linie__code", "mitarbeiter__nachname", "gueltig_ab"]
        constraints = [models.CheckConstraint(condition=Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=F("gueltig_ab")),
                                              name="schichtplanung_zuordnung_bis_nach_ab")]

    def __str__(self):
        return f"{self.mitarbeiter} → {self.modell.code} ({self.linie.code})"

    def code_am(self, tag):
        """Schichtcode der Folge am ``tag`` (oder ``None`` außerhalb der Gültigkeit / „-“ = frei)."""
        if tag < self.gueltig_ab or (self.gueltig_bis and tag > self.gueltig_bis):
            return None
        codes = self.modell.codes
        return codes[(tag - self.gueltig_ab).days % len(codes)] if codes else None


# ------------------------------------------------------------------ Plan und Einsätze

class Plan(models.Model):
    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        GEPRUEFT = "GEPRUEFT", "Geprüft"
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"
        ERSETZT = "ERSETZT", "Ersetzt (neue Version)"

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    version = models.PositiveSmallIntegerField("Version", default=1)
    vorgaenger = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="nachfolger", verbose_name="Ersetzt Plan")
    linie = models.ForeignKey("hallenmonitor.Produktionslinie", on_delete=models.PROTECT,
                              related_name="schichtplaene", verbose_name="Produktionslinie")
    von = models.DateField("Von")
    bis = models.DateField("Bis")
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.ENTWURF)
    bemerkung = models.TextField("Bemerkung", blank=True)
    warnungen = models.PositiveIntegerField("Warnungen bei der letzten Prüfung", default=0)
    geprueft_am = models.DateTimeField("Geprüft am", null=True, blank=True)
    geprueft_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    freigegeben_am = models.DateTimeField("Freigegeben am", null=True, blank=True)
    freigegeben_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    ersetzt_am = models.DateTimeField("Ersetzt am", null=True, blank=True)
    pruefsumme = models.CharField("Prüfsumme", max_length=64, blank=True)

    class Meta:
        verbose_name = "Schichtplan"
        verbose_name_plural = "Schichtpläne"
        ordering = ["-von", "linie__code", "-version"]
        indexes = [models.Index(fields=["linie", "status", "von", "bis"], name="schichtplan_linie_zeitraum")]
        constraints = [
            models.CheckConstraint(condition=Q(bis__gte=F("von")), name="schichtplanung_plan_bis_nach_von"),
            models.CheckConstraint(condition=Q(status__in=["ENTWURF", "GEPRUEFT"]) | ~Q(pruefsumme=""),
                                   name="schichtplanung_plan_freigabe_vollstaendig"),
        ]

    def __str__(self):
        return f"{self.nummer} {self.linie.code} {self.von:%d.%m.}–{self.bis:%d.%m.%Y}"

    @property
    def bearbeitbar(self):
        return self.status in (self.Status.ENTWURF, self.Status.GEPRUEFT)

    @property
    def tage(self):
        return (self.bis - self.von).days + 1


PLANFELDER = ["linie", "von", "bis", "bemerkung"]


class Einsatz(models.Model):
    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name="einsaetze", verbose_name="Plan")
    datum = models.DateField("Datum")
    schicht = models.ForeignKey("schichtbuch.Schicht", on_delete=models.PROTECT, related_name="einsaetze",
                                verbose_name="Schicht")
    mitarbeiter = models.ForeignKey("stammdaten.Mitarbeiter", on_delete=models.PROTECT, related_name="schichteinsaetze",
                                    verbose_name="Mitarbeiter")
    arbeitsplatz = models.ForeignKey("stammdaten.Arbeitsplatz", null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="schichteinsaetze", verbose_name="Arbeitsplatz")
    bemerkung = models.CharField("Bemerkung", max_length=200, blank=True)

    class Meta:
        verbose_name = "Einsatz"
        verbose_name_plural = "Einsätze"
        ordering = ["datum", "schicht__reihenfolge", "mitarbeiter__nachname", "mitarbeiter__vorname"]
        indexes = [models.Index(fields=["mitarbeiter", "datum"], name="schichteinsatz_ma_datum")]
        constraints = [models.UniqueConstraint(fields=["plan", "datum", "mitarbeiter"],
                                               name="schichtplanung_einsatz_eindeutig")]

    def __str__(self):
        return f"{self.datum:%d.%m.%Y} {self.schicht.code}: {self.mitarbeiter}"


# ------------------------------------------------------------------ Abwesenheiten

class Abwesenheit(models.Model):
    class Art(models.TextChoices):
        URLAUB = "URLAUB", "Urlaub"
        KRANK = "KRANK", "Arbeitsunfähigkeit"
        SCHULUNG = "SCHULUNG", "Schulung / Dienstreise"
        AUSGLEICH = "AUSGLEICH", "Freizeitausgleich"
        SONSTIGE = "SONSTIGE", "Sonstige Abwesenheit"

    class Status(models.TextChoices):
        BEANTRAGT = "BEANTRAGT", "Beantragt"
        GENEHMIGT = "GENEHMIGT", "Genehmigt"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt"
        STORNIERT = "STORNIERT", "Storniert"

    mitarbeiter = models.ForeignKey("stammdaten.Mitarbeiter", on_delete=models.PROTECT, related_name="abwesenheiten",
                                    verbose_name="Mitarbeiter")
    art = models.CharField("Art", max_length=10, choices=Art.choices, default=Art.URLAUB)
    von = models.DateField("Von")
    bis = models.DateField("Bis")
    grund = models.CharField("Grund / Bemerkung", max_length=300, blank=True,
                             help_text="Nur für Berechtigte sichtbar. Keine Diagnosen erfassen – bei Arbeitsunfähigkeit "
                                       "genügt die Art.")
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.BEANTRAGT)
    erfasst_am = models.DateTimeField("Erfasst am", default=timezone.now)
    erfasst_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    entschieden_am = models.DateTimeField("Entschieden am", null=True, blank=True)
    entschieden_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    entscheidung = models.CharField("Begründung der Entscheidung", max_length=300, blank=True)

    class Meta:
        verbose_name = "Abwesenheit"
        verbose_name_plural = "Abwesenheiten"
        ordering = ["-von", "mitarbeiter__nachname"]
        indexes = [models.Index(fields=["mitarbeiter", "status", "von", "bis"], name="abwesenheit_ma_zeitraum")]
        constraints = [models.CheckConstraint(condition=Q(bis__gte=F("von")),
                                              name="schichtplanung_abwesenheit_bis_nach_von")]

    def __str__(self):
        return f"{self.mitarbeiter}: abwesend {self.von:%d.%m.%Y}–{self.bis:%d.%m.%Y}"

    @property
    def offen(self):
        return self.status == self.Status.BEANTRAGT

    @property
    def tage(self):
        return (self.bis - self.von).days + 1


ABWESENHEITSFELDER = ["mitarbeiter", "art", "von", "bis", "grund"]


# ------------------------------------------------------------------ Schichttausch

class Tausch(models.Model):
    class Status(models.TextChoices):
        BEANTRAGT = "BEANTRAGT", "Beantragt"
        GENEHMIGT = "GENEHMIGT", "Genehmigt"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt"
        ZURUECKGEZOGEN = "ZURUECKGEZOGEN", "Zurückgezogen"

    einsatz = models.ForeignKey(Einsatz, on_delete=models.PROTECT, related_name="tausche", verbose_name="Einsatz")
    abgeber = models.ForeignKey("stammdaten.Mitarbeiter", on_delete=models.PROTECT, related_name="+",
                                verbose_name="Gibt ab")
    uebernehmer = models.ForeignKey("stammdaten.Mitarbeiter", on_delete=models.PROTECT, related_name="+",
                                    verbose_name="Übernimmt")
    begruendung = models.CharField("Begründung", max_length=300, blank=True)
    status = models.CharField("Status", max_length=14, choices=Status.choices, default=Status.BEANTRAGT)
    beantragt_am = models.DateTimeField("Beantragt am", default=timezone.now)
    beantragt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    entschieden_am = models.DateTimeField("Entschieden am", null=True, blank=True)
    entschieden_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    entscheidung = models.CharField("Begründung der Entscheidung", max_length=300, blank=True)
    warnungen = models.JSONField("Warnungen bei der Entscheidung", default=list, blank=True)

    class Meta:
        verbose_name = "Schichttausch"
        verbose_name_plural = "Schichttausche"
        ordering = ["-beantragt_am", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["einsatz"], condition=Q(status="GENEHMIGT"),
                                    name="schichtplanung_tausch_ein_genehmigter"),
            models.CheckConstraint(condition=~Q(abgeber=F("uebernehmer")), name="schichtplanung_tausch_zwei_personen"),
        ]

    def __str__(self):
        return f"Tausch {self.einsatz.datum:%d.%m.%Y} {self.einsatz.schicht.code}: {self.abgeber} → {self.uebernehmer}"

    @property
    def offen(self):
        return self.status == self.Status.BEANTRAGT


# ------------------------------------------------------------------ Protokoll (Hash-Kette)

class Schichtplanprotokoll(models.Model):
    class Aktion(models.TextChoices):
        PLAN_ANGELEGT = "PLAN_ANGELEGT", "Plan angelegt"
        PLAN_GEAENDERT = "PLAN_GEAENDERT", "Plan geändert"
        PLAN_ERZEUGT = "PLAN_ERZEUGT", "Einsätze aus Schichtmodellen erzeugt"
        PLAN_GEPRUEFT = "PLAN_GEPRUEFT", "Plan geprüft"
        PLAN_FREIGEGEBEN = "PLAN_FREIGEGEBEN", "Plan freigegeben"
        PLAN_ERSETZT = "PLAN_ERSETZT", "Plan durch neue Version ersetzt"
        PLAN_GELOESCHT = "PLAN_GELOESCHT", "Plan-Entwurf gelöscht"
        EINSATZ = "EINSATZ", "Einsatz erfasst/geändert"
        EINSATZ_GELOESCHT = "EINSATZ_GELOESCHT", "Einsatz entfernt"
        ABWESENHEIT = "ABWESENHEIT", "Abwesenheit erfasst/geändert"
        ABWESENHEIT_ENTSCHIEDEN = "ABWESENHEIT_ENTSCHIEDEN", "Abwesenheit genehmigt/abgelehnt/storniert"
        TAUSCH_BEANTRAGT = "TAUSCH_BEANTRAGT", "Schichttausch beantragt"
        TAUSCH_ENTSCHIEDEN = "TAUSCH_ENTSCHIEDEN", "Schichttausch entschieden"
        SOLL_IST = "SOLL_IST", "Soll/Ist-Vergleich abgerufen"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now, db_index=True)
    # DO_NOTHING ohne Datenbank-Fremdschlüssel: das Protokoll ist unveränderlich und überdauert gelöschte Entwürfe
    plan = models.ForeignKey(Plan, null=True, blank=True, on_delete=models.DO_NOTHING, related_name="+",
                             db_constraint=False, verbose_name="Plan")
    aktion = models.CharField("Aktion", max_length=24, choices=Aktion.choices)
    objekt = models.CharField("Objekt", max_length=60, blank=True)
    daten = models.JSONField("Daten", default=dict, blank=True)
    grund = models.CharField("Grund", max_length=300, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    benutzername = models.CharField("Benutzername", max_length=150, blank=True)
    vorgaenger_pruefsumme = models.CharField("Prüfsumme Vorgänger", max_length=64, blank=True)
    pruefsumme = models.CharField("Prüfsumme", max_length=64)

    class Meta:
        verbose_name = "Schichtplanprotokoll"
        verbose_name_plural = "Schichtplanprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M} {self.get_aktion_display()}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise SchichtplanFehler("Das Schichtplanprotokoll ist unveränderlich.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise SchichtplanFehler("Das Schichtplanprotokoll ist unveränderlich.")
