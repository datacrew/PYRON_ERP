"""PDF Änderungsantrag (ECO) mit Revisionsvergleich und Freigabe-Nachweis (WeasyPrint)."""
from django.conf import settings
from django.template.loader import get_template
from django.utils import timezone

from apps.core.models import Mandant

from . import services
from .models import Aenderungsantrag


def _pdf(vorlage, kontext):
    from weasyprint import HTML

    kontext = {**kontext, "mandant": Mandant.aktuell(), "erstellt": timezone.localtime()}
    html = get_template(vorlage).render(kontext)
    return HTML(string=html, base_url=str(settings.BASE_DIR)).write_pdf()


def antrag_pdf(antrag):
    a = Aenderungsantrag.objects.select_related(
        "artikel", "stueckliste_alt", "stueckliste_neu", "arbeitsplan_alt", "arbeitsplan_neu", "beantragt_von",
        "entschieden_von", "erstellt_von").get(pk=antrag.pk)
    return _pdf("aenderungswesen/pdf/antrag.html", {"a": a, "vergleiche": services.antrag_vergleiche(a)})
