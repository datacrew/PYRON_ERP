"""Startseite mit persönlichem Dashboard, Einzel-Endpoint je Widget und Anpassen-Seiten (Feature 14)."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET

from . import onboarding
from . import widgets as W
from .models import DashboardLayout
from .permissions import hat_recht, recht_erforderlich


@login_required
def dashboard(request):
    """Startseite nach der Anmeldung: wirksames Layout (persönlich → Rolle → Standard) mit allen berechtigten
    Widgets. Widgets mit ``nachladen`` (Diagramme, Hinweise) werden erst im Browser über ihren Endpoint geladen."""
    eintraege, quelle, _ = W.layout_laden(request.user)
    kontext = W.WidgetKontext(request, request.user, neu=request.GET.get("neu") == "1")
    karten = [W.rendern(kontext, e, inhalt=not e["widget"].nachladen) for e in W.sichtbar(request.user, eintraege)]
    # Einführung (Feature 16): solange offen, automatisch als erste Karte – auch ohne Eintrag im Layout
    if not any(c["code"] == "einfuehrung" for c in karten) and onboarding.anzeigen(request.user):
        karten.insert(0, W.rendern(kontext, {"code": "einfuehrung", "groesse": "gross",
                                             "widget": W.holen("einfuehrung")}))
    daten = {c["code"]: c["daten"] for c in karten}
    return render(request, "core/dashboard.html", {
        "karten": karten, "quelle": quelle,
        "hat_diagramm": any(c["widget"].typ == "diagramm" for c in karten),
        # bisherige Kontextschlüssel der Startseite (Kompatibilität)
        "kennzahlen": daten.get("kennzahlen", {}).get("kennzahlen", {}),
        "stand": daten.get("kennzahlen", {}).get("stand"),
        "favoriten": daten.get("favoriten", {}).get("favoriten", []),
        "kacheln": daten.get("module", {}).get("kacheln", []),
    })


@require_GET
@login_required
def dashboard_widget(request, code):
    """Ein einzelnes Widget als HTML-Fragment (Nachladen/Aktualisieren). Ohne Recht: 403."""
    w = W.holen(code)
    if w is None:
        raise Http404("Unbekanntes Widget.")
    if not w.erlaubt(request.user):
        raise PermissionDenied
    groesse = request.GET.get("groesse") if request.GET.get("groesse") in W.GROESSEN else w.groesse
    kontext = W.WidgetKontext(request, request.user, neu=request.GET.get("neu") == "1")
    ergebnis = W.rendern(kontext, {"code": code, "groesse": groesse, "widget": w})
    return HttpResponse(ergebnis["html"], status=200)


# ------------------------------------------------------------------ Editor (persönlich und Rollen-Standard)

def _aus_post(request, erlaubt):
    """Aktuelle Liste aus dem Formular (Reihenfolge + Größen) – nur erlaubte Codes."""
    codes = [c for c in request.POST.get("reihenfolge", "").split(",") if c]
    return W.normalisieren([{"code": c, "groesse": request.POST.get(f"groesse_{c}", "")} for c in codes
                            if c in erlaubt])


def _bearbeiten(request, liste, erlaubt):
    """Wendet die Editor-Aktion an. Rückgabe: (neue Liste, Meldung) – Liste ``None`` bedeutet Zurücksetzen."""
    aktion, _, code = request.POST.get("aktion", "speichern").partition(":")
    if aktion == "zuruecksetzen":
        return None, "Das Dashboard wurde auf den Standard zurückgesetzt."
    codes = [e["code"] for e in liste]
    if aktion in ("hoch", "runter") and code in codes:
        i = codes.index(code)
        j = i - 1 if aktion == "hoch" else i + 1
        if 0 <= j < len(liste):
            liste[i], liste[j] = liste[j], liste[i]
        return liste, ""
    if aktion == "entfernen":
        return [e for e in liste if e["code"] != code], "Widget entfernt."
    if aktion == "hinzufuegen":
        neu = request.POST.get("neu_code")
        if neu in erlaubt and neu not in codes:
            liste.append({"code": neu, "groesse": request.POST.get("neu_groesse", "")})
            return W.normalisieren(liste), "Widget hinzugefügt."
        return liste, ""
    return liste, "Dashboard gespeichert."


def _editor_kontext(liste, auswahl):
    registry = W.alle()
    enthalten = {e["code"] for e in liste}
    from .models import Modul

    modulnamen = dict(Modul.objects.values_list("code", "name"))
    return {"eintraege": [{**e, "widget": registry[e["code"]]} for e in liste],
            "verfuegbar": [w for w in auswahl if w.code not in enthalten],
            "groessen": W.GROESSEN, "typen": W.TYPEN, "modulnamen": modulnamen, "max_widgets": W.MAX_WIDGETS}


@login_required
def dashboard_anpassen(request):
    """Persönliches Dashboard bearbeiten: hinzufügen, entfernen, anordnen, Größe, zurücksetzen."""
    user = request.user
    auswahl = W.verfuegbare(user)
    erlaubt = {w.code for w in auswahl}
    eintraege, quelle, eigenes = W.layout_laden(user)
    if request.method == "POST":
        liste, meldung = _bearbeiten(request, _aus_post(request, erlaubt), erlaubt)
        with transaction.atomic():
            if liste is None:
                DashboardLayout.objects.filter(benutzer=user).delete()
            else:
                # nicht (mehr) berechtigte Widgets bleiben gespeichert, falls das Recht zurückkommt
                verborgen = [e for e in (eigenes.widgets if eigenes else []) if e.get("code") not in erlaubt]
                DashboardLayout.objects.update_or_create(
                    benutzer=user, defaults={"widgets": W.normalisieren(liste + verborgen), "geaendert_von": user})
        if meldung:
            messages.success(request, meldung)
        return redirect("core:dashboard_anpassen")
    liste = [e for e in eintraege if e["code"] in erlaubt]
    return render(request, "core/dashboard_anpassen.html", {
        **_editor_kontext(liste, auswahl), "quelle": quelle, "persoenlich": True,
        "titel": "Dashboard anpassen", "darf_aendern": True})


# ------------------------------------------------------------------ Verwaltung: Rollen-Standards

@recht_erforderlich("verwaltung")
def dashboard_standards(request):
    gruppen = Group.objects.select_related("dashboard_layout").order_by("name")
    registry = W.alle()
    zeilen = [{"gruppe": g, "layout": getattr(g, "dashboard_layout", None),
               "titel": [registry[e["code"]].titel for e in W.normalisieren(
                   getattr(getattr(g, "dashboard_layout", None), "widgets", []))]} for g in gruppen]
    return render(request, "core/dashboard_standards.html", {
        "zeilen": zeilen, "fallback": [registry[c].titel for c, _ in W.FALLBACK if c in registry],
        "darf_aendern": hat_recht(request.user, "verwaltung", "aendern")})


@recht_erforderlich("verwaltung")
def dashboard_standard(request, pk):
    """Rollen-Standard einer Gruppe bearbeiten (alle Widgets wählbar; angezeigt wird je Benutzer nur Berechtigtes)."""
    gruppe = get_object_or_404(Group, pk=pk)
    layout = DashboardLayout.objects.filter(gruppe=gruppe).first()
    auswahl = sorted(W.alle().values(), key=lambda w: (w.modul, w.titel))
    erlaubt = {w.code for w in auswahl}
    darf = hat_recht(request.user, "verwaltung", "aendern")
    if request.method == "POST":
        if not darf:
            raise PermissionDenied
        liste, meldung = _bearbeiten(request, _aus_post(request, erlaubt), erlaubt)
        if liste is None:
            DashboardLayout.objects.filter(gruppe=gruppe).delete()
            meldung = f"Der Rollen-Standard für „{gruppe.name}\u201c wurde entfernt."
        else:
            DashboardLayout.objects.update_or_create(gruppe=gruppe, defaults={"widgets": liste,
                                                                              "geaendert_von": request.user})
        if meldung:
            messages.success(request, meldung)
        return redirect("core:dashboard_standard", pk=gruppe.pk)
    liste = W.normalisieren(layout.widgets) if layout else []
    return render(request, "core/dashboard_anpassen.html", {
        **_editor_kontext(liste, auswahl), "gruppe": gruppe, "layout": layout, "persoenlich": False,
        "titel": f"Rollen-Standard: {gruppe.name}", "darf_aendern": darf})
