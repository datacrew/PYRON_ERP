"""Oberfläche Etiketten: Übersicht, Formate, Vorlagen (Versionen, Vorschau, Kopieren), WYSIWYG-Designer, Druckdialog
(von den Schaltflächen „Etikett“ an Artikel, Lagerort, Charge, Wareneingang und Lieferschein aufgerufen), Protokoll.

Rechte: Modul „etiketten“ (lesen = ansehen, anlegen = drucken) und Modul „etiketten_vorlagen“ (Formate/Vorlagen
pflegen). Drucken an einen Drucker zusätzlich „druck/anlegen“ (Druckmodul A1).
"""
import base64
import json

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import daten as D
from . import render as R
from . import services as S
from .forms import DruckForm, FormatForm, KopierenForm, VorlageForm
from .models import Etikettendruck, Etikettenformat, EtikettenFehler, Etikettenvorlage, Kontext, VorlagenVersion

M, MV = "etiketten", "etiketten_vorlagen"


def _rechte(user):
    return {"lesen": hat_recht(user, M, "lesen"), "drucken": hat_recht(user, M, "anlegen"),
            "pflegen": hat_recht(user, MV, "aendern"), "anlegen": hat_recht(user, MV, "anlegen"),
            "loeschen": hat_recht(user, MV, "loeschen")}


def _ctx(request, aktiv, **extra):
    return {"aktiv": aktiv, "r": _rechte(request.user), **extra}


def _svg_uri(svg):
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


# ---------------------------------------------------------------- Übersicht

@recht_erforderlich(M)
def index(request):
    vorlagen = (Etikettenvorlage.objects.filter(aktiv=True).select_related("format")
                .order_by("kontext", "-standard", "name"))
    gruppen = {}
    for v in vorlagen:
        gruppen.setdefault(v.get_kontext_display(), []).append(v)
    letzte = Etikettendruck.objects.select_related("benutzer").order_by("-zeitpunkt", "-pk")[:10]
    return render(request, "etiketten/index.html", _ctx(request, "index", gruppen=gruppen, letzte=letzte))


# ---------------------------------------------------------------- Formate

@recht_erforderlich(M)
def formate(request):
    qs = Etikettenformat.objects.annotate(anzahl_vorlagen=Count("vorlagen")).order_by("-standard", "name")
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "etiketten/formate.html", _ctx(request, "formate", page_obj=page))


def _format_form(request, fmt, neu):
    form = FormatForm(request.POST or None, instance=fmt)
    if request.method == "POST" and form.is_valid():
        fmt = form.save()
        messages.success(request, f"Format „{fmt}“ gespeichert.")
        return redirect("etiketten:formate")
    return render(request, "etiketten/formular.html", _ctx(
        request, "formate", form=form, titel="Neues Etikettenformat" if neu else str(fmt),
        zurueck=reverse("etiketten:formate"),
        hinweis="Rolle: ein Etikett je Seite (Thermodrucker). Bogen: Raster aus Spalten × Zeilen auf einer Seite "
                "(z. B. A4 = 210 × 297 mm) mit Rändern und Abständen zwischen den Etiketten."))


@recht_erforderlich(MV, "anlegen")
def format_neu(request):
    return _format_form(request, Etikettenformat(art=Etikettenformat.Art.ROLLE), True)


@recht_erforderlich(MV, "aendern")
def format_bearbeiten(request, pk):
    fmt = get_object_or_404(Etikettenformat, pk=pk)
    if fmt.standard:
        messages.warning(request, f"„{fmt}“ ist ein Standardformat und schreibgeschützt – bitte kopieren.")
        return redirect("etiketten:formate")
    return _format_form(request, fmt, False)


@require_POST
@recht_erforderlich(MV, "anlegen")
def format_kopieren(request, pk):
    neu = S.format_kopieren(get_object_or_404(Etikettenformat, pk=pk), request.POST.get("name"))
    messages.success(request, f"Format „{neu}“ als Kopie angelegt.")
    return redirect("etiketten:format_bearbeiten", neu.pk)


@require_POST
@recht_erforderlich(MV, "loeschen")
def format_loeschen(request, pk):
    fmt = get_object_or_404(Etikettenformat, pk=pk)
    try:
        name = str(fmt)
        S.format_loeschen(fmt)
        messages.success(request, f"Format „{name}“ gelöscht.")
    except EtikettenFehler as exc:
        messages.error(request, str(exc))
    return redirect("etiketten:formate")


# ---------------------------------------------------------------- Vorlagen

@recht_erforderlich(M)
def vorlagen(request):
    f = {k: request.GET.get(k, "").strip() for k in ("kontext", "q", "inaktiv")}
    qs = Etikettenvorlage.objects.select_related("format", "geaendert_von")
    if f["kontext"] in Kontext.values:
        qs = qs.filter(kontext=f["kontext"])
    if not f["inaktiv"]:
        qs = qs.filter(aktiv=True)
    if f["q"]:
        qs = qs.filter(Q(name__icontains=f["q"]) | Q(beschreibung__icontains=f["q"]))
    page = Paginator(qs.order_by("kontext", "-standard", "name"), 50).get_page(request.GET.get("page"))
    return render(request, "etiketten/vorlagen.html", _ctx(request, "vorlagen", page_obj=page, f=f,
                                                           kontexte=Kontext.choices))


@recht_erforderlich(MV, "anlegen")
def vorlage_neu(request):
    form = VorlageForm(request.POST or None, initial={"kontext": request.GET.get("kontext") or Kontext.ARTIKEL})
    if request.method == "POST" and form.is_valid():
        try:
            v = S.vorlage_anlegen(name=form.cleaned_data["name"], kontext=form.cleaned_data["kontext"],
                                  format=form.cleaned_data["format"], benutzer=request.user,
                                  beschreibung=form.cleaned_data["beschreibung"])
        except EtikettenFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Vorlage „{v}“ angelegt – jetzt im Designer gestalten.")
            return redirect("etiketten:designer", v.pk)
    return render(request, "etiketten/formular.html", _ctx(
        request, "vorlagen", form=form, titel="Neue Etikettenvorlage", zurueck=reverse("etiketten:vorlagen"),
        hinweis="Tipp: Schneller geht es, eine Standardvorlage zu kopieren und anzupassen."))


@recht_erforderlich(M)
def vorlage(request, pk):
    v = get_object_or_404(Etikettenvorlage.objects.select_related("format", "geaendert_von", "kopie_von"), pk=pk)
    r = _rechte(request.user)
    form = None
    if r["pflegen"] and not v.standard:
        form = VorlageForm(request.POST or None, instance=Etikettenvorlage.objects.get(pk=v.pk))
        if request.method == "POST" and form.is_valid():
            try:
                v, neu = S.vorlage_speichern(v, request.user, kommentar="Stammdaten geändert",
                                             **{k: form.cleaned_data[k] for k in form.Meta.fields})
            except EtikettenFehler as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, f"Vorlage gespeichert{f' (Version {v.version})' if neu else ''}.")
                return redirect("etiketten:vorlage", v.pk)
    elif request.method == "POST":
        raise PermissionDenied("Keine Berechtigung, diese Vorlage zu ändern.")
    versionen = v.versionen.select_related("erstellt_von").order_by("-version")[:50]
    svg, hinweise = S.vorschau_svg(v)
    return render(request, "etiketten/vorlage.html", _ctx(
        request, "vorlagen", v=v, form=form, versionen=versionen, vorschau=_svg_uri(svg), hinweise=hinweise,
        kopierform=KopierenForm(), variablen=D.VARIABLEN[v.kontext]))


@recht_erforderlich(M)
def vorschau(request, pk, art):
    v = get_object_or_404(Etikettenvorlage.objects.select_related("format"), pk=pk)
    version = request.GET.get("version", "")
    if version.isdigit():
        alt = get_object_or_404(VorlagenVersion, vorlage=v, version=int(version))
        v.inhalt = alt.inhalt
    if art == "svg":
        svg, _ = S.vorschau_svg(v)
        return HttpResponse(svg, content_type="image/svg+xml; charset=utf-8")
    if art == "pdf":
        resp = HttpResponse(S.vorschau_pdf(v), content_type="application/pdf")
        resp["Content-Disposition"] = f'inline; filename="vorschau_{v.pk}.pdf"'
        return resp
    raise Http404


@require_POST
@recht_erforderlich(MV, "anlegen")
def vorlage_kopieren(request, pk):
    v = get_object_or_404(Etikettenvorlage.objects.select_related("format"), pk=pk)
    try:
        neu = S.vorlage_kopieren(v, request.user, name=request.POST.get("name"))
    except EtikettenFehler as exc:
        messages.error(request, str(exc))
        return redirect("etiketten:vorlage", v.pk)
    messages.success(request, f"Vorlage „{neu}“ als Kopie angelegt.")
    return redirect("etiketten:designer", neu.pk)


@require_POST
@recht_erforderlich(MV, "aendern")
def version_wiederherstellen(request, pk, version):
    v = get_object_or_404(Etikettenvorlage.objects.select_related("format"), pk=pk)
    try:
        v, neu = S.version_wiederherstellen(v, version, request.user)
    except EtikettenFehler as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Version {version} als neue Version {v.version} wiederhergestellt." if neu else
                         "Der Inhalt entspricht bereits dieser Version.")
    return redirect("etiketten:vorlage", pk)


# ---------------------------------------------------------------- Designer

@recht_erforderlich(MV, "aendern")
def designer(request, pk):
    v = get_object_or_404(Etikettenvorlage.objects.select_related("format"), pk=pk)
    if v.standard:
        messages.warning(request, f"„{v}“ ist eine Standardvorlage und schreibgeschützt – bitte zuerst kopieren.")
        return redirect("etiketten:vorlage", v.pk)
    from .barcodes import SYMBOLOGIEN

    konfig = {"breite": float(v.format.breite_mm), "hoehe": float(v.format.hoehe_mm), "version": v.version,
              "variablen": D.VARIABLEN[v.kontext], "symbologien": SYMBOLOGIEN, "max_bild": R.MAX_BILD_BYTES,
              "url_vorschau": reverse("etiketten:designer_vorschau", args=[v.pk]),
              "url_speichern": reverse("etiketten:designer_speichern", args=[v.pk])}
    return render(request, "etiketten/designer.html", _ctx(request, "vorlagen", v=v, konfig=konfig,
                                                           inhalt=v.inhalt))


def _json_body(request):
    try:
        return json.loads(request.body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        raise EtikettenFehler("Ungültiges JSON.") from None


@require_POST
@recht_erforderlich(MV, "aendern")
def designer_vorschau(request, pk):
    v = get_object_or_404(Etikettenvorlage.objects.select_related("format"), pk=pk)
    try:
        svg, hinweise = S.vorschau_svg(v, inhalt=_json_body(request).get("inhalt"))
    except EtikettenFehler as exc:
        return JsonResponse({"fehler": str(exc)}, status=409)
    return JsonResponse({"svg": svg, "hinweise": hinweise})


@require_POST
@recht_erforderlich(MV, "aendern")
def designer_speichern(request, pk):
    v = get_object_or_404(Etikettenvorlage.objects.select_related("format"), pk=pk)
    try:
        body = _json_body(request)
        v, neu = S.vorlage_speichern(v, request.user, inhalt=body.get("inhalt"),
                                     kommentar=str(body.get("kommentar") or "")[:255] or "Im Designer geändert")
    except EtikettenFehler as exc:
        return JsonResponse({"fehler": str(exc)}, status=409)
    return JsonResponse({"version": v.version, "neu": neu,
                         "meldung": f"Gespeichert als Version {v.version}." if neu else "Keine Änderungen."})


# ---------------------------------------------------------------- Drucken

def _sicher(request, url):
    if url and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()},
                                               require_https=request.is_secure()):
        return url
    return reverse("etiketten:index")


def _drucker(request):
    if not hat_recht(request.user, "druck", "anlegen"):
        return []
    from apps.druck import services as DS
    from apps.druck.models import Drucker

    if not DS.adapter().verfuegbar:
        return []
    return list(Drucker.objects.filter(aktiv=True).order_by("name"))


def _ids_aus_request(request, kontext):
    ids = request.GET.get("ids", "")
    lagerort = request.GET.get("lagerort", "")
    if kontext == Kontext.LAGERPLATZ and lagerort.isdigit() and not ids:
        from apps.lager.models import Lagerplatz

        ids = ",".join(str(p) for p in Lagerplatz.objects.filter(lagerort_id=int(lagerort), aktiv=True)
                       .order_by("code").values_list("pk", flat=True))
    inventur = request.GET.get("inventur", "")
    if kontext == Kontext.INVENTUR and inventur.isdigit() and not ids:
        from apps.lager.models import InventurPosition

        qs = InventurPosition.objects.filter(inventur_id=int(inventur))
        if request.GET.get("auftrag", "").isdigit():
            qs = qs.filter(zaehlauftrag_id=int(request.GET["auftrag"]))
        ids = ",".join(str(p) for p in qs.order_by("lagerplatz__code", "artikel__artikelnummer", "pk")
                       .values_list("pk", flat=True))
    return ids


@recht_erforderlich(M, "anlegen")
def drucken(request):
    quelle = request.POST if request.method == "POST" else request.GET
    kontext = quelle.get("kontext") or ""
    vorlage_pk = quelle.get("vorlage") or ""
    vorlage = None
    if vorlage_pk.isdigit():
        vorlage = Etikettenvorlage.objects.select_related("format").filter(pk=int(vorlage_pk), aktiv=True).first()
        if vorlage and not kontext:
            kontext = vorlage.kontext
    if kontext not in Kontext.values:
        kontext = Kontext.FREI if vorlage is None else vorlage.kontext
    zurueck = _sicher(request, quelle.get("zurueck"))
    drucker = _drucker(request)
    initial = {"ids": _ids_aus_request(request, kontext)}
    if vorlage:
        initial["vorlage"] = vorlage.pk
    form = DruckForm(request.POST or None, kontext=kontext, drucker=drucker, initial=initial)
    if not form.fields["vorlage"].queryset.exists():
        messages.warning(request, f"Keine aktive Vorlage für „{Kontext(kontext).label}“ vorhanden.")
        return redirect(zurueck)
    if vorlage is None:
        vorlage = form.fields["vorlage"].queryset.first()
    if request.method == "POST" and form.is_valid():
        c = form.cleaned_data
        vorlage = c["vorlage"]
        ziel = c["ziel"]
        ziel_drucker = next((d for d in drucker if str(d.pk) == ziel), None)
        try:
            ergebnis = S.drucken(vorlage, c["ids"], request.user, anzahl=c["anzahl"],
                                 startposition=c["startposition"] if vorlage.format.ist_bogen else 1,
                                 ausgabe=c["ausgabe"], drucker=ziel_drucker, an_drucker=ziel_drucker is not None,
                                 menge=c["menge"] or None)
        except D.KeinQuellrecht as exc:
            raise PermissionDenied(str(exc)) from exc
        except EtikettenFehler as exc:
            form.add_error(None, str(exc))
        else:
            for h in ergebnis["hinweise"]:
                messages.warning(request, h)
            auftrag = ergebnis["auftrag"]
            if auftrag is None:
                resp = HttpResponse(ergebnis["daten"], content_type=ergebnis["inhaltstyp"])
                resp["Content-Disposition"] = f'attachment; filename="{ergebnis["dateiname"]}"'
                return resp
            if auftrag.status == auftrag.Status.FEHLER:
                messages.error(request, f"Druck fehlgeschlagen: {auftrag.fehler}")
            else:
                messages.success(request, f"{ergebnis['etiketten']} Etikett(en) an „{auftrag.drucker}“ gesendet "
                                          f"(Druckauftrag #{auftrag.pk}).")
            return redirect(zurueck)
    vorschau, hinweise, anzahl_ds = None, [], 0
    ids = form["ids"].value() or ""
    try:
        datensaetze = D.aufloesen(vorlage.kontext, D.ids_lesen(ids), request.user) if (
            ids or vorlage.kontext == Kontext.FREI) else []
        anzahl_ds = len(datensaetze)
        if datensaetze:
            svg, hinweise = S.vorschau_svg(vorlage, datensatz=datensaetze[0])
            vorschau = _svg_uri(svg)
    except D.KeinQuellrecht as exc:
        raise PermissionDenied(str(exc)) from exc
    except EtikettenFehler as exc:
        hinweise = [str(exc)]
    return render(request, "etiketten/drucken.html", _ctx(
        request, "drucken", form=form, kontext=kontext, kontext_text=Kontext(kontext).label, vorlage=vorlage,
        vorschau=vorschau, hinweise=hinweise, anzahl_ds=anzahl_ds, zurueck=zurueck, drucker=drucker))


# ---------------------------------------------------------------- Protokoll

@recht_erforderlich(M)
def protokoll(request):
    f = {k: request.GET.get(k, "").strip() for k in ("kontext", "q")}
    qs = Etikettendruck.objects.select_related("benutzer")
    if f["kontext"] in Kontext.values:
        qs = qs.filter(kontext=f["kontext"])
    if f["q"]:
        qs = qs.filter(Q(vorlage_name__icontains=f["q"]) | Q(objekte__icontains=f["q"]))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "etiketten/protokoll.html", _ctx(request, "protokoll", page_obj=page, f=f,
                                                            kontexte=Kontext.choices))
