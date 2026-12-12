"""Druckquelle für A1 (apps.druck): archiviertes Beförderungspapier (PDF, Prüfsumme wird kontrolliert)."""
from apps.core.permissions import hat_recht
from apps.druck.models import Belegart
from apps.druck.services import QUELLEN, Quelle


def _laden(pk):
    from .models import Befoerderungspapier

    return Befoerderungspapier.objects.select_related("lieferung__beleg", "dokument").get(pk=pk)


def _darf(user, p):
    return hat_recht(user, "gefahrgut", "lesen") and p.status == "ARCHIVIERT"


def _daten(p):
    from . import services

    return services.papier_pdf(p)


def _zurueck(p):
    from django.urls import reverse

    return reverse("gefahrgut:papier", args=[p.pk])


def registrieren():
    QUELLEN["gefahrgut_papier"] = Quelle("gefahrgut_papier", _laden, _darf, lambda p: Belegart.SONSTIGE,
                                         lambda p: f"Beförderungspapier {p.nummer} – {p.lieferung.nummer}"[:200],
                                         _daten, _zurueck)
