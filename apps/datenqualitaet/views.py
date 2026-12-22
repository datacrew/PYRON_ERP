"""Oberfläche des Datenqualitäts-Cockpits (P6 D4): Übersicht mit Kennzahlen und Filtern, Befund mit Ursache, Verweis,
Zuständigkeit, Status und Protokoll, Prüfregeln, Prüfläufe und Protokoll. Rechte über das Modul „datenqualitaet“
(siehe ``apps.py``); Befunde sind zusätzlich nur mit Leserecht im Quellmodul sichtbar (``services.befunde_fuer``)."""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.performance import SEITENGROESSE
from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .models import STATUS_AKTIV, Befund, Bereich, DQFehler, Lauf, Protokoll, Status, Stufe
from .regeln import REGELN, regeln_fuer

MODUL = services.MODUL
STATUS_FILTER = {"aktiv": "Offen und in Bearbeitung", **{s.value: s.label for s in Status}, "alle": "Alle"}


def _rechte(user):
    return {"darf_aendern": hat_recht(user, MODUL, "aendern"), "darf_freigeben": hat_recht(user, MODUL, "freigeben")}


def _befund_oder_404(request, pk):
    b = get_object_or_404(Befund.objects.select_related("zustaendig"), pk=pk)
    if not services.befund_sichtbar(request.user, b):
        raise Http404("Befund nicht gefunden.")
    return b


# ------------------------------------------------------------------ Übersicht

@recht_erforderlich(MODUL)
def index(request):
    user = request.user
    basis = services.befunde_fuer(user)
    status = request.GET.get("status", "aktiv")
    status = status if status in STATUS_FILTER else "aktiv"
    bereich = request.GET.get("bereich", "")
    bereich = bereich if bereich in Bereich.values else ""
    stufe = request.GET.get("stufe", "")
    stufe = stufe if stufe in Stufe.values else ""
    regel = request.GET.get("regel", "")
    regel = regel if regel in REGELN else ""
    zustaendig = request.GET.get("zustaendig", "")
    suche = request.GET.get("q", "").strip()

    qs = basis.select_related("zustaendig")
    if status == "aktiv":
        qs = qs.filter(status__in=STATUS_AKTIV)
    elif status != "alle":
        qs = qs.filter(status=status)
    if bereich:
        qs = qs.filter(bereich=bereich)
    if stufe:
        qs = qs.filter(stufe=stufe)
    if regel:
        qs = qs.filter(regel=regel)
    if zustaendig == "mir":
        qs = qs.filter(zustaendig=user)
    elif zustaendig == "keiner":
        qs = qs.filter(zustaendig__isnull=True)
    elif zustaendig.isdigit():
        qs = qs.filter(zustaendig_id=int(zustaendig))
    if suche:
        qs = qs.filter(Q(titel__icontains=suche) | Q(objekt_text__icontains=suche) | Q(ursache__icontains=suche))
    rang = Case(When(stufe=Stufe.KRITISCH, then=Value(0)), When(stufe=Stufe.WARNUNG, then=Value(1)),
                default=Value(2), output_field=IntegerField())
    if status == "behoben":
        qs = qs.order_by("-behoben_am", "-pk")
    else:
        qs = qs.annotate(rang=rang).order_by("rang", "bereich", "titel", "objekt_text", "pk")

    k = services.kennzahlen(basis)
    je_bereich = dict(basis.filter(status__in=STATUS_AKTIV).values_list("bereich").annotate(n=Count("pk")))
    bereiche = [(b.value, b.label, je_bereich.get(b.value, 0)) for b in Bereich
                if b != Bereich.INTEGRITAET or services.darf_integritaet(user)]
    zustaendige = (get_user_model().objects.filter(dq_befunde__in=basis.filter(status__in=STATUS_AKTIV)).distinct()
                   .order_by("last_name", "first_name", "username"))
    regeln = [r for r in regeln_fuer() if services.regel_sichtbar(user, r)]
    seite = Paginator(qs, SEITENGROESSE).get_page(request.GET.get("page"))
    return render(request, "datenqualitaet/index.html", {
        "page_obj": seite, "k": k, "bereiche": bereiche, "status": status, "status_auswahl": STATUS_FILTER,
        "bereich": bereich, "stufe": stufe, "stufen": Stufe.choices, "regel": regel, "regeln": regeln,
        "zustaendig": zustaendig, "zustaendige": zustaendige, "suche": suche,
        "letzter_lauf": Lauf.objects.select_related("benutzer").first(), **_rechte(user)})


# ------------------------------------------------------------------ Befund

@recht_erforderlich(MODUL)
def befund(request, pk):
    b = _befund_oder_404(request, pk)
    rechte = _rechte(request.user)
    return render(request, "datenqualitaet/befund.html", {
        "b": b, "regel": REGELN.get(b.regel), "protokoll": b.protokoll.select_related("benutzer")[:100],
        "status_auswahl": [(s.value, s.label) for s in Status if s != Status.BEHOBEN
                           and (s != Status.AKZEPTIERT or rechte["darf_freigeben"])],
        "zustaendige": services.moegliche_zustaendige(b) if rechte["darf_aendern"] else [],
        "verweis_ok": b.url.startswith("/") and not b.url.startswith("//"), **rechte})


@require_POST
@recht_erforderlich(MODUL, "aendern")
def befund_aktion(request, pk):
    b = _befund_oder_404(request, pk)
    aktion = request.POST.get("aktion", "")
    user = request.user
    try:
        if aktion == "uebernehmen":
            services.uebernehmen(b, user)
            messages.success(request, "Befund übernommen und in Bearbeitung.")
        elif aktion == "status":
            status = request.POST.get("status", "")
            if status == Status.AKZEPTIERT and not hat_recht(user, MODUL, "freigeben"):
                raise PermissionDenied("Bewusste Ausnahmen akzeptieren erfordert das Recht „freigeben“.")
            services.status_setzen(b, status, user, request.POST.get("text", ""))
            messages.success(request, "Status gespeichert.")
        elif aktion == "zuweisen":
            wert = request.POST.get("zustaendig", "")
            ziel = get_object_or_404(get_user_model(), pk=int(wert), is_active=True) if wert.isdigit() else None
            services.zuweisen(b, ziel, user)
            messages.success(request, "Zuständigkeit gespeichert.")
        elif aktion == "notiz":
            services.notiz_setzen(b, request.POST.get("notiz", ""), user)
            messages.success(request, "Notiz gespeichert.")
        elif aktion == "erneut":
            lauf = services.pruefen(benutzer=user, codes=[b.regel])
            b.refresh_from_db()
            (messages.warning if lauf.fehler else messages.success)(
                request, ("Behoben – die Prüfregel meldet den Befund nicht mehr." if b.status == Status.BEHOBEN
                          else "Die Prüfregel meldet den Befund weiterhin.") + " " + services.lauf_meldung(lauf))
        else:
            messages.error(request, "Unbekannte Aktion.")
    except DQFehler as exc:
        messages.error(request, str(exc))
    return redirect("datenqualitaet:befund", b.pk)


# ------------------------------------------------------------------ Prüfung starten

@require_POST
@recht_erforderlich(MODUL, "aendern")
def pruefen(request):
    """Startet die Prüfung: über die Job-Queue, wenn ein Worker läuft, sonst sofort im Request."""
    from apps.jobs.queue import einreihen, worker_status

    if worker_status()["ok"]:
        job, neu = einreihen("datenqualitaet.pruefung", titel="Datenqualität prüfen", benutzer=request.user,
                             eindeutig="datenqualitaet.pruefung")
        messages.success(request, "Prüfung eingereiht." if neu else "Eine Prüfung ist bereits eingereiht bzw. läuft.")
        return redirect("jobs:detail", job.pk)
    lauf = services.pruefen(benutzer=request.user)
    (messages.warning if lauf.fehler else messages.success)(request, services.lauf_meldung(lauf))
    return redirect("datenqualitaet:index")


# ------------------------------------------------------------------ Regeln, Läufe, Protokoll

@recht_erforderlich(MODUL)
def regeln(request):
    user = request.user
    sichtbar = [r for r in regeln_fuer() if services.regel_sichtbar(user, r)]
    offen = dict(services.befunde_fuer(user).filter(status__in=STATUS_AKTIV).values_list("regel")
                 .annotate(n=Count("pk")))
    zeilen = [(r, offen.get(r.code, 0)) for r in sichtbar]
    return render(request, "datenqualitaet/regeln.html", {
        "zeilen": zeilen, "ausgeblendet": len(REGELN) - len(sichtbar), **_rechte(user)})


@recht_erforderlich(MODUL)
def laeufe(request):
    seite = Paginator(Lauf.objects.select_related("benutzer"), SEITENGROESSE).get_page(request.GET.get("page"))
    return render(request, "datenqualitaet/laeufe.html", {"page_obj": seite, **_rechte(request.user)})


@recht_erforderlich(MODUL)
def protokoll(request):
    qs = (Protokoll.objects.filter(befund__in=services.befunde_fuer(request.user))
          .select_related("benutzer", "befund"))
    aktion = request.GET.get("aktion", "")
    if aktion in Protokoll.Aktion.values:
        qs = qs.filter(aktion=aktion)
    seite = Paginator(qs, SEITENGROESSE).get_page(request.GET.get("page"))
    return render(request, "datenqualitaet/protokoll.html", {
        "page_obj": seite, "aktion": aktion, "aktionen": Protokoll.Aktion.choices, **_rechte(request.user)})
