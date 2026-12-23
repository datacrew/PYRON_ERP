"""Oberfläche KI-Entwürfe & Aktionen (P6 B4): Übersicht, Vorschlag erzeugen, Vorschau/Bearbeitung/Freigabe,
Aktionsprotokoll. Alle Zustandswechsel laufen über ``dienste`` (dort Rechte-, Status- und Vier-Augen-Prüfung)."""
from urllib.parse import quote

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.ki import dienste as ki
from apps.ki import kategorien as K

from . import aktionen, dienste
from .forms import EINGABE_FORMULARE, VorschlagForm
from .models import KiAktionFehler, KiAktionsProtokoll, KiVorschlag

M = dienste.MODUL
S = KiVorschlag.Status


def _kopf(request, aktiv):
    return {"modul_aktiv": dienste.aktiv(), "ki_eingeschaltet": ki.eingeschaltet(),
            "vier_augen": dienste.vier_augen(), "darf_alle": dienste.darf_alle(request.user),
            "darf_anlegen": hat_recht(request.user, M, "anlegen"), "aktiv": aktiv}


@recht_erforderlich(M)
def index(request):
    qs = dienste.sichtbar(request.user)
    q = (request.GET.get("q") or "").strip()
    status = request.GET.get("status") or ""
    art = request.GET.get("art") or ""
    if q:
        qs = qs.filter(Q(nummer__icontains=q) | Q(titel__icontains=q))
    if status in S.values:
        qs = qs.filter(status=status)
    if art in KiVorschlag.Art.values:
        qs = qs.filter(art=art)
    seite = Paginator(qs, 25).get_page(request.GET.get("page"))
    arten = [{"art": a, "grund": dienste.erzeugen_verweigert(request.user, a)} for a in aktionen.alle()]
    zur_freigabe = 0
    if dienste.darf_alle(request.user):
        zur_freigabe = (KiVorschlag.objects.filter(status=S.ZUR_FREIGABE).exclude(
            erstellt_von=request.user if dienste.vier_augen() else None).aggregate(n=Count("pk"))["n"])
    return render(request, "ki_aktionen/index.html", {
        **_kopf(request, "index"), "seite": seite, "page_obj": seite, "q": q,
        "status": status, "art": art, "status_auswahl": S.choices, "art_auswahl": KiVorschlag.Art.choices,
        "arten": arten, "zur_freigabe": zur_freigabe})


@recht_erforderlich(M, "anlegen")
def neu(request, art_code):
    try:
        art = aktionen.holen(art_code)
    except KiAktionFehler:
        raise Http404 from None
    grund = dienste.erzeugen_verweigert(request.user, art)
    Formular = EINGABE_FORMULARE[art.code]
    form = Formular(request.POST or None, user=request.user, art=art)
    if request.method == "POST" and not grund and form.is_valid():
        eingabe, titel = form.eingabe()
        try:
            v = dienste.erzeugen(request.user, art.code, eingabe=eingabe,
                                 eingabe_text=form.cleaned_data.get("eingabe_text", ""), titel=titel)
        except KiAktionFehler as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Vorschlag {v.nummer} erzeugt – bitte prüfen, bearbeiten und zur Freigabe "
                                      "einreichen.")
            return redirect("ki_aktionen:detail", v.pk)
    kategorien = art.kategorien(KiVorschlag(art=art.code))
    return render(request, "ki_aktionen/neu.html", {
        **_kopf(request, "index"), "art": art, "form": form, "grund": grund,
        "kategorien": [K.name(k) for k in kategorien], "ki_verfuegbar": ki.verfuegbar(kategorien)})


def _vorschlag(request, pk):
    v = dienste.sichtbar(request.user).select_related("ki_protokoll").filter(pk=pk).first()
    if v is None:
        raise Http404
    return v


def _workflow(v):
    from apps.workflows import services as W

    instanzen = list(W.instanzen_fuer(v).filter(prozess=aktionen.PROZESS_CODE).order_by("-pk")[:5])
    return {"definition": W.definition_fuer(aktionen.PROZESS_CODE, v), "instanzen": instanzen,
            "laeuft": next((i for i in instanzen if i.status == "LAEUFT"), None)}


@recht_erforderlich(M)
def detail(request, pk):
    v = _vorschlag(request, pk)
    art = aktionen.holen(v.art)
    ist_ersteller = v.erstellt_von_id == request.user.pk
    darf_bearbeiten = (ist_ersteller and v.status == S.ENTWURF and hat_recht(request.user, M, "anlegen")
                       and dienste.aktiv())
    form = None
    if darf_bearbeiten:
        form = VorschlagForm(art=art, initial={"titel": v.titel,
                                               **{f"feld_{k}": w for k, w in (v.vorschlag or {}).items()}})
    try:
        auswirkungen, auswirkungen_fehler = art.auswirkungen(v), ""
    except KiAktionFehler as exc:
        auswirkungen, auswirkungen_fehler = [], str(exc)
    freigabe_grund = dienste.freigabe_verweigert(request.user, v) if v.status == S.ZUR_FREIGABE else None
    felder = [(f, f.anzeige((v.vorschlag or {}).get(f.name, ""))) for f in art.felder]
    mailto = ""
    if v.art == KiVorschlag.Art.EMAIL_ENTWURF and v.status == S.FREIGEGEBEN:
        mailto = (f"mailto:{quote(v.vorschlag.get('empfaenger', ''), safe='@,')}?subject="
                  f"{quote(v.vorschlag.get('betreff', ''))}&body={quote(v.vorschlag.get('text', ''))}")
    return render(request, "ki_aktionen/detail.html", {
        **_kopf(request, "index"), "v": v, "art": art, "form": form, "felder": felder,
        "darf_bearbeiten": darf_bearbeiten, "ist_ersteller": ist_ersteller,
        "auswirkungen": auswirkungen, "auswirkungen_fehler": auswirkungen_fehler,
        "freigabe_grund": freigabe_grund, "inhalt_ok": v.inhalt_unveraendert() if v.inhalt_sha256 else None,
        "workflow": _workflow(v), "protokoll": v.protokoll.select_related("benutzer").order_by("pk"),
        "mailto": mailto})


@require_POST
@recht_erforderlich(M)
def aktion(request, pk):
    v = _vorschlag(request, pk)
    was = request.POST.get("aktion")
    kommentar = (request.POST.get("kommentar") or "").strip()
    try:
        if was == "speichern":
            form = VorschlagForm(request.POST, art=aktionen.holen(v.art))
            if not form.is_valid():
                raise KiAktionFehler("Bitte die Eingaben prüfen: " + "; ".join(
                    f"{form.fields[k].label if k in form.fields else k}: {' '.join(e)}"
                    for k, e in form.errors.items()))
            dienste.bearbeiten(v, request.user, titel=form.cleaned_data["titel"], daten=form.daten())
            messages.success(request, "Entwurf gespeichert.")
        elif was == "einreichen":
            v = dienste.einreichen(v, request.user, kommentar)
            messages.success(request, f"{v.nummer} zur Freigabe eingereicht – der Inhalt ist jetzt eingefroren.")
        elif was == "verwerfen":
            dienste.verwerfen(v, request.user, kommentar)
            messages.info(request, f"{v.nummer} verworfen.")
        elif was == "freigeben":
            if request.POST.get("bestaetigt") != "1":
                raise KiAktionFehler("Bitte bestätigen, dass Sie Inhalt und Auswirkungen geprüft haben.")
            v = dienste.freigeben(v, request.user, kommentar)
            messages.success(request, f"{v.nummer} freigegeben. {v.ergebnis_text}")
        elif was == "ablehnen":
            dienste.ablehnen(v, request.user, kommentar)
            messages.info(request, f"{v.nummer} abgelehnt.")
        else:
            raise KiAktionFehler("Unbekannte Aktion.")
    except KiAktionFehler as exc:
        messages.error(request, str(exc))
    return redirect("ki_aktionen:detail", v.pk)


@recht_erforderlich(M)
def protokoll(request):
    darf_alle = dienste.darf_alle(request.user)
    qs = KiAktionsProtokoll.objects.all() if darf_alle else KiAktionsProtokoll.objects.filter(benutzer=request.user)
    q = (request.GET.get("q") or "").strip()
    aktion_filter = request.GET.get("aktion") or ""
    if q:
        qs = qs.filter(Q(vorschlag_nummer__icontains=q) | Q(benutzer_name__icontains=q) | Q(text__icontains=q))
    if aktion_filter in KiAktionsProtokoll.Aktion.values:
        qs = qs.filter(aktion=aktion_filter)
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    befunde = dienste.integritaet_pruefen() if darf_alle and request.GET.get("pruefen") else None
    return render(request, "ki_aktionen/protokoll.html", {
        **_kopf(request, "protokoll"), "seite": seite, "page_obj": seite, "q": q,
        "aktion_filter": aktion_filter, "aktion_auswahl": KiAktionsProtokoll.Aktion.choices, "befunde": befunde})
