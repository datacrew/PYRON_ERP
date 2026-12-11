"""Oberfläche Intrastat (P5 C2): Übersicht mit Schwellenprüfung und Monatsstatus, Meldungen (erzeugen, prüfen,
korrigieren, abschließen, berichtigen, verwerfen), Exportdateien und Einstellungen."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import BerichtigungForm, EinstellungForm, MeldungNeuForm, PositionForm
from .models import IntrastatEinstellung, IntrastatFehler, Intrastatmeldung, Intrastatposition

MODUL = "intrastat"


def _nav(request, aktiv):
    u = request.user
    return {"aktiv": aktiv, "darf_anlegen": hat_recht(u, MODUL, "anlegen"), "darf_aendern": hat_recht(u, MODUL, "aendern"),
            "darf_freigeben": hat_recht(u, MODUL, "freigeben"), "darf_loeschen": hat_recht(u, MODUL, "loeschen")}


def _pruefe(request, aktion):
    if not hat_recht(request.user, MODUL, aktion):
        raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „{MODUL}“.")


def _letzte_monate(anzahl=12):
    t = services.heute()
    j, m = t.year, t.month
    monate = []
    for _ in range(anzahl):
        monate.append((j, m))
        j, m = (j - 1, 12) if m == 1 else (j, m - 1)
    return monate


@recht_erforderlich(MODUL)
def index(request):
    t = services.heute()
    try:
        jahr = int(request.GET.get("jahr") or t.year)
    except ValueError:
        jahr = t.year
    einst = IntrastatEinstellung.laden()
    schwellen = {jahr: services.schwellenpruefung(jahr, einst)}
    monate = _letzte_monate()
    for j in {j for j, _ in monate} - set(schwellen):
        schwellen[j] = services.schwellenpruefung(j, einst)
    vorhanden = {}
    for m in Intrastatmeldung.objects.filter(jahr__in={j for j, _ in monate}).order_by("pk"):
        if (m.jahr, m.monat) in monate:
            vorhanden.setdefault((m.richtung, m.jahr, m.monat), []).append(m)
    zeilen = []
    for j, mo in monate:
        zeile = {"jahr": j, "monat": mo, "name": services.MONATSNAMEN[mo - 1], "frist": services.abgabefrist(j, mo),
                 "vorbei": services.monat_vorbei(j, mo), "richtungen": []}
        for r in (services.EINGANG, services.VERSENDUNG):
            zeile["richtungen"].append({"richtung": r, "pflichtig": services.meldepflichtig(r, j, mo, schwellen[j]),
                                        "meldungen": vorhanden.get((r, j, mo), [])})
        zeilen.append(zeile)
    return render(request, "intrastat/index.html", {**_nav(request, "index"), "jahr": jahr,
                                                    "schwellen": schwellen[jahr], "zeilen": zeilen, "einst": einst,
                                                    "jahre": range(t.year, t.year - 4, -1)})


@recht_erforderlich(MODUL)
def meldungen(request):
    f = {k: request.GET.get(k, "").strip() for k in ("richtung", "status", "jahr")}
    qs = Intrastatmeldung.objects.select_related("berichtigt", "abgeschlossen_von")
    if f["richtung"] in Intrastatmeldung.Richtung.values:
        qs = qs.filter(richtung=f["richtung"])
    if f["status"] in Intrastatmeldung.Status.values:
        qs = qs.filter(status=f["status"])
    if f["jahr"].isdigit():
        qs = qs.filter(jahr=int(f["jahr"]))
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "intrastat/meldungen.html", {**_nav(request, "meldungen"), "page_obj": seite, "f": f,
                                                        "richtungen": Intrastatmeldung.Richtung.choices,
                                                        "stati": Intrastatmeldung.Status.choices})


@recht_erforderlich(MODUL, "anlegen")
def meldung_neu(request):
    t = services.heute()
    vormonat = (t.year - 1, 12) if t.month == 1 else (t.year, t.month - 1)
    initial = {"richtung": request.GET.get("richtung") or "VERSENDUNG",
               "jahr": request.GET.get("jahr") or vormonat[0], "monat": request.GET.get("monat") or vormonat[1]}
    form = MeldungNeuForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            m = services.meldung_erzeugen(d["richtung"], d["jahr"], d["monat"], request.user)
        except IntrastatFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Meldung {m.nummer} erfasst: {m.anzahl_positionen} Position(en).")
            return redirect("intrastat:meldung_detail", m.pk)
    return render(request, "intrastat/meldung_neu.html", {**_nav(request, "meldungen"), "form": form})


@recht_erforderlich(MODUL)
def meldung_detail(request, pk):
    m = get_object_or_404(Intrastatmeldung.objects.select_related("berichtigt", "erstellt_von", "abgeschlossen_von"),
                          pk=pk)
    berichtigung_form = BerichtigungForm()
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        recht = {"aktualisieren": "anlegen", "berichtigen": "anlegen", "abschliessen": "freigeben",
                 "verwerfen": "loeschen"}.get(aktion)
        if not recht:
            raise Http404("Unbekannte Aktion.")
        _pruefe(request, recht)
        try:
            if aktion == "aktualisieren":
                services.aktualisieren(m)
                messages.success(request, "Daten neu erfasst.")
            elif aktion == "abschliessen":
                services.abschliessen(m, request.user)
                messages.success(request, "Meldung abgeschlossen, Exportdateien archiviert.")
            elif aktion == "verwerfen":
                services.verwerfen(m)
                messages.success(request, f"Entwurf {m.nummer} verworfen.")
                return redirect("intrastat:meldungen")
            else:
                berichtigung_form = BerichtigungForm(request.POST)
                if berichtigung_form.is_valid():
                    neu = services.berichtigung_anlegen(m, berichtigung_form.cleaned_data["grund"], request.user)
                    messages.success(request, f"Berichtigungsmeldung {neu.nummer} angelegt.")
                    return redirect("intrastat:meldung_detail", neu.pk)
                raise IntrastatFehler("Bitte den Grund der Berichtigung angeben.")
            return redirect("intrastat:meldung_detail", m.pk)
        except IntrastatFehler as exc:
            messages.error(request, str(exc))
    positionen = list(m.positionen.order_by("nr"))
    pruefung = services.pruefen(m, positionen=positionen) if m.ist_entwurf else []
    quellen = m.quellen.select_related("position", "artikel", "partner").order_by("position__nr", "datum", "pk")
    return render(request, "intrastat/meldung_detail.html", {
        **_nav(request, "meldungen"), "m": m, "positionen": positionen, "pruefung": pruefung,
        "hat_fehler": services.hat_fehler(pruefung), "quellen": quellen[:500], "anzahl_quellen": quellen.count(),
        "berichtigung_form": berichtigung_form, "monat_vorbei": services.monat_vorbei(m.jahr, m.monat),
        "berichtigungen": m.berichtigungen.order_by("pk"),
        "offener_entwurf": Intrastatmeldung.objects.filter(richtung=m.richtung, jahr=m.jahr, monat=m.monat,
                                                           status=Intrastatmeldung.Status.ENTWURF).first()})


@recht_erforderlich(MODUL)
def download(request, pk, format_):
    m = get_object_or_404(Intrastatmeldung, pk=pk)
    try:
        inhalt, name, typ = services.export_inhalt(m, format_)
    except IntrastatFehler as exc:
        raise Http404(str(exc)) from exc
    antwort = HttpResponse(inhalt.encode("utf-8"), content_type=typ)
    antwort["Content-Disposition"] = f'attachment; filename="{name}"'
    return antwort


@recht_erforderlich(MODUL, "aendern")
def position_bearbeiten(request, pk):
    pos = get_object_or_404(Intrastatposition.objects.select_related("meldung")
                            .annotate(vorgaenge=Count("quellen")), pk=pk)
    m = pos.meldung
    if not m.ist_entwurf:
        messages.error(request, "Positionen abgeschlossener Meldungen sind unveränderbar – Berichtigung anlegen.")
        return redirect("intrastat:meldung_detail", m.pk)
    form = PositionForm(request.POST or None, instance=pos)
    if request.method == "POST":
        try:
            if request.POST.get("aktion") == "entfernen":
                services.position_entfernen(pos)
                messages.success(request, f"Position {pos.nr} entfernt.")
                return redirect("intrastat:meldung_detail", m.pk)
            if form.is_valid():
                services.position_aendern(pos, form.cleaned_data)
                messages.success(request, f"Position {pos.nr} korrigiert.")
                return redirect("intrastat:meldung_detail", m.pk)
        except IntrastatFehler as exc:
            form.add_error(None, str(exc))
    return render(request, "intrastat/position.html", {**_nav(request, "meldungen"), "form": form, "pos": pos,
                                                       "m": m})


@recht_erforderlich(MODUL)
def einstellungen(request):
    einst = IntrastatEinstellung.laden()
    form = EinstellungForm(request.POST or None, instance=einst)
    if request.method == "POST":
        _pruefe(request, "aendern")
        if form.is_valid():
            obj = form.save(commit=False)
            obj.geaendert_von = request.user
            obj.save()
            messages.success(request, "Einstellungen gespeichert.")
            return redirect("intrastat:einstellungen")
    return render(request, "intrastat/einstellungen.html", {**_nav(request, "einstellungen"), "form": form,
                                                            "einst": einst})
