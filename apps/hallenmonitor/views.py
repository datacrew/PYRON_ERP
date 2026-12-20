"""Oberfläche Produktions-Dashboards (P6 A2): Übersicht, Hallenmonitor (Vollbild), Konfiguration mit Vorschau,
Freigabe und Versionen. Rechte über das Modul „hallenmonitor“ (siehe ``apps.py``)."""
from django.contrib import messages
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import konfiguration, services, widgets
from .forms import MonitorNeuForm, MonitorStammForm
from .models import HallenmonitorFehler, Monitor, Produktionslinie

MODUL = "hallenmonitor"


def _monitor(code):
    return get_object_or_404(Monitor.objects.select_related("linie", "freigegeben_von"), code=code)


@recht_erforderlich(MODUL)
def index(request):
    linien = Produktionslinie.objects.prefetch_related("arbeitsplaetze", "monitore").order_by("code")
    return render(request, "hallenmonitor/index.html", {
        "linien": linien, "ohne_linie": not linien,
        "kann_anlegen": hat_recht(request.user, MODUL, "anlegen"),
        "kann_aendern": hat_recht(request.user, MODUL, "aendern"),
    })


@recht_erforderlich(MODUL, "anlegen")
def monitor_neu(request):
    form = MonitorNeuForm(request.POST or None, initial={"linie": request.GET.get("linie")})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            m = services.monitor_anlegen(d["code"], d["bezeichnung"], d["linie"], d.get("vorlage"), request.user)
        except (HallenmonitorFehler, IntegrityError) as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Hallenmonitor „{m.bezeichnung}“ angelegt. Bitte Konfiguration prüfen, in "
                                      "der Vorschau ansehen und freigeben.")
            return redirect("hallenmonitor:bearbeiten", m.code)
    return render(request, "hallenmonitor/monitor_neu.html", {"form": form})


# ------------------------------------------------------------------ Hallenmonitor

def _seite(request, monitor, vorschau):
    daten = services.anzeigen(monitor, request.user, request, vorschau=vorschau)
    return render(request, "hallenmonitor/monitor.html", {
        "monitor": monitor, "vorschau": vorschau, **daten,
        "daten_url": reverse("hallenmonitor:vorschau_daten" if vorschau else "hallenmonitor:daten", args=[monitor.code]),
        "kann_aendern": hat_recht(request.user, MODUL, "aendern"),
    })


def _fragment(request, monitor, vorschau):
    daten = services.anzeigen(monitor, request.user, request, vorschau=vorschau)
    html = render_to_string("hallenmonitor/_karten.html", {"monitor": monitor, "vorschau": vorschau, **daten},
                            request=request)
    stand = daten["datenstand"]
    return JsonResponse({
        "html": html, "fehler": daten["fehler"], "version": monitor.version,
        "abgefragt": timezone.localtime(daten["abgefragt"]).strftime("%d.%m.%Y %H:%M:%S"),
        "datenstand": timezone.localtime(stand).strftime("%d.%m.%Y %H:%M") if stand else None,
        "aktualisierung_s": daten["konf"]["aktualisierung_s"],
    })


def _anzeigbar(monitor):
    return monitor.aktiv and monitor.ist_freigegeben


@never_cache
@recht_erforderlich(MODUL)
def anzeige(request, code):
    """Hallenmonitor im Vollbild – zeigt ausschließlich die freigegebene Konfiguration."""
    monitor = _monitor(code)
    if not _anzeigbar(monitor):
        return render(request, "hallenmonitor/nicht_freigegeben.html", {"monitor": monitor}, status=200)
    return _seite(request, monitor, vorschau=False)


@never_cache
def daten(request, code):
    """Aktualisierung des Hallenmonitors (JSON mit HTML-Fragment). Fehler kommen als JSON mit deutscher Meldung,
    damit der Monitor sie sichtbar anzeigen und den letzten Stand stehen lassen kann."""
    if not request.user.is_authenticated:
        return JsonResponse({"meldung": "Sitzung abgelaufen – bitte am Monitor neu anmelden."}, status=401)
    if not hat_recht(request.user, MODUL):
        return JsonResponse({"meldung": "Keine Berechtigung für Produktions-Dashboards."}, status=403)
    monitor = Monitor.objects.select_related("linie").filter(code=code).first()
    if monitor is None or not _anzeigbar(monitor):
        return JsonResponse({"meldung": "Monitor ist nicht (mehr) freigegeben oder inaktiv."}, status=404)
    return _fragment(request, monitor, vorschau=False)


@never_cache
@recht_erforderlich(MODUL, "aendern")
def vorschau(request, code):
    """Entwurf mit Live-Daten anzeigen – vor der Freigabe prüfen."""
    return _seite(request, _monitor(code), vorschau=True)


@never_cache
@recht_erforderlich(MODUL, "aendern")
def vorschau_daten(request, code):
    return _fragment(request, _monitor(code), vorschau=True)


# ------------------------------------------------------------------ Konfiguration

def _formular_kontext(request, monitor, konf, fehler=None, stamm=None):
    aktiv = {e["code"]: (i, e) for i, e in enumerate(konf["widgets"])}
    zeilen = []
    for code, w in widgets.alle().items():
        pos, eintrag = aktiv.get(code, (None, None))
        werte = eintrag["einstellungen"] if eintrag else w.standard_einstellungen()
        zeilen.append({"w": w, "aktiv": eintrag is not None, "position": (pos + 1) if pos is not None else "",
                       "breite": eintrag["breite"] if eintrag else w.breite,
                       "parameter": [(p, werte.get(p.name)) for p in w.parameter],
                       "quellrecht": all(hat_recht(request.user, m) for m in w.module)})
    zeilen.sort(key=lambda z: (not z["aktiv"], z["position"] or 0))
    return {
        "monitor": monitor, "konf": konf, "fehler": fehler or [], "zeilen": zeilen,
        "stamm": stamm or MonitorStammForm(instance=monitor), "grenzen": konfiguration.GRENZEN,
        "max_widgets": konfiguration.MAX_WIDGETS,
        "arbeitsplaetze": monitor.linie.arbeitsplaetze.order_by("code"),
        "versionen": monitor.versionen.select_related("freigegeben_von")[:20],
        "kann_freigeben": hat_recht(request.user, MODUL, "freigeben"),
        "kann_anlegen": hat_recht(request.user, MODUL, "anlegen"),
        "kann_loeschen": hat_recht(request.user, MODUL, "loeschen"),
    }


@recht_erforderlich(MODUL, "aendern")
def bearbeiten(request, code):
    monitor = _monitor(code)
    if request.method == "POST":
        stamm = MonitorStammForm(request.POST, instance=monitor)
        roh = konfiguration.aus_formular(request.POST)
        konf, fehler = konfiguration.normalisieren(roh, monitor.linie)
        if stamm.is_valid() and not fehler:
            stamm.save()
            services.entwurf_speichern(monitor, konf, request.user)
            messages.success(request, "Entwurf gespeichert. Erst nach der Freigabe ändert sich der Hallenmonitor.")
            if request.POST.get("weiter") == "vorschau":
                return redirect("hallenmonitor:vorschau", monitor.code)
            return redirect("hallenmonitor:bearbeiten", monitor.code)
        # Eingaben bleiben erhalten; ungültige Werte sind in ``konf`` durch Standardwerte ersetzt und markiert
        return render(request, "hallenmonitor/bearbeiten.html",
                      _formular_kontext(request, monitor, konf, fehler, stamm), status=400)
    konf, _ = konfiguration.normalisieren(monitor.entwurf or konfiguration.standard(), monitor.linie)
    return render(request, "hallenmonitor/bearbeiten.html", _formular_kontext(request, monitor, konf))


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def freigeben(request, code):
    monitor = _monitor(code)
    try:
        services.freigeben(monitor, request.user, request.POST.get("kommentar", "").strip())
    except HallenmonitorFehler as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Version {monitor.version} freigegeben – der Hallenmonitor zeigt sie ab der "
                                  "nächsten Aktualisierung.")
    return redirect("hallenmonitor:bearbeiten", monitor.code)


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def wiederherstellen(request, code, version):
    monitor = _monitor(code)
    try:
        services.wiederherstellen(monitor, version, request.user)
    except HallenmonitorFehler as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Version {version} als Version {monitor.version} wieder freigegeben.")
    return redirect("hallenmonitor:bearbeiten", monitor.code)


@require_POST
@recht_erforderlich(MODUL, "aendern")
def verwerfen(request, code):
    monitor = _monitor(code)
    try:
        services.verwerfen(monitor, request.user)
    except HallenmonitorFehler as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Entwurf verworfen – zurück zur freigegebenen Version {monitor.version}.")
    return redirect("hallenmonitor:bearbeiten", monitor.code)


@require_POST
@recht_erforderlich(MODUL, "anlegen")
def als_vorlage(request, code):
    monitor = _monitor(code)
    bezeichnung = request.POST.get("bezeichnung", "").strip()[:100]
    if not bezeichnung:
        messages.error(request, "Bitte eine Bezeichnung für die Vorlage angeben.")
    else:
        try:
            v = services.als_vorlage_speichern(monitor, bezeichnung, request.POST.get("fuer") != "alle",
                                               request.user)
        except HallenmonitorFehler as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Vorlage „{v}“ gespeichert.")
    return redirect("hallenmonitor:bearbeiten", monitor.code)


@recht_erforderlich(MODUL, "loeschen")
def loeschen(request, code):
    monitor = _monitor(code)
    if request.method == "POST":
        try:
            monitor.delete()
        except ProtectedError:
            messages.error(request, f"„{monitor}“ wird noch verwendet und kann nicht gelöscht werden.")
            return redirect("hallenmonitor:bearbeiten", monitor.code)
        messages.success(request, f"Hallenmonitor „{monitor.bezeichnung}“ gelöscht.")
        return redirect("hallenmonitor:index")
    return render(request, "hallenmonitor/loeschen.html", {"monitor": monitor})
