"""Template-Tags Prüfmittel & QS: 8D-Verknüpfung in Lieferanten- und Kundenreklamation (deren Ansichten bleiben
fachlich unverändert)."""
from django import template

from apps.core.permissions import hat_recht

register = template.Library()


@register.inclusion_tag("pruefmittel/_achtd_buttons.html", takes_context=True)
def achtd_buttons(context, abweichung=None, rueckgabe=None):
    """Verknüpfte 8D-Reports und Schaltfläche „8D-Report anlegen" (nur mit Rechten im Modul „pruefmittel")."""
    request = context.get("request")
    bezug = abweichung or rueckgabe
    if request is None or not getattr(bezug, "pk", None) or not hat_recht(request.user, "pruefmittel", "lesen"):
        return {"anzeigen": False}
    from apps.pruefmittel.models import AchtDReport

    feld = "abweichung" if abweichung is not None else "rueckgabe"
    berichte = list(AchtDReport.objects.filter(**{feld: bezug}).only("pk", "nummer", "status").order_by("nummer"))
    return {"anzeigen": True, "berichte": berichte, "feld": feld, "bezug": bezug,
            "darf_anlegen": hat_recht(request.user, "pruefmittel", "anlegen")}
