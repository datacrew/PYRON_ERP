"""Oberfläche Projektplanung: Projektliste mit Ampeln, Portfolio-Gantt, Projektdetail (Gantt, Budget vs. Ist,
Kostenquellen, Buchungen, Protokoll) sowie Formulare für Phasen, Meilensteine, Zuordnungen und Buchungen."""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.stammdaten.models import Geschaeftspartner

from . import auswertung, gantt, services
from .forms import BuchungForm, MeilensteinForm, PhaseForm, ProjektForm, VerschiebenForm, ZuordnungForm
from .models import Meilenstein, Projekt, Projektbuchung, ProjektFehler, Projektphase, Projektzuordnung

M = services.M


def _fehlertext(exc):
    if isinstance(exc, ValidationError):
        return " ".join(str(v) for werte in exc.message_dict.values() for v in werte) \
            if hasattr(exc, "message_dict") else " ".join(exc.messages)
    return str(exc)


def _formfehler(form, exc):
    """Fehler aus dem Service ans Formular hängen (Feldfehler, sonst allgemein)."""
    if isinstance(exc, ValidationError) and hasattr(exc, "message_dict"):
        for feld, texte in exc.message_dict.items():
            form.add_error(feld if feld in form.fields else None, texte)
    else:
        form.add_error(None, _fehlertext(exc))


def _rechte(user):
    return {"darf_anlegen": hat_recht(user, M, "anlegen"), "darf_aendern": hat_recht(user, M, "aendern"),
            "darf_freigeben": hat_recht(user, M, "freigeben"), "darf_loeschen": hat_recht(user, M, "loeschen")}


def _gefiltert(request):
    """Projekt-Queryset nach den Listenfiltern (Status Standard: offen)."""
    f = {k: request.GET.get(k, "").strip() for k in ("status", "kunde", "verantwortlich", "q")}
    f["status"] = f["status"] or "offen"
    qs = Projekt.objects.select_related("kunde", "verantwortlich", "auftrag")
    if f["status"] == "offen":
        qs = qs.filter(status__in=Projekt.OFFENE_STATI)
    elif f["status"] in Projekt.Status.values:
        qs = qs.filter(status=f["status"])
    if f["kunde"].isdigit():
        qs = qs.filter(kunde_id=int(f["kunde"]))
    if f["verantwortlich"].isdigit():
        qs = qs.filter(verantwortlich_id=int(f["verantwortlich"]))
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(titel__icontains=f["q"]) | Q(kostenstelle__iexact=f["q"])
                       | Q(auftrag__nummer__icontains=f["q"]))
    return auswertung.mit_terminen(qs), f


def _filterkontext(f):
    return {"f": f, "stati": Projekt.Status.choices,
            "kunden": Geschaeftspartner.objects.filter(pk__in=Projekt.objects.exclude(kunde=None).values("kunde"))
            .order_by("name").only("pk", "name"),
            "leiter": get_user_model().objects.filter(
                pk__in=Projekt.objects.exclude(verantwortlich=None).values("verantwortlich")).order_by("username")}


def _mit_kennzahlen(projekte):
    projekte = list(projekte)
    kz = auswertung.kennzahlen(projekte)
    heute = timezone.localdate()
    for p in projekte:
        p.kz = kz[p.pk]
        p.termin = auswertung.termin_ampel(p, p.fortschritt_ist, p.ms_ueberfaellig, heute)
    return projekte


# ---------------------------------------------------------------- Liste / Portfolio-Gantt

@recht_erforderlich(M)
def index(request):
    qs, f = _gefiltert(request)
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    page.object_list = _mit_kennzahlen(page.object_list)
    return render(request, "projekte/index.html", {
        "aktiv": "projekte", "page_obj": page, "warnung": f"{settings.ERP_PROJEKTE_BUDGET_WARNUNG_PROZENT:g}",
        **_filterkontext(f), **_rechte(request.user)})


@recht_erforderlich(M)
def portfolio(request):
    """Gantt über alle gefilterten Projekte (je Projekt ein Balken, offene Meilensteine als Rauten)."""
    qs, f = _gefiltert(request)
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    projekte = _mit_kennzahlen(page.object_list)
    heute = timezone.localdate()
    marken = {}
    for ms in Meilenstein.objects.filter(projekt__in=[p.pk for p in projekte]).order_by("termin"):
        marken.setdefault(ms.projekt_id, []).append(gantt._marke(ms, heute))
    zeilen = [gantt.Balken(titel=p.titel, start=p.start, ende=p.ende, art="projekt", fortschritt=p.fortschritt_ist,
                           zustand=p.termin or "grau", untertitel=f"{p.nummer} · {p.get_status_display()}",
                           url=reverse("projekte:projekt", args=[p.pk]), marken=marken.get(p.pk, []))
              for p in projekte]
    return render(request, "projekte/gantt.html", {
        "aktiv": "gantt", "page_obj": page, "gantt": gantt.erstellen(zeilen, stichtag=heute), **_filterkontext(f),
        **_rechte(request.user)})


# ---------------------------------------------------------------- Projekt

@recht_erforderlich(M, "anlegen")
def projekt_neu(request):
    form = ProjektForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            p = services.projekt_anlegen(request.user, **form.cleaned_data)
        except (ProjektFehler, ValidationError) as exc:
            _formfehler(form, exc)
        else:
            messages.success(request, f"Projekt {p.nummer} angelegt – jetzt Phasen und Meilensteine planen.")
            return redirect("projekte:projekt", p.pk)
    return render(request, "projekte/projekt_form.html", {"aktiv": "projekte", "form": form, "neu": True})


@recht_erforderlich(M)
def projekt(request, pk):
    p = get_object_or_404(Projekt.objects.select_related("kunde", "auftrag", "verantwortlich", "erstellt_von"), pk=pk)
    heute = timezone.localdate()
    phasen = list(p.phasen.select_related("vorgaenger", "verantwortlich").order_by("reihenfolge", "start", "pk"))
    meilensteine = list(p.meilensteine.select_related("phase").order_by("termin", "pk"))
    kz, quellen = auswertung.kennzahlen([p], details=True)
    ist = auswertung.fortschritt(phasen)
    ueberfaellig = sum(1 for ms in meilensteine if ms.zustand == "ueberfaellig")
    buchungen = list(p.buchungen.select_related("phase", "erstellt_von").order_by("-datum", "-pk")[:100])
    storniert = set(Projektbuchung.objects.filter(projekt=p, storno_zu__isnull=False)
                    .values_list("storno_zu_id", flat=True))
    for b in buchungen:
        b.ist_storniert = b.pk in storniert
    aktionen = [code for code, (von, _z, recht, _g) in services.AKTIONEN.items()
                if p.status in von and hat_recht(request.user, M, recht)]
    return render(request, "projekte/projekt.html", {
        "aktiv": "projekte", "p": p, "phasen": phasen, "meilensteine": meilensteine, "kz": kz[p.pk],
        "quellen": quellen.get(p.pk, []), "fortschritt_ist": ist, "fortschritt_plan": auswertung.plan_fortschritt(p),
        "termin": auswertung.termin_ampel(p, ist, ueberfaellig, heute), "ueberfaellig": ueberfaellig,
        "gantt": gantt.projekt_gantt(p, phasen, meilensteine, heute), "buchungen": buchungen,
        "protokoll": p.protokoll.select_related("benutzer")[:50], "aktionen": aktionen,
        "verschieben_form": VerschiebenForm(), "heute": heute, **_rechte(request.user)})


@recht_erforderlich(M, "aendern")
def projekt_bearbeiten(request, pk):
    p = get_object_or_404(Projekt, pk=pk)
    if not p.ist_offen:
        messages.error(request, f"{p.nummer} ist {p.get_status_display().lower()} und kann nicht bearbeitet werden.")
        return redirect("projekte:projekt", p.pk)
    gesperrt = not services.budget_aenderbar(p, request.user)
    form = ProjektForm(request.POST or None, instance=Projekt.objects.get(pk=p.pk), budget_gesperrt=gesperrt)
    if request.method == "POST" and form.is_valid():
        daten = {f: form.cleaned_data[f] for f in form.Meta.fields if not form.fields[f].disabled}
        try:
            services.projekt_bearbeiten(p, daten, request.user)
        except (ProjektFehler, ValidationError) as exc:
            _formfehler(form, exc)
        else:
            messages.success(request, f"{p.nummer} gespeichert.")
            return redirect("projekte:projekt", p.pk)
    return render(request, "projekte/projekt_form.html", {"aktiv": "projekte", "form": form, "p": p, "neu": False,
                                                           "budget_gesperrt": gesperrt})


@require_POST
@recht_erforderlich(M, "aendern")
def projekt_aktion(request, pk, aktion):
    p = get_object_or_404(Projekt, pk=pk)
    if aktion not in services.AKTIONEN:
        messages.error(request, "Unbekannte Aktion.")
    elif not hat_recht(request.user, M, services.AKTIONEN[aktion][2]):
        messages.error(request, "Für diese Aktion fehlt Ihnen das Recht.")
    else:
        try:
            services.projekt_status(p, aktion, request.user, grund=request.POST.get("grund", ""))
            messages.success(request, f"{p.nummer} {services.AKTIONSTEXTE[aktion]}.")
        except ProjektFehler as exc:
            messages.error(request, str(exc))
    return redirect("projekte:projekt", p.pk)


@require_POST
@recht_erforderlich(M, "aendern")
def projekt_verschieben(request, pk):
    p = get_object_or_404(Projekt, pk=pk)
    form = VerschiebenForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Bitte die Anzahl Tage (−3650 bis 3650) angeben.")
    else:
        try:
            p = services.projekt_verschieben(p, form.cleaned_data["tage"], request.user)
            messages.success(request, f"{p.nummer} verschoben: {p.start:%d.%m.%Y} – {p.ende:%d.%m.%Y}.")
        except (ProjektFehler, ValidationError) as exc:
            messages.error(request, _fehlertext(exc))
    return redirect("projekte:projekt", p.pk)


# ---------------------------------------------------------------- Unterformulare (Phase, Meilenstein, …)

def _offen_oder_zurueck(request, p):
    if p.ist_offen:
        return None
    messages.error(request, f"{p.nummer} ist {p.get_status_display().lower()} – keine Änderungen möglich.")
    return redirect("projekte:projekt", p.pk)


def _formular(request, p, titel, form, hinweis="", **extra):
    return render(request, "projekte/form.html", {"aktiv": "projekte", "p": p, "titel": titel, "form": form,
                                                   "hinweis": hinweis, **extra})


@recht_erforderlich(M, "aendern")
def phase_formular(request, pk, phase_pk=None):
    p = get_object_or_404(Projekt, pk=pk)
    if (zurueck := _offen_oder_zurueck(request, p)) is not None:
        return zurueck
    ph = get_object_or_404(Projektphase, pk=phase_pk, projekt=p) if phase_pk else None
    form = PhaseForm(request.POST or None, instance=Projektphase.objects.get(pk=ph.pk) if ph else None, projekt=p)
    if request.method == "POST" and form.is_valid():
        try:
            ph = services.phase_speichern(p, form.cleaned_data, request.user, phase=ph)
        except (ProjektFehler, ValidationError) as exc:
            _formfehler(form, exc)
        else:
            messages.success(request, f"Phase „{ph.name}“ gespeichert.")
            return redirect("projekte:projekt", p.pk)
    return _formular(request, p, f"Phase „{ph.name}“ bearbeiten" if ph else "Neue Phase", form,
                     f"Projektzeitraum {p.start:%d.%m.%Y} – {p.ende:%d.%m.%Y}.")


@require_POST
@recht_erforderlich(M, "loeschen")
def phase_entfernen(request, pk, phase_pk):
    ph = get_object_or_404(Projektphase.objects.select_related("projekt"), pk=phase_pk, projekt_id=pk)
    try:
        services.phase_entfernen(ph, request.user)
        messages.success(request, f"Phase „{ph.name}“ entfernt.")
    except ProjektFehler as exc:
        messages.error(request, str(exc))
    return redirect("projekte:projekt", pk)


@recht_erforderlich(M, "aendern")
def meilenstein_formular(request, pk, ms_pk=None):
    p = get_object_or_404(Projekt, pk=pk)
    if (zurueck := _offen_oder_zurueck(request, p)) is not None:
        return zurueck
    ms = get_object_or_404(Meilenstein, pk=ms_pk, projekt=p) if ms_pk else None
    form = MeilensteinForm(request.POST or None, instance=Meilenstein.objects.get(pk=ms.pk) if ms else None,
                           projekt=p)
    if request.method == "POST" and form.is_valid():
        try:
            ms = services.meilenstein_speichern(p, form.cleaned_data, request.user, meilenstein=ms)
        except (ProjektFehler, ValidationError) as exc:
            _formfehler(form, exc)
        else:
            messages.success(request, f"Meilenstein „{ms.name}“ gespeichert.")
            return redirect("projekte:projekt", p.pk)
    return _formular(request, p, f"Meilenstein „{ms.name}“ bearbeiten" if ms else "Neuer Meilenstein", form,
                     f"Termin im Projektzeitraum {p.start:%d.%m.%Y} – {p.ende:%d.%m.%Y}.")


@require_POST
@recht_erforderlich(M)
def meilenstein_aktion(request, pk, ms_pk, aktion):
    ms = get_object_or_404(Meilenstein.objects.select_related("projekt"), pk=ms_pk, projekt_id=pk)
    recht = "loeschen" if aktion == "entfernen" else "aendern"
    if not hat_recht(request.user, M, recht):
        messages.error(request, "Für diese Aktion fehlt Ihnen das Recht.")
        return redirect("projekte:projekt", pk)
    try:
        if aktion == "erreicht":
            datum = request.POST.get("datum", "").strip()
            from django.utils.dateparse import parse_date

            services.meilenstein_erreicht(ms, request.user, parse_date(datum) if datum else None)
            messages.success(request, f"Meilenstein „{ms.name}“ als erreicht gemeldet.")
        elif aktion == "zuruecksetzen":
            services.meilenstein_zuruecksetzen(ms, request.user, request.POST.get("grund", ""))
            messages.success(request, f"Meilenstein „{ms.name}“ wieder offen.")
        elif aktion == "entfernen":
            services.meilenstein_entfernen(ms, request.user)
            messages.success(request, f"Meilenstein „{ms.name}“ entfernt.")
        else:
            messages.error(request, "Unbekannte Aktion.")
    except (ProjektFehler, ValueError) as exc:
        messages.error(request, str(exc) if isinstance(exc, ProjektFehler) else "Ungültiges Datum.")
    return redirect("projekte:projekt", pk)


def _belegvorschlaege():
    """Nummern noch nicht zugeordneter Belege für die Eingabehilfe (je Art die 30 neuesten)."""
    from apps.einkauf.models import Bestellung
    from apps.fibu.models import Eingangsrechnung
    from apps.produktion.models import Fertigungsauftrag

    best = Bestellung.objects.filter(typ="BESTELLUNG", projektzuordnung__isnull=True).exclude(
        status="STORNIERT").select_related("lieferant").order_by("-pk")[:30]
    er = Eingangsrechnung.objects.filter(projektzuordnung__isnull=True).exclude(status="STORNIERT").select_related(
        "lieferant").order_by("-pk")[:30]
    fa = Fertigungsauftrag.objects.filter(projektzuordnung__isnull=True).exclude(status="STORNIERT").select_related(
        "artikel").order_by("-pk")[:30]
    return ([(b.nummer, f"Bestellung · {b.lieferant.name}") for b in best if b.nummer]
            + [(r.nummer, f"Eingangsrechnung · {r.lieferant.name}") for r in er if r.nummer]
            + [(a.nummer, f"FA · {a.artikel.bezeichnung}") for a in fa if a.nummer])


@recht_erforderlich(M, "aendern")
def zuordnung_neu(request, pk):
    p = get_object_or_404(Projekt, pk=pk)
    if (zurueck := _offen_oder_zurueck(request, p)) is not None:
        return zurueck
    form = ZuordnungForm(request.POST or None, projekt=p, initial={"art": request.GET.get("art", "BESTELLUNG")})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            z = services.zuordnen(p, d["art"], d["beleg"], request.user, kostenart=d["kostenart"], phase=d["phase"])
        except (ProjektFehler, ValidationError) as exc:
            _formfehler(form, exc)
        else:
            messages.success(request, f"{z.get_art_display()} {z.beleg} zugeordnet.")
            return redirect("projekte:projekt", p.pk)
    return _formular(request, p, "Beleg zuordnen", form,
                     "Zugeordnete Belege fließen als Ist (bzw. Obligo bei offenen Bestellungen) in das Budget ein. "
                     "Fertigungsaufträge aus dem Kundenauftrag des Projekts werden automatisch berücksichtigt.",
                     vorschlaege=_belegvorschlaege())


@require_POST
@recht_erforderlich(M, "loeschen")
def zuordnung_loesen(request, pk, z_pk):
    z = get_object_or_404(Projektzuordnung.objects.select_related("projekt"), pk=z_pk, projekt_id=pk)
    try:
        services.zuordnung_loesen(z, request.user, request.POST.get("grund", ""))
        messages.success(request, "Zuordnung gelöst.")
    except ProjektFehler as exc:
        messages.error(request, str(exc))
    return redirect("projekte:projekt", pk)


@recht_erforderlich(M, "aendern")
def buchung_neu(request, pk):
    p = get_object_or_404(Projekt, pk=pk)
    if (zurueck := _offen_oder_zurueck(request, p)) is not None:
        return zurueck
    form = BuchungForm(request.POST or None, projekt=p)
    if request.method == "POST" and form.is_valid():
        try:
            b = services.buchen(p, request.user, **form.cleaned_data)
        except (ProjektFehler, ValidationError) as exc:
            _formfehler(form, exc)
        else:
            messages.success(request, f"Gebucht: {b.text} ({services.euro(b.betrag)}).")
            return redirect(reverse("projekte:projekt", args=[p.pk]) + "#buchungen")
    return _formular(request, p, "Kosten / Stunden buchen", form,
                     f"Stundensatz dieses Projekts: {services.euro(p.satz)} je Stunde. Buchungen sind unveränderlich "
                     "– Korrekturen erfolgen per Storno (Gegenbuchung).")


@require_POST
@recht_erforderlich(M, "loeschen")
def buchung_storno(request, pk, b_pk):
    b = get_object_or_404(Projektbuchung.objects.select_related("projekt"), pk=b_pk, projekt_id=pk)
    try:
        services.buchung_stornieren(b, request.user, request.POST.get("grund", ""))
        messages.success(request, f"Buchung „{b.text}“ storniert.")
    except ProjektFehler as exc:
        messages.error(request, str(exc))
    return redirect(reverse("projekte:projekt", args=[pk]) + "#buchungen")
