"""Oberfläche Retouren/RMA: Liste, Antrag (aus Lieferschein oder frei), Detail mit Ablauf je Recht, Auswertung."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.lager.models import Charge
from apps.stammdaten.models import Artikel, Geschaeftspartner
from apps.vertrieb.models import Lieferung

from . import pdf, services
from .forms import ErledigenForm, KopfForm, WareneingangForm, ZeitraumForm
from .models import RMAFehler, Rueckgabe, Rueckgabegrund, Rueckgabeposition

M = "rma"
FREIE_ZEILEN = 5


def _fehlertext(exc):
    if isinstance(exc, ValidationError):
        return " ".join(exc.messages)
    return str(exc)


def _rechte(user):
    return {"darf_anlegen": hat_recht(user, M, "anlegen"), "darf_freigeben": hat_recht(user, M, "freigeben"),
            "darf_aendern": hat_recht(user, M, "aendern"), "darf_stornieren": hat_recht(user, M, "loeschen")}


# ---------------------------------------------------------------- Liste

@recht_erforderlich(M)
def index(request):
    qs = Rueckgabe.objects.select_related("kunde", "lieferung__beleg", "gutschrift")
    f = {k: request.GET.get(k, "").strip() for k in ("status", "kunde", "grund", "erledigung", "q", "von", "bis")}
    if f["status"] == "offen" or not request.GET:
        qs = qs.filter(status__in=Rueckgabe.OFFENE_STATI)
        f["status"] = "offen"
    elif f["status"] in Rueckgabe.Status.values:
        qs = qs.filter(status=f["status"])
    if f["kunde"].isdigit():
        qs = qs.filter(kunde_id=int(f["kunde"]))
    if f["grund"].isdigit():
        qs = qs.filter(positionen__grund_id=int(f["grund"])).distinct()
    if f["erledigung"] in Rueckgabe.Erledigungsart.values:
        qs = qs.filter(erledigungsart=f["erledigung"])
    for feld, lookup in (("von", "datum__gte"), ("bis", "datum__lte")):
        if f[feld]:
            try:
                qs = qs.filter(**{lookup: f[feld]})
            except ValidationError:
                messages.warning(request, f"Ungültiges Datum „{f[feld]}“ wird ignoriert.")
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(kunde__name__icontains=f["q"])
                       | Q(kunde_referenz__icontains=f["q"]) | Q(lieferung__beleg__nummer__icontains=f["q"])
                       | Q(positionen__artikel__artikelnummer__icontains=f["q"])
                       | Q(positionen__charge__chargennummer__icontains=f["q"])).distinct()
    return render(request, "rma/index.html", {
        "aktiv": "liste", "f": f, "page_obj": Paginator(qs.order_by("-datum", "-pk"), 50).get_page(
            request.GET.get("page")),
        "stati": Rueckgabe.Status.choices, "erledigungsarten": Rueckgabe.Erledigungsart.choices,
        "gruende": Rueckgabegrund.objects.filter(aktiv=True),
        "kunden": Geschaeftspartner.objects.filter(ist_kunde=True, rueckgaben__isnull=False).distinct().order_by(
            "name").only("pk", "name"), **_rechte(request.user)})


# ---------------------------------------------------------------- Antrag

def _lieferung_zeilen(lieferung, post=None):
    zeilen = []
    for lp in lieferung.positionen.select_related("auftrag_position__artikel", "charge").order_by("pk"):
        offen = lp.menge - services.bereits_retourniert(lp)
        zeilen.append({"lp": lp, "offen": offen, "menge": (post or {}).get(f"menge_{lp.pk}", ""),
                       "grund": (post or {}).get(f"grund_{lp.pk}", ""),
                       "text": (post or {}).get(f"text_{lp.pk}", "")})
    return zeilen


def _freie_zeilen(post=None):
    post = post or {}
    return [{"i": i, "artikel": post.get(f"artikel_{i}", ""), "charge": post.get(f"charge_{i}", ""),
             "menge": post.get(f"menge_{i}", ""), "grund": post.get(f"grund_{i}", ""),
             "text": post.get(f"text_{i}", "")} for i in range(FREIE_ZEILEN)]


def _positionen_lesen(post, lieferung, zeilen):
    positionen = []
    if lieferung is not None:
        for z in zeilen:
            if (z["menge"] or "").strip() not in ("", "0"):
                positionen.append({"lieferposition": z["lp"], "menge": z["menge"].replace(",", "."),
                                   "grund": z["grund"], "fehlerbeschreibung": z["text"]})
        return positionen
    for z in zeilen:
        if not z["artikel"].strip():
            continue
        artikel = Artikel.objects.filter(artikelnummer__iexact=z["artikel"].strip()).first()
        if artikel is None:
            raise RMAFehler(f"Artikel „{z['artikel']}“ nicht gefunden.")
        charge = None
        if z["charge"].strip():
            charge = Charge.objects.filter(artikel=artikel, chargennummer=z["charge"].strip()).first()
            if charge is None:
                raise RMAFehler(f"Charge/Seriennummer „{z['charge']}“ zu {artikel.artikelnummer} nicht gefunden.")
        positionen.append({"artikel": artikel, "charge": charge, "menge": (z["menge"] or "").replace(",", "."),
                           "grund": z["grund"], "fehlerbeschreibung": z["text"]})
    return positionen


@recht_erforderlich(M, "anlegen")
def neu(request):
    """RMA-Antrag – aus einem Lieferschein (?lieferung=ID bzw. Suche nach Lieferscheinnummer) oder frei."""
    quelle = request.GET if request.method == "GET" else request.POST
    lieferung = None
    suche = (request.GET.get("lieferschein") or "").strip()
    if suche:
        lieferung = Lieferung.objects.filter(beleg__nummer__iexact=suche).first()
        if lieferung is None:
            messages.warning(request, f"Lieferschein „{suche}“ nicht gefunden.")
    elif str(quelle.get("lieferung", "")).isdigit():
        lieferung = get_object_or_404(Lieferung.objects.select_related("auftrag__partner", "beleg", "rechnung"),
                                      pk=quelle["lieferung"])
    form = KopfForm(request.POST or None, mit_lieferung=lieferung is not None)
    post = request.POST if request.method == "POST" else None
    zeilen = _lieferung_zeilen(lieferung, post) if lieferung else _freie_zeilen(post)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            r = services.rueckgabe_anlegen(
                positionen=_positionen_lesen(request.POST, lieferung, zeilen), benutzer=request.user,
                kunde=d.get("kunde"), lieferung=lieferung, datum=d["datum"], kunde_referenz=d["kunde_referenz"],
                beschreibung=d["beschreibung"])
        except (RMAFehler, ValidationError) as exc:
            messages.error(request, _fehlertext(exc))
        else:
            messages.success(request, f"Retoure {r.nummer} angelegt."
                             + (" Achtung: außerhalb der Gewährleistung (Kulanz)." if r.kulanz else ""))
            return redirect("rma:detail", r.pk)
    frist = services.gewaehrleistung_bis(lieferung.lieferdatum) if lieferung else None
    return render(request, "rma/neu.html", {
        "aktiv": "liste", "form": form, "lieferung": lieferung, "zeilen": zeilen, "frist": frist,
        "gruende": Rueckgabegrund.objects.filter(aktiv=True), "suche": suche})


# ---------------------------------------------------------------- Detail und Ablauf

def _laden(pk):
    return get_object_or_404(Rueckgabe.objects.select_related(
        "kunde", "auftrag", "lieferung__beleg", "rechnung", "gutschrift", "ersatzauftrag", "lagerort",
        "genehmigt_von", "erstellt_von"), pk=pk)


@recht_erforderlich(M)
def detail(request, pk):
    r = _laden(pk)
    positionen = list(r.positionen.select_related("artikel", "charge__lieferant", "grund", "lieferant",
                                                  "abweichung", "bewegung_eingang", "bewegung_entscheidung"))
    if r.status == Rueckgabe.Status.EINGEGANGEN:
        for p in positionen:
            p.vorschlag = services.regress_lieferant(p)
    return render(request, "rma/detail.html", {
        "aktiv": "liste", "r": r, "positionen": positionen, "protokoll": r.protokoll.select_related("benutzer"),
        "entscheidungen": Rueckgabeposition.Entscheidung.choices,
        "lieferanten": Geschaeftspartner.objects.filter(ist_lieferant=True).order_by("name").only("pk", "name")
        if r.status == Rueckgabe.Status.EINGEGANGEN else [],
        "we_form": WareneingangForm(initial={"lagerort": r.lagerort_id}), "erledigen_form": ErledigenForm(),
        **_rechte(request.user)})


def _aktion_ausfuehren(request, r, fn, text):
    try:
        fn()
        messages.success(request, text)
    except (RMAFehler, ValidationError) as exc:
        messages.error(request, _fehlertext(exc))
    return redirect("rma:detail", r.pk)


AKTIONEN = {
    # aktion: (Recht, Funktion(r, benutzer, post), Erfolgstext)
    "genehmigen": ("freigeben", lambda r, u, p: services.genehmigen(r, u), "genehmigt"),
    "ablehnen": ("freigeben", lambda r, u, p: services.ablehnen(r, u, p.get("grund", "")), "abgelehnt"),
    "stornieren": ("loeschen", lambda r, u, p: services.stornieren(r, u, p.get("grund", "")), "storniert"),
}


@require_POST
@recht_erforderlich(M)
def aktion(request, pk, aktion):
    r = get_object_or_404(Rueckgabe, pk=pk)
    if aktion not in AKTIONEN:
        raise Http404
    recht, fn, text = AKTIONEN[aktion]
    if not hat_recht(request.user, M, recht):
        messages.error(request, "Für diese Aktion fehlt Ihnen das Recht.")
        return redirect("rma:detail", r.pk)
    return _aktion_ausfuehren(request, r, lambda: fn(r, request.user, request.POST), f"{r.nummer} {text}.")


@require_POST
@recht_erforderlich(M, "anlegen")
def wareneingang(request, pk):
    r = get_object_or_404(Rueckgabe, pk=pk)
    form = WareneingangForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Bitte die Eingaben prüfen.")
        return redirect("rma:detail", r.pk)
    d = form.cleaned_data
    return _aktion_ausfuehren(
        request, r, lambda: services.wareneingang_buchen(r, request.user, d["datum"], d["lagerort"]),
        f"Wareneingang zu {r.nummer} in den Sperrbestand gebucht.")


@require_POST
@recht_erforderlich(M, "anlegen")
def befund(request, pk, pos):
    r = get_object_or_404(Rueckgabe, pk=pk)
    position = get_object_or_404(Rueckgabeposition, pk=pos, rueckgabe=r)
    return _aktion_ausfuehren(
        request, r, lambda: services.befund_erfassen(position, request.POST.get("befund", ""), request.user),
        f"Befund zu Pos. {position.position} gespeichert.")


@require_POST
@recht_erforderlich(M, "aendern")
def entscheiden(request, pk):
    r = get_object_or_404(Rueckgabe, pk=pk)
    werte = {}
    for p in r.positionen.all():
        ent = request.POST.get(f"entscheidung_{p.pk}", "")
        lieferant = None
        lid = request.POST.get(f"lieferant_{p.pk}", "")
        if ent == Rueckgabeposition.Entscheidung.LIEFERANT and lid.isdigit():
            lieferant = Geschaeftspartner.objects.filter(pk=lid, ist_lieferant=True).first()
        werte[p.pk] = (ent, lieferant)
    return _aktion_ausfuehren(request, r, lambda: services.entscheiden(r, werte, request.user),
                              f"Prüfung zu {r.nummer} abgeschlossen – Lagerbuchungen ausgeführt.")


@require_POST
@recht_erforderlich(M, "aendern")
def erledigen(request, pk):
    r = get_object_or_404(Rueckgabe, pk=pk)
    form = ErledigenForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Bitte die Eingaben prüfen: " + " ".join(
            str(e) for fehler in form.errors.values() for e in fehler))
        return redirect("rma:detail", r.pk)
    d = form.cleaned_data
    return _aktion_ausfuehren(
        request, r, lambda: services.erledigen(r, d["art"], request.user, d["bemerkung"], d["kosten"]),
        f"{r.nummer} erledigt.")


@recht_erforderlich(M)
def pdf_view(request, pk, art):
    r = get_object_or_404(Rueckgabe, pk=pk)
    if art == "beleg":
        daten, name = pdf.rma_beleg_pdf(r), f"RMA_{r.nummer}.pdf"
    elif art == "retourenschein":
        daten, name = pdf.retourenschein_pdf(r), f"Retourenschein_{r.nummer}.pdf"
    else:
        raise Http404
    antwort = HttpResponse(daten, content_type="application/pdf")
    antwort["Content-Disposition"] = f'inline; filename="{name}"'
    return antwort


# ---------------------------------------------------------------- Auswertung

@recht_erforderlich(M)
def auswertung(request):
    form = ZeitraumForm(request.GET or None)
    von, bis = services.standard_zeitraum()
    kunde = None
    if form.is_bound and form.is_valid():
        von, bis = form.cleaned_data["von"] or von, form.cleaned_data["bis"] or bis
        kunde = form.cleaned_data["kunde"]
        if von > bis:
            von, bis = services.standard_zeitraum()
    return render(request, "rma/auswertung.html", {
        "aktiv": "auswertung", "form": form, "von": von, "bis": bis, "kunde": kunde,
        "kz": services.kennzahlen(von, bis), "artikel": services.quote_je_artikel(von, bis, kunde),
        "kunden": services.quote_je_kunde(von, bis, kunde), "gruende": services.gruende(von, bis, kunde),
        **_rechte(request.user)})
