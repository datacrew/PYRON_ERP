"""Oberfläche der Benachrichtigungszentrale (P6 D3): eigene Hinweise mit Filtern, Gelesen-/Ausblenden-Status,
persönliche Einstellungen, Abgleich und Protokoll. Rechte über das Modul „benachrichtigungen“ (siehe ``apps.py``).

Jeder Benutzer sieht ausschließlich seine eigenen Benachrichtigungen; auch mit Recht „freigeben“ gibt es keine
Ansicht fremder Hinweise oder Lesezeiten (Datensparsamkeit, keine Leistungs- und Verhaltenskontrolle)."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.core.performance import SEITENGROESSE
from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .models import Benachrichtigung, Protokoll, Stufe
from .quellen import KATEGORIEN, QUELLEN

MODUL = services.MODUL
STATUS = {"offen": "Offen", "ungelesen": "Ungelesen", "erledigt": "Erledigt", "alle": "Alle"}


def _rechte(user):
    return {f"darf_{a}": hat_recht(user, MODUL, a) for a in ("aendern", "freigeben")}


def _pruefe(request, aktion):
    if not hat_recht(request.user, MODUL, aktion):
        raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „{MODUL}“.")


def _zurueck(request, standard="benachrichtigungen:index"):
    ziel = request.POST.get("weiter") or request.GET.get("weiter") or ""
    if ziel and url_has_allowed_host_and_scheme(ziel, allowed_hosts={request.get_host()},
                                                require_https=request.is_secure()):
        return redirect(ziel)
    return redirect(standard)


# ------------------------------------------------------------------ Liste

@recht_erforderlich(MODUL)
def index(request):
    benutzer = request.user
    if request.GET.get("page") in (None, "", "1"):
        erg = services.bei_bedarf_abgleichen(benutzer)
        if erg is not None and erg.fehler:
            messages.warning(request, "Einige Quellen konnten nicht gelesen werden: " + ", ".join(erg.fehler) + ".")
    status = request.GET.get("status", "offen")
    status = status if status in STATUS else "offen"
    kategorie = request.GET.get("kategorie", "")
    kategorie = kategorie if kategorie in KATEGORIEN else ""
    zugewiesen = request.GET.get("zugewiesen") == "1"

    basis = Benachrichtigung.objects.filter(empfaenger=benutzer)
    qs = basis
    if status == "offen":
        qs = qs.filter(erledigt_am__isnull=True)
    elif status == "ungelesen":
        qs = qs.filter(erledigt_am__isnull=True, gelesen_am__isnull=True)
    elif status == "erledigt":
        qs = qs.filter(erledigt_am__isnull=False).order_by("-erledigt_am", "-pk")
    if kategorie:
        qs = qs.filter(kategorie=kategorie)
    if zugewiesen:
        qs = qs.filter(mir_zugewiesen=True)
    if status in ("offen", "ungelesen"):
        # dringende zuerst, dann nach Fälligkeit
        from django.db.models import Case, IntegerField, Value, When

        rang = Case(When(stufe=Stufe.DANGER, then=Value(0)), When(stufe=Stufe.WARNING, then=Value(1)),
                    default=Value(2), output_field=IntegerField())
        qs = qs.annotate(rang=rang).order_by("rang", "faellig_am", "-erstmals_am", "-pk")

    k = basis.aggregate(
        offen=Count("pk", filter=Q(erledigt_am__isnull=True)),
        ungelesen=Count("pk", filter=Q(erledigt_am__isnull=True, gelesen_am__isnull=True)),
        dringend=Count("pk", filter=Q(erledigt_am__isnull=True, stufe=Stufe.DANGER)),
        zugewiesen=Count("pk", filter=Q(erledigt_am__isnull=True, mir_zugewiesen=True)))
    je_kategorie = dict(basis.filter(erledigt_am__isnull=True).values_list("kategorie").annotate(n=Count("pk")))
    kategorien = [(code, text, icon, je_kategorie.get(code, 0)) for code, (text, icon) in KATEGORIEN.items()]
    seite = Paginator(qs, SEITENGROESSE).get_page(request.GET.get("page"))
    return render(request, "benachrichtigungen/index.html", {
        "page_obj": seite, "k": k, "status": status, "status_auswahl": STATUS, "kategorie": kategorie,
        "kategorien": kategorien, "kategorie_text": {c: t for c, (t, _) in KATEGORIEN.items()},
        "kategorie_icon": {c: i for c, (_, i) in KATEGORIEN.items()}, "zugewiesen": zugewiesen,
        "einst": services.einstellung(benutzer), **_rechte(benutzer)})


@recht_erforderlich(MODUL)
def anzahl(request):
    """Zähler für die Glocke in der Kopfzeile (JSON, gecacht)."""
    return JsonResponse({"ungelesen": services.anzahl_ungelesen(request.user)})


@recht_erforderlich(MODUL)
def oeffnen(request, pk):
    """Markiert den Hinweis als gelesen und öffnet den Vorgang im Quellmodul."""
    b = get_object_or_404(Benachrichtigung, pk=pk, empfaenger=request.user)
    if b.gelesen_am is None and hat_recht(request.user, MODUL, "aendern"):
        services.gelesen(request.user, [b.pk])
    if b.url and b.url.startswith("/") and not b.url.startswith("//"):
        return redirect(b.url)
    return redirect("benachrichtigungen:index")


@require_POST
@recht_erforderlich(MODUL, "aendern")
def gelesen(request):
    ids = [int(i) for i in request.POST.getlist("ids") if i.isdigit()]
    n = services.gelesen(request.user, ids or None)
    messages.success(request, f"{n} Benachrichtigung(en) als gelesen markiert.")
    return _zurueck(request)


@require_POST
@recht_erforderlich(MODUL, "aendern")
def ausblenden(request, pk):
    b = get_object_or_404(Benachrichtigung, pk=pk, empfaenger=request.user)
    if services.ausblenden(request.user, b):
        messages.success(request, f"„{b.titel}“ ausgeblendet. Meldet die Quelle eine dringendere Stufe, erscheint "
                                  "der Hinweis wieder.")
    else:
        messages.info(request, "Der Hinweis ist bereits erledigt.")
    return _zurueck(request)


@require_POST
@recht_erforderlich(MODUL, "aendern")
def einblenden(request, pk):
    b = get_object_or_404(Benachrichtigung, pk=pk, empfaenger=request.user)
    if services.wieder_einblenden(request.user, b):
        messages.success(request, f"„{b.titel}“ wieder eingeblendet.")
    else:
        messages.info(request, "Nur ausgeblendete Hinweise können wieder eingeblendet werden.")
    return _zurueck(request)


@require_POST
@recht_erforderlich(MODUL, "aendern")
def abgleichen(request):
    erg = services.abgleichen(request.user, ausgeloest_von=request.user)
    (messages.warning if erg.fehler else messages.success)(request, erg.meldung)
    return _zurueck(request)


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def abgleich_alle(request):
    from apps.jobs.queue import einreihen

    job, neu = einreihen("benachrichtigungen.abgleich", titel="Benachrichtigungen aller Benutzer abgleichen",
                         benutzer=request.user, eindeutig="benachrichtigungen.abgleich.alle")
    messages.success(request, "Abgleich aller Benutzer eingereiht." if neu
                     else "Ein Abgleich aller Benutzer ist bereits eingereiht bzw. läuft.")
    return redirect("jobs:detail", job.pk)


# ------------------------------------------------------------------ Einstellungen / Protokoll

@recht_erforderlich(MODUL)
def einstellungen(request):
    benutzer = request.user
    einst = services.einstellung(benutzer)
    quellen = services.quellen_fuer(benutzer)
    if request.method == "POST":
        _pruefe(request, "aendern")
        aktiv = set(request.POST.getlist("quellen"))
        aus = [q.code for q in quellen if q.code not in aktiv]
        # Abbestellungen nicht zugänglicher Quellen bleiben erhalten (z. B. nach Rechteänderung)
        aus += [c for c in (einst.quellen_aus or []) if c in QUELLEN and c not in {q.code for q in quellen}]
        services.einstellung_speichern(benutzer, aus, request.POST.get("nur_zugewiesen") == "on",
                                       request.POST.get("mail") == "on")
        messages.success(request, "Einstellungen gespeichert. Die Hinweise werden beim nächsten Öffnen neu abgeglichen.")
        return redirect("benachrichtigungen:index")
    aus = set(einst.quellen_aus or [])
    zeilen = [(q, q.code not in aus) for q in sorted(quellen, key=lambda q: (list(KATEGORIEN).index(q.kategorie)
                                                                            if q.kategorie in KATEGORIEN else 99,
                                                                            q.titel))]
    return render(request, "benachrichtigungen/einstellungen.html", {
        "einst": einst, "zeilen": zeilen, "mail_aktiv": services.mail_aktiv(), "hat_email": bool(benutzer.email),
        "gesperrt": [q for q in QUELLEN.values() if q not in quellen], **_rechte(benutzer)})


@recht_erforderlich(MODUL)
def protokoll(request):
    """Eigenes Protokoll; mit Recht „freigeben“ zusätzlich die Gesamtläufe (alle Benutzer, nur Summen – keine
    Auswertung je Person)."""
    alle = hat_recht(request.user, MODUL, "freigeben") and request.GET.get("alle") == "1"
    qs = Protokoll.objects.select_related("benutzer", "empfaenger")
    if alle:
        qs = qs.filter(Q(aktion=Protokoll.Aktion.ABGLEICH, empfaenger__isnull=True) | Q(empfaenger=request.user))
    else:
        qs = qs.filter(empfaenger=request.user)
    aktion = request.GET.get("aktion", "")
    if aktion in Protokoll.Aktion.values:
        qs = qs.filter(aktion=aktion)
    seite = Paginator(qs, SEITENGROESSE).get_page(request.GET.get("page"))
    return render(request, "benachrichtigungen/protokoll.html", {
        "page_obj": seite, "aktion": aktion, "aktionen": Protokoll.Aktion.choices, "alle": alle,
        **_rechte(request.user)})
