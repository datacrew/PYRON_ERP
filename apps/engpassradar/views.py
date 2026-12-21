"""Oberfläche Produktions-Engpassradar (P6 A4): eine Übersicht mit Filtern; je Auftrag die Befunde mit Ursache,
Datenquelle (Verweis), Datenstand und Datenhinweisen. Nur lesend – es gibt keine POST-Aktionen."""
from datetime import timedelta

from django.shortcuts import render
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import FilterForm

MODUL = services.MODUL


def _links_aufloesen(zeilen, user):
    """Verweise auf Datenquellen nur, wenn der Benutzer im Zielmodul lesen darf (sonst Text ohne Verweis)."""
    erlaubt = {}
    ergebnis = []
    for z in zeilen:
        befunde = []
        for b in z["befunde"]:
            links = []
            for link in b["links"]:
                if link["modul"] not in erlaubt:
                    erlaubt[link["modul"]] = hat_recht(user, link["modul"])
                href = None
                if erlaubt[link["modul"]]:
                    try:
                        href = reverse(link["url_name"], args=link["args"])
                    except NoReverseMatch:   # Zielmodul nicht installiert
                        href = None
                    if href and link["query"]:
                        href = f"{href}?{link['query']}"
                links.append({"text": link["text"], "href": href})
            befunde.append({**b, "links": links})
        ergebnis.append({**z, "befunde": befunde})
    return ergebnis


@recht_erforderlich(MODUL)
def index(request):
    heute = timezone.localdate()
    daten = request.GET.copy()
    if not daten.get("von") and not daten.get("bis"):
        daten["von"] = heute.isoformat()
        daten["bis"] = (heute + timedelta(days=services.einstellung("HORIZONT_TAGE"))).isoformat()
    form = FilterForm(daten)
    f = form.radar_filter(heute)
    ergebnis, stand = services.berechnen(f, neu=request.GET.get("neu") == "1", heute=heute)
    d = form.cleaned_data if form.is_valid() else {}
    zeilen = services.filtern(ergebnis, user=request.user, nur_meine=bool(d.get("meine")),
                              ursache=d.get("ursache") or "", schwere=d.get("schwere") or "",
                              alle=bool(d.get("alle")))
    neu_query = request.GET.copy()
    neu_query["neu"] = "1"
    return render(request, "engpassradar/index.html", {
        "form": form, "filter": f, "zeilen": _links_aufloesen(zeilen, request.user),
        "summe": services.zusammenfassung(zeilen), "geprueft": ergebnis["geprueft"],
        "abgeschnitten": ergebnis["abgeschnitten"], "stand": stand, "neu_url": "?" + neu_query.urlencode(),
        "max_auftraege": services.einstellung("MAX_AUFTRAEGE"), "puffer_tage": services.einstellung("PUFFER_TAGE"),
        "veraltet_tage": services.einstellung("VERALTET_TAGE"), "darf_produktion": hat_recht(request.user, "produktion"),
    })

