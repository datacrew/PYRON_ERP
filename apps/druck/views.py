"""Oberfläche Druck: Übersicht, Drucker, Druckregeln, Druckaufträge (Wiederholen/Abbrechen), Protokoll und der
Druckdialog, der von den PDF-Ansichten (Lieferschein, Rechnung, Mahnung) aufgerufen wird."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import DruckerForm, DruckForm, DruckregelForm
from .models import Belegart, Drucker, Druckauftrag, DruckFehler, DruckProtokoll, Druckregel

M = "druck"
ST = Druckauftrag.Status


def _rechte(user):
    return {a: hat_recht(user, M, a) for a in ("lesen", "anlegen", "aendern", "loeschen")}


def _ctx(request, aktiv, **extra):
    return {"aktiv": aktiv, "r": _rechte(request.user), **extra}


# ---------------------------------------------------------------- Übersicht

@recht_erforderlich(M)
def index(request):
    a = services.adapter()
    zahlen = Druckauftrag.objects.aggregate(
        wartend=Count("pk", filter=Q(status=ST.WARTEND)), gesendet=Count("pk", filter=Q(status=ST.GESENDET)),
        fehler=Count("pk", filter=Q(status=ST.FEHLER)))
    probleme = (Druckauftrag.objects.filter(status__in=[ST.FEHLER, ST.WARTEND]).select_related("drucker", "erstellt_von")
                .order_by("-erstellt_am")[:10])
    drucker = Drucker.objects.filter(aktiv=True).order_by("name")[:20]
    return render(request, "druck/index.html", _ctx(
        request, "index", adapter=a, server=services.A.cups_server(), zahlen=zahlen, probleme=probleme,
        drucker=drucker, ohne_regel=_ohne_regel() if a.verfuegbar else []))


def _ohne_regel():
    vorhanden = set(Druckregel.objects.filter(benutzer=None).values_list("belegart", flat=True))
    return [b.label for b in Belegart if b not in vorhanden]


# ---------------------------------------------------------------- Drucker

@recht_erforderlich(M)
def drucker_liste(request):
    qs = Drucker.objects.annotate(anzahl_regeln=Count("regeln", distinct=True)).order_by("name")
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "druck/drucker.html", _ctx(request, "drucker", page_obj=page,
                                                     adapter=services.adapter()))


def _drucker_form(request, drucker, neu):
    form = DruckerForm(request.POST or None, instance=drucker)
    if request.method == "POST" and form.is_valid():
        drucker = services.drucker_speichern(form.save(commit=False), request.user, neu=neu)
        messages.success(request, f"Drucker „{drucker}“ gespeichert.")
        return redirect("druck:drucker")
    return render(request, "druck/formular.html", _ctx(
        request, "drucker", form=form, titel="Neuer Drucker" if neu else str(drucker), zurueck="druck:drucker",
        hinweis="Die Warteschlange muss im CUPS-Server eingerichtet sein (Treiber, Anschluss). Raw-Drucker "
                "(ZPL/EPL) erhalten die Daten unverändert und drucken keine PDFs."))


@recht_erforderlich(M, "aendern")
def drucker_neu(request):
    return _drucker_form(request, Drucker(), True)


@recht_erforderlich(M, "aendern")
def drucker_bearbeiten(request, pk):
    return _drucker_form(request, get_object_or_404(Drucker, pk=pk), False)


@require_POST
@recht_erforderlich(M, "aendern")
def drucker_pruefen(request, pk):
    d = services.drucker_pruefen(get_object_or_404(Drucker, pk=pk))
    (messages.success if d.status in (Drucker.Status.BEREIT, Drucker.Status.BESCHAEFTIGT) else messages.warning)(
        request, f"{d}: {d.get_status_display()}" + (f" – {d.status_text}" if d.status_text else ""))
    return redirect("druck:drucker")


@require_POST
@recht_erforderlich(M, "aendern")
def drucker_testseite(request, pk):
    d = get_object_or_404(Drucker, pk=pk)
    try:
        auftrag = services.testseite(d, request.user)
    except DruckFehler as exc:
        messages.error(request, str(exc))
        return redirect("druck:drucker")
    _meldung(request, auftrag)
    return redirect("druck:auftrag", auftrag.pk)


@require_POST
@recht_erforderlich(M, "aendern")
def drucker_importieren(request):
    try:
        n = services.drucker_importieren(request.user)
    except DruckFehler as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{n} Warteschlange(n) aus CUPS übernommen (inaktiv – bitte prüfen und "
                                  f"aktivieren)." if n else "Keine neuen Warteschlangen im CUPS-Server gefunden.")
    return redirect("druck:drucker")


@require_POST
@recht_erforderlich(M, "loeschen")
def drucker_loeschen(request, pk):
    d = get_object_or_404(Drucker, pk=pk)
    if d.auftraege.exists():
        messages.error(request, f"„{d}“ hat Druckaufträge und kann nicht gelöscht werden – bitte deaktivieren.")
        return redirect("druck:drucker")
    name = d.name
    d.delete()
    services.protokollieren(DruckProtokoll.Aktion.DRUCKER, name, "gelöscht", request.user)
    messages.success(request, f"Drucker „{name}“ gelöscht.")
    return redirect("druck:drucker")


# ---------------------------------------------------------------- Druckregeln

@recht_erforderlich(M)
def regeln(request):
    qs = Druckregel.objects.select_related("drucker", "benutzer").order_by("belegart", "benutzer__username")
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "druck/regeln.html", _ctx(request, "regeln", page_obj=page))


def _regel_form(request, regel, neu):
    form = DruckregelForm(request.POST or None, instance=regel)
    if request.method == "POST" and form.is_valid():
        regel = form.save()
        services.protokollieren(DruckProtokoll.Aktion.REGEL, str(regel), "angelegt" if neu else "geändert",
                                request.user, drucker=regel.drucker)
        messages.success(request, "Druckregel gespeichert.")
        return redirect("druck:regeln")
    return render(request, "druck/formular.html", _ctx(
        request, "regeln", form=form, titel="Neue Druckregel" if neu else str(regel), zurueck="druck:regeln",
        hinweis="Ohne Benutzer gilt die Regel für alle (Standarddrucker der Belegart). Eine Regel mit Benutzer "
                "überschreibt den Standard für diesen Benutzer. Fehlt eine Regel, gilt die Regel „Sonstige“."))


@recht_erforderlich(M, "aendern")
def regel_neu(request):
    return _regel_form(request, Druckregel(), True)


@recht_erforderlich(M, "aendern")
def regel_bearbeiten(request, pk):
    return _regel_form(request, get_object_or_404(Druckregel, pk=pk), False)


@require_POST
@recht_erforderlich(M, "loeschen")
def regel_loeschen(request, pk):
    regel = get_object_or_404(Druckregel.objects.select_related("drucker", "benutzer"), pk=pk)
    text = str(regel)
    regel.delete()
    services.protokollieren(DruckProtokoll.Aktion.REGEL, text, "gelöscht", request.user)
    messages.success(request, "Druckregel gelöscht.")
    return redirect("druck:regeln")


# ---------------------------------------------------------------- Druckaufträge

def _meldung(request, auftrag):
    if auftrag.status == ST.FEHLER:
        messages.error(request, f"Druck fehlgeschlagen: {auftrag.fehler}")
    elif auftrag.status == ST.WARTEND:
        messages.info(request, f"Druckauftrag #{auftrag.pk} für „{auftrag.drucker}“ eingereiht.")
    else:
        messages.success(request, f"Druckauftrag #{auftrag.pk} an „{auftrag.drucker}“ gesendet "
                                  f"({auftrag.kopien} Kopie(n)).")


@recht_erforderlich(M)
def auftraege(request):
    f = {k: request.GET.get(k, "").strip() for k in ("status", "belegart", "drucker", "q", "meine")}
    qs = Druckauftrag.objects.select_related("drucker", "erstellt_von")
    if f["status"] in ST.values:
        qs = qs.filter(status=f["status"])
    if f["belegart"] in Belegart.values:
        qs = qs.filter(belegart=f["belegart"])
    if f["drucker"].isdigit():
        qs = qs.filter(drucker_id=int(f["drucker"]))
    if f["meine"]:
        qs = qs.filter(erstellt_von=request.user)
    if f["q"]:
        qs = qs.filter(Q(titel__icontains=f["q"]) | Q(cups_auftrag__icontains=f["q"]))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "druck/auftraege.html", _ctx(
        request, "auftraege", page_obj=page, f=f, status_liste=ST.choices, belegarten=Belegart.choices,
        drucker_liste=Drucker.objects.order_by("name").values_list("pk", "name")))


@recht_erforderlich(M)
def auftrag(request, pk):
    a = get_object_or_404(Druckauftrag.objects.select_related("drucker", "erstellt_von", "job"), pk=pk)
    if a.status == ST.GESENDET:
        a = services.status_abgleichen(a)
    protokoll = a.protokoll.select_related("benutzer").order_by("zeitpunkt", "pk")
    return render(request, "druck/auftrag.html", _ctx(request, "auftraege", a=a, protokoll=protokoll,
                                                     darf_steuern=services.darf_steuern(request.user, a)))


@require_POST
@recht_erforderlich(M, "anlegen")
def auftrag_aktion(request, pk, aktion):
    a = get_object_or_404(Druckauftrag.objects.select_related("drucker", "job"), pk=pk)
    if not services.darf_steuern(request.user, a):
        raise PermissionDenied("Aufträge anderer Benutzer darf nur die Druckerverwaltung steuern.")
    try:
        if aktion == "wiederholen":
            a = services.wiederholen(a, request.user)
            _meldung(request, a)
        elif aktion == "abbrechen":
            services.abbrechen(a, request.user)
            messages.success(request, f"Druckauftrag #{a.pk} abgebrochen.")
        else:
            raise Http404
    except DruckFehler as exc:
        messages.error(request, str(exc))
    return redirect("druck:auftrag", a.pk)


@recht_erforderlich(M)
def auftrag_datei(request, pk):
    a = get_object_or_404(Druckauftrag, pk=pk)
    try:
        datei = a.datei.open("rb")
    except (OSError, ValueError) as exc:
        raise Http404("Druckdatei nicht vorhanden.") from exc
    return FileResponse(datei, as_attachment=a.raw, filename=a.dateiname, content_type=a.inhaltstyp)


# ---------------------------------------------------------------- Protokoll

@recht_erforderlich(M)
def protokoll(request):
    f = {k: request.GET.get(k, "").strip() for k in ("aktion", "q")}
    qs = DruckProtokoll.objects.select_related("benutzer")
    if f["aktion"] in DruckProtokoll.Aktion.values:
        qs = qs.filter(aktion=f["aktion"])
    if f["q"]:
        qs = qs.filter(Q(objekt__icontains=f["q"]) | Q(text__icontains=f["q"]))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "druck/protokoll.html", _ctx(request, "protokoll", page_obj=page, f=f,
                                                       aktionen=DruckProtokoll.Aktion.choices))


# ---------------------------------------------------------------- Druckdialog

@recht_erforderlich(M, "anlegen")
def drucken(request, quelle, pk):
    try:
        q, obj = services.quelle_holen(quelle, pk, request.user)
    except DruckFehler as exc:
        if "Berechtigung" in str(exc):
            raise PermissionDenied(str(exc)) from exc
        raise Http404(str(exc)) from exc
    zurueck = q.zurueck(obj)
    if not services.adapter().verfuegbar:
        messages.warning(request, "Kein Druckserver eingerichtet – bitte das PDF herunterladen und lokal drucken.")
        return redirect(zurueck)
    belegart = q.belegart(obj)
    regel = services.regel_fuer(belegart, request.user)
    form = DruckForm(request.POST or None, regel=regel)
    if request.method == "POST" and form.is_valid():
        try:
            a = services.quelle_drucken(quelle, pk, request.user, drucker=form.cleaned_data["drucker"],
                                        kopien=form.cleaned_data["kopien"],
                                        schacht=form.cleaned_data["schacht"] or None)
        except DruckFehler as exc:
            messages.error(request, str(exc))
        else:
            _meldung(request, a)
            return redirect(zurueck)
    return render(request, "druck/drucken.html", _ctx(
        request, "auftraege", form=form, titel=q.titel(obj), belegart=Belegart(belegart).label, regel=regel,
        zurueck=zurueck))
