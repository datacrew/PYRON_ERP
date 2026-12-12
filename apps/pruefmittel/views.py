"""Oberfläche Prüfmittel & QS-Dokumentation (P5 E6): Übersicht mit Fälligkeiten, Prüfmittel (Kalibrieren, Sperren,
Ausmustern), Kalibriernachweise, 8D-Reports (D1–D8, Abschluss), Erstmusterprüfberichte (Merkmale, Entscheidung),
PDF-Berichte und Protokoll. Rechte: lesen; anlegen = Kalibrierung/8D/EMPB anlegen; aendern = pflegen, Stufen;
freigeben = 8D abschließen, EMPB entscheiden, sperren/entsperren; loeschen = ausmustern, stornieren."""
from datetime import timedelta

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
    AchtDForm, AchtDNeuForm, EmpbForm, EntscheidungForm, GrundForm, KalibrierForm, MerkmalForm, PruefmittelForm,
)
from .models import AchtDReport, EmpbMerkmal, Erstmusterbericht, Kalibrierung, PMFehler, PMProtokoll, Pruefmittel

MODUL = "pruefmittel"


def _nav(request, aktiv):
    u = request.user
    return {"aktiv": aktiv, "darf_anlegen": hat_recht(u, MODUL, "anlegen"),
            "darf_aendern": hat_recht(u, MODUL, "aendern"), "darf_freigeben": hat_recht(u, MODUL, "freigeben"),
            "darf_loeschen": hat_recht(u, MODUL, "loeschen")}


def _pruefe(request, aktion):
    if not hat_recht(request.user, MODUL, aktion):
        raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „{MODUL}“.")


def _pdf_antwort(inhalt, dateiname):
    antwort = HttpResponse(inhalt, content_type="application/pdf")
    antwort["Content-Disposition"] = f'inline; filename="{dateiname}"'
    return antwort


def dashboard_hinweise(request):
    """Hinweise für die Startseite (über ``erp_modul['dashboard']``)."""
    if not hat_recht(request.user, MODUL):
        return []
    k = services.kennzahlen()
    h = []
    if k["ueberfaellig"]:
        h.append({"stufe": "danger", "text": f"{k['ueberfaellig']} Prüfmittel mit überfälliger Kalibrierung.",
                  "url": reverse("pruefmittel:liste") + "?filter=ueberfaellig"})
    if k["bald"]:
        h.append({"stufe": "warning", "text": f"{k['bald']} Prüfmittel bald zur Kalibrierung fällig.",
                  "url": reverse("pruefmittel:liste") + "?filter=bald"})
    if k["achtd_ueberfaellig"]:
        h.append({"stufe": "warning", "text": f"{k['achtd_ueberfaellig']} 8D-Report(s) über dem Zieltermin.",
                  "url": reverse("pruefmittel:achtd_liste")})
    return h


@recht_erforderlich(MODUL)
def index(request):
    if request.method == "POST":
        _pruefe(request, "aendern")
        erg = services.faelligkeiten_pruefen(benutzer=request.user)
        messages.success(request, erg.meldung)
        return redirect("pruefmittel:index")
    heute = timezone.localdate()
    faellig = (Pruefmittel.objects.filter(status__in=[Pruefmittel.Status.AKTIV, Pruefmittel.Status.GESPERRT])
               .filter(Q(naechste_faelligkeit__isnull=True) | Q(naechste_faelligkeit__lte=heute + timedelta(days=60))
                       | Q(status=Pruefmittel.Status.GESPERRT))
               .select_related("verantwortlich").order_by("naechste_faelligkeit", "nummer")[:25])
    achtd = (AchtDReport.objects.filter(status__in=AchtDReport.OFFENE_STATI).select_related("partner")
             .order_by("zieltermin", "pk")[:10])
    empb = (Erstmusterbericht.objects.filter(status=Erstmusterbericht.Status.OFFEN).select_related("artikel")
            .annotate(offen=Count("merkmale", filter=Q(merkmale__ergebnis=EmpbMerkmal.Ergebnis.OFFEN)))[:10])
    return render(request, "pruefmittel/index.html", {**_nav(request, "index"), "k": services.kennzahlen(heute),
                                                      "faellig": faellig, "achtd": achtd, "empb": empb,
                                                      "heute": heute})


# ------------------------------------------------------------------ Prüfmittel

@recht_erforderlich(MODUL)
def liste(request):
    heute = timezone.localdate()
    f = {k: request.GET.get(k, "").strip() for k in ("filter", "art", "q")}
    qs = Pruefmittel.objects.select_related("verantwortlich")
    if f["filter"] in ("", "aktiv"):
        qs = qs.exclude(status=Pruefmittel.Status.AUSGEMUSTERT)
    elif f["filter"] == "ueberfaellig":
        qs = qs.filter(status=Pruefmittel.Status.AKTIV).filter(
            Q(naechste_faelligkeit__isnull=True) | Q(naechste_faelligkeit__lt=heute))
    elif f["filter"] == "bald":
        qs = qs.filter(status=Pruefmittel.Status.AKTIV, naechste_faelligkeit__gte=heute,
                       naechste_faelligkeit__lte=heute + timedelta(days=90))
    elif f["filter"] in Pruefmittel.Status.values:
        qs = qs.filter(status=f["filter"])
    if f["art"] in Pruefmittel.Art.values:
        qs = qs.filter(art=f["art"])
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(bezeichnung__icontains=f["q"]) |
                       Q(seriennummer__icontains=f["q"]) | Q(standort__icontains=f["q"]))
    if f["filter"] == "bald":
        qs = [pm for pm in qs.order_by("naechste_faelligkeit") if pm.ampel(heute) == "bald"]
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "pruefmittel/liste.html", {
        **_nav(request, "liste"), "page_obj": seite, "f": f, "arten": Pruefmittel.Art.choices,
        "stati": Pruefmittel.Status.choices, "heute": heute})


@recht_erforderlich(MODUL, "aendern")
def bearbeiten(request, pk=None):
    pm = get_object_or_404(Pruefmittel, pk=pk) if pk else None
    if pm and pm.status == Pruefmittel.Status.AUSGEMUSTERT:
        messages.error(request, "Ausgemusterte Prüfmittel können nicht mehr geändert werden.")
        return redirect("pruefmittel:detail", pm.pk)
    form = PruefmittelForm(request.POST or None, instance=pm)
    if request.method == "POST" and form.is_valid():
        try:
            if pm is None:
                pm = services.pruefmittel_anlegen(benutzer=request.user, **form.cleaned_data)
            else:
                form.save()
                services.pruefmittel_geaendert(pm, form.changed_data, benutzer=request.user)
        except PMFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Prüfmittel {pm.nummer} gespeichert.")
            return redirect("pruefmittel:detail", pm.pk)
    return render(request, "pruefmittel/formular.html", {
        **_nav(request, "liste"), "form": form, "zurueck": reverse("pruefmittel:liste"),
        "titel": f"Prüfmittel {pm.nummer} bearbeiten" if pm else "Prüfmittel anlegen"})


PM_AKTION = {"kalibrieren": "anlegen", "sperren": "freigeben", "entsperren": "freigeben", "ausmustern": "loeschen"}


@recht_erforderlich(MODUL)
def detail(request, pk):
    pm = get_object_or_404(Pruefmittel.objects.select_related("verantwortlich"), pk=pk)
    kal_form, grund_form = KalibrierForm(), GrundForm()
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion not in PM_AKTION:
            raise Http404("Unbekannte Aktion.")
        _pruefe(request, PM_AKTION[aktion])
        try:
            if aktion == "kalibrieren":
                kal_form = KalibrierForm(request.POST)
                if not kal_form.is_valid():
                    raise PMFehler("Bitte die Angaben zur Kalibrierung prüfen.")
                k = services.kalibrieren(pm, benutzer=request.user, **kal_form.cleaned_data)
                if k.bestanden:
                    messages.success(request, f"Kalibriernachweis {k.nummer} erfasst – nächste Fälligkeit "
                                              f"{k.naechste_faelligkeit:%d.%m.%Y}.")
                else:
                    messages.warning(request, f"Kalibriernachweis {k.nummer} „nicht i. O.“ – Prüfmittel gesperrt.")
            elif aktion == "entsperren":
                services.entsperren(pm, benutzer=request.user)
                messages.success(request, "Sperre aufgehoben.")
            else:
                grund_form = GrundForm(request.POST)
                if not grund_form.is_valid():
                    raise PMFehler("Bitte einen Grund angeben.")
                getattr(services, aktion)(pm, grund_form.cleaned_data["grund"], benutzer=request.user)
                messages.success(request, "Prüfmittel gesperrt." if aktion == "sperren" else "Prüfmittel ausgemustert.")
            return redirect("pruefmittel:detail", pm.pk)
        except PMFehler as exc:
            messages.error(request, str(exc))
            pm.refresh_from_db()
    return render(request, "pruefmittel/detail.html", {
        **_nav(request, "liste"), "pm": pm, "ampel": pm.ampel(), "kal_form": kal_form, "grund_form": grund_form,
        "kalibrierungen": pm.kalibrierungen.select_related("benutzer"),
        "merkmale": pm.merkmale.select_related("bericht__artikel").order_by("-bericht__pruef_datum", "-pk")[:20],
        "protokoll": pm.protokoll.select_related("benutzer").order_by("-zeitpunkt", "-pk")[:50]})


@recht_erforderlich(MODUL)
def kalibrierungen(request):
    f = {k: request.GET.get(k, "").strip() for k in ("ergebnis", "q")}
    qs = Kalibrierung.objects.select_related("pruefmittel", "benutzer")
    if f["ergebnis"] in Kalibrierung.Ergebnis.values:
        qs = qs.filter(ergebnis=f["ergebnis"])
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(pruefmittel__nummer__icontains=f["q"]) |
                       Q(pruefmittel__bezeichnung__icontains=f["q"]) | Q(zertifikat_nr__icontains=f["q"]))
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "pruefmittel/kalibrierungen.html", {
        **_nav(request, "kalibrierungen"), "page_obj": seite, "f": f, "ergebnisse": Kalibrierung.Ergebnis.choices})


@recht_erforderlich(MODUL)
def kalibrierung_pdf(request, pk):
    k = get_object_or_404(Kalibrierung, pk=pk)
    return _pdf_antwort(pdf.kalibrierung_pdf(k), f"kalibriernachweis-{k.nummer}.pdf")


# ------------------------------------------------------------------ 8D-Report

@recht_erforderlich(MODUL)
def achtd_liste(request):
    f = {k: request.GET.get(k, "").strip() for k in ("status", "art", "q")}
    qs = AchtDReport.objects.select_related("partner", "artikel", "teamleiter", "abweichung", "rueckgabe")
    if f["status"] in ("", "offen"):
        f["status"] = "offen"
        qs = qs.filter(status__in=AchtDReport.OFFENE_STATI)
    elif f["status"] in AchtDReport.Status.values:
        qs = qs.filter(status=f["status"])
    if f["art"] in AchtDReport.Art.values:
        qs = qs.filter(art=f["art"])
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(titel__icontains=f["q"]) | Q(referenz__icontains=f["q"]) |
                       Q(partner__name__icontains=f["q"]))
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "pruefmittel/achtd_liste.html", {
        **_nav(request, "achtd"), "page_obj": seite, "f": f, "stati": AchtDReport.Status.choices,
        "arten": AchtDReport.Art.choices, "heute": timezone.localdate()})


@recht_erforderlich(MODUL, "anlegen")
def achtd_neu(request):
    initial = {k: request.GET.get(k) for k in ("abweichung", "rueckgabe") if request.GET.get(k, "").isdigit()}
    form = AchtDNeuForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = dict(form.cleaned_data)
        try:
            r = services.achtd_anlegen(benutzer=request.user, abweichung=d.pop("abweichung"),
                                       rueckgabe=d.pop("rueckgabe"), **d)
        except PMFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"8D-Report {r.nummer} angelegt.")
            return redirect("pruefmittel:achtd_detail", r.pk)
    return render(request, "pruefmittel/formular.html", {**_nav(request, "achtd"), "form": form,
                                                         "titel": "8D-Report anlegen",
                                                         "zurueck": reverse("pruefmittel:achtd_liste")})


ACHTD_AKTION = {"speichern": "aendern", "weiter": "aendern", "zurueck": "aendern", "abschliessen": "freigeben",
                "stornieren": "loeschen"}


@recht_erforderlich(MODUL)
def achtd_detail(request, pk):
    r = get_object_or_404(AchtDReport.objects.select_related(
        "partner", "artikel", "teamleiter", "abweichung", "rueckgabe", "abgeschlossen_von", "erstellt_von"), pk=pk)
    form, grund_form = AchtDForm(instance=r), GrundForm()
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion not in ACHTD_AKTION:
            raise Http404("Unbekannte Aktion.")
        _pruefe(request, ACHTD_AKTION[aktion])
        try:
            if (aktion in ("speichern", "weiter", "abschliessen") and "titel" in request.POST
                    and hat_recht(request.user, MODUL, "aendern")):
                form = AchtDForm(request.POST, instance=AchtDReport.objects.get(pk=r.pk))
                if not form.is_valid():
                    raise PMFehler("Bitte die Eingaben prüfen.")
                services.achtd_bearbeiten(r, {k: form.cleaned_data[k] for k in form.changed_data},
                                          benutzer=request.user)
            if aktion == "speichern":
                messages.success(request, "Gespeichert.")
            elif aktion == "weiter":
                r = services.achtd_weiter(r, benutzer=request.user)
                messages.success(request, f"Weiter zu {r.get_status_display()}.")
            elif aktion == "zurueck":
                r = services.achtd_zurueck(r, benutzer=request.user)
                messages.success(request, f"Zurück zu {r.get_status_display()}.")
            elif aktion == "abschliessen":
                services.achtd_abschliessen(r, benutzer=request.user)
                messages.success(request, "8D-Report abgeschlossen und festgeschrieben.")
            else:
                grund_form = GrundForm(request.POST)
                if not grund_form.is_valid():
                    raise PMFehler("Bitte einen Stornogrund angeben.")
                services.achtd_stornieren(r, grund_form.cleaned_data["grund"], benutzer=request.user)
                messages.success(request, f"8D-Report {r.nummer} storniert.")
            return redirect("pruefmittel:achtd_detail", r.pk)
        except PMFehler as exc:
            messages.error(request, str(exc))
            r.refresh_from_db()
    fehlend = r.fehlende_pflichtfelder() if r.ist_offen else []
    return render(request, "pruefmittel/achtd_detail.html", {
        **_nav(request, "achtd"), "r": r, "form": form, "grund_form": grund_form, "fehlend": fehlend,
        "kette": [(s, AchtDReport.Status(s).label, i) for i, s in enumerate(AchtDReport.KETTE)],
        "textfelder": [(r._meta.get_field(f).verbose_name, getattr(r, f)) for f in services.ACHTD_TEXTFELDER],
        "protokoll": r.protokoll.select_related("benutzer").order_by("-zeitpunkt", "-pk")[:50]})


@recht_erforderlich(MODUL)
def achtd_pdf(request, pk):
    r = get_object_or_404(AchtDReport, pk=pk)
    return _pdf_antwort(pdf.achtd_pdf(r), f"8d-report-{r.nummer}.pdf")


# ------------------------------------------------------------------ Erstmusterprüfbericht

@recht_erforderlich(MODUL)
def empb_liste(request):
    f = {k: request.GET.get(k, "").strip() for k in ("status", "entscheidung", "q")}
    qs = Erstmusterbericht.objects.select_related("artikel", "partner", "pruefer")
    if f["status"] in Erstmusterbericht.Status.values:
        qs = qs.filter(status=f["status"])
    if f["entscheidung"] in Erstmusterbericht.Entscheidung.values:
        qs = qs.filter(entscheidung=f["entscheidung"])
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(artikel__artikelnummer__icontains=f["q"]) |
                       Q(artikel__bezeichnung__icontains=f["q"]) | Q(zeichnung__icontains=f["q"]) |
                       Q(partner__name__icontains=f["q"]))
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "pruefmittel/empb_liste.html", {
        **_nav(request, "empb"), "page_obj": seite, "f": f, "stati": Erstmusterbericht.Status.choices,
        "entscheidungen": Erstmusterbericht.Entscheidung.choices})


@recht_erforderlich(MODUL, "anlegen")
def empb_neu(request):
    initial = {k: request.GET.get(k) for k in ("artikel", "abweichung") if request.GET.get(k, "").isdigit()}
    initial.setdefault("pruefer", request.user.pk)
    form = EmpbForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            b = services.empb_anlegen(benutzer=request.user, **form.cleaned_data)
        except PMFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Erstmusterprüfbericht {b.nummer} angelegt – jetzt Merkmale erfassen.")
            return redirect("pruefmittel:empb_detail", b.pk)
    return render(request, "pruefmittel/formular.html", {**_nav(request, "empb"), "form": form,
                                                         "titel": "Erstmusterprüfbericht anlegen",
                                                         "zurueck": reverse("pruefmittel:empb_liste")})


EMPB_AKTION = {"kopf": "aendern", "merkmal": "aendern", "messwerte": "aendern", "merkmal_entfernen": "aendern",
               "abschliessen": "freigeben", "stornieren": "loeschen"}


@recht_erforderlich(MODUL)
def empb_detail(request, pk):
    b = get_object_or_404(Erstmusterbericht.objects.select_related(
        "artikel", "partner", "pruefer", "abweichung", "abgeschlossen_von", "erstellt_von"), pk=pk)
    kopf_form, merkmal_form = EmpbForm(instance=b, prefix="k"), MerkmalForm(prefix="m")
    entscheidung_form, grund_form = EntscheidungForm(), GrundForm()
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion not in EMPB_AKTION:
            raise Http404("Unbekannte Aktion.")
        _pruefe(request, EMPB_AKTION[aktion])
        try:
            if aktion == "kopf":
                kopf_form = EmpbForm(request.POST, instance=Erstmusterbericht.objects.get(pk=b.pk), prefix="k")
                if not kopf_form.is_valid():
                    raise PMFehler("Bitte die Kopfdaten prüfen.")
                services.empb_bearbeiten(b, {k: kopf_form.cleaned_data[k] for k in kopf_form.changed_data},
                                         benutzer=request.user)
                messages.success(request, "Kopfdaten gespeichert.")
            elif aktion == "merkmal":
                merkmal_form = MerkmalForm(request.POST, prefix="m")
                if not merkmal_form.is_valid():
                    raise PMFehler("Bitte die Angaben zum Merkmal prüfen.")
                daten, ergebnis = merkmal_form.daten()
                m = services.merkmal_hinzufuegen(b, benutzer=request.user, ergebnis=ergebnis, **daten)
                messages.success(request, f"Merkmal {m.position} ergänzt ({m.get_ergebnis_display()}).")
            elif aktion == "messwerte":
                anzahl = _messwerte_speichern(request, b)
                messages.success(request, f"{anzahl} Merkmal(e) aktualisiert.")
            elif aktion == "merkmal_entfernen":
                m = get_object_or_404(b.merkmale, pk=request.POST.get("merkmal"))
                services.merkmal_entfernen(m, benutzer=request.user)
                messages.success(request, "Merkmal entfernt.")
            elif aktion == "abschliessen":
                entscheidung_form = EntscheidungForm(request.POST)
                if not entscheidung_form.is_valid():
                    raise PMFehler("Bitte eine Entscheidung wählen.")
                d = entscheidung_form.cleaned_data
                services.empb_abschliessen(b, d["entscheidung"], d["begruendung"], benutzer=request.user)
                messages.success(request, "Entscheidung festgeschrieben.")
            else:
                grund_form = GrundForm(request.POST)
                if not grund_form.is_valid():
                    raise PMFehler("Bitte einen Stornogrund angeben.")
                services.empb_stornieren(b, grund_form.cleaned_data["grund"], benutzer=request.user)
                messages.success(request, f"Bericht {b.nummer} storniert.")
            return redirect("pruefmittel:empb_detail", b.pk)
        except PMFehler as exc:
            messages.error(request, str(exc))
            b.refresh_from_db()
    merkmale = list(b.merkmale.select_related("pruefmittel").order_by("position", "pk"))
    zaehler = {e: sum(1 for m in merkmale if m.ergebnis == e) for e in EmpbMerkmal.Ergebnis.values}
    return render(request, "pruefmittel/empb_detail.html", {
        **_nav(request, "empb"), "b": b, "merkmale": merkmale, "zaehler": zaehler, "kopf_form": kopf_form,
        "merkmal_form": merkmal_form, "entscheidung_form": entscheidung_form, "grund_form": grund_form,
        "protokoll": b.protokoll.select_related("benutzer").order_by("-zeitpunkt", "-pk")[:50]})


def _messwerte_speichern(request, b):
    """Schnellerfassung in der Merkmalstabelle: Istwert (messend) bzw. Ergebnis (attributiv) und Befund je Zeile."""
    anzahl = 0
    for m in b.merkmale.select_related("pruefmittel"):
        felder, ergebnis = {}, None
        if f"ist_{m.pk}" in request.POST:
            felder["istwert"] = services._d(request.POST.get(f"ist_{m.pk}", "").strip(), f"Istwert Pos. {m.position}")
        if f"befund_{m.pk}" in request.POST:
            felder["befund"] = request.POST.get(f"befund_{m.pk}", "").strip()[:200]
        if m.art == EmpbMerkmal.Art.ATTRIBUTIV and f"erg_{m.pk}" in request.POST:
            ergebnis = request.POST.get(f"erg_{m.pk}") or EmpbMerkmal.Ergebnis.OFFEN
        alt = (m.istwert, m.befund, m.ergebnis)
        neu = services.merkmal_erfassen(m, benutzer=request.user, ergebnis=ergebnis, **felder)
        anzahl += (neu.istwert, neu.befund, neu.ergebnis) != alt
    return anzahl


@recht_erforderlich(MODUL, "aendern")
def merkmal_bearbeiten(request, pk, mpk):
    m = get_object_or_404(EmpbMerkmal.objects.select_related("bericht"), pk=mpk, bericht_id=pk)
    if not m.bericht.ist_offen:
        messages.error(request, "Der Bericht ist abgeschlossen und unveränderbar.")
        return redirect("pruefmittel:empb_detail", pk)
    form = MerkmalForm(request.POST or None, instance=m)
    if request.method == "POST" and form.is_valid():
        daten, ergebnis = form.daten()
        try:
            services.merkmal_erfassen(EmpbMerkmal.objects.get(pk=m.pk), benutzer=request.user, ergebnis=ergebnis,
                                      **daten)
        except PMFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Merkmal {m.position} gespeichert.")
            return redirect("pruefmittel:empb_detail", pk)
    return render(request, "pruefmittel/formular.html", {
        **_nav(request, "empb"), "form": form, "titel": f"{m.bericht.nummer} – Merkmal {m.position} bearbeiten",
        "zurueck": reverse("pruefmittel:empb_detail", args=[pk])})


@recht_erforderlich(MODUL)
def empb_pdf(request, pk):
    b = get_object_or_404(Erstmusterbericht, pk=pk)
    return _pdf_antwort(pdf.empb_pdf(b), f"erstmusterpruefbericht-{b.nummer}.pdf")


# ------------------------------------------------------------------ Protokoll

@recht_erforderlich(MODUL)
def protokoll(request):
    qs = PMProtokoll.objects.select_related("benutzer", "pruefmittel", "achtd", "empb")
    aktion = request.GET.get("aktion", "")
    if aktion in PMProtokoll.Aktion.values:
        qs = qs.filter(aktion=aktion)
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "pruefmittel/protokoll.html", {**_nav(request, "protokoll"), "page_obj": seite,
                                                          "aktion": aktion, "aktionen": PMProtokoll.Aktion.choices})
