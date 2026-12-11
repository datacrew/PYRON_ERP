"""Oberfläche Kalkulation (P5 D1): Übersicht, Grundlagen (Kostenstellen, Kostenarten, Verteilungsschlüssel,
Leistungsbeziehungen), BAB-Perioden mit Matrix und Umlage, Zuschlags- und Stundensätze, Vor-/Angebotskalkulation mit
Soll/Ist-Vergleich. „lesen“ zeigt alles an, „aendern“ pflegt Sätze und Grundlagen (siehe apps.py)."""
from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, ProtectedError, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import (KalkulationForm, KostenartForm, KostenstelleForm, KostenzeileForm, LeistungForm, PeriodeForm,
                    PeriodeNeuForm, SatzAendernForm, SchluesselForm, StundensatzForm, UebernahmeForm,
                    ZuschlagssatzForm)
from .models import (BABKostenzeile, BABPeriode, Kalkulation, KalkulationFehler, Kostenart, Kostenstelle,
                     Leistungsbeziehung, Satzart, Stundensatz, Verteilungsschluessel, Zuschlagssatz)

MODUL = "kalkulation"


def _nav(request, aktiv):
    u = request.user
    return {"aktiv": aktiv, "darf_anlegen": hat_recht(u, MODUL, "anlegen"), "darf_aendern": hat_recht(u, MODUL, "aendern"),
            "darf_freigeben": hat_recht(u, MODUL, "freigeben"), "darf_loeschen": hat_recht(u, MODUL, "loeschen")}


def _pruefe(request, aktion):
    if not hat_recht(request.user, MODUL, aktion):
        raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „{MODUL}“.")


@recht_erforderlich(MODUL)
def index(request):
    t = services.heute()
    zs = services.zuschlaege_gueltig(t)
    return render(request, "kalkulation/index.html", {
        **_nav(request, "index"), "heute": t,
        "zuschlaege": [(art, zs.get(art.value)) for art in Satzart],
        "perioden": BABPeriode.objects.all()[:6],
        "kalkulationen": Kalkulation.objects.select_related("artikel", "kunde")[:8],
        "anzahl": {"kostenstellen": Kostenstelle.objects.filter(aktiv=True).count(),
                   "kostenarten": Kostenart.objects.filter(aktiv=True).count(),
                   "stundensaetze": Stundensatz.objects.filter(gueltig_ab__lte=t).filter(
                       Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=t)).count()}})


# ---------------------------------------------------------------- Grundlagen

GRUNDLAGEN = {
    "kostenstelle": (Kostenstelle, KostenstelleForm, "Kostenstelle"),
    "kostenart": (Kostenart, KostenartForm, "Kostenart"),
    "schluessel": (Verteilungsschluessel, SchluesselForm, "Verteilungsschlüssel"),
    "leistung": (Leistungsbeziehung, LeistungForm, "Leistungsbeziehung"),
}


@recht_erforderlich(MODUL)
def grundlagen(request):
    return render(request, "kalkulation/grundlagen.html", {
        **_nav(request, "grundlagen"),
        "kostenstellen": Kostenstelle.objects.all(),
        "kostenarten": Kostenart.objects.annotate(anzahl_schluessel=Count("schluessel")),
        "schluessel": Verteilungsschluessel.objects.select_related("kostenart", "kostenstelle"),
        "leistungen": Leistungsbeziehung.objects.select_related("von", "an")})


@recht_erforderlich(MODUL, "aendern")
def grundlage_bearbeiten(request, typ, pk=None):
    if typ not in GRUNDLAGEN:
        raise Http404("Unbekannter Typ.")
    modell, form_klasse, name = GRUNDLAGEN[typ]
    obj = get_object_or_404(modell, pk=pk) if pk else None
    form = form_klasse(request.POST or None, instance=obj)
    if request.method == "POST":
        if request.POST.get("aktion") == "loeschen" and obj:
            try:
                obj.delete()
            except ProtectedError:
                messages.error(request, f"{name} wird noch verwendet und kann nicht gelöscht werden – bitte "
                                        f"deaktivieren.")
                return redirect("kalkulation:grundlage_bearbeiten", typ, obj.pk)
            messages.success(request, f"{name} gelöscht.")
            return redirect("kalkulation:grundlagen")
        if form.is_valid():
            form.save()
            messages.success(request, f"{name} gespeichert.")
            return redirect("kalkulation:grundlagen")
    return render(request, "kalkulation/formular.html", {**_nav(request, "grundlagen"), "form": form,
                                                         "titel": f"{name} {'bearbeiten' if obj else 'anlegen'}",
                                                         "obj": obj, "zurueck": "kalkulation:grundlagen"})


# ---------------------------------------------------------------- BAB

@recht_erforderlich(MODUL)
def perioden(request):
    f = {k: request.GET.get(k, "").strip() for k in ("jahr", "status")}
    qs = BABPeriode.objects.select_related("abgeschlossen_von")
    if f["jahr"].isdigit():
        qs = qs.filter(jahr=int(f["jahr"]))
    if f["status"] in BABPeriode.Status.values:
        qs = qs.filter(status=f["status"])
    return render(request, "kalkulation/perioden.html", {**_nav(request, "bab"), "f": f,
                                                         "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")),
                                                         "stati": BABPeriode.Status.choices})


@recht_erforderlich(MODUL, "anlegen")
def periode_neu(request):
    t = services.heute()
    vormonat = (t.year - 1, 12) if t.month == 1 else (t.year, t.month - 1)
    form = PeriodeNeuForm(request.POST or None, initial={"jahr": vormonat[0], "monat": vormonat[1]})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            p = services.periode_anlegen(d["jahr"], d["monat"], d["verfahren"], request.user)
        except KalkulationFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"BAB {p.bezeichnung} berechnet.")
            return redirect("kalkulation:periode_detail", p.pk)
    return render(request, "kalkulation/formular.html", {**_nav(request, "bab"), "form": form,
                                                         "titel": "BAB-Periode anlegen", "zurueck": "kalkulation:perioden"})


def _matrix(erg):
    """Aufbereitung des BAB-Ergebnisses für die Tabelle: Zeilen × Kostenstellen."""
    kst = [k["nummer"] for k in erg["kostenstellen"]]
    zeilen = []
    for ka in erg["kostenarten"]:
        zeilen.append({"name": ka["nummer"], "werte": [ka["werte"].get(k) for k in kst], "summe": ka["summe"],
                       "art": "kosten", "nicht_verteilt": ka["werte"].get("?")})
    zeilen.append({"name": "Summe primäre Gemeinkosten", "werte": [erg["primaer"].get(k) for k in kst],
                   "summe": sum(Decimal(v) for v in erg["primaer"].values()), "art": "summe"})
    for u in erg["umlagen"]:
        werte = []
        for k in kst:
            if k == u["von"]:
                werte.append(-Decimal(u["gesamt"]))
            else:
                werte.append(u["an"].get(k))
        zeilen.append({"name": f"Umlage {u['von']} ({services.geld(Decimal(u['verrechnungssatz']))} €/Einheit)",
                       "werte": werte, "summe": None, "art": "umlage"})
    zeilen.append({"name": "Gemeinkosten nach Umlage", "werte": [erg["endkosten"].get(k) for k in kst],
                   "summe": sum(Decimal(v) for v in erg["endkosten"].values()), "art": "summe"})
    return zeilen


@recht_erforderlich(MODUL)
def periode_detail(request, pk):
    p = get_object_or_404(BABPeriode.objects.select_related("erstellt_von", "abgeschlossen_von"), pk=pk)
    t = services.heute()
    folgemonat = (p.jahr + (p.monat == 12), p.monat % 12 + 1)
    uebernahme_form = UebernahmeForm(initial={"gueltig_ab": f"{folgemonat[0]}-{folgemonat[1]:02d}-01"})
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        recht = {"berechnen": "anlegen", "abschliessen": "freigeben", "uebernehmen": "freigeben",
                 "loeschen": "loeschen"}.get(aktion)
        if not recht:
            raise Http404("Unbekannte Aktion.")
        _pruefe(request, recht)
        try:
            if aktion == "berechnen":
                services.bab_berechnen(p)
                messages.success(request, "BAB neu berechnet.")
            elif aktion == "abschliessen":
                services.bab_abschliessen(p, request.user)
                messages.success(request, f"BAB {p.bezeichnung} abgeschlossen und gesperrt.")
            elif aktion == "uebernehmen":
                uebernahme_form = UebernahmeForm(request.POST)
                if not uebernahme_form.is_valid():
                    raise KalkulationFehler("Bitte ein gültiges Datum angeben.")
                neu = services.saetze_uebernehmen(p, uebernahme_form.cleaned_data["gueltig_ab"], request.user)
                messages.success(request, f"{len(neu)} Zuschlagssätze übernommen.")
                return redirect("kalkulation:saetze")
            else:
                services.periode_loeschen(p)
                messages.success(request, f"BAB {p.bezeichnung} gelöscht.")
                return redirect("kalkulation:perioden")
            return redirect("kalkulation:periode_detail", p.pk)
        except KalkulationFehler as exc:
            messages.error(request, str(exc))
    erg = p.ergebnis
    return render(request, "kalkulation/periode_detail.html", {
        **_nav(request, "bab"), "p": p, "erg": erg, "matrix": _matrix(erg) if erg else [],
        "kostenzeilen": p.kostenzeilen.select_related("kostenart", "kostenstelle"),
        "uebernahme_form": uebernahme_form, "zukunft": (p.jahr, p.monat) > (t.year, t.month),
        "satznamen": dict(Satzart.choices), "uebernommen": p.saetze.exists()})


@recht_erforderlich(MODUL, "anlegen")
def periode_bearbeiten(request, pk):
    p = get_object_or_404(BABPeriode, pk=pk)
    if not p.ist_entwurf:
        messages.error(request, "Abgeschlossene BAB-Perioden sind gesperrt.")
        return redirect("kalkulation:periode_detail", p.pk)
    form = PeriodeForm(request.POST or None, instance=p)
    if request.method == "POST" and form.is_valid():
        form.save()
        services.bab_berechnen(p)
        messages.success(request, "Einstellungen gespeichert, BAB neu berechnet.")
        return redirect("kalkulation:periode_detail", p.pk)
    return render(request, "kalkulation/formular.html", {**_nav(request, "bab"), "form": form,
                                                         "titel": f"BAB {p.bezeichnung} – Einstellungen",
                                                         "zurueck_url": p.pk, "zurueck": "kalkulation:periode_detail"})


@recht_erforderlich(MODUL, "aendern")
def kostenzeile(request, periode_pk, pk=None):
    p = get_object_or_404(BABPeriode, pk=periode_pk)
    zeile = get_object_or_404(BABKostenzeile, pk=pk, periode=p) if pk else None
    if not p.ist_entwurf:
        messages.error(request, "Abgeschlossene BAB-Perioden sind gesperrt.")
        return redirect("kalkulation:periode_detail", p.pk)
    form = KostenzeileForm(request.POST or None, instance=zeile)
    if request.method == "POST":
        try:
            if request.POST.get("aktion") == "loeschen" and zeile:
                services.kostenzeile_loeschen(zeile)
                messages.success(request, "Kosten entfernt, BAB neu berechnet.")
                return redirect("kalkulation:periode_detail", p.pk)
            if form.is_valid():
                services.kostenzeile_speichern(p, {k: form.cleaned_data[k] for k in form.Meta.fields}, zeile)
                messages.success(request, "Kosten gespeichert, BAB neu berechnet.")
                return redirect("kalkulation:periode_detail", p.pk)
        except KalkulationFehler as exc:
            form.add_error(None, str(exc))
    return render(request, "kalkulation/formular.html", {**_nav(request, "bab"), "form": form, "obj": zeile,
                                                         "titel": f"Zusätzliche Kosten BAB {p.bezeichnung}",
                                                         "zurueck_url": p.pk, "zurueck": "kalkulation:periode_detail"})


# ---------------------------------------------------------------- Sätze

@recht_erforderlich(MODUL)
def saetze(request):
    zform = ZuschlagssatzForm(prefix="z")
    sform = StundensatzForm(prefix="s")
    if request.method == "POST":
        _pruefe(request, "aendern")
        try:
            if request.POST.get("aktion") == "zuschlag":
                zform = ZuschlagssatzForm(request.POST, prefix="z")
                if zform.is_valid():
                    d = zform.cleaned_data
                    services.zuschlagssatz_anlegen(d["art"], d["satz"], d["gueltig_ab"], d["gueltig_bis"],
                                                   d["bemerkung"], benutzer=request.user)
                    messages.success(request, "Zuschlagssatz angelegt.")
                    return redirect("kalkulation:saetze")
            else:
                sform = StundensatzForm(request.POST, prefix="s")
                if sform.is_valid():
                    d = sform.cleaned_data
                    services.stundensatz_anlegen(d["arbeitsplatz"], d["maschinensatz"], d["gueltig_ab"],
                                                 d["lohnsatz"], d["gueltig_bis"], d["bemerkung"], request.user)
                    messages.success(request, "Stundensatz angelegt.")
                    return redirect("kalkulation:saetze")
        except KalkulationFehler as exc:
            messages.error(request, str(exc))
    t = services.heute()
    return render(request, "kalkulation/saetze.html", {
        **_nav(request, "saetze"), "heute": t, "zform": zform, "sform": sform,
        "zuschlaege": Zuschlagssatz.objects.select_related("quelle"),
        "stundensaetze": Stundensatz.objects.select_related("arbeitsplatz")})


@recht_erforderlich(MODUL, "aendern")
def satz_bearbeiten(request, typ, pk):
    modell = {"zuschlag": Zuschlagssatz, "stunde": Stundensatz}.get(typ)
    if modell is None:
        raise Http404("Unbekannter Typ.")
    satz = get_object_or_404(modell, pk=pk)
    feld = "satz" if typ == "zuschlag" else "maschinensatz"
    form = SatzAendernForm(request.POST or None, initial={"wert": getattr(satz, feld), "gueltig_bis": satz.gueltig_bis,
                                                          "bemerkung": satz.bemerkung})
    form.fields["wert"].label = "Satz (%)" if typ == "zuschlag" else "Maschinen-/Platzkostensatz (€/h)"
    verwendet = services.satz_verwendet(satz)
    if request.method == "POST":
        try:
            if request.POST.get("aktion") == "loeschen":
                services.satz_loeschen(satz)
                messages.success(request, "Satz gelöscht.")
                return redirect("kalkulation:saetze")
            if form.is_valid():
                d = form.cleaned_data
                services.satz_aendern(satz, {feld: d["wert"], "gueltig_bis": d["gueltig_bis"],
                                             "bemerkung": d["bemerkung"]}, request.user)
                messages.success(request, "Satz gespeichert.")
                return redirect("kalkulation:saetze")
        except KalkulationFehler as exc:
            form.add_error(None, str(exc))
    return render(request, "kalkulation/formular.html", {
        **_nav(request, "saetze"), "form": form, "obj": satz, "titel": f"Satz bearbeiten: {satz}",
        "zurueck": "kalkulation:saetze",
        "hinweis": "Dieser Satz wurde bereits in festgeschriebenen Kalkulationen verwendet und ist gesperrt – bitte "
                   "einen neuen Satz mit späterem Gültigkeitsbeginn anlegen." if verwendet else
                   "Korrektur nur, solange der Satz in keiner festgeschriebenen Kalkulation verwendet wurde."})


# ---------------------------------------------------------------- Kalkulationen

@recht_erforderlich(MODUL)
def kalkulationen(request):
    f = {k: request.GET.get(k, "").strip() for k in ("art", "status", "q")}
    qs = Kalkulation.objects.select_related("artikel", "kunde", "fertigungsauftrag")
    if f["art"] in Kalkulation.Art.values:
        qs = qs.filter(art=f["art"])
    if f["status"] in Kalkulation.Status.values:
        qs = qs.filter(status=f["status"])
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(artikel__artikelnummer__icontains=f["q"])
                       | Q(artikel__bezeichnung__icontains=f["q"]) | Q(bezeichnung__icontains=f["q"])
                       | Q(kunde__name__icontains=f["q"]))
    return render(request, "kalkulation/kalkulationen.html", {
        **_nav(request, "kalkulationen"), "f": f, "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")),
        "arten": Kalkulation.Art.choices, "stati": Kalkulation.Status.choices})


def _felder(form):
    return {k: form.cleaned_data[k] for k in form.Meta.fields}


@recht_erforderlich(MODUL, "anlegen")
def kalkulation_neu(request):
    initial = {"art": request.GET.get("art") or Kalkulation.Art.ARTIKEL, "menge": 1,
               "artikel": request.GET.get("artikel"), "fertigungsauftrag": request.GET.get("fa")}
    form = KalkulationForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            k = services.kalkulation_anlegen(request.user, **_felder(form))
        except KalkulationFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Kalkulation {k.nummer} berechnet.")
            return redirect("kalkulation:kalkulation_detail", k.pk)
    return render(request, "kalkulation/formular.html", {**_nav(request, "kalkulationen"), "form": form,
                                                         "titel": "Kalkulation anlegen",
                                                         "zurueck": "kalkulation:kalkulationen"})


@recht_erforderlich(MODUL, "anlegen")
def kalkulation_bearbeiten(request, pk):
    k = get_object_or_404(Kalkulation, pk=pk)
    if not k.ist_entwurf:
        messages.error(request, "Festgeschriebene Kalkulationen sind unveränderbar – bitte kopieren.")
        return redirect("kalkulation:kalkulation_detail", k.pk)
    form = KalkulationForm(request.POST or None, instance=k)
    if request.method == "POST" and form.is_valid():
        try:
            werte = _felder(form)
            if werte["artikel"] is None and werte["fertigungsauftrag"]:
                werte["artikel"] = werte["fertigungsauftrag"].artikel
            werte["stichtag"] = werte["stichtag"] or services.heute()
            services.kalkulation_aendern(Kalkulation.objects.get(pk=k.pk), werte)
        except KalkulationFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Kalkulation neu berechnet.")
            return redirect("kalkulation:kalkulation_detail", k.pk)
    return render(request, "kalkulation/formular.html", {**_nav(request, "kalkulationen"), "form": form, "obj": k,
                                                         "titel": f"Kalkulation {k.nummer} bearbeiten",
                                                         "zurueck_url": k.pk,
                                                         "zurueck": "kalkulation:kalkulation_detail"})


@recht_erforderlich(MODUL)
def kalkulation_detail(request, pk):
    k = get_object_or_404(Kalkulation.objects.select_related("artikel", "kunde", "fertigungsauftrag", "erstellt_von",
                                                             "festgeschrieben_von"), pk=pk)
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        recht = {"berechnen": "anlegen", "kopieren": "anlegen", "festschreiben": "freigeben",
                 "loeschen": "loeschen"}.get(aktion)
        if not recht:
            raise Http404("Unbekannte Aktion.")
        _pruefe(request, recht)
        try:
            if aktion == "berechnen":
                services.kalkulation_neu_berechnen(k)
                messages.success(request, "Mit den aktuell gültigen Sätzen und Stammdaten neu berechnet.")
            elif aktion == "festschreiben":
                services.kalkulation_festschreiben(k, request.user)
                messages.success(request, f"Kalkulation {k.nummer} festgeschrieben.")
            elif aktion == "kopieren":
                neu = services.kalkulation_kopieren(k, request.user)
                messages.success(request, f"Kopie {neu.nummer} mit Stichtag heute angelegt.")
                return redirect("kalkulation:kalkulation_detail", neu.pk)
            else:
                services.kalkulation_loeschen(k)
                messages.success(request, f"Entwurf {k.nummer} gelöscht.")
                return redirect("kalkulation:kalkulationen")
            return redirect("kalkulation:kalkulation_detail", k.pk)
        except KalkulationFehler as exc:
            messages.error(request, str(exc))
    erg = k.ergebnis or {}
    return render(request, "kalkulation/kalkulation_detail.html", {
        **_nav(request, "kalkulationen"), "k": k, "erg": erg, "soll_ist": services.soll_ist(k) if erg else None})
