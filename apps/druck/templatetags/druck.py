"""``{% load druck %}{% druck_moeglich as darf_drucken %}`` – Drucken-Schaltfläche anzeigen? (Recht „anlegen“,
Druckserver eingerichtet, aktiver Drucker; je Request nur einmal ermittelt)."""
from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def druck_moeglich(context):
    request = context.get("request")
    if request is None or not getattr(request, "user", None) or not request.user.is_authenticated:
        return False
    from apps.druck.services import druck_moeglich as pruefen

    return pruefen(request.user, request)
