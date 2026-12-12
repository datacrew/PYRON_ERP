"""Oberfläche Preise (P5 E5): Preisauskunft, Preislisten mit Staffeln, Rabattmatrix, Kunden-/Artikelgruppen,
Preisprotokoll. Rechte: lesen; anlegen; aendern = Preise pflegen; loeschen. Kundenpreise liegen weiterhin unter
Vertrieb → Kundenpreise, werden aber ebenfalls über das Modul „preise“ berechtigt."""
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import connection, transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.vertrieb.models import Kundenpreis

from .forms import (ArtikelgruppeForm, ArtikelzuordnungForm, AuskunftForm, KundengruppeForm, KundenzuordnungForm,
                    PositionForm, PreislisteForm, RabattregelForm)
from .models import (Artikelgruppe, ArtikelgruppeZuordnung, Kundengruppe, KundengruppeZuordnung, Preisliste,
                     Preislistenposition, Preisprotokoll, Rabattregel)
from .preisfindung import preis_ermitteln

MODUL = "preise"


def _nav(request, aktiv):
    u = request.user
    return {"aktiv": aktiv, "darf_anlegen": hat_recht(u, MODUL, "anlegen"),
            "darf_aendern": hat_recht(u, MODUL, "aendern"), "darf_loeschen": hat_recht(u, MODUL, "loeschen")}


def _pruefe(request, aktion):
    if not hat_recht(request.user, MODUL, aktion):
        raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „{MODUL}“.")


def _seite(request, qs, n=50):
    return Paginator(qs, n).get_page(request.GET.get("page"))


def _formular(request, form_klasse, instanz, titel, zurueck, aktiv, ziel=None, **form_kw):
    _pruefe(request, "aendern" if instanz is not None and instanz.pk else "anlegen")
    form = form_klasse(request.POST or None, instance=instanz, **form_kw)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        messages.success(request, f"{obj._meta.verbose_name} „{obj}“ gespeichert.")
        return redirect(ziel(obj) if ziel else zurueck)
    return render(request, "preise/formular.html", {**_nav(request, aktiv), "form": form, "titel": titel,
                                                    "zurueck": zurueck})


# ------------------------------------------------------------------ Übersicht / Preisauskunft

def _kennzahlen():
    """Alle Kennzahlen der Übersicht in einer Abfrage."""
    teile = {"listen": (Preisliste, "aktiv"), "positionen": (Preislistenposition, ""),
             "rabatte": (Rabattregel, "aktiv"), "kundenpreise": (Kundenpreis, ""),
             "kundengruppen": (Kundengruppe, ""), "artikelgruppen": (Artikelgruppe, "")}
    sql = ", ".join(f'(SELECT COUNT(*) FROM "{m._meta.db_table}"' + (f' WHERE "{bed}"' if bed else "") + ")"
                    for m, bed in teile.values())
    with connection.cursor() as cur:
        cur.execute(f"SELECT {sql}")
        return dict(zip(teile, cur.fetchone()))


@recht_erforderlich(MODUL)
def index(request):
    form = AuskunftForm(request.GET or None)
    ergebnis = None
    if request.GET and form.is_valid():
        d = form.cleaned_data
        ergebnis = preis_ermitteln(d["partner"], d["artikel"], d["menge"], d["datum"])
        ergebnis.netto = (d["menge"] * ergebnis.preis * (100 - ergebnis.rabatt_prozent) / 100).quantize(
            Decimal("0.01"))
    k = _kennzahlen()
    return render(request, "preise/index.html", {**_nav(request, "index"), "form": form, "ergebnis": ergebnis,
                                                 "k": k})


# ------------------------------------------------------------------ Preislisten

@recht_erforderlich(MODUL)
def listen(request):
    q = request.GET.get("q", "").strip()
    qs = Preisliste.objects.select_related("partner", "kundengruppe").annotate(anzahl=Count("positionen"))
    if q:
        qs = qs.filter(Q(code__icontains=q) | Q(name__icontains=q) | Q(partner__name__icontains=q))
    return render(request, "preise/listen.html", {**_nav(request, "listen"), "page_obj": _seite(request, qs),
                                                  "q": q})


@recht_erforderlich(MODUL)
def liste_bearbeiten(request, pk=None):
    pl = get_object_or_404(Preisliste, pk=pk) if pk else None
    return _formular(request, PreislisteForm, pl, "Preisliste bearbeiten" if pl else "Neue Preisliste",
                     "preise:listen", "listen", ziel=lambda o: f"/preise/listen/{o.pk}/")


@recht_erforderlich(MODUL)
def liste(request, pk):
    pl = get_object_or_404(Preisliste.objects.select_related("partner", "kundengruppe"), pk=pk)
    form = None
    if hat_recht(request.user, MODUL, "anlegen"):
        form = PositionForm(request.POST or None, preisliste=pl)
        if request.method == "POST":
            if form.is_valid():
                pos = form.save(commit=False)
                pos.preisliste = pl
                pos.save()
                messages.success(request, f"Staffelpreis {pos} gespeichert.")
                return redirect("preise:liste", pk=pl.pk)
    elif request.method == "POST":
        _pruefe(request, "anlegen")
    q = request.GET.get("q", "").strip()
    qs = pl.positionen.select_related("artikel")
    if q:
        qs = qs.filter(Q(artikel__artikelnummer__icontains=q) | Q(artikel__bezeichnung__icontains=q))
    return render(request, "preise/liste.html", {**_nav(request, "listen"), "pl": pl, "form": form, "q": q,
                                                 "page_obj": _seite(request, qs, 100)})


@recht_erforderlich(MODUL)
def position_bearbeiten(request, pk):
    pos = get_object_or_404(Preislistenposition.objects.select_related("preisliste"), pk=pk)
    return _formular(request, PositionForm, pos, f"Staffelpreis – {pos.preisliste.code}", "preise:listen",
                     "listen", ziel=lambda o: f"/preise/listen/{o.preisliste_id}/")


@require_POST
@recht_erforderlich(MODUL, "loeschen")
def position_loeschen(request, pk):
    pos = get_object_or_404(Preislistenposition, pk=pk)
    liste_pk = pos.preisliste_id
    pos.delete()
    messages.success(request, "Staffelpreis gelöscht (protokolliert).")
    return redirect("preise:liste", pk=liste_pk)


# ------------------------------------------------------------------ Rabattmatrix

@recht_erforderlich(MODUL)
def rabatte(request):
    f = {k: request.GET.get(k, "").strip() for k in ("q", "alle")}
    qs = Rabattregel.objects.select_related("partner", "kundengruppe", "artikel", "artikelgruppe")
    if f["alle"] != "1":
        qs = qs.filter(aktiv=True)
    if f["q"]:
        qs = qs.filter(Q(partner__name__icontains=f["q"]) | Q(kundengruppe__code__icontains=f["q"])
                       | Q(artikel__artikelnummer__icontains=f["q"]) | Q(artikelgruppe__code__icontains=f["q"]))
    return render(request, "preise/rabatte.html", {**_nav(request, "rabatte"), "page_obj": _seite(request, qs),
                                                   "f": f})


@recht_erforderlich(MODUL)
def rabatt_bearbeiten(request, pk=None):
    r = get_object_or_404(Rabattregel, pk=pk) if pk else None
    return _formular(request, RabattregelForm, r, "Rabattregel bearbeiten" if r else "Neue Rabattregel",
                     "preise:rabatte", "rabatte")


@require_POST
@recht_erforderlich(MODUL, "loeschen")
def rabatt_loeschen(request, pk):
    get_object_or_404(Rabattregel, pk=pk).delete()
    messages.success(request, "Rabattregel gelöscht (protokolliert).")
    return redirect("preise:rabatte")


# ------------------------------------------------------------------ Gruppen

@recht_erforderlich(MODUL)
def gruppen(request):
    kg = Kundengruppe.objects.annotate(anzahl=Count("zuordnungen", distinct=True))
    ag = Artikelgruppe.objects.annotate(anzahl=Count("zuordnungen", distinct=True))
    return render(request, "preise/gruppen.html", {**_nav(request, "gruppen"), "kundengruppen": kg,
                                                   "artikelgruppen": ag})


@recht_erforderlich(MODUL)
def gruppe_bearbeiten(request, typ, pk=None):
    if typ not in ("kunde", "artikel"):
        raise Http404("Unbekannter Gruppentyp.")
    modell, form = (Kundengruppe, KundengruppeForm) if typ == "kunde" else (Artikelgruppe, ArtikelgruppeForm)
    g = get_object_or_404(modell, pk=pk) if pk else None
    return _formular(request, form, g, f"{modell._meta.verbose_name} {'bearbeiten' if g else 'anlegen'}",
                     "preise:gruppen", "gruppen")


@recht_erforderlich(MODUL)
def zuordnungen(request, typ):
    if typ not in ("kunde", "artikel"):
        raise Http404("Unbekannter Zuordnungstyp.")
    modell, form_klasse, feld = ((KundengruppeZuordnung, KundenzuordnungForm, "partner") if typ == "kunde"
                                 else (ArtikelgruppeZuordnung, ArtikelzuordnungForm, "artikel"))
    form = form_klasse(request.POST or None, initial={"gruppe": request.GET.get("gruppe")})
    if request.method == "POST":
        _pruefe(request, "anlegen")
        if form.is_valid():
            schluessel = form.cleaned_data[feld]
            with transaction.atomic():
                z = modell.objects.select_for_update().filter(**{feld: schluessel}).first()
                if z is None:
                    z = form.save()
                elif z.gruppe_id != form.cleaned_data["gruppe"].pk:
                    _pruefe(request, "aendern")
                    z.gruppe = form.cleaned_data["gruppe"]
                    z.save()
            messages.success(request, f"Zuordnung {z} gespeichert.")
            return redirect(f"{request.path}?gruppe={z.gruppe_id}")
    qs = modell.objects.select_related(feld, "gruppe")
    gruppe = request.GET.get("gruppe", "")
    if gruppe.isdigit():
        qs = qs.filter(gruppe_id=int(gruppe))
    return render(request, "preise/zuordnungen.html", {**_nav(request, "gruppen"), "typ": typ, "form": form,
                                                       "page_obj": _seite(request, qs, 100), "gruppe": gruppe})


@require_POST
@recht_erforderlich(MODUL, "loeschen")
def zuordnung_loeschen(request, typ, pk):
    if typ not in ("kunde", "artikel"):
        raise Http404("Unbekannter Zuordnungstyp.")
    modell = KundengruppeZuordnung if typ == "kunde" else ArtikelgruppeZuordnung
    z = get_object_or_404(modell, pk=pk)
    gruppe = z.gruppe_id
    z.delete()
    messages.success(request, "Zuordnung entfernt (protokolliert).")
    return redirect(f"/preise/gruppen/{typ}/zuordnungen/?gruppe={gruppe}")


# ------------------------------------------------------------------ Protokoll

@recht_erforderlich(MODUL)
def protokoll(request):
    objekt = request.GET.get("objekt", "").strip()
    qs = Preisprotokoll.objects.select_related("benutzer")
    if objekt:
        qs = qs.filter(objekt=objekt)
    objekte = sorted(set(Preisprotokoll.objects.values_list("objekt", flat=True).distinct()))
    return render(request, "preise/protokoll.html", {**_nav(request, "protokoll"), "page_obj": _seite(request, qs),
                                                     "objekt": objekt, "objekte": objekte})
