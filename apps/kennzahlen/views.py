"""Oberfläche Kennzahlen (P6 A1): Definitionen aller Kennzahlen und Probeberechnung mit Filtern (nur lesend)."""
from django.shortcuts import render

from apps.core.permissions import recht_erforderlich
from apps.produktion.models import Fertigungsauftrag
from apps.stammdaten.models import Arbeitsplatz

from .filter import FILTERARTEN, FilterFehler, KennzahlFilter
from .registry import berechnen, sichtbar

MODUL = "kennzahlen"
#: Auswahllisten der Probeberechnung begrenzen (konstante Abfragezahl, schnelle Seite)
MAX_AUSWAHL = 300


def _auswahl():
    auftraege = Fertigungsauftrag.objects.exclude(status=Fertigungsauftrag.Status.ENTWURF)
    return {
        "arbeitsplaetze": list(Arbeitsplatz.objects.filter(aktiv=True).values_list("pk", "code", "bezeichnung")
                               [:MAX_AUSWAHL]),
        "artikel": list(auftraege.order_by("artikel__artikelnummer").values_list(
            "artikel_id", "artikel__artikelnummer", "artikel__bezeichnung").distinct()[:MAX_AUSWAHL]),
        "auftraege": list(auftraege.order_by("-erstellt_am", "-pk").values_list("pk", "nummer")[:MAX_AUSWAHL]),
    }


@recht_erforderlich(MODUL)
def index(request):
    fehler, f = {}, None
    try:
        f = KennzahlFilter.aus_parametern(request.GET)
    except FilterFehler as exc:
        fehler = exc.fehler
    kennzahlen = sichtbar(request.user)
    zeilen = [{"k": k, "e": berechnen(k.schluessel, f) if f else None} for k in kennzahlen]
    werte = {n: (request.GET.get(n) or "").strip() for n in ("von", "bis", "stichtag", "arbeitsplatz", "artikel",
                                                            "auftrag")}
    if f:
        werte.update({"von": f.von.isoformat(), "bis": f.bis.isoformat(), "stichtag": f.stichtag.isoformat()})
    return render(request, "kennzahlen/index.html", {
        "zeilen": zeilen, "filter": f, "fehler": fehler, "werte": werte, "filterarten": FILTERARTEN,
        **_auswahl()})
