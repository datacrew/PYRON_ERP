"""Hilfe-Übersicht, Hilfeartikel und das nachgeladene Hilfe-Panel (Feature 16).

Die Artikel liegen im Prozessspeicher (``apps.core.hilfe``); die Views benötigen daher außer der
Rechteprüfung (ebenfalls zwischengespeichert) keine Datenbankabfragen.
"""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import render

from . import hilfe

SEITENGROESSE = 50


@login_required
def hilfe_index(request):
    """Durchsuchbare Übersicht aller berechtigten Hilfeartikel, gruppiert nach Bereich."""
    q = (request.GET.get("q") or "").strip()[:100]
    treffer = hilfe.suchen(request.user, q)
    page_obj = Paginator(treffer, SEITENGROESSE).get_page(request.GET.get("page"))
    gruppen = []
    if q:
        gruppen = [{"titel": "Suchergebnis", "eintraege": list(page_obj)}]
    else:
        nach_bereich = {}
        for artikel, ausschnitt in page_obj:
            nach_bereich.setdefault(artikel.bereich, []).append((artikel, ausschnitt))
        gruppen = [{"titel": b, "eintraege": e} for b, e in nach_bereich.items()]
    return render(request, "core/hilfe_index.html", {
        "q": q, "gruppen": gruppen, "page_obj": page_obj, "anzahl": len(treffer)})


@login_required
def hilfe_artikel(request, slug):
    artikel = hilfe.holen(slug)
    if artikel is None:
        raise Http404("Hilfeartikel nicht gefunden.")
    if not artikel.erlaubt(request.user):
        raise PermissionDenied("Für diesen Hilfeartikel fehlt Ihnen das Leserecht auf das Modul.")
    verwandt = [a for a in hilfe.sichtbare(request.user) if a.bereich == artikel.bereich and a.slug != slug]
    return render(request, "core/hilfe_artikel.html", {"artikel": artikel, "verwandt": verwandt})


@login_required
def hilfe_panel(request):
    """HTML-Fragment für das Hilfe-Panel; ``seite`` = URL-Name der aufrufenden Seite."""
    seite = (request.GET.get("seite") or "")[:120]
    artikel = hilfe.fuer_seite(request.user, seite)
    return render(request, "core/_hilfe_panel.html", {"artikel": artikel})
