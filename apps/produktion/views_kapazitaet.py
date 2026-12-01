"""Web-Oberfläche Kapazitäts- und Ressourcenplanung (Feature 8). Rechte über das Modul „produktion“:
lesen = Übersichten, ändern = Terminieren/Umplanen/Kalender pflegen."""
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.jobs.queue import einreihen
from apps.stammdaten.models import Arbeitsplatz

from . import kalender, planung
from .forms import TerminierenForm, UmplanenForm
from .models import Ausfallzeit, Betriebskalender, FAArbeitsgang, Fertigungsauftrag, ProduktionFehler

M = "produktion"


def _int(wert, standard, minimum=None, maximum=None):
    try:
        wert = int(wert)
    except (TypeError, ValueError):
        return standard
    if minimum is not None:
        wert = max(wert, minimum)
    if maximum is not None:
        wert = min(wert, maximum)
    return wert


def _datum(wert, standard):
    try:
        return date.fromisoformat(wert) if wert else standard
    except ValueError:
        return standard


def _zeitraum(request):
    """Raster und Zeitraum aus GET: Tag (Standard 14 Tage, max. 62) bzw. KW (Standard 8 Wochen, max. 26)."""
    raster = "kw" if request.GET.get("raster") == "kw" else "tag"
    heute = timezone.localdate()
    if raster == "kw":
        anzahl = _int(request.GET.get("anzahl"), 8, 1, 26)
        von = _datum(request.GET.get("von"), heute)
        von -= timedelta(days=von.weekday())
        bis = von + timedelta(weeks=anzahl) - timedelta(days=1)
        schritt = timedelta(weeks=anzahl)
    else:
        anzahl = _int(request.GET.get("anzahl"), 14, 1, 62)
        von = _datum(request.GET.get("von"), heute)
        bis = von + timedelta(days=anzahl - 1)
        schritt = timedelta(days=anzahl)
    return raster, anzahl, von, bis, schritt


def _arbeitsplaetze(request):
    qs = Arbeitsplatz.objects.filter(aktiv=True).select_related("schichtmodell").order_by("code")
    ap = _int(request.GET.get("arbeitsplatz"), None)
    if ap:
        qs = qs.filter(pk=ap)
    art = request.GET.get("art")
    if art in Arbeitsplatz.Art.values:
        qs = qs.filter(art=art)
    return qs, ap, art


# ---------------------------------------------------------------- Kapazitätsübersicht

@recht_erforderlich(M)
def uebersicht(request):
    raster, anzahl, von, bis, schritt = _zeitraum(request)
    aps, ap, art = _arbeitsplaetze(request)
    daten = planung.auslastung(von, bis, raster, aps)
    n = len(daten["spalten"])
    diagramm = {"labels": [s["label"] for s in daten["spalten"]],
                "kapazitaet": [float(sum(z["zellen"][i]["kap_h"] for z in daten["zeilen"])) for i in range(n)],
                "belastung": [float(sum(z["zellen"][i]["last_h"] for z in daten["zeilen"])) for i in range(n)]}
    offen = Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI)
    filter_basis = {"raster": raster, "anzahl": anzahl, "arbeitsplatz": ap or "", "art": art or ""}
    return render(request, "produktion/kapazitaet/uebersicht.html", {
        "navi": "uebersicht", "d": daten, "diagramm": diagramm, "raster": raster, "anzahl": anzahl,
        "von": von, "bis": bis, "zurueck": von - schritt, "vor": von + schritt, "heute": timezone.localdate(),
        "filter": filter_basis, "qs": urlencode(filter_basis), "arbeitsplatz_auswahl": Arbeitsplatz.objects.filter(aktiv=True).order_by("code"),
        "arten": Arbeitsplatz.Art.choices, "darf_aendern": hat_recht(request.user, M, "aendern"),
        "n_offen": offen.count(), "n_ungeplant": offen.filter(terminiert_am__isnull=True).count(),
        "job_ab": planung.job_ab(),
    })


@require_POST
@recht_erforderlich(M, "aendern")
def neuplanung(request):
    """Alle offenen Aufträge neu terminieren – ab ``ERP_KAPAZITAET_JOB_AB`` Aufträgen im Hintergrund."""
    richtung = request.POST.get("richtung", planung.VORWAERTS)
    if richtung not in planung.RICHTUNGEN:
        richtung = planung.VORWAERTS
    begrenzt = request.POST.get("begrenzt", "1") == "1"
    n = Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI).count()
    if n >= planung.job_ab() or request.POST.get("hintergrund"):
        job, neu = einreihen("produktion.neuplanung", {"richtung": richtung, "begrenzt": begrenzt},
                             titel=f"Kapazitäts-Neuplanung ({n} Aufträge)", benutzer=request.user,
                             eindeutig="produktion.neuplanung")
        messages.info(request, f"Die Neuplanung von {n} Aufträgen läuft im Hintergrund – Ergebnis unter "
                               "„Meine Aufträge“." if neu else "Eine Neuplanung läuft bereits.")
        return redirect("jobs:detail", job.pk)
    erg = planung.neuplanung(richtung=richtung, begrenzt=begrenzt, benutzer=request.user)
    text = f"{erg['geplant']} von {erg['auftraege']} Aufträgen terminiert"
    if erg["gefaehrdet"]:
        text += f", {erg['gefaehrdet']} mit gefährdetem Endtermin"
    messages.success(request, text + ".")
    for f in erg["fehler"][:5]:
        messages.error(request, f)
    return _zurueck(request, "produktion:kapazitaet")


def _sicheres_ziel(request, weiter):
    """Nur Rücksprungziele auf diesem Server zulassen (kein offener Redirect, keine javascript:-Links)."""
    if weiter and url_has_allowed_host_and_scheme(weiter, {request.get_host()}, request.is_secure()):
        return weiter
    return ""


def _zurueck(request, standard):
    return redirect(_sicheres_ziel(request, request.POST.get("weiter", "")) or standard)


# ---------------------------------------------------------------- Plantafel und Umplanung

@recht_erforderlich(M)
def plantafel(request):
    """Geplante Arbeitsgänge je Arbeitsplatz als Liste mit einfachen Gantt-Balken (paginiert, konstante Abfragen)."""
    heute = timezone.localdate()
    anzahl = _int(request.GET.get("anzahl"), 14, 1, 62)
    von = _datum(request.GET.get("von"), heute)
    bis = von + timedelta(days=anzahl - 1)
    tz = timezone.get_current_timezone()
    beginn = timezone.make_aware(datetime.combine(von, time.min), tz)
    ende = timezone.make_aware(datetime.combine(bis + timedelta(days=1), time.min), tz)
    qs = (FAArbeitsgang.objects.filter(auftrag__status__in=Fertigungsauftrag.OFFENE_STATI, plan_start__lt=ende,
                                       plan_ende__gte=beginn)
          .exclude(status=FAArbeitsgang.Status.ERLEDIGT)
          .select_related("auftrag", "auftrag__artikel", "arbeitsplatz")
          .order_by("arbeitsplatz__code", "plan_start", "pk"))
    ap = _int(request.GET.get("arbeitsplatz"), None)
    if ap:
        qs = qs.filter(arbeitsplatz_id=ap)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(auftrag__nummer__icontains=q)
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    spanne = (ende - beginn).total_seconds()
    for ag in seite:
        links = max((ag.plan_start - beginn).total_seconds(), 0)
        rechts = min((ag.plan_ende - beginn).total_seconds(), spanne)
        ag.balken_links = round(links / spanne * 100, 2)
        ag.balken_breite = max(round((rechts - links) / spanne * 100, 2), 0.6)
        ag.zu_spaet = bool(ag.auftrag.termin and timezone.localtime(ag.plan_ende).date() > ag.auftrag.termin)
    ungeplant = (Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI, terminiert_am__isnull=True)
                 .select_related("artikel").order_by("termin", "nummer"))
    filter_basis = {"anzahl": anzahl, "arbeitsplatz": ap or "", "q": q}
    return render(request, "produktion/kapazitaet/plantafel.html", {
        "navi": "plantafel", "page_obj": seite, "von": von, "bis": bis, "anzahl": anzahl,
        "zurueck": von - timedelta(days=anzahl), "vor": von + timedelta(days=anzahl), "heute": heute,
        "skala": planung.spalten(von, bis, "kw" if anzahl > 21 else "tag"), "filter": filter_basis,
        "qs": urlencode(filter_basis), "arbeitsplatz_auswahl": Arbeitsplatz.objects.filter(aktiv=True).order_by("code"),
        "ungeplant": ungeplant[:20], "n_ungeplant": ungeplant.count(), "darf_aendern": hat_recht(request.user, M, "aendern"),
    })


@recht_erforderlich(M, "aendern")
def umplanen(request, pk):
    ag = get_object_or_404(FAArbeitsgang.objects.select_related("auftrag", "auftrag__artikel", "arbeitsplatz"), pk=pk)
    initial = {"neu_start": timezone.localtime(ag.plan_start) if ag.plan_start else None,
               "arbeitsplatz": ag.arbeitsplatz_id, "fixieren": True}
    form = UmplanenForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            planung.umplanen(ag, d["neu_start"], d["arbeitsplatz"], d["grund"], request.user, d["fixieren"])
        except ProduktionFehler as exc:
            form.add_error(None, str(exc))
        else:
            ag.refresh_from_db()
            messages.success(request, f"Arbeitsgang {ag.code} umgeplant: Start "
                                      f"{timezone.localtime(ag.plan_start):%d.%m.%Y %H:%M}. Folgearbeitsgänge wurden "
                                      "nachgezogen.")
            return _zurueck(request, reverse("produktion:detail", args=[ag.auftrag_id]))
    return render(request, "produktion/kapazitaet/umplanen.html", {
        "ag": ag, "form": form, "protokoll": ag.umplanungen.select_related(
            "benutzer", "alt_arbeitsplatz", "neu_arbeitsplatz")[:50],
        "weiter": _sicheres_ziel(request, request.GET.get("weiter") or request.POST.get("weiter", "")),
    })


@require_POST
@recht_erforderlich(M, "aendern")
def auftrag_terminieren(request, pk):
    fa = get_object_or_404(Fertigungsauftrag, pk=pk)
    form = TerminierenForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Ungültige Terminierungsart.")
        return redirect("produktion:detail", pk)
    try:
        r = planung.terminieren(fa, form.cleaned_data["richtung"], form.cleaned_data["begrenzt"],
                                benutzer=request.user)
    except ProduktionFehler as exc:
        messages.error(request, str(exc))
    else:
        if r["plan_ende"]:
            messages.success(request, f"{fa.nummer} terminiert ({r['auftrag'].terminierung}): "
                                      f"{timezone.localtime(r['plan_start']):%d.%m.%Y %H:%M} – "
                                      f"{timezone.localtime(r['plan_ende']):%d.%m.%Y %H:%M}.")
        else:
            messages.success(request, f"{fa.nummer}: keine offene Arbeit mehr zu planen.")
        if r["hinweis"]:
            messages.warning(request, r["hinweis"])
    return redirect("produktion:detail", pk)


# ---------------------------------------------------------------- Betriebskalender

@recht_erforderlich(M)
def betriebskalender(request):
    heute = timezone.localdate()
    jahr = _int(request.GET.get("jahr"), heute.year, 2000, 2100)
    eintraege = Betriebskalender.objects.filter(datum__year=jahr)
    ausfall = Ausfallzeit.objects.filter(von__year__lte=jahr, bis__year__gte=jahr).select_related("arbeitsplatz")
    return render(request, "produktion/kapazitaet/kalender.html", {
        "jahr": jahr, "eintraege": eintraege, "ausfallzeiten": ausfall[:200], "laender": kalender.LAENDER.items(),
        "land": getattr(settings, "ERP_FEIERTAGE_LAND", "BY"), "darf_aendern": hat_recht(request.user, M, "aendern"),
        "darf_anlegen": hat_recht(request.user, M, "anlegen"),
    })


@require_POST
@recht_erforderlich(M, "anlegen")
def feiertage_uebernehmen(request):
    jahr = _int(request.POST.get("jahr"), timezone.localdate().year, 2000, 2100)
    land = request.POST.get("land") or None
    try:
        n = kalender.feiertage_uebernehmen(jahr, land)
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{n} Feiertag(e) für {jahr} übernommen." if n else
                         f"Alle Feiertage für {jahr} sind bereits im Betriebskalender.")
    return redirect(f"{reverse('produktion:betriebskalender')}?jahr={jahr}")
