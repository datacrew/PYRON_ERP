"""Oberflächen-Einstellungen der UI-Modernisierung."""
import hashlib

from django.conf import settings
from django.db import models


class OberflaechenStil(models.Model):
    """Eigenes CSS des Betreibers (Punkt 3) – genau eine Zeile (pk=1), gepflegt unter Verwaltung → Oberfläche.

    Das CSS wird als eigene Datei (``/oberflaeche/eigenes.css``) mit ``Content-Type: text/css`` ausgeliefert und nie in
    ein ``<style>``-Element eingebettet; zusätzlich prüft ``apps.core.oberflaeche.css_pruefen`` beim Speichern, dass
    weder externe Ressourcen (``url()``/``@import``/``image-set()``) noch HTML-Zeichen enthalten sind.
    Änderungen landen über das allgemeine Audit-Log in der Historie.
    """

    css = models.TextField("Eigenes CSS", blank=True)
    aktiv = models.BooleanField("Eigenes CSS aktiv", default=False)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)
    geaendert_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="Geändert von")

    class Meta:
        verbose_name = "Oberflächen-Stil"
        verbose_name_plural = "Oberflächen-Stil"

    def __str__(self):
        return "Eigenes CSS" + (" (aktiv)" if self.aktiv else " (aus)")

    @property
    def version(self):
        return hashlib.sha256(self.css.encode("utf-8")).hexdigest()[:12]

    @classmethod
    def laden(cls):
        return cls.objects.filter(pk=1).first() or cls(pk=1)


class EinmalToken(models.Model):
    """Serverseitiger Schutz vor Mehrfachabsendung (Punkt 6).

    Der Browser schickt mit jedem POST-Formular (und mit ``ERP.senden`` für fetch) ein zufälliges Einmal-Token mit.
    Die Middleware ``apps.core.einmal.EinmalTokenMiddleware`` belegt es vor der Verarbeitung; ein zweiter Request mit
    demselben Token wird nicht noch einmal ausgeführt, sondern erhält das Ergebnis des ersten (Umleitung bzw. für
    kurze Zeit die gespeicherte Antwort). Reine Technik-Tabelle: kein Audit-Log, Einträge verfallen automatisch.
    """

    class Status(models.TextChoices):
        LAEUFT = "LAEUFT", "Wird verarbeitet"
        FERTIG = "FERTIG", "Abgeschlossen"

    token = models.CharField("Token", max_length=64, primary_key=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+",
                                 verbose_name="Benutzer")
    pfad = models.CharField("Pfad", max_length=300)
    status = models.CharField("Status", max_length=6, choices=Status.choices, default=Status.LAEUFT)
    angelegt = models.DateTimeField("Angelegt", auto_now_add=True)
    gueltig_bis = models.DateTimeField("Gültig bis", db_index=True)
    http_status = models.PositiveSmallIntegerField("HTTP-Status", null=True, blank=True)
    umleitung = models.CharField("Umleitung", max_length=2000, blank=True)
    inhalt = models.BinaryField("Gespeicherte Antwort", null=True, blank=True)
    inhalt_typ = models.CharField("Inhaltstyp", max_length=200, blank=True)

    class Meta:
        verbose_name = "Einmal-Token"
        verbose_name_plural = "Einmal-Tokens"

    def __str__(self):
        return f"{self.token[:8]}… {self.pfad} ({self.get_status_display()})"
