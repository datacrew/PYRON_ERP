"""Oberfläche Werkzeug- und Vorrichtungsverwaltung (P6 D2): Werkzeugliste mit Ampel aus der Instandhaltung,
Verfügbarkeit im Zeitraum, Reservierungen, Werkzeugdetail mit Aktionen (Reservieren, Ausgabe, Umsetzung, Übergabe
extern, Rückgabe, Zustand, Sperre, Ausmusterung, Störmeldung) und Protokoll. Rechte über das Modul „werkzeuge“
(siehe ``apps.py``). Prüffristen und Wartung werden aus der Instandhaltung gelesen und dort gepflegt."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import (
    AusgabeForm, ExternForm, FilterForm, GrundForm, ReservierungAendernForm, ReservierungFilterForm,
    ReservierungForm, RueckgabeForm, StoerungForm, UmsetzenForm, WerkzeugForm, ZeitraumForm, ZustandForm,
)
from .models import Reservierung, Werkzeug, Werkzeugprotokoll, WZFehler

MODUL = "werkzeuge"
LISTE_RELATED = ("ort_arbeitsplatz", "lagerort", "lagerplatz")
RES_RELATED = ("werkzeug", "auftrag", "auftrag__artikel", "arbeitsgang", "arbeitsplatz")

#: Aktion → (Formular, benötigtes Recht, Ausführung)
AKTIONEN = {
    "ausgeben": (AusgabeForm, "aendern",
                 lambda w, d, u: services.ausgeben(w, arbeitsplatz=d["arbeitsplatz"], reservierung=d["reservierung"],
                                                   benutzer=u), "Werkzeug {n} ausgegeben."),
    "umsetzen": (UmsetzenForm, "aendern",
                 lambda w, d, u: services.umsetzen(w, arbeitsplatz=d["arbeitsplatz"], text=d["text"], benutzer=u),
                 "Werkzeug {n} umgesetzt."),
    "extern": (ExternForm, "aendern",
               lambda w, d, u: services.extern_uebergeben(w, ort_extern=d["ort_extern"], text=d["text"],
                                                          zustand=d["zustand"] or None, benutzer=u),
               "Werkzeug {n} extern übergeben."),
    "zurueckgeben": (RueckgabeForm, "aendern",
                     lambda w, d, u: services.zurueckgeben(w, zustand=d["zustand"] or None, nutzung=d["nutzung"],
                                                           text=d["text"], stoerung=d["stoerung"], benutzer=u),
                     "Werkzeug {n} ins Lager zurückgegeben."),
    "zustand": (ZustandForm, "aendern",
                lambda w, d, u: services.zustand_setzen(w, d["zustand"], d["text"], benutzer=u),
                "Zustand von {n} geändert."),
    "stoerung": (StoerungForm, "lesen",
                 lambda w, d, u: services.stoerung_melden(w, d["beschreibung"], benutzer=u),
                 "Störung zu {n} an die Instandhaltung gemeldet."),
    "sperren": (GrundForm, "freigeben", lambda w, d, u: services.sperren(w, d["grund"], benutzer=u),
                "Werkzeug {n} gesperrt."),
    "entsperren": (None, "freigeben", lambda w, d, u: services.entsperren(w, benutzer=u), "Werkzeug {n} entsperrt."),
    "ausmustern": (GrundForm, "freigeben", lambda w, d, u: services.ausmustern(w, d["grund"], benutzer=u),
                   "Werkzeug {n} ausgemustert."),
}


def _rechte(user):
    return {f"darf_{a}": hat_recht(user, MODUL, a) for a in ("anlegen", "aendern", "freigeben")}


def _pruefe(request, aktion):
    if not hat_recht(request.user, MODUL, aktion):
        raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „{MODUL}“.")


def _suche(qs, q, praefix=""):
    if not q:
        return qs
    return qs.filter(Q(**{f"{praefix}nummer__icontains": q}) | Q(**{f"{praefix}bezeichnung__icontains": q})
                     | Q(**{f"{praefix}seriennummer__icontains": q}) | Q(**{f"{praefix}zeichnung__icontains": q}))


# ------------------------------------------------------------------ Liste / Übersicht

@recht_erforderlich(MODUL)
def index(request):
    form = FilterForm(request.GET or None)
    d = form.cleaned_data if form.is_bound and form.is_valid() else {}
    qs = Werkzeug.objects.select_related(*LISTE_RELATED)
    status = d.get("status") or ""
    if status == "":
        qs = qs.exclude(status=Werkzeug.Status.AUSGEMUSTERT)
    elif status != "alle":
        qs = qs.filter(status=status)
    for feld in ("art", "ort", "zustand"):
        if d.get(feld):
            qs = qs.filter(**{feld: d[feld]})
    q = (d.get("q") or "").strip()
    if q:
        exakt = qs.filter(nummer__iexact=q).first()
        if exakt is not None and request.GET.get("scan"):
            return redirect("werkzeuge:detail", exakt.pk)
        qs = _suche(qs, q)
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    info = services.wartungsinfo(seite.object_list)
    zeilen = [(w, info[w.pk]) for w in seite.object_list]
    return render(request, "werkzeuge/index.html", {
        "form": form, "page_obj": seite, "zeilen": zeilen, "k": services.uebersicht(), **_rechte(request.user)})


@recht_erforderlich(MODUL)
def verfuegbarkeit(request):
    form = ZeitraumForm(request.GET or None)
    von, bis = form.zeitraum()
    d = form.cleaned_data if form.is_bound and form.is_valid() else {}
    qs = Werkzeug.objects.filter(status=Werkzeug.Status.AKTIV).select_related(*LISTE_RELATED)
    if d.get("art"):
        qs = qs.filter(art=d["art"])
    qs = _suche(qs, (d.get("q") or "").strip())
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    zeilen = services.verfuegbarkeit(seite.object_list, von, bis)
    return render(request, "werkzeuge/verfuegbarkeit.html", {
        "form": form, "von": von, "bis": bis, "page_obj": seite, "zeilen": zeilen,
        "frei": sum(1 for z in zeilen if z[3]), **_rechte(request.user)})


@recht_erforderlich(MODUL)
def reservierungen(request):
    form = ReservierungFilterForm(request.GET or None)
    d = form.cleaned_data if form.is_bound and form.is_valid() else {}
    qs = Reservierung.objects.select_related(*RES_RELATED).order_by("von", "pk")
    status = d.get("status") or ""
    if status == "":
        qs = qs.filter(status__in=Reservierung.AKTIVE_STATI)
    elif status != "alle":
        qs = qs.filter(status=status).order_by("-von", "-pk")
    if d.get("auftrag"):
        qs = qs.filter(auftrag__nummer__icontains=d["auftrag"].strip())
    qs = _suche(qs, (d.get("q") or "").strip(), "werkzeug__")
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "werkzeuge/reservierungen.html", {"form": form, "page_obj": seite,
                                                             **_rechte(request.user)})


@recht_erforderlich(MODUL)
def protokoll(request):
    qs = Werkzeugprotokoll.objects.select_related("werkzeug", "reservierung__auftrag", "benutzer")
    aktion = request.GET.get("aktion", "")
    if aktion in Werkzeugprotokoll.Aktion.values:
        qs = qs.filter(aktion=aktion)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(werkzeug__nummer__icontains=q)
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "werkzeuge/protokoll.html", {
        "page_obj": seite, "aktion": aktion, "q": q, "aktionen": Werkzeugprotokoll.Aktion.choices})


# ------------------------------------------------------------------ Stammdaten

@recht_erforderlich(MODUL, "anlegen")
def neu(request):
    form = WerkzeugForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = dict(form.cleaned_data)
        try:
            w = services.werkzeug_anlegen(benutzer=request.user, **d)
        except WZFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Werkzeug {w.nummer} angelegt.")
            return redirect("werkzeuge:detail", w.pk)
    return render(request, "werkzeuge/formular.html", {"form": form, "titel": "Werkzeug / Vorrichtung anlegen",
                                                        "zurueck": "werkzeuge:index"})


@recht_erforderlich(MODUL, "aendern")
def bearbeiten(request, pk):
    w = get_object_or_404(Werkzeug, pk=pk)
    if w.status == Werkzeug.Status.AUSGEMUSTERT:
        messages.error(request, f"Werkzeug {w.nummer} ist ausgemustert und kann nicht mehr geändert werden.")
        return redirect("werkzeuge:detail", w.pk)
    form = WerkzeugForm(request.POST or None, instance=Werkzeug.objects.get(pk=pk))
    if request.method == "POST" and form.is_valid():
        try:
            services.werkzeug_aendern(w, benutzer=request.user, **form.cleaned_data)
        except WZFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Werkzeug {w.nummer} gespeichert.")
            return redirect("werkzeuge:detail", w.pk)
    return render(request, "werkzeuge/formular.html", {"form": form, "werkzeug": w,
                                                        "titel": f"Werkzeug {w.nummer} bearbeiten"})


@recht_erforderlich(MODUL)
def detail(request, pk):
    w = get_object_or_404(Werkzeug.objects.select_related(
        *LISTE_RELATED, "artikel", "erzeugnis", "eigentuemer", "anlage", "ort_reservierung__auftrag"), pk=pk)
    info = services.wartungsinfo([w])[w.pk]
    res = (Reservierung.objects.filter(werkzeug=w).select_related("auftrag", "arbeitsgang", "arbeitsplatz")
           .order_by("-von", "-pk"))
    if not request.GET.get("alle_res"):
        res = res.filter(status__in=Reservierung.AKTIVE_STATI)
    prot = w.protokoll.select_related("reservierung__auftrag", "benutzer")[:50]
    rechte = _rechte(request.user)
    formulare = {}
    if rechte["darf_aendern"] and w.status != Werkzeug.Status.AUSGEMUSTERT:
        if w.ort == Werkzeug.Ort.LAGER:
            formulare["ausgeben"] = AusgabeForm(werkzeug=w, prefix="ausgeben")
            formulare["extern"] = ExternForm(prefix="extern")
        elif w.ort == Werkzeug.Ort.ARBEITSPLATZ:
            formulare["umsetzen"] = UmsetzenForm(prefix="umsetzen")
        if w.ort != Werkzeug.Ort.LAGER:
            formulare["zurueckgeben"] = RueckgabeForm(prefix="zurueckgeben")
        formulare["zustand"] = ZustandForm(prefix="zustand", initial={"zustand": w.zustand})
    return render(request, "werkzeuge/detail.html", {
        "w": w, "info": info, "hindernisse": services.hindernisse(w, info), "reservierungen": res,
        "protokoll": prot, "formulare": formulare, "stoerung_form": StoerungForm(prefix="stoerung"),
        "grund_form": GrundForm(prefix="grund"), "darf_instandhaltung": hat_recht(request.user, "instandhaltung"),
        "darf_produktion": hat_recht(request.user, "produktion"), **rechte})


@require_POST
@recht_erforderlich(MODUL)
def aktion(request, pk, name):
    if name not in AKTIONEN:
        raise Http404("Unbekannte Aktion.")
    form_klasse, recht, ausfuehren, meldung = AKTIONEN[name]
    _pruefe(request, recht)
    w = get_object_or_404(Werkzeug, pk=pk)
    daten = {}
    if form_klasse is not None:
        prefix = "grund" if form_klasse is GrundForm else name
        kwargs = {"werkzeug": w} if form_klasse is AusgabeForm else {}
        form = form_klasse(request.POST, prefix=prefix, **kwargs)
        if not form.is_valid():
            fehler = "; ".join(f"{form.fields[f].label if f in form.fields else ''}: {' '.join(e)}".lstrip(": ")
                               for f, e in form.errors.items())
            messages.error(request, f"Bitte Eingaben prüfen – {fehler}")
            return redirect("werkzeuge:detail", w.pk)
        daten = form.cleaned_data
    try:
        ausfuehren(w, daten, request.user)
        messages.success(request, meldung.format(n=w.nummer))
    except WZFehler as exc:
        messages.error(request, str(exc))
    return redirect("werkzeuge:detail", w.pk)


# ------------------------------------------------------------------ Reservierung

@recht_erforderlich(MODUL, "anlegen")
def reservieren(request, pk):
    w = get_object_or_404(Werkzeug.objects.select_related(*LISTE_RELATED), pk=pk)
    initial = {}
    if request.GET.get("auftrag"):
        initial["auftrag"] = request.GET["auftrag"]
    form = ReservierungForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            r, hinweise = services.reservieren(w, von=d["von"], bis=d["bis"], auftrag=d["auftrag"],
                                               arbeitsgang=d["arbeitsgang"], arbeitsplatz=d["arbeitsplatz"],
                                               zweck=d["zweck"], benutzer=request.user)
        except WZFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Werkzeug {w.nummer} reserviert: {r.bezug_text}.")
            for h in hinweise:
                messages.warning(request, f"Hinweis: {h} – vor der Ausgabe klären.")
            return redirect("werkzeuge:detail", w.pk)
    belegt = (Reservierung.objects.filter(werkzeug=w, status__in=Reservierung.AKTIVE_STATI)
              .select_related("auftrag", "arbeitsgang").order_by("von"))
    return render(request, "werkzeuge/reservieren.html", {"form": form, "w": w, "belegt": belegt})


@recht_erforderlich(MODUL, "aendern")
def reservierung_bearbeiten(request, pk):
    r = get_object_or_404(Reservierung.objects.select_related(*RES_RELATED), pk=pk)
    if not r.ist_aktiv:
        messages.error(request, f"Die Reservierung ist {r.get_status_display().lower()}.")
        return redirect("werkzeuge:detail", r.werkzeug_id)
    form = ReservierungAendernForm(request.POST or None, initial={"von": r.von, "bis": r.bis, "zweck": r.zweck,
                                                                  "arbeitsplatz": r.arbeitsplatz})
    storno = GrundForm(prefix="grund")
    if request.method == "POST":
        try:
            if request.POST.get("aktion") == "stornieren":
                storno = GrundForm(request.POST, prefix="grund")
                if storno.is_valid():
                    services.reservierung_stornieren(r, storno.cleaned_data["grund"], benutzer=request.user)
                    messages.success(request, "Reservierung storniert.")
                    return redirect("werkzeuge:detail", r.werkzeug_id)
            elif form.is_valid():
                d = form.cleaned_data
                services.reservierung_aendern(r, von=d["von"], bis=d["bis"], arbeitsplatz=d["arbeitsplatz"],
                                              zweck=d["zweck"], benutzer=request.user)
                messages.success(request, "Reservierung geändert.")
                return redirect("werkzeuge:detail", r.werkzeug_id)
        except WZFehler as exc:
            messages.error(request, str(exc))
    return render(request, "werkzeuge/reservierung_form.html", {"form": form, "storno": storno, "r": r})
