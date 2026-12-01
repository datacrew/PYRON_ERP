"""Lieferantenkatalog (Feature 6): gültigen Eintrag finden, Staffelpreis ermitteln, Positionen vorbelegen.

Regeln (Defaults):
* Gültig ist ein Eintrag, wenn er aktiv ist und das Stichtagsdatum (Bestelldatum, sonst heute) in
  ``gueltig_ab``…``gueltig_bis`` liegt (leere Grenze = offen). Bei mehreren gültigen Einträgen gewinnt der mit
  dem jüngsten ``gueltig_ab``.
* Staffelpreis: höchste Staffel mit ``ab_menge`` ≤ Menge (in Bestelleinheit), sonst der Grundpreis.
* Bestellpositionen bleiben in der Lagereinheit des Artikels; der Preis wird über Preiseinheit und
  Umrechnungsfaktor auf die Lagereinheit umgerechnet.
* Nur Katalogpreise in EUR werden automatisch übernommen (Bestellungen werden in EUR geführt); bei anderer
  Währung bleibt der Einkaufspreis aus dem Artikelstamm und es erscheint ein Hinweis.
* Hauptlieferant: höchstens ein Lieferant je Artikel – das Setzen entfernt das Kennzeichen bei anderen Lieferanten.
"""
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Lieferantenartikel

BESTELLWAEHRUNG = "EUR"


def _datum(datum):
    return datum or timezone.localdate()


def gueltig_filter(datum=None, praefix=""):
    d = _datum(datum)
    return (Q(**{f"{praefix}aktiv": True})
            & (Q(**{f"{praefix}gueltig_ab__isnull": True}) | Q(**{f"{praefix}gueltig_ab__lte": d}))
            & (Q(**{f"{praefix}gueltig_bis__isnull": True}) | Q(**{f"{praefix}gueltig_bis__gte": d})))


def gueltige_eintraege(lieferant=None, datum=None):
    qs = (Lieferantenartikel.objects.filter(gueltig_filter(datum), artikel__aktiv=True)
          .select_related("artikel", "artikel__einheit", "artikel__steuersatz", "lieferant")
          .prefetch_related("staffeln"))
    if lieferant is not None:
        qs = qs.filter(lieferant=lieferant)
    return qs


def _juengster(eintraege):
    eintraege = list(eintraege)
    if not eintraege:
        return None
    return max(eintraege, key=lambda e: (e.gueltig_ab or date.min, e.pk))


def eintrag_fuer(lieferant, artikel, datum=None):
    """Gültiger Katalogeintrag für Lieferant und Artikel am Stichtag oder ``None``."""
    if not lieferant or not artikel:
        return None
    return _juengster(Lieferantenartikel.objects.filter(gueltig_filter(datum), lieferant=lieferant, artikel=artikel)
                      .select_related("artikel", "artikel__einheit", "lieferant").prefetch_related("staffeln"))


def hauptlieferant(artikel, datum=None):
    """Lieferant mit gültigem Hauptlieferanten-Eintrag für den Artikel oder ``None``."""
    e = _juengster(Lieferantenartikel.objects.filter(gueltig_filter(datum), artikel=artikel, hauptlieferant=True)
                   .select_related("lieferant"))
    return e.lieferant if e else None


def hauptlieferant_setzen(eintrag):
    """Entfernt das Hauptlieferanten-Kennzeichen bei anderen Lieferanten desselben Artikels."""
    if eintrag.hauptlieferant:
        (Lieferantenartikel.objects.filter(artikel_id=eintrag.artikel_id, hauptlieferant=True)
         .exclude(lieferant_id=eintrag.lieferant_id).update(hauptlieferant=False))


def ueberschneidung(eintrag):
    """Anderer Eintrag desselben Lieferanten/Artikels mit überlappendem Gültigkeitszeitraum oder ``None``."""
    qs = Lieferantenartikel.objects.filter(lieferant_id=eintrag.lieferant_id, artikel_id=eintrag.artikel_id)
    if eintrag.pk:
        qs = qs.exclude(pk=eintrag.pk)
    if eintrag.gueltig_bis:
        qs = qs.filter(Q(gueltig_ab__isnull=True) | Q(gueltig_ab__lte=eintrag.gueltig_bis))
    if eintrag.gueltig_ab:
        qs = qs.filter(Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=eintrag.gueltig_ab))
    return qs.first()


def _zahl(d):
    return format(d.normalize(), "f") if d == d.to_integral() else format(d, "f").rstrip("0").rstrip(".")


def vorschlag(eintrag, menge=None, datum=None):
    """Werte für eine Bestellposition aus dem Katalogeintrag (Menge in Lagereinheit).

    Ohne Menge wird die Mindestmenge (aufgerundet auf die Verpackungseinheit) vorgeschlagen.
    """
    a = eintrag.artikel
    hinweise = []
    mindest = eintrag.in_lagereinheit(eintrag.mindestmenge) if eintrag.mindestmenge else Decimal(0)
    ve = eintrag.in_lagereinheit(eintrag.verpackungseinheit) if eintrag.verpackungseinheit else Decimal(0)
    vorschlagsmenge = menge_runden(eintrag, max(mindest, ve, Decimal(0)) or Decimal(1))
    menge = Decimal(menge) if menge not in (None, "") else vorschlagsmenge
    einheit = a.einheit.code
    if mindest and menge < mindest:
        hinweise.append(f"Mindestbestellmenge {_zahl(mindest)} {einheit} unterschritten.")
    if ve and menge % ve:
        hinweise.append(f"Bestellung in Vielfachen von {_zahl(ve)} {einheit} (Verpackungseinheit); "
                        f"Vorschlag: {_zahl(menge_runden(eintrag, menge))} {einheit}.")
    if eintrag.waehrung != BESTELLWAEHRUNG:
        preis = a.einkaufspreis
        hinweise.append(f"Katalogpreis in {eintrag.waehrung} – nicht automatisch übernommen, "
                        f"Einkaufspreis aus dem Artikelstamm eingesetzt.")
    else:
        preis = eintrag.preis_je_lagereinheit(menge)
    if eintrag.bestelleinheit and eintrag.umrechnungsfaktor != 1:
        hinweise.append(f"Lieferant liefert in {eintrag.bestelleinheit} "
                        f"(1 {eintrag.bestelleinheit} = {_zahl(eintrag.umrechnungsfaktor)} {einheit}).")
    # Liefertermin-Vorschlag immer ab heute (nicht ab Bestelldatum), da erst jetzt bestellt wird
    termin = timezone.localdate() + timedelta(days=eintrag.lieferzeit_tage) if eintrag.lieferzeit_tage else None
    return {
        "eintrag": eintrag.pk, "artikel": a.pk, "artikelnummer": a.artikelnummer,
        "artikel_bezeichnung": a.bezeichnung,
        "lieferanten_artikelnummer": eintrag.lieferanten_artikelnummer,
        "bezeichnung": eintrag.lieferanten_bezeichnung or a.bezeichnung,
        "einheit": einheit, "menge": menge, "vorschlagsmenge": vorschlagsmenge, "einzelpreis": preis,
        "waehrung": eintrag.waehrung, "steuersatz": a.steuersatz.satz,
        "mindestmenge": mindest, "verpackungseinheit": ve, "lieferzeit_tage": eintrag.lieferzeit_tage,
        "liefertermin": termin, "hauptlieferant": eintrag.hauptlieferant, "hinweise": hinweise,
    }


def menge_runden(eintrag, menge):
    """Rundet eine Menge (Lagereinheit) auf ein Vielfaches der Verpackungseinheit auf."""
    if not eintrag.verpackungseinheit:
        return menge
    ve = eintrag.in_lagereinheit(eintrag.verpackungseinheit)
    return (Decimal(menge) / ve).to_integral_value(ROUND_CEILING) * ve


def position_vorbelegen(pos, datum=None):
    """Füllt leere Felder einer (neuen) Bestellposition aus dem Katalog des Bestell-Lieferanten.

    Gibt den verwendeten Katalogeintrag zurück (oder ``None``). Vorhandene Werte werden nie überschrieben.
    """
    b = pos.bestellung
    eintrag = eintrag_fuer(b.lieferant, pos.artikel, datum or b.datum)
    if eintrag is None:
        return None
    pos.lieferanten_artikelnummer = pos.lieferanten_artikelnummer or eintrag.lieferanten_artikelnummer
    pos.bezeichnung = pos.bezeichnung or eintrag.lieferanten_bezeichnung
    if pos.einzelpreis in (None, "") and eintrag.waehrung == BESTELLWAEHRUNG:
        pos.einzelpreis = eintrag.preis_je_lagereinheit(pos.menge or 0)
    if not pos.liefertermin and not b.liefertermin and eintrag.lieferzeit_tage:
        pos.liefertermin = timezone.localdate() + timedelta(days=eintrag.lieferzeit_tage)
    return eintrag


@transaction.atomic
def staffeln_setzen(eintrag, staffeln):
    """Ersetzt die Preisstaffeln eines Eintrags: ``staffeln`` = [(ab_menge, preis)]."""
    eintrag.staffeln.all().delete()
    for ab, preis in sorted(staffeln):
        eintrag.staffeln.create(ab_menge=ab, preis=preis)


def aus_bestand_uebernehmen(Lieferantenartikel, ArtikelLager, BestellPosition):
    """Erstbefüllung aus vorhandenen Daten (Migration und Demodaten; Modelle als Parameter, damit auch die
    historischen Modelle einer Datenmigration verwendet werden können).

    1. Je Artikel mit bevorzugtem Lieferanten (Lagerdaten) ein Hauptlieferanten-Eintrag mit Einkaufspreis aus dem
       Artikelstamm und Lieferzeit = Wiederbeschaffungszeit.
    2. Je weiterem Lieferant/Artikel-Paar aus nicht stornierten Bestellungen ein Eintrag mit dem zuletzt
       bestellten Einzelpreis.
    In beiden Fällen wird die zuletzt verwendete Lieferanten-Artikelnummer übernommen. Vorhandene Einträge bleiben
    unverändert. Gibt die Anzahl neu angelegter Einträge zurück.
    """
    vorhanden = set(Lieferantenartikel.objects.values_list("lieferant_id", "artikel_id"))
    letzte = {}
    for p in (BestellPosition.objects.exclude(bestellung__status="STORNIERT")
              .order_by("bestellung__datum", "bestellung_id", "pk")
              .values("bestellung__lieferant_id", "artikel_id", "lieferanten_artikelnummer", "einzelpreis")):
        schluessel = (p["bestellung__lieferant_id"], p["artikel_id"])
        alt = letzte.get(schluessel, {})
        letzte[schluessel] = {"nr": p["lieferanten_artikelnummer"] or alt.get("nr", ""), "preis": p["einzelpreis"]}
    neu = []
    for ld in (ArtikelLager.objects.filter(bevorzugter_lieferant__isnull=False).select_related("artikel")):
        schluessel = (ld.bevorzugter_lieferant_id, ld.artikel_id)
        if schluessel in vorhanden:
            continue
        vorhanden.add(schluessel)
        neu.append(Lieferantenartikel(
            lieferant_id=schluessel[0], artikel_id=schluessel[1], einkaufspreis=ld.artikel.einkaufspreis,
            lieferzeit_tage=ld.wiederbeschaffungszeit_tage or 0, hauptlieferant=True,
            lieferanten_artikelnummer=letzte.get(schluessel, {}).get("nr", "")[:50],
            bemerkung="Übernommen aus Lagerdaten (bevorzugter Lieferant)"))
    for schluessel, werte in letzte.items():
        if schluessel in vorhanden:
            continue
        vorhanden.add(schluessel)
        neu.append(Lieferantenartikel(
            lieferant_id=schluessel[0], artikel_id=schluessel[1], einkaufspreis=werte["preis"] or 0,
            lieferanten_artikelnummer=werte["nr"][:50], bemerkung="Übernommen aus Bestellungen (letzter Preis)"))
    Lieferantenartikel.objects.bulk_create(neu)
    return len(neu)
