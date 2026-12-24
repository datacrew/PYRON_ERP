"""Ansichten für Fotos zu Aufträgen (UI-Modernisierung, Punkt 5).

Rechte jeweils im Modul des Auftrags: ansehen = lesen, hochladen = ändern,
löschen = löschen (oder eigenes Foto mit ändern). Auslieferung nur über ``foto_datei`` – der Webserver gibt
/media/ nie direkt heraus.
"""
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from . import fotos
from .models_anhang import Auftragsfoto


def _will_json(request):
    return "application/json" in request.headers.get("Accept", "") or \
        request.headers.get("X-Requested-With") == "XMLHttpRequest"


def _ziel_objekt(request, ziel, objekt_id, aktion):
    if not request.user.is_authenticated:
        return None, None
    modell, modul = fotos.ziel_zu_modell(ziel)
    if modell is None:
        raise Http404
    if not fotos.darf(request.user, modul, aktion):
        raise PermissionDenied
    return get_object_or_404(modell, pk=objekt_id), modul


def _foto_und_modul(request, pk):
    foto = get_object_or_404(Auftragsfoto.objects.select_related("content_type"), pk=pk)
    ct = foto.content_type
    for ziel, (app, modell, modul, _url) in fotos.ZIELE.items():
        if ct.app_label == app and ct.model == modell:
            return foto, ziel, modul
    raise Http404


def _zurueck(request, ziel, objekt_id):
    weiter = request.POST.get("weiter") or ""
    if weiter and url_has_allowed_host_and_scheme(weiter, {request.get_host()}, request.is_secure()):
        return redirect(weiter)
    return redirect(fotos.detail_url(ziel, objekt_id))


@require_GET
def galerie(request, ziel, objekt_id):
    """Nur der Galeriebereich (für das Nachladen nach dem Hochladen per fetch)."""
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    objekt, _modul = _ziel_objekt(request, ziel, objekt_id, "lesen")
    from .templatetags.erp_fotos import galerie_kontext
    return render(request, "core/_auftragsfotos.html", galerie_kontext(request, objekt, ziel))


@require_POST
def hochladen(request, ziel, objekt_id):
    if not request.user.is_authenticated:
        raise PermissionDenied
    objekt, _modul = _ziel_objekt(request, ziel, objekt_id, "aendern")
    dateien = request.FILES.getlist("fotos")
    beschreibung = request.POST.get("beschreibung", "")
    neu, fehler = [], []
    if not dateien:
        fehler.append({"datei": "", "meldung": "Keine Datei ausgewählt."})
    elif len(dateien) > fotos.max_dateien():
        fehler.append({"datei": "", "meldung": f"Höchstens {fotos.max_dateien()} Bilder auf einmal."})
        dateien = []
    for d in dateien:
        try:
            f = fotos.foto_speichern(objekt, d, request.user, beschreibung)
            neu.append({"id": f.pk, "name": f.dateiname,
                        "vorschau": reverse("core:foto_datei", args=[f.pk]) + "?vorschau=1"})
        except ValidationError as e:
            fehler.append({"datei": d.name, "meldung": " ".join(e.messages)})
    if _will_json(request):
        return JsonResponse({"ok": not fehler, "fotos": neu, "fehler": fehler}, status=200 if neu or not fehler else 400)
    if neu:
        messages.success(request, f"{len(neu)} Foto(s) hochgeladen.")
    for f in fehler:
        messages.error(request, (f"{f['datei']}: " if f["datei"] else "") + f["meldung"])
    return _zurueck(request, ziel, objekt.pk)


@require_GET
def datei(request, pk):
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    foto, _ziel, modul = _foto_und_modul(request, pk)
    if not fotos.darf(request.user, modul, "lesen"):
        raise PermissionDenied
    vorschau = request.GET.get("vorschau") == "1"
    feld = foto.vorschau if vorschau else foto.datei
    try:
        handle = feld.open("rb")
    except (FileNotFoundError, ValueError):
        raise Http404("Bilddatei fehlt im Speicher")
    endung = "jpg" if vorschau or foto.mime == "image/jpeg" else "png"
    name = foto.dateiname.rsplit(".", 1)[0] + "." + endung
    antwort = FileResponse(handle, content_type="image/jpeg" if vorschau else foto.mime,
                           as_attachment=request.GET.get("download") == "1", filename=name)
    antwort["X-Content-Type-Options"] = "nosniff"
    antwort["Cache-Control"] = "private, max-age=3600"
    antwort["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
    return antwort


@require_POST
def loeschen(request, pk):
    if not request.user.is_authenticated:
        raise PermissionDenied
    foto, ziel, modul = _foto_und_modul(request, pk)
    if not fotos.darf_loeschen(request.user, foto, modul):
        raise PermissionDenied
    objekt_id = foto.objekt_id
    foto.delete()
    if _will_json(request):
        return JsonResponse({"ok": True})
    messages.success(request, "Foto gelöscht.")
    return _zurueck(request, ziel, objekt_id)
