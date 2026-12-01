"""Chargen- und Seriennummernverfolgung (Feature 7): Qualitätssperre, FEFO-Reihenfolge, Rückverfolgung, Rückruf.

Die Rückverfolgung liest ausschließlich vorhandene Belege und Journale (Wareneingangspositionen,
Materialentnahmen, Fertigmeldungen, Lieferscheinpositionen, Lagerbewegungen) – es werden keine Daten verändert.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.core.events import veroeffentlichen

from .models import Charge, ChargenProtokoll, LagerFehler


# ---------------------------------------------------------------- FEFO

def fefo(qs, artikel=None, restlaufzeit=True):
    """Filtert Bestandszeilen für eine automatische Entnahme und sortiert sie nach FEFO („first expired, first
    out“): gesperrte Chargen und Chargen mit abgelaufenem MHD (bzw. – mit `restlaufzeit` – unterschrittener
    Mindest-Restlaufzeit des Artikels) entfallen; Chargen ohne MHD folgen nach FIFO (Herstell-/Anlagedatum)."""
    tage = (artikel.mindestrestlaufzeit_tage if artikel is not None and restlaufzeit else 0) or 0
    grenze = timezone.localdate() + timedelta(days=tage)
    qs = qs.exclude(charge__gesperrt=True).exclude(charge__mhd__lt=grenze)
    return qs.order_by(F("charge__mhd").asc(nulls_last=True), F("charge__herstelldatum").asc(nulls_last=True),
                       F("charge__erstellt_am").asc(nulls_last=True), "pk")


def ausgeschlossen_hinweis(qs, artikel=None):
    """Hinweistext, wenn Bestand nur wegen Sperre/MHD nicht berücksichtigt wurde (für Fehlermeldungen)."""
    gesamt = qs.filter(menge__gt=0)
    if gesamt.filter(charge__gesperrt=True).exists():
        return " (gesperrte Chargen und Chargen mit zu kurzem MHD werden nicht berücksichtigt)"
    tage = (artikel.mindestrestlaufzeit_tage if artikel is not None else 0) or 0
    if gesamt.filter(charge__mhd__lt=timezone.localdate() + timedelta(days=tage)).exists():
        return " (Chargen mit abgelaufenem bzw. zu kurzem MHD werden nicht berücksichtigt)"
    return ""


# ---------------------------------------------------------------- Sperre

def sperren(charge, grund, benutzer=None):
    """Sperrt eine Charge (Qualität). Der Bestand bleibt unverändert, Entnahmen aus dem freien Bestand sind
    danach nicht mehr möglich. Jede Sperre wird unveränderlich protokolliert."""
    grund = (grund or "").strip()
    if not grund:
        raise LagerFehler("Bitte einen Sperrgrund angeben.")
    with transaction.atomic():
        c = Charge.objects.select_for_update().get(pk=charge.pk)
        if c.gesperrt:
            raise LagerFehler(f"Charge {c.chargennummer} ist bereits gesperrt.")
        c.gesperrt, c.sperrgrund, c.gesperrt_am = True, grund[:300], timezone.now()
        c.gesperrt_von = benutzer if getattr(benutzer, "pk", None) else None
        c.save(update_fields=["gesperrt", "sperrgrund", "gesperrt_am", "gesperrt_von"])
        ChargenProtokoll.objects.create(charge=c, aktion=ChargenProtokoll.Aktion.GESPERRT, grund=grund[:300],
                                        benutzer=c.gesperrt_von)
    veroeffentlichen("charge.gesperrt", charge=c, grund=grund, benutzer=benutzer)
    return c


def entsperren(charge, grund, benutzer=None):
    grund = (grund or "").strip()
    if not grund:
        raise LagerFehler("Bitte einen Grund für die Freigabe angeben.")
    with transaction.atomic():
        c = Charge.objects.select_for_update().get(pk=charge.pk)
        if not c.gesperrt:
            raise LagerFehler(f"Charge {c.chargennummer} ist nicht gesperrt.")
        c.gesperrt, c.sperrgrund, c.gesperrt_am, c.gesperrt_von = False, "", None, None
        c.save(update_fields=["gesperrt", "sperrgrund", "gesperrt_am", "gesperrt_von"])
        ChargenProtokoll.objects.create(charge=c, aktion=ChargenProtokoll.Aktion.ENTSPERRT, grund=grund[:300],
                                        benutzer=benutzer if getattr(benutzer, "pk", None) else None)
    veroeffentlichen("charge.entsperrt", charge=c, grund=grund, benutzer=benutzer)
    return c
