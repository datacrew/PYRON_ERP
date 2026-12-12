"""Druckquelle für A1 (apps.druck): Versandetikett einer Sendung (nur PDF-Etiketten; ZPL über die Sendung).

Druck über die Druckregel „Etikett“. Das gespeicherte Etikett wird unverändert gedruckt (Prüfsumme wird kontrolliert).
"""
from apps.core.permissions import hat_recht
from apps.druck.models import Belegart
from apps.druck.services import QUELLEN, Quelle


def _laden(pk):
    from .models import Sendung

    return Sendung.objects.select_related("dienstleister", "lieferung").get(pk=pk)


def _darf(user, s):
    return (hat_recht(user, "paketversand", "anlegen") and s.etikett_format == "PDF" and bool(s.etikett)
            and s.status != "STORNIERT")


def _daten(s):
    from . import services

    daten = services.etikett_lesen(s)
    services.gedruckt_vermerken(s, None, "über das Druckmodul zum Druck erzeugt")
    return daten, s.etikett_dateiname


def _zurueck(s):
    from django.urls import reverse

    return reverse("paketversand:detail", args=[s.pk])


def registrieren():
    QUELLEN["paketversand_etikett"] = Quelle("paketversand_etikett", _laden, _darf, lambda s: Belegart.ETIKETT,
                                             lambda s: f"Versandetikett {s.nummer} – {s.empfaenger_name}"[:200],
                                             _daten, _zurueck)
