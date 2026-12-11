"""Oberfläche der Inventur (Feature B2): Liste, Anlage, Detail mit Zählaufträgen, mobile Scan-Zählung,
Bewertungsliste und Inventurprotokoll. Rechte: lesen / anlegen / aendern (zählen) / freigeben / loeschen (Storno)."""
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, F, Q
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich
from apps.stammdaten.models import Artikel

from . import inventur as I
from .forms import InventurNeuForm
from .models import Inventur, InventurPosition, LagerFehler, Lagerort, Lagerplatz, Zaehlauftrag

M = "lager"
S = Inventur.Status


def _rechte(user):
    return {"darf_anlegen": hat_recht(user, M, "anlegen"), "darf_zaehlen": hat_recht(user, M, "aendern"),
            "darf_freigeben": hat_recht(user, M, "freigeben"), "darf_stornieren": hat_recht(user, M, "loeschen")}


def _soll_sichtbar(inv, rechte):
    """Blindzählung: Buchbestand während der Zählung nur für Freigeber sichtbar."""
    return not (inv.blindzaehlung and inv.status == S.OFFEN) or rechte["darf_freigeben"]


@recht_erforderlich(M)
def inventur_liste(request):
    f = request.GET
    qs = Inventur.objects.select_related("lagerort").annotate(
        anzahl=Count("positionen"), gezaehlt=Count("positionen", filter=Q(positionen__istmenge__isnull=False)),
        zweit_offen=Count("positionen", filter=Q(positionen__zweitzaehlung_noetig=True,
                                                 positionen__zaehlung2__isnull=True)))
    if f.get("status"):
        qs = qs.filter(status=f["status"])
    if f.get("art"):
        qs = qs.filter(art=f["art"])
    if f.get("lagerort", "").isdigit():
        qs = qs.filter(lagerort_id=int(f["lagerort"]))
    if f.get("q"):
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(bezeichnung__icontains=f["q"]))
    seite = Paginator(qs.order_by("-stichtag", "-pk"), 25).get_page(f.get("page"))
    return render(request, "lager/inventur_liste.html", {
        "page_obj": seite, "f": f, "stati": S.choices, "arten": Inventur.Art.choices,
        "lagerorte": Lagerort.objects.filter(aktiv=True),
        "form": InventurNeuForm() if hat_recht(request.user, M, "anlegen") else None,
    })


@recht_erforderlich(M, "anlegen")
def inventur_neu(request):
    form = InventurNeuForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            inv = I.anlegen(d["lagerort"], d["stichtag"], d["bezeichnung"], request.user, art=d["art"],
                            zone=d["zone"], artikel_praefix=d["artikel_praefix"], verfahren=d["verfahren"],
                            blindzaehlung=d["blindzaehlung"], zweitzaehlung=d["zweitzaehlung"],
                            toleranz_prozent=d["toleranz_prozent"] or 0,
                            zweitzaehlung_anderer_zaehler=d["zweitzaehlung_anderer_zaehler"],
                            auftraege_je_zone=d["auftraege_je_zone"])
        except LagerFehler as exc:
            messages.error(request, str(exc))
            return redirect("lager:inventur_liste")
        messages.success(request, f"{inv} mit {inv.positionen.count()} Zählpositionen angelegt.")
        return redirect("lager:inventur", inv.pk)
    for feld, fehler in form.errors.items():
        messages.error(request, f"{form.fields[feld].label if feld in form.fields else ''}: {' '.join(fehler)}")
    return redirect("lager:inventur_liste")


@recht_erforderlich(M)
def inventur(request, pk):
    inv = get_object_or_404(Inventur.objects.select_related(
        "lagerort", "erstellt_von", "abgeschlossen_von", "gebucht_von", "storniert_von"), pk=pk)
    rechte = _rechte(request.user)
    f = request.GET
    qs = inv.positionen.select_related("artikel__einheit", "lagerplatz", "charge", "zaehlauftrag")
    if f.get("auftrag", "").isdigit():
        qs = qs.filter(zaehlauftrag_id=int(f["auftrag"]))
    if f.get("filter") == "offen":
        qs = qs.filter(I.OFFENE_ZAEHLUNG)
    elif f.get("filter") == "zweit":
        qs = qs.filter(zweitzaehlung_noetig=True)
    elif f.get("filter") == "abweichung" and _soll_sichtbar(inv, rechte):
        qs = qs.filter(istmenge__isnull=False).exclude(istmenge=Coalesce(F("soll_bei_zaehlung"), F("sollmenge")))
    if f.get("q"):
        qs = qs.filter(Q(artikel__artikelnummer__icontains=f["q"]) | Q(artikel__bezeichnung__icontains=f["q"])
                       | Q(lagerplatz__code__icontains=f["q"]) | Q(charge__chargennummer__icontains=f["q"]))
    offen = inv.status == S.OFFEN
    if request.method == "POST":
        if not offen or not rechte["darf_zaehlen"]:
            raise PermissionDenied("Zählen ist nicht möglich bzw. nicht erlaubt.")
        anzahl, fehler = 0, []
        for pos in inv.positionen.filter(pk__in=[int(k[6:]) for k in request.POST if k.startswith("menge_")
                                                 and k[6:].isdigit()]).select_related("artikel"):
            wert = request.POST.get(f"menge_{pos.pk}", "").strip()
            alt = request.POST.get(f"alt_{pos.pk}", "").strip()
            if wert == "" or wert == alt:
                continue
            try:
                I.zaehlen(pos, wert, request.user)
                anzahl += 1
            except LagerFehler as exc:
                fehler.append(f"{pos.artikel.artikelnummer}: {exc}")
        for text in fehler:
            messages.error(request, text)
        messages.success(request, f"{anzahl} Zählung(en) gespeichert.")
        return redirect(request.get_full_path())
    auftraege = inv.auftraege.select_related("zugewiesen_an").annotate(
        anzahl=Count("positionen"), offen=Count("positionen", filter=I.offene_zaehlung_q("positionen__")))
    seite = Paginator(qs, 100).get_page(f.get("page"))
    benutzer = get_user_model().objects.filter(is_active=True).order_by("username") if (
        offen and rechte["darf_anlegen"]) else []
    return render(request, "lager/inventur.html", {
        "inventur": inv, "page_obj": seite, "auftraege": auftraege, "offen": offen, "f": f, "benutzer": benutzer,
        "soll_sichtbar": _soll_sichtbar(inv, rechte), **rechte,
    })


@require_POST
@recht_erforderlich(M)
def inventur_aktion(request, pk):
    """Statuswechsel: Zählauftrag abschließen/zuweisen, Zählung abschließen, Freigeben, Zurückweisen, Stornieren."""
    inv = get_object_or_404(Inventur, pk=pk)
    aktion = request.POST.get("aktion", "")
    benoetigt = {"auftrag_abschliessen": "aendern", "abschliessen": "aendern", "zuweisen": "anlegen",
                 "freigeben": "freigeben", "zurueckweisen": "freigeben", "stornieren": "loeschen"}
    if aktion not in benoetigt:
        messages.error(request, "Unbekannte Aktion.")
        return redirect("lager:inventur", pk)
    if not hat_recht(request.user, M, benoetigt[aktion]):
        raise PermissionDenied(f"Kein Recht „{benoetigt[aktion]}“ im Modul „{M}“.")
    grund = request.POST.get("grund", "")
    try:
        if aktion in ("auftrag_abschliessen", "zuweisen"):
            auftrag = get_object_or_404(Zaehlauftrag, pk=request.POST.get("auftrag") or 0, inventur=inv)
            if aktion == "zuweisen":
                if inv.status != S.OFFEN:
                    raise LagerFehler(f"{inv} ist nicht in Zählung.")
                uid = request.POST.get("benutzer", "")
                auftrag.zugewiesen_an = get_user_model().objects.filter(pk=uid).first() if uid.isdigit() else None
                auftrag.save(update_fields=["zugewiesen_an"])
                messages.success(request, f"Zählperson für {auftrag} gespeichert.")
            else:
                I.auftrag_abschliessen(auftrag, request.user)
                messages.success(request, f"Zählauftrag {auftrag} abgeschlossen.")
        elif aktion == "abschliessen":
            I.zaehlung_abschliessen(inv, request.user)
            messages.success(request, f"Zählung von {inv} abgeschlossen – bereit zur Freigabe.")
        elif aktion == "freigeben":
            anzahl = I.freigeben(inv, request.user)
            messages.success(request, f"{inv} freigegeben und gebucht – {anzahl} Korrekturbuchung(en).")
        elif aktion == "zurueckweisen":
            I.zurueckweisen(inv, request.user, grund)
            messages.success(request, f"{inv} zur Nachzählung zurückgegeben.")
        else:
            I.stornieren(inv, request.user, grund)
            messages.success(request, f"{inv} storniert.")
    except LagerFehler as exc:
        messages.error(request, str(exc))
    return redirect("lager:inventur", pk)


def _zaehl_url(inv, **param):
    param = {k: v for k, v in param.items() if v not in (None, "")}
    return reverse("lager:inventur_zaehlen", args=[inv.pk]) + (f"?{urlencode(param)}" if param else "")


@recht_erforderlich(M, "aendern")
def inventur_zaehlen(request, pk):
    """Mobile Zählung mit Barcode-Scanner (Tastatur-Wedge): Lagerplatz, Zähletikett, Charge/Seriennummer oder Artikel
    scannen, Menge erfassen. Seriennummern werden mit dem Scan als 1 gezählt."""
    inv = get_object_or_404(Inventur.objects.select_related("lagerort"), pk=pk)
    rechte = _rechte(request.user)
    q = request.POST if request.method == "POST" else request.GET
    platz = None
    if str(q.get("platz", "")).isdigit():
        platz = Lagerplatz.objects.filter(pk=int(q["platz"]), lagerort_id=inv.lagerort_id).first()
    auftrag = q.get("auftrag", "") if str(q.get("auftrag", "")).isdigit() else ""
    if request.method == "POST":
        aktion = q.get("aktion", "scan")
        ziel = {"platz": platz.pk if platz else "", "auftrag": auftrag}
        try:
            if aktion == "scan":
                ziel.update(_scan(request, inv, platz))
            elif aktion == "zaehlen":
                pos = get_object_or_404(InventurPosition, pk=q.get("position") or 0, inventur=inv)
                pos = I.zaehlen(pos, q.get("menge"), request.user, addieren=q.get("modus") == "addieren")
                messages.success(request, _gezaehlt_text(pos))
            elif aktion == "nachtrag":
                artikel = get_object_or_404(Artikel, pk=q.get("artikel") or 0)
                pos = I.nachtragen(inv, artikel, platz, q.get("charge", ""), request.user)
                messages.info(request, f"Position {pos.artikel.artikelnummer} nachgetragen – bitte Menge zählen.")
                ziel["position"] = pos.pk
        except LagerFehler as exc:
            messages.error(request, str(exc))
            if aktion == "zaehlen":
                ziel["position"] = q.get("position")
        return redirect(_zaehl_url(inv, **ziel))
    position = None
    if str(q.get("position", "")).isdigit():
        position = inv.positionen.select_related("artikel__einheit", "lagerplatz", "charge").filter(
            pk=int(q["position"])).first()
    offen_qs = inv.positionen.filter(I.OFFENE_ZAEHLUNG).select_related("artikel__einheit", "lagerplatz", "charge")
    if platz:
        offen_qs = offen_qs.filter(lagerplatz=platz)
    if auftrag:
        offen_qs = offen_qs.filter(zaehlauftrag_id=int(auftrag))
    auswahl = []
    if q.get("auswahl"):
        ids = [int(x) for x in q["auswahl"].split(",") if x.isdigit()][:30]
        auswahl = list(inv.positionen.select_related("artikel__einheit", "lagerplatz", "charge").filter(pk__in=ids))
    nachtrag_artikel = None
    if str(q.get("nachtrag", "")).isdigit():
        nachtrag_artikel = Artikel.objects.filter(pk=int(q["nachtrag"])).first()
    return render(request, "lager/inventur_zaehlen.html", {
        "inventur": inv, "platz": platz, "auftrag": auftrag, "position": position, "auswahl": auswahl,
        "offen_positionen": offen_qs[:50], "offen_anzahl": offen_qs.count(), "offen": inv.status == S.OFFEN,
        "nachtrag_artikel": nachtrag_artikel, "nachtrag_charge": q.get("charge", ""),
        "auftraege": inv.auftraege.all(), "soll_sichtbar": _soll_sichtbar(inv, rechte),
    })


def _gezaehlt_text(pos):
    nr = 2 if pos.zaehlung2 is not None else 1
    text = f"{pos.artikel.artikelnummer}{' ' + pos.charge.chargennummer if pos.charge_id else ''}: " \
           f"{pos.istmenge.normalize():f} gezählt ({nr}. Zählung)."
    if pos.zweitzaehlung_noetig and pos.zaehlung2 is None:
        text += " Zweitzählung erforderlich."
    return text


def _scan(request, inv, platz):
    """Wertet einen Scan aus und liefert Parameter für die Weiterleitung."""
    r = I.scan_aufloesen(inv, request.POST.get("code"), platz)
    if r["typ"] == "lagerplatz":
        messages.info(request, f"Lagerplatz {r['lagerplatz'].code}: {len(r['positionen'])} Position(en).")
        return {"platz": r["lagerplatz"].pk}
    positionen = r["positionen"]
    if len(positionen) == 1:
        pos = positionen[0]
        if pos.artikel.seriennummernpflicht and r["typ"] in ("charge", "position") and pos.charge_id:
            pos = I.zaehlen(pos, 1, request.user)
            messages.success(request, _gezaehlt_text(pos))
            return {}
        return {"position": pos.pk}
    if len(positionen) > 1:
        messages.info(request, "Mehrere Positionen gefunden – bitte auswählen.")
        return {"auswahl": ",".join(str(p.pk) for p in positionen)}
    if r["artikel"] is not None:
        messages.warning(request, f"{r['artikel'].artikelnummer} ist in der Zählliste "
                                  f"{'auf diesem Platz ' if platz else ''}nicht enthalten.")
        return {"nachtrag": r["artikel"].pk, "charge": r["charge"].chargennummer if r["charge"] else ""}
    raise LagerFehler("Keine passende Position gefunden.")


@recht_erforderlich(M)
def inventur_bewertung(request, pk):
    inv = get_object_or_404(Inventur.objects.select_related("lagerort"), pk=pk)
    if not _soll_sichtbar(inv, _rechte(request.user)):
        raise PermissionDenied("Während einer Blindzählung ist die Bewertung nur für Freigeber sichtbar.")
    daten = I.bewertung(inv)
    if request.GET.get("format") == "csv":
        antwort = HttpResponse(I.bewertung_csv(daten), content_type="text/csv; charset=utf-8")
        antwort["Content-Disposition"] = f'attachment; filename="Inventurbewertung-{inv.nummer}.csv"'
        return antwort
    return render(request, "lager/inventur_bewertung.html", daten)


@recht_erforderlich(M)
def inventur_protokoll(request, pk):
    inv = get_object_or_404(Inventur.objects.select_related("lagerort"), pk=pk)
    blind = not _soll_sichtbar(inv, _rechte(request.user))
    if request.GET.get("format") == "csv":
        if blind:
            raise PermissionDenied("Während einer Blindzählung ist der Protokollexport nur für Freigeber möglich.")
        antwort = HttpResponse(I.protokoll_csv(inv), content_type="text/csv; charset=utf-8")
        antwort["Content-Disposition"] = f'attachment; filename="Inventurprotokoll-{inv.nummer}.csv"'
        return antwort
    qs = inv.protokoll.select_related("benutzer", "position__artikel", "position__lagerplatz", "position__charge")
    return render(request, "lager/inventur_protokoll.html", {
        "inventur": inv, "page_obj": Paginator(qs, 100).get_page(request.GET.get("page")), "blind": blind})
