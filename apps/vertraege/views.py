"""Oberfläche Vertragsverwaltung (P5 E9): Übersicht mit anstehenden Fristen, Vertragsliste, Anlage/Bearbeitung
(jede Änderung = neue Version), Detail mit Freigabe/Kündigung/Verlängerung/Beendigung, Fristen und DMS-Dokumenten,
Fristenkalender, Versionsvergleich, Vertragsarten, Protokoll und PDF-Vertragsblatt.

Rechte: lesen; anlegen = Vertrag anlegen, Dokumente; aendern = bearbeiten, Fristen, kündigen, verlängern, beenden,
Vertragsarten, Fristenprüfung; freigeben = freigeben; loeschen = Entwurf stornieren."""
import json
from datetime import date, timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.core.permissions import hat_recht, recht_erforderlich

from . import pdf, services
from .forms import (
    BeendenForm, DokumentUploadForm, DokumentVerknuepfenForm, FristForm, GrundForm, KuendigungForm,
    VerlaengerungForm, VertragForm, VertragsartForm,
)
from .models import Vertrag, Vertragsart, VertragDokument, VertragFehler, Vertragsfrist, Vertragstyp, VertragProtokoll

MODUL = "vertraege"
MAX_UPLOAD = 50 * 1024 * 1024


def _nav(request, aktiv):
    u = request.user
    return {"aktiv": aktiv, "darf_anlegen": hat_recht(u, MODUL, "anlegen"),
            "darf_aendern": hat_recht(u, MODUL, "aendern"), "darf_freigeben": hat_recht(u, MODUL, "freigeben"),
            "darf_loeschen": hat_recht(u, MODUL, "loeschen")}


def _pruefe(request, aktion):
    if not hat_recht(request.user, MODUL, aktion):
        raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „{MODUL}“.")


def dashboard_hinweise(request):
    """Hinweise für die Startseite (über ``erp_modul['dashboard']``)."""
    if not hat_recht(request.user, MODUL):
        return []
    k = services.kennzahlen(benutzer=request.user)
    h = []
    if k["fristen_ueberfaellig"]:
        h.append({"stufe": "danger", "text": f"{k['fristen_ueberfaellig']} Vertragsfrist(en) überfällig.",
                  "url": reverse("vertraege:kalender") + "?ansicht=faellig"})
    if k["fristen_bald"]:
        h.append({"stufe": "warning", "text": f"{k['fristen_bald']} Vertragsfrist(en) stehen an "
                                              "(Kündigung, Verlängerung, Wiedervorlage).",
                  "url": reverse("vertraege:kalender") + "?ansicht=faellig"})
    if k["entwurf"] and hat_recht(request.user, MODUL, "freigeben"):
        h.append({"stufe": "info", "text": f"{k['entwurf']} Vertragsentwurf/-entwürfe warten auf Freigabe.",
                  "url": reverse("vertraege:liste") + "?status=ENTWURF"})
    return h


@recht_erforderlich(MODUL)
def index(request):
    if request.method == "POST":
        _pruefe(request, "aendern")
        erg = services.fristen_pruefen(benutzer=request.user)
        messages.success(request, erg.meldung)
        return redirect("vertraege:index")
    heute = timezone.localdate()
    fristen = services.offene_fristen(heute, benutzer=request.user).select_related("vertrag__verantwortlich")[:25]
    sichtbar = services.sichtbare_vertraege(request.user)
    enden = (sichtbar.filter(status__in=Vertrag.LAUFENDE_STATI, ende__gte=heute,
                             ende__lte=heute + timedelta(days=90))
             .select_related("partner").order_by("ende", "pk")[:10])
    entwuerfe = sichtbar.filter(status=Vertrag.Status.ENTWURF).select_related("partner", "art")[:10]
    return render(request, "vertraege/index.html", {
        **_nav(request, "index"), "k": services.kennzahlen(heute, benutzer=request.user), "fristen": fristen,
        "enden": enden, "entwuerfe": entwuerfe, "heute": heute})


# ------------------------------------------------------------------ Verträge

@recht_erforderlich(MODUL)
def liste(request):
    f = {k: request.GET.get(k, "").strip() for k in ("status", "typ", "art", "q", "mein")}
    qs = services.sichtbare_vertraege(request.user).select_related("art", "partner", "verantwortlich")
    if f["status"] in ("", "laufend"):
        f["status"] = "laufend"
        qs = qs.exclude(status__in=Vertrag.ENDSTATI)
    elif f["status"] in Vertrag.Status.values:
        qs = qs.filter(status=f["status"])
    if f["typ"] in Vertragstyp.values:
        qs = qs.filter(typ=f["typ"])
    if f["art"].isdigit():
        qs = qs.filter(art_id=int(f["art"]))
    if f["mein"]:
        qs = qs.filter(verantwortlich=request.user)
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(titel__icontains=f["q"]) | Q(referenz__icontains=f["q"]) |
                       Q(partner__name__icontains=f["q"]) | Q(partner_text__icontains=f["q"]))
    seite = Paginator(qs.order_by("-erstellt_am", "-pk"), 50).get_page(request.GET.get("page"))
    return render(request, "vertraege/liste.html", {
        **_nav(request, "liste"), "page_obj": seite, "f": f, "stati": Vertrag.Status.choices,
        "typen": Vertragstyp.choices, "arten": Vertragsart.objects.all(), "heute": timezone.localdate()})


@recht_erforderlich(MODUL)
def bearbeiten(request, pk=None):
    v = get_object_or_404(services.sichtbare_vertraege(request.user), pk=pk) if pk else None
    _pruefe(request, "aendern" if v else "anlegen")
    if v and not v.bearbeitbar:
        messages.error(request, f"Vertrag ist {v.get_status_display().lower()} und kann nicht mehr geändert werden.")
        return redirect("vertraege:detail", v.pk)
    initial = {}
    if v is None:
        initial = {"verantwortlich": request.user.pk, "beginn": timezone.localdate()}
        if request.GET.get("partner", "").isdigit():
            initial["partner"] = int(request.GET["partner"])
        if request.GET.get("typ") in Vertragstyp.values:
            initial["typ"] = request.GET["typ"]
    form = VertragForm(request.POST or None, instance=Vertrag.objects.get(pk=v.pk) if v else None, initial=initial)
    anlass = request.POST.get("anlass", "").strip()[:200]
    if request.method == "POST" and form.is_valid():
        try:
            if v is None:
                v = services.vertrag_anlegen(benutzer=request.user, **form.cleaned_data)
                messages.success(request, f"Vertrag {v.nummer} als Entwurf angelegt.")
            else:
                daten = {k: form.cleaned_data[k] for k in form.changed_data
                         if k in services.STAMMFELDER or k == "gruppen"}
                alt = v.version
                v = services.vertrag_aendern(v, daten, benutzer=request.user, anlass=anlass)
                messages.success(request, f"Vertrag {v.nummer} gespeichert (Version {v.version})."
                                 if v.version != alt else "Keine Änderungen.")
        except VertragFehler as exc:
            form.add_error(None, str(exc))
        else:
            return redirect("vertraege:detail", v.pk)
    return render(request, "vertraege/formular.html", {
        **_nav(request, "liste"), "form": form, "vertrag": v, "anlass": anlass,
        "zurueck": reverse("vertraege:detail", args=[v.pk]) if v else reverse("vertraege:liste"),
        "titel": f"Vertrag {v.nummer} bearbeiten" if v else "Vertrag anlegen"})


AKTION_RECHT = {"freigeben": "freigeben", "kuendigen": "aendern", "verlaengern": "aendern", "beenden": "aendern",
                "stornieren": "loeschen", "frist_anlegen": "aendern", "frist_erledigen": "aendern",
                "dokument_hochladen": "anlegen", "dokument_verknuepfen": "anlegen", "dokument_entfernen": "aendern"}


def _formular(klasse, request, fehlertext):
    form = klasse(request.POST, request.FILES or None) if klasse is DokumentUploadForm else klasse(request.POST)
    if not form.is_valid():
        fehler = "; ".join(f"{form.fields[f].label if f in form.fields else ''}: {' '.join(e)}".lstrip(": ")
                           for f, e in form.errors.items())
        raise VertragFehler(f"{fehlertext} {fehler}".strip())
    return form.cleaned_data


def _aktion(request, v, aktion):
    u = request.user
    if aktion == "freigeben":
        services.freigeben(v, benutzer=u)
        return "Vertrag freigegeben – jetzt aktiv."
    if aktion == "kuendigen":
        d = _formular(KuendigungForm, request, "Bitte die Angaben zur Kündigung prüfen.")
        v = services.kuendigen(v, durch=d["durch"], am=d["am"], zum=d["zum"], grund=d["grund"], benutzer=u)
        return f"Kündigung erfasst – Vertrag endet zum {v.kuendigung_zum:%d.%m.%Y}."
    if aktion == "verlaengern":
        d = _formular(VerlaengerungForm, request, "Bitte die Verlängerung prüfen.")
        v = services.verlaengern(v, monate=d["monate"], benutzer=u)
        return f"Laufzeit verlängert bis {v.ende:%d.%m.%Y}."
    if aktion == "beenden":
        d = _formular(BeendenForm, request, "Bitte die Angaben prüfen.")
        v = services.beenden(v, datum=d["datum"], benutzer=u, grund=d["grund"])
        return f"Vertrag beendet zum {v.beendet_am:%d.%m.%Y}."
    if aktion == "stornieren":
        d = _formular(GrundForm, request, "Bitte einen Stornogrund angeben.")
        services.stornieren(v, d["grund"], benutzer=u)
        return f"Vertragsentwurf {v.nummer} storniert."
    if aktion == "frist_anlegen":
        d = _formular(FristForm, request, "Bitte die Angaben zur Frist prüfen.")
        f = services.frist_anlegen(v, benutzer=u, **d)
        return f"Frist {f.datum:%d.%m.%Y} angelegt."
    if aktion == "frist_erledigen":
        f = get_object_or_404(Vertragsfrist, pk=request.POST.get("frist"), vertrag=v)
        services.frist_erledigen(f, benutzer=u, bemerkung=request.POST.get("bemerkung", "").strip())
        return "Frist als erledigt markiert."
    if aktion == "dokument_hochladen":
        d = _formular(DokumentUploadForm, request, "Bitte eine Datei wählen.")
        datei = d["datei"]
        if datei.size > MAX_UPLOAD:
            raise VertragFehler("Die Datei ist größer als 50 MB.")
        vd = services.dokument_hochladen(v, datei.read(), datei.name, titel=d["titel"], benutzer=u)
        return f"Dokument {vd.dokument.nummer} im DMS abgelegt und verknüpft."
    if aktion == "dokument_verknuepfen":
        d = _formular(DokumentVerknuepfenForm, request, "Bitte die Dokumentnummer prüfen.")
        vd = services.dokument_verknuepfen(v, d["dokument"], benutzer=u, bemerkung=d["bemerkung"])
        return f"Dokument {vd.dokument.nummer} verknüpft."
    vd = get_object_or_404(VertragDokument.objects.select_related("dokument", "vertrag"),
                           pk=request.POST.get("verknuepfung"), vertrag=v)
    services.dokument_entfernen(vd, benutzer=u)
    return "Verknüpfung entfernt – das DMS-Dokument bleibt erhalten."


@recht_erforderlich(MODUL)
def detail(request, pk):
    v = get_object_or_404(services.sichtbare_vertraege(request.user).select_related(
        "art", "partner", "verantwortlich", "freigegeben_von", "erstellt_von"), pk=pk)
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion not in AKTION_RECHT:
            raise Http404("Unbekannte Aktion.")
        _pruefe(request, AKTION_RECHT[aktion])
        try:
            messages.success(request, _aktion(request, v, aktion))
        except VertragFehler as exc:
            messages.error(request, str(exc))
        return redirect(reverse("vertraege:detail", args=[v.pk]) + ("#fristen" if "frist" in aktion else ""))
    heute = timezone.localdate()
    termin = services.kuendigungstermin(v, heute) if v.status == Vertrag.Status.AKTIV else None
    fristen = list(v.fristen.select_related("erledigt_von").order_by("erledigt", "datum", "pk"))
    for f in fristen:
        f.ampel_heute = f.ampel(heute)
    return render(request, "vertraege/detail.html", {
        **_nav(request, "liste"), "v": v, "heute": heute, "termin": termin, "fristen": fristen,
        "dokumente": v.dokumente.select_related("dokument", "verknuepft_von"),
        "versionen": v.versionen.select_related("benutzer").order_by("-version"),
        "kette_fehler": services.versionen_pruefen(v),
        "protokoll": v.protokoll.select_related("benutzer").order_by("-zeitpunkt", "-pk")[:50],
        "kuendigung_form": KuendigungForm(auto_id="kue_%s"),
        "verlaengerung_form": VerlaengerungForm(auto_id="vl_%s"), "beenden_form": BeendenForm(auto_id="be_%s"),
        "grund_form": GrundForm(auto_id="st_%s"), "frist_form": FristForm(auto_id="fr_%s"),
        "upload_form": DokumentUploadForm(auto_id="up_%s"),
        "verknuepfen_form": DokumentVerknuepfenForm(auto_id="vk_%s")})


@recht_erforderlich(MODUL)
def version(request, pk, nr):
    v = get_object_or_404(services.sichtbare_vertraege(request.user), pk=pk)
    ver = get_object_or_404(v.versionen.select_related("benutzer"), version=nr)
    vorher = v.versionen.filter(version__lt=nr).order_by("-version").first()
    namen = {f.name: str(f.verbose_name) for f in Vertrag._meta.get_fields() if hasattr(f, "verbose_name")}
    unterschiede = [(namen.get(k, k), a, n) for k, a, n in services.vergleich(vorher, ver)] if vorher else []
    stand = [(namen.get(k, k), w) for k, w in sorted(json.loads(ver.inhalt).items())]
    return render(request, "vertraege/version.html", {
        **_nav(request, "liste"), "v": v, "ver": ver, "vorher": vorher, "unterschiede": unterschiede,
        "stand": stand})


@recht_erforderlich(MODUL)
def vertrag_pdf(request, pk):
    v = get_object_or_404(services.sichtbare_vertraege(request.user), pk=pk)
    antwort = HttpResponse(pdf.vertragsblatt_pdf(v), content_type="application/pdf")
    antwort["Content-Disposition"] = f'inline; filename="vertragsblatt-{v.nummer}.pdf"'
    return antwort


# ------------------------------------------------------------------ Fristenkalender

def _monat(text, heute):
    try:
        jahr, monat = (int(x) for x in text.split("-"))
        return date(jahr, monat, 1)
    except (ValueError, AttributeError):
        return heute.replace(day=1)


@recht_erforderlich(MODUL)
def kalender(request):
    heute = timezone.localdate()
    f = {k: request.GET.get(k, "").strip() for k in ("ansicht", "monat", "typ", "mein", "alle")}
    nur_offen = not f["alle"]
    verantwortlich = request.user if f["mein"] else None
    typ = f["typ"] if f["typ"] in Vertragstyp.values else ""
    start = _monat(f["monat"], heute)
    ende = services.monate_addieren(start, 3) - timedelta(days=1)
    if f["ansicht"] == "faellig":
        qs = services.offene_fristen(heute, benutzer=request.user).select_related("vertrag__verantwortlich")
        if verantwortlich is not None:
            qs = qs.filter(vertrag__verantwortlich=verantwortlich)
        if typ:
            qs = qs.filter(vertrag__typ=typ)
        ueberfaellig = []
    else:
        qs = services.kalender(start, ende, nur_offen=nur_offen, verantwortlich=verantwortlich, typ=typ,
                               benutzer=request.user)
        ueberfaellig = list(services.kalender(date(2000, 1, 1), heute - timedelta(days=1), nur_offen=True,
                                              verantwortlich=verantwortlich, typ=typ, benutzer=request.user)
                            .filter(vertrag__status__in=Vertrag.LAUFENDE_STATI)[:50]) \
            if start <= heute.replace(day=1) else []
    monate = {}
    for frist in qs[:500]:
        frist.ampel_heute = frist.ampel(heute)
        monate.setdefault(frist.datum.replace(day=1), []).append(frist)
    for frist in ueberfaellig:
        frist.ampel_heute = frist.ampel(heute)
    zurueck = services.monate_addieren(start, -3)
    weiter = services.monate_addieren(start, 3)
    return render(request, "vertraege/kalender.html", {
        **_nav(request, "kalender"), "f": f, "monate": sorted(monate.items()), "ueberfaellig": ueberfaellig,
        "start": start, "ende": ende, "zurueck": f"{zurueck:%Y-%m}", "weiter": f"{weiter:%Y-%m}",
        "typen": Vertragstyp.choices, "heute": heute})


# ------------------------------------------------------------------ Vertragsarten & Protokoll

@recht_erforderlich(MODUL)
def arten(request):
    qs = Vertragsart.objects.annotate(anzahl=Count("vertraege")).order_by("sortierung", "bezeichnung")
    return render(request, "vertraege/arten.html", {**_nav(request, "arten"), "arten": qs})


@recht_erforderlich(MODUL, "aendern")
def art_bearbeiten(request, pk=None):
    art = get_object_or_404(Vertragsart, pk=pk) if pk else None
    form = VertragsartForm(request.POST or None, instance=art)
    if request.method == "POST" and form.is_valid():
        art = form.save()
        services.protokollieren(VertragProtokoll.Aktion.GEAENDERT, f"Vertragsart {art.code} gespeichert",
                                benutzer=request.user)
        messages.success(request, f"Vertragsart „{art.bezeichnung}“ gespeichert.")
        return redirect("vertraege:arten")
    return render(request, "vertraege/formular.html", {
        **_nav(request, "arten"), "form": form, "zurueck": reverse("vertraege:arten"),
        "titel": f"Vertragsart {art.code} bearbeiten" if art else "Vertragsart anlegen"})


@recht_erforderlich(MODUL)
def protokoll(request):
    qs = VertragProtokoll.objects.select_related("benutzer", "vertrag").filter(
        Q(vertrag__isnull=True) | services.sichtbar_q(request.user, "vertrag__"))
    aktion = request.GET.get("aktion", "")
    if aktion in VertragProtokoll.Aktion.values:
        qs = qs.filter(aktion=aktion)
    seite = Paginator(qs.order_by("-zeitpunkt", "-pk"), 50).get_page(request.GET.get("page"))
    return render(request, "vertraege/protokoll.html", {**_nav(request, "protokoll"), "page_obj": seite,
                                                        "aktion": aktion, "aktionen": VertragProtokoll.Aktion.choices})
