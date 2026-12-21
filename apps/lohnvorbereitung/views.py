"""Oberfläche Lohnvorbereitung (P6 C4): Lohnperioden (anlegen → ermitteln → prüfen → freigeben, Korrekturversion),
Bewegungen und Prüfergebnis je Person, Abgleich mit aktuellen Quelldaten, Übergabe (Vorschau, explizite Freigabe,
archivierte Exportdatei), Mindestlohn-Regelstände, Lohnarten, manuelle Bewegungen und Lohnprotokoll.
Rechte siehe ``apps.py`` (Modul ``lohnvorbereitung``)."""
from collections import OrderedDict

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import (ErfassungForm, KorrekturForm, LohnartForm, MindestlohnForm, PeriodeFilterForm, PeriodeForm,
                    UebergabeForm, VermerkForm)
from .models import (Erfassung, Exportprofil, LohnFehler, Lohnart, Lohnperiode, Lohnprotokoll, Mindestlohnsatz,
                     Personenergebnis, Uebergabe)

MODUL = services.MODUL
AKTIONEN = ("lesen", "anlegen", "aendern", "freigeben", "loeschen")


def _rechte(user):
    return {a: hat_recht(user, MODUL, a) for a in AKTIONEN}


def _fehler(request, exc):
    if isinstance(exc, ValidationError):
        messages.error(request, " ".join(exc.messages))
    else:
        messages.error(request, str(exc))


def _seite(request, qs, n=50):
    return Paginator(qs, n).get_page(request.GET.get("page"))


def dashboard_hinweise(request):
    """Hinweise für die Startseite (über ``erp_modul['dashboard']``)."""
    h = []
    if hat_recht(request.user, MODUL, "freigeben"):
        n = Lohnperiode.objects.filter(status=Lohnperiode.Status.GEPRUEFT).count()
        if n:
            h.append({"stufe": "info", "text": f"{n} geprüfte Lohnperiode(n) warten auf die Freigabe.",
                      "url": reverse("lohnvorbereitung:index") + "?status=GEPRUEFT"})
        n = Mindestlohnsatz.objects.filter(status=Mindestlohnsatz.Status.ENTWURF).count()
        if n:
            h.append({"stufe": "warning", "text": f"{n} Mindestlohn-Regelstand/-stände warten auf die Freigabe.",
                      "url": reverse("lohnvorbereitung:mindestlohn")})
    return h


# ------------------------------------------------------------------ Lohnperioden

@recht_erforderlich(MODUL)
def index(request):
    form = PeriodeFilterForm(request.GET or None)
    qs = Lohnperiode.objects.annotate(
        personen=Count("ergebnisse", distinct=True),
        verstoesse=Count("ergebnisse", filter=Q(ergebnisse__status=Personenergebnis.Status.VERSTOSS), distinct=True),
        uebergaben_anzahl=Count("uebergaben", distinct=True)).order_by("-monat", "-version")
    if form.is_valid():
        if form.cleaned_data.get("status"):
            qs = qs.filter(status=form.cleaned_data["status"])
        if form.cleaned_data.get("jahr"):
            qs = qs.filter(monat__year=form.cleaned_data["jahr"])
    return render(request, "lohnvorbereitung/index.html", {
        "form": form, "page_obj": _seite(request, qs), "r": _rechte(request.user), "neu_form": PeriodeForm(),
        "hinweise": services.mindestlohn_hinweise(), "hinweis_recht": services.HINWEIS_RECHT})


@require_POST
@recht_erforderlich(MODUL, "anlegen")
def periode_neu(request):
    form = PeriodeForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Bitte einen gültigen Monat angeben.")
        return redirect("lohnvorbereitung:index")
    try:
        p = services.periode_anlegen(form.cleaned_data["monat"], request.user)
    except LohnFehler as exc:
        _fehler(request, exc)
        return redirect("lohnvorbereitung:index")
    messages.success(request, f"Lohnperiode {p.nummer} für {p.monat:%m/%Y} angelegt.")
    return redirect("lohnvorbereitung:periode", p.pk)


def _summen(periode):
    """Summen je Lohnart (Übersicht der Periode)."""
    return (periode.positionen.values("lohnart_schluessel", "lohnart_bezeichnung", "kategorie", "einheit",
                                      "anrechenbar")
            .annotate(personen=Count("mitarbeiter", distinct=True), menge=Sum("menge"), betrag=Sum("betrag"))
            .order_by("lohnart_schluessel", "lohnart_bezeichnung"))


@recht_erforderlich(MODUL)
def periode_detail(request, pk):
    periode = get_object_or_404(Lohnperiode.objects.select_related(
        "vorgaenger", "erstellt_von", "ermittelt_von", "geprueft_von", "freigegeben_von"), pk=pk)
    ergebnisse = periode.ergebnisse.select_related("mitarbeiter").order_by("mitarbeiter__personalnummer")
    zaehler = OrderedDict((s.value, 0) for s in Personenergebnis.Status)
    for status, n in ergebnisse.values_list("status").annotate(n=Count("pk")).order_by():
        zaehler[status] = n
    return render(request, "lohnvorbereitung/periode_detail.html", {
        "periode": periode, "r": _rechte(request.user), "ergebnisse": ergebnisse,
        "zaehler": [(Personenergebnis.Status(k).label, k, n) for k, n in zaehler.items()],
        "summen": _summen(periode), "hinweise": services.periode_hinweise(periode),
        "hinweis_recht": services.HINWEIS_RECHT, "vergleich": services.vergleich_vorversion(periode),
        "nachfolger": Lohnperiode.objects.filter(vorgaenger=periode).first(),
        "uebergaben": periode.uebergaben.select_related("profil"),
        "pruefsumme_ok": (services.pruefsumme_periode(periode) == periode.pruefsumme) if periode.pruefsumme else None,
        "korrektur_form": KorrekturForm()})


def _aktion(request, pk, funktion, erfolg):
    periode = get_object_or_404(Lohnperiode, pk=pk)
    try:
        periode = funktion(periode, request.user)
    except LohnFehler as exc:
        _fehler(request, exc)
    else:
        messages.success(request, erfolg.format(p=periode))
    return redirect("lohnvorbereitung:periode", pk)


@require_POST
@recht_erforderlich(MODUL, "anlegen")
def periode_ermitteln(request, pk):
    return _aktion(request, pk, services.ermitteln, "Periode {p.nummer} ermittelt – bitte Ergebnisse prüfen.")


@require_POST
@recht_erforderlich(MODUL, "aendern")
def periode_pruefen(request, pk):
    return _aktion(request, pk, services.pruefung_abschliessen,
                   "Prüfung abgeschlossen – die Freigabe muss eine andere Person erteilen.")


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def periode_freigeben(request, pk):
    return _aktion(request, pk, services.freigeben,
                   "Periode {p.nummer} freigegeben – ab jetzt unveränderlich (Prüfsumme gespeichert).")


@require_POST
@recht_erforderlich(MODUL, "aendern")
def periode_korrektur(request, pk):
    periode = get_object_or_404(Lohnperiode, pk=pk)
    form = KorrekturForm(request.POST)
    form.is_valid()
    try:
        neu = services.korrektur_anlegen(periode, form.cleaned_data.get("grund", ""), request.user)
    except LohnFehler as exc:
        _fehler(request, exc)
        return redirect("lohnvorbereitung:periode", pk)
    messages.success(request, f"Korrekturversion {neu.nummer} (Version {neu.version}) angelegt – bitte ermitteln.")
    return redirect("lohnvorbereitung:periode", neu.pk)


@require_POST
@recht_erforderlich(MODUL, "loeschen")
def periode_loeschen(request, pk):
    periode = get_object_or_404(Lohnperiode, pk=pk)
    try:
        services.periode_loeschen(periode, request.user)
    except LohnFehler as exc:
        _fehler(request, exc)
        return redirect("lohnvorbereitung:periode", pk)
    messages.success(request, f"Lohnperiode {periode.nummer} gelöscht.")
    return redirect("lohnvorbereitung:index")


@recht_erforderlich(MODUL, "freigeben")
def periode_abweichungen(request, pk):
    periode = get_object_or_404(Lohnperiode, pk=pk)
    if periode.status == Lohnperiode.Status.OFFEN:
        messages.info(request, "Die Periode ist noch nicht ermittelt.")
        return redirect("lohnvorbereitung:periode", pk)
    try:
        zeilen = services.abweichungen(periode, request.user)
    except LohnFehler as exc:
        _fehler(request, exc)
        return redirect("lohnvorbereitung:periode", pk)
    return render(request, "lohnvorbereitung/abweichungen.html", {
        "periode": periode, "zeilen": zeilen, "r": _rechte(request.user)})


@recht_erforderlich(MODUL)
def person(request, pk, ma):
    ergebnis = get_object_or_404(Personenergebnis.objects.select_related("periode", "mitarbeiter"),
                                 periode_id=pk, mitarbeiter_id=ma)
    r = _rechte(request.user)
    return render(request, "lohnvorbereitung/person.html", {
        "ergebnis": ergebnis, "periode": ergebnis.periode, "r": r,
        "positionen": ergebnis.periode.positionen.filter(mitarbeiter_id=ma).order_by("lohnart_schluessel", "pk"),
        "vermerk_form": VermerkForm(initial={"vermerk": ergebnis.vermerk})
        if r["aendern"] and ergebnis.periode.status == Lohnperiode.Status.ERMITTELT else None,
        "hinweis_recht": services.HINWEIS_RECHT})


@require_POST
@recht_erforderlich(MODUL, "aendern")
def vermerk(request, pk):
    ergebnis = get_object_or_404(Personenergebnis.objects.select_related("periode", "mitarbeiter"), pk=pk)
    form = VermerkForm(request.POST)
    form.is_valid()
    try:
        services.vermerk_speichern(ergebnis, form.cleaned_data.get("vermerk", ""), request.user)
    except LohnFehler as exc:
        _fehler(request, exc)
    else:
        messages.success(request, "Vermerk gespeichert.")
    return redirect("lohnvorbereitung:person", ergebnis.periode_id, ergebnis.mitarbeiter_id)


# ------------------------------------------------------------------ Übergabe

@recht_erforderlich(MODUL, "freigeben")
def uebergabe(request, pk):
    """GET: Übergabedaten im gewählten Format anzeigen. POST: explizit freigeben und Exportdatei archivieren."""
    periode = get_object_or_404(Lohnperiode, pk=pk)
    if periode.status != Lohnperiode.Status.FREIGEGEBEN:
        messages.error(request, "Übergeben werden kann nur die wirksame freigegebene Periode.")
        return redirect("lohnvorbereitung:periode", pk)
    daten = request.POST if request.method == "POST" else (request.GET or None)
    form = UebergabeForm(daten)
    if not form.is_bound:
        erstes = Exportprofil.objects.filter(aktiv=True).first()
        form = UebergabeForm(initial={"profil": erstes.pk if erstes else None})
        profil = erstes
    else:
        form.is_valid()
        profil = form.cleaned_data.get("profil")
    if request.method == "POST" and profil is not None:
        try:
            u = services.uebergabe_freigeben(periode, profil, request.user,
                                             bestaetigt=form.cleaned_data.get("bestaetigt", False),
                                             bestaetigung=form.cleaned_data.get("bestaetigung", ""))
        except LohnFehler as exc:
            _fehler(request, exc)
        else:
            messages.success(request, f"Übergabe {u.nummer} freigegeben und archiviert (SHA-256 {u.sha256[:12]}…).")
            return redirect("lohnvorbereitung:uebergaben")
    zeilen, ohne, vorschau = [], [], ""
    if profil is not None:
        zeilen, ohne = services.uebergabe_daten(periode, profil)
        vorschau = services.exportinhalt(periode, profil, zeilen[:30]).decode(profil.kodierung, errors="replace")
    return render(request, "lohnvorbereitung/uebergabe.html", {
        "periode": periode, "form": form, "profil": profil, "zeilen": zeilen, "ohne": ohne, "vorschau": vorschau,
        "bisher": periode.uebergaben.select_related("profil"), "r": _rechte(request.user),
        "hinweis_recht": services.HINWEIS_RECHT})


@recht_erforderlich(MODUL)
def uebergaben(request):
    qs = Uebergabe.objects.select_related("periode", "profil").order_by("-freigegeben_am", "-pk")
    return render(request, "lohnvorbereitung/uebergaben.html", {"page_obj": _seite(request, qs),
                                                                 "r": _rechte(request.user)})


@recht_erforderlich(MODUL, "freigeben")
def uebergabe_datei(request, pk):
    u = get_object_or_404(Uebergabe.objects.select_related("periode"), pk=pk)
    if not services.datei_pruefen(u):
        raise Http404("Exportdatei fehlt oder ihr SHA-256 stimmt nicht – bitte erp_pruefen ausführen.")
    services.download_protokollieren(u, request.user)
    datei = u.datei.open("rb")
    typ = "text/csv" if u.format == Exportprofil.Format.CSV else "text/plain"
    return FileResponse(datei, content_type=f"{typ}; charset={u.profil_daten.get('kodierung', 'utf-8')}",
                        as_attachment=True, filename=u.dateiname)


# ------------------------------------------------------------------ Mindestlohn-Regelstände

@recht_erforderlich(MODUL)
def mindestlohn(request):
    qs = Mindestlohnsatz.objects.select_related("erfasst_von", "freigegeben_von").order_by("-gueltig_ab")
    return render(request, "lohnvorbereitung/mindestlohn.html", {
        "page_obj": _seite(request, qs), "r": _rechte(request.user), "hinweise": services.mindestlohn_hinweise(),
        "aktuell": services.satz_am(services.mindestlohn_saetze(), timezone.localdate())})


def _formular(request, form, titel, zurueck, speichern, erfolg, ziel, text=""):
    if request.method == "POST" and form.is_valid():
        try:
            obj = form.save(commit=False)
            obj.full_clean()
            speichern(obj, request.user)
        except (LohnFehler, ValidationError) as exc:
            _fehler(request, exc)
        else:
            messages.success(request, erfolg)
            return redirect(ziel)
    return render(request, "lohnvorbereitung/form.html", {"form": form, "titel": titel, "zurueck": zurueck,
                                                           "text": text})


@recht_erforderlich(MODUL, "anlegen")
def mindestlohn_neu(request):
    return _formular(request, MindestlohnForm(request.POST or None), "Neuer Mindestlohn-Regelstand",
                     reverse("lohnvorbereitung:mindestlohn"), services.mindestlohn_speichern,
                     "Regelstand als Entwurf gespeichert – Freigabe durch eine zweite Person erforderlich.",
                     "lohnvorbereitung:mindestlohn",
                     "Der Satz wird erst nach Freigabe durch eine andere Person verwendet. Neue Sätze vor Beginn "
                     "des Abrechnungszeitraums eintragen.")


@recht_erforderlich(MODUL, "aendern")
def mindestlohn_bearbeiten(request, pk):
    satz = get_object_or_404(Mindestlohnsatz, pk=pk)
    if satz.freigegeben:
        messages.error(request, "Freigegebene Regelstände sind unveränderlich.")
        return redirect("lohnvorbereitung:mindestlohn")
    return _formular(request, MindestlohnForm(request.POST or None, instance=satz),
                     f"Regelstand ab {satz.gueltig_ab:%d.%m.%Y} bearbeiten", reverse("lohnvorbereitung:mindestlohn"),
                     services.mindestlohn_speichern, "Entwurf gespeichert.", "lohnvorbereitung:mindestlohn")


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def mindestlohn_freigeben(request, pk):
    satz = get_object_or_404(Mindestlohnsatz, pk=pk)
    try:
        services.mindestlohn_freigeben(satz, request.user)
    except LohnFehler as exc:
        _fehler(request, exc)
    else:
        messages.success(request, f"Regelstand ab {satz.gueltig_ab:%d.%m.%Y} freigegeben.")
    return redirect("lohnvorbereitung:mindestlohn")


@require_POST
@recht_erforderlich(MODUL, "loeschen")
def mindestlohn_loeschen(request, pk):
    satz = get_object_or_404(Mindestlohnsatz, pk=pk)
    try:
        services.mindestlohn_loeschen(satz, request.user)
    except LohnFehler as exc:
        _fehler(request, exc)
    else:
        messages.success(request, "Entwurf gelöscht.")
    return redirect("lohnvorbereitung:mindestlohn")


# ------------------------------------------------------------------ Lohnarten

@recht_erforderlich(MODUL)
def lohnarten(request):
    qs = Lohnart.objects.select_related("regel_freigegeben_von").order_by("-aktiv", "export_schluessel", "code")
    return render(request, "lohnvorbereitung/lohnarten.html", {"page_obj": _seite(request, qs, 100),
                                                                "r": _rechte(request.user)})


_LOHNART_TEXT = ("Jede Änderung der Regel (Kategorie, Einheit, Prozentsatz, Anrechenbarkeit, Lohnartennummer, aktiv) "
                 "hebt die fachliche Freigabe auf; bis zur erneuten Freigabe ist keine Ermittlung möglich. Bereits "
                 "ermittelte Perioden behalten ihre Momentaufnahme. Nachtzuschläge sind nie auf den Mindestlohn "
                 "anrechenbar.")


@recht_erforderlich(MODUL, "aendern")
def lohnart_neu(request):
    return _formular(request, LohnartForm(request.POST or None), "Neue Lohnart",
                     reverse("lohnvorbereitung:lohnarten"), services.lohnart_speichern,
                     "Lohnart gespeichert – Regel bitte fachlich freigeben.", "lohnvorbereitung:lohnarten",
                     _LOHNART_TEXT)


@recht_erforderlich(MODUL, "aendern")
def lohnart_bearbeiten(request, pk):
    lohnart = get_object_or_404(Lohnart, pk=pk)
    return _formular(request, LohnartForm(request.POST or None, instance=lohnart),
                     f"Lohnart {lohnart.code} bearbeiten", reverse("lohnvorbereitung:lohnarten"),
                     services.lohnart_speichern, "Lohnart gespeichert.", "lohnvorbereitung:lohnarten", _LOHNART_TEXT)


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def lohnart_freigeben(request, pk):
    lohnart = get_object_or_404(Lohnart, pk=pk)
    try:
        services.lohnart_freigeben(lohnart, request.user)
    except (LohnFehler, ValidationError) as exc:
        _fehler(request, exc)
    else:
        messages.success(request, f"Regel der Lohnart {lohnart.code} freigegeben.")
    return redirect("lohnvorbereitung:lohnarten")


# ------------------------------------------------------------------ Manuelle Bewegungen

@recht_erforderlich(MODUL)
def erfassungen(request):
    qs = Erfassung.objects.select_related("mitarbeiter", "lohnart", "erfasst_von").order_by(
        "-monat", "mitarbeiter__personalnummer", "pk")
    return render(request, "lohnvorbereitung/erfassungen.html", {"page_obj": _seite(request, qs),
                                                                  "r": _rechte(request.user)})


def _erfassung_gespeichert(request, erfassung):
    nummer = services.monat_freigegeben(erfassung.monat)
    if nummer:
        messages.warning(request, f"Für {erfassung.monat:%m/%Y} ist die Periode {nummer} bereits freigegeben – die "
                                  f"Bewegung wirkt erst über eine Korrekturversion.")


@recht_erforderlich(MODUL, "anlegen")
def erfassung_neu(request):
    form = ErfassungForm(request.POST or None)
    antwort = _formular(request, form, "Neue manuelle Bewegung", reverse("lohnvorbereitung:erfassungen"),
                        services.erfassung_speichern, "Bewegung gespeichert.", "lohnvorbereitung:erfassungen",
                        "Prämien und Zulagen eines Monats. Begründung bzw. Beleg ist Pflicht und wird protokolliert.")
    if antwort.status_code == 302:
        _erfassung_gespeichert(request, form.instance)
    return antwort


@recht_erforderlich(MODUL, "anlegen")
def erfassung_bearbeiten(request, pk):
    erfassung = get_object_or_404(Erfassung, pk=pk)
    form = ErfassungForm(request.POST or None, instance=erfassung)
    antwort = _formular(request, form, "Manuelle Bewegung bearbeiten", reverse("lohnvorbereitung:erfassungen"),
                        services.erfassung_speichern, "Bewegung gespeichert.", "lohnvorbereitung:erfassungen")
    if antwort.status_code == 302:
        _erfassung_gespeichert(request, form.instance)
    return antwort


@require_POST
@recht_erforderlich(MODUL, "loeschen")
def erfassung_loeschen(request, pk):
    erfassung = get_object_or_404(Erfassung.objects.select_related("mitarbeiter", "lohnart"), pk=pk)
    services.erfassung_loeschen(erfassung, request.user)
    _erfassung_gespeichert(request, erfassung)
    messages.success(request, "Bewegung gelöscht.")
    return redirect("lohnvorbereitung:erfassungen")


# ------------------------------------------------------------------ Protokoll

@recht_erforderlich(MODUL, "freigeben")
def protokoll(request):
    qs = Lohnprotokoll.objects.order_by("-pk")
    return render(request, "lohnvorbereitung/protokoll.html", {"page_obj": _seite(request, qs),
                                                                "r": _rechte(request.user)})
