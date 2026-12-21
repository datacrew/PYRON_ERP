"""Oberfläche Schichtplanung (P6 C3): Pläne (erstellen → prüfen → freigeben, neue Version), Einsätze, Erzeugung aus
Schichtmodellen, Warnungen, Schichttausch, Abwesenheiten, Soll/Ist-Vergleich, Protokoll und „Mein Dienstplan“.
Rechte siehe ``apps.py`` (Modul ``schichtplanung``) und ``apps/schichtplanung_abwesenheit/apps.py``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import (AbwesenheitForm, EinsatzForm, EntscheidungForm, FreigabeForm, PlanFilterForm, PlanForm,
                    TauschForm)
from .models import Abwesenheit, Einsatz, Plan, SchichtplanFehler, Schichtplanprotokoll, Tausch

MODUL = services.MODUL
MODUL_ABW = services.MODUL_ABWESENHEIT
AKTIONEN = ("lesen", "anlegen", "aendern", "freigeben", "loeschen")


def _rechte(user):
    r = {a: hat_recht(user, MODUL, a) for a in AKTIONEN}
    r.update({f"abw_{a}": hat_recht(user, MODUL_ABW, a) for a in AKTIONEN[:4]})
    return r


def _fehler(request, exc):
    messages.error(request, str(exc))


def dashboard_hinweise(request):
    """Hinweise für die Startseite (über ``erp_modul['dashboard']``)."""
    h = []
    if hat_recht(request.user, MODUL, "freigeben"):
        n = Plan.objects.filter(status=Plan.Status.GEPRUEFT).count()
        if n:
            h.append({"stufe": "info", "text": f"{n} geprüfte(r) Schichtplan/-pläne warten auf die Freigabe.",
                      "url": reverse("schichtplanung:index") + "?status=GEPRUEFT"})
        n = Tausch.objects.filter(status=Tausch.Status.BEANTRAGT).count()
        if n:
            h.append({"stufe": "warning", "text": f"{n} Schichttausch-Antrag/-Anträge offen.",
                      "url": reverse("schichtplanung:tausche")})
    if hat_recht(request.user, MODUL_ABW, "freigeben"):
        n = Abwesenheit.objects.filter(status=Abwesenheit.Status.BEANTRAGT).count()
        if n:
            h.append({"stufe": "warning", "text": f"{n} Abwesenheitsantrag/-anträge offen.",
                      "url": reverse("schichtplanung:abwesenheiten") + "?status=BEANTRAGT"})
    return h


# ------------------------------------------------------------------ Pläne

@recht_erforderlich(MODUL)
def index(request):
    form = PlanFilterForm(request.GET or None)
    qs = Plan.objects.select_related("linie").annotate(anzahl=Count("einsaetze")).order_by("-von", "linie__code",
                                                                                         "-version")
    if form.is_valid():
        if form.cleaned_data.get("linie"):
            qs = qs.filter(linie=form.cleaned_data["linie"])
        if form.cleaned_data.get("status"):
            qs = qs.filter(status=form.cleaned_data["status"])
    return render(request, "schichtplanung/index.html", {
        "form": form, "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")), "r": _rechte(request.user)})


@recht_erforderlich(MODUL, "anlegen")
def plan_neu(request):
    form = PlanForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            plan = services.plan_speichern(form.save(commit=False), request.user)
        except SchichtplanFehler as exc:
            _fehler(request, exc)
        else:
            messages.success(request, f"Plan {plan.nummer} angelegt.")
            return redirect("schichtplanung:plan", plan.pk)
    return render(request, "schichtplanung/plan_form.html", {"form": form, "titel": "Neuer Schichtplan"})


@recht_erforderlich(MODUL, "aendern")
def plan_bearbeiten(request, pk):
    plan = get_object_or_404(Plan, pk=pk)
    if not plan.bearbeitbar:
        messages.error(request, "Freigegebene Pläne sind unveränderlich – bitte eine neue Version anlegen.")
        return redirect("schichtplanung:plan", pk)
    form = PlanForm(request.POST or None, instance=plan)
    if request.method == "POST" and form.is_valid():
        try:
            services.plan_speichern(form.save(commit=False), request.user)
        except SchichtplanFehler as exc:
            _fehler(request, exc)
        else:
            messages.success(request, "Plan gespeichert.")
            return redirect("schichtplanung:plan", pk)
    return render(request, "schichtplanung/plan_form.html", {"form": form, "plan": plan,
                                                               "titel": f"Plan {plan.nummer} bearbeiten"})


@recht_erforderlich(MODUL)
def plan_detail(request, pk):
    plan = get_object_or_404(Plan.objects.select_related("linie", "vorgaenger", "erstellt_von", "geprueft_von",
                                                         "freigegeben_von"), pk=pk)
    r = _rechte(request.user)
    belegungen = services.belegungen_plan(plan)
    schichten, zeilen = services.raster(plan, belegungen)
    warnungen = services.pruefen(plan) if belegungen else []
    return render(request, "schichtplanung/plan_detail.html", {
        "plan": plan, "r": r, "schichten": schichten, "zeilen": zeilen, "warnungen": warnungen,
        "anzahl_warnungen": services.anzahl_warnungen(warnungen), "hinweis_recht": services.HINWEIS_RECHT,
        "einsatz_form": EinsatzForm(plan=plan) if plan.bearbeitbar and r["anlegen"] else None,
        "freigabe_form": FreigabeForm(), "nachfolger": Plan.objects.filter(vorgaenger=plan).first(),
        "pruefsumme_ok": (services.pruefsumme_plan(plan) == plan.pruefsumme) if plan.pruefsumme else None,
        "einsaetze": sorted(belegungen, key=lambda b: (b.datum, b.schicht.reihenfolge, b.mitarbeiter.nachname)),
        "tausche": Tausch.objects.filter(einsatz__plan=plan).select_related("einsatz__schicht", "abgeber",
                                                                            "uebernehmer")})


@recht_erforderlich(MODUL, "anlegen")
def einsatz_neu(request, pk):
    plan = get_object_or_404(Plan.objects.select_related("linie"), pk=pk)
    form = EinsatzForm(request.POST or None, plan=plan)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            neu, alt = services.einsaetze_anlegen(plan, form.tage(), d["schicht"], list(d["mitarbeiter"]),
                                                  request.user, arbeitsplatz=d.get("arbeitsplatz"),
                                                  bemerkung=d.get("bemerkung", ""))
        except SchichtplanFehler as exc:
            _fehler(request, exc)
        else:
            messages.success(request, f"{neu} Einsatz/Einsätze angelegt" + (f", {alt} bereits vorhanden." if alt
                                                                           else "."))
            return redirect("schichtplanung:plan", pk)
    return render(request, "schichtplanung/einsatz_form.html", {"form": form, "plan": plan})


@require_POST
@recht_erforderlich(MODUL, "loeschen")
def einsatz_loeschen(request, pk):
    e = get_object_or_404(Einsatz.objects.select_related("plan", "schicht", "mitarbeiter"), pk=pk)
    try:
        services.einsatz_loeschen(e, request.user)
    except SchichtplanFehler as exc:
        _fehler(request, exc)
    else:
        messages.success(request, "Einsatz entfernt.")
    return redirect("schichtplanung:plan", e.plan_id)


@require_POST
@recht_erforderlich(MODUL, "anlegen")
def plan_erzeugen(request, pk):
    plan = get_object_or_404(Plan, pk=pk)
    try:
        z = services.erzeugen(plan, request.user)
    except SchichtplanFehler as exc:
        _fehler(request, exc)
    else:
        messages.success(request, f"{z['angelegt']} Einsatz/Einsätze aus Schichtmodellen erzeugt; übersprungen: "
                                  f"{z['abwesend']} wegen Abwesenheit, {z['frei']} wegen Feiertag/Betriebsruhe.")
    return redirect("schichtplanung:plan", pk)


@require_POST
@recht_erforderlich(MODUL, "anlegen")
def plan_pruefen(request, pk):
    plan = get_object_or_404(Plan, pk=pk)
    try:
        w = services.plan_pruefen(plan, request.user)
    except SchichtplanFehler as exc:
        _fehler(request, exc)
    else:
        anzahl = services.anzahl_warnungen(w)
        if anzahl:
            messages.warning(request, f"Plan geprüft: {anzahl} Warnung(en) – siehe Liste. Die Freigabe ist nach "
                                      "Bestätigung trotzdem möglich.")
        else:
            messages.success(request, "Plan geprüft: keine Warnungen.")
    return redirect("schichtplanung:plan", pk)


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def plan_freigeben(request, pk):
    plan = get_object_or_404(Plan, pk=pk)
    form = FreigabeForm(request.POST)
    form.is_valid()
    try:
        plan = services.freigeben(plan, request.user, bestaetigt=form.cleaned_data.get("bestaetigt", False),
                                  begruendung=form.cleaned_data.get("begruendung", ""))
    except SchichtplanFehler as exc:
        _fehler(request, exc)
    else:
        messages.success(request, f"Plan {plan.nummer} freigegeben – ab jetzt unveränderlich.")
    return redirect("schichtplanung:plan", pk)


@require_POST
@recht_erforderlich(MODUL, "aendern")
def plan_version(request, pk):
    plan = get_object_or_404(Plan, pk=pk)
    try:
        neu = services.neue_version(plan, request.user)
    except SchichtplanFehler as exc:
        _fehler(request, exc)
        return redirect("schichtplanung:plan", pk)
    messages.success(request, f"Neue Version {neu.nummer} (Version {neu.version}) als Entwurf angelegt.")
    return redirect("schichtplanung:plan", neu.pk)


@require_POST
@recht_erforderlich(MODUL, "loeschen")
def plan_loeschen(request, pk):
    plan = get_object_or_404(Plan, pk=pk)
    try:
        services.plan_loeschen(plan, request.user)
    except SchichtplanFehler as exc:
        _fehler(request, exc)
        return redirect("schichtplanung:plan", pk)
    messages.success(request, "Plan-Entwurf gelöscht (protokolliert).")
    return redirect("schichtplanung:index")


@recht_erforderlich(MODUL)
def plan_druck(request, pk):
    plan = get_object_or_404(Plan.objects.select_related("linie", "freigegeben_von"), pk=pk)
    schichten, zeilen = services.raster(plan)
    return render(request, "schichtplanung/plan_druck.html", {"plan": plan, "schichten": schichten,
                                                                "zeilen": zeilen})


@recht_erforderlich(MODUL, "freigeben")
def soll_ist(request, pk):
    plan = get_object_or_404(Plan.objects.select_related("linie"), pk=pk)
    try:
        zeilen, summe = services.soll_ist(plan, request.user)
    except SchichtplanFehler as exc:
        _fehler(request, exc)
        return redirect("schichtplanung:plan", pk)
    return render(request, "schichtplanung/soll_ist.html", {"plan": plan, "zeilen": zeilen, "summe": summe,
                                                              "r": _rechte(request.user)})


# ------------------------------------------------------------------ Schichttausch

@recht_erforderlich(MODUL)
def tausche(request):
    qs = Tausch.objects.select_related("einsatz__plan__linie", "einsatz__schicht", "abgeber", "uebernehmer")
    status = request.GET.get("status", "")
    if status in Tausch.Status.values:
        qs = qs.filter(status=status)
    return render(request, "schichtplanung/tausche.html", {
        "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")), "status": status,
        "stati": Tausch.Status.choices, "r": _rechte(request.user)})


@recht_erforderlich(MODUL, "anlegen")
def tausch_neu(request, einsatz):
    e = get_object_or_404(Einsatz.objects.select_related("plan__linie", "schicht", "mitarbeiter"), pk=einsatz)
    form = TauschForm(request.POST or None, einsatz=e)
    if request.method == "POST" and form.is_valid():
        try:
            t = services.tausch_beantragen(e, form.cleaned_data["uebernehmer"], request.user,
                                           form.cleaned_data.get("begruendung", ""))
        except SchichtplanFehler as exc:
            _fehler(request, exc)
        else:
            messages.success(request, "Schichttausch beantragt.")
            return redirect("schichtplanung:tausch", t.pk)
    return render(request, "schichtplanung/tausch_form.html", {"form": form, "e": e})


@recht_erforderlich(MODUL)
def tausch_detail(request, pk):
    t = get_object_or_404(Tausch.objects.select_related("einsatz__plan__linie", "einsatz__schicht",
                                                        "einsatz__arbeitsplatz", "abgeber", "uebernehmer",
                                                        "beantragt_von", "entschieden_von"), pk=pk)
    return render(request, "schichtplanung/tausch_detail.html", {
        "t": t, "r": _rechte(request.user), "form": EntscheidungForm(), "hinweis_recht": services.HINWEIS_RECHT,
        "warnungen": services.tausch_pruefen(t) if t.offen else None})


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def tausch_entscheiden(request, pk, entscheidung):
    t = get_object_or_404(Tausch, pk=pk)
    form = EntscheidungForm(request.POST)
    form.is_valid()
    try:
        services.tausch_entscheiden(t, entscheidung == "genehmigen", request.user,
                                    form.cleaned_data.get("begruendung", ""),
                                    bestaetigt=form.cleaned_data.get("bestaetigt", False))
    except SchichtplanFehler as exc:
        _fehler(request, exc)
    else:
        messages.success(request, "Schichttausch genehmigt." if entscheidung == "genehmigen"
                         else "Schichttausch abgelehnt.")
    return redirect("schichtplanung:tausch", pk)


@require_POST
@recht_erforderlich(MODUL, "anlegen")
def tausch_zurueckziehen(request, pk):
    t = get_object_or_404(Tausch, pk=pk)
    try:
        services.tausch_zurueckziehen(t, request.user)
    except SchichtplanFehler as exc:
        _fehler(request, exc)
    else:
        messages.success(request, "Antrag zurückgezogen.")
    return redirect("schichtplanung:tausch", pk)


# ------------------------------------------------------------------ Abwesenheiten (eigenes Rechte-Modul)

@recht_erforderlich(MODUL_ABW)
def abwesenheiten(request):
    qs = Abwesenheit.objects.select_related("mitarbeiter").order_by("-von", "mitarbeiter__nachname")
    status = request.GET.get("status", "")
    if status in Abwesenheit.Status.values:
        qs = qs.filter(status=status)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(mitarbeiter__nachname__icontains=q) | Q(mitarbeiter__vorname__icontains=q)
                       | Q(mitarbeiter__personalnummer__icontains=q))
    return render(request, "schichtplanung/abwesenheiten.html", {
        "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")), "status": status, "q": q,
        "stati": Abwesenheit.Status.choices, "r": _rechte(request.user)})


def _abwesenheit_formular(request, a, titel):
    darf = hat_recht(request.user, MODUL_ABW, "freigeben")
    form = AbwesenheitForm(request.POST or None, instance=a, darf_genehmigen=darf)
    if request.method == "POST" and form.is_valid():
        try:
            a = services.abwesenheit_speichern(form.save(commit=False), request.user,
                                               genehmigen=darf and form.cleaned_data.get("genehmigen", False))
        except SchichtplanFehler as exc:
            _fehler(request, exc)
        else:
            messages.success(request, "Abwesenheit gespeichert.")
            return redirect("schichtplanung:abwesenheit", a.pk)
    return render(request, "schichtplanung/abwesenheit_form.html", {"form": form, "a": a, "titel": titel})


@recht_erforderlich(MODUL_ABW, "anlegen")
def abwesenheit_neu(request):
    return _abwesenheit_formular(request, Abwesenheit(), "Neue Abwesenheit")


@recht_erforderlich(MODUL_ABW, "aendern")
def abwesenheit_bearbeiten(request, pk):
    a = get_object_or_404(Abwesenheit, pk=pk)
    if not a.offen:
        messages.error(request, "Nur beantragte Abwesenheiten können geändert werden.")
        return redirect("schichtplanung:abwesenheit", pk)
    return _abwesenheit_formular(request, a, "Abwesenheit bearbeiten")


@recht_erforderlich(MODUL_ABW)
def abwesenheit_detail(request, pk):
    a = get_object_or_404(Abwesenheit.objects.select_related("mitarbeiter", "erfasst_von", "entschieden_von"), pk=pk)
    return render(request, "schichtplanung/abwesenheit_detail.html", {
        "a": a, "r": _rechte(request.user), "form": EntscheidungForm(),
        "eingeplant": services.eingeplant_waehrend(a) if a.status in (Abwesenheit.Status.BEANTRAGT,
                                                                       Abwesenheit.Status.GENEHMIGT) else []})


@require_POST
@recht_erforderlich(MODUL_ABW)
def abwesenheit_entscheiden(request, pk, entscheidung):
    a = get_object_or_404(Abwesenheit, pk=pk)
    status = {"genehmigen": Abwesenheit.Status.GENEHMIGT, "ablehnen": Abwesenheit.Status.ABGELEHNT,
              "stornieren": Abwesenheit.Status.STORNIERT}.get(entscheidung)
    noetig = "aendern" if status == Abwesenheit.Status.STORNIERT else "freigeben"
    if status is None or not hat_recht(request.user, MODUL_ABW, noetig):
        messages.error(request, "Dafür fehlt die Berechtigung.")
        return redirect("schichtplanung:abwesenheit", pk)
    form = EntscheidungForm(request.POST)
    form.is_valid()
    try:
        services.abwesenheit_entscheiden(a, status, request.user, form.cleaned_data.get("begruendung", ""))
    except SchichtplanFehler as exc:
        _fehler(request, exc)
    else:
        messages.success(request, f"Abwesenheit {Abwesenheit.Status(status).label.lower()}.")
    return redirect("schichtplanung:abwesenheit", pk)


# ------------------------------------------------------------------ Protokoll

@recht_erforderlich(MODUL, "freigeben")
def protokoll(request):
    qs = Schichtplanprotokoll.objects.order_by("-pk")
    return render(request, "schichtplanung/protokoll.html", {
        "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")), "r": _rechte(request.user)})


# ------------------------------------------------------------------ Mein Dienstplan (eigene Daten, nur lesend)

@login_required
def mein(request):
    ma = getattr(request.user, "mitarbeiter", None)
    kontext = {"ma": ma}
    if ma is not None:
        kontext.update(services.mein_dienstplan(ma))
    return render(request, "schichtplanung/mein.html", kontext)
