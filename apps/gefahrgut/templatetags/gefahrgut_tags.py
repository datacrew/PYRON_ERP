"""Template-Tags Gefahrgut: Hinweis im Lieferschein (der Lieferschein selbst bleibt unverändert)."""
from django import template

from apps.core.permissions import hat_recht

register = template.Library()


@register.inclusion_tag("gefahrgut/_lieferschein_hinweis.html", takes_context=True)
def gefahrgut_hinweis(context, lieferung):
    """Gefahrgut-Kurzprüfung zum Lieferschein: Pflichtangaben, SDB-Warnung, Punkte, Beförderungspapier.
    Nur für Benutzer mit Leserecht im Modul „gefahrgut“."""
    request = context.get("request")
    if request is None or not hat_recht(request.user, "gefahrgut", "lesen"):
        return {"anzeigen": False}
    from apps.gefahrgut import services

    h = services.hinweis_fuer_lieferung(lieferung)
    return {"anzeigen": h["pruefung"].hat_gefahrgut, "p": h["pruefung"], "papier": h["papier"], "lf": lieferung}


@register.inclusion_tag("gefahrgut/_artikel_buttons.html", takes_context=True)
def gefahrgut_artikel_buttons(context, artikel):
    """Schaltflächen „Gefahrgutdaten“ und „SDB“ in der Artikelansicht (nur mit Leserecht)."""
    request = context.get("request")
    if request is None or not getattr(artikel, "pk", None) or not hat_recht(request.user, "gefahrgut", "lesen"):
        return {"anzeigen": False}
    from apps.gefahrgut.models import ArtikelGefahrgut

    gg = ArtikelGefahrgut.objects.filter(artikel=artikel).only("pk", "un_nummer", "aktiv").first()
    return {"anzeigen": True, "artikel": artikel, "gg": gg,
            "darf_aendern": hat_recht(request.user, "gefahrgut", "aendern")}
