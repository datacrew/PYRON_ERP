"""Oberfläche der MCP-Schnittstelle (P6 B3): Zugänge verwalten, Token einmalig anzeigen, Protokoll; Endpunkt ``api``.

Recht „lesen“: Übersicht, eigene Zugänge und deren Protokoll. Recht „freigeben“: alle Zugänge anlegen, Freigaben
ändern, pausieren, Token erneuern, widerrufen und das gesamte Protokoll einsehen. Keine dieser Views ändert
ERP-Fachdaten.
"""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.ki import kategorien as K

from . import server
from . import werkzeuge as W
from .forms import ProtokollFilter, WiderrufForm, ZugangForm
from .models import FREIGEBBARE_KATEGORIEN, McpProtokoll, McpZugang, token_erzeugen

M = "mcp"
E = McpProtokoll.Ereignis


def _kontext(request, **extra):
    return {"darf_verwalten": hat_recht(request.user, M, "freigeben"), "mcp_eingeschaltet": server.eingeschaltet(),
            "endpunkt": request.build_absolute_uri(reverse("mcp:api")), **extra}


def _zugang(request, pk):
    """Zugang laden – ohne Recht „freigeben“ nur eigene Zugänge."""
    zugang = get_object_or_404(McpZugang.objects.select_related("benutzer"), pk=pk)
    if zugang.benutzer_id != request.user.pk and not hat_recht(request.user, M, "freigeben"):
        raise PermissionDenied("Fremder MCP-Zugang.")
    return zugang


def _token_seite(request, zugang, klartext):
    antwort = render(request, "mcp/token.html", _kontext(request, zugang=zugang, token=klartext, aktiv="zugaenge"))
    antwort["Cache-Control"] = "no-store"
    return antwort


@recht_erforderlich(M)
def index(request):
    qs = McpZugang.objects.select_related("benutzer")
    if not hat_recht(request.user, M, "freigeben"):
        qs = qs.filter(benutzer=request.user)
    return render(request, "mcp/index.html", _kontext(
        request, zugaenge=qs, werkzeuge=W.WERKZEUGE, aktiv="zugaenge",
        kategorien=[K.NACH_CODE[c] for c in FREIGEBBARE_KATEGORIEN]))


@recht_erforderlich(M, "freigeben")
def zugang_neu(request):
    form = ZugangForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        klartext, praefix, pruefsumme = token_erzeugen()
        with transaction.atomic():
            zugang = form.save(commit=False)
            zugang.token_praefix, zugang.token_sha256 = praefix, pruefsumme
            zugang.erstellt_von = request.user.get_username()
            zugang.save()
            server.protokollieren(E.ANGELEGT, zugang=zugang, erfolgreich=True, ausgefuehrt_von=zugang.erstellt_von,
                                  kennungen=zugang.werkzeuge, kategorien=zugang.datenkategorien,
                                  ip=server.sicherheit.ip_aus(request), meldung=f"gültig bis {zugang.gueltig_bis:%d.%m.%Y}")
        return _token_seite(request, zugang, klartext)
    return render(request, "mcp/zugang_form.html", _kontext(request, form=form, zugang=None, aktiv="zugaenge"))


@recht_erforderlich(M)
def zugang_detail(request, pk):
    zugang = _zugang(request, pk)
    benutzer = zugang.benutzer
    werkzeuge = [{"w": w, "freigegeben": w.code in (zugang.werkzeuge or []),
                  "bereiche": set(w.kategorien) <= set(zugang.datenkategorien or []),
                  "recht": w.berechtigt(benutzer), "kategorien": [K.name(c) for c in w.kategorien]}
                 for w in W.WERKZEUGE]
    return render(request, "mcp/zugang_detail.html", _kontext(
        request, zugang=zugang, werkzeuge=werkzeuge, benutzer_darf_mcp=hat_recht(benutzer, M),
        protokoll=zugang.protokolle.all()[:20], widerruf_form=WiderrufForm(), aktiv="zugaenge"))


@recht_erforderlich(M, "freigeben")
def zugang_bearbeiten(request, pk):
    zugang = _zugang(request, pk)
    if zugang.widerrufen:
        messages.error(request, "Ein widerrufener Zugang ist unveränderlich.")
        return redirect("mcp:zugang_detail", pk=pk)
    vorher = (list(zugang.werkzeuge), list(zugang.datenkategorien), zugang.erlaubte_netze, zugang.gueltig_bis)
    form = ZugangForm(request.POST or None, instance=zugang)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            zugang = form.save()
            nachher = (zugang.werkzeuge, zugang.datenkategorien, zugang.erlaubte_netze, zugang.gueltig_bis)
            namen = ("Funktionen", "Datenbereiche", "Netze", "Ablaufdatum")
            geaendert = [n for n, a, b in zip(namen, vorher, nachher) if a != b]
            server.protokollieren(E.GEAENDERT, zugang=zugang, erfolgreich=True,
                                  ausgefuehrt_von=request.user.get_username(), kennungen=zugang.werkzeuge,
                                  kategorien=zugang.datenkategorien, ip=server.sicherheit.ip_aus(request),
                                  meldung="Geändert: " + (", ".join(geaendert) or "Beschreibung/Name"))
        messages.success(request, f"MCP-Zugang „{zugang.name}“ gespeichert.")
        return redirect("mcp:zugang_detail", pk=pk)
    return render(request, "mcp/zugang_form.html", _kontext(request, form=form, zugang=zugang, aktiv="zugaenge"))


@require_POST
@recht_erforderlich(M, "freigeben")
def zugang_aktion(request, pk, aktion):
    zugang = _zugang(request, pk)
    if zugang.widerrufen:
        messages.error(request, "Der Zugang ist widerrufen – ein Widerruf ist endgültig.")
        return redirect("mcp:zugang_detail", pk=pk)
    wer, ip = request.user.get_username(), server.sicherheit.ip_aus(request)
    with transaction.atomic():
        if aktion == "pausieren":
            zugang.aktiv = False
            zugang.save(update_fields=["aktiv", "geaendert_am"])
            server.protokollieren(E.PAUSIERT, zugang=zugang, erfolgreich=True, ausgefuehrt_von=wer, ip=ip)
            messages.info(request, f"„{zugang.name}“ pausiert – Anfragen werden abgewiesen.")
        elif aktion == "reaktivieren":
            zugang.aktiv = True
            zugang.save(update_fields=["aktiv", "geaendert_am"])
            server.protokollieren(E.REAKTIVIERT, zugang=zugang, erfolgreich=True, ausgefuehrt_von=wer, ip=ip)
            messages.success(request, f"„{zugang.name}“ reaktiviert.")
        elif aktion == "token":
            klartext, zugang.token_praefix, zugang.token_sha256 = token_erzeugen()
            zugang.token_erneuert_am = timezone.now()
            zugang.save(update_fields=["token_praefix", "token_sha256", "token_erneuert_am", "geaendert_am"])
            server.protokollieren(E.TOKEN_NEU, zugang=zugang, erfolgreich=True, ausgefuehrt_von=wer, ip=ip,
                                  meldung="Altes Token ungültig")
            return _token_seite(request, zugang, klartext)
        elif aktion == "widerrufen":
            form = WiderrufForm(request.POST)
            if not form.is_valid():
                messages.error(request, "Bitte einen Grund für den Widerruf angeben.")
                return redirect("mcp:zugang_detail", pk=pk)
            zugang.widerrufen_am, zugang.widerrufen_von = timezone.now(), wer
            zugang.widerruf_grund, zugang.aktiv = form.cleaned_data["grund"], False
            zugang.save(update_fields=["widerrufen_am", "widerrufen_von", "widerruf_grund", "aktiv", "geaendert_am"])
            server.protokollieren(E.WIDERRUFEN, zugang=zugang, erfolgreich=True, ausgefuehrt_von=wer, ip=ip,
                                  meldung=zugang.widerruf_grund)
            messages.warning(request, f"„{zugang.name}“ endgültig widerrufen.")
        else:
            raise PermissionDenied("Unbekannte Aktion.")
    return redirect("mcp:zugang_detail", pk=pk)


@recht_erforderlich(M)
def protokoll(request):
    darf_alle = hat_recht(request.user, M, "freigeben")
    qs = McpProtokoll.objects.all() if darf_alle else McpProtokoll.objects.filter(benutzer=request.user)
    form = ProtokollFilter(request.GET or None)
    if form.is_valid():
        d = form.cleaned_data
        if d["q"]:
            qs = qs.filter(Q(zugang_name__icontains=d["q"]) | Q(benutzer_name__icontains=d["q"])
                           | Q(werkzeug__icontains=d["q"]) | Q(meldung__icontains=d["q"])
                           | Q(ausgefuehrt_von__icontains=d["q"]) | Q(client__icontains=d["q"]))
        if d["ereignis"]:
            qs = qs.filter(ereignis=d["ereignis"])
        if d["sicherheit"]:
            qs = qs.filter(ereignis__in=McpProtokoll.SICHERHEIT)
    seite = Paginator(qs, 50).get_page(request.GET.get("seite"))
    abfrage = request.GET.copy()
    abfrage.pop("seite", None)
    return render(request, "mcp/protokoll.html", _kontext(
        request, form=form, seite=seite, abfrage=abfrage.urlencode(), darf_alle=darf_alle, aktiv="protokoll"))


@csrf_exempt
@never_cache
def api(request):
    """MCP-Endpunkt (JSON-RPC 2.0 über HTTP POST, Anmeldung per Bearer-Token des Zugangs)."""
    return server.verarbeiten(request)
