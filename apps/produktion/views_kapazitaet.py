"""Web-Oberfläche Kapazitäts- und Ressourcenplanung (Feature 8). Rechte über das Modul „produktion“:
lesen = Übersichten, ändern = Terminieren/Umplanen/Kalender pflegen."""
from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import kalender
from .models import Ausfallzeit, Betriebskalender

M = "produktion"


def _int(wert, standard, minimum=None, maximum=None):
    try:
        wert = int(wert)
    except (TypeError, ValueError):
        return standard
    if minimum is not None:
        wert = max(wert, minimum)
    if maximum is not None:
        wert = min(wert, maximum)
    return wert


# ---------------------------------------------------------------- Betriebskalender

@recht_erforderlich(M)
def betriebskalender(request):
    heute = timezone.localdate()
    jahr = _int(request.GET.get("jahr"), heute.year, 2000, 2100)
    eintraege = Betriebskalender.objects.filter(datum__year=jahr)
    ausfall = Ausfallzeit.objects.filter(von__year__lte=jahr, bis__year__gte=jahr).select_related("arbeitsplatz")
    return render(request, "produktion/kapazitaet/kalender.html", {
        "jahr": jahr, "eintraege": eintraege, "ausfallzeiten": ausfall[:200], "laender": kalender.LAENDER.items(),
        "land": getattr(settings, "ERP_FEIERTAGE_LAND", "BY"), "darf_aendern": hat_recht(request.user, M, "aendern"),
        "darf_anlegen": hat_recht(request.user, M, "anlegen"),
    })


@require_POST
@recht_erforderlich(M, "anlegen")
def feiertage_uebernehmen(request):
    jahr = _int(request.POST.get("jahr"), timezone.localdate().year, 2000, 2100)
    land = request.POST.get("land") or None
    try:
        n = kalender.feiertage_uebernehmen(jahr, land)
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{n} Feiertag(e) für {jahr} übernommen." if n else
                         f"Alle Feiertage für {jahr} sind bereits im Betriebskalender.")
    return redirect(f"{reverse('produktion:betriebskalender')}?jahr={jahr}")
