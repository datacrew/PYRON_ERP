"""PDF-Vertragsblatt (WeasyPrint): Stammdaten, Laufzeit/Fristen, Dokumente und Versionshistorie mit Prüfsummen."""
from django.conf import settings
from django.template.loader import get_template
from django.utils import timezone

from apps.core.models import Mandant

from . import services
from .models import Vertrag


def _pdf(vorlage, kontext):
    from weasyprint import HTML

    kontext = {**kontext, "mandant": Mandant.aktuell(), "erstellt": timezone.localtime()}
    html = get_template(vorlage).render(kontext)
    return HTML(string=html, base_url=str(settings.BASE_DIR)).write_pdf()


def vertragsblatt_pdf(vertrag):
    v = Vertrag.objects.select_related("art", "partner", "verantwortlich", "freigegeben_von").get(pk=vertrag.pk)
    heute = timezone.localdate()
    termin = services.kuendigungstermin(v, heute) if v.status == Vertrag.Status.AKTIV else None
    versionen = list(v.versionen.select_related("benutzer").order_by("version"))
    return _pdf("vertraege/pdf/vertragsblatt.html", {
        "v": v, "termin": termin, "heute": heute,
        "fristen": v.fristen.filter(erledigt=False).order_by("datum", "pk"),
        "dokumente": v.dokumente.select_related("dokument"), "versionen": versionen,
        "letzte": versionen[-1] if versionen else None, "kette_ok": not services.versionen_pruefen(v)})
