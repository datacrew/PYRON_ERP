"""Terminierung, Neuplanung, Umplanung, Auslastung und Plan/Ist (Kapazitätsplanung, Feature 8).

Planungsmodell (bewusst einfach und nachvollziehbar):

* **Tagesraster.** Ein Arbeitsgang belegt je Arbeitsplatz und Tag Minuten (``Belegung``); die Kapazität eines Tages
  kommt aus ``kalender.Kalender`` (Schichtmodell, Betriebskalender, Ausfallzeiten, Anzahl, Effizienz). Uhrzeiten
  (``plan_start``/``plan_ende``) werden innerhalb der Schicht anteilig berechnet – bei bereits belegten Tagen
  näherungsweise (die vorhandene Belegung wird an den Schichtbeginn gelegt).
* **Reihenfolge.** Arbeitsgänge eines Auftrags laufen nacheinander (keine Überlappung/Splittung auf mehrere Plätze).
* **Vorwärts** ab Starttermin bzw. jetzt; **rückwärts** vom Endtermin (Schichtende) – liegt der Start dann in der
  Vergangenheit, wird automatisch vorwärts terminiert und ein Hinweis zurückgegeben.
* **Begrenzte Kapazität** berücksichtigt die Belegungen anderer offener Aufträge (Überlast schiebt nach hinten),
  **unbegrenzte** nur die Schichtzeiten (Überlast wird in der Kapazitätsübersicht sichtbar). Arbeitsplätze mit
  „Kapazität begrenzt = nein“ werden immer unbegrenzt geplant.
* **Fixierte** Arbeitsgänge (z. B. nach manueller Umplanung) behalten ihren Termin; erledigte behalten ihre
  letzte Belegung als historischen Planstand.

Planungsdaten sind keine Buchungen: Bestände, Akkord, Rückmeldungen und Kosten bleiben unberührt. Manuelle
Umplanungen werden unveränderbar protokolliert (``Umplanung``).
"""
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.stammdaten.models import Arbeitsplatz

from .kalender import Kalender
from .models import Belegung, FAArbeitsgang, Fertigungsauftrag, ProduktionFehler, Stempelung, Umplanung

NULL = Decimal(0)
EPS = Decimal("0.01")
ZWEI = Decimal("0.01")
EIN = Decimal("0.1")
VORWAERTS, RUECKWAERTS = "vorwaerts", "rueckwaerts"
RICHTUNGEN = {VORWAERTS: "vorwärts", RUECKWAERTS: "rückwärts"}
S = Fertigungsauftrag.Status
AG = FAArbeitsgang.Status

STUFE_HOCH = Decimal(85)
STUFE_UEBER = Decimal(100)


class _NichtHaltbar(Exception):
    """Rückwärtsterminierung würde in der Vergangenheit beginnen."""


def horizont_tage():
    return int(getattr(settings, "ERP_KAPAZITAET_HORIZONT_TAGE", 730))


def job_ab():
    return int(getattr(settings, "ERP_KAPAZITAET_JOB_AB", 30))


def offene_belegungen():
    """Belegungen, die Kapazität binden: offene Arbeitsgänge offener Aufträge."""
    return Belegung.objects.filter(arbeitsgang__auftrag__status__in=Fertigungsauftrag.OFFENE_STATI).exclude(
        arbeitsgang__status=AG.ERLEDIGT)


def _belegt_laden():
    """{(arbeitsplatz_id, tag): Minuten} aller kapazitätsbindenden Belegungen ab gestern (eine Abfrage)."""
    ab = timezone.localdate() - timedelta(days=1)
    werte = (offene_belegungen().filter(datum__gte=ab, arbeitsplatz__isnull=False)
             .values_list("arbeitsplatz_id", "datum").annotate(m=Sum("minuten")))
    belegt = defaultdict(lambda: NULL)
    for ap_id, tag, m in werte:
        belegt[(ap_id, tag)] = m
    return belegt


class _Planer:
    """Plant Arbeitsgänge in ein gemeinsames Belegungsbild (Kalender + bereits belegte Minuten)."""

    def __init__(self, kal=None, belegt=None):
        self.kal = kal or Kalender()
        self.belegt = _belegt_laden() if belegt is None else belegt
        self.journal = []

    def _buchen(self, ap, tag, minuten):
        if ap is not None:
            self.belegt[(ap.pk, tag)] += minuten
            self.journal.append(((ap.pk, tag), minuten))

    def zuruecksetzen(self, marke):
        while len(self.journal) > marke:
            key, m = self.journal.pop()
            self.belegt[key] -= m

    def _kontext(self, ag, begrenzt):
        ap = self.kal.arbeitsplatz(ag.arbeitsplatz_id)
        return ap, bool(begrenzt and ap is not None and ap.kapazitaet_begrenzt)

    def _fehler_horizont(self, ag, ap):
        return ProduktionFehler(
            f"Arbeitsgang {ag.position} ({ap or 'ohne Arbeitsplatz'}): keine ausreichende Kapazität im Planungs"
            f"horizont von {horizont_tage()} Tagen – Schichtmodell, Ausfallzeiten und Betriebskalender prüfen.")

    def vorwaerts(self, ag, ab, begrenzt):
        """Plant ``ag`` ab Zeitpunkt ``ab`` → (Belegungen, Ende)."""
        ap, begrenzt = self._kontext(ag, begrenzt)
        rest = ag.rest_min()
        ag.plan_minuten = rest.quantize(ZWEI)
        if rest <= 0:
            ag.plan_start = ag.plan_ende = ab
            return [], ab
        tag, anteil = self.kal.anteil(ap, ab)
        grenze = tag + timedelta(days=horizont_tage())
        zeilen, start, ende = [], None, ab
        while rest > 0:
            if tag > grenze:
                raise self._fehler_horizont(ag, ap)
            kap = self.kal.minuten(ap, tag)
            if kap > 0:
                beginn = anteil
                if begrenzt:
                    beginn = max(anteil, self.belegt[(ap.pk, tag)] / kap)
                frei = kap * (1 - beginn)
                if frei > EPS:
                    nimm = min(rest, frei)
                    start = start or self.kal.uhrzeit(ap, tag, beginn)
                    ende = self.kal.uhrzeit(ap, tag, beginn + nimm / kap)
                    zeilen.append(Belegung(arbeitsgang=ag, arbeitsplatz=ap, datum=tag, minuten=nimm.quantize(ZWEI)))
                    self._buchen(ap, tag, nimm)
                    rest -= nimm
                    if rest <= EPS:
                        break
            tag, anteil = tag + timedelta(days=1), NULL
        ag.plan_start, ag.plan_ende = start, ende
        return zeilen, ende

    def rueckwaerts(self, ag, bis, begrenzt, frueheste):
        """Plant ``ag`` so, dass er bis ``bis`` fertig ist → (Belegungen, Start). ``frueheste`` = Untergrenze."""
        ap, begrenzt = self._kontext(ag, begrenzt)
        rest = ag.rest_min()
        ag.plan_minuten = rest.quantize(ZWEI)
        if rest <= 0:
            ag.plan_start = ag.plan_ende = bis
            return [], bis
        tag, anteil = self.kal.anteil(ap, bis)
        untergrenze = timezone.localtime(frueheste).date()
        zeilen, start, ende = [], bis, None
        while rest > 0:
            if tag < untergrenze:
                raise _NichtHaltbar()
            kap = self.kal.minuten(ap, tag)
            if kap > 0:
                schluss = anteil
                if begrenzt:
                    schluss = min(anteil, 1 - self.belegt[(ap.pk, tag)] / kap)
                frei = kap * schluss
                if frei > EPS:
                    nimm = min(rest, frei)
                    ende = ende or self.kal.uhrzeit(ap, tag, schluss)
                    start = self.kal.uhrzeit(ap, tag, schluss - nimm / kap)
                    zeilen.append(Belegung(arbeitsgang=ag, arbeitsplatz=ap, datum=tag, minuten=nimm.quantize(ZWEI)))
                    self._buchen(ap, tag, nimm)
                    rest -= nimm
                    if rest <= EPS:
                        break
            tag, anteil = tag - timedelta(days=1), Decimal(1)
        if start < frueheste:
            raise _NichtHaltbar()
        ag.plan_start, ag.plan_ende = start, ende
        return zeilen, start


def _fixiert(ag):
    return ag.plan_fixiert and ag.plan_start is not None


def _offene_gaenge(fa):
    ags = list(fa.arbeitsgaenge.order_by("position"))
    for ag in ags:
        ag.auftrag = fa
    return ags


def _speichern(fa, geplant, belegungen, art):
    """Schreibt Planfelder und Belegungen; Spanne des Auftrags aus allen nicht erledigten Arbeitsgängen."""
    Belegung.objects.bulk_create(belegungen)
    FAArbeitsgang.objects.bulk_update(geplant, ["plan_start", "plan_ende", "plan_minuten"])
    spanne = [ag for ag in fa._ags if ag.status != AG.ERLEDIGT and ag.plan_start is not None]
    fa.plan_start = min((ag.plan_start for ag in spanne), default=None)
    fa.plan_ende = max((ag.plan_ende for ag in spanne), default=None)
    fa.terminiert_am = timezone.now()
    fa.terminierung = art[:40]
    fa.save(update_fields=["plan_start", "plan_ende", "terminiert_am", "terminierung"])


def _pruefen_offen(fa):
    if fa.status not in Fertigungsauftrag.OFFENE_STATI:
        raise ProduktionFehler("Nur freigegebene, noch offene Aufträge können terminiert werden.")


@transaction.atomic
def terminieren(fa, richtung=VORWAERTS, begrenzt=True, start=None, benutzer=None, *, planer=None):
    """Terminiert alle offenen, nicht fixierten Arbeitsgänge eines Auftrags → Ergebnis-Dict (mit ``hinweis``)."""
    if richtung not in RICHTUNGEN:
        raise ProduktionFehler("Unbekannte Terminierungsrichtung.")
    fa = Fertigungsauftrag.objects.select_for_update().get(pk=fa.pk)
    _pruefen_offen(fa)
    fa._ags = _offene_gaenge(fa)
    if not fa._ags:
        raise ProduktionFehler("Der Auftrag hat keine Arbeitsgänge – bitte Arbeitsplan hinterlegen.")
    frei = [ag for ag in fa._ags if ag.status != AG.ERLEDIGT and not _fixiert(ag)]
    Belegung.objects.filter(arbeitsgang__in=frei).delete()
    planer = planer or _Planer()
    jetzt = timezone.now()
    hinweis, ausweich = "", False
    if richtung == RUECKWAERTS:
        if fa.termin is None:
            raise ProduktionFehler("Für die Rückwärtsterminierung braucht der Auftrag einen Endtermin.")
        marke = len(planer.journal)
        try:
            belegungen = _rueckwaerts_planen(planer, fa, begrenzt, jetzt)
        except _NichtHaltbar:
            planer.zuruecksetzen(marke)
            richtung, ausweich = VORWAERTS, True
            hinweis = (f"Endtermin {fa.termin:%d.%m.%Y} ist rückwärts nicht haltbar (Start läge in der Vergangenheit) "
                       "– der Auftrag wurde stattdessen vorwärts ab jetzt terminiert.")
    if richtung == VORWAERTS:
        ab = jetzt
        if start is not None:
            ab = max(ab, start)
        elif fa.starttermin:
            ab = max(ab, timezone.make_aware(datetime.combine(fa.starttermin, time.min)))
        belegungen = _vorwaerts_planen(planer, fa, begrenzt, ab)
    art = f"{RICHTUNGEN[richtung]}, {'begrenzt' if begrenzt else 'unbegrenzt'}" + (" (Ausweich)" if ausweich else "")
    _speichern(fa, frei, belegungen, art)
    gefaehrdet = fa.termin_gefaehrdet
    if gefaehrdet and not hinweis:
        hinweis = (f"Geplantes Ende {timezone.localtime(fa.plan_ende):%d.%m.%Y} liegt nach dem Endtermin "
                   f"{fa.termin:%d.%m.%Y}.")
    veroeffentlichen("produktion.terminiert", auftrag=fa, richtung=richtung, begrenzt=begrenzt, benutzer=benutzer)
    return {"auftrag": fa, "richtung": richtung, "begrenzt": begrenzt, "plan_start": fa.plan_start,
            "plan_ende": fa.plan_ende, "gefaehrdet": gefaehrdet, "ausweich": ausweich, "hinweis": hinweis}


def _vorwaerts_planen(planer, fa, begrenzt, ab, nach_position=None):
    belegungen, cursor = [], ab
    for ag in fa._ags:
        if ag.status == AG.ERLEDIGT or (nach_position is not None and ag.position <= nach_position):
            continue
        if _fixiert(ag):
            cursor = max(cursor, ag.plan_ende or ag.plan_start)
            continue
        if ag.status != AG.OFFEN:  # läuft/unterbrochen: Rest frühestens ab jetzt
            cursor = max(cursor, timezone.now())
        zeilen, cursor = planer.vorwaerts(ag, cursor, begrenzt)
        belegungen += zeilen
    return belegungen


def _rueckwaerts_planen(planer, fa, begrenzt, frueheste):
    bis = timezone.make_aware(datetime.combine(fa.termin, time(23, 59, 59)))
    belegungen, cursor = [], bis
    for ag in reversed(fa._ags):
        if ag.status == AG.ERLEDIGT:
            continue
        if _fixiert(ag):
            cursor = min(cursor, ag.plan_start)
            continue
        zeilen, cursor = planer.rueckwaerts(ag, cursor, begrenzt, frueheste)
        belegungen += zeilen
    return belegungen


def neuplanung(auftraege=None, richtung=VORWAERTS, begrenzt=True, benutzer=None, fortschritt=None):
    """Plant alle (bzw. die angegebenen) offenen Aufträge in der Reihenfolge Endtermin → Starttermin → Nummer neu.

    Frühere Termine erhalten so zuerst Kapazität. Fixierte Arbeitsgänge bleiben stehen. Fehler einzelner Aufträge
    (z. B. Arbeitsplatz ohne Schichtzeit) werden gesammelt, die übrigen Aufträge trotzdem geplant."""
    qs = Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI)
    if auftraege is not None:
        qs = qs.filter(pk__in=[getattr(a, "pk", a) for a in auftraege])
    fas = list(qs.order_by(F("termin").asc(nulls_last=True), F("starttermin").asc(nulls_last=True), "nummer"))
    with transaction.atomic():
        (Belegung.objects.filter(arbeitsgang__auftrag__in=fas).exclude(arbeitsgang__status=AG.ERLEDIGT)
         .exclude(arbeitsgang__plan_fixiert=True, arbeitsgang__plan_start__isnull=False).delete())
        planer = _Planer()
        ergebnis = {"auftraege": len(fas), "geplant": 0, "ausweich": 0, "gefaehrdet": 0, "fehler": []}
        for i, fa in enumerate(fas, 1):
            try:
                r = terminieren(fa, richtung, begrenzt, benutzer=benutzer, planer=planer)
            except ProduktionFehler as exc:
                ergebnis["fehler"].append(f"{fa.nummer}: {exc}")
            else:
                ergebnis["geplant"] += 1
                ergebnis["ausweich"] += int(r["ausweich"])
                ergebnis["gefaehrdet"] += int(r["gefaehrdet"])
            if fortschritt and (i % 10 == 0 or i == len(fas)):
                fortschritt(int(i * 100 / max(len(fas), 1)), f"{i} von {len(fas)} Aufträgen geplant")
    return ergebnis


@transaction.atomic
def umplanen(ag, neu_start, neu_arbeitsplatz=None, grund="", benutzer=None, fixieren=True):
    """Verschiebt einen Arbeitsgang (und setzt ihn ggf. auf einen anderen Arbeitsplatz um).

    Der Arbeitsgang wird genau ab ``neu_start`` eingeplant (ohne Rücksicht auf andere Belegungen – Überlast wird in
    der Kapazitätsübersicht sichtbar) und standardmäßig fixiert; nachfolgende, nicht fixierte Arbeitsgänge werden
    vorwärts mit begrenzter Kapazität nachgezogen. Jede Umplanung wird unveränderbar protokolliert."""
    grund = (grund or "").strip()
    if not grund:
        raise ProduktionFehler("Bitte einen Grund für die Umplanung angeben.")
    if neu_start is None:
        raise ProduktionFehler("Bitte einen neuen Start angeben.")
    ag = FAArbeitsgang.objects.select_for_update().select_related("auftrag").get(pk=ag.pk)
    fa = ag.auftrag
    _pruefen_offen(fa)
    if ag.status == AG.ERLEDIGT:
        raise ProduktionFehler("Erledigte Arbeitsgänge können nicht umgeplant werden.")
    if neu_start < timezone.now() - timedelta(minutes=5):
        raise ProduktionFehler("Der neue Start liegt in der Vergangenheit.")
    alt_ap_id = ag.arbeitsplatz_id
    if neu_arbeitsplatz is not None and neu_arbeitsplatz.pk != alt_ap_id:
        if ag.status != AG.OFFEN:
            raise ProduktionFehler("Der Arbeitsplatz kann nur bei noch nicht begonnenen Arbeitsgängen geändert werden.")
        if not neu_arbeitsplatz.aktiv:
            raise ProduktionFehler("Der gewählte Arbeitsplatz ist nicht aktiv.")
        ag.arbeitsplatz = neu_arbeitsplatz
    Umplanung.objects.create(arbeitsgang=ag, benutzer=benutzer if getattr(benutzer, "is_authenticated", False) else None,
                             alt_start=ag.plan_start, neu_start=neu_start, alt_arbeitsplatz_id=alt_ap_id,
                             neu_arbeitsplatz_id=ag.arbeitsplatz_id, grund=grund[:300])
    ag.plan_fixiert = bool(fixieren)
    ag.save(update_fields=["arbeitsplatz", "plan_fixiert"])

    fa._ags = _offene_gaenge(fa)
    ag = next(x for x in fa._ags if x.pk == ag.pk)
    folge = [x for x in fa._ags if x.position > ag.position and x.status != AG.ERLEDIGT and not _fixiert(x)]
    Belegung.objects.filter(arbeitsgang__in=[ag, *folge]).delete()
    planer = _Planer()
    belegungen, ende = planer.vorwaerts(ag, neu_start, begrenzt=False)
    belegungen += _vorwaerts_planen(planer, fa, True, ende, nach_position=ag.position)
    art = fa.terminierung or "manuell"
    if "umgeplant" not in art:
        art = f"{art}, umgeplant"
    _speichern(fa, [ag, *folge], belegungen, art)
    veroeffentlichen("produktion.umgeplant", arbeitsgang=ag, benutzer=benutzer)
    return ag


# ------------------------------------------------------------------ Auswertung

def _stufe(prozent, kapazitaet, belastung):
    if belastung > 0 and kapazitaet <= 0:
        return "ueber"
    if prozent is None:
        return ""
    if prozent > STUFE_UEBER:
        return "ueber"
    if prozent > STUFE_HOCH:
        return "hoch"
    return ""


def _h(minuten):
    return (minuten / 60).quantize(EIN)


def _prozent(belastung, kapazitaet):
    return (belastung / kapazitaet * 100).quantize(EIN) if kapazitaet > 0 else None


def spalten(von, bis, raster="tag"):
    """Zeitraster: Liste von {schluessel, label, von, bis} je Tag bzw. Kalenderwoche."""
    tage = [von + timedelta(days=i) for i in range((bis - von).days + 1)]
    if raster != "kw":
        wt = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
        return [{"schluessel": t, "label": f"{wt[t.weekday()]} {t:%d.%m.}", "von": t, "bis": t,
                 "wochenende": t.weekday() >= 5} for t in tage]
    wochen = {}
    for t in tage:
        j, w, _ = t.isocalendar()
        s = wochen.setdefault((j, w), {"schluessel": (j, w), "label": f"KW {w:02d}/{j}", "von": t, "bis": t,
                                       "wochenende": False})
        s["bis"] = t
    return list(wochen.values())


def auslastung(von, bis, raster="tag", arbeitsplaetze=None):
    """Kapazität und geplante Belastung je Arbeitsplatz und Tag/KW (konstante Anzahl Abfragen).

    → {"spalten": [...], "zeilen": [{arbeitsplatz, zellen: [{kapazitaet, belastung, prozent, stufe}], …}],
       "gesamt": {...}} – Minuten; Stufe „hoch“ > 85 %, „ueber“ > 100 % bzw. Belastung ohne Kapazität."""
    if arbeitsplaetze is None:
        arbeitsplaetze = Arbeitsplatz.objects.filter(aktiv=True).select_related("schichtmodell").order_by("code")
    aps = list(arbeitsplaetze)
    kal = Kalender(aps)
    last = defaultdict(lambda: NULL)
    for ap_id, tag, m in (offene_belegungen().filter(datum__range=(von, bis), arbeitsplatz__in=aps)
                          .values_list("arbeitsplatz_id", "datum").annotate(m=Sum("minuten"))):
        last[(ap_id, tag)] = m
    raster_spalten = spalten(von, bis, raster)
    zeilen, gk, gb = [], NULL, NULL
    for ap in aps:
        zellen, sk, sb = [], NULL, NULL
        for sp in raster_spalten:
            k = b = NULL
            for i in range((sp["bis"] - sp["von"]).days + 1):
                t = sp["von"] + timedelta(days=i)
                k += kal.minuten(ap, t)
                b += last[(ap.pk, t)]
            p = _prozent(b, k)
            zellen.append({"kapazitaet": k.quantize(EIN), "belastung": b.quantize(EIN), "prozent": p,
                           "kap_h": _h(k), "last_h": _h(b),
                           "stufe": _stufe(p, k, b), "von": sp["von"], "bis": sp["bis"]})
            sk, sb = sk + k, sb + b
        p = _prozent(sb, sk)
        zeilen.append({"arbeitsplatz": ap, "zellen": zellen, "kapazitaet": sk.quantize(EIN), "kap_h": _h(sk),
                       "last_h": _h(sb),
                       "belastung": sb.quantize(EIN), "prozent": p, "stufe": _stufe(p, sk, sb),
                       "ueberlast_tage": sum(1 for z in zellen if z["stufe"] == "ueber")})
        gk, gb = gk + sk, gb + sb
    p = _prozent(gb, gk)
    return {"spalten": raster_spalten, "zeilen": zeilen, "von": von, "bis": bis, "raster": raster,
            "gesamt": {"kapazitaet": gk.quantize(EIN), "belastung": gb.quantize(EIN), "prozent": p,
                       "kap_h": _h(gk), "last_h": _h(gb),
                       "stufe": _stufe(p, gk, gb)}}


def plan_ist(fa):
    """Plan/Ist je Arbeitsgang: Vorgabezeit (Soll) und Planspanne gegen gestempelte Zeit (Ist) – zwei Abfragen."""
    ags = list(fa.arbeitsgaenge.select_related("arbeitsplatz").order_by("position"))
    ist = defaultdict(lambda: {"min": NULL, "beginn": None, "ende": None, "offen": False})
    for st in Stempelung.objects.filter(arbeitsgang__auftrag=fa).only("arbeitsgang_id", "beginn", "ende"):
        d = ist[st.arbeitsgang_id]
        d["min"] += st.dauer_min
        d["beginn"] = min(filter(None, [d["beginn"], st.beginn]))
        if st.ende is None:
            d["offen"] = True
        else:
            d["ende"] = max(filter(None, [d["ende"], st.ende]))
    zeilen, s_soll, s_ist = [], NULL, NULL
    for ag in ags:
        ag.auftrag = fa
        d = ist[ag.pk]
        soll = ag.vorgabe_min().quantize(EIN)
        ist_min = d["min"].quantize(EIN)
        ende_ist = d["ende"] if ag.status == AG.ERLEDIGT else None
        verzug = None
        if ag.plan_ende:
            bezug = ende_ist or (timezone.now() if ag.status != AG.ERLEDIGT else None)
            if bezug and (ende_ist or bezug > ag.plan_ende):
                verzug = (timezone.localtime(bezug).date() - timezone.localtime(ag.plan_ende).date()).days
        zeilen.append({"arbeitsgang": ag, "soll": soll, "ist": ist_min, "abweichung": ist_min - soll,
                       "prozent": _prozent(ist_min, soll), "plan_start": ag.plan_start, "plan_ende": ag.plan_ende,
                       "ist_beginn": d["beginn"], "ist_ende": ende_ist, "laeuft": d["offen"], "verzug_tage": verzug})
        s_soll, s_ist = s_soll + soll, s_ist + ist_min
    return {"zeilen": zeilen, "soll": s_soll, "ist": s_ist, "abweichung": s_ist - s_soll,
            "prozent": _prozent(s_ist, s_soll)}
