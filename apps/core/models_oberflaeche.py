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
