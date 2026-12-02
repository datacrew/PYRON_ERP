"""``{% load workflows_tags %}{% workflow_status objekt %}`` – Freigabestatus und Button „Freigabe anfordern“ auf den
Detailseiten der Fachmodule. Ohne aktive Freigabekette und ohne Vorgang wird nichts angezeigt."""
from django import template

from apps.core.permissions import hat_recht

register = template.Library()


@register.inclusion_tag("workflows/_status.html", takes_context=True)
def workflow_status(context, objekt, prozess=None):
    from apps.workflows import services

    wf = services.status_fuer(objekt, prozess) if objekt is not None and objekt.pk else None
    request = context.get("request")
    user = getattr(request, "user", None)
    darf = bool(wf) and hat_recht(user, wf["prozess"].modul, wf["prozess"].recht_start)
    return {"wf": wf, "objekt": objekt, "darf_starten": darf, "csrf_token": context.get("csrf_token"),
            "request": request}
