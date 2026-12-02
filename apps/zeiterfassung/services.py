"""Fachlogik Zeiterfassungs-Compliance: Betriebsvereinbarung, ArbZG-Prüflauf, Bewertung von Befunden,
Zugriffs- und Korrekturprotokoll (Hash-Kette), anonymisierte Auswertung, eigene Zeiten, Leistungsprofil,
Anwesenheitskorrektur, Löschlauf und Terminal-Hinweise."""
import csv
import hashlib
import io
import json
from collections import defaultdict
from datetime import date, datetime, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import Count
from django.utils import timezone

from apps.core.events import veroeffentlichen

from . import arbzg
from .models import (PARAGRAF, Betriebsvereinbarung, Loeschlauf, Pruefungslauf, Regel, Verstoss, ZeitFehler,
                     Zeitkorrektur, Zugriff, monate_zurueck)

KETTEN_SPERRE = 470823  # Schlüssel für pg_advisory_xact_lock (serialisiert die Hash-Kette des Korrekturprotokolls)
UEBRIGE = "Übrige (zusammengefasst)"


def _name(benutzer):
    return getattr(benutzer, "username", "") or "System"


# ------------------------------------------------------------------ Betriebsvereinbarung

def aktive_bv(tag=None):
    """Die am Tag gültige, in Kraft gesetzte Betriebsvereinbarung oder ``None``."""
    tag = tag or timezone.localdate()
    bv = Betriebsvereinbarung.objects.filter(status=Betriebsvereinbarung.Status.AKTIV).first()
    return bv if bv and bv.gilt_am(tag) else None


def mindestgruppe(bv=None):
    bv = bv if bv is not None else aktive_bv()
    return bv.mindestgruppe if bv else settings.ERP_ZEIT_MINDESTGRUPPE


def leistungsprofile_erlaubt(bv=None):
    bv = bv if bv is not None else aktive_bv()
    return bool(bv and bv.leistungsprofile)


@transaction.atomic
def bv_in_kraft_setzen(bv, benutzer):
    """Entwurf → in Kraft. Eine bisher aktive Vereinbarung wird dabei beendet (nur eine gilt)."""
    bv = Betriebsvereinbarung.objects.select_for_update().get(pk=bv.pk)
    if bv.status != Betriebsvereinbarung.Status.ENTWURF:
        raise ZeitFehler("Nur Entwürfe können in Kraft gesetzt werden.")
    try:
        bv.full_clean()
    except ValidationError as exc:
        raise ZeitFehler("; ".join(m for ms in exc.message_dict.values() for m in ms)) from exc
    for alt in Betriebsvereinbarung.objects.select_for_update().filter(status=Betriebsvereinbarung.Status.AKTIV):
        alt.status, alt.beendet_am, alt._statuswechsel = Betriebsvereinbarung.Status.BEENDET, timezone.now(), True
        alt.save(update_fields=["status", "beendet_am"])
    bv.status, bv.in_kraft_von, bv.in_kraft_am = Betriebsvereinbarung.Status.AKTIV, benutzer, timezone.now()
    bv._statuswechsel = True
    bv.save(update_fields=["status", "in_kraft_von", "in_kraft_am"])
    return bv


@transaction.atomic
def bv_beenden(bv, benutzer):
    bv = Betriebsvereinbarung.objects.select_for_update().get(pk=bv.pk)
    if bv.status != Betriebsvereinbarung.Status.AKTIV:
        raise ZeitFehler("Nur eine in Kraft gesetzte Betriebsvereinbarung kann beendet werden.")
    bv.status, bv.beendet_am, bv._statuswechsel = Betriebsvereinbarung.Status.BEENDET, timezone.now(), True
    bv.save(update_fields=["status", "beendet_am"])
    return bv


# ------------------------------------------------------------------ ArbZG-Prüflauf

def pruefung_ausfuehren(von=None, bis=None, benutzer=None):
    """Prüft alle abgeschlossenen Anwesenheiten im Zeitraum (Standard: die letzten ``ERP_ZEIT_PRUEFUNG_TAGE`` Tage
    bis gestern einschließlich heute) und gleicht die Befunde ab: neue werden angelegt, offene aktualisiert bzw.
    gelöscht, wenn sie nach einer Korrektur entfallen; bereits bewertete Befunde bleiben unverändert."""
    heute = timezone.localdate()
    bis = bis or heute
    von = von or bis - timedelta(days=settings.ERP_ZEIT_PRUEFUNG_TAGE)
    if von > bis:
        raise ZeitFehler("Der Beginn des Prüfzeitraums liegt nach dem Ende.")
    if (bis - von).days > 400:
        raise ZeitFehler("Bitte höchstens 400 Tage auf einmal prüfen.")
    bv = aktive_bv(bis)
    gefunden, anzahl_tage = arbzg.pruefen(von, bis, pauschal=bool(bv and bv.pausen_pauschal))
    with transaction.atomic():
        lauf = Pruefungslauf.objects.create(von=von, bis=bis, gestartet_von=benutzer if getattr(benutzer, "pk", None)
                                            else None)
        vorhanden = {(v.mitarbeiter_id, v.datum, v.regel): v
                     for v in Verstoss.objects.select_for_update().filter(datum__gte=von, datum__lte=bis)}
        neu, aktualisieren, entfallen = [], [], []
        for schluessel, b in gefunden.items():
            v = vorhanden.get(schluessel)
            if v is None:
                neu.append(Verstoss(mitarbeiter_id=schluessel[0], datum=schluessel[1], lauf=lauf, **b))
            elif v.status == Verstoss.Status.OFFEN and (v.wert, v.text, v.schwere) != (b["wert"], b["text"],
                                                                                       b["schwere"]):
                v.wert, v.grenzwert, v.text, v.schwere, v.lauf = b["wert"], b["grenzwert"], b["text"], b["schwere"], lauf
                aktualisieren.append(v)
        for schluessel, v in vorhanden.items():
            if schluessel not in gefunden and v.status == Verstoss.Status.OFFEN:
                entfallen.append(v.pk)
        Verstoss.objects.bulk_create(neu)
        Verstoss.objects.bulk_update(aktualisieren, ["wert", "grenzwert", "text", "schwere", "lauf"])
        Verstoss.objects.filter(pk__in=entfallen).delete()
        lauf.tage, lauf.neu, lauf.entfallen, lauf.beendet_am = anzahl_tage, len(neu), len(entfallen), timezone.now()
        lauf.save(update_fields=["tage", "neu", "entfallen", "beendet_am"])
    veroeffentlichen("zeiterfassung.pruefung_abgeschlossen", lauf=lauf, neu=len(neu),
                     offen=Verstoss.objects.filter(status=Verstoss.Status.OFFEN).count())
    return lauf


def befund_bewerten(verstoss, status, stellungnahme, benutzer):
    """Stellungnahme zu einem Befund: „begründet" (z. B. Notfall § 14 ArbZG, Ausnahme § 10) oder „erledigt"
    (Maßnahme ergriffen). Eine Begründung ist Pflicht; der Befund selbst bleibt erhalten."""
    if status not in (Verstoss.Status.BEGRUENDET, Verstoss.Status.ERLEDIGT, Verstoss.Status.OFFEN):
        raise ZeitFehler("Unbekannter Status.")
    stellungnahme = (stellungnahme or "").strip()
    if status != Verstoss.Status.OFFEN and not stellungnahme:
        raise ZeitFehler("Bitte eine Stellungnahme angeben (z. B. Ausnahmegrund oder ergriffene Maßnahme).")
    verstoss.status, verstoss.stellungnahme = status, stellungnahme[:500]
    verstoss.bearbeitet_von, verstoss.bearbeitet_am = benutzer, timezone.now()
    verstoss.save(update_fields=["status", "stellungnahme", "bearbeitet_von", "bearbeitet_am"])
    return verstoss


# ------------------------------------------------------------------ Zugriffsprotokoll

def zugriff_protokollieren(benutzer, bereich, zweck, mitarbeiter=None, parameter=None):
    if zweck not in Zugriff.Zweck.values:
        raise ZeitFehler("Bitte einen zulässigen Zweck für die Auswertung wählen.")
    if zweck == Zugriff.Zweck.LEISTUNG and not leistungsprofile_erlaubt():
        raise ZeitFehler("Leistungsbeurteilungen sind ohne Betriebsvereinbarung mit dieser Funktion unzulässig.")
    return Zugriff.objects.create(
        benutzer=benutzer if getattr(benutzer, "pk", None) else None, benutzername=_name(benutzer),
        bereich=bereich, zweck=zweck, mitarbeiter=mitarbeiter,
        parameter={k: str(v) for k, v in (parameter or {}).items() if v not in (None, "")})


# ------------------------------------------------------------------ Korrekturprotokoll (Hash-Kette)

def pruefsumme_berechnen(k):
    daten = {
        "zeitpunkt": k.zeitpunkt.isoformat(), "objekt": k.objekt, "objekt_id": k.objekt_id, "aktion": k.aktion,
        "mitarbeiter": k.mitarbeiter_id, "vorher": k.vorher, "nachher": k.nachher, "grund": k.grund,
        "benutzer": k.benutzername, "vorgaenger": k.vorgaenger_pruefsumme,
    }
    return hashlib.sha256(json.dumps(daten, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def korrektur_protokollieren(*, art, objekt_id, aktion, mitarbeiter, vorher, nachher, grund, benutzer=None):
    """Fügt einen Eintrag an das Korrekturprotokoll an (in der Transaktion der Korrektur)."""
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", [KETTEN_SPERRE])
        vorgaenger = Zeitkorrektur.objects.order_by("-pk").values_list("pruefsumme", flat=True).first() or ""
        k = Zeitkorrektur(zeitpunkt=timezone.now().replace(microsecond=0), objekt=art, objekt_id=objekt_id,
                          aktion=aktion, mitarbeiter=mitarbeiter, vorher=vorher or {}, nachher=nachher or {},
                          grund=(grund or "")[:300], benutzer=benutzer if getattr(benutzer, "pk", None) else None,
                          benutzername=_name(benutzer), vorgaenger_pruefsumme=vorgaenger)
        k.pruefsumme = pruefsumme_berechnen(k)
        k.save()
    return k


def kette_pruefen():
    """Prüft die Hash-Kette des Korrekturprotokolls → (Anzahl, [Fehler]). Nach einem Löschlauf beginnt die Kette
    beim ältesten verbliebenen Eintrag (dessen Vorgänger-Prüfsumme verweist auf einen gelöschten Eintrag)."""
    fehler, vorher, anzahl = [], None, 0
    for k in Zeitkorrektur.objects.order_by("pk").iterator():
        anzahl += 1
        if vorher is None:
            if k.vorgaenger_pruefsumme and not Loeschlauf.objects.filter(anzahl__has_key="korrekturen").exists():
                fehler.append(f"Korrekturprotokoll #{k.pk}: Anfang der Kette fehlt.")
        elif k.vorgaenger_pruefsumme != vorher:
            fehler.append(f"Korrekturprotokoll #{k.pk}: Verkettung unterbrochen.")
        if pruefsumme_berechnen(k) != k.pruefsumme:
            fehler.append(f"Korrekturprotokoll #{k.pk}: Prüfsumme abweichend.")
        vorher = k.pruefsumme
    return anzahl, fehler


# ------------------------------------------------------------------ Anwesenheit korrigieren / nachtragen

def anwesenheit_stand(a):
    return {"kommen": a.kommen.isoformat() if a.kommen else None, "gehen": a.gehen.isoformat() if a.gehen else None,
            "bemerkung": a.bemerkung}


def _anwesenheit_pruefen(ma, kommen, gehen, grund, ausser=None):
    from apps.produktion.models import Anwesenheit

    if not (grund or "").strip():
        raise ZeitFehler("Bitte einen Korrekturgrund angeben.")
    if kommen is None:
        raise ZeitFehler("Bitte die Kommen-Zeit angeben.")
    if gehen is not None and gehen < kommen:
        raise ZeitFehler("„Gehen“ liegt vor „Kommen“.")
    if kommen > timezone.now() or (gehen and gehen > timezone.now()):
        raise ZeitFehler("Zeiten in der Zukunft sind nicht zulässig.")
    qs = Anwesenheit.objects.filter(mitarbeiter=ma)
    if ausser is not None:
        qs = qs.exclude(pk=ausser.pk)
    if gehen is not None:
        qs = qs.filter(kommen__lt=gehen)
    for a in qs:
        if a.gehen is None or a.gehen > kommen:
            raise ZeitFehler(f"Überschneidung mit der Anwesenheit ab {timezone.localtime(a.kommen):%d.%m. %H:%M}.")


@transaction.atomic
def anwesenheit_korrigieren(anwesenheit, *, kommen, gehen, grund, benutzer=None):
    """Korrektur von Kommen/Gehen (Recht bde/ändern) – Vorher/Nachher im Korrekturprotokoll."""
    from apps.produktion.models import Anwesenheit

    a = Anwesenheit.objects.select_for_update().get(pk=anwesenheit.pk)
    _anwesenheit_pruefen(a.mitarbeiter, kommen, gehen, grund, ausser=a)
    vorher = anwesenheit_stand(a)
    a.kommen, a.gehen = kommen, gehen
    a.save(update_fields=["kommen", "gehen"])
    veroeffentlichen("bde.korrigiert", objekt=a, art=Zeitkorrektur.Objekt.ANWESENHEIT,
                     aktion=Zeitkorrektur.Aktion.KORREKTUR, mitarbeiter=a.mitarbeiter, vorher=vorher,
                     nachher=anwesenheit_stand(a), grund=grund.strip(), benutzer=benutzer)
    return a


@transaction.atomic
def anwesenheit_nachtragen(ma, *, kommen, gehen, grund, benutzer=None):
    from apps.produktion.models import Anwesenheit

    if gehen is None:
        raise ZeitFehler("Für einen Nachtrag sind Kommen und Gehen erforderlich.")
    _anwesenheit_pruefen(ma, kommen, gehen, grund)
    a = Anwesenheit.objects.create(mitarbeiter=ma, kommen=kommen, gehen=gehen,
                                   bemerkung=f"Nachtrag: {grund.strip()}"[:200])
    veroeffentlichen("bde.korrigiert", objekt=a, art=Zeitkorrektur.Objekt.ANWESENHEIT,
                     aktion=Zeitkorrektur.Aktion.NACHTRAG, mitarbeiter=ma, vorher={},
                     nachher=anwesenheit_stand(a), grund=grund.strip(), benutzer=benutzer)
    return a


# ------------------------------------------------------------------ Anonymisierte Auswertung (Betriebsrat)

def _zeitraum_grenzen(von, bis):
    tz = timezone.get_current_timezone()
    return (timezone.make_aware(datetime.combine(von, datetime.min.time()), tz),
            timezone.make_aware(datetime.combine(bis + timedelta(days=1), datetime.min.time()), tz))


def aggregiert(von, bis, bv=None):
    """Befunde je Gruppe (Lohngruppe) und Regel – ohne Namen. Bezugsgruppe sind alle Mitarbeiter mit Anwesenheit
    im Zeitraum. Gruppen unter der Mindestgruppengröße werden zu „Übrige" zusammengefasst; bleibt auch diese zu
    klein, wird sie unterdrückt. Liegt der ganze Betrieb unter der Mindestgruppe, gibt es keine Auswertung.
    Feste Anzahl Abfragen (3), unabhängig von der Datenmenge."""
    from apps.produktion.models import Anwesenheit

    k = mindestgruppe(bv)
    anfang, ende = _zeitraum_grenzen(von, bis)
    personen = dict(Anwesenheit.objects.filter(kommen__gte=anfang, kommen__lt=ende)
                    .values_list("mitarbeiter_id", "mitarbeiter__lohngruppe").distinct())
    gruppe_von = {ma: (lg or "ohne Lohngruppe") for ma, lg in personen.items()}
    groesse = defaultdict(int)
    for g in gruppe_von.values():
        groesse[g] += 1
    zuordnung = {g: (g if n >= k else UEBRIGE) for g, n in groesse.items()}
    gross = defaultdict(int)
    for g, n in groesse.items():
        gross[zuordnung[g]] += n
    unterdrueckt = [g for g, n in gross.items() if n < k]
    regeln = [r for r, _ in Regel.choices]
    zeilen = {g: {"gruppe": g, "personen": n, "regeln": {r: {"befunde": 0, "betroffene": set()} for r in regeln},
                  "offen": 0} for g, n in gross.items() if n >= k}
    monate = defaultdict(lambda: defaultdict(int))
    gesamt = {r: {"befunde": 0, "betroffene": set()} for r in regeln}
    insgesamt_ok = len(personen) >= k
    for ma, regel, datum, status in Verstoss.objects.filter(datum__gte=von, datum__lte=bis).values_list(
            "mitarbeiter_id", "regel", "datum", "status"):
        if not insgesamt_ok:
            break
        g = zuordnung[gruppe_von[ma]] if ma in gruppe_von else None
        gesamt[regel]["befunde"] += 1
        gesamt[regel]["betroffene"].add(ma)
        monate[datum.strftime("%Y-%m")][regel] += 1
        if g in zeilen:
            zeilen[g]["regeln"][regel]["befunde"] += 1
            zeilen[g]["regeln"][regel]["betroffene"].add(ma)
            zeilen[g]["offen"] += status == Verstoss.Status.OFFEN

    def fertig(regelwerte):
        return {r: {"befunde": w["befunde"], "betroffene": len(w["betroffene"])} for r, w in regelwerte.items()}

    return {
        "von": von, "bis": bis, "mindestgruppe": k, "personen": len(personen), "auswertbar": insgesamt_ok,
        "regeln": [{"code": r, "name": n, "paragraf": PARAGRAF[r]} for r, n in Regel.choices],
        "gruppen": [dict(z, regeln=fertig(z["regeln"])) for z in sorted(zeilen.values(), key=lambda z: (
            z["gruppe"] == UEBRIGE, z["gruppe"]))] if insgesamt_ok else [],
        "gesamt": fertig(gesamt) if insgesamt_ok else {},
        "monate": [{"monat": m, "regeln": dict(w)} for m, w in sorted(monate.items())] if insgesamt_ok else [],
        "unterdrueckt": len(unterdrueckt),
    }


def aggregiert_csv(daten):
    """CSV für den Betriebsrat: nur Gruppenwerte (Semikolon, UTF-8 mit BOM), keine Namen oder Personalnummern."""
    puffer = io.StringIO()
    puffer.write("\ufeff")
    w = csv.writer(puffer, delimiter=";")
    w.writerow([f"ArbZG-Auswertung {daten['von']:%d.%m.%Y} bis {daten['bis']:%d.%m.%Y}",
                f"Mindestgruppe {daten['mindestgruppe']}", f"Personen {daten['personen']}"])
    if not daten["auswertbar"]:
        w.writerow(["Keine Auswertung: weniger Personen als die Mindestgruppengröße."])
        return puffer.getvalue()
    w.writerow(["Gruppe", "Personen", "Offene Befunde"]
               + [f"{r['name']} – Befunde" for r in daten["regeln"]]
               + [f"{r['name']} – Betroffene" for r in daten["regeln"]])
    zeilen = list(daten["gruppen"]) + [{"gruppe": "Gesamt", "personen": daten["personen"], "offen": "",
                                        "regeln": daten["gesamt"]}]
    for z in zeilen:
        w.writerow([z["gruppe"], z["personen"], z["offen"]]
                   + [z["regeln"][r["code"]]["befunde"] for r in daten["regeln"]]
                   + [z["regeln"][r["code"]]["betroffene"] for r in daten["regeln"]])
    if daten["unterdrueckt"]:
        w.writerow([f"{daten['unterdrueckt']} Gruppe(n) unter der Mindestgruppengröße nicht ausgewiesen."])
    return puffer.getvalue()


# ------------------------------------------------------------------ Tagesübersicht / eigene Zeiten

def tagesuebersicht(ma, von, bis):
    """Arbeitstage eines Mitarbeiters mit Beginn, Ende, Arbeitszeit, Pausen und Befunden (3 Abfragen)."""
    bv = aktive_bv()
    pauschal = bool(bv and bv.pausen_pauschal)
    tage = arbzg.arbeitstage(von, bis, [ma.pk]).get(ma.pk, [])
    befunde = defaultdict(list)
    for v in Verstoss.objects.filter(mitarbeiter=ma, datum__gte=von, datum__lte=bis):
        befunde[v.datum].append(v)
    zeilen = [{"datum": t.datum, "beginn": t.beginn, "ende": t.ende, "arbeit_h": round(t.arbeit_min(pauschal) / 60, 2),
               "pause_min": int(t.pause_min), "bloecke": t.bloecke, "befunde": befunde.get(t.datum, [])}
              for t in reversed(tage)]
    return {"zeilen": zeilen, "summe_h": round(sum(z["arbeit_h"] for z in zeilen), 2),
            "befunde": sum(len(z["befunde"]) for z in zeilen), "pauschal": pauschal}


def leistungsprofil(ma, monate=6):
    """Leistungsgrad je Monat (Zeitakkord) – nur zulässig, wenn die Betriebsvereinbarung es erlaubt."""
    from apps.produktion.services import akkord_auswertung

    if not leistungsprofile_erlaubt():
        raise ZeitFehler("Leistungsprofile sind nur mit einer Betriebsvereinbarung zulässig, die sie ausdrücklich "
                         "erlaubt.")
    heute = timezone.localdate()
    erg = []
    for i in range(monate - 1, -1, -1):
        anfang = monate_zurueck(heute.replace(day=1), i)
        ende = min(monate_zurueck(heute.replace(day=1), i - 1) - timedelta(days=1), heute)
        a = akkord_auswertung(anfang, ende, mitarbeiter=ma)
        z = a["zeilen"][0] if a["zeilen"] else None
        erg.append({"monat": anfang, "leistungsgrad": z["leistungsgrad"] if z else None,
                    "ist_akkord_min": z["ist_akkord_min"] if z else 0, "vorgabe_min": z["vorgabe_min"] if z else 0})
    return erg


# ------------------------------------------------------------------ Löschfristen

def stichtage(bv, heute=None):
    heute = heute or timezone.localdate()
    return {feld: monate_zurueck(heute, getattr(bv, feld)) for feld in Betriebsvereinbarung.FRISTEN
            if getattr(bv, feld)}


def loeschlauf(benutzer=None, heute=None, trocken=False):
    """Löscht personenbezogene Zeitdaten, deren Aufbewahrungsfrist laut aktiver Betriebsvereinbarung abgelaufen ist:
    abgeschlossene Anwesenheiten, ArbZG-Befunde, Zugriffs- und Korrekturprotokoll. Stempelungen (Auftragszeiten)
    bleiben als Kalkulations- und Lohngrundlage erhalten. Ohne aktive Vereinbarung wird nichts gelöscht.
    ``trocken=True`` zählt nur. Liefert den ``Loeschlauf`` (bzw. bei trocken ein Dict der Anzahlen)."""
    from apps.produktion.models import Anwesenheit

    bv = aktive_bv(heute)
    if bv is None:
        raise ZeitFehler("Ohne in Kraft gesetzte Betriebsvereinbarung werden keine Löschfristen angewendet.")
    tage = stichtage(bv, heute)
    tz = timezone.get_current_timezone()

    def grenze(tag):
        return timezone.make_aware(datetime.combine(tag, datetime.min.time()), tz)

    mengen = {}
    if "frist_anwesenheit" in tage:
        mengen["anwesenheiten"] = Anwesenheit.objects.filter(kommen__lt=grenze(tage["frist_anwesenheit"]),
                                                             gehen__isnull=False)
    if "frist_verstoesse" in tage:
        mengen["befunde"] = Verstoss.objects.filter(datum__lt=tage["frist_verstoesse"])
    if "frist_zugriffe" in tage:
        mengen["zugriffe"] = Zugriff.objects.filter(zeitpunkt__lt=grenze(tage["frist_zugriffe"]))
    if "frist_korrekturen" in tage:
        mengen["korrekturen"] = Zeitkorrektur.objects.filter(zeitpunkt__lt=grenze(tage["frist_korrekturen"]))
    if trocken:
        return {name: qs.count() for name, qs in mengen.items()}
    anzahl = {}
    with transaction.atomic():
        pg = connection.vendor == "postgresql"
        if pg:
            with connection.cursor() as cur:  # gibt die Lösch-Trigger nur für diese Transaktion frei
                cur.execute("SET LOCAL erp.loeschlauf = '1'")
        for name, qs in mengen.items():
            # _raw_delete: keine Modell-/Signal-Logik → keine Kopie der gelöschten Personendaten im Audit-Log
            anzahl[name] = qs._raw_delete(qs.db) if qs.exists() else 0
        if pg:  # sofort wieder sperren – auch wenn der Löschlauf in einer äußeren Transaktion läuft
            # (bei einem Fehler macht das Zurückrollen des Savepoints SET LOCAL ohnehin rückgängig)
            with connection.cursor() as cur:
                cur.execute("SET LOCAL erp.loeschlauf = '0'")
        lauf = Loeschlauf.objects.create(
            benutzername=_name(benutzer), stichtage={k: v.isoformat() for k, v in tage.items()},
            anzahl={k: int(v or 0) for k, v in anzahl.items()}, betriebsvereinbarung=str(bv)[:250])
    veroeffentlichen("zeiterfassung.loeschlauf", lauf=lauf)
    return lauf


# ------------------------------------------------------------------ Terminal

def terminal_hinweise(ma):
    """ArbZG-Hinweise für das Terminal nach Kommen/Gehen – abschaltbar über die Betriebsvereinbarung."""
    bv = aktive_bv()
    if bv is not None and not bv.terminal_warnungen:
        return []
    try:
        return arbzg.hinweise_live(ma, pauschal=bool(bv and bv.pausen_pauschal))
    except Exception:  # Hinweise dürfen eine Buchung nie verhindern
        return []


def kennzahlen():
    """Kennzahlen ohne Personenbezug für Übersicht und Dashboard (2 Abfragen)."""
    offen = dict(Verstoss.objects.filter(status=Verstoss.Status.OFFEN).values("schwere")
                 .annotate(n=Count("pk")).values_list("schwere", "n"))
    return {"offen_verstoesse": offen.get(Verstoss.Schwere.VERSTOSS, 0),
            "offen_warnungen": offen.get(Verstoss.Schwere.WARNUNG, 0),
            "letzter_lauf": Pruefungslauf.objects.order_by("-gestartet_am").first()}


def standardzeitraum():
    """Laufender Monat und die zwei Vormonate bis heute."""
    heute = timezone.localdate()
    return monate_zurueck(date(heute.year, heute.month, 1), 2), heute
