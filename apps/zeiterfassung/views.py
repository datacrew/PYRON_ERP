"""Oberfläche Zeiterfassungs-Compliance.

Zweckbindung: Seiten mit Personenbezug (Verstoßliste, Tagesübersicht, Korrekturprotokoll, Leistungsprofil) verlangen
das Recht „zeitdaten/lesen" UND die Angabe eines Zwecks; jeder Aufruf wird im Zugriffsprotokoll festgehalten.
Die Übersicht und der Export für den Betriebsrat zeigen nur Gruppenwerte ab der Mindestgruppengröße."""
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import AnwesenheitForm, BetriebsvereinbarungForm
from .models import Betriebsvereinbarung, Loeschlauf, Pruefungslauf, Regel, Verstoss, ZeitFehler, Zeitkorrektur, Zugriff

M, PD = "zeiterfassung", "zeitdaten"


def _rechte(user):
    r = {a: hat_recht(user, M, a) for a in ("lesen", "anlegen", "aendern", "freigeben", "loeschen")}
    r["zeitdaten"] = hat_recht(user, PD, "lesen")
    r["bde_aendern"] = hat_recht(user, "bde", "aendern")
    return r


def _datum(text, standard):
    try:
        return date.fromisoformat(text) if text else standard
    except ValueError:
        return standard


def _zeitraum(request, standard=None):
    von, bis = standard or services.standardzeitraum()
    von, bis = _datum(request.GET.get("von"), von), _datum(request.GET.get("bis"), bis)
    if von > bis:
        von, bis = bis, von
    return von, min(bis, von + timedelta(days=400))


def _zwecke():
    erlaubt = services.leistungsprofile_erlaubt()
    return [(k, t) for k, t in Zugriff.Zweck.choices if k != Zugriff.Zweck.LEISTUNG or erlaubt]


def _zweck_oder_formular(request, bereich, titel, kontext, mitarbeiter=None, parameter=None):
    """Prüft Recht und Zweck. Ohne gültigen Zweck → Zweck-Abfrage (Response); sonst Zugriff protokollieren
    und ``None`` liefern."""
    if not hat_recht(request.user, PD, "lesen"):
        raise PermissionDenied("Kein Recht „lesen“ im Modul „Personenbezogene Zeitdaten“.")
    zweck = request.GET.get("zweck", "")
    if zweck not in dict(_zwecke()):
        if zweck:
            messages.error(request, "Bitte einen zulässigen Zweck wählen.")
        return render(request, "zeiterfassung/zweck.html", {
            "titel": titel, "zwecke": _zwecke(), "werte": request.GET, "r": _rechte(request.user), **kontext})
    services.zugriff_protokollieren(request.user, bereich, zweck, mitarbeiter=mitarbeiter, parameter=parameter)
    return None


# ---------------------------------------------------------------- Übersicht (anonymisiert)

@recht_erforderlich(M)
def index(request):
    von, bis = _zeitraum(request)
    bv = services.aktive_bv()
    return render(request, "zeiterfassung/index.html", {
        "aktiv": "index", "von": von, "bis": bis, "bv": bv, "daten": services.aggregiert(von, bis, bv),
        "kennzahlen": services.kennzahlen(), "r": _rechte(request.user),
        "laeufe": Pruefungslauf.objects.select_related("gestartet_von")[:5],
        "entwurf": Betriebsvereinbarung.objects.filter(status=Betriebsvereinbarung.Status.ENTWURF).exists(),
    })


@recht_erforderlich(M)
def export_csv(request):
    von, bis = _zeitraum(request)
    antwort = HttpResponse(services.aggregiert_csv(services.aggregiert(von, bis)), content_type="text/csv; charset=utf-8")
    antwort["Content-Disposition"] = f'attachment; filename="arbzg_auswertung_{von:%Y%m%d}_{bis:%Y%m%d}.csv"'
    return antwort


@recht_erforderlich(M, "anlegen")
@require_POST
def pruefen(request):
    von = _datum(request.POST.get("von"), None)
    bis = _datum(request.POST.get("bis"), None)
    try:
        lauf = services.pruefung_ausfuehren(von, bis, benutzer=request.user)
    except ZeitFehler as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Prüfung {lauf.von:%d.%m.%Y}–{lauf.bis:%d.%m.%Y}: {lauf.tage} Arbeitstag(e) geprüft, "
                                  f"{lauf.neu} neue(r) Befund(e), {lauf.entfallen} entfallen.")
    return redirect("zeiterfassung:index")


# ---------------------------------------------------------------- Personenbezogen (Recht zeitdaten + Zweck)

@login_required
def verstoesse(request):
    von, bis = _zeitraum(request)
    f = {k: request.GET.get(k, "") for k in ("regel", "status", "schwere", "q")}
    antwort = _zweck_oder_formular(request, Zugriff.Bereich.VERSTOESSE, "ArbZG-Befunde je Mitarbeiter",
                                   {"aktiv": "verstoesse"}, parameter={"von": von, "bis": bis, **f})
    if antwort:
        return antwort
    qs = Verstoss.objects.filter(datum__gte=von, datum__lte=bis).select_related("mitarbeiter", "bearbeitet_von")
    if f["regel"] in Regel.values:
        qs = qs.filter(regel=f["regel"])
    if f["status"] in Verstoss.Status.values:
        qs = qs.filter(status=f["status"])
    if f["schwere"] in Verstoss.Schwere.values:
        qs = qs.filter(schwere=f["schwere"])
    if f["q"]:
        from django.db.models import Q

        qs = qs.filter(Q(mitarbeiter__personalnummer__icontains=f["q"]) | Q(mitarbeiter__nachname__icontains=f["q"])
                       | Q(mitarbeiter__vorname__icontains=f["q"]))
    page = Paginator(qs.order_by("-datum", "mitarbeiter__personalnummer", "regel"), 50).get_page(
        request.GET.get("page"))
    return render(request, "zeiterfassung/verstoesse.html", {
        "aktiv": "verstoesse", "page_obj": page, "von": von, "bis": bis, "f": f, "zweck": request.GET["zweck"],
        "regeln": Regel.choices, "stati": Verstoss.Status.choices, "schweren": Verstoss.Schwere.choices,
        "r": _rechte(request.user)})


@recht_erforderlich(M, "aendern")
@require_POST
def bewerten(request, pk):
    if not hat_recht(request.user, PD, "lesen"):
        raise PermissionDenied
    v = get_object_or_404(Verstoss, pk=pk)
    try:
        services.befund_bewerten(v, request.POST.get("status", ""), request.POST.get("stellungnahme", ""),
                                 request.user)
    except ZeitFehler as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Befund vom {v.datum:%d.%m.%Y} als „{v.get_status_display()}“ gespeichert.")
    ziel = request.POST.get("weiter", "")
    return redirect(ziel if ziel.startswith("/") and not ziel.startswith("//") else "zeiterfassung:verstoesse")


@login_required
def mitarbeiter(request, pk):
    from apps.stammdaten.models import Mitarbeiter

    ma = get_object_or_404(Mitarbeiter, pk=pk)
    von, bis = _zeitraum(request, (timezone.localdate() - timedelta(days=30), timezone.localdate()))
    antwort = _zweck_oder_formular(request, Zugriff.Bereich.TAGESUEBERSICHT, f"Arbeitszeiten {ma.name}",
                                   {"aktiv": "verstoesse", "ma": ma}, mitarbeiter=ma,
                                   parameter={"von": von, "bis": bis})
    if antwort:
        return antwort
    from apps.produktion.models import Anwesenheit

    anfang, ende = services._zeitraum_grenzen(von, bis)
    return render(request, "zeiterfassung/mitarbeiter.html", {
        "aktiv": "verstoesse", "ma": ma, "von": von, "bis": bis, "zweck": request.GET["zweck"],
        "uebersicht": services.tagesuebersicht(ma, von, bis),
        "anwesenheiten": Anwesenheit.objects.filter(mitarbeiter=ma, kommen__gte=anfang, kommen__lt=ende)
        .order_by("-kommen")[:100],
        "korrekturen": Zeitkorrektur.objects.filter(mitarbeiter=ma).order_by("-zeitpunkt")[:20],
        "leistung_erlaubt": services.leistungsprofile_erlaubt(), "r": _rechte(request.user)})


@login_required
def leistungsprofil(request, pk):
    from apps.stammdaten.models import Mitarbeiter

    ma = get_object_or_404(Mitarbeiter, pk=pk)
    if not services.leistungsprofile_erlaubt():
        messages.error(request, "Leistungsprofile sind nur zulässig, wenn eine Betriebsvereinbarung in Kraft ist, "
                                "die sie ausdrücklich erlaubt.")
        return redirect("zeiterfassung:index")
    if not hat_recht(request.user, PD, "lesen"):
        raise PermissionDenied
    services.zugriff_protokollieren(request.user, Zugriff.Bereich.LEISTUNGSPROFIL, Zugriff.Zweck.LEISTUNG,
                                    mitarbeiter=ma)
    return render(request, "zeiterfassung/leistungsprofil.html", {
        "aktiv": "verstoesse", "ma": ma, "monate": services.leistungsprofil(ma), "bv": services.aktive_bv(),
        "r": _rechte(request.user)})


@login_required
def korrekturen(request):
    f = {k: request.GET.get(k, "") for k in ("objekt", "q")}
    antwort = _zweck_oder_formular(request, Zugriff.Bereich.KORREKTUREN, "Korrekturprotokoll Zeitbuchungen",
                                   {"aktiv": "korrekturen"}, parameter=f)
    if antwort:
        return antwort
    qs = Zeitkorrektur.objects.select_related("mitarbeiter")
    if f["objekt"] in Zeitkorrektur.Objekt.values:
        qs = qs.filter(objekt=f["objekt"])
    if f["q"]:
        qs = qs.filter(mitarbeiter__personalnummer__icontains=f["q"]) | qs.filter(
            mitarbeiter__nachname__icontains=f["q"])
    kette = services.kette_pruefen() if request.GET.get("kette") == "1" else None
    page = Paginator(qs.order_by("-zeitpunkt", "-pk"), 50).get_page(request.GET.get("page"))
    return render(request, "zeiterfassung/korrekturen.html", {
        "aktiv": "korrekturen", "page_obj": page, "f": f, "zweck": request.GET["zweck"], "kette": kette,
        "objekte": Zeitkorrektur.Objekt.choices, "r": _rechte(request.user)})


def _darf_korrigieren(user):
    if not (hat_recht(user, "bde", "aendern") and hat_recht(user, PD, "lesen")):
        raise PermissionDenied("Korrekturen erfordern die Rechte „BDE ändern“ und „Personenbezogene Zeitdaten lesen“.")


@login_required
def anwesenheit_korrigieren(request, pk):
    from apps.produktion.models import Anwesenheit

    _darf_korrigieren(request.user)
    a = get_object_or_404(Anwesenheit.objects.select_related("mitarbeiter"), pk=pk)
    form = AnwesenheitForm(request.POST or None, anwesenheit=a)
    if request.method == "POST" and form.is_valid():
        try:
            services.anwesenheit_korrigieren(a, kommen=form.cleaned_data["kommen"], gehen=form.cleaned_data["gehen"],
                                             grund=form.cleaned_data["grund"], benutzer=request.user)
        except ZeitFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Anwesenheit korrigiert und im Korrekturprotokoll festgehalten.")
            return redirect(f"{_ma_url(a.mitarbeiter_id)}?zweck={Zugriff.Zweck.KLAERUNG}")
    return render(request, "zeiterfassung/anwesenheit_form.html", {
        "aktiv": "verstoesse", "form": form, "ma": a.mitarbeiter, "a": a, "r": _rechte(request.user)})


@login_required
def anwesenheit_nachtragen(request, pk):
    from apps.stammdaten.models import Mitarbeiter

    _darf_korrigieren(request.user)
    ma = get_object_or_404(Mitarbeiter, pk=pk)
    form = AnwesenheitForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            services.anwesenheit_nachtragen(ma, kommen=form.cleaned_data["kommen"], gehen=form.cleaned_data["gehen"],
                                            grund=form.cleaned_data["grund"], benutzer=request.user)
        except ZeitFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Anwesenheit nachgetragen und im Korrekturprotokoll festgehalten.")
            return redirect(f"{_ma_url(ma.pk)}?zweck={Zugriff.Zweck.KLAERUNG}")
    return render(request, "zeiterfassung/anwesenheit_form.html", {
        "aktiv": "verstoesse", "form": form, "ma": ma, "a": None, "r": _rechte(request.user)})


def _ma_url(pk):
    from django.urls import reverse

    return reverse("zeiterfassung:mitarbeiter", args=[pk])


# ---------------------------------------------------------------- Meine Arbeitszeiten (eigene Daten)

@login_required
def meine_zeiten(request):
    ma = getattr(request.user, "mitarbeiter", None)
    von, bis = _zeitraum(request, (timezone.localdate() - timedelta(days=30), timezone.localdate()))
    kontext = {"aktiv": "meine", "ma": ma, "von": von, "bis": bis, "r": _rechte(request.user)}
    if ma is not None:
        kontext.update(uebersicht=services.tagesuebersicht(ma, von, bis),
                       korrekturen=Zeitkorrektur.objects.filter(mitarbeiter=ma).order_by("-zeitpunkt")[:50])
    return render(request, "zeiterfassung/meine_zeiten.html", kontext)


# ---------------------------------------------------------------- Betriebsvereinbarungen

@recht_erforderlich(M)
def vereinbarungen(request):
    page = Paginator(Betriebsvereinbarung.objects.select_related("in_kraft_von"), 50).get_page(request.GET.get("page"))
    return render(request, "zeiterfassung/vereinbarungen.html", {
        "aktiv": "bv", "page_obj": page, "heute": timezone.localdate(), "r": _rechte(request.user)})


@recht_erforderlich(M, "anlegen")
def vereinbarung_neu(request):
    vorlage = Betriebsvereinbarung.objects.filter(pk=request.GET.get("vorlage")).first() if request.GET.get(
        "vorlage", "").isdigit() else None
    initial = {}
    if vorlage:  # neue Fassung: Werte der bisherigen Vereinbarung übernehmen
        initial = {f: getattr(vorlage, f) for f in BetriebsvereinbarungForm.Meta.fields if f != "gueltig_ab"}
    form = BetriebsvereinbarungForm(request.POST or None, initial=initial or {"gueltig_ab": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        bv = form.save(commit=False)
        bv.erstellt_von = request.user
        bv.save()
        messages.success(request, f"Entwurf „{bv}“ angelegt. Er gilt erst, wenn er in Kraft gesetzt wird.")
        return redirect("zeiterfassung:vereinbarung", bv.pk)
    return render(request, "zeiterfassung/vereinbarung.html", {
        "aktiv": "bv", "form": form, "bv": None, "r": _rechte(request.user)})


@recht_erforderlich(M)
def vereinbarung(request, pk):
    bv = get_object_or_404(Betriebsvereinbarung, pk=pk)
    r = _rechte(request.user)
    bearbeitbar = bv.status == Betriebsvereinbarung.Status.ENTWURF and r["aendern"]
    form = BetriebsvereinbarungForm(request.POST or None, instance=bv) if bearbeitbar else None
    if request.method == "POST":
        if not bearbeitbar:
            raise PermissionDenied
        if form.is_valid():
            form.save()
            messages.success(request, "Entwurf gespeichert.")
            return redirect("zeiterfassung:vereinbarung", bv.pk)
    return render(request, "zeiterfassung/vereinbarung.html", {
        "aktiv": "bv", "form": form, "bv": bv, "r": r, "stichtage": services.stichtage(bv)})


@recht_erforderlich(M, "freigeben")
@require_POST
def vereinbarung_aktion(request, pk, aktion):
    bv = get_object_or_404(Betriebsvereinbarung, pk=pk)
    try:
        if aktion == "in-kraft":
            services.bv_in_kraft_setzen(bv, request.user)
            messages.success(request, f"„{bv}“ ist in Kraft gesetzt.")
        elif aktion == "beenden":
            services.bv_beenden(bv, request.user)
            messages.success(request, f"„{bv}“ ist beendet.")
        else:
            raise PermissionDenied
    except ZeitFehler as exc:
        messages.error(request, str(exc))
    return redirect("zeiterfassung:vereinbarung", bv.pk)


@recht_erforderlich(M, "loeschen")
@require_POST
def vereinbarung_loeschen(request, pk):
    bv = get_object_or_404(Betriebsvereinbarung, pk=pk)
    try:
        bv.delete()
    except ZeitFehler as exc:
        messages.error(request, str(exc))
        return redirect("zeiterfassung:vereinbarung", bv.pk)
    messages.success(request, "Entwurf gelöscht.")
    return redirect("zeiterfassung:vereinbarungen")


# ---------------------------------------------------------------- Protokolle

@recht_erforderlich(M)
def zugriffe(request):
    f = {k: request.GET.get(k, "") for k in ("bereich", "zweck", "q")}
    qs = Zugriff.objects.select_related("mitarbeiter")
    if f["bereich"] in Zugriff.Bereich.values:
        qs = qs.filter(bereich=f["bereich"])
    if f["zweck"] in Zugriff.Zweck.values:
        qs = qs.filter(zweck=f["zweck"])
    if f["q"]:
        qs = qs.filter(benutzername__icontains=f["q"])
    page = Paginator(qs.order_by("-zeitpunkt", "-pk"), 50).get_page(request.GET.get("page"))
    return render(request, "zeiterfassung/zugriffe.html", {
        "aktiv": "zugriffe", "page_obj": page, "f": f, "bereiche": Zugriff.Bereich.choices,
        "zwecke": Zugriff.Zweck.choices, "r": _rechte(request.user)})


@recht_erforderlich(M)
def loeschlaeufe(request):
    bv = services.aktive_bv()
    vorschau = None
    if bv and request.GET.get("vorschau") == "1" and hat_recht(request.user, M, "loeschen"):
        vorschau = services.loeschlauf(trocken=True)
    page = Paginator(Loeschlauf.objects.all(), 50).get_page(request.GET.get("page"))
    return render(request, "zeiterfassung/loeschlaeufe.html", {
        "aktiv": "loeschen", "page_obj": page, "bv": bv, "vorschau": vorschau,
        "stichtage": services.stichtage(bv) if bv else {}, "r": _rechte(request.user)})


@recht_erforderlich(M, "loeschen")
@require_POST
def loeschlauf(request):
    try:
        lauf = services.loeschlauf(benutzer=request.user)
    except ZeitFehler as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Löschlauf durchgeführt: {lauf.summe} Datensatz/-sätze gelöscht.")
    return redirect("zeiterfassung:loeschlaeufe")
