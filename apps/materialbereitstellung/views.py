"""Oberfläche Materialbereitstellung (P6 A5): Übersicht der Bereitstelllisten, Fehlteilübersicht je Auftrag,
Anlage aus dem Fertigungsauftrag, Kommissionierung mit Barcode-Unterstützung, Rücklagerung, Verbrauch über die
Materialentnahme, Quittierung, Storno und Druck der Bereitstellliste. Rechte über das Modul
„materialbereitstellung“ (siehe ``apps.py``)."""
from django.contrib import messages
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.produktion.models import Fertigungsauftrag

from . import services
from .forms import (
    FilterForm, KommissionierForm, ListeNeuForm, RuecklagerForm, ScanForm, StornoForm, VerbrauchForm,
)
from .models import Bereitstellbuchung, Bereitstellliste, Bereitstellposition, BereitstellungFehler

MODUL = services.MODUL
LISTE_RELATED = ("fertigungsauftrag", "fertigungsauftrag__artikel", "bereitstellort", "ziel_lagerort",
                 "ziel_lagerplatz")


def _rechte(user):
    return {a: hat_recht(user, MODUL, a) for a in ("anlegen", "aendern", "freigeben", "loeschen")}


def _liste(pk):
    return get_object_or_404(Bereitstellliste.objects.select_related(*LISTE_RELATED), pk=pk)


def _position(pk):
    return get_object_or_404(Bereitstellposition.objects.select_related(
        "liste", "liste__fertigungsauftrag", "liste__ziel_lagerort", "liste__ziel_lagerplatz", "artikel",
        "artikel__einheit", "fa_material"), pk=pk)


# ------------------------------------------------------------------ Übersichten

@recht_erforderlich(MODUL)
def index(request):
    form = FilterForm(request.GET or {"status": "aktiv"})
    f = form.cleaned_data if form.is_valid() else {"status": "aktiv"}
    qs = Bereitstellliste.objects.select_related(*LISTE_RELATED)
    if f.get("status") == "aktiv":
        qs = qs.filter(status__in=Bereitstellliste.AKTIVE_STATI)
    elif f.get("status"):
        qs = qs.filter(status=f["status"])
    if f.get("bereitstellort"):
        qs = qs.filter(bereitstellort=f["bereitstellort"])
    if f.get("bis"):
        qs = qs.filter(bedarfstermin__lte=f["bis"])
    if f.get("ueberfaellig"):
        qs = qs.filter(status__in=Bereitstellliste.KOMMISSIONIERBAR, bedarfstermin__lt=timezone.localdate())
    if f.get("q"):
        qs = services.listen_suche(qs, f["q"])
    seite = Paginator(qs.order_by("bedarfstermin", "nummer"), 50).get_page(request.GET.get("page"))
    rechte = _rechte(request.user)
    return render(request, "materialbereitstellung/index.html", {
        "form": form, "page_obj": seite, "listen": seite.object_list, "scan_form": ScanForm(),
        "ohne_liste": services.auftraege_ohne_bereitstellung(20) if rechte["anlegen"] else [],
        "heute": timezone.localdate(), **rechte,
    })


@recht_erforderlich(MODUL)
def fehlteile(request):
    gruppen = services.fehlteiluebersicht(
        Bereitstellliste.objects.filter(status__in=Bereitstellliste.AKTIVE_STATI))
    if request.GET.get("nur_fehlbestand"):
        gruppen = [g for g in gruppen if g["fehlbestand"]]
    return render(request, "materialbereitstellung/fehlteile.html", {
        "gruppen": gruppen, "nur_fehlbestand": bool(request.GET.get("nur_fehlbestand")), **_rechte(request.user)})


@recht_erforderlich(MODUL)
def scan(request):
    form = ScanForm(request.GET or None)
    if form.is_valid():
        try:
            liste, position = services.barcode_finden(form.cleaned_data["code"])
        except BereitstellungFehler as exc:
            messages.error(request, str(exc))
        else:
            if position and liste.ist_aktiv and hat_recht(request.user, MODUL, "aendern"):
                return redirect("materialbereitstellung:kommissionieren", position.pk)
            return redirect("materialbereitstellung:liste", liste.pk)
    return redirect("materialbereitstellung:index")


# ------------------------------------------------------------------ Listen

@recht_erforderlich(MODUL, "anlegen")
def liste_neu(request):
    initial = {}
    if request.GET.get("fa"):
        fa = Fertigungsauftrag.objects.filter(pk=request.GET["fa"]).first()
        if fa:
            initial = {"fertigungsauftrag": fa.pk, "bereitstellort": services.bereitstellort_vorschlag(fa),
                       "bedarfstermin": services.bedarfstermin_vorschlag(fa)}
    form = ListeNeuForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            liste = services.liste_anlegen(d["fertigungsauftrag"], d["bereitstellort"], d["bedarfstermin"],
                                           request.user, d["bemerkung"])
        except BereitstellungFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Bereitstellliste {liste.nummer} mit {liste.positionen.count()} "
                                      "Position(en) angelegt.")
            return redirect("materialbereitstellung:liste", liste.pk)
    return render(request, "materialbereitstellung/liste_neu.html", {"form": form})


@recht_erforderlich(MODUL)
def liste_detail(request, pk):
    liste = _liste(pk)
    positionen = services.positionen_mit_mengen(liste)
    journal = (Bereitstellbuchung.objects.filter(position__liste=liste)
               .select_related("position", "position__artikel", "charge", "von_lagerort", "von_lagerplatz",
                               "nach_lagerort", "nach_lagerplatz", "benutzer", "materialentnahme")
               .order_by("zeitpunkt", "pk"))
    frei = services.frei_im_lager({p.artikel_id for p in positionen}) if liste.ist_aktiv else {}
    for p in positionen:
        p.frei = frei.get(p.artikel_id)
    return render(request, "materialbereitstellung/liste_detail.html", {
        "liste": liste, "positionen": positionen, "journal": journal, "storno_form": StornoForm(),
        "an_linie": any(p.m["an_linie"] > 0 for p in positionen),
        "fehlmengen": any(p.m["fehlmenge"] > 0 for p in positionen),
        "darf_verbrauch": hat_recht(request.user, "produktion", "aendern"), **_rechte(request.user),
    })


def _aktion(request, funktion, erfolg):
    try:
        funktion()
    except BereitstellungFehler as exc:
        messages.error(request, str(exc))
        return False
    messages.success(request, erfolg)
    return True


@require_POST
@recht_erforderlich(MODUL, "aendern")
def abschliessen(request, pk):
    liste = _liste(pk)
    _aktion(request, lambda: services.bereitstellung_abschliessen(liste, request.user),
            f"Liste {liste.nummer} als bereitgestellt gemeldet – die Produktion kann jetzt quittieren.")
    return redirect("materialbereitstellung:liste", pk)


@recht_erforderlich(MODUL, "freigeben")
def quittieren(request, pk):
    liste = _liste(pk)
    positionen = services.positionen_mit_mengen(liste)
    for p in positionen:
        p.eingabe = request.POST.get(f"menge_{p.pk}", f"{p.m['bereitgestellt'].normalize():f}")
    fehler = ""
    if request.method == "POST":
        mengen = {p.pk: request.POST.get(f"menge_{p.pk}", "").replace(",", ".") for p in positionen}
        try:
            services.quittieren(liste, mengen, request.POST.get("bemerkung", ""), request.user)
        except BereitstellungFehler as exc:
            fehler = str(exc)
        else:
            messages.success(request, f"Liste {liste.nummer} quittiert und festgeschrieben.")
            return redirect("materialbereitstellung:liste", pk)
    return render(request, "materialbereitstellung/quittieren.html", {
        "liste": liste, "positionen": positionen, "fehler": fehler, "eingaben": request.POST})


@require_POST
@recht_erforderlich(MODUL, "loeschen")
def stornieren(request, pk):
    liste = _liste(pk)
    form = StornoForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Bitte einen Stornogrund angeben.")
    else:
        _aktion(request, lambda: services.stornieren(liste, form.cleaned_data["grund"], request.user),
                f"Liste {liste.nummer} storniert.")
    return redirect("materialbereitstellung:liste", pk)


@recht_erforderlich(MODUL)
def liste_pdf(request, pk):
    from .pdf import bereitstellliste_pdf

    liste = _liste(pk)
    antwort = HttpResponse(bereitstellliste_pdf(liste), content_type="application/pdf")
    antwort["Content-Disposition"] = f'inline; filename="Bereitstellliste_{liste.nummer}.pdf"'
    return antwort


# ------------------------------------------------------------------ Positionen

def _positions_seite(request, position, form, titel, vorlage_zusatz):
    m = services.mengen(position)
    return render(request, "materialbereitstellung/position_form.html", {
        "position": position, "liste": position.liste, "form": form, "titel": titel, "m": m,
        "zusatz": vorlage_zusatz})


@recht_erforderlich(MODUL, "aendern")
def kommissionieren(request, pk):
    position = _position(pk)
    m = services.mengen(position)
    form = KommissionierForm(request.POST or None, position=position,
                             initial={"menge": m["fehlmenge"] or None})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            services.kommissionieren(position, d["menge"], d["bestand"], request.user,
                                     gescannt=d.get("gescannt", False))
        except BereitstellungFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Pos. {position.position} {position.artikel.artikelnummer}: "
                                      f"{d['menge'].normalize():f} {position.artikel.einheit.code} bereitgestellt.")
            return redirect("materialbereitstellung:liste", position.liste_id)
    return _positions_seite(request, position, form, "Kommissionieren", "kommissionieren")


@recht_erforderlich(MODUL, "aendern")
def ruecklagern(request, pk):
    position = _position(pk)
    form = RuecklagerForm(request.POST or None, position=position)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            services.ruecklagern(position, d["menge"], form.charge(), d["lagerort"], d["lagerplatz"],
                                 request.user, d["grund"])
        except BereitstellungFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Pos. {position.position}: Rücklagerung gebucht.")
            return redirect("materialbereitstellung:liste", position.liste_id)
    return _positions_seite(request, position, form, "Rücklagern", "ruecklagern")


@recht_erforderlich(MODUL, "aendern")
def verbrauchen(request, pk):
    position = _position(pk)
    if not hat_recht(request.user, "produktion", "aendern"):
        messages.error(request, "Für den Verbrauch (Materialentnahme zum Auftrag) ist zusätzlich das Recht "
                                "„Produktion – ändern“ nötig.")
        return redirect("materialbereitstellung:liste", position.liste_id)
    form = VerbrauchForm(request.POST or None, position=position)
    if request.method == "POST" and form.is_valid():
        try:
            services.verbrauchen(position, form.cleaned_data["menge"], form.charge(), request.user)
        except BereitstellungFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Pos. {position.position}: Materialentnahme zu "
                                      f"{position.liste.fertigungsauftrag.nummer} gebucht.")
            return redirect("materialbereitstellung:liste", position.liste_id)
    return _positions_seite(request, position, form, "Verbrauch buchen", "verbrauchen")
