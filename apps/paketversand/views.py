"""Oberfläche Paketversand: Sendungsliste, Erfassung aus dem Lieferschein, Detail (Etikett, Druck, Verfolgung,
Storno), Versanddienstleister mit verschlüsselten Zugangsdaten und Versandprotokoll."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.vertrieb.models import Lieferung

from . import services
from .forms import DienstleisterForm, SendungForm
from .models import PaketversandFehler, Sendung, Versanddienstleister, Versandprotokoll

M = services.M
MAX_ZEILEN = 20


def _rechte(user):
    return {"darf_anlegen": hat_recht(user, M, "anlegen"), "darf_aendern": hat_recht(user, M, "aendern"),
            "darf_stornieren": hat_recht(user, M, "loeschen")}


def _datum_filtern(request, qs, f, feld):
    for name, lookup in (("von", f"{feld}__date__gte"), ("bis", f"{feld}__date__lte")):
        if f[name]:
            try:
                qs = qs.filter(**{lookup: f[name]})
            except ValidationError:
                messages.warning(request, f"Ungültiges Datum „{f[name]}“ wird ignoriert.")
    return qs


# ---------------------------------------------------------------- Liste

@recht_erforderlich(M)
def index(request):
    qs = Sendung.objects.select_related("dienstleister", "lieferung__beleg").annotate(anzahl=Count("packstuecke"))
    f = {k: request.GET.get(k, "").strip() for k in ("status", "dienstleister", "q", "von", "bis")}
    if f["status"] == "aktiv" or not request.GET:
        qs = qs.filter(status__in=Sendung.AKTIVE_STATI)
        f["status"] = "aktiv"
    elif f["status"] in Sendung.Status.values:
        qs = qs.filter(status=f["status"])
    if f["dienstleister"].isdigit():
        qs = qs.filter(dienstleister_id=int(f["dienstleister"]))
    qs = _datum_filtern(request, qs, f, "erstellt_am")
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(sendungsnummer__icontains=f["q"])
                       | Q(referenz__icontains=f["q"]) | Q(empfaenger_name__icontains=f["q"])
                       | Q(lieferung__beleg__nummer__icontains=f["q"]))
    return render(request, "paketversand/index.html", {
        "aktiv": "liste", "f": f, "stati": Sendung.Status.choices,
        "dienstleister": Versanddienstleister.objects.order_by("reihenfolge", "code").only("pk", "name"),
        "page_obj": Paginator(qs.order_by("-erstellt_am", "-pk"), 50).get_page(request.GET.get("page")),
        **_rechte(request.user)})


# ---------------------------------------------------------------- Erfassung

def _zeilen(anzahl, vorlage=None, post=None):
    zeilen = []
    for i in range(anzahl):
        v = (vorlage or [])[i] if vorlage and i < len(vorlage) else {}
        if post is not None:
            werte = {k: post.get(f"{k}_{i}", "") for k in ("gewicht_kg", "laenge_cm", "breite_cm", "hoehe_cm",
                                                            "inhalt")}
        else:
            werte = {"gewicht_kg": str(v.get("gewicht_kg", "")).replace(".", ","), "laenge_cm": "",
                     "breite_cm": "", "hoehe_cm": "", "inhalt": ""}
        zeilen.append({"i": i, **werte})
    return zeilen


def _pakete_lesen(zeilen):
    return [{"gewicht_kg": z["gewicht_kg"].replace(",", ".").strip(), "laenge_cm": z["laenge_cm"].strip(),
             "breite_cm": z["breite_cm"].strip(), "hoehe_cm": z["hoehe_cm"].strip(), "inhalt": z["inhalt"].strip()}
            for z in zeilen if (z["gewicht_kg"] or "").strip()]


def _anzahl(wert, standard):
    try:
        return max(1, min(int(wert), MAX_ZEILEN))
    except (TypeError, ValueError):
        return max(1, min(standard, MAX_ZEILEN))


@recht_erforderlich(M, "anlegen")
def neu(request):
    """Sendung zu einem Lieferschein (?lieferung=ID oder Suche nach Lieferscheinnummer)."""
    quelle = request.GET if request.method == "GET" else request.POST
    lieferung = None
    suche = (request.GET.get("lieferschein") or "").strip()
    if suche:
        lieferung = Lieferung.objects.select_related("beleg", "auftrag__partner").filter(
            beleg__nummer__iexact=suche).first()
        if lieferung is None:
            messages.warning(request, f"Lieferschein „{suche}“ nicht gefunden.")
    elif str(quelle.get("lieferung", "")).isdigit():
        lieferung = get_object_or_404(Lieferung.objects.select_related("beleg", "auftrag__partner"),
                                      pk=quelle["lieferung"])
    if lieferung is None:
        return render(request, "paketversand/neu.html", {"aktiv": "liste", "suche": suche,
                                                         "offen": _offene_lieferungen()})
    dienstleister = services.dienstleister_aktiv().first()
    if str(quelle.get("dienstleister", "")).isdigit():
        dienstleister = Versanddienstleister.objects.filter(pk=quelle["dienstleister"], aktiv=True).first() \
            or dienstleister
    v = services.vorschlag(lieferung, dienstleister)
    hinweis = ""
    try:
        services.versandfaehig_pruefen(lieferung)
    except PaketversandFehler as exc:
        hinweis = str(exc)
    gg_status, gg_hinweis = services.gefahrgut_hinweis(lieferung, dienstleister)
    if request.method == "POST":
        form = SendungForm(request.POST)
        zeilen = _zeilen(_anzahl(request.POST.get("zeilen"), 1), post=request.POST)
        if "zeilen_neu" in request.POST:  # nur Zeilenzahl ändern, nichts anlegen
            zeilen = _zeilen(_anzahl(request.POST.get("anzahl"), len(zeilen)), post=request.POST)
        elif form.is_valid():
            d = form.cleaned_data
            try:
                s = services.sendung_anlegen(lieferung, d["dienstleister"], _pakete_lesen(zeilen), request.user,
                                             produkt=d["produkt"], empfaenger=form.empfaenger(),
                                             etikett_format=d["etikett_format"] or None)
            except PaketversandFehler as exc:
                messages.error(request, str(exc))
            else:
                messages.success(request, f"Sendung {s.nummer} angelegt – Sendungsnummer {s.sendungsnummer}.")
                return redirect("paketversand:detail", s.pk)
    else:
        form = SendungForm(initial={**v["empfaenger"], "dienstleister": dienstleister})
        zeilen = _zeilen(len(v["pakete"]), v["pakete"])
    return render(request, "paketversand/neu.html", {
        "aktiv": "liste", "lieferung": lieferung, "form": form, "zeilen": zeilen, "hinweis": hinweis,
        "max_zeilen": MAX_ZEILEN, "dienstleister": dienstleister, "gg_status": gg_status, "gg_hinweis": gg_hinweis})


def _offene_lieferungen():
    """Versandfähige Lieferscheine ohne aktive Sendung (für die Auswahl)."""
    return (Lieferung.objects.filter(status__in=services.VERSANDFAEHIG)
            .exclude(sendungen__status__in=Sendung.AKTIVE_STATI)
            .select_related("beleg", "auftrag__partner").order_by("-lieferdatum", "-pk")[:20])


# ---------------------------------------------------------------- Detail und Aktionen

@recht_erforderlich(M)
def detail(request, pk):
    s = get_object_or_404(Sendung.objects.select_related("dienstleister", "lieferung__beleg",
                                                         "lieferung__auftrag__partner", "erstellt_von"), pk=pk)
    return render(request, "paketversand/detail.html", {
        "aktiv": "liste", "s": s, "packstuecke": s.packstuecke.all(), "ereignisse": s.ereignisse.all(),
        "protokoll": s.protokoll.select_related("benutzer").order_by("-zeitpunkt", "-pk"),
        "darf_druck": hat_recht(request.user, "druck", "anlegen"),
        "darf_vertrieb": hat_recht(request.user, "vertrieb"), **_rechte(request.user)})


@recht_erforderlich(M)
def etikett(request, pk):
    s = get_object_or_404(Sendung.objects.select_related("dienstleister"), pk=pk)
    try:
        daten, name, typ = services.etikett_abrufen(s, request.user)
    except PaketversandFehler as exc:
        messages.error(request, str(exc))
        return redirect("paketversand:detail", s.pk)
    antwort = HttpResponse(daten, content_type=typ)
    art = "inline" if typ == "application/pdf" else "attachment"
    antwort["Content-Disposition"] = f'{art}; filename="{name}"'
    return antwort


def _ausfuehren(request, s, fn, text):
    try:
        fn()
        messages.success(request, text)
    except PaketversandFehler as exc:
        messages.error(request, str(exc))
    return redirect("paketversand:detail", s.pk)


@require_POST
@recht_erforderlich(M, "anlegen")
def drucken(request, pk):
    s = get_object_or_404(Sendung.objects.select_related("dienstleister"), pk=pk)
    return _ausfuehren(request, s, lambda: services.etikett_drucken(s, request.user),
                       f"Versandetikett {s.nummer} an den Etikettendrucker gesendet.")


@require_POST
@recht_erforderlich(M, "anlegen")
def gedruckt(request, pk):
    """Manueller Vermerk (z. B. nach Download und Druck am Arbeitsplatz)."""
    s = get_object_or_404(Sendung, pk=pk)
    if s.status == Sendung.Status.STORNIERT:
        messages.error(request, f"Sendung {s.nummer} ist storniert.")
        return redirect("paketversand:detail", s.pk)
    return _ausfuehren(request, s, lambda: services.gedruckt_vermerken(s, request.user, "manuell als gedruckt "
                                                                                          "vermerkt"),
                       f"{s.nummer} als gedruckt vermerkt.")


@require_POST
@recht_erforderlich(M, "anlegen")
def verfolgen(request, pk):
    s = get_object_or_404(Sendung.objects.select_related("dienstleister"), pk=pk)
    ergebnis = {}

    def _fn():
        ergebnis["s"], ergebnis["neue"] = services.verfolgen(s, request.user)

    antwort = _ausfuehren(request, s, _fn, "Sendungsverfolgung abgefragt.")
    if "neue" in ergebnis:
        messages.info(request, f"{len(ergebnis['neue'])} neue(s) Ereignis(se), Status "
                               f"„{ergebnis['s'].get_status_display()}“.")
    return antwort


@require_POST
@recht_erforderlich(M, "loeschen")
def stornieren(request, pk):
    s = get_object_or_404(Sendung.objects.select_related("dienstleister"), pk=pk)
    return _ausfuehren(request, s, lambda: services.stornieren(s, request.user, request.POST.get("grund", "")),
                       f"Sendung {s.nummer} storniert.")


# ---------------------------------------------------------------- Dienstleister und Protokoll

@recht_erforderlich(M)
def dienstleister(request):
    liste = list(Versanddienstleister.objects.select_related("etikettenvorlage").annotate(
        anzahl=Count("sendungen", filter=Q(sendungen__status__in=Sendung.AKTIVE_STATI))))
    for dl in liste:
        dl.quellen = {f: dl.zugang_quelle(f) for f in ("benutzername", "passwort", "api_schluessel",
                                                       "api_geheimnis")}
    return render(request, "paketversand/dienstleister.html", {"aktiv": "dienstleister", "liste": liste,
                                                               **_rechte(request.user)})


@recht_erforderlich(M, "aendern")
def dienstleister_bearbeiten(request, pk):
    dl = get_object_or_404(Versanddienstleister, pk=pk)
    form = DienstleisterForm(request.POST or None, instance=dl)
    if request.method == "POST" and form.is_valid():
        services.dienstleister_speichern(form.instance, request.user, form.geaenderte_felder())
        messages.success(request, f"Versanddienstleister „{dl.name}“ gespeichert.")
        return redirect("paketversand:dienstleister")
    return render(request, "paketversand/dienstleister_form.html", {"aktiv": "dienstleister", "form": form,
                                                                    "dl": dl, "env_beispiel": dl.env_name("passwort")})


@recht_erforderlich(M)
def protokoll(request):
    qs = Versandprotokoll.objects.select_related("sendung", "lieferung__beleg", "dienstleister", "benutzer")
    f = {k: request.GET.get(k, "").strip() for k in ("aktion", "q", "von", "bis")}
    if f["aktion"] in Versandprotokoll.Aktion.values:
        qs = qs.filter(aktion=f["aktion"])
    qs = _datum_filtern(request, qs, f, "zeitpunkt")
    if f["q"]:
        qs = qs.filter(Q(sendung__nummer__icontains=f["q"]) | Q(sendungsnummer__icontains=f["q"])
                       | Q(text__icontains=f["q"]) | Q(lieferung__beleg__nummer__icontains=f["q"]))
    return render(request, "paketversand/protokoll.html", {
        "aktiv": "protokoll", "f": f, "aktionen": Versandprotokoll.Aktion.choices,
        "page_obj": Paginator(qs.order_by("-zeitpunkt", "-pk"), 50).get_page(request.GET.get("page"))})
