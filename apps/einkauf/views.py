from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import HttpResponse
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from apps.stammdaten.models import Artikel, Geschaeftspartner

from . import katalog, services
from . import katalog_import as kimport
from .forms import (
    BanfForm, BanfUebernahmeForm, BestellungForm, KatalogImportForm, LieferantenartikelForm, PositionFormSet, StaffelFormSet, StornoForm,
)
from .models import Bestellanforderung, Bestellung, BestellPosition, EinkaufFehler, Lieferantenartikel
from .pdf import bestellung_pdf

M = "einkauf"


@recht_erforderlich(M)
def index(request):
    offen = list(services.offene_positionen())
    n_offen = Bestellung.objects.filter(typ=Bestellung.Typ.BESTELLUNG, status__in=Bestellung.OFFENE_STATI).count()
    n_entwurf = Bestellung.objects.filter(status=Bestellung.Status.ENTWURF).count()
    n_banf = Bestellanforderung.objects.filter(status=Bestellanforderung.Status.OFFEN).count()
    kacheln = [
        ("Bestellungen & Anfragen", "einkauf:liste", "bi-cart-check", f"{n_offen} offen · {n_entwurf} Entwürfe"),
        ("Liefertermine", "einkauf:termine", "bi-calendar-event",
         f"{len(offen)} offene Positionen · {sum(1 for p in offen if p.ueberfaellig)} überfällig"),
        ("Bestellvorschlag", "einkauf:vorschlag", "bi-lightbulb",
         f"{len(services.bestellvorschlaege())} Artikel unter Meldebestand"),
        ("Bestellanforderungen", "einkauf:banf_liste", "bi-card-checklist", f"{n_banf} offen"),
        ("Lieferantenkatalog", "einkauf:katalog_liste", "bi-journal-bookmark",
         f"{Lieferantenartikel.objects.filter(katalog.gueltig_filter()).count()} gültige Konditionen"),
    ]
    return render(request, "einkauf/index.html", {
        "kacheln": kacheln, "naechste": sorted(offen, key=lambda p: (p.termin is None, p.termin))[:10],
    })


@recht_erforderlich(M)
def liste(request):
    qs = Bestellung.objects.select_related("lieferant")
    for feld in ("typ", "status"):
        if request.GET.get(feld):
            qs = qs.filter(**{feld: request.GET[feld]})
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(nummer__icontains=q) | Q(lieferant__name__icontains=q) | Q(ihre_referenz__icontains=q))
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "einkauf/liste.html", {"page_obj": seite, "typen": Bestellung.Typ.choices,
                                                  "stati": Bestellung.Status.choices, "q": q})


def _speichern(request, bestellung):
    form = BestellungForm(request.POST or None, instance=bestellung)
    formset = PositionFormSet(request.POST or None, instance=bestellung, prefix="pos")
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            b = form.save(commit=False)
            if not b.pk:
                b.erstellt_von = request.user
            b.save()
            formset.instance = b
            formset.save()
            services.neu_nummerieren(b)
            b.berechne_summen()
            b.save()
        messages.success(request, f"{b} wurde gespeichert.")
        return redirect("einkauf:detail", b.pk)
    return render(request, "einkauf/formular.html", {"form": form, "formset": formset, "bestellung": bestellung})


@recht_erforderlich(M, "anlegen")
def neu(request):
    typ = request.GET.get("typ") if request.GET.get("typ") in Bestellung.Typ.values else Bestellung.Typ.BESTELLUNG
    return _speichern(request, Bestellung(typ=typ))


@recht_erforderlich(M, "aendern")
def bearbeiten(request, pk):
    b = get_object_or_404(Bestellung, pk=pk)
    if not b.ist_bearbeitbar:
        messages.error(request, f"{b} ist {b.get_status_display().lower()} und nicht mehr bearbeitbar.")
        return redirect("einkauf:detail", pk)
    return _speichern(request, b)


@recht_erforderlich(M)
def detail(request, pk):
    b = get_object_or_404(Bestellung.objects.select_related("lieferant", "zahlungsbedingung", "lieferort",
                                                            "anfrage"), pk=pk)
    u = request.user
    wareneingaenge = []
    if hat_recht(u, "wareneingang"):
        wareneingaenge = b.wareneingaenge.all()
    return render(request, "einkauf/detail.html", {
        "b": b, "positionen": b.positionen.select_related("artikel"), "steuer": b.steuer_aufstellung().items(),
        "storno_form": StornoForm(), "wareneingaenge": wareneingaenge,
        "darf_aendern": b.ist_bearbeitbar and hat_recht(u, M, "aendern"),
        "darf_loeschen": b.ist_bearbeitbar and hat_recht(u, M, "loeschen"),
        "darf_freigeben": hat_recht(u, M, "freigeben"),
        "darf_anlegen": hat_recht(u, M, "anlegen"),
        "darf_we": b.ist_offen and hat_recht(u, "wareneingang", "anlegen"),
    })


@require_POST
@recht_erforderlich(M, "freigeben")
def aktion(request, pk, was):
    b = get_object_or_404(Bestellung, pk=pk)
    try:
        if was == "freigeben":
            b = services.freigeben(b, request.user)
            messages.success(request, f"{b.get_typ_display()} freigegeben – Nummer {b.nummer}.")
        elif was == "stornieren":
            services.stornieren(b, request.user, request.POST.get("grund", ""))
            messages.success(request, f"{b} wurde storniert.")
        elif was == "bestellung":
            neu = services.anfrage_in_bestellung(b, request.user)
            messages.success(request, "Bestellentwurf aus der Anfrage erzeugt – bitte Preise prüfen.")
            return redirect("einkauf:detail", neu.pk)
        elif was == "abschliessen":
            pos = get_object_or_404(BestellPosition, pk=request.POST.get("position"), bestellung=b)
            services.restmenge_abschliessen(pos)
            messages.success(request, f"Restmenge von Pos. {pos.position} abgeschlossen.")
        else:
            messages.error(request, "Unbekannte Aktion.")
    except EinkaufFehler as exc:
        messages.error(request, str(exc))
    return redirect("einkauf:detail", pk)


@require_POST
@recht_erforderlich(M, "loeschen")
def loeschen(request, pk):
    b = get_object_or_404(Bestellung, pk=pk)
    if not b.ist_bearbeitbar:
        messages.error(request, "Nur Entwürfe können gelöscht werden.")
        return redirect("einkauf:detail", pk)
    b.delete()
    messages.success(request, "Entwurf gelöscht.")
    return redirect("einkauf:liste")


@recht_erforderlich(M)
def pdf(request, pk):
    b = get_object_or_404(Bestellung, pk=pk)
    antwort = HttpResponse(bestellung_pdf(b), content_type="application/pdf")
    antwort["Content-Disposition"] = f'inline; filename="{(b.nummer or f"entwurf-{b.pk}")}.pdf"'
    return antwort


@recht_erforderlich(M)
def termine(request):
    """Offene Bestellpositionen nach Liefertermin."""
    positionen = sorted(services.offene_positionen(), key=lambda p: (p.termin is None, p.termin, p.pk))
    return render(request, "einkauf/termine.html", {"positionen": positionen})


@recht_erforderlich(M)
def vorschlag(request):
    if request.method == "POST":
        if not hat_recht(request.user, M, "anlegen"):
            messages.error(request, "Dafür fehlt Ihnen das Recht „anlegen“.")
            return redirect("einkauf:vorschlag")
        ids = {int(i) for i in request.POST.getlist("artikel") if i.isdigit()}
        bestellungen, ohne = services.vorschlaege_bestellen(ids, request.user)
        for b in bestellungen:
            messages.success(request, f"{b} für {b.lieferant} angelegt.")
        if ohne:
            messages.warning(request, "Ohne bevorzugten Lieferanten übersprungen: "
                             + ", ".join(a.artikelnummer for a in ohne))
        if not bestellungen and not ohne:
            messages.info(request, "Keine Artikel ausgewählt.")
        return redirect("einkauf:liste" if bestellungen else "einkauf:vorschlag")
    return render(request, "einkauf/vorschlag.html", {"vorschlaege": services.bestellvorschlaege()})


@recht_erforderlich(M)
def banf_liste(request):
    darf = hat_recht(request.user, M, "anlegen")
    form = BanfForm(request.POST or None) if darf else None
    if request.method == "POST" and darf:
        if "uebernehmen" in request.POST:
            ue = BanfUebernahmeForm(request.POST)
            banfs = list(Bestellanforderung.objects.filter(pk__in=request.POST.getlist("banf")))
            if ue.is_valid():
                try:
                    b = services.banf_uebernehmen(banfs, ue.cleaned_data["lieferant"], request.user)
                    messages.success(request, f"{b} aus {len(banfs)} Anforderung(en) angelegt.")
                    return redirect("einkauf:detail", b.pk)
                except EinkaufFehler as exc:
                    messages.error(request, str(exc))
            else:
                messages.error(request, "Bitte einen Lieferanten wählen.")
            form = BanfForm()
        elif form.is_valid():
            d = form.cleaned_data
            banf = services.banf_anlegen(d["artikel"], d["menge"], d["bedarfstermin"], d["begruendung"],
                                         request.user)
            messages.success(request, f"{banf} angelegt.")
            return redirect("einkauf:banf_liste")
    return render(request, "einkauf/banf.html", {
        "banfs": Bestellanforderung.objects.select_related("artikel", "artikel__einheit", "angefordert_von",
                                                           "bestellposition__bestellung")[:200],
        "form": form, "uebernahme_form": BanfUebernahmeForm() if darf else None,
    })


# ---------------------------------------------------------------- Lieferantenkatalog (Feature 6)

KATALOG_STATUS = [("gueltig", "gültig"), ("kuenftig", "künftig"), ("abgelaufen", "abgelaufen"),
                  ("inaktiv", "inaktiv")]


def _ganzzahl(wert):
    return int(wert) if wert and str(wert).isdigit() else None


@recht_erforderlich(M)
def katalog_liste(request):
    heute = timezone.localdate()
    qs = (Lieferantenartikel.objects.select_related("lieferant", "artikel", "artikel__einheit")
          .annotate(n_staffeln=Count("staffeln"))
          .order_by("lieferant__name", "artikel__artikelnummer", "gueltig_ab", "pk"))
    g = request.GET
    lieferant = Geschaeftspartner.objects.filter(pk=_ganzzahl(g.get("lieferant"))).first()
    artikel = Artikel.objects.filter(pk=_ganzzahl(g.get("artikel"))).first()
    if lieferant:
        qs = qs.filter(lieferant=lieferant)
    if artikel:
        qs = qs.filter(artikel=artikel)
    status = g.get("status", "")
    if status == "gueltig":
        qs = qs.filter(katalog.gueltig_filter(heute))
    elif status == "kuenftig":
        qs = qs.filter(aktiv=True, gueltig_ab__gt=heute)
    elif status == "abgelaufen":
        qs = qs.filter(aktiv=True, gueltig_bis__lt=heute)
    elif status == "inaktiv":
        qs = qs.filter(aktiv=False)
    if g.get("haupt") == "1":
        qs = qs.filter(hauptlieferant=True)
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(artikel__artikelnummer__icontains=q) | Q(artikel__bezeichnung__icontains=q)
                       | Q(lieferanten_artikelnummer__icontains=q) | Q(lieferanten_bezeichnung__icontains=q)
                       | Q(lieferant__name__icontains=q))
    seite = Paginator(qs, 50).get_page(g.get("page"))
    return render(request, "einkauf/katalog_liste.html", {
        "page_obj": seite, "q": q, "status": status, "stati": KATALOG_STATUS, "lieferant": lieferant,
        "artikel": artikel, "lieferanten": Geschaeftspartner.objects.filter(ist_lieferant=True).order_by("name")
        .only("pk", "name"),
    })


def _katalog_speichern(request, eintrag, darf_aendern=True):
    daten = request.POST if request.method == "POST" else None
    initial = {}
    if not eintrag.pk:
        initial = {k: _ganzzahl(request.GET.get(k)) for k in ("lieferant", "artikel") if request.GET.get(k)}
    form = LieferantenartikelForm(daten, instance=eintrag, initial=initial)
    formset = StaffelFormSet(daten, instance=eintrag, prefix="staffel")
    if daten is not None and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            e = form.save()
            formset.instance = e
            formset.save()
        messages.success(request, f"Lieferantenartikel {e} wurde gespeichert.")
        return redirect("einkauf:katalog_liste")
    return render(request, "einkauf/katalog_formular.html", {
        "form": form, "formset": formset, "eintrag": eintrag, "darf_aendern": darf_aendern,
        "darf_loeschen": bool(eintrag.pk) and hat_recht(request.user, M, "loeschen"),
    })


@recht_erforderlich(M, "anlegen")
def katalog_neu(request):
    return _katalog_speichern(request, Lieferantenartikel())


@recht_erforderlich(M)
def katalog_bearbeiten(request, pk):
    eintrag = get_object_or_404(Lieferantenartikel.objects.select_related("lieferant", "artikel"), pk=pk)
    darf = hat_recht(request.user, M, "aendern")
    if request.method == "POST" and not darf:
        raise PermissionDenied("Kein Recht „aendern“ im Modul „einkauf“.")
    return _katalog_speichern(request, eintrag, darf)


@require_POST
@recht_erforderlich(M, "loeschen")
def katalog_loeschen(request, pk):
    eintrag = get_object_or_404(Lieferantenartikel, pk=pk)
    text = str(eintrag)
    eintrag.delete()
    messages.success(request, f"Lieferantenartikel {text} gelöscht. Bestehende Bestellungen bleiben unverändert.")
    return redirect("einkauf:katalog_liste")


@recht_erforderlich(M, "anlegen")
def katalog_import(request):
    """CSV-Preisliste: Hochladen → Vorschau mit Fehlerbericht → Übernahme (große Dateien über die Job-Queue)."""
    from apps.jobs import queue

    if request.method == "POST" and request.POST.get("kennung"):
        lieferant = get_object_or_404(Geschaeftspartner, pk=_ganzzahl(request.POST.get("lieferant")),
                                      ist_lieferant=True)
        try:
            text, pfad = kimport.holen(request.POST["kennung"], request.user)
            erg = kimport.importieren(text, lieferant)
        except kimport.ImportFehler as exc:
            messages.error(request, str(exc))
            return redirect("einkauf:katalog_import")
        kimport.entfernen(pfad)
        messages.success(request, f"Preisliste {lieferant.name} übernommen: {erg.neu} neu, {erg.geaendert} geändert"
                                  f"{f', {erg.beendet} Vorgänger beendet' if erg.beendet else ''}"
                                  f"{f', {erg.uebersprungen} Artikel wegen Fehlern übersprungen' if erg.uebersprungen else ''}.")
        return redirect(f"{reverse('einkauf:katalog_liste')}?lieferant={lieferant.pk}")

    initial = {"lieferant": _ganzzahl(request.GET.get("lieferant"))} if request.GET.get("lieferant") else {}
    form = KatalogImportForm(request.POST or None, request.FILES or None, initial=initial)
    kontext = {"form": form, "spalten": kimport.SPALTEN, "sync_max": kimport.SYNC_MAX_ZEILEN}
    if request.method == "POST" and form.is_valid():
        lieferant, datei = form.cleaned_data["lieferant"], form.cleaned_data["datei"]
        try:
            if datei.size > kimport.MAX_BYTES:
                raise kimport.ImportFehler("Die Datei ist größer als 10 MB.")
            text = kimport.dekodieren(datei.read())
            zeilen = kimport.zaehle_zeilen(text)
            if form.cleaned_data["hintergrund"] or zeilen > kimport.SYNC_MAX_ZEILEN:
                kennung = kimport.ablegen(text, request.user)
                job, _ = queue.einreihen("einkauf.katalogimport", {"lieferant": lieferant.pk, "kennung": kennung},
                                         titel=f"Preisliste {lieferant.name} ({zeilen} Zeilen)", benutzer=request.user)
                messages.info(request, f"Der Import von {zeilen} Zeilen läuft im Hintergrund. Ergebnis und "
                                       f"Fehlerbericht finden Sie unter „Meine Aufträge“.")
                return redirect("jobs:detail", job.pk)
            erg = kimport.analysieren(text, lieferant)
        except kimport.ImportFehler as exc:
            form.add_error("datei", str(exc))
            return render(request, "einkauf/katalog_import.html", kontext)
        kontext.update({"erg": erg, "lieferant": lieferant, "vorschau": erg.gruppen[:kimport.VORSCHAU_MAX],
                        "kennung": kimport.ablegen(text, request.user) if erg.gueltige else ""})
    return render(request, "einkauf/katalog_import.html", kontext)
