"""Simulationskern der Szenarioplanung (P6 D5) – rechnet ausschließlich im Speicher.

Ablauf von ``simulieren(szenario_von, szenario_bis, annahmen)``:

1. **Daten lesen** (konstant wenige Abfragen): offene Fertigungsaufträge mit Arbeitsgängen, Belegungen fixierter
   Arbeitsgänge, Arbeitsplätze, Betriebskalender, Ausfallzeiten, offener Materialbedarf, freier Bestand und offene
   Bestellpositionen.
2. **Basis rechnen:** alle offenen Aufträge werden mit dem Planer der Kapazitätsplanung (``produktion.planung._Planer``)
   vorwärts mit begrenzter Kapazität neu eingeplant – Reihenfolge wie die Neuplanung (Endtermin → Starttermin →
   Nummer), fixierte Arbeitsgänge behalten ihren Termin und binden ihre Kapazität. Zusätzlich gilt in Basis und
   Szenario derselbe Materialtermin als frühester Start (siehe unten). Die Basis ist damit selbst eine Simulation des
   Ist-Stands nach denselben Regeln; der Vergleich Basis ↔ Szenario zeigt nur die Wirkung der Annahmen.
3. **Szenario rechnen:** dieselbe Planung mit einem ``SzenarioKalender`` (Zusatzschichten/Ausfälle) und verspäteten
   Lieferterminen.
4. **Vergleichen:** Ende je Auftrag (Verschiebung in Kalendertagen, Endtermin gefährdet ja/nein, Grund) und
   Auslastung je Arbeitsplatz im Betrachtungszeitraum (Quote über die Kennzahlenbibliothek A1).

Materialtermin je Auftrag: Der offene Materialbedarf wird je Artikel in Planungsreihenfolge kumuliert und zuerst aus
dem freien Bestand, danach aus offenen Bestellpositionen in Liefertermin-Reihenfolge gedeckt. Der Liefertermin der
deckenden Position (zzgl. angenommenem Verzug) ist der früheste Start des Auftrags. Über einen offenen Unterauftrag
gedecktes Material bleibt unberücksichtigt; nicht gedeckter Bedarf oder Bestellungen ohne Liefertermin erzeugen
einen Datenhinweis, aber keine Startgrenze.

Es werden keine Daten geschrieben – weder Belegungen noch Planfelder, Ausfallzeiten, Bestellungen oder Buchungen.
"""
import time as _zeit
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import F, Prefetch, Sum
from django.utils import timezone

from apps.kennzahlen.formeln import quote, runden
from apps.produktion.kalender import Kalender
from apps.produktion.models import Belegung, FAArbeitsgang, FAMaterial, Fertigungsauftrag, ProduktionFehler
from apps.produktion.planung import STUFE_HOCH, STUFE_UEBER, _fixiert, _Planer, _vorwaerts_planen

from .models import Annahme, SzenarioFehler

NULL = Decimal(0)
AG = FAArbeitsgang.Status
A = Annahme.Art


def max_auftraege():
    return int(getattr(settings, "ERP_SZENARIO_MAX_AUFTRAEGE", 2000))


def max_tage():
    return int(getattr(settings, "ERP_SZENARIO_MAX_TAGE", 366))


def _datum(wert):
    if wert is None or isinstance(wert, date):
        return wert
    return date.fromisoformat(wert)


def _dec(wert):
    return None if wert in (None, "") else Decimal(str(wert))


def _tag(zeitpunkt):
    return timezone.localtime(zeitpunkt).date() if zeitpunkt else None


def _d(tag):
    return f"{tag:%d.%m.%Y}" if tag else "–"


class SzenarioKalender(Kalender):
    """Kalender der Kapazitätsplanung mit simulierten Zusatzschichten und Maschinenausfällen.

    Zusatzschicht: + Stunden je Tag (auch an sonst freien Tagen), Ausfall: − Stunden je Tag bzw. ganztägig 0.
    Erst die Zusatzschicht, dann der Ausfall. „Ohne Arbeitsplatz“ geplante Arbeitsgänge bleiben unberührt."""

    def __init__(self, arbeitsplaetze=None, annahmen=()):
        super().__init__(arbeitsplaetze)
        self.zusatz = [a for a in annahmen if a["art"] == A.ZUSATZSCHICHT]
        self.ausfall = [a for a in annahmen if a["art"] == A.AUSFALL]

    @staticmethod
    def _trifft(a, ap, tag):
        return (a["arbeitsplatz_id"] in (None, ap.pk) and _datum(a["von"]) <= tag <= _datum(a["bis"]))

    def schicht(self, ap, tag):
        schluessel = ("sz", ap.pk if ap else None, tag)
        if schluessel in self._cache:
            return self._cache[schluessel]
        beginn, stunden = super().schicht(ap, tag)
        if ap is not None:
            for a in self.zusatz:
                if self._trifft(a, ap, tag) and (a["arbeitsplatz_id"] is not None or ap.aktiv):
                    stunden += _dec(a["stunden_je_tag"]) or NULL
            for a in self.ausfall:
                if self._trifft(a, ap, tag):
                    std = _dec(a["stunden_je_tag"])
                    stunden = NULL if std is None else max(stunden - std, NULL)
        stunden = min(stunden, Decimal(24))
        self._cache[schluessel] = (beginn, stunden)
        return beginn, stunden


# ---------------------------------------------------------------------------------------------- Daten lesen

class _Daten:
    """Einmal gelesener Datenstand – Basis und Szenario rechnen auf denselben Objekten."""

    def __init__(self, jetzt):
        self.jetzt = jetzt
        self.hinweise = []
        anzahl = Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI).count()
        if anzahl > max_auftraege():
            raise SzenarioFehler(f"{anzahl} offene Aufträge – die Simulation ist auf {max_auftraege()} begrenzt "
                                 "(Einstellung ERP_SZENARIO_MAX_AUFTRAEGE).")
        self.auftraege = list(
            Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI)
            .select_related("artikel")
            .prefetch_related(Prefetch("arbeitsgaenge", queryset=FAArbeitsgang.objects.order_by("position")))
            .order_by(F("termin").asc(nulls_last=True), F("starttermin").asc(nulls_last=True), "nummer"))
        for fa in self.auftraege:
            fa._ags = list(fa.arbeitsgaenge.all())
            for ag in fa._ags:
                ag.auftrag = fa
        ab = timezone.localdate() - timedelta(days=1)
        self.fix_belegt = defaultdict(lambda: NULL)
        werte = (Belegung.objects.filter(arbeitsgang__auftrag__status__in=Fertigungsauftrag.OFFENE_STATI,
                                         arbeitsgang__plan_fixiert=True, arbeitsgang__plan_start__isnull=False,
                                         datum__gte=ab, arbeitsplatz__isnull=False)
                 .exclude(arbeitsgang__status=AG.ERLEDIGT)
                 .values_list("arbeitsplatz_id", "datum").annotate(m=Sum("minuten")))
        for ap_id, tag, m in werte:
            self.fix_belegt[(ap_id, tag)] = m
        self._material_lesen()
        self._hinweise_stammdaten()

    def _material_lesen(self):
        from apps.einkauf.models import BestellPosition, Bestellung
        from apps.lager.models import Bestand, Bestandsart

        ids = [fa.pk for fa in self.auftraege]
        unter_offen = {Fertigungsauftrag.Status.ENTWURF, *Fertigungsauftrag.OFFENE_STATI}
        self.material = defaultdict(list)       # fa_id → [FAMaterial]
        artikel = set()
        for m in (FAMaterial.objects.filter(auftrag_id__in=ids, soll_menge__gt=F("entnommen_menge"))
                  .select_related("artikel", "unterauftrag").order_by("position")):
            if m.unterauftrag_id and m.unterauftrag.status in unter_offen:
                continue
            self.material[m.auftrag_id].append(m)
            artikel.add(m.artikel_id)
        self.bestand = {r["artikel"]: r["menge"] or NULL for r in Bestand.objects.filter(
            artikel_id__in=artikel, bestandsart=Bestandsart.FREI).values("artikel").annotate(menge=Sum("menge"))}
        self.zulauf = defaultdict(list)         # artikel_id → [BestellPosition]
        for bp in (BestellPosition.objects.filter(artikel_id__in=artikel, bestellung__typ=Bestellung.Typ.BESTELLUNG,
                                                  bestellung__status__in=Bestellung.OFFENE_STATI, erledigt=False,
                                                  menge__gt=F("geliefert_menge"))
                   .select_related("bestellung")):
            self.zulauf[bp.artikel_id].append(bp)

    def _hinweise_stammdaten(self):
        ohne_ag = [fa.nummer for fa in self.auftraege if not [ag for ag in fa._ags if ag.status != AG.ERLEDIGT]]
        ohne_termin = [fa.nummer for fa in self.auftraege if fa.termin is None]
        ohne_ap = sorted({fa.nummer for fa in self.auftraege for ag in fa._ags
                          if ag.status != AG.ERLEDIGT and ag.arbeitsplatz_id is None})
        nie = [fa.nummer for fa in self.auftraege if fa.terminiert_am is None]
        for liste, text in ((ohne_ag, "ohne offene Arbeitsgänge (nicht planbar)"),
                            (ohne_termin, "ohne Endtermin (Gefährdung nicht beurteilbar)"),
                            (ohne_ap, "mit Arbeitsgängen ohne Arbeitsplatz (Standardschicht, unbegrenzt)"),
                            (nie, "noch nie terminiert (produktiver Planstand fehlt)")):
            if liste:
                self.hinweise.append(_hinweis(f"{len(liste)} Auftrag/Aufträge {text}", liste))


def _hinweis(text, nummern=()):
    nummern = list(nummern)
    rest = f" … (+{len(nummern) - 10})" if len(nummern) > 10 else ""
    return f"{text}: {', '.join(nummern[:10])}{rest}" if nummern else text


# ---------------------------------------------------------------------------------------------- Material

def _materialtermine(daten, verzug):
    """{fa_id: (frühester Liefertag, Artikeltext)} aus kumuliertem Bedarf; ``verzug`` = Liste der Materialannahmen.

    → (termine, hinweise, betroffene_fa_ids) – betroffen = Auftrag hängt an einer verspäteten Position."""
    def termin_von(bp):
        t = bp.termin
        if t is None:
            return None
        tage = max((a["verzug_tage"] or 0 for a in verzug if a["artikel_id"] == bp.artikel_id
                    and a["bestellung_id"] in (None, bp.bestellung_id)), default=0)
        return t + timedelta(days=tage), tage > 0

    zulauf = {}
    for art_id, liste in daten.zulauf.items():
        zeilen = []
        for bp in liste:
            tv = termin_von(bp)
            zeilen.append((tv[0] if tv else None, tv[1] if tv else False, bp))
        zeilen.sort(key=lambda z: (z[0] or date.max, z[2].bestellung.nummer or "", z[2].pk))
        zulauf[art_id] = zeilen
    kumuliert = defaultdict(lambda: NULL)
    termine, ungedeckt, ohne_termin, betroffen = {}, set(), set(), set()
    for fa in daten.auftraege:
        for m in daten.material.get(fa.pk, ()):
            kumuliert[m.artikel_id] += m.offen_menge
            bedarf = kumuliert[m.artikel_id] - daten.bestand.get(m.artikel_id, NULL)
            if bedarf <= 0:
                continue
            summe, deckung = NULL, None
            for tag, verspaetet, bp in zulauf.get(m.artikel_id, ()):
                summe += bp.offen_menge
                if summe >= bedarf:
                    deckung = (tag, verspaetet, bp)
                    break
            if deckung is None:
                ungedeckt.add(fa.nummer)
                continue
            tag, verspaetet, bp = deckung
            if tag is None:
                ohne_termin.add(fa.nummer)
                continue
            if verspaetet:
                betroffen.add(fa.pk)
            if fa.pk not in termine or tag > termine[fa.pk][0]:
                termine[fa.pk] = (tag, f"{m.artikel.artikelnummer} (Bestellung "
                                      f"{bp.bestellung.nummer or bp.bestellung_id})")
    hinweise = []
    if ungedeckt:
        hinweise.append(_hinweis(f"{len(ungedeckt)} Auftrag/Aufträge mit Material, das weder Bestand noch offene "
                                 "Bestellungen decken (keine Startgrenze)", sorted(ungedeckt)))
    if ohne_termin:
        hinweise.append(_hinweis(f"{len(ohne_termin)} Auftrag/Aufträge hängen an Bestellungen ohne Liefertermin "
                                 "(keine Startgrenze)", sorted(ohne_termin)))
    return termine, hinweise, betroffen


# ---------------------------------------------------------------------------------------------- Planung

def _planen(daten, kal, materialtermine):
    """Plant alle Aufträge in ein gemeinsames Belegungsbild → ({fa_id: Ergebnis}, belegt, fehler)."""
    belegt = defaultdict(lambda: NULL, daten.fix_belegt)
    planer = _Planer(kal=kal, belegt=belegt)
    tz = timezone.get_current_timezone()
    ergebnis, fehler = {}, []
    for fa in daten.auftraege:
        ab = daten.jetzt
        if fa.starttermin:
            ab = max(ab, timezone.make_aware(datetime.combine(fa.starttermin, time.min), tz))
        mt = materialtermine.get(fa.pk)
        if mt:
            ab = max(ab, timezone.make_aware(datetime.combine(mt[0], time.min), tz))
        marke = len(planer.journal)
        try:
            _vorwaerts_planen(planer, fa, True, ab)
        except ProduktionFehler as exc:
            planer.zuruecksetzen(marke)
            fehler.append(f"{fa.nummer}: {exc}")
            ergebnis[fa.pk] = {"ende": None, "start": None, "material": mt}
            continue
        offen = [ag for ag in fa._ags if ag.status != AG.ERLEDIGT and ag.plan_start is not None]
        ergebnis[fa.pk] = {"start": min((ag.plan_start for ag in offen), default=None),
                           "ende": max((ag.plan_ende for ag in offen), default=None), "material": mt}
    return ergebnis, belegt, fehler


def _auslastung(aps, kal, belegt, von, bis):
    tage = [von + timedelta(days=i) for i in range((bis - von).days + 1)]
    werte = {}
    for ap in aps:
        kap = sum((kal.minuten(ap, t) for t in tage), NULL)
        last = sum((belegt.get((ap.pk, t), NULL) for t in tage), NULL)
        werte[ap.pk] = (kap, last)
    return werte


def _stufe(prozent, kap, last):
    if last > 0 and kap <= 0:
        return "ueber"
    if prozent is None:
        return ""
    return "ueber" if prozent > STUFE_UEBER else "hoch" if prozent > STUFE_HOCH else ""


def _h(minuten):
    return str(runden(minuten / 60, 1))


def _gefaehrdet(fa, ende):
    return bool(fa.termin and ende and ende > fa.termin)


# ---------------------------------------------------------------------------------------------- Einstieg

def annahmen_pruefen(von, bis):
    if bis < von:
        raise SzenarioFehler("Das Ende des Betrachtungszeitraums liegt vor dem Beginn.")
    if (bis - von).days + 1 > max_tage():
        raise SzenarioFehler(f"Der Betrachtungszeitraum ist auf {max_tage()} Tage begrenzt "
                             "(Einstellung ERP_SZENARIO_MAX_TAGE).")


def simulieren(von, bis, annahmen):
    """Rechnet Basis und Szenario → Dict mit ``ergebnis`` (JSON-fähig), Summen und ``hinweise``.

    ``annahmen`` = Liste von ``Annahme.abbild()``-Dicts. Schreibt nichts in die Datenbank."""
    annahmen_pruefen(von, bis)
    start = _zeit.monotonic()
    jetzt = timezone.now()
    daten = _Daten(jetzt)

    material_annahmen = [a for a in annahmen if a["art"] == A.MATERIAL]
    mt_basis, mat_hinweise, _ = _materialtermine(daten, [])
    mt_sz, _, mat_betroffen = _materialtermine(daten, material_annahmen)

    kal_basis = Kalender()
    aps_alle = list(kal_basis.arbeitsplaetze.values())
    kal_sz = SzenarioKalender(aps_alle, annahmen)
    basis, belegt_b, fehler_b = _planen(daten, kal_basis, mt_basis)
    szenario, belegt_s, fehler_s = _planen(daten, kal_sz, mt_sz)

    # Arbeitsplätze, die eine Kapazitätsannahme betrifft (für die Begründung je Auftrag)
    kap_aps = {a["arbeitsplatz_id"] for a in annahmen if a["art"] in (A.ZUSATZSCHICHT, A.AUSFALL)}
    alle_aps = None in kap_aps

    zeilen = []
    summen = {"auftraege": len(daten.auftraege), "verschoben": 0, "frueher": 0, "neu_gefaehrdet": 0,
              "entlastet": 0, "max_verschiebung_tage": 0}
    for fa in daten.auftraege:
        b, s = basis[fa.pk], szenario[fa.pk]
        b_ende, s_ende = _tag(b["ende"]), _tag(s["ende"])
        delta = (s_ende - b_ende).days if b_ende and s_ende else None
        b_gef, s_gef = _gefaehrdet(fa, b_ende), _gefaehrdet(fa, s_ende)
        gruende = []
        if fa.pk in mat_betroffen and s["material"]:
            gruende.append(f"Material {s['material'][1]} erst ab {_d(s['material'][0])}")
        ags_ap = {ag.arbeitsplatz_id for ag in fa._ags if ag.status != AG.ERLEDIGT and not _fixiert(ag)}
        treffer = sorted({kal_sz.arbeitsplatz(i).code for i in ags_ap if i is not None and (alle_aps or i in kap_aps)})
        if treffer:
            gruende.append(f"Kapazitätsannahme an {', '.join(treffer)}")
        if delta and not gruende:
            gruende.append("Folgeeffekt (Kapazität durch andere Aufträge verdrängt bzw. frei geworden)")
        if b["ende"] is None or s["ende"] is None:
            gruende.append("nicht planbar (siehe Datenhinweise)")
        if delta and delta > 0:
            summen["verschoben"] += 1
        elif delta and delta < 0:
            summen["frueher"] += 1
        if s_gef and not b_gef:
            summen["neu_gefaehrdet"] += 1
        elif b_gef and not s_gef:
            summen["entlastet"] += 1
        if delta and abs(delta) > abs(summen["max_verschiebung_tage"]):
            summen["max_verschiebung_tage"] = delta
        zeilen.append({
            "id": fa.pk, "nummer": fa.nummer, "artikel": f"{fa.artikel.artikelnummer} {fa.artikel.bezeichnung}",
            "termin": fa.termin.isoformat() if fa.termin else None,
            "basis_ende": b["ende"].isoformat() if b["ende"] else None,
            "szenario_ende": s["ende"].isoformat() if s["ende"] else None,
            "basis_tag": b_ende.isoformat() if b_ende else None,
            "szenario_tag": s_ende.isoformat() if s_ende else None,
            "verschiebung_tage": delta, "basis_gefaehrdet": b_gef, "szenario_gefaehrdet": s_gef,
            "geaendert": bool(delta) or b_gef != s_gef, "grund": "; ".join(gruende)})

    aus_b = _auslastung(aps_alle, kal_basis, belegt_b, von, bis)
    aus_s = _auslastung(aps_alle, kal_sz, belegt_s, von, bis)
    plaetze = []
    for ap in sorted(aps_alle, key=lambda x: x.code):
        (kb, lb), (ks, ls) = aus_b[ap.pk], aus_s[ap.pk]
        if not ap.aktiv and not (lb or ls):
            continue
        pb, ps = runden(quote(lb, kb), 1), runden(quote(ls, ks), 1)
        plaetze.append({
            "id": ap.pk, "code": ap.code, "bezeichnung": ap.bezeichnung,
            "basis_kap_h": _h(kb), "basis_last_h": _h(lb), "basis_prozent": str(pb) if pb is not None else None,
            "basis_stufe": _stufe(pb, kb, lb),
            "szenario_kap_h": _h(ks), "szenario_last_h": _h(ls), "szenario_prozent": str(ps) if ps is not None else None,
            "szenario_stufe": _stufe(ps, ks, ls),
            "geaendert": kb != ks or abs(lb - ls) > Decimal("0.5")})

    hinweise = daten.hinweise + mat_hinweise
    for titel, fehler in (("Basis", fehler_b), ("Szenario", fehler_s)):
        if fehler:
            hinweise.append(_hinweis(f"{len(fehler)} Auftrag/Aufträge in der {titel} nicht planbar",
                                     [f.split(":")[0] for f in fehler]))
    for a in material_annahmen:
        if not any(bp.bestellung_id == a["bestellung_id"] or a["bestellung_id"] is None
                   for bp in daten.zulauf.get(a["artikel_id"], ())):
            hinweise.append(f"Annahme „{a['text']}“: kein offener Bedarf mit passender offener Bestellung – "
                            "ohne Wirkung.")
    return {
        "ergebnis": {"stand": jetzt.isoformat(), "von": von.isoformat(), "bis": bis.isoformat(),
                     "auftraege": zeilen, "arbeitsplaetze": plaetze},
        "hinweise": hinweise, "dauer_ms": int((_zeit.monotonic() - start) * 1000), **summen}
