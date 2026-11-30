"""Hilfe-Übersicht, Hilfeartikel, nachgeladenes Hilfe-Panel und Einführung/Onboarding (Feature 16).

Die Artikel liegen im Prozessspeicher (``apps.core.hilfe``); die Views benötigen daher außer der
Rechteprüfung (ebenfalls zwischengespeichert) keine Datenbankabfragen.
"""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import hilfe, onboarding
from .permissions import recht_erforderlich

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


# ------------------------------------------------------------------ Einführung (Onboarding)

@login_required
def einfuehrung(request):
    """Checkliste der rollenbasierten Einführung mit Fortschritt."""
    return render(request, "core/einfuehrung.html", {"st": onboarding.status(request.user)})


def _zurueck(request, standard="core:einfuehrung"):
    ziel = request.POST.get("weiter") or ""
    if ziel and url_has_allowed_host_and_scheme(ziel, allowed_hosts={request.get_host()},
                                                require_https=request.is_secure()):
        return redirect(ziel)
    return redirect(standard)


@require_POST
@login_required
def einfuehrung_aktion(request):
    """aktion = ``erledigt:<code>`` | ``offen:<code>`` | ``ausblenden`` | ``neu_starten``."""
    aktion = request.POST.get("aktion", "")
    art, _, code = aktion.partition(":")
    if art in ("erledigt", "offen") and code in onboarding.SCHRITTE:
        onboarding.abhaken(request.user, code, erledigt=art == "erledigt")
    elif aktion == "ausblenden":
        onboarding.ausblenden(request.user)
        messages.info(request, "Die Einführung wurde ausgeblendet. Sie können sie jederzeit über "
                               "Hilfe → Einführung neu starten.")
    elif aktion == "neu_starten":
        onboarding.neu_starten(request.user)
        messages.success(request, "Die Einführung wurde neu gestartet.")
    else:
        messages.error(request, "Unbekannte Aktion.")
    return _zurueck(request)


@login_required
def einfuehrung_schritt(request, code):
    """Schritt öffnen: als erledigt markieren und zur Ziel-Seite weiterleiten (nur berechtigte Schritte)."""
    schritt = onboarding.SCHRITTE.get(code)
    if schritt is None:
        raise Http404("Unbekannter Schritt.")
    if not schritt.erlaubt(request.user) or not schritt.url:
        raise PermissionDenied("Für diesen Schritt fehlt Ihnen das Recht.")
    onboarding.abhaken(request.user, code)
    return redirect(schritt.url)


@require_POST
@recht_erforderlich("verwaltung", "aendern")
def einfuehrung_zuruecksetzen(request, pk):
    """Admin: Einführung eines Benutzers zurücksetzen (wird beim nächsten Aufruf der Startseite angezeigt)."""
    benutzer = get_object_or_404(get_user_model(), pk=pk)
    onboarding.zuruecksetzen(benutzer, request.user)
    messages.success(request, f"Die Einführung für „{benutzer.get_username()}\u201c wurde zurückgesetzt.")
    return redirect("core:benutzer_bearbeiten", pk=pk)
