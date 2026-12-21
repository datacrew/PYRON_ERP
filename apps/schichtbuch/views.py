"""Oberfläche Schichtübergabebuch (P6 A3): Übersicht mit Filtern, Erfassung mit Entwurf/Freigabe, Korrekturen als
neue Version, Bearbeitungsstatus/Zuständigkeit/Lesebestätigung und Schichtübergaben. Rechte über das Modul
„schichtbuch“ (siehe ``apps.py``); Sichtbarkeit je Linie über ``services.eintraege_sichtbar``."""
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import BearbeitenForm, EintragForm, FilterForm, KorrekturForm, UebergabeNeuForm
from .models import Eintrag, EintragVersion, SchichtbuchFehler, Uebergabe

MODUL = services.MODUL
LISTE_RELATED = ("aktuelle_version__schicht", "aktuelle_version__linie", "aktuelle_version__arbeitsplatz",
                 "aktuelle_version__fertigungsauftrag", "aktuelle_version__wartungsauftrag", "verantwortlich")


def _rechte(user):
    return {a: hat_recht(user, MODUL, a) for a in ("anlegen", "aendern", "freigeben", "loeschen")}


def _eintrag(request, pk):
    """Eintrag laden; nicht sichtbare Einträge verhalten sich wie nicht vorhandene (404)."""
    eintrag = get_object_or_404(Eintrag.objects.select_related(*LISTE_RELATED, "aktuelle_version__stoermeldung",
                                                               "angelegt_von"), pk=pk)
    if not services.darf_sehen(request.user, eintrag):
        raise Http404("Eintrag nicht gefunden.")
    return eintrag


def _eigener_entwurf(request, eintrag):
    version = eintrag.versionen.filter(status=EintragVersion.Status.ENTWURF).first()
    if version is None or version.erstellt_von_id != request.user.pk:
        raise Http404("Kein eigener Entwurf zu diesem Eintrag.")
    return version


# ------------------------------------------------------------------ Übersicht

@recht_erforderlich(MODUL)
def index(request):
    user = request.user
    form = FilterForm(request.GET or {"status": "offen"})
    qs = services.eintraege_sichtbar(user).select_related(*LISTE_RELATED)
    f = form.cleaned_data if form.is_valid() else {"status": "offen"}
    status = f.get("status")
    if status == "offen":
        qs = qs.exclude(status=Eintrag.Status.ERLEDIGT)
    elif status:
        qs = qs.filter(status=status)
    if f.get("kategorie"):
        qs = qs.filter(aktuelle_version__kategorie=f["kategorie"])
    if f.get("linie"):
        qs = qs.filter(services._linien_q([f["linie"].pk], "aktuelle_version__"))
    if f.get("schicht"):
        qs = qs.filter(aktuelle_version__schicht=f["schicht"])
    if f.get("von"):
        qs = qs.filter(aktuelle_version__datum__gte=f["von"])
    if f.get("bis"):
        qs = qs.filter(aktuelle_version__datum__lte=f["bis"])
    if f.get("q"):
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(aktuelle_version__titel__icontains=f["q"])
                       | Q(aktuelle_version__text__icontains=f["q"]))
    if f.get("mir"):
        qs = qs.filter(verantwortlich=user)
    seite = Paginator(qs.order_by("-aktuelle_version__datum", "-freigegeben_am", "-pk"), 50).get_page(
        request.GET.get("page"))
    schicht, datum = services.aktuelle_schicht()
    entwuerfe = (EintragVersion.objects.filter(status=EintragVersion.Status.ENTWURF, erstellt_von=user)
                 .select_related("eintrag", "schicht").order_by("-erstellt_am")[:20])
    ungelesen = services.ungelesen(user).select_related("aktuelle_version").order_by("-freigegeben_am")
    return render(request, "schichtbuch/index.html", {
        "form": form, "page_obj": seite, "eintraege": seite.object_list, "schicht": schicht, "datum": datum,
        "entwuerfe": entwuerfe, "ungelesen": ungelesen[:10], "ungelesen_anzahl": ungelesen.count(),
        "sieht_alle": services.sieht_alle_linien(user), "ohne_linie": not services.linien_ids(user),
        **_rechte(user),
    })


# ------------------------------------------------------------------ Einträge

def _speichern_und_freigeben(request, version):
    if "freigeben" in request.POST:
        eintrag = services.freigeben(version, request.user)
        messages.success(request, f"Eintrag {eintrag.nummer} freigegeben – er ist jetzt unveränderlich und für "
                                  "die Folgeschicht sichtbar.")
    else:
        messages.success(request, "Entwurf gespeichert (nur für Sie sichtbar, noch nicht freigegeben).")
    return redirect("schichtbuch:eintrag", version.eintrag_id)


@recht_erforderlich(MODUL, "anlegen")
def eintrag_neu(request):
    schicht, datum = services.aktuelle_schicht()
    initial = {"schicht": schicht, "datum": datum, "linie": request.GET.get("linie"),
               "kategorie": request.GET.get("kategorie"), "fertigungsauftrag": request.GET.get("fa"),
               "wartungsauftrag": request.GET.get("wa"), "stoermeldung": request.GET.get("sm")}
    form = EintragForm(request.POST or None, initial={k: v for k, v in initial.items() if v})
    if request.method == "POST" and form.is_valid():
        try:
            eintrag = services.entwurf_anlegen(form.daten(), request.user)
            return _speichern_und_freigeben(request, eintrag.versionen.get())
        except SchichtbuchFehler as exc:
            form.add_error(None, str(exc))
    return render(request, "schichtbuch/eintrag_form.html", {"form": form, "titel": "Neuer Schichtbuch-Eintrag"})


@recht_erforderlich(MODUL, "anlegen")
def entwurf_bearbeiten(request, pk):
    eintrag = _eintrag(request, pk)
    version = _eigener_entwurf(request, eintrag)
    korrektur = version.vorgaenger_id is not None
    form = EintragForm(request.POST or None, instance=version, korrektur=korrektur, mit_zustaendig=not korrektur,
                       initial={"verantwortlich": eintrag.verantwortlich_id})
    if request.method == "POST" and form.is_valid():
        try:
            services.entwurf_speichern(version, form.daten(), request.user)
            return _speichern_und_freigeben(request, version)
        except SchichtbuchFehler as exc:
            form.add_error(None, str(exc))
    titel = f"Korrektur {eintrag.nummer} – Version {version.version}" if korrektur else "Entwurf bearbeiten"
    return render(request, "schichtbuch/eintrag_form.html", {"form": form, "titel": titel, "eintrag": eintrag,
                                                              "version": version})


@recht_erforderlich(MODUL)
def eintrag_detail(request, pk):
    user = request.user
    eintrag = _eintrag(request, pk)
    versionen = list(eintrag.versionen.select_related("erstellt_von", "freigegeben_von", "vorgaenger")
                     .order_by("-version"))
    entwurf = next((v for v in versionen if not v.ist_freigegeben), None)
    aktuell = eintrag.aktuelle_version
    gelesen = list(aktuell.lesebestaetigungen.select_related("benutzer")) if aktuell else []
    rechte = _rechte(user)
    return render(request, "schichtbuch/eintrag_detail.html", {
        "eintrag": eintrag, "v": aktuell or entwurf, "versionen": versionen, "entwurf": entwurf,
        "eigener_entwurf": entwurf is not None and entwurf.erstellt_von_id == user.pk,
        "verlauf": eintrag.verlauf.select_related("benutzer").order_by("-zeitpunkt", "-pk"),
        "gelesen": gelesen, "selbst_gelesen": any(lb.benutzer_id == user.pk for lb in gelesen),
        "bearbeiten_form": BearbeitenForm(initial={"status": eintrag.status,
                                                   "verantwortlich": eintrag.verantwortlich_id},
                                          aktuell=eintrag.verantwortlich_id),
        "korrektur_form": KorrekturForm(),
        "uebergaben": eintrag.uebergabepunkte.select_related("uebergabe__schicht", "uebergabe__linie")
                              .order_by("-uebergabe__abgeschlossen_am")[:10],
        **rechte,
    })


def _aktion(request, funktion, erfolg):
    try:
        funktion()
    except SchichtbuchFehler as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, erfolg)


@require_POST
@recht_erforderlich(MODUL, "anlegen")
def freigeben(request, pk):
    eintrag = _eintrag(request, pk)
    version = _eigener_entwurf(request, eintrag)
    _aktion(request, lambda: services.freigeben(version, request.user),
            "Eintrag freigegeben – er ist jetzt unveränderlich.")
    return redirect("schichtbuch:eintrag", pk)


@require_POST
@recht_erforderlich(MODUL, "aendern")
def korrektur(request, pk):
    eintrag = _eintrag(request, pk)
    form = KorrekturForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Bitte einen Korrekturgrund angeben.")
        return redirect("schichtbuch:eintrag", pk)
    try:
        services.korrektur_anlegen(eintrag, request.user, form.cleaned_data["korrekturgrund"])
    except SchichtbuchFehler as exc:
        messages.error(request, str(exc))
        return redirect("schichtbuch:eintrag", pk)
    messages.info(request, "Korrekturentwurf angelegt. Die bisherige Version bleibt gültig, bis die Korrektur "
                           "freigegeben ist.")
    return redirect("schichtbuch:entwurf", pk)


@require_POST
@recht_erforderlich(MODUL, "anlegen")
def entwurf_loeschen(request, pk):
    eintrag = _eintrag(request, pk)
    version = eintrag.versionen.filter(status=EintragVersion.Status.ENTWURF).first()
    if version is None:
        raise Http404("Kein Entwurf vorhanden.")
    erste = eintrag.aktuelle_version_id is None
    try:
        services.entwurf_loeschen(version, request.user)
    except SchichtbuchFehler as exc:
        messages.error(request, str(exc))
        return redirect("schichtbuch:eintrag", pk)
    messages.success(request, "Entwurf verworfen.")
    return redirect("schichtbuch:index") if erste else redirect("schichtbuch:eintrag", pk)


@require_POST
@recht_erforderlich(MODUL, "aendern")
def bearbeiten(request, pk):
    eintrag = _eintrag(request, pk)
    form = BearbeitenForm(request.POST, aktuell=eintrag.verantwortlich_id)
    if not form.is_valid():
        messages.error(request, "Eingaben unvollständig: " + "; ".join(
            f"{form.fields[f].label}: {' '.join(e)}" for f, e in form.errors.items()))
        return redirect("schichtbuch:eintrag", pk)
    d = form.cleaned_data
    _aktion(request, lambda: services.bearbeiten(eintrag, request.user, status=d["status"],
                                                 verantwortlich=d["verantwortlich"], kommentar=d["kommentar"]),
            "Änderung gespeichert und im Verlauf protokolliert.")
    return redirect("schichtbuch:eintrag", pk)


@require_POST
@recht_erforderlich(MODUL)
def gelesen(request, pk):
    eintrag = _eintrag(request, pk)
    _aktion(request, lambda: services.lesen_bestaetigen(eintrag, request.user), "Lesebestätigung gespeichert.")
    return redirect("schichtbuch:index") if request.POST.get("weiter") == "index" else redirect("schichtbuch:eintrag", pk)


# ------------------------------------------------------------------ Übergaben

def _uebergabe(request, pk):
    u = get_object_or_404(Uebergabe.objects.select_related("schicht", "linie", "folgeschicht", "erstellt_von",
                                                           "abgeschlossen_von"), pk=pk)
    if not services.uebergaben_sichtbar(request.user).filter(pk=u.pk).exists():
        raise Http404("Übergabe nicht gefunden.")
    return u


@recht_erforderlich(MODUL)
def uebergaben(request):
    qs = services.uebergaben_sichtbar(request.user).select_related("schicht", "linie", "folgeschicht",
                                                                   "abgeschlossen_von")
    status = request.GET.get("status", "")
    if status in Uebergabe.Status.values:
        qs = qs.filter(status=status)
    seite = Paginator(qs.order_by("-datum", "-schicht__reihenfolge", "-pk"), 50).get_page(request.GET.get("page"))
    return render(request, "schichtbuch/uebergaben.html", {"page_obj": seite, "uebergaben": seite.object_list,
                                                            "status": status, **_rechte(request.user)})


@recht_erforderlich(MODUL, "anlegen")
def uebergabe_neu(request):
    user = request.user
    schicht, datum = services.aktuelle_schicht()
    linien = None if services.sieht_alle_linien(user) else services.linien_ids(user)
    form = UebergabeNeuForm(request.POST or None, linien=linien,
                            initial={"schicht": schicht, "datum": datum, "linie": request.GET.get("linie")})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            u = services.uebergabe_anlegen(d["datum"], d["schicht"], d["linie"], user, d["bemerkung"])
        except (SchichtbuchFehler, IntegrityError) as exc:
            form.add_error(None, str(exc) if isinstance(exc, SchichtbuchFehler)
                           else "Für diese Schicht und Linie gibt es bereits eine Übergabe.")
        else:
            messages.success(request, "Übergabe angelegt. Bitte die Punkte prüfen und die Übergabe abschließen.")
            return redirect("schichtbuch:uebergabe", u.pk)
    return render(request, "schichtbuch/uebergabe_neu.html", {"form": form})


@recht_erforderlich(MODUL)
def uebergabe_detail(request, pk):
    user = request.user
    u = _uebergabe(request, pk)
    if u.ist_abgeschlossen:
        punkte = [(p.art, p.neu, p.eintrag, p) for p in
                  u.punkte.select_related("eintrag", "version__schicht", "version__linie", "version__arbeitsplatz")]
        seit = u.seit
        folge = (u.folgeschicht, u.folgedatum)
    else:
        seit, liste = services.punkte_ermitteln(u)
        punkte = [(art, neu, e, None) for art, neu, e in liste]
        folge = services.folgeschicht(u.schicht, u.datum)
    ausgeblendet = 0
    if not services.sieht_alle_linien(user) and punkte:
        sichtbar = set(services.eintraege_sichtbar(user).filter(pk__in=[p[2].pk for p in punkte])
                       .values_list("pk", flat=True))
        ausgeblendet = sum(1 for p in punkte if p[2].pk not in sichtbar)
        punkte = [p for p in punkte if p[2].pk in sichtbar]
    bestaetigungen = list(u.bestaetigungen.select_related("benutzer"))
    return render(request, "schichtbuch/uebergabe_detail.html", {
        "u": u, "seit": seit, "folgeschicht": folge[0], "folgedatum": folge[1],
        "offen": [p for p in punkte if p[0] == "OFFEN"], "erledigt": [p for p in punkte if p[0] == "ERLEDIGT"],
        "ausgeblendet": ausgeblendet, "bestaetigungen": bestaetigungen,
        "selbst_uebernommen": any(b.benutzer_id == user.pk for b in bestaetigungen),
        "jetzt": timezone.now(), **_rechte(user),
    })


@require_POST
@recht_erforderlich(MODUL, "anlegen")
def uebergabe_abschliessen(request, pk):
    u = _uebergabe(request, pk)
    _aktion(request, lambda: services.uebergabe_abschliessen(u, request.user),
            "Übergabe abgeschlossen und festgeschrieben – die Folgeschicht kann sie jetzt übernehmen.")
    return redirect("schichtbuch:uebergabe", pk)


@require_POST
@recht_erforderlich(MODUL)
def uebergabe_uebernehmen(request, pk):
    u = _uebergabe(request, pk)
    _aktion(request, lambda: services.uebernahme_bestaetigen(u, request.user), "Übernahme bestätigt.")
    return redirect("schichtbuch:uebergabe", pk)


@require_POST
@recht_erforderlich(MODUL, "anlegen")
def uebergabe_loeschen(request, pk):
    u = _uebergabe(request, pk)
    if u.ist_abgeschlossen:
        messages.error(request, "Abgeschlossene Übergaben können nicht gelöscht werden.")
        return redirect("schichtbuch:uebergabe", pk)
    if u.erstellt_von_id != request.user.pk and not hat_recht(request.user, MODUL, "loeschen"):
        messages.error(request, "Nur der Ersteller oder Benutzer mit Löschrecht können den Entwurf löschen.")
        return redirect("schichtbuch:uebergabe", pk)
    u.delete()
    messages.success(request, "Übergabe-Entwurf gelöscht.")
    return redirect("schichtbuch:uebergaben")
