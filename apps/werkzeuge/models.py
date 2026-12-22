"""Werkzeug- und Vorrichtungsverwaltung (P6 Feature D2).

* ``Werkzeug`` – einzeln identifizierbares Werkzeug, Vorrichtung oder Form mit Stammplatz im Lager, aktuellem
  Einsatzort (Lager, Arbeitsplatz oder extern), Zustand und Status. Einsatzort, Zustand und Status ändern sich nur
  über ``services`` – jede Änderung erzeugt einen Eintrag im Werkzeugprotokoll.
* ``Reservierung`` – Reservierung eines Werkzeugs für einen Fertigungsauftrag (bzw. Arbeitsgang) in einem
  Zeitraum; aktive Reservierungen desselben Werkzeugs dürfen sich nicht überschneiden. Erledigte und stornierte
  Reservierungen sind unveränderlich (Trigger).
* ``Werkzeugprotokoll`` – unveränderliches Protokoll aller Aktionen mit Einsatzort und Zustand vorher/nachher
  (Nachvollziehbarkeit von Verfügbarkeit und Zuordnung).

Abgrenzung (keine Doppelführung):

* Prüffristen, Wartung, Überholung und Standzeitzähler werden ausschließlich in der **Instandhaltung** geführt
  (Wartungspläne, Zähler, Wartungsaufträge und Störmeldungen mit Objekt „Werkzeug“). Dieses Modul liest sie nur.
* Messende Prüfmittel und Lehren mit Kalibrierpflicht gehören in das Modul **Prüfmittel**.
* Verbrauchswerkzeuge mit Mengenbestand (Wendeplatten, Bohrer …) bleiben Artikel der Art „Werkzeug“ im **Lager**;
  ein Werkzeug kann auf einen solchen Artikel als Werkzeugtyp verweisen, bucht aber keine Lagerbewegungen.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


class WZFehler(Exception):
    """Fachfehler (Status, Verfügbarkeit, Überschneidung) mit deutscher Meldung."""


class Werkzeug(models.Model):
    class Art(models.TextChoices):
        WERKZEUG = "WERKZEUG", "Werkzeug"
        VORRICHTUNG = "VORRICHTUNG", "Vorrichtung"
        FORM = "FORM", "Form / Gesenk"
        SONSTIG = "SONSTIG", "Sonstiges Betriebsmittel"

    class Zustand(models.TextChoices):
        GUT = "GUT", "Gut"
        VERSCHLEISS = "VERSCHLEISS", "Verschleiß – eingeschränkt nutzbar"
        DEFEKT = "DEFEKT", "Defekt"
        REPARATUR = "REPARATUR", "In Reparatur / Überholung"

    class Status(models.TextChoices):
        AKTIV = "AKTIV", "Aktiv"
        GESPERRT = "GESPERRT", "Gesperrt"
        AUSGEMUSTERT = "AUSGEMUSTERT", "Ausgemustert"

    class Ort(models.TextChoices):
        LAGER = "LAGER", "Im Lager (Stammplatz)"
        ARBEITSPLATZ = "ARBEITSPLATZ", "Im Einsatz am Arbeitsplatz"
        EXTERN = "EXTERN", "Extern (Dienstleister, Reparatur)"

    NUTZBARE_ZUSTAENDE = (Zustand.GUT, Zustand.VERSCHLEISS)

    nummer = models.CharField("Werkzeugnummer", max_length=30, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=150)
    art = models.CharField("Art", max_length=12, choices=Art.choices, default=Art.WERKZEUG)
    artikel = models.ForeignKey("stammdaten.Artikel", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="+", verbose_name="Werkzeugtyp (Artikel)",
                                help_text="Optional: Artikel der Art „Werkzeug“, z. B. für gleichartige Exemplare.")
    erzeugnis = models.ForeignKey("stammdaten.Artikel", null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="+", verbose_name="Für Erzeugnis",
                                  help_text="Optional: Artikel, der mit diesem Werkzeug gefertigt wird.")
    hersteller = models.CharField("Hersteller", max_length=100, blank=True)
    typ = models.CharField("Typ / Modell", max_length=100, blank=True)
    seriennummer = models.CharField("Seriennummer", max_length=60, blank=True)
    zeichnung = models.CharField("Zeichnungs-/Werkzeugnummer des Herstellers", max_length=80, blank=True)
    eigentuemer = models.ForeignKey("stammdaten.Geschaeftspartner", null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="+", verbose_name="Eigentümer (Kundenwerkzeug)",
                                    help_text="Leer = eigenes Werkzeug.")
    anlage = models.ForeignKey("anlagen.Anlage", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                               verbose_name="Anlage (Anlagenbuchhaltung)")
    lagerort = models.ForeignKey("lager.Lagerort", null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="+", verbose_name="Stammplatz – Lagerort")
    lagerplatz = models.ForeignKey("lager.Lagerplatz", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+", verbose_name="Stammplatz – Lagerplatz")
    standmenge = models.DecimalField("Standmenge (Lebensdauer)", max_digits=14, decimal_places=2, null=True,
                                     blank=True,
                                     help_text="Maximale Gesamtnutzung in Einheiten des Standzeitzählers der "
                                               "Instandhaltung (z. B. 500 000 Hübe). Leer = ohne Grenze.")
    zustand = models.CharField("Zustand", max_length=11, choices=Zustand.choices, default=Zustand.GUT)
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.AKTIV)
    sperrgrund = models.CharField("Sperr-/Ausmusterungsgrund", max_length=300, blank=True)
    ort = models.CharField("Einsatzort", max_length=12, choices=Ort.choices, default=Ort.LAGER)
    ort_arbeitsplatz = models.ForeignKey("stammdaten.Arbeitsplatz", null=True, blank=True,
                                         on_delete=models.PROTECT, related_name="+",
                                         verbose_name="Arbeitsplatz (Einsatz)")
    ort_extern = models.CharField("Externer Ort / Dienstleister", max_length=150, blank=True)
    ort_seit = models.DateTimeField("Am Einsatzort seit", default=timezone.now)
    ort_reservierung = models.ForeignKey("Reservierung", null=True, blank=True, on_delete=models.PROTECT,
                                         related_name="+", verbose_name="Ausgegeben für Reservierung")
    bemerkung = models.TextField("Bemerkung", blank=True)
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Werkzeug / Vorrichtung"
        verbose_name_plural = "Werkzeuge und Vorrichtungen"
        ordering = ["nummer"]
        constraints = [
            models.CheckConstraint(condition=Q(standmenge__isnull=True) | Q(standmenge__gt=0),
                                   name="wz_standmenge_positiv"),
            models.CheckConstraint(condition=~Q(ort="ARBEITSPLATZ") | Q(ort_arbeitsplatz__isnull=False),
                                   name="wz_ort_arbeitsplatz"),
        ]
        indexes = [models.Index(fields=["status", "ort"], name="wz_status_ort")]

    def __str__(self):
        return f"{self.nummer} {self.bezeichnung}"

    def delete(self, *args, **kwargs):
        raise WZFehler("Werkzeuge werden nicht gelöscht – bitte ausmustern.")

    @property
    def stammplatz_text(self):
        if not self.lagerort_id:
            return "–"
        text = self.lagerort.code
        if self.lagerplatz_id:
            text += f" / {self.lagerplatz.code}"
        return text

    @property
    def ort_text(self):
        if self.ort == self.Ort.ARBEITSPLATZ and self.ort_arbeitsplatz_id:
            return f"{self.ort_arbeitsplatz.code} {self.ort_arbeitsplatz.bezeichnung}"
        if self.ort == self.Ort.EXTERN:
            return f"Extern: {self.ort_extern}" if self.ort_extern else "Extern"
        return f"Lager {self.stammplatz_text}" if self.lagerort_id else "Lager"


class Reservierung(models.Model):
    class Status(models.TextChoices):
        RESERVIERT = "RESERVIERT", "Reserviert"
        AUSGEGEBEN = "AUSGEGEBEN", "Ausgegeben"
        ERLEDIGT = "ERLEDIGT", "Erledigt (zurückgegeben)"
        STORNIERT = "STORNIERT", "Storniert"

    AKTIVE_STATI = (Status.RESERVIERT, Status.AUSGEGEBEN)

    werkzeug = models.ForeignKey(Werkzeug, on_delete=models.PROTECT, related_name="reservierungen",
                                 verbose_name="Werkzeug")
    auftrag = models.ForeignKey("produktion.Fertigungsauftrag", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="werkzeugreservierungen", verbose_name="Fertigungsauftrag")
    arbeitsgang = models.ForeignKey("produktion.FAArbeitsgang", null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="+", verbose_name="Arbeitsgang")
    arbeitsplatz = models.ForeignKey("stammdaten.Arbeitsplatz", null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", verbose_name="Arbeitsplatz",
                                     help_text="Leer = Arbeitsplatz des Arbeitsgangs.")
    von = models.DateField("Von")
    bis = models.DateField("Bis")
    zweck = models.CharField("Zweck / Bemerkung", max_length=300, blank=True,
                             help_text="Pflicht, wenn kein Fertigungsauftrag angegeben ist.")
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.RESERVIERT)
    ausgegeben_am = models.DateTimeField("Ausgegeben am", null=True, blank=True)
    erledigt_am = models.DateTimeField("Erledigt am", null=True, blank=True)
    stornogrund = models.CharField("Stornogrund", max_length=300, blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)

    class Meta:
        verbose_name = "Werkzeugreservierung"
        verbose_name_plural = "Werkzeugreservierungen"
        ordering = ["von", "pk"]
        constraints = [models.CheckConstraint(condition=Q(bis__gte=models.F("von")), name="wz_res_zeitraum")]
        indexes = [models.Index(fields=["werkzeug", "status", "von"], name="wz_res_werkzeug_status")]

    def __str__(self):
        return f"{self.werkzeug.nummer} {self.von:%d.%m.%Y}–{self.bis:%d.%m.%Y}"

    def delete(self, *args, **kwargs):
        raise WZFehler("Reservierungen werden nicht gelöscht – bitte stornieren.")

    @property
    def ist_aktiv(self):
        return self.status in self.AKTIVE_STATI

    @property
    def bezug_text(self):
        if self.auftrag_id:
            text = self.auftrag.nummer
            if self.arbeitsgang_id:
                text += f" / AG {self.arbeitsgang.position}"
            return text
        return self.zweck or "–"


class Werkzeugprotokoll(models.Model):
    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Werkzeug angelegt"
        GEAENDERT = "GEAENDERT", "Stammdaten geändert"
        RESERVIERT = "RESERVIERT", "Reserviert"
        RES_GEAENDERT = "RES_GEAEND", "Reservierung geändert"
        RES_STORNIERT = "RES_STORNO", "Reservierung storniert"
        AUSGABE = "AUSGABE", "Ausgabe an Arbeitsplatz"
        UMSETZUNG = "UMSETZUNG", "Umsetzung an anderen Arbeitsplatz"
        EXTERN = "EXTERN", "Übergabe extern"
        RUECKGABE = "RUECKGABE", "Rückgabe ins Lager"
        ZUSTAND = "ZUSTAND", "Zustand geändert"
        GESPERRT = "GESPERRT", "Gesperrt"
        ENTSPERRT = "ENTSPERRT", "Entsperrt"
        AUSGEMUSTERT = "AUSGEMUSTERT", "Ausgemustert"
        NUTZUNG = "NUTZUNG", "Nutzung an Standzeitzähler übergeben"
        STOERUNG = "STOERUNG", "Störmeldung an Instandhaltung"

    werkzeug = models.ForeignKey(Werkzeug, on_delete=models.PROTECT, related_name="protokoll")
    reservierung = models.ForeignKey(Reservierung, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="protokoll")
    aktion = models.CharField("Aktion", max_length=12, choices=Aktion.choices)
    ort_vorher = models.CharField("Einsatzort vorher", max_length=200, blank=True)
    ort_nachher = models.CharField("Einsatzort nachher", max_length=200, blank=True)
    zustand_vorher = models.CharField("Zustand vorher", max_length=11, choices=Werkzeug.Zustand.choices, blank=True)
    zustand_nachher = models.CharField("Zustand nachher", max_length=11, choices=Werkzeug.Zustand.choices,
                                       blank=True)
    menge = models.DecimalField("Nutzung (Zählereinheiten)", max_digits=14, decimal_places=2, null=True,
                                blank=True)
    text = models.CharField("Text", max_length=500, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now)

    class Meta:
        verbose_name = "Werkzeugprotokoll"
        verbose_name_plural = "Werkzeugprotokoll"
        ordering = ["-zeitpunkt", "-pk"]
        indexes = [models.Index(fields=["werkzeug", "-zeitpunkt"], name="wz_prot_werkzeug_zeit")]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.werkzeug.nummer} {self.get_aktion_display()}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise WZFehler("Protokolleinträge sind unveränderlich.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise WZFehler("Protokolleinträge können nicht gelöscht werden.")
