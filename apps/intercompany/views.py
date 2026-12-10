"""Oberfläche Intercompany: Übersicht mit Salden, Konzerngesellschaften, IC-Verrechnungen (Erfassen, Buchen,
Stornieren, Dateiaustausch), Saldenabstimmungen, Eliminierungsliste und Protokoll."""
from datetime import date

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import AbstimmungForm, DateiForm, ExportForm, GesellschaftForm, VerrechnungForm
from .models import Gesellschaft, ICAbstimmung, ICFehler, ICProtokoll, ICVerrechnung

M = "intercompany"


def _rechte(user):
    return {a: hat_recht(user, M, a) for a in ("lesen", "anlegen", "aendern", "freigeben", "loeschen")}


def _fehler(exc):
    return " ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)


def _datum(wert, standard):
    try:
        return date.fromisoformat(wert) if wert else standard
    except ValueError:
        return standard


def _betrag(text):
    """Deutsche oder technische Schreibweise: „-1.234,56“ bzw. „-1234.56“."""
    text = (text or "").strip().replace(" ", "").replace("€", "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    return text or None


def _download(name, inhalt):
    antwort = HttpResponse(inhalt, content_type="application/json; charset=utf-8")
    antwort["Content-Disposition"] = f'attachment; filename="{name}"'
    return antwort


# ---------------------------------------------------------------- Übersicht

@recht_erforderlich(M)
def index(request):
    stichtag = _datum(request.GET.get("stichtag"), timezone.localdate())
    gesellschaften = list(Gesellschaft.objects.filter(ist_eigene=False).order_by("kuerzel"))
    salden = services.salden(gesellschaften, stichtag)
    letzte = (ICVerrechnung.objects.select_related("gesellschaft").order_by("-erstellt_am", "-pk")[:10])
    offene = (ICAbstimmung.objects.filter(status=ICAbstimmung.Status.OFFEN).select_related("gesellschaft")
              .order_by("stichtag")[:10])
    return render(request, "intercompany/index.html", {
        "aktiv": "index", "stichtag": stichtag, "salden": salden, "letzte": letzte, "offene": offene,
        "eigene": services.eigene_gesellschaft(anlegen=False),
        "summe": sum((z["saldo"] for z in salden), services.NULL),
        "entwuerfe": ICVerrechnung.objects.filter(status=ICVerrechnung.Status.ENTWURF).count(),
        "r": _rechte(request.user)})


# ---------------------------------------------------------------- Gesellschaften

@recht_erforderlich(M)
def gesellschaften(request):
    qs = Gesellschaft.objects.select_related("partner", "forderungskonto", "verbindlichkeitskonto")
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "intercompany/gesellschaften.html", {
        "aktiv": "gesellschaften", "page_obj": page, "r": _rechte(request.user),
        "eigene_fehlt": not Gesellschaft.objects.filter(ist_eigene=True).exists()})


def _gesellschaft_form(request, ges, neu):
    form = GesellschaftForm(request.POST or None, instance=ges)
    if request.method == "POST" and form.is_valid():
        try:
            ges = services.gesellschaft_speichern(form.save(commit=False), request.user)
        except (ICFehler, ValidationError) as exc:
            messages.error(request, _fehler(exc))
        else:
            messages.success(request, f"Gesellschaft {ges.kuerzel} gespeichert."
                             + ("" if ges.ist_eigene else f" IC-Konten: {ges.forderungskonto.nummer} / "
                                                          f"{ges.verbindlichkeitskonto.nummer}."))
            return redirect("intercompany:gesellschaften")
    return render(request, "intercompany/formular.html", {
        "aktiv": "gesellschaften", "form": form, "titel": "Neue Konzerngesellschaft" if neu else str(ges),
        "zurueck": "intercompany:gesellschaften", "r": _rechte(request.user),
        "hinweis": "IC-Forderungs- und Verbindlichkeitskonto werden beim Speichern automatisch eröffnet, wenn sie "
                   "leer sind. Das Kürzel muss in allen PYRON-Installationen des Konzerns identisch sein."})


@recht_erforderlich(M, "anlegen")
def gesellschaft_neu(request):
    if request.method == "GET" and not Gesellschaft.objects.filter(ist_eigene=True).exists():
        services.eigene_gesellschaft()
        messages.info(request, "Die eigene Gesellschaft wurde aus den Mandantendaten angelegt.")
    return _gesellschaft_form(request, Gesellschaft(), True)


@recht_erforderlich(M, "aendern")
def gesellschaft_bearbeiten(request, pk):
    return _gesellschaft_form(request, get_object_or_404(Gesellschaft, pk=pk), False)


# ---------------------------------------------------------------- Verrechnungen

@recht_erforderlich(M)
def verrechnungen(request):
    f = {k: request.GET.get(k, "").strip() for k in ("status", "gesellschaft", "richtung", "q")}
    qs = ICVerrechnung.objects.select_related("gesellschaft", "gegenkonto")
    if f["status"] in ICVerrechnung.Status.values:
        qs = qs.filter(status=f["status"])
    if f["richtung"] in ICVerrechnung.Richtung.values:
        qs = qs.filter(richtung=f["richtung"])
    if f["gesellschaft"].isdigit():
        qs = qs.filter(gesellschaft_id=int(f["gesellschaft"]))
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(text__icontains=f["q"]) | Q(fremdreferenz__icontains=f["q"]))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "intercompany/verrechnungen.html", {
        "aktiv": "verrechnungen", "page_obj": page, "f": f, "stati": ICVerrechnung.Status.choices,
        "richtungen": ICVerrechnung.Richtung.choices, "r": _rechte(request.user),
        "gesellschaften": Gesellschaft.objects.filter(ist_eigene=False).order_by("kuerzel")})


def _verrechnung_form(request, v, neu):
    initial = {}
    if neu and request.GET.get("gesellschaft", "").isdigit():
        initial["gesellschaft"] = int(request.GET["gesellschaft"])
    form = VerrechnungForm(request.POST or None, instance=v, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            v = services.verrechnung_speichern(form.save(commit=False), request.user)
        except (ICFehler, ValidationError) as exc:
            messages.error(request, _fehler(exc))
        else:
            messages.success(request, f"{v.anzeige} gespeichert (Entwurf) – brutto {v.betrag_brutto:.2f} €.")
            return redirect("intercompany:verrechnung", v.pk)
    return render(request, "intercompany/formular.html", {
        "aktiv": "verrechnungen", "form": form, "titel": "Neue IC-Verrechnung" if neu else f"{v.anzeige} bearbeiten",
        "zurueck": "intercompany:verrechnungen", "r": _rechte(request.user),
        "hinweis": "Die Verrechnung wird zunächst als Entwurf gespeichert. Erst „Buchen“ vergibt die Nummer und "
                   "bucht in die Finanzbuchhaltung."})


@recht_erforderlich(M, "anlegen")
def verrechnung_neu(request):
    if not Gesellschaft.objects.filter(ist_eigene=False, aktiv=True).exists():
        messages.warning(request, "Bitte zuerst eine verbundene Gesellschaft anlegen.")
        return redirect("intercompany:gesellschaften")
    return _verrechnung_form(request, ICVerrechnung(), True)


@recht_erforderlich(M, "aendern")
def verrechnung_bearbeiten(request, pk):
    v = get_object_or_404(ICVerrechnung, pk=pk)
    if not v.ist_entwurf:
        messages.error(request, f"{v.anzeige} ist {v.get_status_display().lower()} und kann nicht geändert werden.")
        return redirect("intercompany:verrechnung", v.pk)
    return _verrechnung_form(request, v, False)


@recht_erforderlich(M)
def verrechnung(request, pk):
    v = get_object_or_404(ICVerrechnung.objects.select_related(
        "gesellschaft", "gegenkonto", "buchung", "storno_buchung", "erstellt_von", "gebucht_von", "storniert_von"),
        pk=pk)
    return render(request, "intercompany/verrechnung.html", {
        "aktiv": "verrechnungen", "v": v, "r": _rechte(request.user),
        "protokoll": v.protokoll.select_related("benutzer")[:50]})


@recht_erforderlich(M)
@require_POST
def verrechnung_aktion(request, pk, aktion):
    v = get_object_or_404(ICVerrechnung, pk=pk)
    benoetigt = {"buchen": "freigeben", "stornieren": "freigeben", "loeschen": "loeschen", "export": "lesen"}
    if aktion not in benoetigt:
        messages.error(request, "Unbekannte Aktion.")
        return redirect("intercompany:verrechnung", v.pk)
    if not hat_recht(request.user, M, benoetigt[aktion]):
        messages.error(request, f"Ihnen fehlt das Recht „{benoetigt[aktion]}“ im Modul Intercompany.")
        return redirect("intercompany:verrechnung", v.pk)
    try:
        if aktion == "buchen":
            v = services.buchen(v, request.user)
            messages.success(request, f"{v.nummer} gebucht (Fibu-Buchung {v.buchung.nummer}).")
        elif aktion == "stornieren":
            v = services.stornieren(v, request.user, request.POST.get("grund", ""))
            messages.success(request, f"{v.nummer} storniert (Gegenbuchung {v.storno_buchung.nummer}).")
        elif aktion == "loeschen":
            services.entwurf_loeschen(v, request.user)
            messages.success(request, "Entwurf gelöscht.")
            return redirect("intercompany:verrechnungen")
        else:
            return _download(*services.beleg_export([v], request.user))
    except ICFehler as exc:
        messages.error(request, str(exc))
    return redirect("intercompany:verrechnung", v.pk)


@recht_erforderlich(M)
def austausch(request):
    """IC-Belege exportieren (je Gesellschaft und Zeitraum) bzw. vom Partner importieren."""
    heute = timezone.localdate()
    export = ExportForm(request.POST if request.POST.get("modus") == "export" else None,
                        initial={"von": heute.replace(day=1), "bis": heute})
    datei = DateiForm(request.POST if request.POST.get("modus") == "import" else None,
                      request.FILES if request.POST.get("modus") == "import" else None)
    if request.method == "POST" and request.POST.get("modus") == "export" and export.is_valid():
        d = export.cleaned_data
        qs = (ICVerrechnung.objects.filter(gesellschaft=d["gesellschaft"], status=ICVerrechnung.Status.GEBUCHT,
                                           datum__gte=d["von"], datum__lte=d["bis"])
              .select_related("gesellschaft"))
        try:
            return _download(*services.beleg_export(qs, request.user))
        except ICFehler as exc:
            messages.error(request, str(exc))
    if request.method == "POST" and request.POST.get("modus") == "import" and datei.is_valid():
        if not hat_recht(request.user, M, "anlegen"):
            messages.error(request, "Ihnen fehlt das Recht „anlegen“ im Modul Intercompany.")
        else:
            try:
                erg = services.beleg_import(datei.cleaned_data["datei"], request.user)
            except ICFehler as exc:
                messages.error(request, str(exc))
            else:
                messages.success(request, f"{len(erg['angelegt'])} IC-Beleg(e) von {erg['gesellschaft'].kuerzel} als "
                                          "Entwurf übernommen – bitte prüfen und buchen."
                                 + (f" {len(erg['dubletten'])} bereits importiert: {', '.join(erg['dubletten'])}."
                                    if erg["dubletten"] else ""))
                return redirect(f"{reverse('intercompany:verrechnungen')}?status=ENTWURF")
    return render(request, "intercompany/austausch.html", {
        "aktiv": "austausch", "export": export, "datei": datei, "r": _rechte(request.user),
        "eigene": services.eigene_gesellschaft(anlegen=False)})


# ---------------------------------------------------------------- Saldenabstimmung

@recht_erforderlich(M)
def abstimmungen(request):
    f = {k: request.GET.get(k, "").strip() for k in ("status", "gesellschaft")}
    qs = ICAbstimmung.objects.select_related("gesellschaft")
    if f["status"] in ICAbstimmung.Status.values:
        qs = qs.filter(status=f["status"])
    if f["gesellschaft"].isdigit():
        qs = qs.filter(gesellschaft_id=int(f["gesellschaft"]))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    neu = AbstimmungForm(initial={"stichtag": _monatsende_vormonat()})
    return render(request, "intercompany/abstimmungen.html", {
        "aktiv": "abstimmungen", "page_obj": page, "f": f, "stati": ICAbstimmung.Status.choices, "neu": neu,
        "datei": DateiForm(), "r": _rechte(request.user),
        "gesellschaften": Gesellschaft.objects.filter(ist_eigene=False).order_by("kuerzel")})


def _monatsende_vormonat():
    heute = timezone.localdate()
    return heute.replace(day=1) - timezone.timedelta(days=1)


@recht_erforderlich(M, "anlegen")
@require_POST
def abstimmung_neu(request):
    form = AbstimmungForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Bitte Gesellschaft und Stichtag angeben.")
        return redirect("intercompany:abstimmungen")
    try:
        a = services.abstimmung_anlegen(form.cleaned_data["gesellschaft"], form.cleaned_data["stichtag"],
                                        request.user)
    except ICFehler as exc:
        messages.error(request, str(exc))
        return redirect("intercompany:abstimmungen")
    messages.success(request, f"Abstimmung {a.nummer} angelegt.")
    return redirect("intercompany:abstimmung", a.pk)


@recht_erforderlich(M, "anlegen")
@require_POST
def saldo_import(request):
    form = DateiForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, "Bitte eine Datei auswählen.")
        return redirect("intercompany:abstimmungen")
    try:
        a = services.saldenbestaetigung_import(form.cleaned_data["datei"], request.user)
    except ICFehler as exc:
        messages.error(request, str(exc))
        return redirect("intercompany:abstimmungen")
    messages.success(request, f"Saldenbestätigung von {a.gesellschaft.kuerzel} übernommen ({a.nummer}).")
    return redirect("intercompany:abstimmung", a.pk)


@recht_erforderlich(M)
def abstimmung(request, pk):
    a = get_object_or_404(ICAbstimmung.objects.select_related("gesellschaft", "erstellt_von", "abgeschlossen_von"),
                          pk=pk)
    offen = a.status == ICAbstimmung.Status.OFFEN
    analyse = services.differenzanalyse(a) if offen else a.aufstellung
    return render(request, "intercompany/abstimmung.html", {
        "aktiv": "abstimmungen", "a": a, "offen": offen, "analyse": analyse, "r": _rechte(request.user),
        "siegel_ok": None if offen else services.siegel_pruefen(a),
        "protokoll": a.protokoll.select_related("benutzer")[:50]})


@recht_erforderlich(M)
@require_POST
def abstimmung_aktion(request, pk, aktion):
    a = get_object_or_404(ICAbstimmung.objects.select_related("gesellschaft"), pk=pk)
    benoetigt = {"partnersaldo": "aendern", "aktualisieren": "aendern", "abschliessen": "freigeben",
                 "export": "lesen", "loeschen": "loeschen"}
    if aktion not in benoetigt or not hat_recht(request.user, M, benoetigt.get(aktion, "freigeben")):
        messages.error(request, "Aktion nicht erlaubt.")
        return redirect("intercompany:abstimmung", a.pk)
    try:
        if aktion == "partnersaldo":
            services.partnersaldo_erfassen(a, _betrag(request.POST.get("saldo_partner", "")), request.user)
            messages.success(request, "Saldo laut Partner erfasst.")
        elif aktion == "aktualisieren":
            services.saldo_aktualisieren(a)
            messages.success(request, "Eigener Saldo neu aus der Fibu ermittelt.")
        elif aktion == "abschliessen":
            a = services.abschliessen(a, request.user, request.POST.get("begruendung", ""))
            messages.success(request, f"Abstimmung {a.nummer} abgeschlossen und versiegelt.")
        elif aktion == "loeschen":
            if a.status != ICAbstimmung.Status.OFFEN:
                raise ICFehler("Abgeschlossene Abstimmungen können nicht gelöscht werden (GoBD).")
            services.protokollieren(ICProtokoll.Aktion.GELOESCHT, a.nummer, "Offene Abstimmung gelöscht",
                                    request.user, gesellschaft=a.gesellschaft)
            a.delete()
            messages.success(request, "Abstimmung gelöscht.")
            return redirect("intercompany:abstimmungen")
        else:
            return _download(*services.saldenbestaetigung_export(a, request.user))
    except ICFehler as exc:
        messages.error(request, str(exc))
    return redirect("intercompany:abstimmung", a.pk)


# ---------------------------------------------------------------- Eliminierung / Protokoll

@recht_erforderlich(M)
def eliminierung(request):
    heute = timezone.localdate()
    von = _datum(request.GET.get("von"), heute.replace(month=1, day=1))
    bis = _datum(request.GET.get("bis"), heute)
    return render(request, "intercompany/eliminierung.html", {
        "aktiv": "eliminierung", "erg": services.eliminierungsliste(von, bis), "r": _rechte(request.user)})


@recht_erforderlich(M)
def protokoll(request):
    f = {k: request.GET.get(k, "").strip() for k in ("aktion", "q")}
    qs = ICProtokoll.objects.select_related("benutzer")
    if f["aktion"] in ICProtokoll.Aktion.values:
        qs = qs.filter(aktion=f["aktion"])
    if f["q"]:
        qs = qs.filter(Q(objekt__icontains=f["q"]) | Q(text__icontains=f["q"]))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "intercompany/protokoll.html", {
        "aktiv": "protokoll", "page_obj": page, "f": f, "aktionen": ICProtokoll.Aktion.choices,
        "r": _rechte(request.user)})
