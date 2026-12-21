"""Oberfläche des lesenden KI-Assistenten (P6 B2): Frage stellen, Antwort mit Quellen/Datenstand, Anfrageprotokoll.

Die einzige POST-Aktion ist das Stellen einer Frage; sie ändert keine ERP-Daten (nur das Anfrageprotokoll).
"""
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.ki import dienste as ki
from apps.ki import kategorien as K
from apps.ki.models import KiAnbieter

from . import dienste
from .models import AssistentAnfrage

M = "assistent"
BEISPIELE = [
    "Wie lege ich eine Retoure an?",
    "Welche Aufträge sind wegen fehlendem Material gefährdet?",
    "Erkläre die Abweichung zwischen Vor- und Nachkalkulation von FA-…",
    "Wie hat sich die Termintreue entwickelt?",
]


def _datenschutz():
    """Freigegebene Anbieter mit Verarbeitungsort und freigegebenen Datenkategorien (für den Hinweis)."""
    return [{"name": a.name, "ort": a.get_verarbeitungsort_display(), "lokal": a.verarbeitungsort == a.Ort.LOKAL,
             "kategorien": [K.name(c) for c in a.datenkategorien or []]} for a in KiAnbieter.aktive()]


@recht_erforderlich(M)
def index(request):
    ergebnis = None
    frage = ""
    if request.method == "POST":
        frage = (request.POST.get("frage") or "").strip()
        ergebnis = dienste.fragen(request.user, frage)
    return render(request, "assistent/index.html", {
        "frage": frage, "ergebnis": ergebnis, "beispiele": BEISPIELE, "anbieter": _datenschutz(),
        "ki_eingeschaltet": ki.eingeschaltet(), "max_frage": dienste.einstellung("MAX_FRAGE", 1000),
        "fragen_gespeichert": dienste.einstellung("FRAGEN_SPEICHERN", False),
        "darf_alle": hat_recht(request.user, M, "freigeben"), "aktiv": "frage"})


@recht_erforderlich(M)
def protokoll(request):
    darf_alle = hat_recht(request.user, M, "freigeben")
    qs = AssistentAnfrage.objects.all() if darf_alle else AssistentAnfrage.objects.filter(benutzer=request.user)
    q = (request.GET.get("q") or "").strip()
    status = request.GET.get("status") or ""
    if q:
        qs = qs.filter(Q(benutzer_name__icontains=q) | Q(meldung__icontains=q) | Q(anbieter_name__icontains=q)
                       | Q(frage_sha256__iexact=q))
    if status in AssistentAnfrage.Status.values:
        qs = qs.filter(status=status)
    seite = Paginator(qs, 50).get_page(request.GET.get("seite"))
    abfrage = request.GET.copy()
    abfrage.pop("seite", None)
    return render(request, "assistent/protokoll.html", {
        "seite": seite, "abfrage": abfrage.urlencode(), "q": q, "status": status,
        "status_auswahl": AssistentAnfrage.Status.choices, "darf_alle": darf_alle, "aktiv": "protokoll"})
