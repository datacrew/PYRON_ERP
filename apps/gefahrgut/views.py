"""Oberfläche Gefahrgut (P5 E4): Übersicht mit SDB-Warnungen, UN-Nummern-Stamm (inkl. CSV-Import), Gefahrgutdaten
der Artikel, Sicherheitsdatenblätter, Lieferschein-Prüfung mit 1000-Punkte-Berechnung, Beförderungspapiere,
Gefahrgut-Freigaben der Versanddienstleister und Protokoll.

Rechte: lesen; anlegen = Beförderungspapier erzeugen; aendern = Gefahrgutdaten pflegen; loeschen = stornieren/
entfernen."""
from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import ArtikelGefahrgutForm, FreigabeForm, SDBForm, StornoForm, UNImportForm, UNNummerForm
from .models import (ArtikelGefahrgut, Befoerderungskategorie, Befoerderungspapier, DienstleisterFreigabe, GGFehler,
                     GGProtokoll, Sicherheitsdatenblatt, UNNummer)

MODUL = "gefahrgut"


def _nav(request, aktiv):
    u = request.user
    return {"aktiv": aktiv, "darf_anlegen": hat_recht(u, MODUL, "anlegen"),
            "darf_aendern": hat_recht(u, MODUL, "aendern"), "darf_loeschen": hat_recht(u, MODUL, "loeschen")}


def _pruefe(request, aktion):
    if not hat_recht(request.user, MODUL, aktion):
        raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „{MODUL}“.")


def _seite(request, qs, n=50):
    return Paginator(qs, n).get_page(request.GET.get("page"))


@recht_erforderlich(MODUL)
def index(request):
    if request.method == "POST":
        _pruefe(request, "aendern")
        erg = services.sdb_pruefung(benutzer=request.user)
        messages.success(request, erg["meldung"])
        return redirect("gefahrgut:index")
    stati = services.sdb_status()
    warn = [s for s in stati if s.status != "OK"]
    warn.sort(key=lambda s: ({"VERALTET": 0, "FEHLT": 1, "BALD": 2}[s.status], s.artikel.artikelnummer))
    seit = timezone.now() - timedelta(days=30)
    papiere = Befoerderungspapier.objects.select_related("lieferung__beleg").order_by("-erstellt_am", "-pk")[:10]
    k = {"artikel": len(stati), "veraltet": sum(1 for s in stati if s.warnung),
         "bald": sum(1 for s in stati if s.status == "BALD"),
         "papiere": Befoerderungspapier.objects.filter(erstellt_am__gte=seit,
                                                       status=Befoerderungspapier.Status.ARCHIVIERT).count(),
         "un": UNNummer.objects.filter(aktiv=True).count()}
    return render(request, "gefahrgut/index.html", {**_nav(request, "index"), "k": k, "warn": warn[:25],
                                                    "papiere": papiere})


# ------------------------------------------------------------------ UN-Nummern

@recht_erforderlich(MODUL)
def un_liste(request):
    f = {k: request.GET.get(k, "").strip() for k in ("q", "klasse", "alle")}
    qs = UNNummer.objects.all()
    if f["alle"] != "1":
        qs = qs.filter(aktiv=True)
    if f["klasse"]:
        qs = qs.filter(klasse=f["klasse"])
    if f["q"]:
        q = f["q"].upper().replace("UN", "").strip()
        qs = qs.filter(Q(un_nummer__startswith=q) | Q(benennung__icontains=f["q"]))
    return render(request, "gefahrgut/un_liste.html", {**_nav(request, "un"), "page_obj": _seite(request, qs),
                                                       "f": f})


@recht_erforderlich(MODUL, "aendern")
def un_bearbeiten(request, pk=None):
    obj = get_object_or_404(UNNummer, pk=pk) if pk else None
    form = UNNummerForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        u = form.save()
        services.protokollieren(GGProtokoll.Aktion.UN, f"UN {u.un_nummer}", str(u), request.user)
        messages.success(request, f"{u} gespeichert.")
        return redirect("gefahrgut:un")
    return render(request, "gefahrgut/formular.html", {**_nav(request, "un"), "form": form, "zurueck": "gefahrgut:un",
                                                       "titel": f"UN-Nummer {obj.un_nummer} bearbeiten" if obj
                                                       else "Neue UN-Nummer"})


@recht_erforderlich(MODUL, "aendern")
def un_import(request):
    form = UNImportForm(request.POST or None, request.FILES or None)
    erg = None
    if request.method == "POST" and form.is_valid():
        try:
            erg = services.un_csv_importieren(form.cleaned_data["datei"].read(), benutzer=request.user)
            (messages.warning if erg.fehler else messages.success)(request, f"CSV-Import: {erg.meldung}.")
        except GGFehler as exc:
            form.add_error("datei", str(exc))
    return render(request, "gefahrgut/un_import.html", {**_nav(request, "un"), "form": form, "erg": erg})


@recht_erforderlich(MODUL)
def un_vorlage(request):
    antwort = HttpResponse(services.csv_vorlage(), content_type="text/csv; charset=utf-8")
    antwort["Content-Disposition"] = 'attachment; filename="un_nummern_vorlage.csv"'
    return antwort


# ------------------------------------------------------------------ Gefahrgutdaten am Artikel

@recht_erforderlich(MODUL)
def artikel_liste(request):
    f = {k: request.GET.get(k, "").strip() for k in ("q", "kategorie", "art")}
    qs = ArtikelGefahrgut.objects.select_related("artikel")
    if f["q"]:
        qs = qs.filter(Q(artikel__artikelnummer__icontains=f["q"]) | Q(artikel__bezeichnung__icontains=f["q"])
                       | Q(un_nummer__startswith=f["q"].upper().replace("UN", "").strip()))
    if f["kategorie"].isdigit():
        qs = qs.filter(befoerderungskategorie=int(f["kategorie"]))
    if f["art"] == "lq":
        qs = qs.filter(lq=True)
    elif f["art"] == "eq":
        qs = qs.filter(eq=True)
    elif f["art"] == "umwelt":
        qs = qs.filter(umweltgefaehrdend=True)
    return render(request, "gefahrgut/artikel_liste.html", {
        **_nav(request, "artikel"), "page_obj": _seite(request, qs), "f": f,
        "kategorien": Befoerderungskategorie.choices})


@recht_erforderlich(MODUL, "aendern")
def artikel_bearbeiten(request, pk=None):
    obj = get_object_or_404(ArtikelGefahrgut.objects.select_related("artikel"), pk=pk) if pk else None
    initial = {}
    if not obj and request.GET.get("artikel"):
        initial["artikel"] = request.GET["artikel"]
    form = ArtikelGefahrgutForm(request.POST or None, instance=obj, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            gg = services.artikel_speichern(form.save(commit=False), benutzer=request.user)
            messages.success(request, f"Gefahrgutdaten für {gg.artikel} gespeichert: {gg.befoerderungstext}")
            return redirect("gefahrgut:artikel")
        except GGFehler as exc:
            form.add_error("un_nummer", str(exc))
        except Exception as exc:  # ValidationError aus full_clean
            if hasattr(exc, "message_dict"):
                for feld, meldungen in exc.message_dict.items():
                    form.add_error(feld if feld in form.fields else None, meldungen)
            else:
                raise
    return render(request, "gefahrgut/formular.html", {
        **_nav(request, "artikel"), "form": form, "zurueck": "gefahrgut:artikel",
        "titel": f"Gefahrgutdaten {obj.artikel}" if obj else "Gefahrgutdaten für einen Artikel erfassen",
        "hinweis": "ADR 2025 – Angaben vor Produktivbetrieb durch den Gefahrgutbeauftragten prüfen lassen."})


@recht_erforderlich(MODUL, "loeschen")
def artikel_entfernen(request, pk):
    if request.method != "POST":
        raise Http404
    gg = get_object_or_404(ArtikelGefahrgut.objects.select_related("artikel"), pk=pk)
    services.artikel_entfernen(gg, benutzer=request.user)
    messages.success(request, "Gefahrgutdaten entfernt.")
    return redirect("gefahrgut:artikel")


# ------------------------------------------------------------------ Sicherheitsdatenblätter

@recht_erforderlich(MODUL)
def sdb_liste(request):
    status = request.GET.get("status", "")
    stati = services.sdb_status()
    if status == "WARNUNG":
        stati = [s for s in stati if s.warnung]
    elif status in ("OK", "BALD", "VERALTET", "FEHLT"):
        stati = [s for s in stati if s.status == status]
    stati.sort(key=lambda s: s.artikel.artikelnummer)
    return render(request, "gefahrgut/sdb_liste.html", {**_nav(request, "sdb"), "page_obj": _seite(request, stati),
                                                        "status": status})


@recht_erforderlich(MODUL)
def sdb_versionen(request, artikel_pk):
    from apps.stammdaten.models import Artikel

    artikel = get_object_or_404(Artikel, pk=artikel_pk)
    versionen = (Sicherheitsdatenblatt.objects.filter(artikel=artikel).select_related("dokument", "erstellt_von")
                 .order_by("sprache", "-ausgabedatum", "-pk"))
    aktuelle = set(Sicherheitsdatenblatt.objects.aktuell().filter(artikel=artikel).values_list("pk", flat=True))
    return render(request, "gefahrgut/sdb_versionen.html", {**_nav(request, "sdb"), "artikel": artikel,
                                                            "versionen": versionen, "aktuelle": aktuelle,
                                                            "heute": timezone.localdate()})


@recht_erforderlich(MODUL, "aendern")
def sdb_neu(request):
    initial = {"artikel": request.GET.get("artikel")} if request.GET.get("artikel") else {}
    form = SDBForm(request.POST or None, request.FILES or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            sdb = services.sdb_anlegen(d["artikel"], d["datei"].read(), d["datei"].name, version=d["version"],
                                       ausgabedatum=d["ausgabedatum"], sprache=d["sprache"],
                                       gueltig_bis=d["gueltig_bis"], ueberpruefung_monate=d["ueberpruefung_monate"],
                                       hersteller=d["hersteller"], bemerkung=d["bemerkung"], benutzer=request.user)
            messages.success(request, f"{sdb} gespeichert und im DMS ({sdb.dokument.nummer}) revisionssicher "
                                      f"archiviert.")
            return redirect("gefahrgut:sdb_versionen", sdb.artikel_id)
        except GGFehler as exc:
            form.add_error(None, str(exc))
    return render(request, "gefahrgut/formular.html", {
        **_nav(request, "sdb"), "form": form, "zurueck": "gefahrgut:sdb", "titel": "Sicherheitsdatenblatt hochladen",
        "multipart": True, "hinweis": "Erfasste Versionen sind unveränderbar. Eine neue Fassung bitte mit neuer "
                                      "Versionsnummer hochladen."})


@recht_erforderlich(MODUL)
def sdb_datei(request, pk):
    sdb = get_object_or_404(Sicherheitsdatenblatt.objects.select_related("dokument", "artikel"), pk=pk)
    try:
        daten, name = services.sdb_datei(sdb)
    except GGFehler as exc:
        messages.error(request, str(exc))
        return redirect("gefahrgut:sdb_versionen", sdb.artikel_id)
    antwort = HttpResponse(daten, content_type="application/pdf")
    antwort["Content-Disposition"] = f'inline; filename="{name}"'
    return antwort


# ------------------------------------------------------------------ Lieferscheine / Beförderungspapiere

@recht_erforderlich(MODUL)
def lieferscheine(request):
    from apps.vertrieb.models import Lieferung

    q = request.GET.get("q", "").strip()
    qs = Lieferung.objects.exclude(status=Lieferung.Status.STORNIERT)
    if q:
        qs = qs.filter(Q(beleg__nummer__icontains=q) | Q(name__icontains=q))
    qs = services.lieferungen_mit_gefahrgut(qs).order_by("-lieferdatum", "-pk")
    return render(request, "gefahrgut/lieferscheine.html", {**_nav(request, "lieferscheine"),
                                                            "page_obj": _seite(request, qs), "q": q})


@recht_erforderlich(MODUL)
def pruefung(request, lieferung_pk):
    from apps.vertrieb.models import Lieferung

    lf = get_object_or_404(Lieferung.objects.select_related("beleg", "auftrag"), pk=lieferung_pk)
    if request.method == "POST":
        _pruefe(request, "anlegen")
        try:
            papier = services.papier_erzeugen(lf, benutzer=request.user)
            messages.success(request, f"Beförderungspapier {papier.nummer} erzeugt und archiviert.")
            return redirect("gefahrgut:papier", papier.pk)
        except GGFehler as exc:
            messages.error(request, str(exc))
        return redirect("gefahrgut:pruefung", lf.pk)
    p = services.lieferung_pruefen(lf)
    papiere = lf.befoerderungspapiere.order_by("-erstellt_am", "-pk")
    gg_ids = ",".join(str(x.gg.pk) for x in p.positionen)
    return render(request, "gefahrgut/pruefung.html", {**_nav(request, "lieferscheine"), "lf": lf, "p": p,
                                                       "papiere": papiere, "gg_ids": gg_ids})


@recht_erforderlich(MODUL)
def papiere(request):
    f = {k: request.GET.get(k, "").strip() for k in ("q", "status")}
    qs = Befoerderungspapier.objects.select_related("lieferung__beleg", "erstellt_von")
    if f["status"] in Befoerderungspapier.Status.values:
        qs = qs.filter(status=f["status"])
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(lieferung__beleg__nummer__icontains=f["q"]))
    return render(request, "gefahrgut/papiere.html", {**_nav(request, "papiere"), "page_obj": _seite(request, qs),
                                                      "f": f, "stati": Befoerderungspapier.Status.choices})


@recht_erforderlich(MODUL)
def papier(request, pk):
    obj = get_object_or_404(Befoerderungspapier.objects.select_related("lieferung__beleg", "dokument", "erstellt_von",
                                                                       "storniert_von"), pk=pk)
    form = StornoForm(request.POST or None)
    if request.method == "POST":
        _pruefe(request, "loeschen")
        if form.is_valid():
            try:
                services.papier_stornieren(obj, form.cleaned_data["grund"], benutzer=request.user)
                messages.success(request, f"{obj.nummer} storniert.")
                return redirect("gefahrgut:papier", obj.pk)
            except GGFehler as exc:
                messages.error(request, str(exc))
    return render(request, "gefahrgut/papier.html", {**_nav(request, "papiere"), "obj": obj, "d": obj.daten,
                                                     "form": form})


@recht_erforderlich(MODUL)
def papier_pdf(request, pk):
    obj = get_object_or_404(Befoerderungspapier.objects.select_related("dokument"), pk=pk)
    try:
        daten, name = services.papier_pdf(obj)
    except GGFehler as exc:
        messages.error(request, str(exc))
        return redirect("gefahrgut:papier", obj.pk)
    antwort = HttpResponse(daten, content_type="application/pdf")
    antwort["Content-Disposition"] = f'inline; filename="{name}"'
    return antwort


# ------------------------------------------------------------------ Dienstleister-Freigaben / Protokoll

@recht_erforderlich(MODUL)
def freigaben(request):
    from apps.paketversand.models import Versanddienstleister

    if request.method == "POST":
        _pruefe(request, "aendern")
        dl = get_object_or_404(Versanddienstleister, pk=request.POST.get("dienstleister"))
        fg = DienstleisterFreigabe.objects.filter(dienstleister=dl).first() or DienstleisterFreigabe(dienstleister=dl)
        form = FreigabeForm(request.POST, instance=fg)
        if form.is_valid():
            fg = form.save()
            services.protokollieren(GGProtokoll.Aktion.FREIGABE, dl.code,
                                    f"Gefahrgut {'ja' if fg.gefahrgut_erlaubt else 'nein'}, LQ "
                                    f"{'ja' if fg.lq_erlaubt else 'nein'}, EQ {'ja' if fg.eq_erlaubt else 'nein'}",
                                    request.user)
            messages.success(request, f"Gefahrgut-Freigabe für {dl} gespeichert.")
        return redirect("gefahrgut:freigaben")
    dls = list(Versanddienstleister.objects.select_related("gefahrgut_freigabe").order_by("name"))
    zeilen = []
    for dl in dls:
        fg = getattr(dl, "gefahrgut_freigabe", None)
        zeilen.append((dl, fg))
    return render(request, "gefahrgut/freigaben.html", {**_nav(request, "freigaben"), "zeilen": zeilen})


@recht_erforderlich(MODUL)
def protokoll(request):
    qs = GGProtokoll.objects.select_related("benutzer")
    aktion = request.GET.get("aktion", "")
    if aktion in GGProtokoll.Aktion.values:
        qs = qs.filter(aktion=aktion)
    return render(request, "gefahrgut/protokoll.html", {**_nav(request, "protokoll"),
                                                        "page_obj": _seite(request, qs, 100), "aktion": aktion,
                                                        "aktionen": GGProtokoll.Aktion.choices})
