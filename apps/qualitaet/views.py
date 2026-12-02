"""Oberfläche Lieferantenqualität: Scorecard, Lieferantendetail, Abweichungen (8D), Bewertungen."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.einkauf.models import Bestellung
from apps.stammdaten.models import Geschaeftspartner
from apps.wareneingang.models import Wareneingang, WEPosition

from . import bewertung, services
from .forms import (AbweichungBearbeitenForm, AbweichungForm, FestschreibenForm, GrundForm, LieferantenstatusForm,
                    ScorecardFilterForm)
from .models import Abweichung, Lieferantenbewertung, Lieferantenstatus, QualitaetFehler, Qualitaetsprotokoll
from .pdf import abweichung_pdf

M = "qualitaet"


def _fehlertext(exc):
    if isinstance(exc, ValidationError):
        return " ".join(f"{v}" for werte in exc.message_dict.values() for v in werte) \
            if hasattr(exc, "message_dict") else " ".join(exc.messages)
    return str(exc)


def _rechte(user):
    return {"darf_anlegen": hat_recht(user, M, "anlegen"), "darf_aendern": hat_recht(user, M, "aendern"),
            "darf_freigeben": hat_recht(user, M, "freigeben"), "darf_stornieren": hat_recht(user, M, "loeschen")}


# ---------------------------------------------------------------- Scorecard

@recht_erforderlich(M)
def index(request):
    form = ScorecardFilterForm(request.GET or None)
    von, bis = bewertung.standard_zeitraum()
    klasse = q = ""
    if form.is_bound and form.is_valid():
        von, bis = form.cleaned_data["von"] or von, form.cleaned_data["bis"] or bis
        klasse, q = form.cleaned_data["klasse"], form.cleaned_data["q"].strip()
        if von > bis:
            von, bis = bewertung.standard_zeitraum()
    zeilen = bewertung.scorecard(von, bis, klasse=klasse or None)
    if q:
        zeilen = [z for z in zeilen if q.lower() in z.lieferant.lower() or q.lower() in z.lieferant_nummer.lower()]
    klassen = {k: 0 for k in ("A", "B", "C")}
    for z in zeilen:
        if z.klasse in klassen:
            klassen[z.klasse] += 1
    offen = Abweichung.objects.filter(status__in=Abweichung.OFFENE_STATI)
    return render(request, "qualitaet/index.html", {
        "aktiv": "scorecard", "form": form, "von": von, "bis": bis, "klassen": klassen,
        "page_obj": Paginator(zeilen, 50).get_page(request.GET.get("page")),
        "offen": offen.count(), "ueberfaellig": offen.filter(frist_antwort__lt=timezone.localdate()).count(),
        "gesperrt": Lieferantenstatus.objects.filter(status=Lieferantenstatus.Status.GESPERRT).count(),
        "festschreiben_form": FestschreibenForm(initial={"von": von, "bis": bis}), **_rechte(request.user)})


@require_POST
@recht_erforderlich(M, "freigeben")
def festschreiben(request):
    form = FestschreibenForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Festschreiben nicht möglich: " + " ".join(
            str(e) for fehler in form.errors.values() for e in fehler))
        return redirect("qualitaet:index")
    d = form.cleaned_data
    try:
        angelegt, uebersprungen = bewertung.festschreiben(d["von"], d["bis"], benutzer=request.user,
                                                          bemerkung=d["bemerkung"])
    except QualitaetFehler as exc:
        messages.error(request, str(exc))
        return redirect("qualitaet:index")
    text = f"{len(angelegt)} Bewertung(en) festgeschrieben"
    if uebersprungen:
        text += f", {len(uebersprungen)} bereits vorhanden (übersprungen)"
    c = [b for b in angelegt if b.klasse == Lieferantenbewertung.Klasse.C]
    if c:
        text += f"; {len(c)} C-Lieferant(en)"
    messages.success(request, text + ".")
    return redirect(f"{_url('qualitaet:bewertungen')}?von={d['von']:%Y-%m-%d}&bis={d['bis']:%Y-%m-%d}")


def _url(name, *args):
    from django.urls import reverse
    return reverse(name, args=args)


# ---------------------------------------------------------------- Lieferant

@recht_erforderlich(M)
def lieferant(request, pk):
    partner = get_object_or_404(Geschaeftspartner, pk=pk, ist_lieferant=True)
    von, bis = bewertung.standard_zeitraum()
    kz = bewertung.berechnen(von, bis, [partner.pk], nur_aktive=False).get(partner.pk)
    status = services.status_von(partner)
    return render(request, "qualitaet/lieferant.html", {
        "aktiv": "scorecard", "partner": partner, "kz": kz, "von": von, "bis": bis, "status": status,
        "verlauf": bewertung.verlauf(partner, bis),
        "abweichungen": partner.abweichungen.select_related("artikel", "wareneingang")[:20],
        "abweichungen_anzahl": partner.abweichungen.count(),
        "bewertungen": partner.lieferantenbewertungen.all()[:10],
        "protokoll": Qualitaetsprotokoll.objects.filter(lieferant=partner).select_related("benutzer", "abweichung")[:15],
        "status_form": LieferantenstatusForm(instance=status if status.pk else None,
                                             initial={"status": status.status}), **_rechte(request.user)})


@require_POST
@recht_erforderlich(M, "freigeben")
def lieferant_status(request, pk):
    partner = get_object_or_404(Geschaeftspartner, pk=pk, ist_lieferant=True)
    form = LieferantenstatusForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        try:
            ls = services.lieferantenstatus_setzen(partner, d["status"], verschaerfte_pruefung=d["verschaerfte_pruefung"],
                                                   grund=d["grund"], naechste_pruefung=d["naechste_pruefung"],
                                                   benutzer=request.user)
            messages.success(request, f"Qualitätsstatus von {partner.name}: {ls.get_status_display()}.")
        except QualitaetFehler as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "Bitte die Eingaben prüfen: " + " ".join(
            str(e) for fehler in form.errors.values() for e in fehler))
    return redirect("qualitaet:lieferant", partner.pk)


# ---------------------------------------------------------------- Abweichungen

@recht_erforderlich(M)
def abweichungen(request):
    qs = Abweichung.objects.select_related("lieferant", "artikel", "wareneingang")
    f = {k: request.GET.get(k, "").strip() for k in ("status", "art", "schwere", "lieferant", "q", "ueberfaellig")}
    if f["status"] == "offen" or not request.GET:
        qs = qs.filter(status__in=Abweichung.OFFENE_STATI)
        f["status"] = "offen"
    elif f["status"] in Abweichung.Status.values:
        qs = qs.filter(status=f["status"])
    if f["art"] in Abweichung.Art.values:
        qs = qs.filter(art=f["art"])
    if f["schwere"] in Abweichung.Schwere.values:
        qs = qs.filter(schwere=f["schwere"])
    if f["lieferant"].isdigit():
        qs = qs.filter(lieferant_id=int(f["lieferant"]))
    if f["ueberfaellig"]:
        qs = qs.filter(status__in=Abweichung.OFFENE_STATI, frist_antwort__lt=timezone.localdate())
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(titel__icontains=f["q"]) | Q(lieferant__name__icontains=f["q"])
                       | Q(lieferant_referenz__icontains=f["q"]) | Q(artikel__artikelnummer__icontains=f["q"]))
    return render(request, "qualitaet/abweichungen.html", {
        "aktiv": "abweichungen", "f": f, "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")),
        "stati": Abweichung.Status.choices, "arten": Abweichung.Art.choices, "schweren": Abweichung.Schwere.choices,
        "lieferanten": Geschaeftspartner.objects.filter(ist_lieferant=True).order_by("name").only("pk", "name"),
        "heute": timezone.localdate(), **_rechte(request.user)})


@recht_erforderlich(M, "anlegen")
def abweichung_neu(request):
    """Neue Abweichung – optional vorbelegt aus WE-Position (?position=), Wareneingang (?wareneingang=),
    Bestellung (?bestellung=) oder Lieferant (?lieferant=)."""
    quelle = request.GET if request.method == "GET" else request.POST
    pos = we = bestellung = None
    initial = {}
    if str(quelle.get("position", "")).isdigit():
        pos = get_object_or_404(WEPosition.objects.select_related("wareneingang__lieferant", "artikel"),
                                pk=quelle["position"])
        we = pos.wareneingang
        initial.update(artikel=pos.artikel_id, einheit=pos.einheit, menge_betroffen=pos.menge,
                       titel=f"{pos.artikel.artikelnummer}: ", beschreibung=pos.qs_bemerkung)
    elif str(quelle.get("wareneingang", "")).isdigit():
        we = get_object_or_404(Wareneingang.objects.select_related("lieferant"), pk=quelle["wareneingang"])
    elif str(quelle.get("bestellung", "")).isdigit():
        bestellung = get_object_or_404(Bestellung.objects.select_related("lieferant"), pk=quelle["bestellung"])
    lieferant = we.lieferant if we else (bestellung.lieferant if bestellung else None)
    if lieferant is None and str(quelle.get("lieferant", "")).isdigit():
        lieferant = Geschaeftspartner.objects.filter(pk=quelle["lieferant"], ist_lieferant=True).first()
    if lieferant:
        initial["lieferant"] = lieferant.pk
    fest = bool(we or bestellung)
    form = AbweichungForm(request.POST or None, initial=initial, gesperrt_lieferant=fest)
    if request.method == "POST" and form.is_valid():
        d = dict(form.cleaned_data)
        d["lieferant"] = lieferant if fest else d["lieferant"]
        titel = d.pop("titel")
        try:
            a = services.abweichung_anlegen(titel=titel, we_position=pos, wareneingang=we, bestellung=bestellung,
                                            benutzer=request.user, **d)
        except (QualitaetFehler, ValidationError) as exc:
            messages.error(request, _fehlertext(exc))
        else:
            messages.success(request, f"{a} angelegt.")
            return redirect("qualitaet:abweichung", a.pk)
    return render(request, "qualitaet/abweichung_form.html", {
        "aktiv": "abweichungen", "form": form, "pos": pos, "we": we, "bestellung": bestellung, "neu": True})


@recht_erforderlich(M)
def abweichung(request, pk):
    a = get_object_or_404(Abweichung.objects.select_related(
        "lieferant", "artikel", "charge", "wareneingang", "we_position", "bestellung", "erstellt_von",
        "abgeschlossen_von"), pk=pk)
    return render(request, "qualitaet/abweichung.html", {
        "aktiv": "abweichungen", "a": a, "fehlt": services.abschluss_fehlend(a) if a.ist_offen else [],
        "protokoll": a.protokoll.select_related("benutzer"), "grund_form": GrundForm(),
        "lieferantenstatus": services.status_von(a.lieferant), **_rechte(request.user)})


@recht_erforderlich(M, "aendern")
def abweichung_bearbeiten(request, pk):
    a = get_object_or_404(Abweichung.objects.select_related("lieferant"), pk=pk)
    if not a.ist_bearbeitbar:
        messages.error(request, f"{a} ist {a.get_status_display().lower()} und kann nicht bearbeitet werden.")
        return redirect("qualitaet:abweichung", a.pk)
    form = AbweichungBearbeitenForm(request.POST or None, instance=Abweichung.objects.get(pk=a.pk))
    if request.method == "POST" and form.is_valid():
        try:
            services.abweichung_bearbeiten(a, {f: form.cleaned_data[f] for f in form.Meta.fields}, request.user)
        except (QualitaetFehler, ValidationError) as exc:
            messages.error(request, _fehlertext(exc))
        else:
            messages.success(request, f"{a} gespeichert.")
            return redirect("qualitaet:abweichung", a.pk)
    return render(request, "qualitaet/abweichung_form.html", {"aktiv": "abweichungen", "form": form, "a": a,
                                                              "neu": False})


AKTIONEN = {
    # aktion: (Recht, Service, Erfolgstext, Grund nötig)
    "melden": ("aendern", services.melden, "an den Lieferanten gemeldet", False),
    "massnahmen": ("aendern", services.massnahmen, "– Maßnahmen in Umsetzung", False),
    "abschliessen": ("freigeben", services.abschliessen, "abgeschlossen", False),
    "wiedereroeffnen": ("freigeben", services.wiedereroeffnen, "wiedereröffnet", True),
    "stornieren": ("loeschen", services.stornieren, "storniert", True),
}


@require_POST
@recht_erforderlich(M)
def abweichung_aktion(request, pk, aktion):
    a = get_object_or_404(Abweichung, pk=pk)
    if aktion not in AKTIONEN:
        messages.error(request, "Unbekannte Aktion.")
        return redirect("qualitaet:abweichung", a.pk)
    recht, fn, text, mit_grund = AKTIONEN[aktion]
    if not hat_recht(request.user, M, recht):
        messages.error(request, "Für diese Aktion fehlt Ihnen das Recht.")
        return redirect("qualitaet:abweichung", a.pk)
    try:
        if mit_grund:
            fn(a, request.user, grund=request.POST.get("grund", ""))
        else:
            fn(a, request.user)
        messages.success(request, f"{a} {text}.")
    except QualitaetFehler as exc:
        messages.error(request, str(exc))
    return redirect("qualitaet:abweichung", a.pk)


@recht_erforderlich(M)
def abweichung_pdf_view(request, pk):
    a = get_object_or_404(Abweichung, pk=pk)
    antwort = HttpResponse(abweichung_pdf(a), content_type="application/pdf")
    antwort["Content-Disposition"] = f'inline; filename="{a.nummer}.pdf"'
    return antwort


# ---------------------------------------------------------------- Bewertungen

@recht_erforderlich(M)
def bewertungen(request):
    qs = Lieferantenbewertung.objects.select_related("lieferant", "erstellt_von")
    f = {k: request.GET.get(k, "").strip() for k in ("klasse", "lieferant", "von", "bis")}
    if f["klasse"] in Lieferantenbewertung.Klasse.values:
        qs = qs.filter(klasse=f["klasse"])
    if f["lieferant"].isdigit():
        qs = qs.filter(lieferant_id=int(f["lieferant"]))
    for feld, lookup in (("von", "von"), ("bis", "bis")):
        if f[feld]:
            try:
                qs = qs.filter(**{lookup: f[feld]})
            except ValidationError:
                messages.warning(request, f"Ungültiges Datum „{f[feld]}“ wird ignoriert.")
    return render(request, "qualitaet/bewertungen.html", {
        "aktiv": "bewertungen", "f": f, "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")),
        "klassen": Lieferantenbewertung.Klasse.choices,
        "lieferanten": Geschaeftspartner.objects.filter(ist_lieferant=True).order_by("name").only("pk", "name"),
        **_rechte(request.user)})
