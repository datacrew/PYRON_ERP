"""Fachlogik Schicht- und Personalplanung (P6 C3).

Ablauf eines Plans: **erstellen** (Einsätze von Hand oder aus Schichtmodellen) → **prüfen** (Warnungen) →
**freigeben** (unveränderlich, Prüfsumme). Änderungen nach der Freigabe gehen über einen genehmigten Schichttausch
oder eine neue Planversion, die den Vorgänger beim Freigeben ersetzt.

Warnungen sperren nie. Jede Warnung nennt ihre Regel (z. B. „§ 5 ArbZG“, „Mindestbesetzung“,
„Pflichtqualifikation“); sie sind Hinweise auf Basis des Plans und ersetzen keine rechtliche Prüfung.

Annahmen der Arbeitszeitprüfung im Plan:

* geplante Arbeitszeit = Schichtdauer abzüglich der gesetzlichen Mindestpause (§ 4 ArbZG: 30 min über 6 h,
  45 min über 9 h) – die Pause muss in der Schicht liegen;
* ein Arbeitstag ist der Beginntag der Schicht (Nachtschicht zählt zum Beginntag, wie in der Zeiterfassung);
* geprüft werden alle wirksamen Einsätze der Person aus freigegebenen Plänen aller Linien plus dem geprüften Plan
  (ein Plan ersetzt dabei seinen Vorgänger);
* nicht abgedeckt: Ausgleichszeitraum (Durchschnitt 8 h in 6 Monaten), Jugendarbeitsschutz, Mutterschutz,
  tarifliche oder betriebliche Abweichungen (§ 7 ArbZG), Ausnahmen nach §§ 10–15 ArbZG.
"""
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.apps import apps as django_apps
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.nummernkreise import naechste_nummer

from .models import (Abwesenheit, Bedarf, Einsatz, Modellzuordnung, Plan, SchichtplanFehler, Schichtplanprotokoll,
                     Tausch)

MODUL = "schichtplanung"
MODUL_ABWESENHEIT = "schichtplanung_abwesenheit"
NK_PLAN = "SCHICHTPLAN"
KETTEN_SPERRE = 470842  # pg_advisory_xact_lock-Schlüssel (Personal 470840, Qualifikationen 470841)
MAX_TAGE = 62  # höchstens zwei Monate je Plan
RUHEZEIT_MIN = 11 * 60
HINWEIS_RECHT = ("Die Warnungen sind Hinweise auf Basis des Plans und ersetzen keine rechtliche Prüfung. Nicht "
                 "abgedeckt sind u. a. der Ausgleichszeitraum (§ 3 Satz 2 ArbZG), tarifliche Abweichungen (§ 7), "
                 "Ausnahmen nach §§ 10–15 ArbZG, Jugendarbeitsschutz und Mutterschutz.")

DANGER, WARNING, INFO = "danger", "warning", "info"


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def _name(benutzer):
    return benutzer.get_username() if getattr(benutzer, "pk", None) else "System"


def _json(wert):
    if wert is None or isinstance(wert, (bool, int, str)):
        return wert
    if isinstance(wert, (list, tuple)):
        return [_json(w) for w in wert]
    if hasattr(wert, "isoformat"):
        return wert.isoformat()
    return str(wert)


def _std(minuten):
    return f"{minuten / 60:.2f}".replace(".", ",")


# ------------------------------------------------------------------ Protokoll (Hash-Kette)

def pruefsumme_protokoll(p):
    daten = {"zeitpunkt": p.zeitpunkt.isoformat(), "plan": p.plan_id, "aktion": p.aktion, "objekt": p.objekt,
             "daten": p.daten, "grund": p.grund, "benutzer": p.benutzername, "vorgaenger": p.vorgaenger_pruefsumme}
    return hashlib.sha256(json.dumps(daten, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def protokollieren(aktion, *, plan=None, objekt="", daten=None, grund="", benutzer=None):
    """Hängt einen Eintrag an das Schichtplanprotokoll an (serialisiert per Advisory-Lock).

    Abwesenheiten werden ohne Art und Grund protokolliert – das Protokoll ist auch ohne das Recht
    „Schichtplanung – Abwesenheiten“ einsehbar."""
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", [KETTEN_SPERRE])
        vorgaenger = Schichtplanprotokoll.objects.order_by("-pk").values_list("pruefsumme", flat=True).first() or ""
        p = Schichtplanprotokoll(
            zeitpunkt=timezone.now().replace(microsecond=0), plan=plan, aktion=aktion, objekt=objekt[:60],
            daten={k: _json(v) for k, v in (daten or {}).items()}, grund=(grund or "")[:300],
            benutzer=_benutzer(benutzer), benutzername=_name(benutzer), vorgaenger_pruefsumme=vorgaenger)
        p.pruefsumme = pruefsumme_protokoll(p)
        p.save()
    return p


def kette_pruefen():
    fehler, vorher, anzahl = [], "", 0
    for p in Schichtplanprotokoll.objects.order_by("pk").iterator():
        anzahl += 1
        if p.vorgaenger_pruefsumme != vorher:
            fehler.append(f"Schichtplanprotokoll #{p.pk}: Verkettung unterbrochen.")
        if pruefsumme_protokoll(p) != p.pruefsumme:
            fehler.append(f"Schichtplanprotokoll #{p.pk}: Prüfsumme abweichend.")
        vorher = p.pruefsumme
    return anzahl, fehler


def pruefsumme_plan(plan):
    """SHA-256 über Kopf und alle Einsätze eines Plans (Reihenfolge unabhängig von der Erfassung)."""
    einsaetze = sorted([d.isoformat(), s, m, a or 0, b] for d, s, m, a, b in
                       plan.einsaetze.values_list("datum", "schicht_id", "mitarbeiter_id", "arbeitsplatz_id",
                                                  "bemerkung"))
    daten = {"nummer": plan.nummer, "version": plan.version, "vorgaenger": plan.vorgaenger_id,
             "linie": plan.linie_id, "von": plan.von.isoformat(), "bis": plan.bis.isoformat(),
             "bemerkung": plan.bemerkung, "erstellt_von": plan.erstellt_von_id,
             "freigegeben_von": plan.freigegeben_von_id, "einsaetze": einsaetze}
    return hashlib.sha256(json.dumps(daten, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def integritaet_pruefen():
    """Hash-Kette des Protokolls und Prüfsummen aller freigegebenen bzw. ersetzten Pläne → (Anzahl, [Fehler])."""
    anzahl, fehler = kette_pruefen()
    for plan in Plan.objects.filter(status__in=[Plan.Status.FREIGEGEBEN, Plan.Status.ERSETZT]).iterator():
        anzahl += 1
        if pruefsumme_plan(plan) != plan.pruefsumme:
            fehler.append(f"Schichtplan {plan.nummer}: Prüfsumme abweichend.")
    return anzahl, fehler


# ------------------------------------------------------------------ Kalender, Abwesenheiten

def kalender(von, bis):
    """(Feiertage {datum: name}, Tage der Betriebsruhe {datum: bezeichnung}) im Zeitraum."""
    from apps.produktion.models import Betriebskalender
    from apps.zeiterfassung.arbzg import feiertage

    ruhe = dict(Betriebskalender.objects.filter(datum__gte=von, datum__lte=bis, art=Betriebskalender.Art.BETRIEBSRUHE)
                .values_list("datum", "bezeichnung"))
    return feiertage(von, bis), ruhe


def abwesenheiten(von, bis, mitarbeiter_ids=None, stati=(Abwesenheit.Status.GENEHMIGT,)):
    """{mitarbeiter_id: [Abwesenheit, …]} mit Überschneidung zum Zeitraum (eine Abfrage)."""
    qs = Abwesenheit.objects.filter(von__lte=bis, bis__gte=von, status__in=list(stati))
    if mitarbeiter_ids is not None:
        qs = qs.filter(mitarbeiter_id__in=list(mitarbeiter_ids))
    erg = defaultdict(list)
    for a in qs.order_by("von"):
        erg[a.mitarbeiter_id].append(a)
    return erg


def abwesend_am(abw, mitarbeiter_id, tag):
    return next((a for a in abw.get(mitarbeiter_id, ()) if a.von <= tag <= a.bis), None)


# ------------------------------------------------------------------ Wirksame Belegungen

@dataclass
class Belegung:
    """Ein wirksamer Einsatz: Person nach einem genehmigten Tausch, sonst die eingeplante Person."""
    einsatz: Einsatz
    mitarbeiter_id: int
    mitarbeiter: object
    tausch: Tausch = None

    @property
    def datum(self):
        return self.einsatz.datum

    @property
    def schicht(self):
        return self.einsatz.schicht

    @property
    def plan_id(self):
        return self.einsatz.plan_id

    def zeitraum(self):
        return self.einsatz.schicht.zeitraum(self.einsatz.datum)


def _belegungen(einsaetze):
    einsaetze = list(einsaetze)
    tausche = {t.einsatz_id: t for t in Tausch.objects.filter(einsatz__in=[e.pk for e in einsaetze],
                                                              status=Tausch.Status.GENEHMIGT)
               .select_related("uebernehmer")}
    erg = []
    for e in einsaetze:
        t = tausche.get(e.pk)
        if t:
            erg.append(Belegung(e, t.uebernehmer_id, t.uebernehmer, t))
        else:
            erg.append(Belegung(e, e.mitarbeiter_id, e.mitarbeiter))
    return erg


def belegungen_plan(plan):
    qs = plan.einsaetze.select_related("schicht", "mitarbeiter", "arbeitsplatz")
    return _belegungen(qs)


def belegungen_freigegeben(von, bis, mitarbeiter_ids=None, ohne_plaene=()):
    """Wirksame Belegungen aller freigegebenen Pläne im Zeitraum (optional nur für bestimmte Personen)."""
    qs = (Einsatz.objects.filter(plan__status=Plan.Status.FREIGEGEBEN, datum__gte=von, datum__lte=bis)
          .exclude(plan_id__in=[p for p in ohne_plaene if p])
          .select_related("schicht", "mitarbeiter", "arbeitsplatz", "plan__linie"))
    if mitarbeiter_ids is not None:
        ids = list(mitarbeiter_ids)
        qs = qs.filter(Q(mitarbeiter_id__in=ids) | Q(tausche__status=Tausch.Status.GENEHMIGT,
                                                     tausche__uebernehmer_id__in=ids)).distinct()
    erg = _belegungen(qs)
    if mitarbeiter_ids is not None:
        erg = [b for b in erg if b.mitarbeiter_id in set(ids)]
    return erg


# ------------------------------------------------------------------ Prüfregeln

def _warnung(liste, stufe, regel, text, datum=None, schicht=None, mitarbeiter=None):
    liste.append({"stufe": stufe, "regel": regel, "text": text, "datum": datum, "schicht": schicht,
                  "mitarbeiter": mitarbeiter})


def _beruehrt(start, ende, tag):
    """Liegt ein Teil des Intervalls [start, ende) auf dem Kalendertag ``tag``?"""
    tz = timezone.get_current_timezone()
    anfang = timezone.make_aware(datetime.combine(tag, datetime.min.time()), tz)
    return start < anfang + timedelta(days=1) and ende > anfang


def arbzg_warnungen(eigene, andere, frei, von, bis):
    """ArbZG-Warnungen für die ``eigenen`` Belegungen; ``andere`` (weitere freigegebene Einsätze derselben Personen)
    zählen für Tagesarbeitszeit und Ruhezeit mit. Liefert eine Liste von Warnungen."""
    from apps.zeiterfassung.arbzg import pflichtpause_min
    from apps.zeiterfassung.models import PARAGRAF, Regel

    w = []
    je_ma = defaultdict(list)
    for b in eigene:
        je_ma[b.mitarbeiter_id].append((b, True))
    for b in andere:
        if b.mitarbeiter_id in je_ma:
            je_ma[b.mitarbeiter_id].append((b, False))
    lang = False
    for liste in je_ma.values():
        intervalle = sorted(((*b.zeitraum(), b, eigen) for b, eigen in liste), key=lambda x: x[0])
        # Tagesarbeitszeit (Beginntag)
        tage = defaultdict(lambda: [0, False, None])
        for start, ende, b, eigen in intervalle:
            dauer = (ende - start).total_seconds() / 60
            lang = lang or (eigen and dauer > 6 * 60)
            t = tage[b.datum]
            t[0] += dauer - pflichtpause_min(dauer)
            t[1] = t[1] or eigen
            t[2] = t[2] or (b if eigen else None)
        for tag, (arbeit, eigen, b) in sorted(tage.items()):
            if not eigen or not von <= tag <= bis:
                continue
            if arbeit > 10 * 60:
                _warnung(w, DANGER, PARAGRAF[Regel.TAG_10],
                         f"Geplante Arbeitszeit {_std(arbeit)} h – mehr als 10 Stunden je Werktag sind unzulässig "
                         f"({PARAGRAF[Regel.TAG_10]}).", tag, b.schicht, b.mitarbeiter)
            elif arbeit > 8 * 60:
                _warnung(w, WARNING, PARAGRAF[Regel.TAG_8],
                         f"Geplante Arbeitszeit {_std(arbeit)} h – über 8 Stunden nur mit Ausgleich auf durchschnittlich "
                         f"8 Stunden innerhalb von 6 Monaten ({PARAGRAF[Regel.TAG_8]}).", tag, b.schicht,
                         b.mitarbeiter)
        # Ruhezeit und Überschneidung zwischen aufeinanderfolgenden Schichten
        for (s1, e1, b1, eig1), (s2, e2, b2, eig2) in zip(intervalle, intervalle[1:]):
            if not (eig1 or eig2):
                continue
            b = b2 if eig2 else b1
            if not von <= b.datum <= bis:
                continue
            luecke = (s2 - e1).total_seconds() / 60
            if luecke < 0:
                _warnung(w, DANGER, "Überschneidung",
                         f"Die Schichten {b1.schicht.bezeichnung} ({b1.datum:%d.%m.}) und {b2.schicht.bezeichnung} "
                         f"({b2.datum:%d.%m.}) überschneiden sich.", b.datum, b.schicht, b.mitarbeiter)
            elif luecke < RUHEZEIT_MIN:
                _warnung(w, DANGER, PARAGRAF[Regel.RUHEZEIT],
                         f"Ruhezeit nur {_std(luecke)} h zwischen {b1.schicht.bezeichnung} ({b1.datum:%d.%m.}) und "
                         f"{b2.schicht.bezeichnung} ({b2.datum:%d.%m.}) – mindestens 11 Stunden erforderlich "
                         f"({PARAGRAF[Regel.RUHEZEIT]}).", b.datum, b.schicht, b.mitarbeiter)
        # Sonn- und Feiertage (auch angebrochene, z. B. Nachtschicht von Samstag auf Sonntag)
        for start, ende, b, eigen in intervalle:
            if not eigen:
                continue
            tag = start.date()
            for t in (tag, tag + timedelta(days=1)):
                if not _beruehrt(start, ende, t):
                    continue
                if t.weekday() == 6:
                    _warnung(w, WARNING, PARAGRAF[Regel.SONNTAG],
                             f"Arbeit am Sonntag {t:%d.%m.} – grundsätzlich verboten ({PARAGRAF[Regel.SONNTAG]}); "
                             "Ausnahme nach §§ 10, 13 ArbZG prüfen und Ersatzruhetag binnen 2 Wochen gewähren (§ 11).",
                             b.datum, b.schicht, b.mitarbeiter)
                if t in frei:
                    _warnung(w, WARNING, PARAGRAF[Regel.FEIERTAG],
                             f"Arbeit am Feiertag „{frei[t]}“ ({t:%d.%m.}) – grundsätzlich verboten "
                             f"({PARAGRAF[Regel.FEIERTAG]}); Ausnahme prüfen und Ersatzruhetag binnen 8 Wochen "
                             "gewähren (§ 11).", b.datum, b.schicht, b.mitarbeiter)
    if lang:
        _warnung(w, INFO, PARAGRAF[Regel.PAUSE],
                 "Schichten über 6 Stunden: Ruhepausen von mindestens 30 Minuten (über 9 Stunden 45 Minuten), "
                 "spätestens nach 6 Stunden, in der Schicht einplanen (§ 4 ArbZG). Der Plan zieht die gesetzliche "
                 "Mindestpause von der Schichtdauer ab.")
    return w


def qualifikation_warnungen(belegungen):
    """Fehlende Pflichtqualifikationen (Qualifikationsmatrix, C2) für Einsätze mit Arbeitsplatz – nur Warnung.
    Ist das Modul nicht installiert, gibt es keine Prüfung."""
    if not django_apps.is_installed("apps.qualifikationen"):
        return []
    try:
        from apps.qualifikationen.models import Anforderung
        from apps.qualifikationen.services import ist_einsetzbar, status_am, zeitraeume
    except ImportError:  # pragma: no cover - defensiv
        return []
    mit_ap = [b for b in belegungen if b.einsatz.arbeitsplatz_id]
    if not mit_ap:
        return []
    anf = defaultdict(list)
    for a in (Anforderung.objects.filter(arbeitsplatz_id__in={b.einsatz.arbeitsplatz_id for b in mit_ap},
                                         pflicht=True, qualifikation__aktiv=True)
              .select_related("qualifikation", "arbeitsplatz")):
        anf[a.arbeitsplatz_id].append(a)
    if not anf:
        return []
    zr = zeitraeume({b.mitarbeiter_id for b in mit_ap}, {a.qualifikation_id for l in anf.values() for a in l})
    w = []
    for b in mit_ap:
        for a in anf.get(b.einsatz.arbeitsplatz_id, ()):
            s = status_am(zr.get((b.mitarbeiter_id, a.qualifikation_id), []), b.datum, 0)
            if not ist_einsetzbar(s):
                zusatz = f" (abgelaufen am {s['bis']:%d.%m.%Y})" if s.get("bis") else ""
                _warnung(w, WARNING, "Pflichtqualifikation",
                         f"Für {a.arbeitsplatz.code} ist „{a.qualifikation.bezeichnung}“ Pflicht – am {b.datum:%d.%m.} "
                         f"kein gültiger Nachweis{zusatz} (Qualifikationsmatrix).", b.datum, b.schicht, b.mitarbeiter)
    return w


def bedarf_am(bedarfe, tag, frei, ruhe):
    """Gültige Bedarfe an einem Tag (Wochentag, Feiertag/Betriebsruhe nur mit „auch an Feiertagen“)."""
    arbeitsfrei = tag in frei or tag in ruhe
    return [b for b in bedarfe if b.gilt_an(tag) and (b.an_feiertagen or not arbeitsfrei)]


def besetzung_warnungen(plan, belegungen, abw, frei, ruhe):
    w = []
    bedarfe = list(Bedarf.objects.filter(linie=plan.linie, aktiv=True, schicht__aktiv=True)
                   .select_related("schicht", "arbeitsplatz"))
    zaehler = defaultdict(int)
    for b in belegungen:
        if abwesend_am(abw, b.mitarbeiter_id, b.datum):
            continue
        zaehler[(b.datum, b.einsatz.schicht_id, None)] += 1
        if b.einsatz.arbeitsplatz_id:
            zaehler[(b.datum, b.einsatz.schicht_id, b.einsatz.arbeitsplatz_id)] += 1
    tag = plan.von
    while tag <= plan.bis:
        for bed in bedarf_am(bedarfe, tag, frei, ruhe):
            ist = zaehler[(tag, bed.schicht_id, bed.arbeitsplatz_id)]
            if ist < bed.mindestbesetzung:
                ort = f"Arbeitsplatz {bed.arbeitsplatz.code}" if bed.arbeitsplatz_id else f"Linie {plan.linie.code}"
                _warnung(w, DANGER if ist == 0 else WARNING, "Mindestbesetzung",
                         f"{ort}, {bed.schicht.bezeichnung}: {ist} von mindestens {bed.mindestbesetzung} Person(en) "
                         "eingeplant (anwesend laut Plan).", tag, bed.schicht)
        tag += timedelta(days=1)
    return w


def abwesenheit_warnungen(belegungen, abw_genehmigt, abw_beantragt):
    """Einsätze an Tagen mit Abwesenheit – ohne Art und Grund (Datensparsamkeit)."""
    w = []
    for b in belegungen:
        if abwesend_am(abw_genehmigt, b.mitarbeiter_id, b.datum):
            _warnung(w, DANGER, "Abwesenheit", f"Eingeplant, aber am {b.datum:%d.%m.} abwesend (genehmigte "
                                               "Abwesenheit).", b.datum, b.schicht, b.mitarbeiter)
        elif abwesend_am(abw_beantragt, b.mitarbeiter_id, b.datum):
            _warnung(w, INFO, "Abwesenheit", f"Für den {b.datum:%d.%m.} liegt ein offener Abwesenheitsantrag vor.",
                     b.datum, b.schicht, b.mitarbeiter)
    return w


def doppel_warnungen(eigene, andere):
    w = []
    belegt = defaultdict(list)
    for b in andere:
        belegt[(b.mitarbeiter_id, b.datum)].append(b)
    for b in eigene:
        for o in belegt.get((b.mitarbeiter_id, b.datum), ()):
            if o.einsatz.pk == b.einsatz.pk:
                continue
            _warnung(w, DANGER, "Doppeleinsatz",
                     f"Am {b.datum:%d.%m.} zusätzlich im Plan {o.einsatz.plan.nummer} ({o.einsatz.plan.linie.code}, "
                     f"{o.schicht.bezeichnung}) eingeplant.", b.datum, b.schicht, b.mitarbeiter)
    return w


def _sortieren(w):
    rang = {DANGER: 0, WARNING: 1, INFO: 2}
    return sorted(w, key=lambda x: (x["datum"] is not None, x["datum"] or timezone.localdate(),
                                    getattr(x["schicht"], "reihenfolge", 0), rang[x["stufe"]]))


def pruefen(plan):
    """Alle Warnungen eines Plans → sortierte Liste ``{"stufe", "regel", "text", "datum", "schicht", "mitarbeiter"}``.

    Prüft Mindestbesetzung, Pflichtqualifikationen (C2), Abwesenheiten, Doppeleinsätze und das Arbeitszeitgesetz."""
    eigene = belegungen_plan(plan)
    ma_ids = {b.mitarbeiter_id for b in eigene}
    frei, ruhe = kalender(plan.von - timedelta(days=1), plan.bis + timedelta(days=1))
    abw_gen = abwesenheiten(plan.von, plan.bis, ma_ids)
    abw_offen = abwesenheiten(plan.von, plan.bis, ma_ids, stati=(Abwesenheit.Status.BEANTRAGT,))
    andere = belegungen_freigegeben(plan.von - timedelta(days=1), plan.bis + timedelta(days=1), ma_ids,
                                    ohne_plaene=(plan.pk, plan.vorgaenger_id)) if ma_ids else []
    w = besetzung_warnungen(plan, eigene, abw_gen, frei, ruhe)
    w += abwesenheit_warnungen(eigene, abw_gen, abw_offen)
    w += doppel_warnungen(eigene, andere)
    w += qualifikation_warnungen(eigene)
    w += arbzg_warnungen(eigene, andere, frei, plan.von, plan.bis)
    return _sortieren(w)


def anzahl_warnungen(warnungen):
    return sum(1 for x in warnungen if x["stufe"] != INFO)


# ------------------------------------------------------------------ Plan: anlegen, ändern, prüfen, freigeben

def plan_daten(plan):
    return {"linie": plan.linie.code, "von": plan.von, "bis": plan.bis, "version": plan.version,
            "status": plan.status, "einsaetze": plan.einsaetze.count() if plan.pk else 0}


def _zeitraum_pruefen(plan):
    if plan.bis < plan.von:
        raise SchichtplanFehler("„Bis“ darf nicht vor „von“ liegen.")
    if plan.tage > MAX_TAGE:
        raise SchichtplanFehler(f"Ein Plan umfasst höchstens {MAX_TAGE} Tage.")


def _sperren(plan):
    plan = Plan.objects.select_for_update().select_related("linie").get(pk=plan.pk)
    if not plan.bearbeitbar:
        raise SchichtplanFehler("Freigegebene oder ersetzte Pläne sind unveränderlich – bitte eine neue Version "
                                "anlegen oder einen Schichttausch beantragen.")
    return plan


def _zurueck_auf_entwurf(plan):
    if plan.status == Plan.Status.GEPRUEFT:
        plan.status = Plan.Status.ENTWURF
        plan.save(update_fields=["status"])


def plan_speichern(plan, benutzer):
    """Legt einen Plan an (Nummer aus dem Nummernkreis) bzw. ändert den Kopf eines Entwurfs."""
    _zeitraum_pruefen(plan)
    with transaction.atomic():
        neu = not plan.pk
        if neu:
            plan.nummer = naechste_nummer(NK_PLAN, plan.von)
            plan.erstellt_von = _benutzer(benutzer)
            plan.status = Plan.Status.ENTWURF
        else:
            alt = _sperren(plan)
            if alt.linie_id != plan.linie_id and alt.einsaetze.exists():
                raise SchichtplanFehler("Die Linie kann nur geändert werden, solange der Plan keine Einsätze hat.")
            if plan.einsaetze.filter(Q(datum__lt=plan.von) | Q(datum__gt=plan.bis)).exists():
                raise SchichtplanFehler("Es gibt Einsätze außerhalb des neuen Zeitraums – bitte zuerst entfernen.")
            plan.status = Plan.Status.ENTWURF
        plan.save()
        protokollieren(Schichtplanprotokoll.Aktion.PLAN_ANGELEGT if neu else Schichtplanprotokoll.Aktion.PLAN_GEAENDERT,
                       plan=plan, objekt=plan.nummer, daten=plan_daten(plan), benutzer=benutzer)
    return plan


def plan_loeschen(plan, benutzer):
    with transaction.atomic():
        plan = _sperren(plan)
        protokollieren(Schichtplanprotokoll.Aktion.PLAN_GELOESCHT, objekt=plan.nummer, daten=plan_daten(plan),
                       benutzer=benutzer)
        plan.delete()


def einsaetze_anlegen(plan, tage, schicht, mitarbeiter, benutzer, arbeitsplatz=None, bemerkung=""):
    """Legt Einsätze für mehrere Tage und Personen an; bereits vorhandene (Plan/Tag/Person) werden übersprungen.
    → (angelegt, übersprungen)"""
    with transaction.atomic():
        plan = _sperren(plan)
        if arbeitsplatz is not None and plan.linie.arbeitsplaetze.exists() \
                and not plan.linie.arbeitsplaetze.filter(pk=arbeitsplatz.pk).exists():
            raise SchichtplanFehler(f"Der Arbeitsplatz {arbeitsplatz.code} gehört nicht zur Linie {plan.linie.code}.")
        tage = [t for t in tage if plan.von <= t <= plan.bis]
        if not tage:
            raise SchichtplanFehler("Die Tage liegen außerhalb des Planzeitraums.")
        vorhanden = set(plan.einsaetze.filter(datum__in=tage, mitarbeiter__in=mitarbeiter)
                        .values_list("datum", "mitarbeiter_id"))
        neu = [Einsatz(plan=plan, datum=t, schicht=schicht, mitarbeiter=m, arbeitsplatz=arbeitsplatz,
                       bemerkung=bemerkung) for t in tage for m in mitarbeiter if (t, m.pk) not in vorhanden]
        Einsatz.objects.bulk_create(neu)
        _zurueck_auf_entwurf(plan)
        if neu:
            protokollieren(Schichtplanprotokoll.Aktion.EINSATZ, plan=plan, objekt=plan.nummer,
                           daten={"schicht": schicht.code, "tage": [t.isoformat() for t in tage],
                                  "personen": sorted(m.personalnummer for m in mitarbeiter),
                                  "arbeitsplatz": arbeitsplatz.code if arbeitsplatz else None, "anzahl": len(neu)},
                           benutzer=benutzer)
    return len(neu), len(tage) * len(mitarbeiter) - len(neu)


def einsatz_loeschen(einsatz, benutzer):
    with transaction.atomic():
        plan = _sperren(einsatz.plan)
        protokollieren(Schichtplanprotokoll.Aktion.EINSATZ_GELOESCHT, plan=plan, objekt=plan.nummer,
                       daten={"datum": einsatz.datum, "schicht": einsatz.schicht.code,
                              "person": einsatz.mitarbeiter.personalnummer}, benutzer=benutzer)
        einsatz.delete()
        _zurueck_auf_entwurf(plan)


def erzeugen(plan, benutzer):
    """Erzeugt Einsätze aus den Schichtmodell-Zuordnungen der Linie. Übersprungen werden freie Tage der Folge,
    Betriebsruhe, Feiertage (außer es gibt einen Bedarf „auch an Feiertagen“ für die Schicht), genehmigte
    Abwesenheiten, inaktive Personen und bereits vorhandene Einsätze. → {"angelegt", "abwesend", "frei"}"""
    from apps.schichtbuch.models import Schicht

    with transaction.atomic():
        plan = _sperren(plan)
        zuordnungen = list(Modellzuordnung.objects.filter(linie=plan.linie, modell__aktiv=True, mitarbeiter__aktiv=True,
                                                          gueltig_ab__lte=plan.bis)
                           .filter(Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=plan.von))
                           .select_related("modell", "mitarbeiter"))
        schichten = {s.code.upper(): s for s in Schicht.objects.filter(aktiv=True)}
        feiertags_schichten = set(Bedarf.objects.filter(linie=plan.linie, aktiv=True, an_feiertagen=True)
                                  .values_list("schicht_id", flat=True))
        frei, ruhe = kalender(plan.von, plan.bis)
        abw = abwesenheiten(plan.von, plan.bis, {z.mitarbeiter_id for z in zuordnungen})
        vorhanden = set(plan.einsaetze.values_list("datum", "mitarbeiter_id"))
        neu, zaehler = [], {"angelegt": 0, "abwesend": 0, "frei": 0}
        tag = plan.von
        while tag <= plan.bis:
            for z in zuordnungen:
                code = z.code_am(tag)
                schicht = schichten.get(code or "")
                if schicht is None or (tag, z.mitarbeiter_id) in vorhanden:
                    continue
                if tag in ruhe or (tag in frei and schicht.pk not in feiertags_schichten):
                    zaehler["frei"] += 1
                    continue
                if abwesend_am(abw, z.mitarbeiter_id, tag):
                    zaehler["abwesend"] += 1
                    continue
                neu.append(Einsatz(plan=plan, datum=tag, schicht=schicht, mitarbeiter=z.mitarbeiter,
                                   arbeitsplatz_id=z.arbeitsplatz_id))
                vorhanden.add((tag, z.mitarbeiter_id))
            tag += timedelta(days=1)
        Einsatz.objects.bulk_create(neu)
        zaehler["angelegt"] = len(neu)
        _zurueck_auf_entwurf(plan)
        protokollieren(Schichtplanprotokoll.Aktion.PLAN_ERZEUGT, plan=plan, objekt=plan.nummer, daten=zaehler,
                       benutzer=benutzer)
    return zaehler


def plan_pruefen(plan, benutzer):
    """Führt die Prüfung aus und setzt den Plan auf „geprüft“. Liefert die Warnungen."""
    with transaction.atomic():
        plan = _sperren(plan)
        if not plan.einsaetze.exists():
            raise SchichtplanFehler("Der Plan enthält noch keine Einsätze.")
        warnungen = pruefen(plan)
        plan.status = Plan.Status.GEPRUEFT
        plan.warnungen = anzahl_warnungen(warnungen)
        plan.geprueft_am = timezone.now()
        plan.geprueft_von = _benutzer(benutzer)
        plan.save(update_fields=["status", "warnungen", "geprueft_am", "geprueft_von"])
        regeln = defaultdict(int)
        for x in warnungen:
            if x["stufe"] != INFO:
                regeln[x["regel"]] += 1
        protokollieren(Schichtplanprotokoll.Aktion.PLAN_GEPRUEFT, plan=plan, objekt=plan.nummer,
                       daten={"warnungen": plan.warnungen, **{f"regel {k}": v for k, v in regeln.items()}},
                       benutzer=benutzer)
    return warnungen


def freigeben(plan, benutzer, bestaetigt=False, begruendung=""):
    """Gibt einen geprüften Plan frei (danach unveränderlich). Bei Warnungen ist die ausdrückliche Bestätigung nötig;
    eine neue Version ersetzt ihren Vorgänger. Überschneidet sich der Zeitraum mit einem anderen freigegebenen Plan
    derselben Linie, ist die Freigabe nicht möglich (eindeutiger Plan je Linie und Tag)."""
    with transaction.atomic():
        plan = _sperren(plan)
        if plan.status != Plan.Status.GEPRUEFT:
            raise SchichtplanFehler("Bitte den Plan vor der Freigabe prüfen (nach jeder Änderung erneut).")
        if not plan.einsaetze.exists():
            raise SchichtplanFehler("Ein Plan ohne Einsätze kann nicht freigegeben werden.")
        warnungen = pruefen(plan)
        anzahl = anzahl_warnungen(warnungen)
        if anzahl and not bestaetigt:
            raise SchichtplanFehler(f"Der Plan hat {anzahl} Warnung(en). Bitte bestätigen, dass sie geprüft wurden.")
        ueberschneidung = (Plan.objects.filter(linie=plan.linie, status=Plan.Status.FREIGEGEBEN, von__lte=plan.bis,
                                               bis__gte=plan.von).exclude(pk=plan.vorgaenger_id).first())
        if ueberschneidung:
            raise SchichtplanFehler(f"Für die Linie ist im Zeitraum bereits {ueberschneidung.nummer} freigegeben – "
                                    "bitte dort eine neue Version anlegen.")
        jetzt = timezone.now()
        if plan.vorgaenger_id:
            alt = Plan.objects.select_for_update().get(pk=plan.vorgaenger_id)
            if alt.status != Plan.Status.FREIGEGEBEN:
                raise SchichtplanFehler(f"Der Vorgänger {alt.nummer} ist nicht mehr freigegeben.")
            Tausch.objects.filter(einsatz__plan=alt, status=Tausch.Status.BEANTRAGT).update(
                status=Tausch.Status.ZURUECKGEZOGEN, entschieden_am=jetzt, entschieden_von=_benutzer(benutzer),
                entscheidung=f"Plan durch {plan.nummer} ersetzt")
            alt.status, alt.ersetzt_am = Plan.Status.ERSETZT, jetzt
            alt.save(update_fields=["status", "ersetzt_am"])
            protokollieren(Schichtplanprotokoll.Aktion.PLAN_ERSETZT, plan=alt, objekt=alt.nummer,
                           daten={"ersetzt_durch": plan.nummer}, benutzer=benutzer)
        plan.status = Plan.Status.FREIGEGEBEN
        plan.warnungen = anzahl
        plan.freigegeben_am = jetzt
        plan.freigegeben_von = _benutzer(benutzer)
        plan.pruefsumme = pruefsumme_plan(plan)
        plan.save()
        protokollieren(Schichtplanprotokoll.Aktion.PLAN_FREIGEGEBEN, plan=plan, objekt=plan.nummer,
                       daten={**plan_daten(plan), "warnungen": anzahl, "pruefsumme": plan.pruefsumme},
                       grund=begruendung, benutzer=benutzer)
    return plan


def neue_version(plan, benutzer):
    """Legt zu einem freigegebenen Plan einen Entwurf als neue Version an (Einsätze inkl. genehmigter Tausche)."""
    with transaction.atomic():
        plan = Plan.objects.select_for_update().select_related("linie").get(pk=plan.pk)
        if plan.status != Plan.Status.FREIGEGEBEN:
            raise SchichtplanFehler("Nur zu einem freigegebenen Plan kann eine neue Version angelegt werden.")
        offen = Plan.objects.filter(vorgaenger=plan).first()
        if offen:
            return offen
        neu = Plan.objects.create(nummer=naechste_nummer(NK_PLAN, plan.von), version=plan.version + 1,
                                  vorgaenger=plan, linie=plan.linie, von=plan.von, bis=plan.bis,
                                  bemerkung=plan.bemerkung, erstellt_von=_benutzer(benutzer))
        Einsatz.objects.bulk_create([
            Einsatz(plan=neu, datum=b.datum, schicht_id=b.einsatz.schicht_id, mitarbeiter_id=b.mitarbeiter_id,
                    arbeitsplatz_id=b.einsatz.arbeitsplatz_id, bemerkung=b.einsatz.bemerkung)
            for b in belegungen_plan(plan)])
        protokollieren(Schichtplanprotokoll.Aktion.PLAN_ANGELEGT, plan=neu, objekt=neu.nummer,
                       daten={**plan_daten(neu), "vorgaenger": plan.nummer}, benutzer=benutzer)
    return neu


# ------------------------------------------------------------------ Abwesenheiten

def _abw_daten(a):
    # bewusst ohne Art und Grund
    return {"person": a.mitarbeiter.personalnummer, "von": a.von, "bis": a.bis, "status": a.status}


def abwesenheit_speichern(a, benutzer, genehmigen=False):
    """Erfasst bzw. ändert eine beantragte Abwesenheit; optional gleich genehmigt (Recht „freigeben“ prüft die View)."""
    if a.bis < a.von:
        raise SchichtplanFehler("„Bis“ darf nicht vor „von“ liegen.")
    if (a.bis - a.von).days > 366:
        raise SchichtplanFehler("Eine Abwesenheit umfasst höchstens ein Jahr.")
    with transaction.atomic():
        if a.pk and not Abwesenheit.objects.filter(pk=a.pk, status=Abwesenheit.Status.BEANTRAGT).exists():
            raise SchichtplanFehler("Nur beantragte Abwesenheiten können geändert werden.")
        konflikt = (Abwesenheit.objects.filter(mitarbeiter=a.mitarbeiter, von__lte=a.bis, bis__gte=a.von,
                                               status__in=[Abwesenheit.Status.BEANTRAGT, Abwesenheit.Status.GENEHMIGT])
                    .exclude(pk=a.pk).first())
        if konflikt:
            raise SchichtplanFehler(f"Für den Zeitraum gibt es bereits eine Abwesenheit "
                                    f"({konflikt.von:%d.%m.%Y}–{konflikt.bis:%d.%m.%Y}).")
        if not a.pk:
            a.erfasst_von = _benutzer(benutzer)
        a.status = Abwesenheit.Status.BEANTRAGT
        if genehmigen:
            a.status = Abwesenheit.Status.GENEHMIGT
            a.entschieden_am, a.entschieden_von = timezone.now(), _benutzer(benutzer)
        a.save()
        protokollieren(Schichtplanprotokoll.Aktion.ABWESENHEIT, objekt=f"Abwesenheit #{a.pk}", daten=_abw_daten(a),
                       benutzer=benutzer)
    return a


def abwesenheit_entscheiden(a, status, benutzer, begruendung=""):
    """Genehmigen/Ablehnen (nur beantragte) bzw. Stornieren (beantragte oder genehmigte)."""
    erlaubt = {Abwesenheit.Status.GENEHMIGT: (Abwesenheit.Status.BEANTRAGT,),
               Abwesenheit.Status.ABGELEHNT: (Abwesenheit.Status.BEANTRAGT,),
               Abwesenheit.Status.STORNIERT: (Abwesenheit.Status.BEANTRAGT, Abwesenheit.Status.GENEHMIGT)}
    if status not in erlaubt:
        raise SchichtplanFehler("Unzulässige Entscheidung.")
    with transaction.atomic():
        a = Abwesenheit.objects.select_for_update().select_related("mitarbeiter").get(pk=a.pk)
        if a.status not in erlaubt[status]:
            raise SchichtplanFehler(f"Die Abwesenheit ist bereits {a.get_status_display().lower()}.")
        if status == Abwesenheit.Status.ABGELEHNT and not (begruendung or "").strip():
            raise SchichtplanFehler("Bitte die Ablehnung begründen.")
        a.status = status
        a.entschieden_am, a.entschieden_von = timezone.now(), _benutzer(benutzer)
        a.entscheidung = (begruendung or "")[:300]
        a.save()
        protokollieren(Schichtplanprotokoll.Aktion.ABWESENHEIT_ENTSCHIEDEN, objekt=f"Abwesenheit #{a.pk}",
                       daten=_abw_daten(a), benutzer=benutzer)
    return a


def eingeplant_waehrend(a):
    """Wirksame Einsätze aus freigegebenen Plänen während einer Abwesenheit (Hinweis bei der Genehmigung)."""
    return belegungen_freigegeben(a.von, a.bis, [a.mitarbeiter_id])


# ------------------------------------------------------------------ Schichttausch

def tausch_beantragen(einsatz, uebernehmer, benutzer, begruendung=""):
    with transaction.atomic():
        einsatz = Einsatz.objects.select_related("plan", "mitarbeiter", "schicht").get(pk=einsatz.pk)
        if einsatz.plan.status != Plan.Status.FREIGEGEBEN:
            raise SchichtplanFehler("Schichttausch ist nur in freigegebenen Plänen möglich – Entwürfe direkt ändern.")
        if einsatz.datum < timezone.localdate():
            raise SchichtplanFehler("Vergangene Einsätze können nicht getauscht werden.")
        if einsatz.tausche.filter(status__in=[Tausch.Status.BEANTRAGT, Tausch.Status.GENEHMIGT]).exists():
            raise SchichtplanFehler("Für diesen Einsatz gibt es bereits einen offenen oder genehmigten Tausch – weitere "
                                    "Änderungen bitte über eine neue Planversion.")
        if uebernehmer.pk == einsatz.mitarbeiter_id:
            raise SchichtplanFehler("Abgebende und übernehmende Person müssen verschieden sein.")
        if not uebernehmer.aktiv:
            raise SchichtplanFehler("Die übernehmende Person ist nicht aktiv.")
        t = Tausch.objects.create(einsatz=einsatz, abgeber=einsatz.mitarbeiter, uebernehmer=uebernehmer,
                                  begruendung=(begruendung or "")[:300], beantragt_von=_benutzer(benutzer))
        protokollieren(Schichtplanprotokoll.Aktion.TAUSCH_BEANTRAGT, plan=einsatz.plan, objekt=f"Tausch #{t.pk}",
                       daten={"datum": einsatz.datum, "schicht": einsatz.schicht.code,
                              "abgeber": einsatz.mitarbeiter.personalnummer, "uebernehmer": uebernehmer.personalnummer},
                       grund=begruendung, benutzer=benutzer)
    return t


def tausch_pruefen(t):
    """Warnungen für die übernehmende Person, als ob der Tausch genehmigt wäre (ArbZG, Abwesenheit, Qualifikation,
    Doppeleinsatz)."""
    e = t.einsatz
    probe = Belegung(e, t.uebernehmer_id, t.uebernehmer, t)
    von, bis = e.datum - timedelta(days=1), e.datum + timedelta(days=1)
    frei, _ = kalender(von, bis)
    andere = [b for b in belegungen_freigegeben(von, bis, [t.uebernehmer_id]) if b.einsatz.pk != e.pk]
    w = abwesenheit_warnungen([probe], abwesenheiten(e.datum, e.datum, [t.uebernehmer_id]),
                              abwesenheiten(e.datum, e.datum, [t.uebernehmer_id], stati=(Abwesenheit.Status.BEANTRAGT,)))
    w += doppel_warnungen([probe], andere)
    w += qualifikation_warnungen([probe])
    w += arbzg_warnungen([probe], andere, frei, e.datum, e.datum)
    return _sortieren(w)


def tausch_entscheiden(t, genehmigt, benutzer, begruendung="", bestaetigt=False):
    with transaction.atomic():
        t = Tausch.objects.select_for_update().select_related("einsatz__plan", "einsatz__schicht", "abgeber",
                                                              "uebernehmer").get(pk=t.pk)
        if t.status != Tausch.Status.BEANTRAGT:
            raise SchichtplanFehler("Der Tausch ist bereits entschieden.")
        if genehmigt:
            if t.einsatz.plan.status != Plan.Status.FREIGEGEBEN:
                raise SchichtplanFehler("Der Plan ist nicht mehr gültig (ersetzt).")
            warnungen = tausch_pruefen(t)
            anzahl = anzahl_warnungen(warnungen)
            if anzahl and not bestaetigt:
                raise SchichtplanFehler(f"Der Tausch hat {anzahl} Warnung(en). Bitte bestätigen, dass sie geprüft "
                                        "wurden.")
            t.warnungen = [f"{x['regel']}: {x['text']}" for x in warnungen if x["stufe"] != INFO]
        elif not (begruendung or "").strip():
            raise SchichtplanFehler("Bitte die Ablehnung begründen.")
        t.status = Tausch.Status.GENEHMIGT if genehmigt else Tausch.Status.ABGELEHNT
        t.entschieden_am, t.entschieden_von = timezone.now(), _benutzer(benutzer)
        t.entscheidung = (begruendung or "")[:300]
        try:
            t.save()
        except IntegrityError as exc:
            raise SchichtplanFehler("Für diesen Einsatz ist bereits ein Tausch genehmigt.") from exc
        protokollieren(Schichtplanprotokoll.Aktion.TAUSCH_ENTSCHIEDEN, plan=t.einsatz.plan, objekt=f"Tausch #{t.pk}",
                       daten={"status": t.status, "warnungen": len(t.warnungen)}, grund=begruendung, benutzer=benutzer)
    return t


def tausch_zurueckziehen(t, benutzer):
    with transaction.atomic():
        t = Tausch.objects.select_for_update().select_related("einsatz__plan").get(pk=t.pk)
        if t.status != Tausch.Status.BEANTRAGT:
            raise SchichtplanFehler("Nur offene Anträge können zurückgezogen werden.")
        t.status = Tausch.Status.ZURUECKGEZOGEN
        t.entschieden_am, t.entschieden_von = timezone.now(), _benutzer(benutzer)
        t.save()
        protokollieren(Schichtplanprotokoll.Aktion.TAUSCH_ENTSCHIEDEN, plan=t.einsatz.plan, objekt=f"Tausch #{t.pk}",
                       daten={"status": t.status}, benutzer=benutzer)
    return t


# ------------------------------------------------------------------ Anzeige: Raster, Soll/Ist, eigener Dienstplan

def raster(plan, belegungen=None):
    """Tageszeilen eines Plans: je Schicht die eingeplanten Personen, Abwesenheitskennzeichen und Bedarf.
    → (schichten, zeilen) mit ``zeilen = [{"datum", "feiertag", "ruhe", "zellen": [{"schicht", "personen",
    "anzahl", "bedarf"}]}]``"""
    from apps.schichtbuch.models import Schicht

    belegungen = belegungen_plan(plan) if belegungen is None else belegungen
    ids = {b.einsatz.schicht_id for b in belegungen}
    schichten = list(Schicht.objects.filter(Q(aktiv=True) | Q(pk__in=ids)).order_by("reihenfolge", "beginn"))
    frei, ruhe = kalender(plan.von, plan.bis)
    abw = abwesenheiten(plan.von, plan.bis, {b.mitarbeiter_id for b in belegungen})
    bedarfe = list(Bedarf.objects.filter(linie=plan.linie, aktiv=True))
    je_zelle = defaultdict(list)
    for b in belegungen:
        je_zelle[(b.datum, b.einsatz.schicht_id)].append({"b": b, "abwesend": bool(abwesend_am(abw, b.mitarbeiter_id,
                                                                                                 b.datum))})
    zeilen = []
    tag = plan.von
    while tag <= plan.bis:
        gueltig = bedarf_am(bedarfe, tag, frei, ruhe)
        zellen = []
        for s in schichten:
            personen = sorted(je_zelle.get((tag, s.pk), []), key=lambda p: (p["b"].mitarbeiter.nachname,
                                                                           p["b"].mitarbeiter.vorname))
            linie = [x.mindestbesetzung for x in gueltig if x.schicht_id == s.pk and not x.arbeitsplatz_id]
            ap = [x.mindestbesetzung for x in gueltig if x.schicht_id == s.pk and x.arbeitsplatz_id]
            bedarf = linie[0] if linie else (sum(ap) if ap else None)
            anzahl = sum(1 for p in personen if not p["abwesend"])
            zellen.append({"schicht": s, "personen": personen, "anzahl": anzahl, "bedarf": bedarf,
                           "fehlt": bedarf is not None and anzahl < bedarf})
        zeilen.append({"datum": tag, "feiertag": frei.get(tag), "ruhe": ruhe.get(tag), "zellen": zellen})
        tag += timedelta(days=1)
    return schichten, zeilen


def soll_ist(plan, benutzer=None):
    """Soll/Ist-Vergleich eines freigegebenen Plans mit der Zeiterfassung (Kommen/Gehen) – zusammengefasst je Tag
    und Schicht, ohne Einzelwerte je Person. Nur vergangene Tage. → Liste von Zeilen und Summen."""
    from apps.zeiterfassung.arbzg import arbeitstage, pflichtpause_min
    from apps.zeiterfassung.services import aktive_bv

    if plan.status not in (Plan.Status.FREIGEGEBEN, Plan.Status.ERSETZT):
        raise SchichtplanFehler("Der Soll/Ist-Vergleich ist nur für freigegebene Pläne möglich.")
    bis = min(plan.bis, timezone.localdate() - timedelta(days=1))
    if bis < plan.von:
        return [], {}
    belegungen = [b for b in belegungen_plan(plan) if b.datum <= bis]
    ma_ids = {b.mitarbeiter_id for b in belegungen}
    bv = aktive_bv(bis)
    pauschal = bool(bv and bv.pausen_pauschal)
    tage = arbeitstage(plan.von, bis, ma_ids)
    ist = {(ma, t.datum): t.arbeit_min(pauschal) for ma, liste in tage.items() for t in liste}
    abw = abwesenheiten(plan.von, bis, ma_ids)
    gruppen = defaultdict(lambda: {"soll_personen": 0, "soll_min": 0, "erschienen": 0, "ist_min": 0, "abwesend": 0})
    for b in belegungen:
        start, ende = b.zeitraum()
        dauer = (ende - start).total_seconds() / 60
        g = gruppen[(b.datum, b.einsatz.schicht)]
        g["soll_personen"] += 1
        g["soll_min"] += dauer - pflichtpause_min(dauer)
        if abwesend_am(abw, b.mitarbeiter_id, b.datum):
            g["abwesend"] += 1
        if (b.mitarbeiter_id, b.datum) in ist:
            g["erschienen"] += 1
            g["ist_min"] += ist[(b.mitarbeiter_id, b.datum)]
    zeilen = [{"datum": d, "schicht": s, **{k: v for k, v in g.items() if not k.endswith("_min")},
               "soll_std": round(g["soll_min"] / 60, 2), "ist_std": round(g["ist_min"] / 60, 2),
               "differenz": round((g["ist_min"] - g["soll_min"]) / 60, 2)}
              for (d, s), g in sorted(gruppen.items(), key=lambda x: (x[0][0], x[0][1].reihenfolge))]
    summe = {k: sum(z[k] for z in zeilen) for k in ("soll_personen", "erschienen", "abwesend")}
    summe.update({k: round(sum(z[k] for z in zeilen), 2) for k in ("soll_std", "ist_std", "differenz")})
    protokollieren(Schichtplanprotokoll.Aktion.SOLL_IST, plan=plan, objekt=plan.nummer,
                   daten={"bis": bis}, benutzer=benutzer)
    return zeilen, summe


def mein_dienstplan(mitarbeiter, von=None, bis=None):
    """Eigene wirksame Einsätze (freigegebene Pläne, inkl. Tausch), eigene Abwesenheiten und Tauschanträge."""
    heute = timezone.localdate()
    von = von or heute - timedelta(days=7)
    bis = bis or heute + timedelta(days=56)
    einsaetze = sorted(belegungen_freigegeben(von, bis, [mitarbeiter.pk]),
                       key=lambda b: (b.datum, b.schicht.reihenfolge))
    abw = (Abwesenheit.objects.filter(mitarbeiter=mitarbeiter, bis__gte=von - timedelta(days=60))
           .exclude(status=Abwesenheit.Status.STORNIERT).order_by("von"))
    tausche = (Tausch.objects.filter(Q(abgeber=mitarbeiter) | Q(uebernehmer=mitarbeiter), einsatz__datum__gte=von)
               .select_related("einsatz__schicht", "abgeber", "uebernehmer").order_by("einsatz__datum"))
    return {"von": von, "bis": bis, "einsaetze": einsaetze, "abwesenheiten": list(abw), "tausche": list(tausche)}
