"""Oberfläche Stücklistenrevisionen & Änderungswesen (P5 E7): Übersicht, Änderungsanträge (Entwurf bearbeiten,
Beantragen, Freigeben/Ablehnen/Zurückweisen, Zurückziehen, PDF), Revisionen je Erzeugnis, Revisionsvergleich und
Änderungsprotokoll.

Rechte (Modul ``aenderungswesen``): lesen; anlegen bzw. aendern = Antrag anlegen, Entwurf bearbeiten, beantragen,
zurückziehen; freigeben = freigeben, ablehnen, zur Überarbeitung zurückgeben. Beantragen und Freigeben sind damit
getrennte Rechte; zusätzlich gilt das Vier-Augen-Prinzip (``ERP_ECO_VIER_AUGEN``)."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Max, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.stammdaten.models import Arbeitsplan, Artikel, Revisionsstatus, Stueckliste

from . import pdf, services
from .forms import ERZEUGNIS_ARTEN, AntragKopfForm, AntragNeuForm, ArbeitsgangForm, GrundForm, PositionForm
from .models import Aenderungsantrag, AenderungsProtokoll, ECOFehler

MODUL = "aenderungswesen"
AS = Aenderungsantrag.Status


def _darf_bearbeiten(user):
    return hat_recht(user, MODUL, "anlegen") or hat_recht(user, MODUL, "aendern")


def _nav(request, aktiv):
    u = request.user
    return {"aktiv": aktiv, "darf_anlegen": hat_recht(u, MODUL, "anlegen"), "darf_bearbeiten": _darf_bearbeiten(u),
            "darf_freigeben": hat_recht(u, MODUL, "freigeben")}


def _pruefe(request, aktion):
    if aktion == "bearbeiten":
        if not _darf_bearbeiten(request.user):
            raise PermissionDenied(f"Kein Recht „anlegen“ bzw. „aendern“ im Modul „{MODUL}“.")
    elif not hat_recht(request.user, MODUL, aktion):
        raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „{MODUL}“.")


def dashboard_hinweise(request):
    """Hinweise für die Startseite (über ``erp_modul['dashboard']``)."""
    if not hat_recht(request.user, MODUL):
        return []
    k = services.kennzahlen()
    h = []
    if k["beantragt"] and hat_recht(request.user, MODUL, "freigeben"):
        h.append({"stufe": "warning", "text": f"{k['beantragt']} Änderungsantrag/-anträge warten auf Freigabe.",
                  "url": reverse("aenderungswesen:liste") + "?status=BEANTRAGT"})
    return h


@recht_erforderlich(MODUL)
def index(request):
    heute = timezone.localdate()
    offen = (Aenderungsantrag.objects.filter(status__in=Aenderungsantrag.OFFENE_STATI)
             .select_related("artikel", "erstellt_von").order_by("-status", "-pk")[:20])
    kuenftig = sorted(
        [("Stückliste", r) for r in Stueckliste.objects.filter(status=Revisionsstatus.FREIGEGEBEN,
                                                                gueltig_ab__gt=heute).select_related("artikel")[:20]]
        + [("Arbeitsplan", r) for r in Arbeitsplan.objects.filter(status=Revisionsstatus.FREIGEGEBEN,
                                                                  gueltig_ab__gt=heute).select_related("artikel")[:20]],
        key=lambda e: (e[1].gueltig_ab, e[1].artikel.artikelnummer))
    letzte = (Aenderungsantrag.objects.filter(status__in=Aenderungsantrag.ENDSTATI).select_related("artikel")
              .order_by("-entschieden_am", "-pk")[:10])
    return render(request, "aenderungswesen/index.html", {
        **_nav(request, "index"), "k": services.kennzahlen(), "offen": offen, "kuenftig": kuenftig,
        "letzte": letzte})


@recht_erforderlich(MODUL)
def liste(request):
    f = {k: request.GET.get(k, "").strip() for k in ("status", "grund", "q")}
    qs = Aenderungsantrag.objects.select_related("artikel", "stueckliste_neu", "arbeitsplan_neu", "erstellt_von")
    if f["status"] in ("", "offen"):
        f["status"] = "offen"
        qs = qs.filter(status__in=Aenderungsantrag.OFFENE_STATI)
    elif f["status"] in AS.values:
        qs = qs.filter(status=f["status"])
    if f["grund"] in Aenderungsantrag.Grund.values:
        qs = qs.filter(grund=f["grund"])
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(titel__icontains=f["q"]) | Q(referenz__icontains=f["q"]) |
                       Q(artikel__artikelnummer__icontains=f["q"]) | Q(artikel__bezeichnung__icontains=f["q"]))
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "aenderungswesen/liste.html", {
        **_nav(request, "liste"), "page_obj": seite, "f": f, "stati": AS.choices,
        "gruende": Aenderungsantrag.Grund.choices})


@recht_erforderlich(MODUL, "anlegen")
def neu(request):
    initial = {"artikel": request.GET.get("artikel")} if request.GET.get("artikel", "").isdigit() else {}
    form = AntragNeuForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = dict(form.cleaned_data)
        try:
            a = services.antrag_anlegen(d.pop("artikel"), d.pop("titel"), stueckliste=d.pop("stueckliste"),
                                        arbeitsplan=d.pop("arbeitsplan"), benutzer=request.user, **d)
        except ECOFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Änderungsantrag {a.nummer} angelegt – bitte die neue Revision bearbeiten.")
            return redirect("aenderungswesen:detail", a.pk)
    return render(request, "aenderungswesen/formular.html", {
        **_nav(request, "liste"), "form": form, "titel": "Änderungsantrag anlegen",
        "zurueck": reverse("aenderungswesen:liste")})


AKTIONEN = {
    "kopf": "bearbeiten", "position": "bearbeiten", "position_entfernen": "bearbeiten", "arbeitsgang": "bearbeiten",
    "arbeitsgang_entfernen": "bearbeiten", "revision_ergaenzen": "bearbeiten", "revision_entfernen": "bearbeiten",
    "beantragen": "bearbeiten", "zurueckziehen": "bearbeiten",
    "freigeben": "freigeben", "ablehnen": "freigeben", "zurueckweisen": "freigeben",
}


def _int(wert):
    return int(wert) if str(wert or "").isdigit() else None


def _aktion_ausfuehren(request, a, aktion):
    """Führt eine POST-Aktion aus. Liefert (Meldung, Formulare-mit-Fehlern)."""
    p, u = request.POST, request.user
    if aktion == "kopf":
        form = AntragKopfForm(p, antrag=a)
        if not form.is_valid():
            return None, {"kopf_form": form}
        d = dict(form.cleaned_data)
        if "basismenge" in d and d["basismenge"] is None:
            d.pop("basismenge")
        services.antrag_bearbeiten(a, benutzer=u, **d)
        return "Antrag gespeichert.", {}
    if aktion == "position":
        form = PositionForm(p)
        if not form.is_valid():
            return None, {"pos_form": form}
        services.position_speichern(a, benutzer=u, **form.cleaned_data)
        return "Komponente gespeichert.", {}
    if aktion == "arbeitsgang":
        form = ArbeitsgangForm(p)
        if not form.is_valid():
            return None, {"ag_form": form}
        services.arbeitsgang_speichern(a, benutzer=u, **form.cleaned_data)
        return "Arbeitsgang gespeichert.", {}
    if aktion == "position_entfernen":
        services.position_entfernen(a, _int(p.get("pos_id")), benutzer=u)
        return "Komponente entfernt.", {}
    if aktion == "arbeitsgang_entfernen":
        services.arbeitsgang_entfernen(a, _int(p.get("ag_id")), benutzer=u)
        return "Arbeitsgang entfernt.", {}
    if aktion in ("revision_ergaenzen", "revision_entfernen"):
        getattr(services, aktion)(a, p.get("art", ""), benutzer=u)
        return "Antrag angepasst.", {}
    grund = (p.get("grund") or "").strip()
    if aktion == "beantragen":
        services.beantragen(a, benutzer=u, text=grund)
        return "Zur Freigabe beantragt.", {}
    if aktion == "freigeben":
        a, umgestellt = services.freigeben(a, benutzer=u, text=grund)
        return (f"Freigegeben – gültig ab {a.gueltig_ab:%d.%m.%Y}. "
                f"{len(umgestellt)} FA-Entwurf/-Entwürfe auf die neue Revision umgestellt."), {}
    if aktion == "ablehnen":
        services.ablehnen(a, benutzer=u, grund=grund)
        return "Änderungsantrag abgelehnt.", {}
    if aktion == "zurueckweisen":
        services.zurueckweisen(a, benutzer=u, grund=grund)
        return "Zur Überarbeitung zurückgegeben.", {}
    services.zurueckziehen(a, benutzer=u, grund=grund)
    return "Änderungsantrag zurückgezogen.", {}


def _antrag(pk):
    return get_object_or_404(Aenderungsantrag.objects.select_related(
        "artikel", "stueckliste_alt", "stueckliste_neu", "arbeitsplan_alt", "arbeitsplan_neu", "beantragt_von",
        "entschieden_von", "erstellt_von"), pk=pk)


@recht_erforderlich(MODUL)
def detail(request, pk):
    a = _antrag(pk)
    formulare = {}
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion not in AKTIONEN:
            raise Http404("Unbekannte Aktion.")
        _pruefe(request, AKTIONEN[aktion])
        try:
            meldung, formulare = _aktion_ausfuehren(request, a, aktion)
        except ECOFehler as exc:
            messages.error(request, str(exc))
            a = _antrag(pk)
        else:
            if meldung:
                messages.success(request, meldung)
                return redirect("aenderungswesen:detail", a.pk)
            messages.error(request, "Bitte die Eingaben prüfen.")
    pos_initial, ag_initial = {}, {}
    if a.bearbeitbar and a.stueckliste_neu_id and _int(request.GET.get("pos")):
        pos = a.stueckliste_neu.positionen.filter(pk=_int(request.GET.get("pos"))).first()
        if pos:
            pos_initial = {"pos_id": pos.pk, "position": pos.position, "komponente": pos.komponente_id,
                           "menge": pos.menge, "bemerkung": pos.bemerkung}
    if a.bearbeitbar and a.arbeitsplan_neu_id and _int(request.GET.get("ag")):
        ag = a.arbeitsplan_neu.arbeitsgaenge.filter(pk=_int(request.GET.get("ag"))).first()
        if ag:
            ag_initial = {"ag_id": ag.pk, "position": ag.position, "bezeichnung": ag.bezeichnung,
                          "arbeitsplatz": ag.arbeitsplatz_id, "ruestzeit_min": ag.ruestzeit_min,
                          "stueckzeit_min": ag.stueckzeit_min, "lohngruppe": ag.lohngruppe, "lohnart": ag.lohnart}
    from apps.produktion.models import Fertigungsauftrag
    fa_entwuerfe = (Fertigungsauftrag.objects.filter(artikel=a.artikel, status=Fertigungsauftrag.Status.ENTWURF)
                    .select_related("stueckliste", "arbeitsplan").order_by("starttermin", "termin", "pk")[:20])
    nav = _nav(request, "liste")
    u = request.user
    return render(request, "aenderungswesen/detail.html", {
        **nav, "a": a, "vergleiche": services.antrag_vergleiche(a),
        "kopf_form": formulare.get("kopf_form") or AntragKopfForm(antrag=a),
        "pos_form": formulare.get("pos_form") or PositionForm(initial=pos_initial),
        "ag_form": formulare.get("ag_form") or ArbeitsgangForm(initial=ag_initial),
        "positionen": (a.stueckliste_neu.positionen.select_related("komponente__einheit").order_by("position", "pk")
                       if a.stueckliste_neu_id else []),
        "arbeitsgaenge": (a.arbeitsplan_neu.arbeitsgaenge.select_related("arbeitsplatz").order_by("position", "pk")
                          if a.arbeitsplan_neu_id else []),
        "fa_entwuerfe": fa_entwuerfe, "editierbar": a.bearbeitbar and nav["darf_bearbeiten"],
        "eigener_antrag": bool(services.vier_augen_aktiv() and u.pk in {a.beantragt_von_id, a.erstellt_von_id}),
        "protokoll": a.protokoll.select_related("benutzer").order_by("-zeitpunkt", "-pk")[:100]})


@recht_erforderlich(MODUL)
def antrag_pdf(request, pk):
    a = _antrag(pk)
    antwort = HttpResponse(pdf.antrag_pdf(a), content_type="application/pdf")
    antwort["Content-Disposition"] = f'inline; filename="aenderungsantrag-{a.nummer}.pdf"'
    return antwort


# ------------------------------------------------------------------ Revisionen

@recht_erforderlich(MODUL)
def revisionen(request):
    """Erzeugnisse mit Stücklisten bzw. Arbeitsplänen und ihren Revisionsständen."""
    q = request.GET.get("q", "").strip()
    qs = (Artikel.objects.filter(art__in=ERZEUGNIS_ARTEN)
          .filter(Q(stuecklisten__isnull=False) | Q(arbeitsplaene__isnull=False)).distinct()
          .annotate(n_stl=Count("stuecklisten", distinct=True), n_ap=Count("arbeitsplaene", distinct=True),
                    v_stl=Max("stuecklisten__version"), v_ap=Max("arbeitsplaene__version"),
                    n_eco=Count("stuecklisten", filter=Q(stuecklisten__status__in=[
                        Revisionsstatus.FREIGEGEBEN, Revisionsstatus.ENTWURF]), distinct=True)
                    + Count("arbeitsplaene", filter=Q(arbeitsplaene__status__in=[
                        Revisionsstatus.FREIGEGEBEN, Revisionsstatus.ENTWURF]), distinct=True))
          .order_by("artikelnummer"))
    if q:
        qs = qs.filter(Q(artikelnummer__icontains=q) | Q(bezeichnung__icontains=q))
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "aenderungswesen/revisionen.html", {**_nav(request, "revisionen"), "page_obj": seite,
                                                               "q": q})


@recht_erforderlich(MODUL)
def artikel_revisionen(request, artikel_pk):
    artikel = get_object_or_404(Artikel, pk=artikel_pk)
    r = services.revisionen(artikel)
    offen = Aenderungsantrag.objects.filter(artikel=artikel, status__in=Aenderungsantrag.OFFENE_STATI).first()
    return render(request, "aenderungswesen/artikel_revisionen.html", {
        **_nav(request, "revisionen"), "artikel": artikel, "r": r, "offen": offen,
        "antraege": artikel.aenderungsantraege.order_by("-pk")[:50]})


def _revision(modell, wert):
    pk = _int(wert)
    return modell.objects.select_related("artikel").filter(pk=pk).first() if pk is not None else None


@recht_erforderlich(MODUL)
def vergleich(request):
    """Vergleich zweier Revisionen: ``?stueckliste_a=&stueckliste_b=`` oder ``?arbeitsplan_a=&arbeitsplan_b=``."""
    g = request.GET
    if g.get("arbeitsplan_a") or g.get("arbeitsplan_b"):
        art, modell = "arbeitsplan", Arbeitsplan
    else:
        art, modell = "stueckliste", Stueckliste
    a, b = _revision(modell, g.get(f"{art}_a")), _revision(modell, g.get(f"{art}_b"))
    probe = b or a
    erg, fehler = None, ""
    if a or b:
        try:
            erg = services.vergleich(a, b)
        except ECOFehler as exc:
            fehler = str(exc)
    auswahl = list(modell.objects.filter(artikel_id=probe.artikel_id).order_by("-version")) if probe else []
    return render(request, "aenderungswesen/vergleich.html", {
        **_nav(request, "revisionen"), "art": art, "rev_a": a, "rev_b": b, "erg": erg, "fehler": fehler,
        "auswahl": auswahl, "artikel": probe.artikel if probe else None})


@recht_erforderlich(MODUL)
def protokoll(request):
    aktion = request.GET.get("aktion", "")
    q = request.GET.get("q", "").strip()
    qs = AenderungsProtokoll.objects.select_related("antrag", "artikel", "benutzer")
    if aktion in AenderungsProtokoll.Aktion.values:
        qs = qs.filter(aktion=aktion)
    if q:
        qs = qs.filter(Q(bezug__icontains=q) | Q(text__icontains=q) | Q(artikel__artikelnummer__icontains=q))
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "aenderungswesen/protokoll.html", {
        **_nav(request, "protokoll"), "page_obj": seite, "aktion": aktion, "q": q,
        "aktionen": AenderungsProtokoll.Aktion.choices})
