"""Oberfläche Energie & Medien (P6 D6): Erfassungen, Erfassen (Menge, Zählerablesung, Berechnung), Aufteilen auf
Fertigungsaufträge, Storno, Auswertung, Medien, Messstellen und Protokoll. Rechte über das Modul „energie"
(siehe ``apps.py``)."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.performance import SEITENGROESSE
from apps.core.permissions import hat_recht, recht_erforderlich
from apps.produktion.models import Fertigungsauftrag

from . import services
from .forms import ARTEN, AufteilungForm, ErfassungForm, MediumForm, MessstelleForm, auftraege
from .models import EnergieFehler, Erfassung, Medium, Messstelle, Protokoll

MODUL = services.MODUL
E = Erfassung
STATUS_FILTER = {"GUELTIG": "Gültig", "STORNIERT": "Storniert", "alle": "Alle"}
SCHAETZ_FILTER = {"": "Gemessen und geschätzt", "ja": "Nur Schätzungen", "nein": "Nur gemessen"}
MANUELLE_ZEILEN = 5


def _rechte(user):
    return {"darf_anlegen": hat_recht(user, MODUL, "anlegen"), "darf_aendern": hat_recht(user, MODUL, "aendern"),
            "darf_stornieren": hat_recht(user, MODUL, "loeschen")}


def _id(wert):
    return int(wert) if str(wert or "").isdigit() else None


def _datum(wert, standard):
    try:
        return date.fromisoformat(wert) if wert else standard
    except ValueError:
        return standard


# ------------------------------------------------------------------ Erfassungen

@recht_erforderlich(MODUL)
def index(request):
    g = request.GET
    status = g.get("status", "GUELTIG")
    status = status if status in STATUS_FILTER else "GUELTIG"
    schaetzung = g.get("schaetzung", "")
    schaetzung = schaetzung if schaetzung in SCHAETZ_FILTER else ""
    suche = g.get("q", "").strip()
    filter_ids = {k: _id(g.get(k)) for k in ("medium", "auftrag", "arbeitsplatz", "anlage", "messstelle")}
    quelle = g.get("datenquelle", "")
    qs = Erfassung.objects.select_related("medium", "auftrag", "arbeitsplatz", "anlage", "messstelle", "quelle")
    if status != "alle":
        qs = qs.filter(status=status)
    if schaetzung:
        qs = qs.filter(geschaetzt=schaetzung == "ja")
    if quelle in E.Datenquelle.values:
        qs = qs.filter(datenquelle=quelle)
    for feld, wert in filter_ids.items():
        if wert:
            qs = qs.filter(**{f"{feld}_id": wert})
    if suche:
        qs = qs.filter(Q(nummer__icontains=suche) | Q(auftrag__nummer__icontains=suche)
                       | Q(arbeitsplatz__code__icontains=suche) | Q(anlage__inventarnummer__icontains=suche)
                       | Q(bemerkung__icontains=suche))
    seite = Paginator(qs.order_by("-bis", "-pk"), SEITENGROESSE).get_page(g.get("page"))
    parameter = g.copy()
    parameter.pop("page", None)
    return render(request, "energie/index.html", {
        "page_obj": seite, "status": status, "status_auswahl": STATUS_FILTER, "schaetzung": schaetzung,
        "schaetz_auswahl": SCHAETZ_FILTER, "suche": suche, "datenquelle": quelle,
        "datenquellen": E.Datenquelle.choices, "medien": Medium.objects.all(), "filter_ids": filter_ids,
        "parameter": parameter.urlencode(), "arten": ARTEN, **_rechte(request.user)})


@recht_erforderlich(MODUL, "anlegen")
def neu(request):
    art = request.GET.get("art", "menge")
    art = art if art in ARTEN else "menge"
    initial = {}
    for feld in ("auftrag", "arbeitsplatz", "anlage", "messstelle", "medium"):
        if _id(request.GET.get(feld)):
            initial[feld] = _id(request.GET.get(feld))
    form = ErfassungForm(request.POST or None, art=art, initial=initial)
    vorstand = None
    if art == "ablesung" and initial.get("messstelle"):
        ms = Messstelle.objects.filter(pk=initial["messstelle"]).first()
        vorstand = services.letzte_ablesung(ms) if ms else None
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            erf, hinweise = services.erfassen(
                request.user, medium=d.get("medium"), datenquelle=form.gewaehlte_quelle(), von=d.get("von"),
                bis=d["bis"], menge=d.get("menge"), auftrag=d.get("auftrag"), arbeitsplatz=d.get("arbeitsplatz"),
                anlage=d.get("anlage"), messstelle=d.get("messstelle"), zuordnung=d.get("zuordnung") or E.Zuordnung.DIREKT,
                geschaetzt=d.get("geschaetzt", False), schaetzgrundlage=d.get("schaetzgrundlage", ""),
                stand_alt=d.get("stand_alt"), stand_neu=d.get("stand_neu"), leistung_kw=d.get("leistung_kw"),
                laufzeit_h=d.get("laufzeit_h"), lastfaktor=d.get("lastfaktor"), bemerkung=d.get("bemerkung", ""))
        except EnergieFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Erfassung {erf.nummer} gespeichert: {services._zahl(erf.menge)} {erf.einheit}"
                                      f"{' (Schätzung)' if erf.geschaetzt else ''}.")
            for h in hinweise:
                messages.warning(request, h)
            return redirect("energie:detail", erf.pk)
    return render(request, "energie/erfassen.html", {"form": form, "art": art, "arten": ARTEN, "titel": ARTEN[art],
                                                     "vorstand": vorstand, **_rechte(request.user)})


@recht_erforderlich(MODUL)
def detail(request, pk):
    erf = get_object_or_404(Erfassung.objects.select_related(
        "medium", "auftrag", "auftrag__artikel", "arbeitsplatz", "anlage", "messstelle", "quelle", "erfasst_von",
        "storniert_von"), pk=pk)
    aufteilungen = list(erf.aufteilungen.select_related("auftrag").order_by("auftrag__nummer", "pk"))
    gueltig = [a for a in aufteilungen if a.status == E.Status.GUELTIG]
    summe = sum((a.menge for a in gueltig), Decimal(0))
    return render(request, "energie/detail.html", {
        "erf": erf, "aufteilungen": aufteilungen, "aufgeteilt": summe, "rest": erf.menge - summe,
        "aufteilbar_grund": services.aufteilbar(erf),
        "ueberschneidungen": services.ueberschneidungen(erf) if erf.status == E.Status.GUELTIG and not erf.quelle_id
        else [],
        "protokoll": erf.protokoll.select_related("benutzer")[:20], **_rechte(request.user)})


@require_POST
@recht_erforderlich(MODUL, "loeschen")
def stornieren(request, pk):
    erf = get_object_or_404(Erfassung, pk=pk)
    try:
        n = services.stornieren(erf, request.POST.get("grund", ""), request.user)
        messages.success(request, f"Erfassung {erf.nummer} storniert" + (f" (mit {n - 1} Aufteilungen)." if n > 1
                                                                         else "."))
    except EnergieFehler as exc:
        messages.error(request, str(exc))
    return redirect("energie:detail", erf.pk)


def _dezimal(wert):
    try:
        return Decimal(str(wert).replace(",", ".")) if str(wert or "").strip() else None
    except InvalidOperation:
        return None


@recht_erforderlich(MODUL, "anlegen")
def aufteilen(request, pk):
    erf = get_object_or_404(Erfassung.objects.select_related("medium", "arbeitsplatz", "anlage"), pk=pk)
    grund = services.aufteilbar(erf)
    if grund:
        messages.error(request, grund)
        return redirect("energie:detail", erf.pk)
    vorschlag = services.aufteilungsvorschlag(erf)
    form = AufteilungForm(request.POST or None, initial={"methode": E.Zuordnung.LAUFZEIT if vorschlag
                                                          else E.Zuordnung.MANUELL})
    if request.method == "POST" and form.is_valid():
        methode = form.cleaned_data["methode"]
        p = request.POST
        werte = []   # (auftrag_id, wert)
        for i in range(len(vorschlag)):
            werte.append((_id(p.get(f"v_auftrag_{i}")), _dezimal(p.get(f"v_wert_{i}"))))
        for i in range(MANUELLE_ZEILEN):
            werte.append((_id(p.get(f"m_auftrag_{i}")), _dezimal(p.get(f"m_wert_{i}"))))
        werte = [(a, w) for a, w in werte if a and w is not None and w > 0]
        fas = Fertigungsauftrag.objects.in_bulk([a for a, _ in werte])
        try:
            neu_erf = services.aufteilen(erf, methode, [(fas.get(a), w) for a, w in werte], request.user)
        except EnergieFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"{len(neu_erf)} Aufteilungen angelegt.")
            return redirect("energie:detail", erf.pk)
    rest = erf.menge - services.aufgeteilt(erf)
    return render(request, "energie/aufteilen.html", {
        "erf": erf, "form": form, "vorschlag": vorschlag, "rest": rest,
        "manuell": range(MANUELLE_ZEILEN), "auftraege": auftraege()[:500], **_rechte(request.user)})


# ------------------------------------------------------------------ Auswertung

@recht_erforderlich(MODUL)
def auswertung(request):
    heute = timezone.localdate()
    von = _datum(request.GET.get("von"), heute.replace(day=1) - timedelta(days=60))
    von = von.replace(day=1) if not request.GET.get("von") else von
    bis = _datum(request.GET.get("bis"), heute)
    fehler = ""
    if bis < von:
        von, bis, fehler = bis, von, "„Von“ lag nach „bis“ – Zeitraum vertauscht."
    if (bis - von).days > 3 * 366:
        von, fehler = bis - timedelta(days=3 * 366), "Zeitraum auf drei Jahre begrenzt."
    medium = Medium.objects.filter(pk=_id(request.GET.get("medium"))).first() if _id(request.GET.get("medium")) else None
    daten = services.auswertung(von, bis, medium)
    return render(request, "energie/auswertung.html", {
        "von": von, "bis": bis, "medium": medium, "medien": Medium.objects.all(), "fehler": fehler, **daten,
        **_rechte(request.user)})


# ------------------------------------------------------------------ Medien und Messstellen

@recht_erforderlich(MODUL)
def medien(request):
    qs = Medium.objects.annotate(n_erfassungen=Count("erfassungen", filter=Q(erfassungen__status="GUELTIG"),
                                                     distinct=True),
                                 n_messstellen=Count("messstellen", distinct=True))
    return render(request, "energie/medien.html", {"medien": qs, **_rechte(request.user)})


def _stammdaten_formular(request, form_klasse, instanz, speichern, ziel, titel):
    form = form_klasse(request.POST or None, instance=instanz)
    if request.method == "POST" and form.is_valid():
        try:
            speichern(form.save(commit=False), request.user)
        except EnergieFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Gespeichert.")
            return redirect(ziel)
    return render(request, "energie/formular.html", {"form": form, "titel": titel, "zurueck": ziel,
                                                     **_rechte(request.user)})


@recht_erforderlich(MODUL, "aendern")
def medium_bearbeiten(request, pk=None):
    medium = get_object_or_404(Medium, pk=pk) if pk else Medium()
    return _stammdaten_formular(request, MediumForm, medium, services.medium_speichern, "energie:medien",
                                f"Medium {medium.code} bearbeiten" if pk else "Neues Medium")


@recht_erforderlich(MODUL)
def messstellen(request):
    qs = (Messstelle.objects.select_related("medium", "arbeitsplatz", "anlage")
          .annotate(n_erfassungen=Count("erfassungen", filter=Q(erfassungen__status="GUELTIG"))))
    if request.GET.get("alle") != "1":
        qs = qs.filter(aktiv=True)
    seite = Paginator(qs.order_by("code"), SEITENGROESSE).get_page(request.GET.get("page"))
    return render(request, "energie/messstellen.html", {"page_obj": seite, "alle": request.GET.get("alle") == "1",
                                                        **_rechte(request.user)})


@recht_erforderlich(MODUL, "aendern")
def messstelle_bearbeiten(request, pk=None):
    ms = get_object_or_404(Messstelle, pk=pk) if pk else Messstelle()
    return _stammdaten_formular(request, MessstelleForm, ms, services.messstelle_speichern, "energie:messstellen",
                                f"Messstelle {ms.code} bearbeiten" if pk else "Neue Messstelle")


# ------------------------------------------------------------------ Protokoll

@recht_erforderlich(MODUL)
def protokoll(request):
    qs = Protokoll.objects.select_related("benutzer", "erfassung")
    aktion = request.GET.get("aktion", "")
    if aktion in Protokoll.Aktion.values:
        qs = qs.filter(aktion=aktion)
    seite = Paginator(qs, SEITENGROESSE).get_page(request.GET.get("page"))
    return render(request, "energie/protokoll.html", {
        "page_obj": seite, "aktion": aktion, "aktionen": Protokoll.Aktion.choices, **_rechte(request.user)})

