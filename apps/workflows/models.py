"""Workflows / Freigabeketten (P3 Feature 10).

* ``Workflowdefinition`` – konfigurierbare Freigabekette für einen Prozess (z. B. Bestellfreigabe) mit Bedingungen
  (Betrag ab, Kostenstelle) und Regeln (Selbstfreigabe verboten, automatische Ausführung nach Genehmigung).
* ``Definitionsschritt`` – Stufe der Kette: Genehmiger (Benutzer, Profil/Gruppe oder Modulrecht „freigeben"),
  optionale Betragsschwelle, Frist in Stunden und Eskalationsziel.
* ``Vertretung`` – Abwesenheitsvertretung: der Vertreter darf im Zeitraum an Stelle des Vertretenen entscheiden.
* ``Workflowinstanz`` – ein konkreter Freigabevorgang für ein Objekt (generischer Bezug). Die Schritte werden beim
  Start aus der Definition kopiert (``Instanzschritt``), spätere Änderungen an der Definition wirken nicht zurück.
* ``Workflowprotokoll`` – unveränderliches Audit-Protokoll (nur Anfügen, zusätzlich per Datenbank-Trigger).
"""
from django.conf import settings
from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL


class WorkflowFehler(Exception):
    """Fachlicher Fehler der Workflows (wird dem Benutzer angezeigt, API: 409)."""


class Genehmigerart(models.TextChoices):
    BENUTZER = "BENUTZER", "Bestimmter Benutzer"
    GRUPPE = "GRUPPE", "Profil / Gruppe (ein Mitglied genügt)"
    MODULRECHT = "MODULRECHT", "Wer im Fachmodul freigeben darf"


def _frist_standard():
    return getattr(settings, "ERP_WORKFLOW_FRIST_STUNDEN", 48)


class Workflowdefinition(models.Model):
    name = models.CharField("Bezeichnung", max_length=120)
    prozess = models.CharField("Prozess", max_length=40, db_index=True,
                               help_text="Welcher Vorgang durch diese Kette freigegeben wird.")
    beschreibung = models.TextField("Beschreibung", blank=True)
    aktiv = models.BooleanField("Aktiv", default=True,
                                help_text="Nur aktive Definitionen lösen eine Freigabepflicht aus.")
    betrag_ab = models.DecimalField("Gilt ab Betrag (netto)", max_digits=14, decimal_places=2, null=True, blank=True,
                                    help_text="Leer = für alle Beträge. Gelten mehrere Definitionen, gewinnt die mit "
                                              "der höchsten Schwelle.")
    kostenstelle = models.CharField("Nur Kostenstelle", max_length=20, blank=True,
                                    help_text="Optional: gilt nur für Vorgänge dieser Kostenstelle (wo vorhanden).")
    selbstfreigabe_verboten = models.BooleanField(
        "Vier-Augen-Prinzip", default=True,
        help_text="Antragsteller und Ersteller des Vorgangs dürfen keinen Schritt selbst genehmigen.")
    automatisch_ausfuehren = models.BooleanField(
        "Nach Genehmigung automatisch ausführen", default=True,
        help_text="Z. B. Bestellung freigeben (Nummernvergabe), Rechnung buchen, Investition genehmigen. Sonst "
                  "führt der Sachbearbeiter die Aktion nach der Genehmigung selbst aus.")
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Workflow-Definition"
        verbose_name_plural = "Workflow-Definitionen"
        ordering = ["prozess", "-betrag_ab", "name"]

    def __str__(self):
        return self.name

    @property
    def prozess_text(self):
        from .prozesse import holen

        p = holen(self.prozess)
        return p.name if p else self.prozess

    def clean(self):
        from .prozesse import holen

        if self.prozess and not holen(self.prozess):
            raise ValidationError({"prozess": "Unbekannter Prozess."})
        if self.betrag_ab is not None and self.betrag_ab < 0:
            raise ValidationError({"betrag_ab": "Der Betrag darf nicht negativ sein."})


class _GenehmigerFelder(models.Model):
    """Gemeinsame Felder von Definitions- und Instanzschritt."""

    reihenfolge = models.PositiveSmallIntegerField("Reihenfolge", default=10)
    name = models.CharField("Bezeichnung", max_length=100, help_text="z. B. „Abteilungsleitung“")
    art = models.CharField("Genehmiger", max_length=12, choices=Genehmigerart.choices, default=Genehmigerart.GRUPPE)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                 verbose_name="Benutzer")
    gruppe = models.ForeignKey(Group, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                               verbose_name="Profil / Gruppe")
    betrag_ab = models.DecimalField("Nur ab Betrag", max_digits=14, decimal_places=2, null=True, blank=True,
                                    help_text="Leer = immer. Darunter wird der Schritt übersprungen.")
    frist_stunden = models.PositiveIntegerField("Frist (Stunden)", default=_frist_standard,
                                                help_text="Danach wird eskaliert bzw. erinnert. 0 = keine Frist.")
    eskalation_benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.PROTECT,
                                            related_name="+", verbose_name="Eskalation an Benutzer")
    eskalation_gruppe = models.ForeignKey(Group, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                                          verbose_name="Eskalation an Profil / Gruppe")

    class Meta:
        abstract = True

    def genehmiger_text(self, modul=""):
        if self.art == Genehmigerart.BENUTZER:
            return str(self.benutzer) if self.benutzer_id else "–"
        if self.art == Genehmigerart.GRUPPE:
            return f"Profil {self.gruppe}" if self.gruppe_id else "–"
        return f"Freigaberecht {modul or getattr(self, 'modul', '')}".strip()

    def eskalation_text(self):
        teile = [str(self.eskalation_benutzer)] if self.eskalation_benutzer_id else []
        if self.eskalation_gruppe_id:
            teile.append(f"Profil {self.eskalation_gruppe}")
        return ", ".join(teile)


class Definitionsschritt(_GenehmigerFelder):
    definition = models.ForeignKey(Workflowdefinition, on_delete=models.CASCADE, related_name="schritte")

    class Meta:
        verbose_name = "Definitionsschritt"
        verbose_name_plural = "Definitionsschritte"
        ordering = ["definition", "reihenfolge", "pk"]

    def __str__(self):
        return f"{self.reihenfolge}. {self.name}"

    def clean(self):
        if self.art == Genehmigerart.BENUTZER and not self.benutzer_id:
            raise ValidationError({"benutzer": "Bitte einen Benutzer wählen."})
        if self.art == Genehmigerart.GRUPPE and not self.gruppe_id:
            raise ValidationError({"gruppe": "Bitte ein Profil bzw. eine Gruppe wählen."})


class Vertretung(models.Model):
    benutzer = models.ForeignKey(BENUTZER, on_delete=models.CASCADE, related_name="workflow_vertretungen",
                                 verbose_name="Vertretener Benutzer")
    vertreter = models.ForeignKey(BENUTZER, on_delete=models.CASCADE, related_name="workflow_vertritt",
                                  verbose_name="Vertreter")
    von = models.DateField("Von")
    bis = models.DateField("Bis")
    grund = models.CharField("Grund", max_length=120, blank=True, help_text="z. B. Urlaub")
    aktiv = models.BooleanField("Aktiv", default=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)

    class Meta:
        verbose_name = "Vertretung"
        verbose_name_plural = "Vertretungen"
        ordering = ["-von", "-pk"]
        constraints = [
            models.CheckConstraint(condition=~Q(benutzer=models.F("vertreter")), name="wf_vertretung_nicht_selbst"),
            models.CheckConstraint(condition=Q(bis__gte=models.F("von")), name="wf_vertretung_zeitraum"),
        ]
        indexes = [models.Index(fields=["vertreter", "aktiv", "bis"], name="wf_vertretung_idx")]

    def __str__(self):
        return f"{self.vertreter} vertritt {self.benutzer} ({self.von:%d.%m.%Y}–{self.bis:%d.%m.%Y})"

    def clean(self):
        if self.benutzer_id and self.benutzer_id == self.vertreter_id:
            raise ValidationError({"vertreter": "Man kann sich nicht selbst vertreten."})
        if self.von and self.bis and self.bis < self.von:
            raise ValidationError({"bis": "Das Ende liegt vor dem Beginn."})


class Workflowinstanz(models.Model):
    class Status(models.TextChoices):
        LAEUFT = "LAEUFT", "Läuft"
        GENEHMIGT = "GENEHMIGT", "Genehmigt"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt"
        ABGEBROCHEN = "ABGEBROCHEN", "Abgebrochen"

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    definition = models.ForeignKey(Workflowdefinition, on_delete=models.PROTECT, related_name="instanzen")
    prozess = models.CharField("Prozess", max_length=40)
    content_type = models.ForeignKey(ContentType, on_delete=models.PROTECT, related_name="+")
    objekt_id = models.PositiveBigIntegerField("Objekt-ID")
    objekt_text = models.CharField("Vorgang", max_length=250)
    betrag = models.DecimalField("Betrag (netto)", max_digits=14, decimal_places=2, default=0)
    kostenstelle = models.CharField("Kostenstelle", max_length=20, blank=True)
    status = models.CharField("Status", max_length=12, choices=Status.choices, default=Status.LAEUFT)
    kommentar = models.TextField("Begründung des Antrags", blank=True)
    gestartet_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                      verbose_name="Antragsteller")
    ersteller_id = models.PositiveIntegerField("Ersteller des Vorgangs (Benutzer-ID)", null=True, blank=True)
    gestartet_am = models.DateTimeField("Gestartet am", default=timezone.now)
    abgeschlossen_am = models.DateTimeField("Abgeschlossen am", null=True, blank=True)
    ausgefuehrt_am = models.DateTimeField("Ausgeführt am", null=True, blank=True)
    ausfuehrung_fehler = models.TextField("Fehler bei der Ausführung", blank=True)

    class Meta:
        verbose_name = "Freigabevorgang"
        verbose_name_plural = "Freigabevorgänge"
        ordering = ["-gestartet_am", "-pk"]
        constraints = [models.UniqueConstraint(fields=["content_type", "objekt_id"], condition=Q(status="LAEUFT"),
                                               name="wf_eine_laufende_instanz")]
        indexes = [models.Index(fields=["content_type", "objekt_id"], name="wf_instanz_objekt_idx"),
                   models.Index(fields=["status", "-gestartet_am"], name="wf_instanz_status_idx")]

    def __str__(self):
        return f"{self.nummer} – {self.objekt_text}"

    @property
    def prozess_obj(self):
        from .prozesse import holen

        return holen(self.prozess)

    @property
    def prozess_text(self):
        p = self.prozess_obj
        return p.name if p else self.prozess

    def objekt(self):
        p = self.prozess_obj
        return p.objekt(self.objekt_id) if p else None

    def objekt_url(self):
        p = self.prozess_obj
        return p.url_fuer(self.objekt_id) if p else ""


class Instanzschritt(_GenehmigerFelder):
    class Status(models.TextChoices):
        WARTET = "WARTET", "Wartet"
        OFFEN = "OFFEN", "Offen"
        GENEHMIGT = "GENEHMIGT", "Genehmigt"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt"
        UEBERSPRUNGEN = "UEBERSPRUNGEN", "Übersprungen (Betrag)"
        ABGEBROCHEN = "ABGEBROCHEN", "Entfallen"

    instanz = models.ForeignKey(Workflowinstanz, on_delete=models.CASCADE, related_name="schritte")
    modul = models.CharField("Fachmodul", max_length=40, blank=True)
    status = models.CharField("Status", max_length=14, choices=Status.choices, default=Status.WARTET)
    aktiviert_am = models.DateTimeField("Aktiviert am", null=True, blank=True)
    faellig_am = models.DateTimeField("Fällig am", null=True, blank=True)
    eskaliert_am = models.DateTimeField("Eskaliert am", null=True, blank=True)
    erledigt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                     verbose_name="Entschieden von")
    vertretung_fuer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+", verbose_name="In Vertretung für")
    erledigt_am = models.DateTimeField("Entschieden am", null=True, blank=True)
    kommentar = models.TextField("Kommentar", blank=True)

    class Meta:
        verbose_name = "Freigabeschritt"
        verbose_name_plural = "Freigabeschritte"
        ordering = ["instanz", "reihenfolge", "pk"]
        indexes = [models.Index(fields=["status", "faellig_am"], name="wf_schritt_status_idx")]

    def __str__(self):
        return f"{self.instanz.nummer} · {self.reihenfolge}. {self.name}"

    @property
    def ueberfaellig(self):
        return self.status == self.Status.OFFEN and self.faellig_am is not None and self.faellig_am < timezone.now()


class Workflowprotokoll(models.Model):
    class Aktion(models.TextChoices):
        GESTARTET = "GESTARTET", "Gestartet"
        GENEHMIGT = "GENEHMIGT", "Schritt genehmigt"
        ABGELEHNT = "ABGELEHNT", "Abgelehnt"
        UEBERSPRUNGEN = "UEBERSPRUNGEN", "Schritt übersprungen"
        AKTIVIERT = "AKTIVIERT", "Schritt zur Entscheidung"
        ESKALIERT = "ESKALIERT", "Eskaliert"
        ERINNERT = "ERINNERT", "Erinnert (Frist überschritten)"
        ABGESCHLOSSEN = "ABGESCHLOSSEN", "Freigabe erteilt"
        AUSGEFUEHRT = "AUSGEFUEHRT", "Aktion ausgeführt"
        FEHLER = "FEHLER", "Ausführung fehlgeschlagen"
        ABGEBROCHEN = "ABGEBROCHEN", "Abgebrochen"
        BENACHRICHTIGT = "BENACHRICHTIGT", "Benachrichtigt"

    instanz = models.ForeignKey(Workflowinstanz, on_delete=models.PROTECT, related_name="protokoll")
    schritt = models.ForeignKey(Instanzschritt, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now)
    aktion = models.CharField("Aktion", max_length=15, choices=Aktion.choices)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    text = models.TextField("Text", blank=True)
    daten = models.JSONField("Daten", default=dict, blank=True)

    class Meta:
        verbose_name = "Workflow-Protokoll"
        verbose_name_plural = "Workflow-Protokoll"
        ordering = ["zeitpunkt", "pk"]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.get_aktion_display()}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise WorkflowFehler("Das Workflow-Protokoll ist unveränderlich.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise WorkflowFehler("Das Workflow-Protokoll ist unveränderlich.")
