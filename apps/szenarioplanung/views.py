"""Oberfläche der Szenarioplanung (P6 D5): Szenarien, Annahmen, Simulationsläufe (Vergleich Basis ↔ Szenario) und
Protokoll. Jede Seite trägt das Banner „Simulation“; produktive Planungsdaten werden nirgends geändert.
Rechte über das Modul „szenarioplanung“ (siehe ``apps.py``)."""
from datetime import date, timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.performance import SEITENGROESSE
from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import AnnahmeForm, SzenarioForm
from .models import Annahme, Lauf, Protokoll, Szenario, SzenarioFehler

MODUL = services.MODUL
S = Szenario.Status
STATUS_FILTER = {"offen": "Entwürfe", **{s.value: s.label for s in S}, "alle": "Alle"}


def _rechte(user):
    return {"darf_aendern": hat_recht(user, MODUL, "aendern"), "darf_freigeben": hat_recht(user, MODUL, "freigeben")}


def _datum(wert):
    return date.fromisoformat(wert[:10]) if wert else None


# ------------------------------------------------------------------ Übersicht

@recht_erforderlich(MODUL)
def index(request):
    status = request.GET.get("status", "offen")
    status = status if status in STATUS_FILTER else "offen"
    suche = request.GET.get("q", "").strip()
    qs = Szenario.objects.select_related("erstellt_von").annotate(n_annahmen=Count("annahmen", distinct=True),
                                                                   n_laeufe=Count("laeufe", distinct=True))
    if status == "offen":
        qs = qs.filter(status=S.ENTWURF)
    elif status != "alle":
        qs = qs.filter(status=status)
    if suche:
        qs = qs.filter(Q(bezeichnung__icontains=suche) | Q(nummer__icontains=suche))
    zaehler = dict(Szenario.objects.values_list("status").annotate(n=Count("pk")))
    seite = Paginator(qs.order_by("-erstellt_am", "-pk"), SEITENGROESSE).get_page(request.GET.get("page"))
    return render(request, "szenarioplanung/index.html", {
        "page_obj": seite, "status": status, "status_auswahl": STATUS_FILTER, "suche": suche,
        "zaehler": {s.value: zaehler.get(s.value, 0) for s in S}, **_rechte(request.user)})


# ------------------------------------------------------------------ Szenario anlegen / bearbeiten

@recht_erforderlich(MODUL, "aendern")
def neu(request):
    heute = date.today()
    form = SzenarioForm(request.POST or None, initial={"von": heute, "bis": heute + timedelta(days=27)})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            sz = services.anlegen(d["bezeichnung"], d["von"], d["bis"], d["beschreibung"], request.user)
        except SzenarioFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Szenario {sz.nummer} angelegt – jetzt Annahmen ergänzen.")
            return redirect("szenarioplanung:detail", sz.pk)
    return render(request, "szenarioplanung/formular.html", {"form": form, "titel": "Neues Szenario"})


@recht_erforderlich(MODUL, "aendern")
def bearbeiten(request, pk):
    sz = get_object_or_404(Szenario, pk=pk)
    if not sz.bearbeitbar:
        messages.error(request, "Nur Entwürfe können bearbeitet werden.")
        return redirect("szenarioplanung:detail", sz.pk)
    form = SzenarioForm(request.POST or None, instance=Szenario.objects.get(pk=pk))
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            services.aendern(sz, request.user, bezeichnung=d["bezeichnung"], von=d["von"], bis=d["bis"],
                             beschreibung=d["beschreibung"])
        except SzenarioFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Szenario gespeichert.")
            return redirect("szenarioplanung:detail", sz.pk)
    return render(request, "szenarioplanung/formular.html", {"form": form, "sz": sz,
                                                             "titel": f"Szenario {sz.nummer} bearbeiten"})


@recht_erforderlich(MODUL)
def detail(request, pk):
    sz = get_object_or_404(Szenario.objects.select_related("erstellt_von", "abgeschlossen_von", "kopiert_von",
                                                           "entscheidungslauf"), pk=pk)
    annahmen = list(sz.annahmen.select_related("artikel", "bestellung", "arbeitsplatz"))
    laeufe = list(sz.laeufe.select_related("benutzer").defer("ergebnis", "annahmen", "hinweise")[:10])
    letzter = laeufe[0] if laeufe else None
    return render(request, "szenarioplanung/detail.html", {
        "sz": sz, "annahmen": annahmen, "laeufe": laeufe, "letzter": letzter,
        "aktuell": services.lauf_aktuell(sz, letzter), "arten": Annahme.Art.choices,
        "protokoll": sz.protokoll.select_related("benutzer")[:20], "kopien": sz.kopien.only("pk", "nummer")[:20],
        **_rechte(request.user)})


@require_POST
@recht_erforderlich(MODUL, "aendern")
def kopieren(request, pk):
    sz = get_object_or_404(Szenario, pk=pk)
    neu_sz = services.kopieren(sz, request.user)
    messages.success(request, f"Kopie {neu_sz.nummer} angelegt (Entwurf).")
    return redirect("szenarioplanung:detail", neu_sz.pk)


# ------------------------------------------------------------------ Annahmen

def _annahme_formular(request, sz, annahme, art):
    form = AnnahmeForm(request.POST or None, instance=annahme, art=art)
    if request.method == "POST" and form.is_valid():
        try:
            services.annahme_speichern(form.save(commit=False), request.user)
        except SzenarioFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Annahme gespeichert.")
            return redirect("szenarioplanung:detail", sz.pk)
    titel = f"{Annahme.Art(art).label}: Annahme {'bearbeiten' if annahme.pk else 'hinzufügen'}"
    return render(request, "szenarioplanung/formular.html", {"form": form, "sz": sz, "titel": titel, "art": art})


@recht_erforderlich(MODUL, "aendern")
def annahme_neu(request, pk):
    sz = get_object_or_404(Szenario, pk=pk)
    art = request.GET.get("art", "")
    if not sz.bearbeitbar or art not in Annahme.Art.values:
        messages.error(request, "Annahmen lassen sich nur im Entwurf und mit gültiger Art anlegen.")
        return redirect("szenarioplanung:detail", sz.pk)
    return _annahme_formular(request, sz, Annahme(szenario=sz, art=art), art)


@recht_erforderlich(MODUL, "aendern")
def annahme_bearbeiten(request, pk, annahme_pk):
    sz = get_object_or_404(Szenario, pk=pk)
    annahme = get_object_or_404(Annahme, pk=annahme_pk, szenario=sz)
    if not sz.bearbeitbar:
        messages.error(request, "Annahmen lassen sich nur im Entwurf ändern.")
        return redirect("szenarioplanung:detail", sz.pk)
    return _annahme_formular(request, sz, annahme, annahme.art)


@require_POST
@recht_erforderlich(MODUL, "aendern")
def annahme_entfernen(request, pk, annahme_pk):
    sz = get_object_or_404(Szenario, pk=pk)
    annahme = get_object_or_404(Annahme, pk=annahme_pk, szenario=sz)
    try:
        services.annahme_entfernen(annahme, request.user)
        messages.success(request, "Annahme entfernt.")
    except SzenarioFehler as exc:
        messages.error(request, str(exc))
    return redirect("szenarioplanung:detail", sz.pk)


# ------------------------------------------------------------------ Rechnen und Läufe

@require_POST
@recht_erforderlich(MODUL, "aendern")
def rechnen(request, pk):
    sz = get_object_or_404(Szenario, pk=pk)
    try:
        lauf = services.rechnen(sz, request.user)
    except SzenarioFehler as exc:
        messages.error(request, str(exc))
        return redirect("szenarioplanung:detail", sz.pk)
    messages.success(request, "Simulation gerechnet – " + services.lauf_meldung(lauf))
    return redirect("szenarioplanung:lauf", lauf.pk)


@recht_erforderlich(MODUL)
def lauf(request, pk):
    lauf = get_object_or_404(Lauf.objects.select_related("szenario", "benutzer"), pk=pk)
    sz = lauf.szenario
    alle = request.GET.get("alle") == "1"
    zeilen = []
    for z in lauf.ergebnis.get("auftraege", []):
        if alle or z.get("geaendert"):
            zeilen.append({**z, "termin": _datum(z.get("termin")), "basis_tag": _datum(z.get("basis_tag")),
                           "szenario_tag": _datum(z.get("szenario_tag"))})
    zeilen.sort(key=lambda z: (-(z["verschiebung_tage"] or 0), z["nummer"]))
    plaetze = lauf.ergebnis.get("arbeitsplaetze", [])
    if not alle:
        plaetze = [p for p in plaetze if p.get("geaendert")]
    seite = Paginator(zeilen, SEITENGROESSE).get_page(request.GET.get("page"))
    letzter = sz.laeufe.only("pk", "zeitpunkt").first()
    return render(request, "szenarioplanung/lauf.html", {
        "lauf": lauf, "sz": sz, "page_obj": seite, "plaetze": plaetze, "alle": alle,
        "von": _datum(lauf.ergebnis.get("von")), "bis": _datum(lauf.ergebnis.get("bis")),
        "stand": lauf.ergebnis.get("stand"),
        "ist_letzter": letzter is not None and letzter.pk == lauf.pk,
        "aktuell": services.lauf_aktuell(sz, lauf) and letzter is not None and letzter.pk == lauf.pk,
        "ist_entscheidung": sz.entscheidungslauf_id == lauf.pk, **_rechte(request.user)})


# ------------------------------------------------------------------ Status

@require_POST
@recht_erforderlich(MODUL, "freigeben")
def status(request, pk):
    sz = get_object_or_404(Szenario, pk=pk)
    aktion = request.POST.get("aktion", "")
    text = request.POST.get("text", "")
    try:
        if aktion == "abschliessen":
            services.abschliessen(sz, request.user, text)
            messages.success(request, "Szenario abgeschlossen – Entscheidung und Simulationslauf sind festgehalten.")
        elif aktion == "verwerfen":
            services.verwerfen(sz, request.user, text)
            messages.success(request, "Szenario verworfen.")
        elif aktion == "oeffnen":
            services.wieder_oeffnen(sz, request.user)
            messages.success(request, "Szenario wieder geöffnet.")
        else:
            messages.error(request, "Unbekannte Aktion.")
    except SzenarioFehler as exc:
        messages.error(request, str(exc))
    return redirect("szenarioplanung:detail", sz.pk)


# ------------------------------------------------------------------ Protokoll

@recht_erforderlich(MODUL)
def protokoll(request):
    qs = Protokoll.objects.select_related("benutzer", "szenario")
    aktion = request.GET.get("aktion", "")
    if aktion in Protokoll.Aktion.values:
        qs = qs.filter(aktion=aktion)
    seite = Paginator(qs, SEITENGROESSE).get_page(request.GET.get("page"))
    return render(request, "szenarioplanung/protokoll.html", {
        "page_obj": seite, "aktion": aktion, "aktionen": Protokoll.Aktion.choices, **_rechte(request.user)})
