"""Oberfläche Ausschuss- und Nacharbeitsanalyse (P6 D1): Analyse mit Gruppierung und Pareto (CSV-Export),
Rückmeldungen mit Ausschuss/Nacharbeit (Arbeitsvorrat „ohne Befund“), Befunde mit Protokoll, interner 8D-Report aus
dem Befund und Fehlerkatalog. Rechte über das Modul „ausschuss“ (siehe ``apps.py``). Personen werden nicht angezeigt
und nicht ausgewertet."""
from django.contrib import messages
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.produktion.models import Rueckmeldung
from apps.pruefmittel.models import PMFehler

from . import services
from .forms import AnalyseForm, BefundForm, RueckmeldungFilterForm, WiedereroeffnenForm
from .models import AusschussFehler, Befund

MODUL = services.MODUL
RM_RELATED = ("arbeitsgang", "arbeitsgang__auftrag", "arbeitsgang__auftrag__artikel",
              "arbeitsgang__auftrag__artikel__einheit", "arbeitsgang__arbeitsplatz")
NICHT_WEITERGEBEN = {"gruppierung", "bezug", "format", "page", "ohne_befund"}


def _rechte(user):
    return {a: hat_recht(user, MODUL, a) for a in ("anlegen", "aendern", "freigeben", "loeschen")}


def _verweisrechte(user):
    return {"darf_produktion": hat_recht(user, "produktion"), "darf_pruefmittel": hat_recht(user, "pruefmittel"),
            "darf_qualitaet": hat_recht(user, "qualitaet")}


def _basis_query(get):
    q = get.copy()
    for k in NICHT_WEITERGEBEN:
        q.pop(k, None)
    return q


# ------------------------------------------------------------------ Analyse

@recht_erforderlich(MODUL)
def index(request):
    form = AnalyseForm(request.GET or None)
    f = form.analyse_filter()
    d = form.cleaned_data if form.is_bound and form.is_valid() else {}
    gruppierung = d.get("gruppierung") or "artikel"
    bezug = d.get("bezug") or "ausschuss"
    try:
        ergebnis = services.auswerten(f, gruppierung, bezug)
    except AusschussFehler as exc:
        messages.error(request, str(exc))
        f = services.AnalyseFilter.standard()
        ergebnis = services.auswerten(f, gruppierung, bezug)
    if request.GET.get("format") == "csv":
        antwort = HttpResponse(services.als_csv(ergebnis), content_type="text/csv; charset=utf-8")
        antwort["Content-Disposition"] = (f'attachment; filename="ausschuss_{gruppierung}_{f.von:%Y%m%d}_'
                                          f'{f.bis:%Y%m%d}.csv"')
        return antwort
    basis = _basis_query(request.GET)
    for z in ergebnis["zeilen"]:
        if z["drill"] is not None:
            q = basis.copy()
            for k, v in z["drill"].items():
                q[k] = v
            z["drill_query"] = q.urlencode()
    csv_query = request.GET.copy()
    csv_query["format"] = "csv"
    return render(request, "ausschuss/index.html", {
        "form": form, "filter": f, "e": ergebnis, "s": ergebnis["summe"], "csv_url": "?" + csv_query.urlencode(),
        "basis_query": basis.urlencode(), "max_zeilen": services.einstellung("MAX_ZEILEN"),
        **_rechte(request.user),
    })


# ------------------------------------------------------------------ Rückmeldungen

@recht_erforderlich(MODUL)
def rueckmeldungen(request):
    form = RueckmeldungFilterForm(request.GET or None)
    f = form.analyse_filter()
    ohne_befund = bool(form.is_bound and form.is_valid() and form.cleaned_data.get("ohne_befund"))
    try:
        f.pruefen()
    except AusschussFehler as exc:
        messages.error(request, str(exc))
        f = services.AnalyseFilter.standard()
    qs = services.offene_rueckmeldungen(f) if ohne_befund else services.betroffene(f)
    qs = qs.select_related(*RM_RELATED, "befund", "befund__fehlerart").order_by("-zeitpunkt", "-pk")
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    basis = request.GET.copy()
    basis.pop("page", None)
    return render(request, "ausschuss/rueckmeldungen.html", {
        "form": form, "filter": f, "page_obj": seite, "rueckmeldungen": seite.object_list,
        "seiten_query": basis.urlencode(), "analyse_query": _basis_query(request.GET).urlencode(),
        **_rechte(request.user), **_verweisrechte(request.user),
    })


# ------------------------------------------------------------------ Befunde

@recht_erforderlich(MODUL)
def befunde(request):
    status = request.GET.get("status", "OFFEN")
    qs = Befund.objects.select_related(*(f"rueckmeldung__{r}" for r in RM_RELATED), "fehlerart", "achtd",
                                       "abweichung")
    if status in Befund.Status.values:
        qs = qs.filter(status=status)
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "ausschuss/befunde.html", {
        "page_obj": seite, "befunde": seite.object_list, "status": status, "stati": Befund.Status.choices,
        **_rechte(request.user), **_verweisrechte(request.user)})


def _befund(pk):
    return get_object_or_404(Befund.objects.select_related(
        *(f"rueckmeldung__{r}" for r in RM_RELATED), "fehlerart", "achtd", "abweichung", "erstellt_von",
        "abgeschlossen_von"), pk=pk)


@recht_erforderlich(MODUL, "anlegen")
def befund_erfassen(request, rm_pk):
    rm = get_object_or_404(Rueckmeldung.objects.select_related(*RM_RELATED), pk=rm_pk)
    vorhanden = Befund.objects.filter(rueckmeldung=rm).first()
    if vorhanden:
        return redirect("ausschuss:befund", vorhanden.pk)
    if rm.ausschuss_menge <= 0 and rm.nacharbeit_menge <= 0:
        messages.error(request, "Befunde sind nur für Rückmeldungen mit Ausschuss oder Nacharbeit möglich.")
        return redirect("ausschuss:rueckmeldungen")
    form = BefundForm(request.POST or None, rueckmeldung=rm)
    if request.method == "POST" and form.is_valid():
        befund = form.speichern(request.user)
        if befund:
            messages.success(request, "Befund erfasst.")
            return redirect("ausschuss:befund", befund.pk)
    return render(request, "ausschuss/befund_form.html", {"form": form, "rm": rm, "befund": None,
                                                           **_verweisrechte(request.user)})


@recht_erforderlich(MODUL, "aendern")
def befund_bearbeiten(request, pk):
    befund = _befund(pk)
    if not befund.ist_offen:
        messages.error(request, "Der Befund ist abgeschlossen – bitte zuerst wiedereröffnen.")
        return redirect("ausschuss:befund", pk)
    form = BefundForm(request.POST or None, instance=befund, rueckmeldung=befund.rueckmeldung)
    if request.method == "POST" and form.is_valid():
        if form.speichern(request.user):
            messages.success(request, "Befund gespeichert.")
            return redirect("ausschuss:befund", pk)
    return render(request, "ausschuss/befund_form.html", {"form": form, "rm": befund.rueckmeldung,
                                                           "befund": befund, **_verweisrechte(request.user)})


@recht_erforderlich(MODUL)
def befund_detail(request, pk):
    befund = _befund(pk)
    return render(request, "ausschuss/befund_detail.html", {
        "befund": befund, "rm": befund.rueckmeldung, "protokoll": befund.protokoll.select_related("benutzer"),
        "wiedereroeffnen_form": WiedereroeffnenForm(), **_rechte(request.user), **_verweisrechte(request.user),
        "darf_8d_anlegen": hat_recht(request.user, "pruefmittel", "anlegen"),
    })


def _aktion(request, pk, funktion, erfolg):
    try:
        ergebnis = funktion()
    except (AusschussFehler, PMFehler) as exc:  # PMFehler: fachlicher Fehler beim Anlegen des 8D-Reports
        messages.error(request, str(exc))
    else:
        messages.success(request, erfolg(ergebnis) if callable(erfolg) else erfolg)
    return redirect("ausschuss:befund", pk)


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def befund_abschliessen(request, pk):
    befund = get_object_or_404(Befund, pk=pk)
    return _aktion(request, pk, lambda: services.befund_abschliessen(befund, request.user), "Befund abgeschlossen.")


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def befund_wiedereroeffnen(request, pk):
    befund = get_object_or_404(Befund, pk=pk)
    form = WiedereroeffnenForm(request.POST)
    grund = form.cleaned_data["grund"] if form.is_valid() else ""
    return _aktion(request, pk, lambda: services.befund_wiedereroeffnen(befund, request.user, grund),
                   "Befund wiedereröffnet.")


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def befund_achtd(request, pk):
    befund = get_object_or_404(Befund, pk=pk)
    if not hat_recht(request.user, "pruefmittel", "anlegen"):
        messages.error(request, "Für das Anlegen eines 8D-Reports ist zusätzlich das Recht "
                                "„Prüfmittel & QS-Dokumentation – anlegen“ erforderlich.")
        return redirect("ausschuss:befund", pk)
    return _aktion(request, pk, lambda: services.achtd_aus_befund(befund, request.user),
                   lambda r: f"8D-Report {r.nummer} angelegt und mit dem Befund verknüpft.")
