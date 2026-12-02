"""Oberfläche Anlagen & Investitionen: Anlagenliste/-detail, AfA-Lauf, Anlagenspiegel, Investitionsplan."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.fibu.models import Eingangsrechnung

from . import afa, auswertung, services
from .forms import AbgangForm, AfaLaufForm, AnlageForm, GrundForm, InvestitionForm
from .models import NULL, AfaLauf, Anlage, Anlagenklasse, AnlagenFehler, Investition

M = "anlagen"


def _fehlertext(exc):
    if isinstance(exc, ValidationError):
        return " ".join(f"{v}" for werte in exc.message_dict.values() for v in werte) \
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
            "darf_freigeben": hat_recht(user, M, "freigeben"), "darf_stornieren": hat_recht(user, M, "loeschen")}


def _int(wert, standard=None):
    try:
        return int(wert)
    except (TypeError, ValueError):
        return standard


# ---------------------------------------------------------------- Anlagen

@recht_erforderlich(M)
def index(request):
    qs = Anlage.objects.select_related("klasse")
    f = {k: request.GET.get(k, "").strip() for k in ("status", "klasse", "kostenstelle", "q")}
    if not f["status"]:
        f["status"] = Anlage.Status.AKTIV
    if f["status"] in Anlage.Status.values:
        qs = qs.filter(status=f["status"])
    if f["klasse"].isdigit():
        qs = qs.filter(klasse_id=int(f["klasse"]))
    if f["kostenstelle"]:
        qs = qs.filter(kostenstelle=f["kostenstelle"])
    if f["q"]:
        qs = qs.filter(Q(inventarnummer__icontains=f["q"]) | Q(bezeichnung__icontains=f["q"])
                       | Q(seriennummer__icontains=f["q"]) | Q(standort__icontains=f["q"]))
    summen = qs.aggregate(ak=Sum("anschaffungskosten"), kum=Sum("afa_kumuliert"))
    ak, kum = summen["ak"] or NULL, summen["kum"] or NULL
    faellig = services.faelliger_monat()
    return render(request, "anlagen/index.html", {
        "aktiv": "anlagen", "f": f, "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")),
        "summe_ak": ak, "summe_bw": ak - kum if f["status"] == Anlage.Status.AKTIV else None,
        "klassen": Anlagenklasse.objects.all(), "stati": Anlage.Status.choices, "faellig": faellig,
        "kostenstellen": Anlage.objects.exclude(kostenstelle="").order_by("kostenstelle")
        .values_list("kostenstelle", flat=True).distinct(), **_rechte(request.user)})


@recht_erforderlich(M, "anlegen")
def anlage_neu(request):
    """Anlage aktivieren – optional aus Eingangsrechnung (?eingangsrechnung=) oder Investition (?investition=)."""
    quelle = request.GET if request.method == "GET" else request.POST
    initial, er, inv = {}, None, None
    if str(quelle.get("eingangsrechnung", "")).isdigit():
        er = Eingangsrechnung.objects.select_related("lieferant").filter(pk=quelle["eingangsrechnung"]).first()
        if er:
            initial.update(eingangsrechnung=er.pk, bezeichnung=f"{er.lieferant.name} {er.rechnungsnummer}"[:200])
    if str(quelle.get("investition", "")).isdigit():
        inv = Investition.objects.filter(pk=quelle["investition"]).first()
        if inv:
            initial.update(investition=inv.pk, bezeichnung=inv.titel, kostenstelle=inv.kostenstelle,
                           klasse=inv.klasse_id)
    form = AnlageForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            a = services.anlage_anlegen(request.user, **form.cleaned_data)
        except (AnlagenFehler, ValidationError) as exc:
            _formfehler(form, exc)
        else:
            messages.success(request, f"Anlage {a.inventarnummer} aktiviert ({a.get_methode_display()}).")
            return redirect("anlagen:anlage", a.pk)
    return render(request, "anlagen/anlage_form.html", {"aktiv": "anlagen", "form": form, "neu": True, "er": er,
                                                         "inv": inv})


@recht_erforderlich(M)
def anlage(request, pk):
    a = get_object_or_404(Anlage.objects.select_related(
        "klasse", "bestandskonto", "lieferant", "eingangsrechnung", "bestellung", "investition", "abgang_buchung",
        "erstellt_von"), pk=pk)
    heute = timezone.localdate()
    vorschau = None
    if a.status == Anlage.Status.AKTIV and a.methode != "SAMMELPOSTEN":
        rest_afa, rbw = services.abgang_vorschau(a, max(heute, a.anschaffungsdatum))
        vorschau = {"afa": rest_afa, "restbuchwert": rbw}
    return render(request, "anlagen/anlage.html", {
        "aktiv": "anlagen", "a": a, "plan": afa.plan_tabelle(a), "afa_konto": services.afa_konto(a),
        "positionen": a.afa_positionen.select_related("lauf").order_by("-lauf__jahr", "-lauf__monat", "-pk")[:36],
        "protokoll": a.protokoll.select_related("benutzer")[:30], "abgang_vorschau": vorschau,
        "abgang_form": AbgangForm(initial={"datum": heute, "abgangsart": Anlage.Abgangsart.VERKAUF}),
        "grund_form": GrundForm(), "gesperrt": a.stammdaten_gesperrt, **_rechte(request.user)})


@recht_erforderlich(M, "aendern")
def anlage_bearbeiten(request, pk):
    a = get_object_or_404(Anlage, pk=pk)
    if a.status != Anlage.Status.AKTIV:
        messages.error(request, f"{a.inventarnummer} ist abgegangen und kann nicht bearbeitet werden.")
        return redirect("anlagen:anlage", a.pk)
    gesperrt = a.stammdaten_gesperrt
    form = AnlageForm(request.POST or None, instance=Anlage.objects.get(pk=a.pk), gesperrt=gesperrt)
    if request.method == "POST" and form.is_valid():
        daten = {f: form.cleaned_data[f] for f in form.Meta.fields if not form.fields[f].disabled}
        try:
            services.anlage_bearbeiten(a, daten, request.user)
        except (AnlagenFehler, ValidationError) as exc:
            _formfehler(form, exc)
        else:
            messages.success(request, f"{a.inventarnummer} gespeichert.")
            return redirect("anlagen:anlage", a.pk)
    return render(request, "anlagen/anlage_form.html", {"aktiv": "anlagen", "form": form, "a": a, "neu": False,
                                                         "gesperrt": gesperrt})


@require_POST
@recht_erforderlich(M, "freigeben")
def anlage_abgang(request, pk):
    a = get_object_or_404(Anlage, pk=pk)
    form = AbgangForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Abgang nicht möglich: " + " ".join(
            str(e) for fehler in form.errors.values() for e in fehler))
        return redirect("anlagen:anlage", a.pk)
    d = form.cleaned_data
    try:
        a = services.abgang_buchen(a, d["datum"], d["abgangsart"], d["erloes"] or NULL, request.user,
                                   bemerkung=d["bemerkung"])
        messages.success(request, f"Abgang {a.inventarnummer} gebucht: Restbuchwert "
                                  f"{services.fibu.euro(a.abgang_restbuchwert)}.")
    except AnlagenFehler as exc:
        messages.error(request, str(exc))
    return redirect("anlagen:anlage", a.pk)


@require_POST
@recht_erforderlich(M, "loeschen")
def abgang_storno(request, pk):
    a = get_object_or_404(Anlage, pk=pk)
    try:
        services.abgang_stornieren(a, request.user, grund=request.POST.get("grund", ""))
        messages.success(request, f"Abgang {a.inventarnummer} storniert.")
    except AnlagenFehler as exc:
        messages.error(request, str(exc))
    return redirect("anlagen:anlage", a.pk)


# ---------------------------------------------------------------- AfA-Lauf

@recht_erforderlich(M)
def afa_view(request):
    heute = timezone.localdate()
    standard = services.faelliger_monat() or (heute.year, heute.month)
    form = AfaLaufForm(request.GET or None, initial={"jahr": standard[0], "monat": standard[1]})
    jahr, monat = standard
    if form.is_bound and form.is_valid():
        jahr, monat = form.cleaned_data["jahr"], form.cleaned_data["monat"]
    zukunft = (jahr, monat) > (heute.year, heute.month)
    gebucht = AfaLauf.objects.filter(jahr=jahr, monat=monat, status=AfaLauf.Status.GEBUCHT).first()
    zeilen = [] if zukunft or gebucht else services.vorschau(jahr, monat)
    return render(request, "anlagen/afa.html", {
        "aktiv": "afa", "form": form, "jahr": jahr, "monat": monat, "zukunft": zukunft, "gebucht": gebucht,
        "zeilen": zeilen[:200], "anzahl": len(zeilen), "summe": sum((z.betrag for z in zeilen), NULL),
        "laeufe": AfaLauf.objects.select_related("buchung", "gebucht_von")[:24], "faellig": services.faelliger_monat(),
        **_rechte(request.user)})


@require_POST
@recht_erforderlich(M, "freigeben")
def afa_buchen(request):
    form = AfaLaufForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Bitte Jahr und Monat angeben.")
        return redirect("anlagen:afa")
    jahr, monat = form.cleaned_data["jahr"], form.cleaned_data["monat"]
    try:
        lauf = services.afa_buchen(jahr, monat, request.user)
    except AnlagenFehler as exc:
        messages.error(request, str(exc))
        return redirect(f"{_url('anlagen:afa')}?jahr={jahr}&monat={monat}")
    messages.success(request, f"{lauf} gebucht: {lauf.anzahl} Anlage(n), {services.fibu.euro(lauf.summe)}.")
    return redirect("anlagen:afa_lauf", lauf.pk)


def _url(name, *args):
    from django.urls import reverse
    return reverse(name, args=args)


@recht_erforderlich(M)
def afa_lauf(request, pk):
    lauf = get_object_or_404(AfaLauf.objects.select_related("buchung", "storno_buchung", "gebucht_von",
                                                            "storniert_von"), pk=pk)
    qs = lauf.positionen.select_related("anlage__klasse").order_by("anlage__inventarnummer")
    letzter = services.letzter_lauf()
    return render(request, "anlagen/afa_lauf.html", {
        "aktiv": "afa", "lauf": lauf, "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")),
        "ist_letzter": bool(letzter and letzter.pk == lauf.pk), "grund_form": GrundForm(),
        "protokoll": lauf.protokoll.select_related("benutzer"), **_rechte(request.user)})


@require_POST
@recht_erforderlich(M, "loeschen")
def afa_storno(request, pk):
    lauf = get_object_or_404(AfaLauf, pk=pk)
    try:
        services.afa_stornieren(lauf, request.user, grund=request.POST.get("grund", ""))
        messages.success(request, f"{lauf} storniert.")
    except AnlagenFehler as exc:
        messages.error(request, str(exc))
    return redirect("anlagen:afa_lauf", lauf.pk)


# ---------------------------------------------------------------- Anlagenspiegel / Klassen

@recht_erforderlich(M)
def spiegel(request):
    heute = timezone.localdate()
    jahr = _int(request.GET.get("jahr"), heute.year)
    if not 2000 <= jahr <= 2100:
        jahr = heute.year
    ks = request.GET.get("kostenstelle", "").strip()
    zeilen, summe = auswertung.anlagenspiegel(jahr, kostenstelle=ks or None)
    return render(request, "anlagen/spiegel.html", {
        "aktiv": "spiegel", "jahr": jahr, "kostenstelle": ks, "zeilen": zeilen, "summe": summe,
        "jahre": range(heute.year + 1, heute.year - 10, -1), **_rechte(request.user)})


@recht_erforderlich(M)
def klassen(request):
    return render(request, "anlagen/klassen.html", {
        "aktiv": "klassen", "klassen": Anlagenklasse.objects.select_related("bestandskonto", "afa_konto"),
        **_rechte(request.user)})


# ---------------------------------------------------------------- Investitionsplan

@recht_erforderlich(M)
def investitionen(request):
    heute = timezone.localdate()
    f = {k: request.GET.get(k, "").strip() for k in ("jahr", "kostenstelle", "status", "q")}
    jahr = _int(f["jahr"], heute.year)
    if not 2000 <= jahr <= 2100:
        jahr = heute.year
    f["jahr"] = str(jahr)
    qs = services.investitionen_mit_ist(Investition.objects.filter(jahr=jahr)
                                        .select_related("klasse", "verantwortlich", "bestellung"))
    if f["status"] == "offen":
        qs = qs.filter(status__in=Investition.OFFENE_STATI)
    elif f["status"] in Investition.Status.values:
        qs = qs.filter(status=f["status"])
    if f["kostenstelle"]:
        qs = qs.filter(kostenstelle=f["kostenstelle"])
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(titel__icontains=f["q"]))
    budget = auswertung.budget_je_kostenstelle(jahr)
    gesamt = {k: sum((z[k] for z in budget), NULL) for k in ("plan", "genehmigt", "ist", "rest")}
    return render(request, "anlagen/investitionen.html", {
        "aktiv": "investitionen", "f": f, "jahr": jahr, "page_obj": Paginator(qs, 50).get_page(request.GET.get("page")),
        "budget": budget, "gesamt": gesamt, "plan_afa": auswertung.plan_afa(jahr), "stati": Investition.Status.choices,
        "jahre": range(heute.year + 3, heute.year - 6, -1), **_rechte(request.user)})


@recht_erforderlich(M, "anlegen")
def investition_neu(request):
    form = InvestitionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            inv = services.investition_anlegen(request.user, **form.cleaned_data)
        except (AnlagenFehler, ValidationError) as exc:
            _formfehler(form, exc)
        else:
            messages.success(request, f"Investition {inv.nummer} geplant.")
            return redirect("anlagen:investition", inv.pk)
    return render(request, "anlagen/investition_form.html", {"aktiv": "investitionen", "form": form, "neu": True})


@recht_erforderlich(M)
def investition(request, pk):
    inv = get_object_or_404(services.investitionen_mit_ist(Investition.objects.select_related(
        "klasse", "verantwortlich", "bestellung__lieferant", "genehmigt_von", "erstellt_von")), pk=pk)
    aktionen = [(code, recht) for code, (von, _z, recht, _g) in services.INV_AKTIONEN.items()
                if inv.status in von and hat_recht(request.user, M, recht)]
    plan_afa = sorted(services.investition_afa_vorschau(inv).items())
    return render(request, "anlagen/investition.html", {
        "aktiv": "investitionen", "inv": inv, "aktionen": [c for c, _r in aktionen],
        "anlagen": inv.anlagen.select_related("klasse"), "plan_afa": plan_afa,
        "protokoll": inv.protokoll.select_related("benutzer")[:30], "grund_form": GrundForm(),
        "abweichung": (inv.ist or NULL) - inv.planbetrag, **_rechte(request.user)})


@recht_erforderlich(M, "aendern")
def investition_bearbeiten(request, pk):
    inv = get_object_or_404(Investition, pk=pk)
    if inv.status not in Investition.OFFENE_STATI:
        messages.error(request, f"{inv.nummer} ist {inv.get_status_display().lower()} und kann nicht bearbeitet "
                                "werden.")
        return redirect("anlagen:investition", inv.pk)
    nur_offen = not inv.ist_bearbeitbar
    form = InvestitionForm(request.POST or None, instance=Investition.objects.get(pk=inv.pk), nur_offen=nur_offen)
    if request.method == "POST" and form.is_valid():
        daten = {f: form.cleaned_data[f] for f in form.Meta.fields if not form.fields[f].disabled}
        try:
            services.investition_bearbeiten(inv, daten, request.user)
        except (AnlagenFehler, ValidationError) as exc:
            _formfehler(form, exc)
        else:
            messages.success(request, f"{inv.nummer} gespeichert.")
            return redirect("anlagen:investition", inv.pk)
    return render(request, "anlagen/investition_form.html", {"aktiv": "investitionen", "form": form, "inv": inv,
                                                              "neu": False, "nur_offen": nur_offen})


AKTIONSTEXTE = {"genehmigen": "genehmigt", "zurueckstellen": "zurück in die Planung gestellt",
                "bestellt": "als bestellt markiert", "verwerfen": "verworfen", "wiederaufnehmen": "wieder aufgenommen",
                "aktivieren": "als aktiviert abgeschlossen"}


@require_POST
@recht_erforderlich(M)
def investition_aktion(request, pk, aktion):
    inv = get_object_or_404(Investition, pk=pk)
    if aktion not in services.INV_AKTIONEN:
        messages.error(request, "Unbekannte Aktion.")
        return redirect("anlagen:investition", inv.pk)
    if not hat_recht(request.user, M, services.INV_AKTIONEN[aktion][2]):
        messages.error(request, "Für diese Aktion fehlt Ihnen das Recht.")
        return redirect("anlagen:investition", inv.pk)
    try:
        services.investition_status(inv, aktion, request.user, grund=request.POST.get("grund", ""))
        messages.success(request, f"{inv.nummer} {AKTIONSTEXTE[aktion]}.")
    except AnlagenFehler as exc:
        messages.error(request, str(exc))
    return redirect("anlagen:investition", inv.pk)
