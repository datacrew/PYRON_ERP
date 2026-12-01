"""Web-Oberfläche Kapazitäts- und Ressourcenplanung (Feature 8). Rechte über das Modul „produktion“:
lesen = Übersichten, ändern = Terminieren/Umplanen/Kalender pflegen."""
from datetime import date, timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.jobs.queue import einreihen
from apps.stammdaten.models import Arbeitsplatz

from . import kalender, planung
from .models import Ausfallzeit, Betriebskalender, Fertigungsauftrag, ProduktionFehler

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


def _zurueck(request, standard):
    weiter = request.POST.get("weiter", "")
    if weiter and url_has_allowed_host_and_scheme(weiter, {request.get_host()}, request.is_secure()):
        return redirect(weiter)
    return redirect(standard)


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
