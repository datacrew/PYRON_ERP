"""Galerie „Fotos zur Dokumentation" für Auftragsseiten (UI-Modernisierung, Punkt 5).

Einbinden: ``{% load erp_fotos %}{% auftragsfotos auftrag %}`` – kostet eine Abfrage (Fotos samt Hochlader).
"""
from django import template

from apps.core import fotos

register = template.Library()


def galerie_kontext(request, objekt, ziel=None):
    if ziel is None:
        ziel, modul = fotos.ziel_von_objekt(objekt)
    else:
        modul = fotos.ZIELE[ziel][2]
    user = request.user
    liste = list(fotos.fotos_zu(objekt)) if ziel else []
    for f in liste:
        f.loeschbar = fotos.darf_loeschen(user, f, modul)
    return {
        "request": request,
        "fotos_ziel": ziel,
        "fotos_objekt": objekt,
        "fotos": liste,
        "fotos_hochladen": bool(ziel) and fotos.darf(user, modul, "aendern"),
        "fotos_max_mb": fotos.max_bytes() // (1024 * 1024),
        "fotos_max_dateien": fotos.max_dateien(),
    }


@register.inclusion_tag("core/_auftragsfotos.html", takes_context=True)
def auftragsfotos(context, objekt):
    kontext = galerie_kontext(context["request"], objekt)
    kontext["csrf_token"] = context.get("csrf_token")  # Inclusion-Tags erben den Kontext nicht
    return kontext
