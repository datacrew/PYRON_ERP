"""Oberfläche Personal (P6 C1): Personalakten mit Stichtagsabfrage, Vertragsstände (Entwurf → Freigabe →
Korrektur), Personalunterlagen, Fristen, Änderungsprotokoll und „Meine Personaldaten“.

Rechte: ``personal`` (Akten/Verträge), ``personal_entgelt`` (Entgeltangaben), ``personal_unterlagen`` (Unterlagen) –
siehe ``apps.py`` der drei Apps. Entgeltwerte werden ohne ``personal_entgelt: lesen`` weder angezeigt noch im
Protokoll im Klartext ausgegeben."""
from datetime import datetime, time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import AkteForm, FristenForm, StichtagForm, UnterlageAendernForm, UnterlageForm, VertragsstandForm
from .models import ENTGELTFELDER, Personalakte, PersonalFehler, Personalprotokoll, Personalunterlage, Vertragsstand

MODUL = services.MODUL
ENTGELT = services.MODUL_ENTGELT
UNTERLAGEN = services.MODUL_UNTERLAGEN


def _rechte(user):
    r = {a: hat_recht(user, MODUL, a) for a in ("lesen", "anlegen", "aendern", "freigeben", "loeschen")}
    r.update(entgelt=hat_recht(user, ENTGELT, "lesen"), entgelt_aendern=hat_recht(user, ENTGELT, "aendern"),
             unterlagen=hat_recht(user, UNTERLAGEN, "lesen"), unterlagen_anlegen=hat_recht(user, UNTERLAGEN, "anlegen"),
             unterlagen_aendern=hat_recht(user, UNTERLAGEN, "aendern"),
             unterlagen_loeschen=hat_recht(user, UNTERLAGEN, "loeschen"))
    return r


def _fehler(request, exc):
    messages.error(request, str(exc))


def dashboard_hinweise(request):
    """Hinweise für die Startseite (über ``erp_modul['dashboard']``)."""
    if not hat_recht(request.user, MODUL):
        return []
    h = []
    eintraege = services.fristen(tage=30, mit_unterlagen=hat_recht(request.user, UNTERLAGEN))
    if eintraege:
        h.append({"stufe": "warning", "text": f"{len(eintraege)} Personalfrist(en) in den nächsten 30 Tagen "
                                              "(Befristung, Probezeit, Unterlagen).", "url": reverse("personal:fristen")})
    if hat_recht(request.user, ENTGELT):
        unter = services.mindestlohn_unterschreitungen()
        if unter:
            h.append({"stufe": "danger", "text": f"{len(unter)} Beschäftigte unter dem Mindestlohn "
                                                 "laut aktuellem Vertragsstand.", "url": reverse("personal:index")})
    return h


# ------------------------------------------------------------------ Übersicht und Akte

@recht_erforderlich(MODUL)
def index(request):
    form = StichtagForm(request.GET or None)
    datum, _ = form.werte()
    q = request.GET.get("q", "").strip()
    seite = Paginator(services.akten_suchen(q), 50).get_page(request.GET.get("page"))
    staende = services.aktuelle_staende([a.pk for a in seite.object_list], datum)
    zeilen = [{"akte": a, "stand": staende.get(a.pk), "beschaeftigt": services.beschaeftigt_am(staende.get(a.pk), datum)}
              for a in seite.object_list]
    r = _rechte(request.user)
    return render(request, "personal/index.html", {
        "form": form, "datum": datum, "q": q, "page_obj": seite, "zeilen": zeilen, "r": r,
        "ohne_akte": services.mitarbeiter_ohne_akte().count(),
        "mindestlohn": services.mindestlohn_unterschreitungen(datum) if r["entgelt"] else [],
        "mindestlohn_satz": settings.ERP_MINDESTLOHN})


@recht_erforderlich(MODUL, "anlegen")
def akte_neu(request):
    form = AkteForm(request.POST or None, initial={"mitarbeiter": request.GET.get("mitarbeiter")})
    if request.method == "POST" and form.is_valid():
        try:
            akte = services.akte_anlegen(form.cleaned_data["mitarbeiter"], form.daten(), request.user)
        except PersonalFehler as exc:
            _fehler(request, exc)
        else:
            messages.success(request, f"Personalakte für {akte.mitarbeiter.name} angelegt.")
            return redirect("personal:akte", akte.pk)
    return render(request, "personal/akte_form.html", {"form": form, "titel": "Neue Personalakte"})


@recht_erforderlich(MODUL, "aendern")
def akte_bearbeiten(request, pk):
    akte = get_object_or_404(Personalakte.objects.select_related("mitarbeiter"), pk=pk)
    form = AkteForm(request.POST or None, instance=Personalakte.objects.get(pk=pk))
    if request.method == "POST" and form.is_valid():
        services.akte_aendern(akte, form.daten(), request.user, grund=request.POST.get("grund", ""))
        messages.success(request, "Stammdaten gespeichert; die Änderung ist im Personalprotokoll festgehalten.")
        return redirect("personal:akte", akte.pk)
    return render(request, "personal/akte_form.html", {"form": form, "akte": akte,
                                                         "titel": f"Stammdaten {akte.mitarbeiter.name}"})


@recht_erforderlich(MODUL)
def akte_detail(request, pk):
    akte = get_object_or_404(Personalakte.objects.select_related("mitarbeiter", "mitarbeiter__benutzer"), pk=pk)
    form = StichtagForm(request.GET or None)
    datum, bekannt = form.werte()
    bekannt_ende = None
    if bekannt:
        bekannt_ende = timezone.make_aware(datetime.combine(bekannt, time.max))
    verlauf = services.verlauf(akte, bekannt_ende)
    stand = next((s for s in reversed(verlauf) if s.gueltig_ab <= datum), None)
    r = _rechte(request.user)
    alle = (akte.vertragsstaende.select_related("korrektur_von", "freigegeben_von", "erstellt_von")
            .order_by("-erstellt_am", "-pk"))
    ersetzt = set(akte.vertragsstaende.filter(status=Vertragsstand.Status.FREIGEGEBEN, korrektur_von__isnull=False)
                  .values_list("korrektur_von_id", flat=True))
    return render(request, "personal/akte_detail.html", {
        "akte": akte, "form": form, "datum": datum, "bekannt": bekannt, "stand": stand, "verlauf": verlauf,
        "beschaeftigt": services.beschaeftigt_am(stand, datum), "r": r,
        "hinweis": services.mindestlohn_hinweis(stand) if stand and r["entgelt"] else "",
        "entwuerfe": [s for s in alle if s.status == Vertragsstand.Status.ENTWURF],
        "historie": [s for s in alle if s.status == Vertragsstand.Status.FREIGEGEBEN], "ersetzt": ersetzt,
        "unterlagen": akte.unterlagen.select_related("hochgeladen_von") if r["unterlagen"] else None})


# ------------------------------------------------------------------ Vertragsstände

def _stand_formular(request, akte, stand, titel):
    r = _rechte(request.user)
    form = VertragsstandForm(request.POST or None, instance=stand, mit_entgelt=r["entgelt_aendern"] and r["entgelt"])
    hinweis = ""
    if request.method == "POST" and form.is_valid():
        stand = form.save(commit=False)
        stand.akte = akte
        try:
            services.entwurf_speichern(stand, request.user, darf_entgelt_aendern="lohngruppe" in form.fields)
        except PersonalFehler as exc:
            _fehler(request, exc)
        else:
            hinweis = services.mindestlohn_hinweis(stand) if r["entgelt"] else ""
            if hinweis:
                messages.warning(request, hinweis)
            messages.success(request, "Entwurf gespeichert.")
            if request.POST.get("freigeben") and r["freigeben"]:
                return _freigeben(request, stand)
            return redirect("personal:akte", akte.pk)
    return render(request, "personal/stand_form.html", {
        "form": form, "akte": akte, "stand": stand, "titel": titel, "r": r,
        "mindestlohn_satz": settings.ERP_MINDESTLOHN})


def _freigeben(request, stand):
    try:
        stand = services.freigeben(stand, request.user)
    except PersonalFehler as exc:
        _fehler(request, exc)
        return redirect("personal:stand_bearbeiten", stand.pk)
    messages.success(request, f"Vertragsstand {stand.nummer} freigegeben – er ist jetzt unveränderlich.")
    return redirect("personal:akte", stand.akte_id)


@recht_erforderlich(MODUL, "anlegen")
def stand_neu(request, akte_pk):
    akte = get_object_or_404(Personalakte.objects.select_related("mitarbeiter"), pk=akte_pk)
    stand = Vertragsstand(akte=akte, **services.vorlage(akte))
    if not akte.vertragsstaende.filter(status=Vertragsstand.Status.FREIGEGEBEN).exists():
        stand.art = Vertragsstand.Art.EINTRITT
    if request.method == "GET":
        stand.gueltig_ab = timezone.localdate()
        if not stand.eintritt:
            stand.eintritt = stand.gueltig_ab
    return _stand_formular(request, akte, stand, f"Neuer Vertragsstand – {akte.mitarbeiter.name}")


def _entwurf(pk):
    stand = get_object_or_404(Vertragsstand.objects.select_related("akte__mitarbeiter", "korrektur_von"), pk=pk)
    if stand.status != Vertragsstand.Status.ENTWURF:
        raise Http404("Kein Entwurf.")
    return stand


@recht_erforderlich(MODUL, "aendern")
def stand_bearbeiten(request, pk):
    stand = _entwurf(pk)
    titel = (f"Korrektur zu {stand.korrektur_von.nummer}" if stand.korrektur_von_id else "Entwurf bearbeiten")
    return _stand_formular(request, stand.akte, stand, f"{titel} – {stand.akte.mitarbeiter.name}")


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def stand_freigeben(request, pk):
    return _freigeben(request, _entwurf(pk))


@require_POST
@recht_erforderlich(MODUL, "loeschen")
def stand_loeschen(request, pk):
    stand = _entwurf(pk)
    services.entwurf_loeschen(stand, request.user)
    messages.success(request, "Entwurf gelöscht.")
    return redirect("personal:akte", stand.akte_id)


@require_POST
@recht_erforderlich(MODUL, "anlegen")
def stand_korrektur(request, pk):
    alt = get_object_or_404(Vertragsstand, pk=pk)
    try:
        neu = services.korrektur_entwurf(alt, request.user)
    except PersonalFehler as exc:
        _fehler(request, exc)
        return redirect("personal:akte", alt.akte_id)
    return redirect("personal:stand_bearbeiten", neu.pk)


@recht_erforderlich(MODUL)
def stand_detail(request, pk):
    stand = get_object_or_404(Vertragsstand.objects.select_related(
        "akte__mitarbeiter", "arbeitszeitmodell", "team", "kostenstelle", "lohngruppe", "korrektur_von",
        "erstellt_von", "freigegeben_von"), pk=pk)
    r = _rechte(request.user)
    return render(request, "personal/stand_detail.html", {
        "stand": stand, "akte": stand.akte, "r": r, "korrekturen": stand.korrekturen.order_by("pk"),
        "hinweis": services.mindestlohn_hinweis(stand) if r["entgelt"] else "",
        "pruefsumme_ok": (not stand.ist_freigegeben) or services.pruefsumme_stand(stand) == stand.pruefsumme})


# ------------------------------------------------------------------ Personalunterlagen

@recht_erforderlich(UNTERLAGEN)
def unterlagen(request):
    qs = Personalunterlage.objects.select_related("akte__mitarbeiter")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(akte__in=services.akten_suchen(q)) | qs.filter(titel__icontains=q)
    if request.GET.get("kategorie"):
        qs = qs.filter(kategorie=request.GET["kategorie"])
    seite = Paginator(qs.order_by("-hochgeladen_am", "-pk"), 50).get_page(request.GET.get("page"))
    return render(request, "personal/unterlagen.html", {
        "page_obj": seite, "unterlagen": seite.object_list, "q": q, "r": _rechte(request.user),
        "kategorien": Personalunterlage.Kategorie.choices, "kategorie": request.GET.get("kategorie", ""),
        "heute": timezone.localdate()})


@recht_erforderlich(UNTERLAGEN, "anlegen")
def unterlage_neu(request, akte_pk):
    akte = get_object_or_404(Personalakte.objects.select_related("mitarbeiter"), pk=akte_pk)
    form = UnterlageForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            u = services.unterlage_hochladen(akte, d["datei"], kategorie=d["kategorie"], titel=d["titel"],
                                             benutzer=request.user, frist=d["frist"],
                                             aufbewahren_bis=d["aufbewahren_bis"],
                                             fuer_mitarbeiter=d["fuer_mitarbeiter"], bemerkung=d["bemerkung"])
        except PersonalFehler as exc:
            _fehler(request, exc)
        else:
            messages.success(request, f"Unterlage {u.nummer} gespeichert.")
            return redirect(reverse("personal:akte", args=[akte.pk]) + "#unterlagen")
    return render(request, "personal/unterlage_form.html", {
        "form": form, "akte": akte, "titel": f"Unterlage hochladen – {akte.mitarbeiter.name}", "upload": True})


@recht_erforderlich(UNTERLAGEN, "aendern")
def unterlage_bearbeiten(request, pk):
    u = get_object_or_404(Personalunterlage.objects.select_related("akte__mitarbeiter"), pk=pk)
    form = UnterlageAendernForm(request.POST or None, instance=Personalunterlage.objects.get(pk=pk))
    if request.method == "POST" and form.is_valid():
        try:
            services.unterlage_aendern(u, {f: form.cleaned_data[f] for f in form.fields}, request.user)
        except PersonalFehler as exc:
            _fehler(request, exc)
        else:
            messages.success(request, "Unterlage aktualisiert.")
            return redirect(reverse("personal:akte", args=[u.akte_id]) + "#unterlagen")
    return render(request, "personal/unterlage_form.html", {
        "form": form, "akte": u.akte, "unterlage": u, "titel": f"Unterlage {u.nummer} – {u.titel}",
        "r": _rechte(request.user), "heute": timezone.localdate()})


def _ausliefern(u):
    try:
        datei = u.datei.open("rb")
    except FileNotFoundError as exc:
        raise Http404("Datei nicht vorhanden.") from exc
    return FileResponse(datei, content_type=u.mime or "application/octet-stream", as_attachment=True,
                        filename=u.dateiname)


@recht_erforderlich(UNTERLAGEN)
def unterlage_datei(request, pk):
    u = get_object_or_404(Personalunterlage.objects.select_related("akte"), pk=pk)
    antwort = _ausliefern(u)
    services.unterlage_abgerufen(u, request.user)
    return antwort


@require_POST
@recht_erforderlich(UNTERLAGEN, "loeschen")
def unterlage_loeschen(request, pk):
    u = get_object_or_404(Personalunterlage, pk=pk)
    akte_pk = u.akte_id
    try:
        services.unterlage_loeschen(u, request.user)
    except PersonalFehler as exc:
        _fehler(request, exc)
    else:
        messages.success(request, "Unterlage gelöscht (protokolliert).")
    return redirect(reverse("personal:akte", args=[akte_pk]) + "#unterlagen")


# ------------------------------------------------------------------ Fristen, Protokoll, Abgleich

@recht_erforderlich(MODUL)
def fristen(request):
    form = FristenForm(request.GET or None)
    tage = (form.cleaned_data.get("tage") if form.is_valid() else None) or services.FRIST_TAGE
    r = _rechte(request.user)
    return render(request, "personal/fristen.html", {
        "form": form, "tage": tage, "r": r, "heute": timezone.localdate(),
        "eintraege": services.fristen(tage=tage, mit_unterlagen=r["unterlagen"])})


def _maskiert(werte, darf):
    if darf:
        return werte
    return {k: (services.MASKE if k in ENTGELTFELDER and v not in (None, "") else v) for k, v in werte.items()}


@recht_erforderlich(MODUL, "freigeben")
def protokoll(request):
    qs = Personalprotokoll.objects.select_related("akte__mitarbeiter")
    akte = None
    if request.GET.get("akte"):
        akte = get_object_or_404(Personalakte.objects.select_related("mitarbeiter"), pk=request.GET["akte"])
        qs = qs.filter(akte=akte)
    seite = Paginator(qs.order_by("-pk"), 50).get_page(request.GET.get("page"))
    darf = hat_recht(request.user, ENTGELT)
    eintraege = [{"p": p, "vorher": _maskiert(p.vorher, darf), "nachher": _maskiert(p.nachher, darf)}
                 for p in seite.object_list]
    return render(request, "personal/protokoll.html", {"page_obj": seite, "eintraege": eintraege, "akte": akte,
                                                        "r": _rechte(request.user)})


@require_POST
@recht_erforderlich(MODUL, "freigeben")
def abgleich(request):
    anzahl = services.alle_abgleichen(request.user)
    messages.success(request, f"Mitarbeiterstamm abgeglichen: {anzahl} Mitarbeiter aktualisiert.")
    return redirect("personal:index")


# ------------------------------------------------------------------ Meine Personaldaten (eigene Daten)

@login_required
def meine_daten(request):
    ma = getattr(request.user, "mitarbeiter", None)
    akte = getattr(ma, "personalakte", None) if ma else None
    kontext = {"ma": ma, "akte": akte}
    if akte is not None:
        kontext.update(verlauf=services.verlauf(akte), stand=services.stand_am(akte, timezone.localdate()),
                       unterlagen=akte.unterlagen.filter(fuer_mitarbeiter=True))
    return render(request, "personal/meine.html", kontext)


@login_required
def meine_unterlage(request, pk):
    ma = getattr(request.user, "mitarbeiter", None)
    u = get_object_or_404(Personalunterlage.objects.select_related("akte"), pk=pk, fuer_mitarbeiter=True,
                          akte__mitarbeiter=ma) if ma else None
    if u is None:
        raise Http404
    antwort = _ausliefern(u)
    services.unterlage_abgerufen(u, request.user, selbst=True)
    return antwort
