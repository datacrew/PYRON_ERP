"""Geschäftslogik Kalkulation (P5 D1).

BAB (Monat):
1. Primärkosten je Kostenart aus der Fibu (Saldo Soll − Haben der Konten im Kontenbereich, Belegdatum im Monat)
   zuzüglich zusätzlich erfasster Kosten. Gemeinkosten werden nach dem Verteilungsschlüssel der Kostenart auf die
   Kostenstellen verteilt, Einzelkosten (Fertigungsmaterial, Fertigungslohn) bilden die Zuschlagsbasis.
2. Umlage der Vorkostenstellen nach Leistungsmengen – Stufenleiterverfahren (Reihenfolge der Kostenstellen,
   keine Rückleistungen) oder Gleichungsverfahren (simultan, exakt mit Brüchen gelöst).
3. Zuschlagssätze: MGK = GK Material / Materialeinzelkosten, FGK = GK Fertigung / Fertigungslöhne,
   VwGK/VtGK = GK Verwaltung bzw. Vertrieb / Herstellkosten des Umsatzes.

Kalkulation (Zuschlagskalkulation mit Maschinenstundensätzen):
MEK + MGK = Materialkosten; Fertigungslohn + Rest-FGK (auf Lohn) + Maschinenkosten (Stunden × Maschinensatz) + SEK
der Fertigung = Fertigungskosten; Summe = Herstellkosten; + VwGK + VtGK (auf HK) + SEK des Vertriebs = Selbstkosten;
+ Gewinn = Barverkaufspreis; + Skonto (im Hundert) = Zielverkaufspreis; + Rabatt (im Hundert) = Listenverkaufspreis.
"""
import calendar
from collections import OrderedDict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.core.nummernkreise import naechste_nummer

from .models import (HAUPTBEREICHE, BABKostenzeile, BABPeriode, Bereich, Kalkulation, KalkulationFehler, Kostenart,
                     Kostenstelle, Leistungsbeziehung, Satzart, Stundensatz, Zuschlagssatz,
                     json_kanonisch, sha256)

NULL, CENT, SATZ = Decimal(0), Decimal("0.01"), Decimal("0.0001")
ENTLASTET = Decimal("0.00")  # umgelegte Vorkostenstelle
HUNDERT = Decimal(100)
BEREICH_SATZ = {Bereich.MATERIAL: Satzart.MGK, Bereich.FERTIGUNG: Satzart.FGK, Bereich.VERWALTUNG: Satzart.VWGK,
                Bereich.VERTRIEB: Satzart.VTGK}
MONATSNAMEN = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
               "November", "Dezember"]


def heute():
    return timezone.localdate()


def geld(wert):
    return Decimal(wert).quantize(CENT, ROUND_HALF_UP)


def _d(wert):
    if isinstance(wert, Fraction):
        return Decimal(wert.numerator) / Decimal(wert.denominator)
    return Decimal(wert or 0)


def monatsgrenzen(jahr, monat):
    return date(jahr, monat, 1), date(jahr, monat, calendar.monthrange(jahr, monat)[1])


def verteilen(betrag, gewichte):
    """Betrag cent-genau nach Gewichten verteilen (Methode des größten Restes); Summe bleibt exakt erhalten."""
    betrag = geld(betrag)
    gewichte = OrderedDict((k, Fraction(str(g))) for k, g in gewichte.items() if g)
    summe = sum(gewichte.values(), Fraction(0))
    if not gewichte or summe == 0:
        return {}
    cent = int(betrag * 100)
    roh = {k: Fraction(cent) * g / summe for k, g in gewichte.items()}
    basis = {k: (r.numerator // r.denominator) for k, r in roh.items()}
    rest = cent - sum(basis.values())
    for k in sorted(roh, key=lambda k: (-(roh[k] - basis[k]), list(roh).index(k)))[:rest]:
        basis[k] += 1
    return OrderedDict((k, Decimal(basis[k]) / 100) for k in gewichte)


# ---------------------------------------------------------------- Umlageverfahren (reine Funktionen)

def umlage_stufenleiter(primaer, vorkostenstellen, leistungen):
    """``primaer``: {kst: Decimal}; ``vorkostenstellen``: Liste in Umlagereihenfolge; ``leistungen``: {(von, an):
    Menge}. Liefert (endkosten, umlagen, hinweise). Leistungen an bereits umgelegte Stellen bleiben unberücksichtigt."""
    kosten = OrderedDict((k, geld(v)) for k, v in primaer.items())
    umlagen, hinweise, erledigt = [], [], set()
    for v in vorkostenstellen:
        gesamt = kosten.get(v, NULL)
        empfaenger = OrderedDict((an, m) for (von, an), m in leistungen.items()
                                 if von == v and an != v and an not in erledigt and m)
        erledigt.add(v)
        menge = sum((Decimal(m) for m in empfaenger.values()), NULL)
        if not menge:
            if gesamt:
                hinweise.append(f"Vorkostenstelle {v}: keine Leistungen an nachfolgende Stellen – "
                                f"{gesamt} € nicht umgelegt.")
            continue
        anteile = verteilen(gesamt, empfaenger)
        for an, b in anteile.items():
            kosten[an] = kosten.get(an, NULL) + b
        kosten[v] = ENTLASTET
        umlagen.append({"von": v, "gesamt": gesamt, "menge": menge,
                        "verrechnungssatz": (gesamt / menge).quantize(SATZ, ROUND_HALF_UP), "an": anteile})
    return kosten, umlagen, hinweise


def _gauss(matrix, rechts):
    """Lineares Gleichungssystem exakt (Brüche) lösen; ``KalkulationFehler`` bei singulärer Matrix."""
    n = len(rechts)
    a = [list(zeile) + [rechts[i]] for i, zeile in enumerate(matrix)]
    for spalte in range(n):
        pivot = next((z for z in range(spalte, n) if a[z][spalte] != 0), None)
        if pivot is None:
            raise KalkulationFehler("Gleichungsverfahren nicht lösbar: Leistungsbeziehungen bilden einen "
                                    "geschlossenen Kreis ohne Abgabe an Hauptkostenstellen.")
        a[spalte], a[pivot] = a[pivot], a[spalte]
        for z in range(n):
            if z != spalte and a[z][spalte] != 0:
                faktor = a[z][spalte] / a[spalte][spalte]
                a[z] = [x - faktor * y for x, y in zip(a[z], a[spalte])]
    return [a[i][n] / a[i][i] for i in range(n)]


def umlage_gleichung(primaer, vorkostenstellen, leistungen):
    """Simultane Umlage: Abgabemenge_i × q_i = Primärkosten_i + Σ Menge_ki × q_k (k = andere Vorkostenstellen).
    Liefert (endkosten, umlagen, hinweise); Vorkostenstellen sind danach entlastet."""
    hinweise = []
    menge_ab = {v: sum((Fraction(str(m)) for (von, an), m in leistungen.items() if von == v and an != v),
                       Fraction(0)) for v in vorkostenstellen}
    aktiv = [v for v in vorkostenstellen if menge_ab[v]]
    for v in vorkostenstellen:
        if v not in aktiv and primaer.get(v):
            hinweise.append(f"Vorkostenstelle {v}: keine Leistungsabgabe – {geld(primaer[v])} € nicht umgelegt.")
    matrix = [[(menge_ab[i] if i == k else -Fraction(str(leistungen.get((k, i), 0)))) for k in aktiv] for i in aktiv]
    rechts = [Fraction(str(geld(primaer.get(i, NULL)))) for i in aktiv]
    preise = dict(zip(aktiv, _gauss(matrix, rechts))) if aktiv else {}
    kosten = OrderedDict((k, geld(v)) for k, v in primaer.items())
    umlagen = []
    for v in aktiv:
        empfaenger = OrderedDict((an, m) for (von, an), m in leistungen.items() if von == v and an != v and m)
        gesamt = geld(_d(menge_ab[v] * preise[v]))
        anteile = verteilen(gesamt, empfaenger)
        for an, b in anteile.items():
            kosten[an] = kosten.get(an, NULL) + b
        kosten[v] = kosten.get(v, NULL) - gesamt
        umlagen.append({"von": v, "gesamt": gesamt, "menge": _d(menge_ab[v]),
                        "verrechnungssatz": _d(preise[v]).quantize(SATZ, ROUND_HALF_UP), "an": anteile})
    # Rundungsdifferenz (Cent) einer Vorkostenstelle auf ihren größten Empfänger, damit sie exakt null wird
    for u in umlagen:
        v = u["von"]
        if kosten[v] and u["an"]:
            groesster = max(u["an"], key=lambda k: u["an"][k])
            kosten[groesster] += kosten[v]
            u["an"][groesster] += kosten[v]
            kosten[v] = ENTLASTET
    return kosten, umlagen, hinweise


# ---------------------------------------------------------------- BAB

def primaerkosten(jahr, monat, periode=None):
    """Kosten je Kostenart: {"gemein": {ka: {kst: betrag}}, "einzel": {ka: betrag}, "fibu": {ka: betrag},
    "hinweise": [...]}. Eine Abfrage für die Fibu-Salden, je eine für Stammdaten und zusätzliche Kosten."""
    from apps.fibu.models import Buchungszeile

    von, bis = monatsgrenzen(jahr, monat)
    salden = {r["konto__nummer"]: (r["s"] or NULL) - (r["h"] or NULL) for r in
              Buchungszeile.objects.filter(buchung__belegdatum__range=(von, bis))
              .values("konto__nummer").annotate(s=Sum("soll"), h=Sum("haben"))}
    arten = list(Kostenart.objects.filter(aktiv=True).prefetch_related("schluessel__kostenstelle"))
    zusatz = list(BABKostenzeile.objects.filter(periode=periode).select_related("kostenart", "kostenstelle")) \
        if periode and periode.pk else []
    ergebnis = {"gemein": OrderedDict(), "einzel": OrderedDict(), "fibu": OrderedDict(), "hinweise": []}
    zugeordnet = set()
    for ka in arten:
        fibu = NULL
        if ka.konto_von:
            for nr, saldo in salden.items():
                if len(nr) == len(ka.konto_von) and ka.konto_von <= nr <= ka.konto_bis:
                    if nr in zugeordnet:
                        ergebnis["hinweise"].append(f"Konto {nr} liegt in mehreren Kostenarten – nur bei der ersten "
                                                    f"berücksichtigt.")
                        continue
                    zugeordnet.add(nr)
                    fibu += saldo
        fibu = geld(fibu)
        ergebnis["fibu"][ka.nummer] = fibu
        eigene = [z for z in zusatz if z.kostenart_id == ka.pk]
        if ka.art != Kostenart.Art.GEMEINKOSTEN:
            ergebnis["einzel"][ka.nummer] = fibu + sum((z.betrag for z in eigene), NULL)
            continue
        werte = OrderedDict()
        schluessel = {s.kostenstelle.nummer: s.anteil for s in ka.schluessel.all() if s.kostenstelle.aktiv}
        nach_schluessel = fibu + sum((z.betrag for z in eigene if z.kostenstelle_id is None), NULL)
        if nach_schluessel:
            if schluessel:
                for kst, b in verteilen(nach_schluessel, schluessel).items():
                    werte[kst] = werte.get(kst, NULL) + b
            else:
                werte["?"] = nach_schluessel
                ergebnis["hinweise"].append(f"Kostenart {ka.nummer}: kein Verteilungsschlüssel – "
                                            f"{geld(nach_schluessel)} € nicht verteilt.")
        for z in eigene:
            if z.kostenstelle_id:
                werte[z.kostenstelle.nummer] = werte.get(z.kostenstelle.nummer, NULL) + z.betrag
        ergebnis["gemein"][ka.nummer] = werte
    return ergebnis


def bab_berechnen_daten(periode):
    """Vollständiges BAB-Ergebnis als Dict (JSON-fähig, Decimal → Zeichenkette erst beim Speichern)."""
    stellen = list(Kostenstelle.objects.filter(aktiv=True))
    nummern = [k.nummer for k in stellen]
    vork = [k.nummer for k in stellen if k.ist_vorkostenstelle]
    pk = primaerkosten(periode.jahr, periode.monat, periode)
    hinweise = list(pk["hinweise"])
    if not any(k.bereich == b for k in stellen for b in HAUPTBEREICHE):
        raise KalkulationFehler("Bitte zuerst Kostenstellen der Bereiche Material, Fertigung, Verwaltung und "
                                "Vertrieb anlegen.")
    primaer = OrderedDict((n, NULL) for n in nummern)
    for werte in pk["gemein"].values():
        for kst, b in werte.items():
            if kst in primaer:
                primaer[kst] += b
    leist = OrderedDict(((lb.von.nummer, lb.an.nummer), lb.menge) for lb in
                        Leistungsbeziehung.objects.select_related("von", "an")
                        .filter(von__aktiv=True, an__aktiv=True))
    if periode.verfahren == BABPeriode.Verfahren.GLEICHUNG:
        endkosten, umlagen, h = umlage_gleichung(primaer, vork, leist)
    else:
        endkosten, umlagen, h = umlage_stufenleiter(primaer, vork, leist)
    hinweise += h
    bereich_von = {k.nummer: k.bereich for k in stellen}
    bereiche = OrderedDict((b.value, NULL) for b in HAUPTBEREICHE)
    for kst, b in endkosten.items():
        if bereich_von.get(kst) in bereiche:
            bereiche[bereich_von[kst]] += b
    mat_fibu = sum((b for ka, b in pk["einzel"].items() if _art(ka) == Kostenart.Art.MATERIAL_EK), NULL)
    lohn_fibu = sum((b for ka, b in pk["einzel"].items() if _art(ka) == Kostenart.Art.LOHN_EK), NULL)
    mek = geld(periode.basis_material if periode.basis_material is not None else mat_fibu)
    fl = geld(periode.basis_lohn if periode.basis_lohn is not None else lohn_fibu)
    hke = mek + bereiche["MATERIAL"] + fl + bereiche["FERTIGUNG"]
    hku = hke - geld(periode.bestandsveraenderung)
    saetze = OrderedDict()
    for bereich, basis in (("MATERIAL", mek), ("FERTIGUNG", fl), ("VERWALTUNG", hku), ("VERTRIEB", hku)):
        art = BEREICH_SATZ[bereich]
        if basis > 0:
            saetze[art.value] = (bereiche[bereich] / basis * HUNDERT).quantize(SATZ, ROUND_HALF_UP)
        else:
            saetze[art.value] = None
            hinweise.append(f"{art.label}: Zuschlagsbasis ist 0 – kein Satz berechenbar.")
    return {
        "periode": periode.bezeichnung, "verfahren": periode.verfahren,
        "kostenstellen": [{"nummer": k.nummer, "bezeichnung": k.bezeichnung, "bereich": k.bereich} for k in stellen],
        "kostenarten": [{"nummer": ka, "werte": werte, "summe": sum(werte.values(), NULL)}
                        for ka, werte in pk["gemein"].items()],
        "einzelkosten": pk["einzel"], "fibu": pk["fibu"], "primaer": primaer,
        "leistungen": [{"von": v, "an": a, "menge": m} for (v, a), m in leist.items()],
        "umlagen": umlagen, "endkosten": endkosten, "bereiche": bereiche,
        "basis": {"material": mek, "lohn": fl, "hk_erzeugung": hke,
                  "bestandsveraenderung": geld(periode.bestandsveraenderung), "hk_umsatz": hku},
        "saetze": saetze, "hinweise": hinweise,
    }


_ARTEN_CACHE = {}


def _art(nummer):
    if nummer not in _ARTEN_CACHE:
        _ARTEN_CACHE.clear()
        _ARTEN_CACHE.update(dict(Kostenart.objects.values_list("nummer", "art")))
    return _ARTEN_CACHE.get(nummer)


def _sperren(obj):
    return type(obj).objects.select_for_update().get(pk=obj.pk)


def periode_anlegen(jahr, monat, verfahren=BABPeriode.Verfahren.STUFENLEITER, benutzer=None, **felder):
    if BABPeriode.objects.filter(jahr=jahr, monat=monat).exists():
        raise KalkulationFehler(f"Für {monat:02d}/{jahr} gibt es bereits einen BAB.")
    p = BABPeriode.objects.create(jahr=jahr, monat=monat, verfahren=verfahren,
                                  erstellt_von=benutzer if getattr(benutzer, "pk", None) else None, **felder)
    return bab_berechnen(p)


@transaction.atomic
def bab_berechnen(periode):
    periode = _sperren(periode)
    if not periode.ist_entwurf:
        raise KalkulationFehler("Abgeschlossene BAB-Perioden sind gesperrt.")
    _ARTEN_CACHE.clear()
    periode.ergebnis_json = json_kanonisch(bab_berechnen_daten(periode))
    periode.berechnet_am = timezone.now()
    periode.save(update_fields=["ergebnis_json", "berechnet_am"])
    return periode


@transaction.atomic
def bab_abschliessen(periode, benutzer=None):
    """Neu berechnen, Prüfsumme bilden und sperren. Nur vergangene oder laufende Monate; Vormonate müssen nicht
    abgeschlossen sein (der BAB ist eine Auswertung, keine Buchung)."""
    periode = bab_berechnen(periode)
    if date(periode.jahr, periode.monat, 1) > heute():
        raise KalkulationFehler("Zukünftige Monate können nicht abgeschlossen werden.")
    periode.pruefsumme = sha256(periode.ergebnis_json)
    periode.status = BABPeriode.Status.ABGESCHLOSSEN
    periode.abgeschlossen_von = benutzer if getattr(benutzer, "pk", None) else None
    periode.abgeschlossen_am = timezone.now()
    periode.save()
    return periode


def periode_loeschen(periode):
    if not periode.ist_entwurf:
        raise KalkulationFehler("Abgeschlossene BAB-Perioden sind unlöschbar.")
    periode.delete()


def kostenzeile_speichern(periode, daten, zeile=None):
    if not periode.ist_entwurf:
        raise KalkulationFehler("Abgeschlossene BAB-Perioden sind gesperrt.")
    if daten.get("kostenstelle") is not None and daten["kostenart"].art != Kostenart.Art.GEMEINKOSTEN:
        raise KalkulationFehler("Einzelkosten (Material/Lohn) werden keiner Kostenstelle zugeordnet.")
    zeile = zeile or BABKostenzeile(periode=periode)
    for k, v in daten.items():
        setattr(zeile, k, v)
    zeile.save()
    bab_berechnen(periode)
    return zeile


def kostenzeile_loeschen(zeile):
    periode = zeile.periode
    if not periode.ist_entwurf:
        raise KalkulationFehler("Abgeschlossene BAB-Perioden sind gesperrt.")
    zeile.delete()
    bab_berechnen(periode)


# ---------------------------------------------------------------- Sätze mit Gültigkeitszeitraum

def _ueberschneidung(qs, ab, bis, ausser=None):
    qs = qs.exclude(pk=ausser) if ausser else qs
    qs = qs.filter(Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=ab))
    return qs.filter(gueltig_ab__lte=bis) if bis else qs


@transaction.atomic
def satz_einfuegen(modell, filter_, werte, benutzer=None):
    """Neuen Satz ab ``gueltig_ab`` anlegen. Ein unbefristeter Vorgänger wird am Vortag beendet; liegt danach schon
    ein Satz, endet der neue am Vortag des Nachfolgers. Echte Überschneidungen werden abgewiesen."""
    ab, bis = werte["gueltig_ab"], werte.get("gueltig_bis")
    qs = modell.objects.select_for_update().filter(**filter_)
    if qs.filter(gueltig_ab=ab).exists():
        raise KalkulationFehler(f"Ab {ab:%d.%m.%Y} gibt es bereits einen Satz – bitte anderes Datum wählen.")
    vorgaenger = qs.filter(gueltig_ab__lt=ab).order_by("-gueltig_ab").first()
    nachfolger = qs.filter(gueltig_ab__gt=ab).order_by("gueltig_ab").first()
    if nachfolger and (bis is None or bis >= nachfolger.gueltig_ab):
        bis = nachfolger.gueltig_ab - timedelta(days=1)
    if vorgaenger and (vorgaenger.gueltig_bis is None or vorgaenger.gueltig_bis >= ab):
        if vorgaenger.gueltig_bis is not None and vorgaenger.gueltig_bis > (bis or vorgaenger.gueltig_bis):
            raise KalkulationFehler("Der neue Satz läge mitten im Zeitraum eines bestehenden Satzes.")
        vorgaenger.gueltig_bis = ab - timedelta(days=1)
        vorgaenger.save(update_fields=["gueltig_bis", "geaendert_am"])
    werte = {**werte, "gueltig_bis": bis}
    if _ueberschneidung(qs, ab, bis).exists():
        raise KalkulationFehler("Zeitraum überschneidet sich mit einem bestehenden Satz.")
    return modell.objects.create(**filter_, **werte, geaendert_von=benutzer if getattr(benutzer, "pk", None) else None)


def zuschlagssatz_anlegen(art, satz, gueltig_ab, gueltig_bis=None, bemerkung="", quelle=None, benutzer=None):
    return satz_einfuegen(Zuschlagssatz, {"art": art}, {"satz": Decimal(satz), "gueltig_ab": gueltig_ab,
                                                        "gueltig_bis": gueltig_bis, "bemerkung": bemerkung,
                                                        "quelle": quelle}, benutzer)


def stundensatz_anlegen(arbeitsplatz, maschinensatz, gueltig_ab, lohnsatz=None, gueltig_bis=None, bemerkung="",
                        benutzer=None):
    return satz_einfuegen(Stundensatz, {"arbeitsplatz": arbeitsplatz},
                          {"maschinensatz": Decimal(maschinensatz),
                           "lohnsatz": Decimal(lohnsatz) if lohnsatz not in (None, "") else None,
                           "gueltig_ab": gueltig_ab, "gueltig_bis": gueltig_bis, "bemerkung": bemerkung}, benutzer)


def satz_verwendet(satz):
    """True, wenn eine festgeschriebene Kalkulation mit Stichtag im Gültigkeitszeitraum existiert (dann ist der Satz
    unveränderbar – keine Rückwirkung)."""
    qs = Kalkulation.objects.filter(status=Kalkulation.Status.FESTGESCHRIEBEN, stichtag__gte=satz.gueltig_ab)
    if satz.gueltig_bis:
        qs = qs.filter(stichtag__lte=satz.gueltig_bis)
    return qs.exists()


def satz_aendern(satz, werte, benutzer=None):
    """Satz korrigieren (nur solange er in keiner festgeschriebenen Kalkulation verwendet wurde)."""
    if satz_verwendet(satz):
        raise KalkulationFehler("Der Satz wurde in festgeschriebenen Kalkulationen verwendet – bitte einen neuen "
                                "Satz mit späterem Gültigkeitsbeginn anlegen.")
    filter_ = {"art": satz.art} if isinstance(satz, Zuschlagssatz) else {"arbeitsplatz": satz.arbeitsplatz}
    ab, bis = werte.get("gueltig_ab", satz.gueltig_ab), werte.get("gueltig_bis", satz.gueltig_bis)
    if _ueberschneidung(type(satz).objects.filter(**filter_), ab, bis, ausser=satz.pk).exists():
        raise KalkulationFehler("Zeitraum überschneidet sich mit einem bestehenden Satz.")
    for k, v in werte.items():
        setattr(satz, k, v)
    satz.geaendert_von = benutzer if getattr(benutzer, "pk", None) else None
    satz.save()
    return satz


def satz_loeschen(satz):
    if satz_verwendet(satz):
        raise KalkulationFehler("Der Satz wurde in festgeschriebenen Kalkulationen verwendet und ist unlöschbar.")
    satz.delete()


def zuschlag_gueltig(art, stichtag):
    return Zuschlagssatz.objects.filter(art=art, gueltig_ab__lte=stichtag).filter(
        Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=stichtag)).order_by("-gueltig_ab").first()


def zuschlaege_gueltig(stichtag):
    gefunden = {}
    for z in Zuschlagssatz.objects.filter(gueltig_ab__lte=stichtag).filter(
            Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=stichtag)).order_by("art", "-gueltig_ab"):
        gefunden.setdefault(z.art, z)
    return gefunden


def stundensaetze_gueltig(stichtag, arbeitsplaetze):
    gefunden = {}
    for s in Stundensatz.objects.filter(arbeitsplatz__in=arbeitsplaetze, gueltig_ab__lte=stichtag).filter(
            Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=stichtag)).order_by("arbeitsplatz", "-gueltig_ab"):
        gefunden.setdefault(s.arbeitsplatz_id, s)
    return gefunden


@transaction.atomic
def saetze_uebernehmen(periode, gueltig_ab=None, benutzer=None):
    """Zuschlagssätze eines abgeschlossenen BAB ab ``gueltig_ab`` (Standard: 1. des Folgemonats) übernehmen."""
    periode = BABPeriode.objects.get(pk=periode.pk)
    if periode.ist_entwurf:
        raise KalkulationFehler("Sätze können nur aus einem abgeschlossenen BAB übernommen werden.")
    if gueltig_ab is None:
        gueltig_ab = date(periode.jahr + (periode.monat == 12), periode.monat % 12 + 1, 1)
    neu = []
    for art, satz in (periode.ergebnis or {}).get("saetze", {}).items():
        if satz is None:
            continue
        neu.append(zuschlagssatz_anlegen(art, Decimal(satz), gueltig_ab, quelle=periode, benutzer=benutzer,
                                         bemerkung=f"Aus BAB {periode.bezeichnung} ({periode.get_verfahren_display()})"))
    if not neu:
        raise KalkulationFehler("Der BAB enthält keine berechenbaren Zuschlagssätze.")
    return neu


# ---------------------------------------------------------------- Kalkulation

def _arbeitsplan(artikel):
    """Heute gültige Arbeitsplan-Revision (P5 E7: keine Entwürfe/Anträge des Änderungswesens)."""
    from apps.stammdaten.models import gueltige_revision
    return gueltige_revision(artikel.arbeitsplaene.all())


def _materialien(k):
    """[(Artikel, Menge)] für die Kalkulationsmenge (erste Stücklistenebene, Halbzeuge zum Bestandspreis)."""
    from apps.produktion.services import materialbedarf
    if k.fertigungsauftrag_id:
        fa = k.fertigungsauftrag
        faktor = k.menge / fa.menge if fa.menge else NULL
        return [(a, m * faktor) for a, m in materialbedarf(fa)]
    sl = k.artikel.aktive_stueckliste
    if sl is None:
        return None
    faktor = k.menge / (sl.basismenge or 1)
    return [(p.komponente, p.menge * faktor) for p in sl.positionen.select_related("komponente").order_by("position")]


def _arbeitsgaenge(k):
    if k.fertigungsauftrag_id:
        fa = k.fertigungsauftrag
        if fa.status == fa.Status.ENTWURF and fa.arbeitsplan_id:
            return list(fa.arbeitsplan.arbeitsgaenge.select_related("arbeitsplatz"))
        return list(fa.arbeitsgaenge.select_related("arbeitsplatz"))
    plan = _arbeitsplan(k.artikel)
    return list(plan.arbeitsgaenge.select_related("arbeitsplatz")) if plan else []


def berechnen_daten(k):
    """Zuschlagskalkulation als Dict; alle verwendeten Sätze als Momentaufnahme (keine Rückwirkung)."""
    from apps.produktion.services import _preis, lohnsatz_soll

    hinweise = []
    material = []
    mats = _materialien(k)
    if mats is None:
        preis = k.artikel.einkaufspreis or NULL
        material.append({"artikel": k.artikel.artikelnummer, "bezeichnung": k.artikel.bezeichnung,
                         "menge": k.menge, "preis": preis, "betrag": geld(preis * k.menge)})
        hinweise.append("Keine Stückliste: Materialeinzelkosten = Einkaufspreis × Menge (Handelsware).")
    else:
        for a, m in mats:
            preis = _preis(a)
            material.append({"artikel": a.artikelnummer, "bezeichnung": a.bezeichnung, "menge": m.quantize(SATZ),
                             "preis": preis, "betrag": geld(m * preis)})
            if not preis:
                hinweise.append(f"Material {a.artikelnummer} ohne Preis.")
    gaenge = _arbeitsgaenge(k)
    plaetze = {ag.arbeitsplatz_id for ag in gaenge if ag.arbeitsplatz_id}
    saetze_ap = stundensaetze_gueltig(k.stichtag, plaetze)
    arbeit = []
    for ag in gaenge:
        stunden = (ag.ruestzeit_min + ag.stueckzeit_min * k.menge) / 60
        ss = saetze_ap.get(ag.arbeitsplatz_id)
        lohnsatz = ss.lohnsatz if ss and ss.lohnsatz is not None else lohnsatz_soll(ag)
        if ag.arbeitsplatz_id:
            maschinensatz = ss.maschinensatz if ss else ag.arbeitsplatz.stundensatz
            if not ss:
                hinweise.append(f"Arbeitsplatz {ag.arbeitsplatz.code}: kein Stundensatz zum Stichtag – "
                                f"Platzkostensatz aus dem Stamm verwendet.")
        else:
            maschinensatz = NULL
        arbeit.append({"ag": ag.position, "bezeichnung": ag.bezeichnung,
                       "arbeitsplatz": ag.arbeitsplatz.code if ag.arbeitsplatz_id else "",
                       "stunden": stunden.quantize(SATZ, ROUND_HALF_UP), "lohnsatz": lohnsatz,
                       "maschinensatz": maschinensatz, "lohn": geld(stunden * lohnsatz),
                       "maschine": geld(stunden * maschinensatz), "stundensatz_id": ss.pk if ss else None})
    zs = zuschlaege_gueltig(k.stichtag)
    satz = {}
    for art in Satzart:
        z = zs.get(art.value)
        satz[art.value] = z.satz if z else NULL
        if not z:
            hinweise.append(f"Kein {art.label}-Zuschlagssatz zum Stichtag {k.stichtag:%d.%m.%Y} – mit 0 % gerechnet.")
    ergebnis = zuschlagsrechnung(
        mek=sum((m["betrag"] for m in material), NULL), fl=sum((a["lohn"] for a in arbeit), NULL),
        maschine=sum((a["maschine"] for a in arbeit), NULL), sekf=k.sek_fertigung, sekv=k.sek_vertrieb,
        mgk=satz["MGK"], fgk=satz["FGK"], vwgk=satz["VWGK"], vtgk=satz["VTGK"], gewinn=k.gewinn_prozent,
        skonto=k.skonto_prozent, rabatt=k.rabatt_prozent, menge=k.menge)
    ergebnis.update({
        "material": material, "arbeitsgaenge": arbeit, "hinweise": hinweise, "stichtag": k.stichtag,
        "saetze": {art: {"satz": z.satz, "gueltig_ab": z.gueltig_ab, "id": z.pk} for art, z in zs.items()},
        "artikel": k.artikel.artikelnummer,
        "fertigungsauftrag": k.fertigungsauftrag.nummer if k.fertigungsauftrag_id else None,
    })
    return ergebnis


def zuschlagsrechnung(*, mek, fl, maschine=NULL, sekf=NULL, sekv=NULL, mgk=NULL, fgk=NULL, vwgk=NULL, vtgk=NULL,
                      gewinn=NULL, skonto=NULL, rabatt=NULL, menge=1):
    """Reines Kalkulationsschema (Beträge auf Cent gerundet). Liefert {"zeilen": [...], "summen": {...}}."""
    p = lambda wert, satz: geld(Decimal(wert) * Decimal(satz) / HUNDERT)  # noqa: E731
    mek, fl, maschine, sekf, sekv = map(geld, (mek, fl, maschine, sekf, sekv))
    mgk_b = p(mek, mgk)
    mk = mek + mgk_b
    fgk_b = p(fl, fgk)
    fk = fl + fgk_b + maschine + sekf
    hk = mk + fk
    vw, vt = p(hk, vwgk), p(hk, vtgk)
    sk = hk + vw + vt + sekv
    gw = p(sk, gewinn)
    bvp = sk + gw
    skonto, rabatt = Decimal(skonto), Decimal(rabatt)
    zvp = geld(bvp * HUNDERT / (HUNDERT - skonto)) if skonto else bvp
    lvp = geld(zvp * HUNDERT / (HUNDERT - rabatt)) if rabatt else zvp
    zeilen = [
        ("MEK", "Fertigungsmaterial (Materialeinzelkosten)", mek, None),
        ("MGK", "+ Materialgemeinkosten", mgk_b, mgk),
        ("MK", "= Materialkosten", mk, None),
        ("FL", "Fertigungslöhne", fl, None),
        ("FGK", "+ Rest-Fertigungsgemeinkosten (auf Lohn)", fgk_b, fgk),
        ("MASCH", "+ Maschinen-/Platzkosten (Stundensätze)", maschine, None),
        ("SEKF", "+ Sondereinzelkosten der Fertigung", sekf, None),
        ("FK", "= Fertigungskosten", fk, None),
        ("HK", "= Herstellkosten", hk, None),
        ("VWGK", "+ Verwaltungsgemeinkosten", vw, vwgk),
        ("VTGK", "+ Vertriebsgemeinkosten", vt, vtgk),
        ("SEKV", "+ Sondereinzelkosten des Vertriebs", sekv, None),
        ("SK", "= Selbstkosten", sk, None),
        ("GEWINN", "+ Gewinnaufschlag", gw, gewinn),
        ("BVP", "= Barverkaufspreis", bvp, None),
        ("SKONTO", "+ Kundenskonto (im Hundert)", zvp - bvp, skonto),
        ("ZVP", "= Zielverkaufspreis", zvp, None),
        ("RABATT", "+ Kundenrabatt (im Hundert)", lvp - zvp, rabatt),
        ("LVP", "= Listenverkaufspreis netto", lvp, None),
    ]
    menge = Decimal(menge) or Decimal(1)
    return {"menge": menge,
            "zeilen": [{"code": c, "name": n, "betrag": b, "satz": s, "stueck": (b / menge).quantize(SATZ)}
                       for c, n, b, s in zeilen],
            "summen": {c: b for c, _, b, _ in zeilen}}


def _pruefen_kopf(k):
    if k.fertigungsauftrag_id and k.fertigungsauftrag.artikel_id != k.artikel_id:
        raise KalkulationFehler("Der Fertigungsauftrag gehört zu einem anderen Artikel.")
    if k.art == Kalkulation.Art.FA and not k.fertigungsauftrag_id:
        raise KalkulationFehler("Für eine FA-Vorkalkulation bitte einen Fertigungsauftrag wählen.")


@transaction.atomic
def kalkulation_anlegen(benutzer=None, **felder):
    k = Kalkulation(**felder)
    if k.fertigungsauftrag_id and not felder.get("artikel"):
        k.artikel = k.fertigungsauftrag.artikel
    if k.art == Kalkulation.Art.FA and k.fertigungsauftrag_id and "menge" not in felder:
        k.menge = k.fertigungsauftrag.menge
    k.stichtag = k.stichtag or heute()
    _pruefen_kopf(k)
    k.nummer = naechste_nummer("KALK")
    k.erstellt_von = benutzer if getattr(benutzer, "pk", None) else None
    _berechnen_in(k)
    k.save()
    return k


def _berechnen_in(k):
    daten = berechnen_daten(k)
    k.ergebnis_json = json_kanonisch(daten)
    k.selbstkosten = daten["summen"]["SK"]
    k.angebotspreis = daten["summen"]["LVP"]


@transaction.atomic
def kalkulation_aendern(k, werte):
    k = _sperren(k)
    if not k.ist_entwurf:
        raise KalkulationFehler("Festgeschriebene Kalkulationen sind unveränderbar – bitte eine neue anlegen.")
    for f, v in werte.items():
        setattr(k, f, v)
    _pruefen_kopf(k)
    _berechnen_in(k)
    k.save()
    return k


def kalkulation_neu_berechnen(k):
    return kalkulation_aendern(k, {})


@transaction.atomic
def kalkulation_festschreiben(k, benutzer=None):
    k = kalkulation_neu_berechnen(k)
    k.pruefsumme = sha256(k.ergebnis_json)
    k.status = Kalkulation.Status.FESTGESCHRIEBEN
    k.festgeschrieben_von = benutzer if getattr(benutzer, "pk", None) else None
    k.festgeschrieben_am = timezone.now()
    k.save()
    return k


def kalkulation_kopieren(k, benutzer=None, stichtag=None):
    """Neue Entwurfskalkulation mit denselben Eingaben (z. B. mit aktuellen Sätzen)."""
    felder = {f: getattr(k, f) for f in ("art", "artikel", "fertigungsauftrag", "kunde", "bezeichnung", "menge",
                                         "sek_fertigung", "sek_vertrieb", "gewinn_prozent", "skonto_prozent",
                                         "rabatt_prozent", "bemerkung")}
    return kalkulation_anlegen(benutzer, stichtag=stichtag or heute(), **felder)


def kalkulation_loeschen(k):
    if not k.ist_entwurf:
        raise KalkulationFehler("Festgeschriebene Kalkulationen sind unlöschbar.")
    k.delete()


def soll_ist(k):
    """Vergleich Vorkalkulation (Soll, auf die Gutmenge bzw. Auftragsmenge skaliert) mit den Ist-Kosten der
    Nachkalkulation des Fertigungsauftrags; Gemeinkosten des Ist zu den Sätzen der Vorkalkulation."""
    if not k.fertigungsauftrag_id:
        return None
    from apps.produktion.services import ist_kosten
    fa = k.fertigungsauftrag
    erg = k.ergebnis
    abgeschlossen = fa.status == fa.Status.ABGESCHLOSSEN
    vergleichsmenge = fa.gut_menge if abgeschlossen and fa.gut_menge else fa.menge
    faktor = Decimal(vergleichsmenge) / Decimal(erg["menge"]) if Decimal(erg["menge"]) else NULL
    soll = {z["code"]: Decimal(z["betrag"]) * faktor for z in erg["zeilen"]}
    satz = {z["code"]: Decimal(z["satz"]) if z["satz"] is not None else NULL for z in erg["zeilen"]}
    ist_roh = ist_kosten(fa)
    ist = zuschlagsrechnung(mek=ist_roh["material"], fl=ist_roh["lohn"], maschine=ist_roh["platz"],
                            sekf=Decimal(soll["SEKF"]), mgk=satz["MGK"], fgk=satz["FGK"], vwgk=satz["VWGK"],
                            vtgk=satz["VTGK"])["summen"]
    zeilen = []
    for code, name in (("MEK", "Fertigungsmaterial"), ("MGK", "Materialgemeinkosten"), ("FL", "Fertigungslöhne"),
                       ("FGK", "Rest-Fertigungsgemeinkosten"), ("MASCH", "Maschinen-/Platzkosten"),
                       ("HK", "Herstellkosten"), ("VWGK", "Verwaltungsgemeinkosten"),
                       ("VTGK", "Vertriebsgemeinkosten"), ("SK", "Selbstkosten (ohne SEK Vertrieb)")):
        s = geld(soll[code] - (soll["SEKV"] if code == "SK" else NULL))
        i = geld(ist[code] - (ist["SEKV"] if code == "SK" else NULL))
        zeilen.append({"code": code, "name": name, "soll": s, "ist": i, "abweichung": i - s,
                       "prozent": ((i - s) / s * HUNDERT).quantize(Decimal("0.1")) if s else None})
    return {"zeilen": zeilen, "vergleichsmenge": vergleichsmenge,
            "basis": "Gutmenge (Auftrag abgeschlossen)" if abgeschlossen and fa.gut_menge
            else "Auftragsmenge (Auftrag offen)"}
