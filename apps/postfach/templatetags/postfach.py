"""{% versandstatus objekt as vs %} – Versandstatus und Senden-Link für Belegseiten."""
from django import template
from django.urls import reverse

from apps.core.permissions import hat_recht

register = template.Library()


@register.simple_tag(takes_context=True)
def versandstatus(context, objekt):
    from ..versand import protokoll_fuer, quelle_fuer

    user = context["request"].user
    # Ohne Recht im Modul postfach (oder bei deaktiviertem Modul) wird nichts angezeigt.
    if not getattr(objekt, "pk", None) or not hat_recht(user, "postfach"):
        return None
    q = quelle_fuer(objekt)
    protokoll = list(protokoll_fuer(objekt).select_related("postfach")[:10])
    return {
        "quelle": q, "protokoll": protokoll, "letzter": protokoll[0] if protokoll else None,
        "gesendet": next((v for v in protokoll if v.status == "GESENDET"), None),
        "darf_senden": hat_recht(user, "postfach", "anlegen") and q.darf_lesen(user),
        "darf_protokoll": hat_recht(user, "postfach"),
        "senden_url": reverse("postfach:senden", args=[q.art, objekt.pk]),
    }


@register.simple_tag(takes_context=True)
def letzter_versand(context, objekt):
    from ..versand import protokoll_fuer

    if not hat_recht(context["request"].user, "postfach"):
        return None
    return protokoll_fuer(objekt).first()
