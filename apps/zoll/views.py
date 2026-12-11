"""Oberfläche Zoll (P5 C1): Zollsätze (Liste, Erfassung, Beenden/Korrigieren, CSV-Import, Satzprüfung) und
Einfuhr-Referenzkalkulation (frei, aus Artikel oder aus Bestellung; Vorschau → unveränderbar speichern)."""
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.einkauf.models import Bestellung, BestellPosition
from apps.stammdaten.models import Artikel

from . import services
from .forms import BeendenForm, ImportForm, KalkulationKopfForm, PositionFormSet, ZollsatzForm
from .models import REFERENZ_HINWEIS, Einfuhrkalkulation, ZollFehler, Zollsatz

STAMM, EINKAUF = "stammdaten", "einkauf"


def _nav(request, aktiv):
    u = request.user
    return {"aktiv": aktiv, "darf_saetze": hat_recht(u, STAMM), "darf_pflegen": hat_recht(u, STAMM, "aendern"),
            "darf_kalkulation": hat_recht(u, EINKAUF), "darf_kalkulieren": hat_recht(u, EINKAUF, "anlegen")}


@recht_erforderlich(STAMM)
def index(request):
    return redirect("zoll:saetze")


# ================================================================== Zollsätze

@recht_erforderlich(STAMM)
def saetze(request):
    t = services.heute()
    f = {k: request.GET.get(k, "").strip() for k in ("q", "land", "status")}
    f["status"] = f["status"] or "gueltig"
    qs = Zollsatz.objects.all()
    if f["q"]:
        qs = qs.filter(Q(warennummer__startswith=f["q"].replace(" ", "")) | Q(quelle__icontains=f["q"])
                       | Q(bemerkung__icontains=f["q"]))
    if f["land"]:
        qs = qs.filter(ursprungsland=f["land"].upper() if f["land"] != "-" else "")
    aktuell = Q(gueltig_ab__lte=t) & (Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=t))
    if f["status"] == "gueltig":
        qs = qs.filter(aktuell)
    elif f["status"] == "geplant":
        qs = qs.filter(gueltig_ab__gt=t)
    elif f["status"] == "abgelaufen":
        qs = qs.filter(gueltig_bis__lt=t)
    seite = Paginator(qs.order_by("warennummer", "ursprungsland", "-gueltig_ab"), 50).get_page(request.GET.get("page"))
    for s in seite:
        s.status_text = services.status(s, t)
    # Satzprüfung: welcher Satz gilt für eine Zolltarifnummer/Land/Stichtag?
    pruefung = None
    if request.GET.get("pruefen_nummer"):
        nummer, land = request.GET["pruefen_nummer"], request.GET.get("pruefen_land", "")
        try:
            stichtag = services._datum(request.GET.get("pruefen_stichtag"), "Stichtag") or t
            pruefung = {"nummer": nummer, "land": land.upper(), "stichtag": stichtag,
                        "satz": services.satz_finden(nummer, land, stichtag)}
        except ZollFehler as exc:
            messages.error(request, str(exc))
    return render(request, "zoll/saetze.html", {**_nav(request, "saetze"), "page_obj": seite, "f": f,
                                                "pruefung": pruefung, "heute": t})


@recht_erforderlich(STAMM, "aendern")
def satz_neu(request):
    form = ZollsatzForm(request.POST or None, initial={"gueltig_ab": services.heute(), "eust_satz": 19})
    if request.method == "POST" and form.is_valid():
        try:
            satz = services.satz_anlegen(form.cleaned_data, request.user)
        except ZollFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Zollsatz {satz.warennummer} angelegt.")
            return redirect("zoll:satz_detail", satz.pk)
    return render(request, "zoll/satz_formular.html", {**_nav(request, "saetze"), "form": form,
                                                       "titel": "Neuer Zollsatz"})


@recht_erforderlich(STAMM)
def satz_detail(request, pk):
    satz = get_object_or_404(Zollsatz.objects.select_related("erfasst_von"), pk=pk)
    t = services.heute()
    aenderbar = services.satz_aenderbar(satz, t)
    beenden_form = BeendenForm(initial={"gueltig_bis": t})
    korrektur_form = ZollsatzForm(instance=satz) if aenderbar else None
    if request.method == "POST":
        if not hat_recht(request.user, STAMM, "aendern"):
            raise PermissionDenied("Kein Recht „aendern“ im Modul „stammdaten“.")
        aktion = request.POST.get("aktion")
        try:
            if aktion == "beenden":
                beenden_form = BeendenForm(request.POST)
                if beenden_form.is_valid():
                    services.satz_beenden(satz, beenden_form.cleaned_data["gueltig_bis"])
                    messages.success(request, "Gültigkeit beendet.")
                    return redirect("zoll:satz_detail", satz.pk)
            elif aktion == "korrigieren" and aenderbar:
                korrektur_form = ZollsatzForm(request.POST, instance=satz)
                if korrektur_form.is_valid():
                    if korrektur_form.cleaned_data["gueltig_ab"] <= t:
                        korrektur_form.add_error("gueltig_ab", "Ein korrigierter Satz muss in der Zukunft beginnen.")
                    else:
                        korrektur_form.save()
                        messages.success(request, "Noch nicht wirksamer Satz korrigiert.")
                        return redirect("zoll:satz_detail", satz.pk)
            elif aktion == "loeschen":
                if not hat_recht(request.user, STAMM, "loeschen"):
                    raise PermissionDenied("Kein Recht „loeschen“ im Modul „stammdaten“.")
                services.satz_loeschen(satz, t)
                messages.success(request, "Noch nicht wirksamer Satz gelöscht.")
                return redirect("zoll:saetze")
        except ZollFehler as exc:
            messages.error(request, str(exc))
    verlauf = Zollsatz.objects.filter(warennummer=satz.warennummer,
                                      ursprungsland=satz.ursprungsland).order_by("-gueltig_ab")
    return render(request, "zoll/satz_detail.html", {
        **_nav(request, "saetze"), "satz": satz, "status": services.status(satz, t), "aenderbar": aenderbar,
        "beenden_form": beenden_form, "korrektur_form": korrektur_form, "verlauf": verlauf,
        "darf_loeschen": hat_recht(request.user, STAMM, "loeschen"),
        "beendbar": not (satz.gueltig_bis and satz.gueltig_bis < t) and not aenderbar,
        "fruehestens": t - timedelta(days=1)})


@recht_erforderlich(STAMM, "aendern")
def satz_import(request):
    form = ImportForm(request.POST or None, request.FILES or None)
    ergebnis = None
    if request.method == "POST" and form.is_valid():
        datei = form.cleaned_data["datei"]
        if datei.size > 5 * 1024 * 1024:
            form.add_error("datei", "Die Datei ist größer als 5 MB.")
        else:
            ergebnis = services.csv_importieren(datei.read(), request.user, form.cleaned_data["nur_pruefen"])
            if not ergebnis.nur_pruefen and ergebnis.importiert:
                messages.success(request, f"{ergebnis.importiert} Zollsätze importiert.")
    return render(request, "zoll/import.html", {**_nav(request, "saetze"), "form": form, "ergebnis": ergebnis})


@recht_erforderlich(STAMM)
def vorlage(request):
    antwort = HttpResponse(services.vorlage_csv(), content_type="text/csv; charset=utf-8")
    antwort["Content-Disposition"] = 'attachment; filename="zollsaetze_vorlage.csv"'
    return antwort


# ================================================================== Einfuhrkalkulation

@recht_erforderlich(EINKAUF)
def kalkulationen(request):
    qs = Einfuhrkalkulation.objects.select_related("bestellung", "lieferant", "erstellt_von")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(bezeichnung__icontains=q) | Q(bestellung__nummer__icontains=q)
                       | Q(lieferant__name__icontains=q) | Q(positionen__artikel__artikelnummer__icontains=q)).distinct()
    if request.GET.get("bestellung", "").isdigit():
        qs = qs.filter(bestellung_id=request.GET["bestellung"])
    seite = Paginator(qs.order_by("-erstellt_am", "-pk"), 50).get_page(request.GET.get("page"))
    return render(request, "zoll/kalkulationen.html", {**_nav(request, "kalkulationen"), "page_obj": seite, "q": q})


def _eingaben(formset):
    zeilen = [f.cleaned_data for f in formset if f.cleaned_data
              and (f.cleaned_data.get("menge") or f.cleaned_data.get("warenwert") or f.cleaned_data.get("bezeichnung"))]
    artikel = Artikel.objects.in_bulk([z["artikel"] for z in zeilen if z.get("artikel")])
    bestpos = BestellPosition.objects.in_bulk([z["bestellposition"] for z in zeilen if z.get("bestellposition")])
    eingaben, fehler = [], []
    for i, z in enumerate(zeilen, start=1):
        if not z.get("menge") or z.get("warenwert") is None:
            fehler.append(f"Zeile {i}: Menge und Warenwert angeben.")
            continue
        a = artikel.get(z.get("artikel"))
        eingaben.append(services.PosEingabe(
            bezeichnung=z.get("bezeichnung") or (f"{a.artikelnummer} {a.bezeichnung}" if a else f"Position {i}"),
            menge=z["menge"], warenwert=z["warenwert"], artikel=a, bestellposition=bestpos.get(z.get("bestellposition")),
            warennummer=(z.get("warennummer") or "").replace(" ", ""), ursprungsland=(z.get("ursprungsland") or "").upper(),
            praeferenzberechtigt=z.get("praeferenzberechtigt", False), bruttogewicht_kg=z.get("bruttogewicht_kg"),
            zollsatz_manuell=z.get("zollsatz_manuell")))
    if fehler:
        raise ZollFehler(" ".join(fehler))
    return eingaben


def _initial_zeilen(bestellung, artikel):
    if bestellung:
        quelle = services.eingaben_aus_bestellung(bestellung)
    elif artikel:
        quelle = [services.eingabe_aus_artikel(artikel, 1, artikel.einkaufspreis)]
    else:
        return [{} for _ in range(3)]
    return [{"artikel": e.artikel.pk if e.artikel else None,
             "bestellposition": e.bestellposition.pk if e.bestellposition else None,
             "bezeichnung": e.bezeichnung, "menge": e.menge, "warenwert": e.warenwert.quantize(Decimal("0.01")),
             "warennummer": e.warennummer, "ursprungsland": e.ursprungsland,
             "praeferenzberechtigt": e.praeferenzberechtigt, "bruttogewicht_kg": e.bruttogewicht_kg} for e in quelle]


@recht_erforderlich(EINKAUF)
def kalkulation_neu(request):
    bestellung = artikel = None
    quelle = request.POST if request.method == "POST" else request.GET
    if str(quelle.get("bestellung", "")).isdigit():
        bestellung = get_object_or_404(Bestellung.objects.select_related("lieferant"), pk=quelle["bestellung"])
    elif str(quelle.get("artikel", "")).isdigit():
        artikel = get_object_or_404(Artikel, pk=quelle["artikel"])
    kopf_initial = {"stichtag": services.heute(), "waehrung": "EUR", "kurs": 1, "fracht_grenze": 0,
                    "versicherung": 0, "fracht_inland": 0, "nebenkosten": 0,
                    "bezeichnung": (f"Bestellung {bestellung.nummer or bestellung.pk}" if bestellung
                                    else str(artikel) if artikel else "")}
    kopf = KalkulationKopfForm(request.POST or None, initial=kopf_initial)
    formset = PositionFormSet(request.POST or None, initial=None if request.method == "POST"
                              else _initial_zeilen(bestellung, artikel), prefix="pos")
    ergebnis = None
    if request.method == "POST" and kopf.is_valid() and formset.is_valid():
        k = kopf.cleaned_data
        parameter = {key: k[key] for key in ("fracht_grenze", "versicherung", "fracht_inland", "nebenkosten", "kurs",
                                             "aufteilung", "stichtag")}
        try:
            eingaben = _eingaben(formset)
            if request.POST.get("aktion") == "speichern":
                if not hat_recht(request.user, EINKAUF, "anlegen"):
                    raise PermissionDenied("Kein Recht „anlegen“ im Modul „einkauf“.")
                kalk = services.kalkulation_speichern(
                    eingaben, benutzer=request.user, bestellung=bestellung, bezeichnung=k["bezeichnung"],
                    bemerkung=k["bemerkung"], waehrung=k["waehrung"], **parameter)
                messages.success(request, f"{kalk.nummer} gespeichert (Referenzwert, kein Zollbescheid).")
                return redirect("zoll:kalkulation_detail", kalk.pk)
            ergebnis = services.berechnen(eingaben, lieferant=bestellung.lieferant if bestellung else None,
                                          **parameter)
        except ZollFehler as exc:
            messages.error(request, str(exc))
    return render(request, "zoll/kalkulation_neu.html", {
        **_nav(request, "kalkulationen"), "kopf": kopf, "formset": formset, "ergebnis": ergebnis,
        "bestellung": bestellung, "artikel": artikel, "hinweis": REFERENZ_HINWEIS})


@recht_erforderlich(EINKAUF)
def kalkulation_detail(request, pk):
    kalk = get_object_or_404(Einfuhrkalkulation.objects.select_related("bestellung", "lieferant", "erstellt_von"),
                             pk=pk)
    return render(request, "zoll/kalkulation_detail.html", {
        **_nav(request, "kalkulationen"), "k": kalk,
        "positionen": kalk.positionen.select_related("artikel", "zollsatz")})

