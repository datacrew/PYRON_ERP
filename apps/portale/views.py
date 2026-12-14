"""Interne Verwaltung des Kunden-/Lieferantenportals (P5 E8) unter ``/portale/``: Übersicht, Portalbenutzer
(anlegen, einladen, bearbeiten, sperren/entsperren, deaktivieren), Lieferantenbestätigungen (übernehmen/verwerfen)
und Zugriffsprotokoll.

Rechte (Modul ``portale``): lesen; anlegen = Portalbenutzer anlegen/einladen; aendern = bearbeiten, sperren,
entsperren, Einladung/Rücksetzung erneut senden; freigeben = Bestätigungen übernehmen/verwerfen; loeschen =
deaktivieren. Portalbenutzer selbst haben hier nie Zugriff (sie sind keine Django-Benutzer)."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import GrundForm, PortalBenutzerAendernForm, PortalBenutzerForm
from .models import Lieferantenbestaetigung, PortalBenutzer, PortalFehler, PortalProtokoll

MODUL = "portale"
LS = Lieferantenbestaetigung.Status


def _nav(request, aktiv):
    u = request.user
    return {"aktiv": aktiv, "darf_anlegen": hat_recht(u, MODUL, "anlegen"), "darf_aendern": hat_recht(u, MODUL, "aendern"),
            "darf_freigeben": hat_recht(u, MODUL, "freigeben"), "darf_loeschen": hat_recht(u, MODUL, "loeschen")}


def _pruefe(request, aktion):
    if not hat_recht(request.user, MODUL, aktion):
        raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „{MODUL}“.")


def _link_meldung(request, pb, link, versendet):
    if link is None:
        return
    if versendet:
        messages.success(request, f"Der Link wurde per E-Mail an {pb.email} gesendet.")
    else:
        messages.warning(request, f"E-Mail konnte nicht versendet werden. Bitte den Link sicher übermitteln "
                                  f"(nur jetzt sichtbar): {link}")


def dashboard_hinweise(request):
    """Hinweise für die Startseite (über ``erp_modul['dashboard']``)."""
    if not hat_recht(request.user, MODUL):
        return []
    k = services.kennzahlen()
    h = []
    if k["bestaetigungen_neu"] and hat_recht(request.user, MODUL, "freigeben"):
        h.append({"stufe": "info", "text": f"{k['bestaetigungen_neu']} Lieferantenbestätigung(en) aus dem Portal "
                                           "warten auf Übernahme.",
                  "url": reverse("portale:bestaetigungen") + "?status=NEU"})
    if k["gesperrt"]:
        h.append({"stufe": "warning", "text": f"{k['gesperrt']} Portalbenutzer gesperrt (manuell oder nach "
                                              "Fehlversuchen).", "url": reverse("portale:benutzer") + "?status=gesperrt"})
    return h


@recht_erforderlich(MODUL)
def index(request):
    neu = (Lieferantenbestaetigung.objects.filter(status=LS.NEU)
           .select_related("bestellung", "portal_benutzer__partner").order_by("erstellt_am", "pk")[:10])
    letzte = PortalProtokoll.objects.select_related("portal_benutzer", "partner", "benutzer")[:15]
    return render(request, "portale/index.html", {**_nav(request, "index"), "k": services.kennzahlen(), "neu": neu,
                                                  "letzte": letzte})


@recht_erforderlich(MODUL)
def benutzer(request):
    f = {k: request.GET.get(k, "").strip()[:100] for k in ("rolle", "status", "q")}
    qs = PortalBenutzer.objects.select_related("partner")
    if f["rolle"] == "kunde":
        qs = qs.filter(rolle__in=PortalBenutzer.KUNDENROLLEN)
    elif f["rolle"] == "lieferant":
        qs = qs.filter(rolle=PortalBenutzer.Rolle.LIEFERANT)
    if f["status"] == "gesperrt":
        qs = qs.filter(aktiv=True).filter(Q(gesperrt=True) | Q(gesperrt_bis__gt=timezone.now()))
    elif f["status"] == "deaktiviert":
        qs = qs.filter(aktiv=False)
    elif f["status"] != "alle":
        qs = qs.filter(aktiv=True)
    if f["q"]:
        qs = qs.filter(Q(name__icontains=f["q"]) | Q(email__icontains=f["q"]) | Q(partner__name__icontains=f["q"])
                       | Q(partner__nummer__icontains=f["q"]))
    page_obj = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "portale/benutzer.html", {**_nav(request, "benutzer"), **f, "page_obj": page_obj})


@recht_erforderlich(MODUL, "anlegen")
def benutzer_neu(request):
    initial = {}
    if request.GET.get("partner", "").isdigit():
        initial["partner"] = int(request.GET["partner"])
    form = PortalBenutzerForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            pb, link, versendet = services.benutzer_anlegen(d["partner"], d["email"], d["name"], d["rolle"],
                                                            benutzer=request.user, request=request,
                                                            einladen=d["einladen"])
        except PortalFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Portalbenutzer {pb.email} angelegt.")
            _link_meldung(request, pb, link, versendet)
            return redirect("portale:benutzer_detail", pk=pb.pk)
    return render(request, "portale/benutzer_formular.html", {**_nav(request, "benutzer"), "form": form,
                                                               "titel": "Neuer Portalbenutzer"})


@recht_erforderlich(MODUL)
def benutzer_detail(request, pk):
    pb = get_object_or_404(PortalBenutzer.objects.select_related("partner", "erstellt_von"), pk=pk)
    protokoll = pb.protokoll.select_related("benutzer").order_by("-zeitpunkt", "-pk")[:30]
    bestaetigungen = pb.bestaetigungen.select_related("bestellung").order_by("-erstellt_am", "-pk")[:10]
    zugriffe = pb.protokoll.aggregate(
        anmeldungen=Count("pk", filter=Q(aktion=PortalProtokoll.Aktion.ANMELDUNG)),
        downloads=Count("pk", filter=Q(aktion=PortalProtokoll.Aktion.DOWNLOAD)),
        verweigert=Count("pk", filter=Q(aktion=PortalProtokoll.Aktion.VERWEIGERT)))
    return render(request, "portale/benutzer_detail.html", {
        **_nav(request, "benutzer"), "pb": pb, "protokoll": protokoll, "bestaetigungen": bestaetigungen,
        "zugriffe": zugriffe, "grund_form": GrundForm()})


@recht_erforderlich(MODUL, "aendern")
def benutzer_bearbeiten(request, pk):
    pb = get_object_or_404(PortalBenutzer.objects.select_related("partner"), pk=pk)
    form = PortalBenutzerAendernForm(request.POST or None, initial={"rolle": pb.rolle, "name": pb.name,
                                                                    "email": pb.email})
    if request.method == "POST" and form.is_valid():
        try:
            services.benutzer_aendern(pb, benutzer=request.user, request=request, **form.cleaned_data)
        except PortalFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Portalbenutzer gespeichert.")
            return redirect("portale:benutzer_detail", pk=pb.pk)
    return render(request, "portale/benutzer_formular.html", {**_nav(request, "benutzer"), "form": form, "pb": pb,
                                                               "titel": f"Portalbenutzer {pb.email} bearbeiten"})


@require_POST
@recht_erforderlich(MODUL)
def benutzer_aktion(request, pk, aktion):
    pb = get_object_or_404(PortalBenutzer, pk=pk)
    recht = {"einladen": "aendern", "sperren": "aendern", "entsperren": "aendern", "deaktivieren": "loeschen"}.get(aktion)
    if recht is None:
        raise PermissionDenied("Unbekannte Aktion.")
    _pruefe(request, recht)
    grund = request.POST.get("grund", "")
    try:
        if aktion == "einladen":
            link, versendet = services.einladung_senden(pb, request=request, benutzer=request.user)
            _link_meldung(request, pb, link, versendet)
        elif aktion == "sperren":
            services.sperren(pb, grund, benutzer=request.user, request=request)
            messages.success(request, f"{pb.email} gesperrt; bestehende Portalsitzungen sind beendet.")
        elif aktion == "entsperren":
            services.entsperren(pb, benutzer=request.user, request=request)
            messages.success(request, f"{pb.email} entsperrt.")
        else:
            services.deaktivieren(pb, benutzer=request.user, request=request)
            messages.success(request, f"{pb.email} deaktiviert.")
    except PortalFehler as exc:
        messages.error(request, str(exc))
    return redirect("portale:benutzer_detail", pk=pb.pk)


@recht_erforderlich(MODUL)
def bestaetigungen(request):
    status = request.GET.get("status", "NEU")
    q = request.GET.get("q", "").strip()[:60]
    qs = Lieferantenbestaetigung.objects.select_related("bestellung", "portal_benutzer__partner", "bearbeitet_von")
    if status in LS.values:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(Q(nummer__icontains=q) | Q(bestellung__nummer__icontains=q)
                       | Q(portal_benutzer__partner__name__icontains=q))
    page_obj = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "portale/bestaetigungen.html", {**_nav(request, "bestaetigungen"), "page_obj": page_obj,
                                                           "status": status, "q": q, "stati": LS.choices})


@recht_erforderlich(MODUL)
def bestaetigung_detail(request, pk):
    lb = get_object_or_404(Lieferantenbestaetigung.objects.select_related(
        "bestellung__lieferant", "portal_benutzer", "bearbeitet_von"), pk=pk)
    positionen = list(lb.bestellung.positionen.select_related("artikel").order_by("position", "pk"))
    je_pos = {e["position_id"]: e["liefertermin"] for e in lb.positionen}
    zeilen = [(p, je_pos.get(p.pk) or (lb.liefertermin.isoformat() if lb.liefertermin else "")) for p in positionen]
    if request.method == "POST":
        _pruefe(request, "freigeben")
        try:
            if request.POST.get("aktion") == "uebernehmen":
                _, anzahl = services.bestaetigung_uebernehmen(lb, request.user, request.POST.get("grund", ""),
                                                              request=request)
                messages.success(request, f"{lb.nummer} übernommen – {anzahl} Positionstermin(e) aktualisiert.")
            else:
                services.bestaetigung_verwerfen(lb, request.user, request.POST.get("grund", ""), request=request)
                messages.success(request, f"{lb.nummer} nicht übernommen.")
        except PortalFehler as exc:
            messages.error(request, str(exc))
        return redirect("portale:bestaetigung_detail", pk=lb.pk)
    return render(request, "portale/bestaetigung_detail.html", {**_nav(request, "bestaetigungen"), "lb": lb,
                                                                "zeilen": zeilen})


@recht_erforderlich(MODUL)
def protokoll(request):
    aktion = request.GET.get("aktion", "")
    q = request.GET.get("q", "").strip()[:100]
    qs = PortalProtokoll.objects.select_related("portal_benutzer", "partner", "benutzer")
    if aktion in PortalProtokoll.Aktion.values:
        qs = qs.filter(aktion=aktion)
    if request.GET.get("benutzer", "").isdigit():
        qs = qs.filter(portal_benutzer_id=int(request.GET["benutzer"]))
    if q:
        qs = qs.filter(Q(email__icontains=q) | Q(objekt__icontains=q) | Q(text__icontains=q) | Q(ip__icontains=q)
                       | Q(partner__name__icontains=q))
    page_obj = Paginator(qs, 100).get_page(request.GET.get("page"))
    return render(request, "portale/protokoll.html", {**_nav(request, "protokoll"), "page_obj": page_obj,
                                                      "aktion": aktion, "q": q,
                                                      "aktionen": PortalProtokoll.Aktion.choices})
