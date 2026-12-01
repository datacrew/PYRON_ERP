"""Oberfläche „Shops & Marktplätze": Kanäle, Artikel-Zuordnungen, Bestellungen, Sync-Protokolle, Klärfälle,
Versandmeldungen sowie der Webhook-Empfang für Shopify."""
import json
import logging

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, OuterRef, ProtectedError, Q, Subquery
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import abgleich, bestellimport, sync
from .adapter import adapter_fuer
from .adapter.base import KanalFehler
from .forms import KanalArtikelForm, KanalForm, TrackingForm, ZuordnenForm
from .models import Klaerfall, KanalArtikel, KanalBestellung, SyncLauf, Verkaufskanal, Versandmeldung

log = logging.getLogger(__name__)
M = "shopapi"


def _ganzzahl(wert):
    try:
        return int(wert)
    except (TypeError, ValueError):
        return None


def _kanal_filter(request, qs, feld="kanal"):
    kanal = Verkaufskanal.objects.filter(pk=_ganzzahl(request.GET.get("kanal"))).first()
    if kanal:
        qs = qs.filter(**{feld: kanal})
    return qs, kanal


def _kanaele():
    return Verkaufskanal.objects.only("pk", "name").order_by("name")


def _zurueck(request, standard):
    ziel = request.POST.get("weiter", "")
    return redirect(ziel if ziel.startswith("/") and not ziel.startswith("//") else standard)


# ------------------------------------------------------------------ Kanäle

@recht_erforderlich(M)
def index(request):
    letzter = SyncLauf.objects.filter(kanal=OuterRef("pk")).exclude(art=SyncLauf.Art.TEST).order_by("-gestartet_am",
                                                                                                    "-pk")
    kanaele = (Verkaufskanal.objects.annotate(
        n_klaerfaelle=Count("klaerfaelle", filter=Q(klaerfaelle__status=Klaerfall.Status.OFFEN), distinct=True),
        n_zuordnungen=Count("artikel", distinct=True),
        letzter_status=Subquery(letzter.values("status")[:1]),
        letzter_lauf=Subquery(letzter.values("gestartet_am")[:1])).order_by("name"))
    return render(request, "shopapi/index.html", {
        "kanaele": kanaele, "aktiv": "kanaele",
        "n_klaerfaelle": Klaerfall.objects.filter(status=Klaerfall.Status.OFFEN).count(),
        "n_versand_wartet": Versandmeldung.objects.filter(status=Versandmeldung.Status.WARTET).count(),
        "status_fehler": SyncLauf.Status.FEHLER, "status_ok": SyncLauf.Status.OK,
    })


def _kanal_speichern(request, kanal):
    form = KanalForm(request.POST or None, instance=kanal)
    if request.method == "POST" and form.is_valid():
        try:
            kanal = form.save()
        except IntegrityError:
            form.add_error("name", "Ein Kanal mit dieser Bezeichnung existiert bereits.")
        else:
            messages.success(request, f"Verkaufskanal „{kanal.name}“ wurde gespeichert. Prüfen Sie die Zugangsdaten "
                                      f"mit „Verbindung testen“.")
            return redirect("shopapi:kanal_detail", kanal.pk)
    return render(request, "shopapi/kanal_formular.html", {
        "form": form, "kanal": kanal, "aktiv": "kanaele",
        "darf_loeschen": bool(kanal.pk) and hat_recht(request.user, M, "loeschen")})


@recht_erforderlich(M, "anlegen")
def kanal_neu(request):
    return _kanal_speichern(request, Verkaufskanal())


@recht_erforderlich(M, "aendern")
def kanal_bearbeiten(request, pk):
    return _kanal_speichern(request, get_object_or_404(Verkaufskanal, pk=pk))


@require_POST
@recht_erforderlich(M, "loeschen")
def kanal_loeschen(request, pk):
    kanal = get_object_or_404(Verkaufskanal, pk=pk)
    try:
        with transaction.atomic():
            kanal.delete()
    except ProtectedError:
        messages.error(request, f"„{kanal.name}“ hat bereits übernommene Bestellungen und kann daher nicht gelöscht "
                                f"werden. Deaktivieren Sie den Kanal stattdessen.")
        return redirect("shopapi:kanal_detail", kanal.pk)
    messages.success(request, f"Verkaufskanal „{kanal.name}“ wurde gelöscht.")
    return redirect("shopapi:index")


@recht_erforderlich(M)
def kanal_detail(request, pk):
    kanal = get_object_or_404(Verkaufskanal.objects.select_related(
        "standard_kunde", "zahlungsbedingung", "lagerort", "versandartikel"), pk=pk)
    return render(request, "shopapi/kanal_detail.html", {
        "kanal": kanal, "aktiv": "kanaele",
        "laeufe": kanal.laeufe.select_related("ausgeloest_von")[:10],
        "n_klaerfaelle": kanal.klaerfaelle.filter(status=Klaerfall.Status.OFFEN).count(),
        "n_zuordnungen": kanal.artikel.count(),
        "n_klaerung": kanal.bestellungen.filter(status=KanalBestellung.Status.KLAERUNG).count(),
        "n_versand": Versandmeldung.objects.filter(kanal_bestellung__kanal=kanal).exclude(
            status=Versandmeldung.Status.GEMELDET).count(),
        "token_gesetzt": bool(kanal.token()), "secret_gesetzt": bool(kanal.secret()),
        "webhook_gesetzt": bool(kanal.webhook_secret()),
    })


@require_POST
@recht_erforderlich(M, "aendern")
def kanal_testen(request, pk):
    kanal = get_object_or_404(Verkaufskanal, pk=pk)
    ok, text = sync.verbindung_testen(kanal, request.user)
    (messages.success if ok else messages.error)(request, f"Verbindungstest {kanal.name}: {text}")
    return redirect("shopapi:kanal_detail", kanal.pk)


SYNC_ARTEN = {
    "bestellungen": (SyncLauf.Art.BESTELLUNGEN, False),
    "bestand": (SyncLauf.Art.BESTAND, False),
    "bestand_voll": (SyncLauf.Art.BESTAND, True),
    "versand": (SyncLauf.Art.VERSAND, False),
}


@require_POST
@recht_erforderlich(M, "aendern")
def kanal_synchronisieren(request, pk):
    kanal = get_object_or_404(Verkaufskanal, pk=pk)
    if request.POST.get("art") not in SYNC_ARTEN:
        return HttpResponseBadRequest("Unbekannte Synchronisation.")
    if not kanal.aktiv:
        messages.error(request, f"Der Kanal „{kanal.name}“ ist inaktiv – bitte zuerst aktivieren.")
        return redirect("shopapi:kanal_detail", kanal.pk)
    art, voll = SYNC_ARTEN[request.POST["art"]]
    job, neu = sync.einreihen(kanal, art, request.user, voll=voll, prioritaet=40)
    if neu:
        messages.success(request, f"{job.titel} wurde als Hintergrundauftrag #{job.pk} eingereiht. Das Ergebnis "
                                  f"erscheint im Sync-Protokoll.")
    else:
        messages.info(request, f"Für „{kanal.name}“ ist bereits ein solcher Auftrag (#{job.pk}) eingereiht.")
    return redirect("shopapi:kanal_detail", kanal.pk)


# ------------------------------------------------------------------ Artikel-Zuordnungen

@recht_erforderlich(M)
def zuordnungen(request):
    qs = KanalArtikel.objects.select_related("kanal", "artikel").order_by("kanal__name", "sku")
    qs, kanal = _kanal_filter(request, qs)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(sku__icontains=q) | Q(listing_id__icontains=q) | Q(artikel__artikelnummer__icontains=q)
                       | Q(artikel__bezeichnung__icontains=q))
    if request.GET.get("fehler") == "1":
        qs = qs.exclude(bestand_fehler="")
    return render(request, "shopapi/zuordnungen.html", {
        "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")), "kanal": kanal, "kanaele": _kanaele(),
        "q": q, "aktiv": "zuordnungen"})


def _zuordnung_speichern(request, eintrag):
    initial = {"kanal": _ganzzahl(request.GET.get("kanal"))} if not eintrag.pk else {}
    form = KanalArtikelForm(request.POST or None, instance=eintrag, initial=initial)
    if request.method == "POST" and form.is_valid():
        e = form.save()
        messages.success(request, f"Zuordnung SKU „{e.sku}“ → {e.artikel.artikelnummer} gespeichert.")
        return redirect(f"{_url('shopapi:zuordnungen')}?kanal={e.kanal_id}")
    return render(request, "shopapi/zuordnung_formular.html", {
        "form": form, "eintrag": eintrag, "aktiv": "zuordnungen",
        "darf_loeschen": bool(eintrag.pk) and hat_recht(request.user, M, "loeschen")})


def _url(name, *args):
    from django.urls import reverse

    return reverse(name, args=args)


@recht_erforderlich(M, "anlegen")
def zuordnung_neu(request):
    return _zuordnung_speichern(request, KanalArtikel())


@recht_erforderlich(M, "aendern")
def zuordnung_bearbeiten(request, pk):
    return _zuordnung_speichern(request, get_object_or_404(KanalArtikel.objects.select_related("kanal"), pk=pk))


@require_POST
@recht_erforderlich(M, "loeschen")
def zuordnung_loeschen(request, pk):
    eintrag = get_object_or_404(KanalArtikel, pk=pk)
    kanal_id, sku = eintrag.kanal_id, eintrag.sku
    eintrag.delete()
    messages.success(request, f"Zuordnung der SKU „{sku}“ gelöscht. Bestehende Aufträge bleiben unverändert.")
    return redirect(f"{_url('shopapi:zuordnungen')}?kanal={kanal_id}")


# ------------------------------------------------------------------ Bestellungen

@recht_erforderlich(M)
def bestellungen(request):
    qs = KanalBestellung.objects.select_related("kanal", "auftrag").order_by("-importiert_am", "-pk")
    qs, kanal = _kanal_filter(request, qs)
    status = request.GET.get("status", "")
    if status in KanalBestellung.Status.values:
        qs = qs.filter(status=status)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(externe_nummer__icontains=q) | Q(externe_id__icontains=q) | Q(kunde_name__icontains=q)
                       | Q(auftrag__nummer__icontains=q))
    return render(request, "shopapi/bestellungen.html", {
        "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")), "kanal": kanal, "kanaele": _kanaele(),
        "status": status, "stati": KanalBestellung.Status.choices, "q": q, "aktiv": "bestellungen"})


@recht_erforderlich(M)
def bestellung_detail(request, pk):
    kb = get_object_or_404(KanalBestellung.objects.select_related("kanal", "auftrag", "auftrag__partner"), pk=pk)
    return render(request, "shopapi/bestellung_detail.html", {
        "kb": kb, "aktiv": "bestellungen", "positionen": kb.daten.get("positionen") or [],
        "klaerfaelle": kb.klaerfaelle.all(), "versandmeldungen": kb.versandmeldungen.select_related("lieferung__beleg"),
        "daten_json": json.dumps(kb.daten, ensure_ascii=False, indent=2)})


@require_POST
@recht_erforderlich(M, "aendern")
def bestellung_wiederholen(request, pk):
    kb = get_object_or_404(KanalBestellung.objects.select_related("kanal"), pk=pk)
    if kb.status != KanalBestellung.Status.KLAERUNG or kb.auftrag_id:
        messages.info(request, "Die Bestellung wartet nicht auf Klärung.")
        return redirect("shopapi:bestellung_detail", kb.pk)
    try:
        ergebnisse = bestellimport.klaerungen_wiederholen(kb.kanal, nur=[kb.pk])
    except Exception as exc:  # noqa: BLE001 – Meldung an den Benutzer
        log.exception("Erneute Verarbeitung von Kanal-Bestellung %s fehlgeschlagen", kb.pk)
        messages.error(request, f"Erneute Verarbeitung fehlgeschlagen: {exc}")
        return redirect("shopapi:bestellung_detail", kb.pk)
    for neu_kb, ergebnis, _ in ergebnisse:
        if ergebnis == bestellimport.NEU:
            messages.success(request, f"Bestellung {neu_kb.externe_nummer} wurde als Auftrag "
                                      f"{neu_kb.auftrag.nummer} übernommen.")
        else:
            messages.warning(request, f"Bestellung {neu_kb.externe_nummer} ist weiterhin in Klärung: "
                                      f"{neu_kb.meldung}")
    return redirect("shopapi:bestellung_detail", kb.pk)


# ------------------------------------------------------------------ Sync-Protokoll

@recht_erforderlich(M)
def laeufe(request):
    qs = SyncLauf.objects.select_related("kanal", "ausgeloest_von").defer("meldungen").order_by("-gestartet_am", "-pk")
    qs, kanal = _kanal_filter(request, qs)
    art, status = request.GET.get("art", ""), request.GET.get("status", "")
    if art in SyncLauf.Art.values:
        qs = qs.filter(art=art)
    if status in SyncLauf.Status.values:
        qs = qs.filter(status=status)
    return render(request, "shopapi/laeufe.html", {
        "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")), "kanal": kanal, "kanaele": _kanaele(),
        "art": art, "status": status, "arten": SyncLauf.Art.choices, "stati": SyncLauf.Status.choices,
        "aktiv": "laeufe"})


@recht_erforderlich(M)
def lauf_detail(request, pk):
    lauf = get_object_or_404(SyncLauf.objects.select_related("kanal", "ausgeloest_von", "job"), pk=pk)
    return render(request, "shopapi/lauf_detail.html", {"lauf": lauf, "aktiv": "laeufe"})


# ------------------------------------------------------------------ Klärfälle

@recht_erforderlich(M)
def klaerfaelle(request):
    qs = Klaerfall.objects.select_related("kanal", "kanal_bestellung", "erledigt_von").order_by("-erstellt_am", "-pk")
    qs, kanal = _kanal_filter(request, qs)
    status = request.GET.get("status", Klaerfall.Status.OFFEN)
    if status in Klaerfall.Status.values:
        qs = qs.filter(status=status)
    art = request.GET.get("art", "")
    if art in Klaerfall.Art.values:
        qs = qs.filter(art=art)
    return render(request, "shopapi/klaerfaelle.html", {
        "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")), "kanal": kanal, "kanaele": _kanaele(),
        "status": status, "stati": Klaerfall.Status.choices, "art": art, "arten": Klaerfall.Art.choices,
        "art_sku": Klaerfall.Art.SKU, "offen": Klaerfall.Status.OFFEN, "aktiv": "klaerfaelle"})


@require_POST
@recht_erforderlich(M, "aendern")
def klaerfall_erledigen(request, pk):
    kf = get_object_or_404(Klaerfall, pk=pk)
    bestellimport.klaerfaelle_erledigen(Klaerfall.objects.filter(pk=kf.pk), request.user)
    messages.success(request, f"Klärfall „{kf}“ als erledigt markiert.")
    return _zurueck(request, "shopapi:klaerfaelle")


@recht_erforderlich(M, "aendern")
def klaerfall_zuordnen(request, pk):
    """Unbekannte SKU direkt einem Artikel zuordnen und wartende Bestellungen erneut verarbeiten."""
    kf = get_object_or_404(Klaerfall.objects.select_related("kanal"), pk=pk, art=Klaerfall.Art.SKU)
    if not hat_recht(request.user, M, "anlegen"):
        raise PermissionDenied("Kein Recht „anlegen“ im Modul „shopapi“.")
    if not kf.sku:
        messages.error(request, "Der Klärfall enthält keine SKU – bitte die Bestellung im Kanal prüfen.")
        return redirect("shopapi:klaerfaelle")
    form = ZuordnenForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            KanalArtikel.objects.update_or_create(kanal=kf.kanal, sku=kf.sku, defaults={
                "artikel": form.cleaned_data["artikel"], "aktiv": True})
            bestellimport.klaerfaelle_erledigen(
                Klaerfall.objects.filter(kanal=kf.kanal, art=Klaerfall.Art.SKU, sku=kf.sku), request.user)
        ergebnisse = bestellimport.klaerungen_wiederholen(kf.kanal)
        neu = sum(1 for _, e, _ in ergebnisse if e == bestellimport.NEU)
        messages.success(request, f"SKU „{kf.sku}“ → {form.cleaned_data['artikel'].artikelnummer} zugeordnet. "
                                  f"{neu} wartende Bestellung(en) übernommen.")
        return redirect("shopapi:klaerfaelle")
    return render(request, "shopapi/klaerfall_zuordnen.html", {"kf": kf, "form": form, "aktiv": "klaerfaelle"})


# ------------------------------------------------------------------ Versandmeldungen

@recht_erforderlich(M)
def versandmeldungen(request):
    qs = (Versandmeldung.objects.select_related("kanal_bestellung", "kanal_bestellung__kanal", "lieferung__beleg")
          .order_by("-erstellt_am", "-pk"))
    qs, kanal = _kanal_filter(request, qs, "kanal_bestellung__kanal")
    status = request.GET.get("status", "offen")
    if status == "offen":
        qs = qs.exclude(status=Versandmeldung.Status.GEMELDET)
    elif status in Versandmeldung.Status.values:
        qs = qs.filter(status=status)
    return render(request, "shopapi/versandmeldungen.html", {
        "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")), "kanal": kanal, "kanaele": _kanaele(),
        "status": status, "stati": Versandmeldung.Status.choices, "gemeldet": Versandmeldung.Status.GEMELDET,
        "aktiv": "versand"})


@require_POST
@recht_erforderlich(M, "aendern")
def versand_tracking(request, pk):
    vm = get_object_or_404(Versandmeldung.objects.select_related("kanal_bestellung__kanal", "lieferung__beleg"), pk=pk)
    form = TrackingForm(request.POST)
    if form.is_valid():
        try:
            abgleich.tracking_erfassen(vm, form.cleaned_data["trackingnummer"],
                                       form.cleaned_data["versanddienstleister"], request.user)
        except ValueError as exc:
            messages.error(request, f"Lieferschein {vm.lieferung.nummer}: {exc}")
        else:
            messages.success(request, f"Lieferschein {vm.lieferung.nummer}: Versandmeldung an "
                                      f"„{vm.kanal_bestellung.kanal.name}“ wurde eingereiht.")
    return _zurueck(request, "shopapi:versandmeldungen")


# ------------------------------------------------------------------ Webhook (Shopify)

WEBHOOK_THEMEN = {"orders/create", "orders/updated", "orders/paid", "orders/cancelled"}


@csrf_exempt
@require_POST
def webhook_shopify(request, pk):
    """Shopify-Webhook (orders/*). Ohne gültige HMAC-Signatur → 401; die Bestellung wird sofort übernommen."""
    kanal = Verkaufskanal.objects.filter(pk=pk, typ=Verkaufskanal.Typ.SHOPIFY, aktiv=True).first()
    if kanal is None:
        return HttpResponse("Unbekannter Kanal.", status=404, content_type="text/plain; charset=utf-8")
    adapter = adapter_fuer(kanal)
    if not adapter.webhook_pruefen(request.body, request.headers):
        log.warning("Shopify-Webhook für Kanal %s mit ungültiger Signatur abgewiesen", kanal.pk)
        return HttpResponse("Signatur ungültig.", status=401, content_type="text/plain; charset=utf-8")
    thema = request.headers.get("X-Shopify-Topic", "")
    if thema not in WEBHOOK_THEMEN:
        return HttpResponse("Ignoriert.", content_type="text/plain; charset=utf-8")
    try:
        bestellung = adapter.normieren(json.loads(request.body.decode("utf-8")))
    except (ValueError, KeyError, TypeError, KanalFehler) as exc:
        log.warning("Shopify-Webhook Kanal %s: Daten nicht lesbar (%s)", kanal.pk, exc)
        return HttpResponse("Daten nicht lesbar.", status=400, content_type="text/plain; charset=utf-8")
    try:
        sync.webhook_verarbeiten(kanal, bestellung)
    except Exception:  # noqa: BLE001 – Shopify wiederholt bei 5xx; der Abruf holt die Bestellung ohnehin nach
        log.exception("Shopify-Webhook Kanal %s: Verarbeitung fehlgeschlagen", kanal.pk)
        return HttpResponse("Verarbeitung fehlgeschlagen.", status=500, content_type="text/plain; charset=utf-8")
    return HttpResponse("OK", content_type="text/plain; charset=utf-8")
