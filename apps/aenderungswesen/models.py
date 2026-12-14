"""Stücklistenrevisionen & Änderungswesen (P5 Feature E7, ECO = Engineering Change Order).

Revisionen sind die bestehenden ``stammdaten.Stueckliste`` bzw. ``stammdaten.Arbeitsplan`` (Feld „Version“ =
Revisionsnummer) mit den Revisionsfeldern Status, „gültig ab“ (Datum) und „gültig ab Charge“; es gibt keine
doppelten Stücklistenmodelle.

* ``Aenderungsantrag`` – Änderungsantrag (ECO) für ein Erzeugnis mit Grund, Beschreibung, Gültigkeit und
  Freigabe-Workflow Entwurf → Beantragt → Freigegeben (bzw. Abgelehnt / Zurückgezogen, Rückgabe zur
  Überarbeitung). Er verweist auf die Ausgangsrevisionen (alt) und die neuen Revisionsentwürfe (neu).
  Freigegebene, abgelehnte und zurückgezogene Anträge sind per Trigger unveränderbar; Anträge sind nicht löschbar.
* ``AenderungsProtokoll`` – unveränderliche Änderungshistorie (Anträge, Revisionspositionen, Statuswechsel,
  Freigabe, umgestellte Fertigungsaufträge) mit SHA-256 je Freigabe-Nachweis.
"""
import hashlib

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.stammdaten.models import Arbeitsplan, Artikel, Stueckliste

BENUTZER = settings.AUTH_USER_MODEL


def sha256(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


class ECOFehler(Exception):
    """Fachfehler im Änderungswesen (Status, Pflichtangaben, Rechte-Trennung) mit deutscher Meldung."""


class Aenderungsantrag(models.Model):
    class Status(models.TextChoices):
        ENTWURF = "ENTWURF", "Entwurf"
        BEANTRAGT = "BEANTRAGT", "Beantragt (zur Freigabe)"
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt"
        ZURUECKGEZOGEN = "ZURUECKGEZOGEN", "Zurückgezogen"

    class Grund(models.TextChoices):
        KONSTRUKTION = "KONSTRUKTION", "Konstruktionsänderung"
        KUNDE = "KUNDE", "Kundenwunsch"
        LIEFERANT = "LIEFERANT", "Lieferant / Material"
        QUALITAET = "QUALITAET", "Qualität / Reklamation"
        KOSTEN = "KOSTEN", "Kostensenkung"
        FERTIGUNG = "FERTIGUNG", "Fertigung / Verfahren"
        NORM = "NORM", "Norm / Gesetz"
        SONSTIG = "SONSTIG", "Sonstiges"

    class Prioritaet(models.TextChoices):
        NIEDRIG = "NIEDRIG", "Niedrig"
        NORMAL = "NORMAL", "Normal"
        HOCH = "HOCH", "Hoch"
        SOFORT = "SOFORT", "Sofort"

    OFFENE_STATI = (Status.ENTWURF, Status.BEANTRAGT)
    ENDSTATI = (Status.FREIGEGEBEN, Status.ABGELEHNT, Status.ZURUECKGEZOGEN)

    nummer = models.CharField("ECO-Nummer", max_length=30, unique=True)
    titel = models.CharField("Titel", max_length=200)
    artikel = models.ForeignKey(Artikel, on_delete=models.PROTECT, related_name="aenderungsantraege",
                                verbose_name="Erzeugnis")
    grund = models.CharField("Änderungsgrund", max_length=14, choices=Grund.choices, default=Grund.KONSTRUKTION)
    prioritaet = models.CharField("Priorität", max_length=8, choices=Prioritaet.choices,
                                  default=Prioritaet.NORMAL)
    beschreibung = models.TextField("Beschreibung der Änderung", blank=True)
    referenz = models.CharField("Referenz", max_length=100, blank=True,
                                help_text="z. B. Zeichnungsindex, Kundenanfrage, Reklamations- oder 8D-Nummer")
    status = models.CharField("Status", max_length=14, choices=Status.choices, default=Status.ENTWURF)
    gueltig_ab = models.DateField("Gültig ab", null=True, blank=True,
                                  help_text="Ab diesem Datum verwenden neue Fertigungsaufträge die neue Revision "
                                            "(leer = ab Freigabe).")
    gueltig_ab_charge = models.CharField("Gültig ab Charge", max_length=60, blank=True,
                                         help_text="Optional: neue Revision nur für Fertigungsaufträge ab dieser "
                                                   "Charge des Erzeugnisses.")
    entwuerfe_umstellen = models.BooleanField(
        "FA-Entwürfe umstellen", default=True,
        help_text="Bei Freigabe Fertigungsaufträge im Status „Entwurf“ auf die neue Revision umstellen, sofern sie "
                  "zum Starttermin gilt. Freigegebene und laufende Aufträge bleiben immer unverändert.")
    stueckliste_alt = models.ForeignKey(Stueckliste, null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="+", verbose_name="Stückliste (Ausgang)")
    stueckliste_neu = models.ForeignKey(Stueckliste, null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="aenderungsantraege", verbose_name="Stückliste (neue Revision)")
    arbeitsplan_alt = models.ForeignKey(Arbeitsplan, null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="+", verbose_name="Arbeitsplan (Ausgang)")
    arbeitsplan_neu = models.ForeignKey(Arbeitsplan, null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="aenderungsantraege", verbose_name="Arbeitsplan (neue Revision)")
    beantragt_am = models.DateTimeField("Beantragt am", null=True, blank=True)
    beantragt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                      verbose_name="Beantragt von")
    entschieden_am = models.DateTimeField("Entschieden am", null=True, blank=True)
    entschieden_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+", verbose_name="Entschieden von")
    entscheidung_text = models.CharField("Begründung / Entscheidung", max_length=500, blank=True)
    nachweis = models.TextField("Freigabe-Nachweis", blank=True)
    nachweis_pruefsumme = models.CharField("Prüfsumme (SHA-256)", max_length=64, blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                     verbose_name="Angelegt von")
    erstellt_am = models.DateTimeField("Angelegt am", default=timezone.now)

    class Meta:
        verbose_name = "Änderungsantrag (ECO)"
        verbose_name_plural = "Änderungsanträge (ECO)"
        ordering = ["-erstellt_am", "-pk"]
        indexes = [models.Index(fields=["status", "artikel"], name="eco_status_artikel")]
        constraints = [models.CheckConstraint(
            condition=Q(stueckliste_neu__isnull=False) | Q(arbeitsplan_neu__isnull=False), name="eco_revision_noetig")]

    def __str__(self):
        return f"{self.nummer} {self.titel}"

    @property
    def ist_offen(self):
        return self.status in self.OFFENE_STATI

    @property
    def bearbeitbar(self):
        return self.status == self.Status.ENTWURF

    @property
    def nachweis_ok(self):
        if not self.nachweis_pruefsumme:
            return None
        return sha256(self.nachweis) == self.nachweis_pruefsumme


class AenderungsProtokoll(models.Model):
    class Aktion(models.TextChoices):
        ANGELEGT = "ANGELEGT", "Änderungsantrag angelegt"
        GEAENDERT = "GEAENDERT", "Antrag bearbeitet"
        POSITION = "POSITION", "Revisionsentwurf geändert"
        BEANTRAGT = "BEANTRAGT", "Zur Freigabe beantragt"
        ZURUECKGEWIESEN = "ZURUECKGEW", "Zur Überarbeitung zurückgegeben"
        FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt"
        ZURUECKGEZOGEN = "ZURUECKGEZ", "Zurückgezogen"
        EINGEFROREN = "EINGEFROREN", "Bestandsrevision eingefroren"
        FA_UMGESTELLT = "FA_UMGEST", "FA-Entwurf umgestellt"

    aktion = models.CharField("Aktion", max_length=12, choices=Aktion.choices)
    antrag = models.ForeignKey(Aenderungsantrag, null=True, blank=True, on_delete=models.PROTECT,
                               related_name="protokoll", verbose_name="Änderungsantrag")
    artikel = models.ForeignKey(Artikel, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                verbose_name="Erzeugnis")
    bezug = models.CharField("Bezug", max_length=60, blank=True)
    text = models.CharField("Text", max_length=500, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)

    class Meta:
        verbose_name = "Änderungsprotokoll"
        verbose_name_plural = "Änderungsprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.bezug} {self.get_aktion_display()}"
