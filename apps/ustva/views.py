"""Oberfläche Umsatzsteuer-Meldungen (P5 E2): Fristenübersicht, Meldungen (erzeugen, neu berechnen, prüfen,
Steuerberater-Freigabe dokumentieren/zurücknehmen, abgeben, Korrektur, verwerfen), Exportdateien, Zuordnungen der
Steuerschlüssel (ZM/OSS), Protokoll und Einstellungen. Rechte: nur Buchhaltung (alle) und Leitung (lesen/freigeben)."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.fibu.models import Steuerschluessel

from . import services
from .forms import AbgabeForm, EinstellungForm, FreigabeForm, GrundForm, MeldungNeuForm, ZuordnungForm
from .models import UStEinstellung, UStFehler, UStMeldung, UStProtokoll

MODUL = "ustva"


def _nav(request, aktiv):
    u = request.user
    return {"aktiv": aktiv, "darf_anlegen": hat_recht(u, MODUL, "anlegen"), "darf_aendern": hat_recht(u, MODUL, "aendern"),
            "darf_freigeben": hat_recht(u, MODUL, "freigeben"), "darf_loeschen": hat_recht(u, MODUL, "loeschen")}


def _pruefe(request, aktion):
    if not hat_recht(request.user, MODUL, aktion):
        raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „{MODUL}“.")


@recht_erforderlich(MODUL)
def index(request):
    einst = UStEinstellung.laden()
    return render(request, "ustva/index.html", {**_nav(request, "index"), "einst": einst,
                                                "uebersicht": services.fristen_uebersicht(einst)})


@recht_erforderlich(MODUL)
def meldungen(request):
    f = {k: request.GET.get(k, "").strip() for k in ("art", "status", "jahr")}
    qs = UStMeldung.objects.select_related("korrektur_von")
    if f["art"] in UStMeldung.Art.values:
        qs = qs.filter(art=f["art"])
    if f["status"] in UStMeldung.Status.values:
        qs = qs.filter(status=f["status"])
    if f["jahr"].isdigit():
        qs = qs.filter(jahr=int(f["jahr"]))
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "ustva/meldungen.html", {**_nav(request, "meldungen"), "page_obj": seite, "f": f,
                                                    "arten": UStMeldung.Art.choices,
                                                    "stati": UStMeldung.Status.choices})


@recht_erforderlich(MODUL, "anlegen")
def meldung_neu(request):
    initial = {"art": request.GET.get("art") or services.USTVA}
    art = initial["art"] if initial["art"] in UStMeldung.Art.values else services.USTVA
    try:
        j, _typ, p, _von, _bis = services.letzte_zeitraeume(art, 1)[0]
    except UStFehler:
        j, p = services.heute().year, 1
    initial.update({"jahr": request.GET.get("jahr") or j, "periode": request.GET.get("periode") or p})
    form = MeldungNeuForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            m = services.meldung_erzeugen(d["art"], d["jahr"], d["periode"], request.user)
        except UStFehler as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Meldung {m.nummer} berechnet: {m.anzahl_zeilen} Zeile(n).")
            return redirect("ustva:meldung_detail", m.pk)
    return render(request, "ustva/meldung_neu.html", {**_nav(request, "meldungen"), "form": form})


RECHT_AKTION = {"neu_berechnen": "anlegen", "korrektur": "anlegen", "freigabe": "freigeben",
                "freigabe_zuruecknehmen": "freigeben", "abgeben": "freigeben", "verwerfen": "loeschen"}


@recht_erforderlich(MODUL)
def meldung_detail(request, pk):
    m = get_object_or_404(UStMeldung.objects.select_related(
        "korrektur_von", "erstellt_von", "freigabe_erfasst_von", "abgegeben_von"), pk=pk)
    freigabe_form = FreigabeForm(initial={"stb_name": UStEinstellung.laden().berater_name,
                                          "stb_datum": services.heute()})
    grund_form, abgabe_form = GrundForm(), AbgabeForm()
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion not in RECHT_AKTION:
            raise Http404("Unbekannte Aktion.")
        _pruefe(request, RECHT_AKTION[aktion])
        try:
            if aktion == "neu_berechnen":
                services.neu_berechnen(m, request.user)
                messages.success(request, "Werte aus der Finanzbuchhaltung neu berechnet.")
            elif aktion == "freigabe":
                freigabe_form = FreigabeForm(request.POST)
                if not freigabe_form.is_valid():
                    raise UStFehler("Name des Steuerberaters und Datum der Freigabe angeben.")
                d = freigabe_form.cleaned_data
                services.freigabe_dokumentieren(m, d["stb_name"], d["stb_datum"], d["stb_vermerk"], request.user)
                messages.success(request, "Freigabe durch den Steuerberater dokumentiert.")
            elif aktion == "abgeben":
                abgabe_form = AbgabeForm(request.POST)
                if not abgabe_form.is_valid():
                    raise UStFehler("Angaben zur Übermittlung prüfen.")
                d = abgabe_form.cleaned_data
                services.abgeben(m, request.user, d["uebermittelt_am"], d["transferticket"])
                messages.success(request, "Meldung abgegeben und festgeschrieben, Exportdateien archiviert.")
            elif aktion == "verwerfen":
                services.verwerfen(m, request.user)
                messages.success(request, f"Entwurf {m.nummer} verworfen.")
                return redirect("ustva:meldungen")
            else:
                grund_form = GrundForm(request.POST)
                if not grund_form.is_valid():
                    raise UStFehler("Bitte den Grund angeben.")
                grund = grund_form.cleaned_data["grund"]
                if aktion == "freigabe_zuruecknehmen":
                    services.freigabe_zuruecknehmen(m, grund, request.user)
                    messages.success(request, "Freigabe zurückgenommen – Meldung ist wieder ein Entwurf.")
                else:
                    neu = services.korrektur_anlegen(m, grund, request.user)
                    messages.success(request, f"Korrekturmeldung {neu.nummer} angelegt.")
                    return redirect("ustva:meldung_detail", neu.pk)
            return redirect("ustva:meldung_detail", m.pk)
        except UStFehler as exc:
            messages.error(request, str(exc))
            m.refresh_from_db()
    zeilen = list(m.zeilen.select_related("partner").order_by("nr"))
    pruefung = services.pruefen(m, zeilen) if not m.ist_abgegeben else []
    return render(request, "ustva/meldung_detail.html", {
        **_nav(request, "meldungen"), "m": m, "zeilen": zeilen, "pruefung": pruefung,
        "hat_fehler": services.hat_fehler(pruefung), "freigabe_form": freigabe_form, "grund_form": grund_form,
        "abgabe_form": abgabe_form, "frist": services.abgabefrist(m.art, m.bis),
        "abweichung": services.abweichung_seit_abgabe(m) if m.ist_abgegeben else False,
        "korrekturen": m.korrekturen.order_by("pk"),
        "protokoll": m.protokoll.select_related("benutzer").order_by("-zeitpunkt", "-pk")[:50],
        "ist_ustva": m.art == services.USTVA, "ist_zm": m.art == services.ZM, "ist_oss": m.art == services.OSS})


@recht_erforderlich(MODUL)
def download(request, pk, format_):
    m = get_object_or_404(UStMeldung, pk=pk)
    try:
        inhalt, name, typ = services.export_inhalt(m, format_, request.user)
    except UStFehler as exc:
        raise Http404(str(exc)) from exc
    antwort = HttpResponse(inhalt.encode("utf-8"), content_type=typ)
    antwort["Content-Disposition"] = f'attachment; filename="{name}"'
    return antwort


@recht_erforderlich(MODUL)
def zuordnungen(request):
    if request.method == "POST":
        _pruefe(request, "aendern")
        st = get_object_or_404(Steuerschluessel, pk=request.POST.get("steuerschluessel"))
        form = ZuordnungForm(request.POST)
        if form.is_valid():
            try:
                services.zuordnung_speichern(st, form.cleaned_data["zm_art"], form.cleaned_data["oss_land"],
                                             request.user)
                messages.success(request, f"Zuordnung für {st.code} gespeichert.")
            except UStFehler as exc:
                messages.error(request, str(exc))
        else:
            messages.error(request, "Ungültige Auswahl.")
        return redirect("ustva:zuordnungen")
    liste = services.steuerschluessel_mit_zuordnung()
    return render(request, "ustva/zuordnungen.html", {
        **_nav(request, "zuordnungen"), "liste": liste, "zm_arten": ZuordnungForm.base_fields["zm_art"].choices,
        "oss_laender": ZuordnungForm.base_fields["oss_land"].choices})


@recht_erforderlich(MODUL)
def protokoll(request):
    qs = UStProtokoll.objects.select_related("benutzer", "meldung")
    aktion = request.GET.get("aktion", "")
    if aktion in UStProtokoll.Aktion.values:
        qs = qs.filter(aktion=aktion)
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "ustva/protokoll.html", {**_nav(request, "protokoll"), "page_obj": seite,
                                                    "aktion": aktion, "aktionen": UStProtokoll.Aktion.choices})


@recht_erforderlich(MODUL)
def einstellungen(request):
    einst = UStEinstellung.laden()
    form = EinstellungForm(request.POST or None, instance=einst)
    if request.method == "POST":
        _pruefe(request, "aendern")
        if form.is_valid():
            obj = form.save(commit=False)
            obj.geaendert_von = request.user
            obj.save()
            services.protokoll(None, UStProtokoll.Aktion.EINSTELLUNG,
                               f"Einstellungen gespeichert ({', '.join(form.changed_data) or 'keine Änderung'})",
                               request.user)
            messages.success(request, "Einstellungen gespeichert.")
            return redirect("ustva:einstellungen")
    return render(request, "ustva/einstellungen.html", {**_nav(request, "einstellungen"), "form": form,
                                                        "einst": einst})
