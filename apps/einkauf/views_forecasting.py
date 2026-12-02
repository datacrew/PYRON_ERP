"""Oberfläche Forecasting & Bestellvorschläge (Feature 12): Disposition, Vorschlagsdetail, Prognosen je Artikel."""
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.jobs.queue import einreihen
from apps.stammdaten.models import Artikel, Geschaeftspartner

from . import disposition, prognose
from .forms import PrognoseeinstellungForm, VerwerfenForm, VorschlagAendernForm
from .models import Bestellvorschlag, EinkaufFehler, Prognose, Prognoseeinstellung, Prognoselauf

M = "einkauf"
V = Bestellvorschlag.Status
STATUS_FILTER = {"offen": list(Bestellvorschlag.BEARBEITBAR), "uebernommen": [V.UEBERNOMMEN],
                 "verworfen": [V.VERWORFEN], "alle": None}


def _int(wert):
    try:
        return int(wert)
    except (TypeError, ValueError):
        return None


def vorschlaege_filtern(params):
    """Gemeinsamer Filter für Oberfläche und REST-API: status, lieferant, kritisch, q."""
    qs = Bestellvorschlag.objects.select_related("artikel", "artikel__einheit", "lieferant")
    status = params.get("status") or "offen"
    if status in STATUS_FILTER:
        if STATUS_FILTER[status]:
            qs = qs.filter(status__in=STATUS_FILTER[status])
    elif status in V.values:
        qs = qs.filter(status=status)
    lieferant = params.get("lieferant")
    if lieferant == "ohne":
        qs = qs.filter(lieferant__isnull=True)
    elif _int(lieferant):
        qs = qs.filter(lieferant_id=_int(lieferant))
    if params.get("kritisch") in ("1", "true", "ja"):
        qs = qs.filter(kritisch=True)
    q = (params.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(artikel__artikelnummer__icontains=q) | Q(artikel__bezeichnung__icontains=q))
    return qs


@recht_erforderlich(M)
def disposition_liste(request):
    if request.method == "POST":
        return _aktion(request)
    qs = vorschlaege_filtern(request.GET)
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    zahlen = Bestellvorschlag.objects.filter(status__in=Bestellvorschlag.BEARBEITBAR).aggregate(
        offen=Count("pk"), kritisch=Count("pk", filter=Q(kritisch=True)),
        ohne_lieferant=Count("pk", filter=Q(lieferant__isnull=True)))
    lieferanten = Geschaeftspartner.objects.filter(
        pk__in=Bestellvorschlag.objects.filter(status__in=Bestellvorschlag.BEARBEITBAR, lieferant__isnull=False)
        .values("lieferant")).order_by("name").only("pk", "name")
    return render(request, "einkauf/forecasting/disposition.html", {
        "page_obj": seite, "zahlen": zahlen, "lieferanten": lieferanten,
        "letzter_lauf": Prognoselauf.objects.select_related("gestartet_von").first(),
        "filter": {"status": request.GET.get("status") or "offen", "lieferant": request.GET.get("lieferant", ""),
                   "kritisch": request.GET.get("kritisch", ""), "q": request.GET.get("q", "")},
        "darf_anlegen": hat_recht(request.user, M, "anlegen"), "darf_aendern": hat_recht(request.user, M, "aendern"),
        "verwerfen_form": VerwerfenForm(), "job_ab": settings.ERP_FORECAST_JOB_AB,
        "navi": "disposition",
    })


def _aktion(request):
    ids = [i for i in (_int(x) for x in request.POST.getlist("vorschlag")) if i]
    vorschlaege = list(Bestellvorschlag.objects.filter(pk__in=ids).select_related("artikel", "lieferant"))
    zurueck = redirect(request.get_full_path())
    if not vorschlaege:
        messages.info(request, "Bitte mindestens einen Vorschlag auswählen.")
        return zurueck
    try:
        if "uebernehmen" in request.POST:
            bestellungen, ohne = disposition.uebernehmen(vorschlaege, request.user)
            for b in bestellungen:
                messages.success(request, f"Bestellentwurf #{b.pk} für {b.lieferant} mit "
                                          f"{b.positionen.count()} Position(en) angelegt.")
            if ohne:
                messages.warning(request, "Ohne Lieferant übersprungen: "
                                 + ", ".join(v.artikel.artikelnummer for v in ohne))
            return redirect("einkauf:detail", bestellungen[0].pk) if len(bestellungen) == 1 else \
                redirect(f"{_url('einkauf:liste')}?status=ENTWURF")
        if "verwerfen" in request.POST:
            form = VerwerfenForm(request.POST)
            if not form.is_valid():
                messages.error(request, "Bitte einen Grund für das Verwerfen angeben.")
                return zurueck
            n = disposition.verwerfen(vorschlaege, request.user, form.cleaned_data["grund"])
            messages.success(request, f"{n} Vorschlag/Vorschläge verworfen.")
            return zurueck
    except PermissionDenied as exc:
        messages.error(request, f"Dafür fehlt Ihnen die Berechtigung ({exc}).")
    except EinkaufFehler as exc:
        messages.error(request, str(exc))
    return zurueck


def _url(name):
    from django.urls import reverse

    return reverse(name)


@recht_erforderlich(M, "anlegen")
@require_POST
def lauf_starten(request):
    n = disposition.anzahl_artikel()
    if n >= settings.ERP_FORECAST_JOB_AB or request.POST.get("hintergrund"):
        job, neu = einreihen("einkauf.prognoselauf", {}, titel=f"Prognoselauf ({n} Artikel)", benutzer=request.user,
                             eindeutig="einkauf.prognoselauf")
        messages.info(request, f"Der Prognoselauf für {n} Artikel läuft im Hintergrund – Ergebnis unter "
                               "„Meine Aufträge“." if neu else "Ein Prognoselauf läuft bereits.")
        return redirect("jobs:detail", job.pk)
    lauf = disposition.lauf(benutzer=request.user)
    messages.success(request, lauf.meldung)
    return redirect("einkauf:disposition")


@recht_erforderlich(M)
def vorschlag_detail(request, pk):
    v = get_object_or_404(Bestellvorschlag.objects.select_related(
        "artikel", "artikel__einheit", "lieferant", "lauf", "bearbeitet_von", "bestellposition__bestellung"), pk=pk)
    darf_aendern = hat_recht(request.user, M, "aendern") and v.ist_bearbeitbar
    form = None
    if darf_aendern:
        form = VorschlagAendernForm(request.POST or None, initial={"menge": v.menge, "lieferant": v.lieferant_id,
                                                                    "einzelpreis": v.einzelpreis})
        if request.method == "POST" and form.is_valid():
            d = form.cleaned_data
            try:
                disposition.aendern(v, request.user, menge=d["menge"], lieferant=d["lieferant"],
                                    einzelpreis=d["einzelpreis"], text=d["text"])
                messages.success(request, "Vorschlag geändert.")
                return redirect("einkauf:disposition_vorschlag", v.pk)
            except EinkaufFehler as exc:
                form.add_error(None, str(exc))
    elif request.method == "POST":
        raise PermissionDenied("Kein Recht „aendern“ im Modul „einkauf“ oder Vorschlag nicht mehr bearbeitbar.")
    return render(request, "einkauf/forecasting/vorschlag.html", {
        "v": v, "form": form, "protokoll": v.protokoll.select_related("benutzer"),
        "details": v.details, "prognose": Prognose.objects.filter(artikel=v.artikel).first(),
        "darf_anlegen": hat_recht(request.user, M, "anlegen") and v.ist_bearbeitbar,
        "darf_aendern": darf_aendern, "verwerfen_form": VerwerfenForm(), "navi": "disposition",
    })


@recht_erforderlich(M)
def prognose_liste(request):
    qs = Prognose.objects.select_related("artikel", "artikel__einheit").order_by("artikel__artikelnummer")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(artikel__artikelnummer__icontains=q) | Q(artikel__bezeichnung__icontains=q))
    methode = request.GET.get("methode", "")
    if methode in Prognoseeinstellung.Methode.values:
        qs = qs.filter(methode=methode)
    if request.GET.get("sortierung") == "mape":
        qs = qs.order_by("-mape", "artikel__artikelnummer")
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "einkauf/forecasting/prognosen.html", {
        "page_obj": seite, "filter": {"q": q, "methode": methode, "sortierung": request.GET.get("sortierung", "")},
        "methoden": [c for c in Prognoseeinstellung.Methode.choices if c[0] != "AUTO"],
        "letzter_lauf": Prognoselauf.objects.first(), "navi": "prognosen",
    })


@recht_erforderlich(M)
def prognose_artikel(request, artikel_pk):
    artikel = get_object_or_404(Artikel.objects.select_related("einheit"), pk=artikel_pk)
    einstellung = Prognoseeinstellung.objects.filter(artikel=artikel).first() or Prognoseeinstellung(artikel=artikel)
    darf_aendern = hat_recht(request.user, M, "aendern")
    form = PrognoseeinstellungForm(request.POST or None, instance=einstellung) if darf_aendern else None
    if request.method == "POST":
        if not darf_aendern:
            raise PermissionDenied("Kein Recht „aendern“ im Modul „einkauf“.")
        if form.is_valid():
            e = form.save(commit=False)
            e.artikel, e.geaendert_von = artikel, request.user
            e.save()
            messages.success(request, "Prognoseverfahren gespeichert – wirkt ab dem nächsten Prognoselauf "
                                      "(Vorschau unten bereits aktualisiert).")
            return redirect("einkauf:prognose_artikel", artikel.pk)
    # Vorschau live aus der Historie (eine Abfrage), damit die Wirkung der Einstellung sofort sichtbar ist
    vorschau = prognose.fuer_artikel([artikel.pk])[artikel.pk]
    hoechst = max([z["menge"] for z in vorschau["historie"] + vorschau["werte"]] or [0]) or 1
    balken = [{**z, "art": "ist", "hoehe": round(z["menge"] / hoechst * 100)} for z in vorschau["historie"]]
    balken += [{**z, "art": "prognose", "hoehe": round(z["menge"] / hoechst * 100)} for z in vorschau["werte"]]
    return render(request, "einkauf/forecasting/artikel.html", {
        "artikel": artikel, "form": form, "einstellung": einstellung, "vorschau": vorschau, "balken": balken,
        "gespeichert": Prognose.objects.filter(artikel=artikel).first(),
        "methoden": dict(Prognoseeinstellung.Methode.choices),
        "vorschlaege": Bestellvorschlag.objects.filter(artikel=artikel).select_related("lieferant")[:10],
        "navi": "prognosen",
    })
