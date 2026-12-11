"""Template-Tags Zoll: Referenz-Einstandspreis am Artikel (jüngste gespeicherte Einfuhrkalkulation)."""
from django import template

from apps.zoll import services

register = template.Library()


@register.simple_tag
def referenz_einstandspreis(artikel):
    if not getattr(artikel, "pk", None):
        return None
    return services.referenz_einstandspreis(artikel)
