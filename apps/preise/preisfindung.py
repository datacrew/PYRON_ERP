"""Preisfindung Verkauf (P5 E5) – eine Stelle für Angebot, Auftrag, Belegpositionen und Preisauskunft.

Reihenfolge PREIS (die erste Ebene mit Treffer gewinnt; je Ebene gilt die höchste erreichte Staffel „ab Menge“
und nur, was am Stichtag (Belegdatum) gültig und aktiv ist):

1. Kundenpreis des Kunden (Vertrieb → Kundenpreise, Kunde gesetzt)
2. Preisliste des Kunden
3. Preisliste der Kundengruppe des Kunden
4. Preisliste für alle Kunden (ohne Kunde/Kundengruppe)
5. Allgemeine Staffel (Kundenpreis ohne Kunde)
6. Listenpreis des Artikels (Artikelstamm „Verkaufspreis“)

Gibt es auf den Ebenen 2–4 mehrere gültige Preislisten mit dem Artikel, gewinnt die kleinere Priorität, danach
die neuere Liste.

Reihenfolge RABATT (nicht kumuliert – es gilt genau ein Rabatt):

* Stammt der Preis aus einem Kundenpreis (Ebene 1 oder 5), gilt dessen Rabatt %; die Rabattmatrix wird nicht
  angewendet (Kundenpreise sind vereinbarte Endkonditionen).
* Stammt der Preis aus einer Nettopreisliste („Rabattmatrix anwenden“ aus), gibt es keinen Rabatt.
* Sonst gilt die spezifischste Regel der Rabattmatrix:
  Kunde × Artikel → Kunde × Artikelgruppe → Kunde × alle → Kundengruppe × Artikel → Kundengruppe × Artikelgruppe
  → Kundengruppe × alle → alle × Artikel → alle × Artikelgruppe. Innerhalb einer Zelle gewinnt die höchste
  erreichte Staffel, danach die zuletzt gültig gewordene Regel.

Die Funktion braucht unabhängig von der Datenmenge höchstens fünf Datenbankabfragen.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

NULL = Decimal("0")


@dataclass
class Preisergebnis:
    preis: Decimal
    rabatt_prozent: Decimal
    herkunft: str
    preis_quelle: str          # KUNDENPREIS_KUNDE | PREISLISTE_KUNDE | PREISLISTE_GRUPPE | PREISLISTE_ALLE | STAFFEL | LISTENPREIS
    rabatt_quelle: str = ""
    kundengruppe: object = None
    artikelgruppe: object = None
    details: dict = field(default_factory=dict)

    def als_tupel(self):
        return self.preis, self.rabatt_prozent


def _d(wert):
    return wert if isinstance(wert, Decimal) else Decimal(str(wert or 0))


def _menge_text(m):
    m = _d(m).normalize()
    return f"{m:f}".replace(".", ",")


def _gueltig(datum, prefix=""):
    return ((Q(**{f"{prefix}gueltig_ab__isnull": True}) | Q(**{f"{prefix}gueltig_ab__lte": datum}))
            & (Q(**{f"{prefix}gueltig_bis__isnull": True}) | Q(**{f"{prefix}gueltig_bis__gte": datum})))


def _gruppen(partner, artikel):
    from .models import ArtikelgruppeZuordnung, KundengruppeZuordnung

    kg = None
    if partner is not None and partner.pk:
        z = KundengruppeZuordnung.objects.select_related("gruppe").filter(partner=partner).first()
        kg = z.gruppe if z else None
    z = ArtikelgruppeZuordnung.objects.select_related("gruppe").filter(artikel=artikel).first()
    return kg, (z.gruppe if z else None)


def _kundenpreise(partner, artikel, menge, datum):
    from apps.vertrieb.models import Kundenpreis

    qs = Kundenpreis.objects.filter(artikel=artikel, ab_menge__lte=menge).filter(_gueltig(datum))
    qs = qs.filter(Q(partner=partner) | Q(partner__isnull=True)) if partner is not None and partner.pk \
        else qs.filter(partner__isnull=True)
    kunde = allgemein = None
    for kp in qs.order_by("-ab_menge", "-pk"):
        if kp.partner_id and kunde is None:
            kunde = kp
        elif not kp.partner_id and allgemein is None:
            allgemein = kp
    return kunde, allgemein


def _preislisten(partner, kg, artikel, menge, datum):
    """{Ebene: Preislistenposition} der jeweils gewinnenden Liste."""
    from .models import Preislistenposition

    ebene_q = Q(preisliste__partner__isnull=True, preisliste__kundengruppe__isnull=True)
    if partner is not None and partner.pk:
        ebene_q |= Q(preisliste__partner=partner)
    if kg is not None:
        ebene_q |= Q(preisliste__kundengruppe=kg)
    qs = (Preislistenposition.objects.select_related("preisliste", "preisliste__partner",
                                                     "preisliste__kundengruppe")
          .filter(artikel=artikel, ab_menge__lte=menge, preisliste__aktiv=True)
          .filter(_gueltig(datum, "preisliste__")).filter(ebene_q))
    kandidaten = sorted(qs, key=lambda p: (p.preisliste.prioritaet,
                                           -(p.preisliste.gueltig_ab.toordinal() if p.preisliste.gueltig_ab else 0),
                                           -p.preisliste_id, -p.ab_menge))
    treffer = {}
    for p in kandidaten:
        pl = p.preisliste
        ebene = "PREISLISTE_KUNDE" if pl.partner_id else "PREISLISTE_GRUPPE" if pl.kundengruppe_id \
            else "PREISLISTE_ALLE"
        treffer.setdefault(ebene, p)
    return treffer


ZELLEN = [("K", "A"), ("K", "AG"), ("K", "*"), ("KG", "A"), ("KG", "AG"), ("KG", "*"), ("*", "A"), ("*", "AG")]


def _rabattregel(partner, kg, artikel, ag, menge, datum):
    from .models import Rabattregel

    kunde_q = Q(partner__isnull=True, kundengruppe__isnull=True)
    if partner is not None and partner.pk:
        kunde_q |= Q(partner=partner)
    if kg is not None:
        kunde_q |= Q(kundengruppe=kg)
    artikel_q = Q(artikel=artikel) | Q(artikel__isnull=True, artikelgruppe__isnull=True)
    if ag is not None:
        artikel_q |= Q(artikelgruppe=ag)
    qs = (Rabattregel.objects.select_related("partner", "kundengruppe", "artikel", "artikelgruppe")
          .filter(aktiv=True, ab_menge__lte=menge).filter(_gueltig(datum)).filter(kunde_q).filter(artikel_q))

    def zelle(r):
        k = "K" if r.partner_id else "KG" if r.kundengruppe_id else "*"
        a = "A" if r.artikel_id else "AG" if r.artikelgruppe_id else "*"
        return ZELLEN.index((k, a)) if (k, a) in ZELLEN else len(ZELLEN)

    regeln = [r for r in qs if zelle(r) < len(ZELLEN)]
    if not regeln:
        return None
    regeln.sort(key=lambda r: (zelle(r), -r.ab_menge,
                               -(r.gueltig_ab.toordinal() if r.gueltig_ab else 0), -r.pk))
    return regeln[0]


def preis_ermitteln(partner, artikel, menge=1, datum=None):
    """Liefert ein ``Preisergebnis`` mit Preis, Rabatt und lesbarer Preisherkunft."""
    datum = datum or timezone.localdate()
    menge = _d(menge)
    kg, ag = _gruppen(partner, artikel)
    kp_kunde, kp_alle = _kundenpreise(partner, artikel, menge, datum)
    listenpreis = artikel.verkaufspreis or NULL

    def aus_kundenpreis(kp, quelle, text):
        preis = kp.preis if kp.preis is not None else listenpreis
        herkunft = f"{text} ab {_menge_text(kp.ab_menge)}" + ("" if kp.preis is not None else " (Listenpreis)")
        rabatt = kp.rabatt_prozent or NULL
        rq = f"Rabatt aus Kundenpreis {rabatt:.2f} %".replace(".", ",") if rabatt else ""
        return Preisergebnis(preis, rabatt, herkunft + (f" · {rq}" if rq else ""), quelle, rq, kg, ag,
                             {"kundenpreis": kp.pk})

    if kp_kunde:
        return aus_kundenpreis(kp_kunde, "KUNDENPREIS_KUNDE", "Kundenpreis")
    listen = _preislisten(partner, kg, artikel, menge, datum)
    pos = next((listen[e] for e in ("PREISLISTE_KUNDE", "PREISLISTE_GRUPPE", "PREISLISTE_ALLE") if e in listen),
               None)
    if pos is None and kp_alle:
        return aus_kundenpreis(kp_alle, "STAFFEL", "Allgemeine Staffel")
    if pos is not None:
        pl = pos.preisliste
        quelle = next(e for e, p in listen.items() if p is pos)
        preis, herkunft = pos.preis, f"Preisliste {pl.code} ({pl.ebene}) ab {_menge_text(pos.ab_menge)}"
        details = {"preisliste": pl.pk, "position": pos.pk}
        if not pl.rabatt_erlaubt:
            return Preisergebnis(preis, NULL, herkunft + " · Nettopreisliste, kein Rabatt", quelle,
                                 "", kg, ag, details)
    else:
        preis, herkunft, quelle, details = listenpreis, "Listenpreis Artikel", "LISTENPREIS", {}
    regel = _rabattregel(partner, kg, artikel, ag, menge, datum)
    if regel is None:
        return Preisergebnis(preis, NULL, herkunft, quelle, "", kg, ag, details)
    rq = (f"Rabattmatrix {regel.kundenseite} × {regel.artikelseite}"
          + (f" ab {_menge_text(regel.ab_menge)}" if regel.ab_menge else "")
          + f": {regel.rabatt_prozent:.2f} %".replace(".", ","))
    return Preisergebnis(preis, regel.rabatt_prozent, f"{herkunft} · {rq}", quelle, rq, kg, ag,
                         {**details, "rabattregel": regel.pk})


def preis_finden(partner, artikel, menge=1, datum=None):
    """Kompatibel zur bisherigen Schnittstelle: (Einzelpreis, Rabatt %)."""
    return preis_ermitteln(partner, artikel, menge, datum).als_tupel()
