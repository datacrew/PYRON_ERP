"""Reklamations-/8D-Bericht an den Lieferanten (Vorlage templates/qualitaet/pdf/abweichung.html)."""
from django.conf import settings
from django.template.loader import get_template

from apps.core.models import Mandant


def abweichung_pdf(abweichung):
    from weasyprint import HTML

    a = type(abweichung).objects.select_related("lieferant", "artikel", "charge", "wareneingang", "bestellung",
                                                "erstellt_von").get(pk=abweichung.pk)
    html = get_template("qualitaet/pdf/abweichung.html").render({"a": a, "mandant": Mandant.aktuell()})
    return HTML(string=html, base_url=str(settings.BASE_DIR)).write_pdf()
