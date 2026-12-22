"""Oberfläche Instandhaltung (P5 E3): Übersicht mit Fälligkeiten, Störung melden (mobil), Störmeldungen,
Wartungsaufträge (einplanen, beginnen, Ersatzteile, erledigen mit Nachweis, stornieren), Wartungspläne, Zähler und
Protokoll. Rechte: lesen; anlegen = melden/ablesen; aendern = planen; freigeben = erledigen; loeschen = stornieren."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import (
    AuftragForm, EinplanenForm, EntnahmeForm, ErledigenForm, GrundForm, PlanTeilForm, StoermeldungForm,
    WartungsplanForm, ZaehlerForm, ZaehlerstandForm,
)
from .models import IHFehler, IHProtokoll, Stoermeldung, Wartungsauftrag, Wartungsplan, Zaehler, Zaehlerstand

MODUL = "instandhaltung"
OBJEKT = ("arbeitsplatz", "anlage", "werkzeug")


def _nav(request, aktiv):
    u = request.user
    return {"aktiv": aktiv, "darf_anlegen": hat_recht(u, MODUL, "anlegen"),
            "darf_aendern": hat_recht(u, MODUL, "aendern"), "darf_freigeben": hat_recht(u, MODUL, "freigeben"),
            "darf_loeschen": hat_recht(u, MODUL, "loeschen")}


def _pruefe(request, aktion):
    if not hat_recht(request.user, MODUL, aktion):
        raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „{MODUL}“.")


@recht_erforderlich(MODUL)
def index(request):
    if request.method == "POST":
        _pruefe(request, "aendern")
        try:
            erg = services.faelligkeiten_pruefen(benutzer=request.user)
            messages.success(request, erg.meldung)
        except IHFehler as exc:
            messages.error(request, str(exc))
        return redirect("instandhaltung:index")
    kennzahlen, vorschau = services.uebersicht()
    offene = (Wartungsauftrag.objects.filter(status__in=Wartungsauftrag.OFFENE_STATI)
              .select_related(*OBJEKT, "zustaendig").order_by("faellig_am", "pk")[:15])
    neue = Stoermeldung.objects.filter(status=Stoermeldung.Status.NEU).select_related(*OBJEKT, "gemeldet_von")[:10]
    return render(request, "instandhaltung/index.html", {**_nav(request, "index"), "k": kennzahlen,
                                                         "vorschau": vorschau[:25], "offene": offene, "neue": neue})


@recht_erforderlich(MODUL, "anlegen")
def melden(request):
    """Mobile Störmeldung und Zählerablesung für Werker (große Touch-Ziele)."""
    form, zform = StoermeldungForm(prefix="s"), ZaehlerstandForm(prefix="z")
    if request.method == "POST":
        try:
            if request.POST.get("aktion") == "zaehler":
                zform = ZaehlerstandForm(request.POST, prefix="z")
                if zform.is_valid():
                    d = zform.cleaned_data
                    services.zaehler_ablesen(d["zaehler"], d["stand"], benutzer=request.user,
                                             quelle=Zaehlerstand.Quelle.MOBIL, bemerkung=d["bemerkung"])
                    messages.success(request, f"Zählerstand {d['zaehler'].bezeichnung} erfasst.")
                    return redirect("instandhaltung:melden")
            else:
                form = StoermeldungForm(request.POST, prefix="s")
                if form.is_valid():
                    d = form.cleaned_data
                    m = services.stoerung_melden(beschreibung=d["beschreibung"], arbeitsplatz=d["arbeitsplatz"],
                                                 anlage=d["anlage"], werkzeug=d["werkzeug"],
                                                 prioritaet=d["prioritaet"],
                                                 stillstand=d["stillstand"], benutzer=request.user)
                    messages.success(request, f"Störung {m.nummer} gemeldet – die Instandhaltung ist informiert.")
                    return redirect("instandhaltung:melden")
        except IHFehler as exc:
            messages.error(request, str(exc))
    eigene = (Stoermeldung.objects.filter(gemeldet_von=request.user).select_related(*OBJEKT)[:5]
              if request.user.is_authenticated else [])
    return render(request, "instandhaltung/melden.html", {**_nav(request, "melden"), "form": form, "zform": zform,
                                                          "eigene": eigene})


@recht_erforderlich(MODUL)
def stoermeldungen(request):
    if request.method == "POST":
        _pruefe(request, "aendern")
        m = get_object_or_404(Stoermeldung, pk=request.POST.get("meldung"))
        try:
            if request.POST.get("aktion") == "uebernehmen":
                a = services.stoerung_uebernehmen(m, benutzer=request.user)
                messages.success(request, f"Störungsauftrag {a.nummer} angelegt.")
                return redirect("instandhaltung:auftrag_detail", a.pk)
            if request.POST.get("aktion") == "ablehnen":
                services.stoerung_ablehnen(m, request.POST.get("grund", ""), benutzer=request.user)
                messages.success(request, f"Störmeldung {m.nummer} abgelehnt.")
            else:
                raise Http404("Unbekannte Aktion.")
        except IHFehler as exc:
            messages.error(request, str(exc))
        return redirect("instandhaltung:stoermeldungen")
    status = request.GET.get("status", Stoermeldung.Status.NEU)
    qs = Stoermeldung.objects.select_related(*OBJEKT, "gemeldet_von").prefetch_related("auftraege")
    if status in Stoermeldung.Status.values:
        qs = qs.filter(status=status)
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "instandhaltung/stoermeldungen.html", {
        **_nav(request, "stoermeldungen"), "page_obj": seite, "status": status, "stati": Stoermeldung.Status.choices})


@recht_erforderlich(MODUL)
def auftraege(request):
    f = {k: request.GET.get(k, "").strip() for k in ("status", "art", "q")}
    qs = Wartungsauftrag.objects.select_related(*OBJEKT, "zustaendig", "plan")
    if f["status"] == "offen" or not f["status"]:
        f["status"] = f["status"] or "offen"
        qs = qs.filter(status__in=Wartungsauftrag.OFFENE_STATI)
    elif f["status"] in Wartungsauftrag.Status.values:
        qs = qs.filter(status=f["status"])
    if f["art"] in Wartungsauftrag.Art.values:
        qs = qs.filter(art=f["art"])
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(titel__icontains=f["q"]) |
                       Q(arbeitsplatz__code__icontains=f["q"]) | Q(anlage__inventarnummer__icontains=f["q"]) |
                       Q(werkzeug__nummer__icontains=f["q"]))
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "instandhaltung/auftraege.html", {
        **_nav(request, "auftraege"), "page_obj": seite, "f": f, "stati": Wartungsauftrag.Status.choices,
        "arten": Wartungsauftrag.Art.choices})


@recht_erforderlich(MODUL, "aendern")
def auftrag_neu(request):
    form = AuftragForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            a = services.auftrag_anlegen(benutzer=request.user, **d)
        except IHFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Wartungsauftrag {a.nummer} angelegt.")
            return redirect("instandhaltung:auftrag_detail", a.pk)
    return render(request, "instandhaltung/formular.html", {**_nav(request, "auftraege"), "form": form,
                                                            "titel": "Wartungsauftrag anlegen",
                                                            "zurueck": "instandhaltung:auftraege"})


RECHT_AKTION = {"einplanen": "aendern", "beginnen": "aendern", "entnahme": "aendern", "erledigen": "freigeben",
                "stornieren": "loeschen"}


@recht_erforderlich(MODUL)
def auftrag_detail(request, pk):
    a = get_object_or_404(Wartungsauftrag.objects.select_related(
        *OBJEKT, "plan", "stoermeldung", "zustaendig", "erledigt_von", "erstellt_von", "ausfallzeit"), pk=pk)
    initial_plan = {"geplant_von": a.geplant_von or a.faellig_am, "geplant_bis": a.geplant_bis,
                    "stunden_je_tag": a.stunden_je_tag}
    einplanen_form, entnahme_form = EinplanenForm(initial=initial_plan), EntnahmeForm(initial={
        "artikel": request.GET.get("artikel"), "menge": request.GET.get("menge")})
    erledigen_form, grund_form = ErledigenForm(), GrundForm()
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion not in RECHT_AKTION:
            raise Http404("Unbekannte Aktion.")
        _pruefe(request, RECHT_AKTION[aktion])
        try:
            if aktion == "einplanen":
                einplanen_form = EinplanenForm(request.POST)
                if not einplanen_form.is_valid():
                    raise IHFehler("Bitte den Planungszeitraum prüfen.")
                d = einplanen_form.cleaned_data
                services.einplanen(a, d["geplant_von"], d["geplant_bis"], d["stunden_je_tag"], benutzer=request.user)
                zusatz = " – Ausfallzeit in der Kapazitätsplanung gesetzt." if a.arbeitsplatz_id else "."
                messages.success(request, "Auftrag eingeplant" + zusatz)
            elif aktion == "beginnen":
                services.beginnen(a, benutzer=request.user)
                messages.success(request, "Arbeit begonnen.")
            elif aktion == "entnahme":
                entnahme_form = EntnahmeForm(request.POST)
                if not entnahme_form.is_valid():
                    raise IHFehler("Bitte die Angaben zum Ersatzteil prüfen.")
                d = entnahme_form.cleaned_data
                charge = None
                if d["chargennummer"]:
                    from apps.lager.models import LagerFehler
                    from apps.lager.services import charge_holen
                    try:
                        charge = charge_holen(d["artikel"], d["chargennummer"])
                    except LagerFehler as exc:
                        raise IHFehler(str(exc)) from None
                e = services.ersatzteil_buchen(a, d["artikel"], d["menge"], d["lagerort"],
                                               lagerplatz=d["lagerplatz"], charge=charge,
                                               rueckgabe=d["rueckgabe"], benutzer=request.user)
                messages.success(request, f"{e.get_art_display()} gebucht ({e.wert} €).")
            elif aktion == "erledigen":
                erledigen_form = ErledigenForm(request.POST)
                if not erledigen_form.is_valid():
                    raise IHFehler("Bitte Datum und Ergebnis / Befund angeben.")
                d = erledigen_form.cleaned_data
                services.erledigen(a, erledigt_am=d["erledigt_am"], ergebnis=d["ergebnis"],
                                   ausgefuehrt_von=d["ausgefuehrt_von"], arbeitszeit_stunden=d["arbeitszeit_stunden"],
                                   zaehlerstand=d["zaehlerstand"],
                                   erledigte_punkte=[int(x) for x in request.POST.getlist("punkt") if x.isdigit()],
                                   benutzer=request.user)
                messages.success(request, "Erledigt – Wartungsnachweis festgeschrieben.")
            else:
                grund_form = GrundForm(request.POST)
                if not grund_form.is_valid():
                    raise IHFehler("Bitte einen Stornogrund angeben.")
                services.stornieren(a, grund_form.cleaned_data["grund"], benutzer=request.user)
                messages.success(request, f"Auftrag {a.nummer} storniert.")
            return redirect("instandhaltung:auftrag_detail", a.pk)
        except IHFehler as exc:
            messages.error(request, str(exc))
            a.refresh_from_db()
    return render(request, "instandhaltung/auftrag_detail.html", {
        **_nav(request, "auftraege"), "a": a, "einplanen_form": einplanen_form, "entnahme_form": entnahme_form,
        "erledigen_form": erledigen_form, "grund_form": grund_form,
        "entnahmen": a.entnahmen.select_related("artikel", "lagerort", "lagerplatz", "charge", "benutzer"),
        "plan_teile": a.plan.teile.select_related("artikel") if a.plan_id else [],
        "protokoll": a.protokoll.select_related("benutzer").order_by("-zeitpunkt", "-pk")[:50]})


@recht_erforderlich(MODUL)
def nachweis(request, pk):
    a = get_object_or_404(Wartungsauftrag.objects.select_related("plan"), pk=pk)
    if a.status != Wartungsauftrag.Status.ERLEDIGT:
        raise Http404("Für diesen Auftrag gibt es noch keinen Wartungsnachweis.")
    text = f"{a.nachweis}\n\nSHA-256: {a.nachweis_pruefsumme}\nPrüfung: {'gültig' if a.nachweis_ok else 'UNGÜLTIG'}\n"
    antwort = HttpResponse(text.encode("utf-8"), content_type="text/plain; charset=utf-8")
    antwort["Content-Disposition"] = f'attachment; filename="wartungsnachweis-{a.nummer}.txt"'
    return antwort


@recht_erforderlich(MODUL)
def plaene(request):
    qs = Wartungsplan.objects.select_related(*OBJEKT, "zaehler", "verantwortlich")
    nur_aktiv = request.GET.get("alle") != "1"
    if nur_aktiv:
        qs = qs.filter(aktiv=True)
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    zeilen = [(p, services.faelligkeit(p)) for p in seite]
    return render(request, "instandhaltung/plaene.html", {**_nav(request, "plaene"), "page_obj": seite,
                                                          "zeilen": zeilen, "nur_aktiv": nur_aktiv})


@recht_erforderlich(MODUL, "aendern")
def plan_bearbeiten(request, pk=None):
    plan = get_object_or_404(Wartungsplan, pk=pk) if pk else None
    form = WartungsplanForm(request.POST or None, instance=plan, initial=_objekt_vorbelegung(request, plan))
    if request.method == "POST" and form.is_valid():
        neu = plan is None
        plan = form.save()
        services.protokollieren(IHProtokoll.Aktion.PLAN, ("angelegt" if neu else
                                                          f"geändert: {', '.join(form.changed_data) or '–'}"),
                                plan=plan, benutzer=request.user)
        messages.success(request, f"Wartungsplan {plan.code} gespeichert.")
        return redirect("instandhaltung:plan_detail", plan.pk)
    return render(request, "instandhaltung/formular.html", {
        **_nav(request, "plaene"), "form": form, "zurueck": "instandhaltung:plaene",
        "titel": f"Wartungsplan {plan.code} bearbeiten" if plan else "Wartungsplan anlegen"})


def _objekt_vorbelegung(request, obj):
    """Neuanlage aus der Werkzeugverwaltung: ``?werkzeug=<id>`` belegt das Wartungsobjekt vor."""
    if obj is None and request.GET.get("werkzeug", "").isdigit():
        return {"werkzeug": int(request.GET["werkzeug"])}
    return None


@recht_erforderlich(MODUL)
def plan_detail(request, pk):
    plan = get_object_or_404(Wartungsplan.objects.select_related(*OBJEKT, "zaehler", "verantwortlich"), pk=pk)
    teil_form = PlanTeilForm()
    if request.method == "POST":
        _pruefe(request, "aendern")
        aktion = request.POST.get("aktion")
        try:
            if aktion == "teil":
                teil_form = PlanTeilForm(request.POST)
                if teil_form.is_valid():
                    if plan.teile.filter(artikel=teil_form.cleaned_data["artikel"]).exists():
                        raise IHFehler("Dieses Ersatzteil ist bereits im Plan.")
                    t = teil_form.save(commit=False)
                    t.plan = plan
                    t.save()
                    services.protokollieren(IHProtokoll.Aktion.PLAN, f"Ersatzteil {t.artikel.artikelnummer} "
                                            f"({t.menge.normalize():f}) ergänzt", plan=plan, benutzer=request.user)
                    return redirect("instandhaltung:plan_detail", plan.pk)
            elif aktion == "teil_entfernen":
                t = get_object_or_404(plan.teile, pk=request.POST.get("teil"))
                t.delete()
                services.protokollieren(IHProtokoll.Aktion.PLAN, f"Ersatzteil {t.artikel.artikelnummer} entfernt",
                                        plan=plan, benutzer=request.user)
                return redirect("instandhaltung:plan_detail", plan.pk)
            elif aktion == "ausloesen":
                a = services.auftrag_aus_plan(plan, benutzer=request.user)
                messages.success(request, f"Wartungsauftrag {a.nummer} erzeugt.")
                return redirect("instandhaltung:auftrag_detail", a.pk)
            else:
                raise Http404("Unbekannte Aktion.")
        except IHFehler as exc:
            messages.error(request, str(exc))
    return render(request, "instandhaltung/plan_detail.html", {
        **_nav(request, "plaene"), "plan": plan, "f": services.faelligkeit(plan), "teil_form": teil_form,
        "teile": plan.teile.select_related("artikel__einheit"),
        "auftraege": plan.auftraege.select_related("zustaendig").order_by("-erstellt_am", "-pk")[:20]})


@recht_erforderlich(MODUL)
def zaehler(request):
    zform = ZaehlerstandForm()
    if request.method == "POST":
        _pruefe(request, "anlegen")
        zform = ZaehlerstandForm(request.POST)
        if zform.is_valid():
            d = zform.cleaned_data
            try:
                services.zaehler_ablesen(d["zaehler"], d["stand"], benutzer=request.user, bemerkung=d["bemerkung"])
                messages.success(request, f"Zählerstand {d['zaehler'].bezeichnung} erfasst.")
                return redirect("instandhaltung:zaehler")
            except IHFehler as exc:
                messages.error(request, str(exc))
    liste = Zaehler.objects.select_related(*OBJEKT)
    return render(request, "instandhaltung/zaehler.html", {
        **_nav(request, "zaehler"), "liste": liste, "zform": zform,
        "staende": Zaehlerstand.objects.select_related("zaehler", "benutzer")[:30]})


@recht_erforderlich(MODUL, "aendern")
def zaehler_bearbeiten(request, pk=None):
    obj = get_object_or_404(Zaehler, pk=pk) if pk else None
    form = ZaehlerForm(request.POST or None, instance=obj, initial=_objekt_vorbelegung(request, obj))
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        messages.success(request, f"Zähler {obj.bezeichnung} gespeichert.")
        return redirect("instandhaltung:zaehler")
    return render(request, "instandhaltung/formular.html", {
        **_nav(request, "zaehler"), "form": form, "zurueck": "instandhaltung:zaehler",
        "titel": f"Zähler {obj.bezeichnung} bearbeiten" if obj else "Zähler anlegen"})


@recht_erforderlich(MODUL)
def protokoll(request):
    qs = IHProtokoll.objects.select_related("benutzer", "auftrag", "plan", "stoermeldung")
    aktion = request.GET.get("aktion", "")
    if aktion in IHProtokoll.Aktion.values:
        qs = qs.filter(aktion=aktion)
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "instandhaltung/protokoll.html", {**_nav(request, "protokoll"), "page_obj": seite,
                                                             "aktion": aktion, "aktionen": IHProtokoll.Aktion.choices})
