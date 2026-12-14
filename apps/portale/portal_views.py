"""Views des Kunden-/Lieferantenportals unter ``/portal/`` (P5 E8).

Sicherheitsprinzipien:

* Jede Portal-View ist mit ``portal_login_erforderlich`` geschützt (eigene Portal-Sitzung, Rollenprüfung).
* Alle Objekte werden ausschließlich über die ``services.*_fuer``-Abfragen geladen, die auf den Geschäftspartner
  des Portalbenutzers eingeschränkt sind. Fremde oder unbekannte IDs liefern 404 und werden als „Zugriff
  verweigert“ protokolliert.
* Belege werden nur gelesen; PDFs werden ausschließlich aus dem Archiv (mit Prüfsummenkontrolle) ausgeliefert.
* Jede Ansicht und jeder Download wird im append-only Zugriffsprotokoll festgehalten.
"""
from django.core.paginator import Paginator
from django.db.models import Count, Prefetch, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.vertrieb.models import Lieferung

from . import services
from .forms import AnmeldeForm, BestaetigungForm, PasswortForm, VergessenForm
from .models import PortalFehler, PortalProtokoll
from .sitzung import portal_login_erforderlich, portal_pfad, sitzung_beenden, sitzung_beginnen, sitzung_pruefen

PA = PortalProtokoll.Aktion
SEITENGROESSE = 25


def _firma():
    from apps.core.models import Mandant

    m = Mandant.aktuell()
    return m.name if m else "PYRON ERP"


def _render(request, template, kontext=None, status=200):
    kontext = dict(kontext or {})
    kontext.setdefault("pb", getattr(request, "portal_benutzer", None))
    kontext.setdefault("firma", _firma())
    return render(request, template, kontext, status=status)


def _objekt_oder_404(request, queryset, pk, bezeichnung):
    """Lädt ein Objekt nur aus der partnergefilterten Abfrage; sonst 404 + Protokoll „Zugriff verweigert“."""
    obj = queryset.filter(pk=pk).first()
    if obj is None:
        services.protokollieren(PA.VERWEIGERT, request=request, pb=request.portal_benutzer,
                                objekt=f"{bezeichnung} #{pk}", text="Fremdes oder unbekanntes Objekt")
        raise Http404("Nicht gefunden.")
    return obj


def _seite(request, queryset):
    return Paginator(queryset, SEITENGROESSE).get_page(request.GET.get("seite"))


# ------------------------------------------------------------------ Anmeldung / Passwort

def anmelden(request):
    pb, grund = sitzung_pruefen(request)
    if not grund:
        return redirect("portal:start")
    weiter = request.POST.get("weiter") or request.GET.get("weiter") or ""
    if not (weiter.startswith(portal_pfad()) and url_has_allowed_host_and_scheme(
            weiter, allowed_hosts={request.get_host()}, require_https=request.is_secure())):
        weiter = reverse("portal:start")
    form = AnmeldeForm(request.POST or None)
    fehler, status = "", 200
    if request.method == "POST":
        if form.is_valid():
            ergebnis = services.anmelden(request, form.cleaned_data["email"], form.cleaned_data["passwort"])
            if ergebnis.ok:
                sitzung_beginnen(request, ergebnis.pb)
                return redirect(weiter)
            fehler, status = ergebnis.fehler, ergebnis.status
        else:
            fehler = services.FEHLER_ALLGEMEIN
    return _render(request, "portal/anmelden.html", {
        "form": form, "fehler": fehler, "weiter": weiter, "pb": None,
        "abgelaufen": request.GET.get("abgelaufen") == "1", "gesetzt": request.GET.get("gesetzt") == "1",
        "abgemeldet": request.GET.get("abgemeldet") == "1"}, status=status)


@require_POST
def abmelden(request):
    pb, grund = sitzung_pruefen(request)
    if pb is not None and not grund:
        services.protokollieren(PA.ABMELDUNG, request=request, pb=pb)
    sitzung_beenden(request)
    return redirect(reverse("portal:anmelden") + "?abgemeldet=1")


def passwort_vergessen(request):
    form = VergessenForm(request.POST or None)
    gesendet = False
    if request.method == "POST" and form.is_valid():
        services.reset_anfordern(form.cleaned_data["email"], request=request)
        gesendet = True  # immer gleiche Antwort (keine Auskunft, ob die E-Mail bekannt ist)
    return _render(request, "portal/passwort_vergessen.html", {"form": form, "gesendet": gesendet, "pb": None})


def passwort(request, token):
    pb = services.benutzer_zu_token(token)
    if pb is None:
        return _render(request, "portal/passwort.html", {"ungueltig": True, "pb": None}, status=404)
    form = PasswortForm(request.POST or None)
    fehler = []
    if request.method == "POST" and form.is_valid():
        try:
            services.passwort_setzen(pb, form.cleaned_data["passwort"], request=request)
        except PortalFehler as exc:
            fehler = [str(exc)]
        else:
            sitzung_beenden(request)
            return redirect(reverse("portal:anmelden") + "?gesetzt=1")
    return _render(request, "portal/passwort.html", {"form": form, "fehler": fehler, "ziel": pb, "pb": None,
                                                     "einladung": pb.token_art == pb.TokenArt.EINLADUNG})


# ------------------------------------------------------------------ Start

@portal_login_erforderlich()
def start(request):
    pb = request.portal_benutzer
    kontext = {}
    if pb.ist_kunde:
        kontext["belege"] = services.belege_fuer(pb).order_by("-belegdatum", "-pk")[:5]
        kontext["auftraege_offen"] = (services.auftraege_fuer(pb)
                                      .filter(status__in=["BESTAETIGT", "TEILGELIEFERT"]).count())
        if pb.darf_offene_posten:
            kontext["op"] = services.offene_posten_fuer(pb).aggregate(summe=Sum("offen"), anzahl=Count("pk"))
    else:
        offen = services.bestellungen_fuer(pb).filter(status__in=["BESTELLT", "TEILGELIEFERT"])
        kontext["bestellungen"] = offen.order_by("liefertermin", "-pk")[:5]
        kontext["bestellungen_offen"] = offen.count()
        kontext["bestaetigungen_neu"] = services.bestaetigungen_fuer(pb).filter(status="NEU").count()
    services.protokollieren(PA.ANSICHT, request=request, pb=pb, objekt="Startseite")
    return _render(request, "portal/start.html", kontext)


# ------------------------------------------------------------------ Kundenportal

@portal_login_erforderlich("kunde")
def belege(request):
    pb = request.portal_benutzer
    qs = services.belege_fuer(pb).order_by("-belegdatum", "-pk")
    art = request.GET.get("art", "")
    if art in services.KUNDEN_BELEGARTEN:
        qs = qs.filter(belegart=art)
    suche = request.GET.get("q", "").strip()[:60]
    if suche:
        qs = qs.filter(Q(nummer__icontains=suche) | Q(ihre_referenz__icontains=suche))
    services.protokollieren(PA.ANSICHT, request=request, pb=pb, objekt="Belegliste")
    arten = [(a.value, a.label) for a in services.KUNDEN_BELEGARTEN]
    return _render(request, "portal/belege.html", {"seite": _seite(request, qs), "art": art, "q": suche,
                                                   "arten": arten})


@portal_login_erforderlich("kunde")
def beleg(request, pk):
    pb = request.portal_benutzer
    b = _objekt_oder_404(request, services.belege_fuer(pb).prefetch_related("positionen"), pk, "Beleg")
    services.protokollieren(PA.ANSICHT, request=request, pb=pb, objekt=f"{b.get_belegart_display()} {b.nummer}")
    return _render(request, "portal/beleg.html", {"beleg": b})


@portal_login_erforderlich("kunde")
def beleg_pdf(request, pk):
    pb = request.portal_benutzer
    b = _objekt_oder_404(request, services.belege_fuer(pb), pk, "Beleg-PDF")
    try:
        daten = services.archiv_pdf_lesen(b)
    except (services.PDFFehler, OSError) as exc:
        services.protokollieren(PA.VERWEIGERT, request=request, pb=pb, objekt=f"PDF {b.nummer}",
                                text=f"Archiv-PDF nicht auslieferbar: {exc}")
        return _render(request, "portal/fehler.html", {
            "meldung": "Das archivierte PDF kann derzeit nicht bereitgestellt werden. Bitte wenden Sie sich an uns."},
            status=409)
    services.protokollieren(PA.DOWNLOAD, request=request, pb=pb, objekt=f"{b.get_belegart_display()} {b.nummer}",
                            text=f"{len(daten)} Byte, SHA-256 geprüft")
    antwort = HttpResponse(daten, content_type="application/pdf")
    antwort["Content-Disposition"] = f'attachment; filename="{b.nummer}.pdf"'
    antwort["X-Content-Type-Options"] = "nosniff"
    return antwort


@portal_login_erforderlich("kunde")
def auftraege(request):
    pb = request.portal_benutzer
    qs = services.auftraege_fuer(pb).order_by("-bestelldatum", "-pk")
    status = request.GET.get("status", "")
    if status == "offen":
        qs = qs.filter(status__in=["BESTAETIGT", "TEILGELIEFERT"])
    services.protokollieren(PA.ANSICHT, request=request, pb=pb, objekt="Auftragsliste")
    return _render(request, "portal/auftraege.html", {"seite": _seite(request, qs), "status": status})


@portal_login_erforderlich("kunde")
def auftrag(request, pk):
    pb = request.portal_benutzer
    sichtbare = services.belege_fuer(pb)
    from apps.paketversand.models import Sendung

    lieferungen = (Lieferung.objects.select_related("beleg", "rechnung")
                   .prefetch_related(Prefetch("sendungen", queryset=Sendung.objects.select_related("dienstleister")))
                   .order_by("lieferdatum", "pk"))
    a = _objekt_oder_404(request, services.auftraege_fuer(pb).select_related("ab_beleg").prefetch_related(
        Prefetch("positionen", queryset=_positionen_vk()), Prefetch("lieferungen", queryset=lieferungen)),
        pk, "Auftrag")
    sichtbar_ids = set(sichtbare.filter(pk__in=_beleg_ids(a)).values_list("pk", flat=True))
    services.protokollieren(PA.ANSICHT, request=request, pb=pb, objekt=f"Auftrag {a.nummer}")
    return _render(request, "portal/auftrag.html", {"auftrag": a, "sichtbar_ids": sichtbar_ids})


def _positionen_vk():
    from apps.vertrieb.models import AuftragPosition

    return AuftragPosition.objects.select_related("artikel").order_by("position", "pk")


def _beleg_ids(a):
    ids = {a.ab_beleg_id} if a.ab_beleg_id else set()
    for li in a.lieferungen.all():
        ids.add(li.beleg_id)
        if li.rechnung_id:
            ids.add(li.rechnung_id)
    return ids


@portal_login_erforderlich("op")
def offene_posten(request):
    pb = request.portal_benutzer
    qs = services.offene_posten_fuer(pb).select_related("beleg").order_by("faellig_am", "pk")
    summe = qs.aggregate(summe=Sum("offen"))["summe"] or 0
    services.protokollieren(PA.ANSICHT, request=request, pb=pb, objekt="Offene Posten")
    sichtbar_ids = set(services.belege_fuer(pb).filter(pk__in=[o.beleg_id for o in qs if o.beleg_id])
                       .values_list("pk", flat=True))
    return _render(request, "portal/offene_posten.html", {"posten": qs, "summe": summe, "sichtbar_ids": sichtbar_ids})


# ------------------------------------------------------------------ Lieferantenportal

@portal_login_erforderlich("lieferant")
def bestellungen(request):
    pb = request.portal_benutzer
    qs = services.bestellungen_fuer(pb).annotate(
        lb_anzahl=Count("portal_bestaetigungen")).order_by("-datum", "-pk")
    status = request.GET.get("status", "")
    if status == "offen":
        qs = qs.filter(status__in=["BESTELLT", "TEILGELIEFERT"])
    services.protokollieren(PA.ANSICHT, request=request, pb=pb, objekt="Bestellliste")
    return _render(request, "portal/bestellungen.html", {"seite": _seite(request, qs), "status": status})


@portal_login_erforderlich("lieferant")
def bestellung(request, pk):
    pb = request.portal_benutzer
    from apps.einkauf.models import BestellPosition

    b = _objekt_oder_404(request, services.bestellungen_fuer(pb).prefetch_related(
        Prefetch("positionen", queryset=BestellPosition.objects.select_related("artikel").order_by("position", "pk"))),
        pk, "Bestellung")
    positionen = list(b.positionen.all())
    offene = [p for p in positionen if p.offen_menge > 0]
    moeglich = services.bestaetigung_moeglich(b)
    form = BestaetigungForm(request.POST or None, positionen=offene if moeglich else (),
                            initial={"art": "BESTAETIGT"})
    fehler = ""
    if request.method == "POST":
        if not moeglich:
            fehler = "Für diese Bestellung ist keine Bestätigung mehr möglich."
        elif form.is_valid():
            try:
                lb = services.bestaetigung_erfassen(
                    pb, b, form.cleaned_data["art"], liefertermin=form.cleaned_data["liefertermin"],
                    auftragsnummer=form.cleaned_data["auftragsnummer"], bemerkung=form.cleaned_data["bemerkung"],
                    positionstermine=form.positionstermine(), request=request)
            except PortalFehler as exc:
                fehler = str(exc)
            else:
                return redirect(reverse("portal:bestellung", args=[b.pk]) + f"?erfasst={lb.nummer}")
        else:
            fehler = "Bitte prüfen Sie Ihre Eingaben."
    else:
        services.protokollieren(PA.ANSICHT, request=request, pb=pb, objekt=f"Bestellung {b.nummer}")
    return _render(request, "portal/bestellung.html", {
        "bestellung": b, "positionen": positionen, "form": form, "moeglich": moeglich, "fehler": fehler,
        "erfasst": request.GET.get("erfasst", "")[:30],
        "bestaetigungen": services.bestaetigungen_fuer(pb).filter(bestellung=b).order_by("-erstellt_am", "-pk")},
        status=400 if fehler else 200)


@portal_login_erforderlich("lieferant")
def bestaetigungen(request):
    pb = request.portal_benutzer
    qs = services.bestaetigungen_fuer(pb).select_related("bestellung", "portal_benutzer").order_by("-erstellt_am",
                                                                                                    "-pk")
    services.protokollieren(PA.ANSICHT, request=request, pb=pb, objekt="Bestätigungen")
    return _render(request, "portal/bestaetigungen.html", {"seite": _seite(request, qs)})

