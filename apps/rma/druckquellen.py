"""Druckquellen für A1 (apps.druck): RMA-Beleg und Retourenschein – Druck über Druckregel „Sonstige“."""
from apps.core.permissions import hat_recht
from apps.druck.models import Belegart
from apps.druck.services import QUELLEN, Quelle


def _laden(pk):
    from .models import Rueckgabe

    return Rueckgabe.objects.select_related("kunde").get(pk=pk)


def _daten(art, titel):
    def erzeugen(r):
        from . import pdf
        from .models import Rueckgabeprotokoll
        from .services import protokollieren

        daten = pdf.rma_beleg_pdf(r) if art == "beleg" else pdf.retourenschein_pdf(r)
        protokollieren(r, Rueckgabeprotokoll.Aktion.DRUCK, None, r.status, f"{titel} zum Druck erzeugt")
        return daten, f"{'RMA' if art == 'beleg' else 'Retourenschein'}_{r.nummer}.pdf"
    return erzeugen


def _zurueck(r):
    from django.urls import reverse

    return reverse("rma:detail", args=[r.pk])


def registrieren():
    for code, art, titel in (("rma_beleg", "beleg", "RMA-Beleg"),
                             ("rma_retourenschein", "schein", "Retourenschein")):
        QUELLEN[code] = Quelle(code, _laden, lambda u, r: hat_recht(u, "rma", "lesen"), lambda r: Belegart.SONSTIGE,
                               lambda r, t=titel: f"{t} {r.nummer} – {r.kunde.name}"[:200], _daten(art, titel),
                               _zurueck)
