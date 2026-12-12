"""PDF-Berichte Prüfmittel & QS: Kalibrierschein, 8D-Report, Erstmusterprüfbericht (WeasyPrint)."""
from django.conf import settings
from django.template.loader import get_template
from django.utils import timezone

from apps.core.models import Mandant

from .models import AchtDReport, Erstmusterbericht, Kalibrierung


def _pdf(vorlage, kontext):
    from weasyprint import HTML

    kontext = {**kontext, "mandant": Mandant.aktuell(), "erstellt": timezone.localtime()}
    html = get_template(vorlage).render(kontext)
    return HTML(string=html, base_url=str(settings.BASE_DIR)).write_pdf()


def kalibrierung_pdf(kalibrierung):
    k = Kalibrierung.objects.select_related("pruefmittel", "benutzer").get(pk=kalibrierung.pk)
    return _pdf("pruefmittel/pdf/kalibrierung.html", {"k": k, "pm": k.pruefmittel})


def achtd_pdf(report):
    r = AchtDReport.objects.select_related("partner", "artikel", "abweichung", "rueckgabe", "teamleiter",
                                           "abgeschlossen_von").get(pk=report.pk)
    stufen = [(r._meta.get_field(f).verbose_name, getattr(r, f)) for f in
              ("d1_team", "d2_problem", "d3_sofort", "d4_ursache", "d5_massnahmen", "d6_umsetzung",
               "d7_vorbeugung", "d8_abschluss")]
    return _pdf("pruefmittel/pdf/achtd.html", {"r": r, "stufen": stufen})


def empb_pdf(bericht):
    b = Erstmusterbericht.objects.select_related("artikel", "partner", "pruefer", "abweichung",
                                                 "abgeschlossen_von").get(pk=bericht.pk)
    merkmale = list(b.merkmale.select_related("pruefmittel").order_by("position", "pk"))
    return _pdf("pruefmittel/pdf/empb.html", {"b": b, "merkmale": merkmale})
