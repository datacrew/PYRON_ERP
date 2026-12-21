"""Oberfläche Qualifikationen (P6 C2): Qualifikationsmatrix, anonyme Abdeckung je Arbeitsplatz,
Verlängerungsplanung, Nachweise (Entwurf → Freigabe → Korrektur/Widerruf), Schulungen und Unterweisungen,
Protokoll und „Meine Qualifikationen“. Rechte siehe ``apps.py``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.stammdaten.models import Arbeitsplatz, Mitarbeiter

from . import services
from .forms import AbschlussForm, AbsageForm, FristenForm, MatrixFilterForm, NachweisForm, SchulungForm
from .models import Nachweis, Qualifikation, QualifikationFehler, Qualifikationsprotokoll, Schulung

MODUL = services.MODUL


def _rechte(user):
    return {a: hat_recht(user, MODUL, a) for a in ("lesen", "anlegen", "aendern", "freigeben", "loeschen")}


def _fehler(request, exc):
    messages.error(request, str(exc))


def dashboard_hinweise(request):
    """Hinweise für die Startseite (über ``erp_modul['dashboard']``)."""
    if not hat_recht(request.user, MODUL):
        return []
    eintraege = services.fristen(tage=services.HINWEIS_TAGE)
    abgelaufen = sum(1 for e in eintraege if e["code"] == services.ABGELAUFEN)
    h = []
    if abgelaufen:
        h.append({"stufe": "danger", "text": f"{abgelaufen} Qualifikationsnachweis(e) abgelaufen.",
                  "url": reverse("qualifikationen:fristen")})
    if len(eintraege) - abgelaufen:
        h.append({"stufe": "warning", "text": f"{len(eintraege) - abgelaufen} Qualifikationsnachweis(e) laufen in "
                                              f"den nächsten {services.HINWEIS_TAGE} Tagen ab.",
                  "url": reverse("qualifikationen:fristen")})
    unterdeckt = [a for a in services.abdeckung(Arbeitsplatz.objects.filter(aktiv=True).values_list("pk", flat=True))
                  if a["ampel"] == "unterdeckt"]
    if unterdeckt:
        h.append({"stufe": "warning", "text": f"{len(unterdeckt)} Pflichtanforderung(en) an Arbeitsplätzen "
                                              "unter der Mindestanzahl qualifizierter Personen.",
                  "url": reverse("qualifikationen:abdeckung")})
    return h


# ------------------------------------------------------------------ Matrix, Abdeckung, Fristen

@recht_erforderlich(MODUL)
def index(request):
    form = MatrixFilterForm(request.GET or None)
    w = form.werte()
    spalten = services.matrix_spalten(w["arbeitsplatz"])
    ma = Mitarbeiter.objects.filter(aktiv=True).order_by("nachname", "vorname", "personalnummer")
    if w["team"]:
        ma = ma.filter(pk__in=services.mitarbeiter_im_team(w["team"], w["datum"]))
    if w["q"]:
        ma = ma.filter(Q(nachname__icontains=w["q"]) | Q(vorname__icontains=w["q"])
                       | Q(personalnummer__icontains=w["q"]))
    seite = Paginator(ma, 50).get_page(request.GET.get("page"))
    return render(request, "qualifikationen/index.html", {
        "form": form, "w": w, "spalten": spalten, "page_obj": seite, "r": _rechte(request.user),
        "zeilen": services.matrix_zeilen(list(seite.object_list), spalten, w["datum"])})


@recht_erforderlich(MODUL)
def abdeckung(request):
    form = MatrixFilterForm(request.GET or None)
    datum = form.werte()["datum"]
    ids = Arbeitsplatz.objects.filter(aktiv=True).values_list("pk", flat=True)
    return render(request, "qualifikationen/abdeckung.html", {
        "form": form, "datum": datum, "zeilen": services.abdeckung(ids, datum, nur_pflicht=False),
        "r": _rechte(request.user)})


@recht_erforderlich(MODUL)
def fristen(request):
    form = FristenForm(request.GET or None)
    tage = qualifikation = None
    if form.is_valid():
        tage, qualifikation = form.cleaned_data.get("tage"), form.cleaned_data.get("qualifikation")
    return render(request, "qualifikationen/fristen.html", {
        "form": form, "tage": tage, "eintraege": services.fristen(tage=tage, qualifikation=qualifikation),
        "r": _rechte(request.user), "heute": timezone.localdate()})


@recht_erforderlich(MODUL)
def mitarbeiter(request, pk):
    ma = get_object_or_404(Mitarbeiter, pk=pk)
    return render(request, "qualifikationen/mitarbeiter.html", {
        "ma": ma, "status": services.mitarbeiter_status(ma), "r": _rechte(request.user),
        "nachweise": ma.qualifikationsnachweise.select_related("qualifikation", "korrektur_von", "freigegeben_von")
                       .order_by("-erstellt_am", "-pk"),
        "teilnahmen": ma.schulungsteilnahmen.select_related("schulung__qualifikation").order_by("-schulung__termin"),
        "ersetzt": set(ma.qualifikationsnachweise.filter(status=Nachweis.Status.FREIGEGEBEN,
                                                          korrektur_von__isnull=False)
                       .values_list("korrektur_von_id", flat=True))})


# ------------------------------------------------------------------ Nachweise

@recht_erforderlich(MODUL)
def nachweise(request):
    qs = Nachweis.objects.select_related("mitarbeiter", "qualifikation").order_by("-erstellt_am", "-pk")
    status = request.GET.get("status", "")
    if status in Nachweis.Status.values:
        qs = qs.filter(status=status)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(nummer__icontains=q) | Q(mitarbeiter__nachname__icontains=q)
                       | Q(mitarbeiter__personalnummer__icontains=q) | Q(qualifikation__bezeichnung__icontains=q))
    return render(request, "qualifikationen/nachweise.html", {
        "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")), "status": status, "q": q,
        "stati": Nachweis.Status.choices, "r": _rechte(request.user)})


def _vorschlag_setzen(n):
    if n.art == Nachweis.Art.ERTEILUNG and n.gueltig_bis is None and n.qualifikation_id:
        n.gueltig_bis = services.gueltig_bis_vorschlag(n.qualifikation, n.gueltig_ab)


def _nachweis_formular(request, n, titel):
    form = NachweisForm(request.POST or None, request.FILES or None, instance=n)
    if request.method == "POST" and form.is_valid():
        n = form.save(commit=False)
        _vorschlag_setzen(n)
        freigabe = "freigeben" in request.POST and hat_recht(request.user, MODUL, "freigeben")
        try:
            n = services.entwurf_speichern(n, request.user, datei=form.cleaned_data.get("datei"))
            if freigabe:
                n = services.freigeben(n, request.user)
        except QualifikationFehler as exc:
            _fehler(request, exc)
        else:
            messages.success(request, f"Nachweis {n.nummer} freigegeben." if freigabe else "Entwurf gespeichert.")
            return redirect("qualifikationen:nachweis", n.pk)
    return render(request, "qualifikationen/nachweis_form.html", {"form": form, "n": n, "titel": titel,
                                                                    "r": _rechte(request.user)})


@recht_erforderlich(MODUL, "anlegen")
def nachweis_neu(request):
    n = Nachweis(art=Nachweis.Art.ERTEILUNG)
    initial_ma, initial_q = request.GET.get("mitarbeiter"), request.GET.get("qualifikation")
    if request.method != "POST":
        n.mitarbeiter_id = int(initial_ma) if (initial_ma or "").isdigit() else None
        n.qualifikation_id = int(initial_q) if (initial_q or "").isdigit() else None
        n.erworben_am = n.gueltig_ab = timezone.localdate()
    return _nachweis_formular(request, n, "Neuer Qualifikationsnachweis")


@recht_erforderlich(MODUL, "aendern")
def nachweis_bearbeiten(request, pk):
    n = get_object_or_404(Nachweis.objects.select_related("mitarbeiter", "qualifikation", "korrektur_von"), pk=pk)
    if n.ist_freigegeben:
        messages.error(request, "Freigegebene Nachweise sind unveränderlich – bitte Korrektur oder Widerruf anlegen.")
        return redirect("qualifikationen:nachweis", n.pk)
    return _nachweis_formular(request, n, f"{n.get_art_display()} – {n.qualifikation.bezeichnung} "
                                          f"({n.mitarbeiter.name})")


@recht_erforderlich(MODUL)
def nachweis_detail(request, pk):
    n = get_object_or_404(Nachweis.objects.select_related("mitarbeiter", "qualifikation", "korrektur_von", "schulung",
                                                          "erstellt_von", "freigegeben_von"), pk=pk)
    folge = list(n.folgenachweise.select_related("freigegeben_von").order_by("pk"))
    return render(request, "qualifikationen/nachweis_detail.html", {
        "n": n, "r": _rechte(request.user), "folge": folge,
        "folge_freigegeben": any(f.ist_freigegeben for f in folge),
        "pruefsumme_ok": (services.pruefsumme_nachweis(n) == n.pruefsumme) if n.ist_freigegeben else None})


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def nachweis_freigeben(request, pk):
    n = get_object_or_404(Nachweis, pk=pk)
    try:
        n = services.freigeben(n, request.user)
    except QualifikationFehler as exc:
        _fehler(request, exc)
    else:
        messages.success(request, f"Nachweis {n.nummer} freigegeben – ab jetzt unveränderlich.")
    return redirect("qualifikationen:nachweis", pk)


@require_POST
@recht_erforderlich(MODUL, "loeschen")
def nachweis_loeschen(request, pk):
    n = get_object_or_404(Nachweis.objects.select_related("mitarbeiter", "qualifikation"), pk=pk)
    ma = n.mitarbeiter_id
    try:
        services.entwurf_loeschen(n, request.user)
    except QualifikationFehler as exc:
        _fehler(request, exc)
        return redirect("qualifikationen:nachweis", pk)
    messages.success(request, "Entwurf gelöscht (protokolliert).")
    return redirect("qualifikationen:mitarbeiter", ma)


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def nachweis_folge(request, pk, art):
    alt = get_object_or_404(Nachweis.objects.select_related("mitarbeiter", "qualifikation", "schulung"), pk=pk)
    art = Nachweis.Art.WIDERRUF if art == "widerruf" else Nachweis.Art.KORREKTUR
    try:
        neu = services.folge_entwurf(alt, art, request.user)
    except QualifikationFehler as exc:
        _fehler(request, exc)
        return redirect("qualifikationen:nachweis", pk)
    return redirect("qualifikationen:nachweis_bearbeiten", neu.pk)


def _ausliefern(n):
    if not n.datei:
        raise Http404("Keine Datei hinterlegt.")
    try:
        datei = n.datei.open("rb")
    except FileNotFoundError as exc:
        raise Http404("Datei nicht vorhanden.") from exc
    return FileResponse(datei, content_type=n.mime or "application/octet-stream", as_attachment=True,
                        filename=n.dateiname or "nachweis")


@recht_erforderlich(MODUL)
def nachweis_datei(request, pk):
    n = get_object_or_404(Nachweis.objects.select_related("mitarbeiter"), pk=pk)
    antwort = _ausliefern(n)
    services.nachweis_abgerufen(n, request.user)
    return antwort


# ------------------------------------------------------------------ Schulungen und Unterweisungen

@recht_erforderlich(MODUL)
def schulungen(request):
    qs = (Schulung.objects.select_related("qualifikation").annotate(anzahl=Count("teilnahmen"))
          .order_by("-termin", "-pk"))
    status = request.GET.get("status", "")
    if status in Schulung.Status.values:
        qs = qs.filter(status=status)
    return render(request, "qualifikationen/schulungen.html", {
        "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")), "status": status,
        "stati": Schulung.Status.choices, "r": _rechte(request.user), "heute": timezone.localdate()})


def _schulung_formular(request, s, titel):
    form = SchulungForm(request.POST or None, instance=s)
    if request.method == "POST" and form.is_valid():
        try:
            s = services.schulung_speichern(form.save(commit=False), form.cleaned_data["teilnehmer"], request.user)
        except QualifikationFehler as exc:
            _fehler(request, exc)
        else:
            messages.success(request, f"Schulung {s.nummer} gespeichert.")
            return redirect("qualifikationen:schulung", s.pk)
    return render(request, "qualifikationen/schulung_form.html", {"form": form, "s": s, "titel": titel})


@recht_erforderlich(MODUL, "anlegen")
def schulung_neu(request):
    s = Schulung()
    if request.method != "POST":
        q = Qualifikation.objects.filter(pk=request.GET.get("qualifikation") or 0).first()
        if q:
            s.qualifikation, s.titel = q, q.bezeichnung
        form_initial = [int(x) for x in request.GET.get("mitarbeiter", "").split(",") if x.isdigit()]
        form = SchulungForm(instance=s, initial={"teilnehmer": form_initial})
        return render(request, "qualifikationen/schulung_form.html",
                      {"form": form, "s": s, "titel": "Neue Schulung / Unterweisung"})
    return _schulung_formular(request, s, "Neue Schulung / Unterweisung")


@recht_erforderlich(MODUL, "aendern")
def schulung_bearbeiten(request, pk):
    s = get_object_or_404(Schulung, pk=pk)
    if not s.offen:
        messages.error(request, "Durchgeführte oder abgesagte Schulungen sind unveränderlich.")
        return redirect("qualifikationen:schulung", pk)
    return _schulung_formular(request, s, f"Schulung {s.nummer} bearbeiten")


@recht_erforderlich(MODUL)
def schulung_detail(request, pk):
    s = get_object_or_404(Schulung.objects.select_related("qualifikation", "erstellt_von", "abgeschlossen_von"), pk=pk)
    return render(request, "qualifikationen/schulung_detail.html", {
        "s": s, "teilnahmen": s.teilnahmen.select_related("mitarbeiter", "nachweis"), "r": _rechte(request.user),
        "absage": AbsageForm(), "heute": timezone.localdate()})


@recht_erforderlich(MODUL)
def schulung_liste(request, pk):
    """Druckbare Teilnehmer-/Unterschriftenliste (Unterweisungsnachweis auf Papier)."""
    s = get_object_or_404(Schulung.objects.select_related("qualifikation"), pk=pk)
    return render(request, "qualifikationen/schulung_liste.html", {
        "s": s, "teilnahmen": s.teilnahmen.select_related("mitarbeiter")})


@recht_erforderlich(MODUL, "freigeben")
def schulung_abschliessen(request, pk):
    s = get_object_or_404(Schulung.objects.select_related("qualifikation"), pk=pk)
    if not s.offen:
        messages.error(request, "Die Schulung ist bereits abgeschlossen oder abgesagt.")
        return redirect("qualifikationen:schulung", pk)
    form = AbschlussForm(request.POST or None, teilnahmen=s.teilnahmen.select_related("mitarbeiter"))
    if request.method == "POST" and form.is_valid():
        try:
            anzahl = services.schulung_abschliessen(s, form.ergebnisse(), request.user)
        except QualifikationFehler as exc:
            _fehler(request, exc)
        else:
            messages.success(request, f"Schulung {s.nummer} abgeschlossen; {anzahl} Nachweis(e) erzeugt.")
            return redirect("qualifikationen:schulung", pk)
    return render(request, "qualifikationen/schulung_abschluss.html", {"s": s, "form": form,
                                                                         "vorschlag": services.gueltig_bis_vorschlag(
                                                                             s.qualifikation, s.termin)})


@require_POST
@recht_erforderlich(MODUL, "aendern")
def schulung_absagen(request, pk):
    s = get_object_or_404(Schulung, pk=pk)
    form = AbsageForm(request.POST)
    try:
        if not form.is_valid():
            raise QualifikationFehler("Bitte einen Grund für die Absage angeben.")
        services.schulung_absagen(s, form.cleaned_data["grund"], request.user)
    except QualifikationFehler as exc:
        _fehler(request, exc)
    else:
        messages.success(request, f"Schulung {s.nummer} abgesagt.")
    return redirect("qualifikationen:schulung", pk)


# ------------------------------------------------------------------ Protokoll

@recht_erforderlich(MODUL, "freigeben")
def protokoll(request):
    qs = Qualifikationsprotokoll.objects.select_related("mitarbeiter")
    ma = None
    if (request.GET.get("mitarbeiter") or "").isdigit():
        ma = get_object_or_404(Mitarbeiter, pk=request.GET["mitarbeiter"])
        qs = qs.filter(mitarbeiter=ma)
    return render(request, "qualifikationen/protokoll.html", {
        "page_obj": Paginator(qs.order_by("-pk"), 50).get_page(request.GET.get("page")), "ma": ma,
        "r": _rechte(request.user)})


# ------------------------------------------------------------------ Meine Qualifikationen (eigene Daten)

@login_required
def meine(request):
    ma = getattr(request.user, "mitarbeiter", None)
    kontext = {"ma": ma}
    if ma is not None:
        kontext.update(
            status=services.mitarbeiter_status(ma),
            nachweise=ma.qualifikationsnachweise.filter(status=Nachweis.Status.FREIGEGEBEN)
            .select_related("qualifikation").order_by("-gueltig_ab", "-pk"),
            geplant=ma.schulungsteilnahmen.filter(schulung__status=Schulung.Status.GEPLANT,
                                                  schulung__termin__gte=timezone.localdate())
            .select_related("schulung__qualifikation").order_by("schulung__termin"))
    return render(request, "qualifikationen/meine.html", kontext)


@login_required
def meine_datei(request, pk):
    ma = getattr(request.user, "mitarbeiter", None)
    if ma is None:
        raise Http404
    n = get_object_or_404(Nachweis.objects.select_related("mitarbeiter"), pk=pk, mitarbeiter=ma,
                          status=Nachweis.Status.FREIGEGEBEN)
    antwort = _ausliefern(n)
    services.nachweis_abgerufen(n, request.user, selbst=True)
    return antwort
