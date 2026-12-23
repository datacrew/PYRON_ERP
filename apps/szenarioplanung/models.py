"""Szenarioplanung (P6 Feature D5).

* ``Szenario`` – eine benannte Simulation mit Betrachtungszeitraum und Status (Entwurf → abgeschlossen bzw.
  verworfen). Nummer über den Nummernkreis „SZENARIO" (``apps.core.nummernkreise``).
* ``Annahme`` – eine Abweichung vom Ist-Zustand, die nur in der Simulation gilt: Materialverspätung (Artikel,
  optional eine Bestellung, Verzug in Tagen), Zusatzschicht (Arbeitsplatz oder alle, Zeitraum, zusätzliche Stunden
  je Tag) oder Maschinenausfall (Arbeitsplatz, Zeitraum, ganztägig oder Stunden je Tag).
* ``Lauf`` – ein Simulationsergebnis mit eingefrorenen Annahmen, Datenstand und Ergebnis je Auftrag/Arbeitsplatz
  (unveränderlich, Trigger).
* ``Protokoll`` – unveränderliches Protokoll aller Änderungen und Läufe eines Szenarios (Trigger).

Die Szenarioplanung liest Fertigung, Stammdaten, Lager und Einkauf ausschließlich. Annahmen werden nie in
Ausfallzeiten, Betriebskalender, Bestellungen oder Planungsdaten übertragen.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL
NUMMERNKREIS = "SZENARIO"


class SzenarioFehler(Exception):
    """Fachfehler der Szenarioplanung mit deutscher Meldung."""


class Szenario(models.Model):
    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Abgeschlossen"
        VERWORFEN = "VERWORFEN", "Verworfen"

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=150)
    beschreibung = models.TextField("Beschreibung / Fragestellung", blank=True)
    von = models.DateField("Betrachtung von",
                           help_text="Zeitraum für Auslastung und Kennzahlen; die Simulation plant alle offenen "
                                     "Aufträge.")
    bis = models.DateField("Betrachtung bis")
    status = models.CharField("Status", max_length=15, choices=Status.choices, default=Status.ENTWURF)
    entscheidung = models.TextField("Entscheidung / Ergebnis", blank=True,
                                    help_text="Beim Abschließen: welche Maßnahme wurde beschlossen?")
    entscheidungslauf = models.ForeignKey("Lauf", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                          verbose_name="Entscheidungsgrundlage")
    kopiert_von = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="kopien",
                                    verbose_name="Kopiert von")
    annahmen_stand = models.DateTimeField("Annahmen zuletzt geändert", default=timezone.now)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                     verbose_name="Angelegt von")
    erstellt_am = models.DateTimeField("Angelegt am", default=timezone.now)
    geaendert_am = models.DateTimeField("Geändert am", default=timezone.now)
    abgeschlossen_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name="+", verbose_name="Abgeschlossen/verworfen von")
    abgeschlossen_am = models.DateTimeField("Abgeschlossen/verworfen am", null=True, blank=True)

    class Meta:
        verbose_name = "Szenario"
        verbose_name_plural = "Szenarien"
        ordering = ["-erstellt_am", "-pk"]
        indexes = [models.Index(fields=["status", "-erstellt_am"], name="sz_szenario_status")]
        constraints = [models.CheckConstraint(condition=Q(bis__gte=models.F("von")), name="sz_szenario_zeitraum")]

    def __str__(self):
        return f"{self.nummer} {self.bezeichnung}"

    @property
    def bearbeitbar(self):
        return self.status == self.Status.ENTWURF


class Annahme(models.Model):
    class Art(models.TextChoices):
        MATERIAL = "MATERIAL", "Materialverspätung"
        ZUSATZSCHICHT = "ZUSATZSCHICHT", "Zusatzschicht"
        AUSFALL = "AUSFALL", "Maschinenausfall"

    szenario = models.ForeignKey(Szenario, on_delete=models.PROTECT, related_name="annahmen",
                                 verbose_name="Szenario")
    art = models.CharField("Art", max_length=15, choices=Art.choices)
    artikel = models.ForeignKey("stammdaten.Artikel", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="+", verbose_name="Material")
    bestellung = models.ForeignKey("einkauf.Bestellung", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+", verbose_name="Nur Bestellung",
                                   help_text="Optional: nur diese Bestellung verspätet sich (leer = alle offenen "
                                             "Bestellungen des Materials).")
    verzug_tage = models.PositiveIntegerField("Verzug (Kalendertage)", null=True, blank=True)
    arbeitsplatz = models.ForeignKey("stammdaten.Arbeitsplatz", null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", verbose_name="Arbeitsplatz",
                                     help_text="Bei Zusatzschicht leer = alle aktiven Arbeitsplätze.")
    von = models.DateField("Von", null=True, blank=True)
    bis = models.DateField("Bis", null=True, blank=True)
    stunden_je_tag = models.DecimalField("Stunden je Tag", max_digits=4, decimal_places=2, null=True, blank=True,
                                         help_text="Zusatzschicht: zusätzliche Stunden je Tag (Pflicht). "
                                                   "Maschinenausfall: Ausfallstunden je Tag, leer = ganztägig.")
    bemerkung = models.CharField("Bemerkung", max_length=200, blank=True)
    erstellt_am = models.DateTimeField("Angelegt am", default=timezone.now)

    class Meta:
        verbose_name = "Annahme"
        verbose_name_plural = "Annahmen"
        ordering = ["szenario", "pk"]
        constraints = [models.CheckConstraint(condition=Q(bis__isnull=True) | Q(von__isnull=True)
                                              | Q(bis__gte=models.F("von")), name="sz_annahme_zeitraum")]

    def __str__(self):
        return self.text()

    def text(self):
        """Lesbare Beschreibung der Annahme (auch für das eingefrorene Abbild im Lauf)."""
        zeitraum = ""
        if self.von and self.bis:
            zeitraum = (f"am {self.von:%d.%m.%Y}" if self.von == self.bis
                        else f"vom {self.von:%d.%m.%Y} bis {self.bis:%d.%m.%Y}")
        stunden = f"{self.stunden_je_tag:g}".replace(".", ",") if self.stunden_je_tag is not None else ""
        if self.art == self.Art.MATERIAL:
            ziel = f"{self.artikel.artikelnummer} {self.artikel.bezeichnung}" if self.artikel_id else "?"
            nur = f" (nur Bestellung {self.bestellung.nummer or self.bestellung.pk})" if self.bestellung_id else ""
            return f"Materialverspätung: {ziel}{nur} kommt {self.verzug_tage or 0} Tage später"
        platz = self.arbeitsplatz.code if self.arbeitsplatz_id else "alle Arbeitsplätze"
        if self.art == self.Art.ZUSATZSCHICHT:
            return f"Zusatzschicht: {platz} +{stunden} h je Tag {zeitraum}"
        umfang = f"{stunden} h je Tag" if stunden else "ganztägig"
        return f"Maschinenausfall: {platz} {umfang} {zeitraum}"

    def abbild(self):
        """Eingefrorenes Abbild für den Lauf (nur Grundtypen)."""
        return {"id": self.pk, "art": self.art, "art_label": self.get_art_display(), "text": self.text(),
                "artikel_id": self.artikel_id, "bestellung_id": self.bestellung_id, "verzug_tage": self.verzug_tage,
                "arbeitsplatz_id": self.arbeitsplatz_id,
                "von": self.von.isoformat() if self.von else None, "bis": self.bis.isoformat() if self.bis else None,
                "stunden_je_tag": str(self.stunden_je_tag) if self.stunden_je_tag is not None else None,
                "bemerkung": self.bemerkung}


class _Unveraenderlich(models.Model):
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.pk:
            raise SzenarioFehler(f"{self._meta.verbose_name} ist unveränderlich.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise SzenarioFehler(f"{self._meta.verbose_name} kann nicht gelöscht werden.")


class Lauf(_Unveraenderlich):
    """Ein Simulationslauf. ``ergebnis`` enthält Basis und Szenario je Auftrag und Arbeitsplatz (siehe
    ``simulation.simulieren``); die Summenfelder dienen Listen und Kennzahlen ohne JSON-Auswertung."""

    szenario = models.ForeignKey(Szenario, on_delete=models.PROTECT, related_name="laeufe", verbose_name="Szenario")
    zeitpunkt = models.DateTimeField("Gerechnet am", default=timezone.now)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                 verbose_name="Gerechnet von")
    annahmen = models.JSONField("Annahmen (Abbild)", default=list)
    ergebnis = models.JSONField("Ergebnis", default=dict)
    hinweise = models.JSONField("Datenhinweise", default=list, blank=True)
    auftraege = models.PositiveIntegerField("Simulierte Aufträge", default=0)
    verschoben = models.PositiveIntegerField("Später fertig", default=0)
    frueher = models.PositiveIntegerField("Früher fertig", default=0)
    neu_gefaehrdet = models.PositiveIntegerField("Neu gefährdete Endtermine", default=0)
    entlastet = models.PositiveIntegerField("Nicht mehr gefährdet", default=0)
    max_verschiebung_tage = models.IntegerField("Größte Verschiebung (Tage)", default=0)
    dauer_ms = models.PositiveIntegerField("Dauer (ms)", default=0)

    class Meta:
        verbose_name = "Simulationslauf"
        verbose_name_plural = "Simulationsläufe"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"Simulation {self.szenario.nummer} {timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M}"


class Protokoll(_Unveraenderlich):
    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Angelegt"
        KOPIERT = "KOPIERT", "Als Kopie angelegt"
        GEAENDERT = "GEAENDERT", "Kopfdaten geändert"
        ANNAHME_NEU = "ANNAHME_NEU", "Annahme hinzugefügt"
        ANNAHME_GEAENDERT = "ANNAHME_AE", "Annahme geändert"
        ANNAHME_ENTFERNT = "ANNAHME_DEL", "Annahme entfernt"
        GERECHNET = "GERECHNET", "Simulation gerechnet"
        ABGESCHLOSSEN = "ABGESCHL", "Abgeschlossen"
        VERWORFEN = "VERWORFEN", "Verworfen"
        WIEDER_GEOEFFNET = "GEOEFFNET", "Wieder geöffnet"

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now)
    szenario = models.ForeignKey(Szenario, on_delete=models.PROTECT, related_name="protokoll",
                                 verbose_name="Szenario")
    aktion = models.CharField("Aktion", max_length=12, choices=Aktion.choices)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                 verbose_name="Benutzer")
    text = models.CharField("Text", max_length=500, blank=True)

    class Meta:
        verbose_name = "Szenarioprotokoll"
        verbose_name_plural = "Szenarioprotokoll"
        ordering = ["-zeitpunkt", "-pk"]
        indexes = [models.Index(fields=["-zeitpunkt"], name="sz_prot_zeit")]

    def __str__(self):
        return f"{timezone.localtime(self.zeitpunkt):%d.%m.%Y %H:%M} {self.get_aktion_display()}"
