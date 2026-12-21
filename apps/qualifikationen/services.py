"""Fachlogik Qualifikationen (P6 C2): wirksame Gültigkeitszeiträume, Status je Person und Qualifikation zum
Stichtag, Qualifikationsmatrix, anonyme Abdeckung je Arbeitsplatz, Verlängerungsplanung, Nachweise (Entwurf →
Freigabe → Korrektur/Widerruf), Schulungen/Unterweisungen und das unveränderliche Protokoll (Hash-Kette).

Status einer Person für eine Qualifikation am Stichtag:

* ``GUELTIG``     – ein wirksamer Nachweis deckt den Stichtag ab und läuft nicht innerhalb des Vorlaufs ab
* ``LAEUFT_AB``   – ein wirksamer Nachweis deckt den Stichtag ab, endet aber innerhalb von ``vorlauf_tage``
* ``ABGELAUFEN``  – es gab einen Nachweis, dessen Gültigkeit (oder die durch Widerruf verkürzte) vorbei ist
* ``FEHLT``       – nie nachgewiesen (oder erst künftig gültig)

„Wirksam“ sind freigegebene Erteilungen und Korrekturen, die nicht selbst durch eine freigegebene Korrektur ersetzt
wurden. Ein freigegebener Widerruf beendet die Gültigkeit am Tag vor seinem „gültig ab“.
"""
import calendar
import hashlib
import json
import mimetypes
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.core.files.base import ContentFile
from django.db import connection, transaction
from django.utils import timezone

from apps.core.nummernkreise import naechste_nummer

from .models import (NACHWEISFELDER, SCHULUNGSFELDER, Anforderung, Nachweis, Qualifikation, QualifikationFehler,
                     Qualifikationsprotokoll, Schulung, Teilnahme)

MODUL = "qualifikationen"
NK_NACHWEIS = "QUALINACHWEIS"
NK_SCHULUNG = "SCHULUNG"
KETTEN_SPERRE = 470841  # pg_advisory_xact_lock-Schlüssel der Qualifikationsprotokoll-Kette (Personal: 470840)
MAX_DATEI = 20 * 1024 * 1024
HINWEIS_TAGE = 30  # Dashboard: ablaufende Nachweise in den nächsten 30 Tagen

GUELTIG, LAEUFT_AB, ABGELAUFEN, FEHLT = "GUELTIG", "LAEUFT_AB", "ABGELAUFEN", "FEHLT"
STATUS_TEXT = {GUELTIG: "gültig", LAEUFT_AB: "läuft ab", ABGELAUFEN: "abgelaufen", FEHLT: "fehlt"}


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def _name(benutzer):
    return benutzer.get_username() if getattr(benutzer, "pk", None) else "System"


def _json(wert):
    if wert is None or isinstance(wert, (bool, int, str)):
        return wert
    if isinstance(wert, (list, tuple)):
        return [_json(w) for w in wert]
    if isinstance(wert, Decimal):
        return str(wert)
    if hasattr(wert, "isoformat"):
        return wert.isoformat()
    return str(wert)


def monate_addieren(tag, monate):
    """Datum + Monate (Monatsende wird begrenzt, z. B. 31.01. + 1 Monat = 28./29.02.)."""
    m = tag.month - 1 + monate
    jahr, monat = tag.year + m // 12, m % 12 + 1
    return date(jahr, monat, min(tag.day, calendar.monthrange(jahr, monat)[1]))


def gueltig_bis_vorschlag(qualifikation, ab):
    """Standard-Ende eines Nachweises: ``ab`` + Gültigkeit − 1 Tag (leer = unbefristet)."""
    if not qualifikation.gueltigkeit_monate or not ab:
        return None
    return monate_addieren(ab, qualifikation.gueltigkeit_monate) - timedelta(days=1)


# ------------------------------------------------------------------ Protokoll (Hash-Kette)

def pruefsumme_protokoll(p):
    daten = {"zeitpunkt": p.zeitpunkt.isoformat(), "mitarbeiter": p.mitarbeiter_id, "aktion": p.aktion,
             "objekt": p.objekt, "daten": p.daten, "grund": p.grund, "benutzer": p.benutzername,
             "vorgaenger": p.vorgaenger_pruefsumme}
    return hashlib.sha256(json.dumps(daten, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def protokollieren(aktion, *, mitarbeiter=None, objekt="", daten=None, grund="", benutzer=None):
    """Hängt einen Eintrag an das Qualifikationsprotokoll an (serialisiert per Advisory-Lock)."""
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", [KETTEN_SPERRE])
        vorgaenger = (Qualifikationsprotokoll.objects.order_by("-pk").values_list("pruefsumme", flat=True).first()
                      or "")
        p = Qualifikationsprotokoll(
            zeitpunkt=timezone.now().replace(microsecond=0), mitarbeiter=mitarbeiter, aktion=aktion,
            objekt=objekt[:60], daten={k: _json(v) for k, v in (daten or {}).items()}, grund=(grund or "")[:300],
            benutzer=_benutzer(benutzer), benutzername=_name(benutzer), vorgaenger_pruefsumme=vorgaenger)
        p.pruefsumme = pruefsumme_protokoll(p)
        p.save()
    return p


def kette_pruefen():
    fehler, vorher, anzahl = [], "", 0
    for p in Qualifikationsprotokoll.objects.order_by("pk").iterator():
        anzahl += 1
        if p.vorgaenger_pruefsumme != vorher:
            fehler.append(f"Qualifikationsprotokoll #{p.pk}: Verkettung unterbrochen.")
        if pruefsumme_protokoll(p) != p.pruefsumme:
            fehler.append(f"Qualifikationsprotokoll #{p.pk}: Prüfsumme abweichend.")
        vorher = p.pruefsumme
    return anzahl, fehler


def integritaet_pruefen():
    """Hash-Kette des Protokolls und Prüfsummen aller freigegebenen Nachweise → (Anzahl, [Fehler])."""
    anzahl, fehler = kette_pruefen()
    for n in Nachweis.objects.filter(status=Nachweis.Status.FREIGEGEBEN).iterator():
        anzahl += 1
        if pruefsumme_nachweis(n) != n.pruefsumme:
            fehler.append(f"Qualifikationsnachweis {n.nummer}: Prüfsumme abweichend.")
    return anzahl, fehler


# ------------------------------------------------------------------ Nachweis: Prüfsumme

def _txt(wert):
    if wert is None:
        return ""
    if hasattr(wert, "isoformat"):
        return wert.isoformat()
    return str(wert)


def pruefsumme_nachweis(n):
    """SHA-256 über die fachlichen Felder – identisch zur Berechnung im Trigger ``qualifikationen_nachweis_gobd``."""
    werte = [n.mitarbeiter_id, n.qualifikation_id, n.nummer, n.art, n.quelle, n.quelle_text, n.schulung_id,
             n.erworben_am, n.gueltig_ab, n.gueltig_bis, n.bemerkung, n.korrektur_von_id, n.sha256,
             n.erstellt_von_id, n.freigegeben_von_id]
    return hashlib.sha256("\x1f".join(_txt(w) for w in werte).encode("utf-8")).hexdigest()


def nachweis_daten(n):
    return {"qualifikation": n.qualifikation.code, "art": n.art, **{f: getattr(n, f) for f in NACHWEISFELDER},
            "sha256": n.sha256 or None}


# ------------------------------------------------------------------ Gültigkeitszeiträume und Status

def zeitraeume(mitarbeiter_ids=None, qualifikation_ids=None):
    """{(mitarbeiter_id, qualifikation_id): [(nachweis, ab, bis_effektiv), …]} aufsteigend nach ``ab`` – nur wirksame
    Nachweise; ``bis_effektiv`` berücksichtigt Widerrufe. Eine Abfrage für beliebig viele Personen/Qualifikationen."""
    qs = Nachweis.objects.filter(status=Nachweis.Status.FREIGEGEBEN)
    if mitarbeiter_ids is not None:
        qs = qs.filter(mitarbeiter_id__in=list(mitarbeiter_ids))
    if qualifikation_ids is not None:
        qs = qs.filter(qualifikation_id__in=list(qualifikation_ids))
    alle = list(qs.only("pk", "mitarbeiter_id", "qualifikation_id", "nummer", "art", "gueltig_ab", "gueltig_bis",
                        "korrektur_von_id", "erworben_am").order_by("gueltig_ab", "freigegeben_am", "pk"))
    ersetzt, widerrufen = set(), {}
    for n in alle:
        if n.korrektur_von_id and n.art == Nachweis.Art.KORREKTUR:
            ersetzt.add(n.korrektur_von_id)
        elif n.korrektur_von_id and n.art == Nachweis.Art.WIDERRUF:
            widerrufen[n.korrektur_von_id] = n.gueltig_ab
    ergebnis = defaultdict(list)
    for n in alle:
        if n.art == Nachweis.Art.WIDERRUF or n.pk in ersetzt:
            continue
        bis = n.gueltig_bis
        if n.pk in widerrufen:
            ende = widerrufen[n.pk] - timedelta(days=1)
            bis = ende if bis is None else min(bis, ende)
        if bis is not None and bis < n.gueltig_ab:
            continue  # vor Beginn widerrufen → nie wirksam gewesen
        ergebnis[(n.mitarbeiter_id, n.qualifikation_id)].append((n, n.gueltig_ab, bis))
    return ergebnis


def status_am(liste, stichtag, vorlauf_tage):
    """Status für die Zeiträume einer Person/Qualifikation → {"code", "text", "bis", "nachweis", "ab"}."""
    deckend = [z for z in liste if z[1] <= stichtag and (z[2] is None or z[2] >= stichtag)]
    if deckend:
        # bei Überschneidung zählt der am längsten gültige Nachweis (unbefristet zuerst)
        n, ab, bis = max(deckend, key=lambda z: z[2] or date.max)
        code = LAEUFT_AB if bis is not None and bis <= stichtag + timedelta(days=vorlauf_tage) else GUELTIG
        return {"code": code, "text": STATUS_TEXT[code], "bis": bis, "ab": ab, "nachweis": n}
    vorbei = [z for z in liste if z[2] is not None and z[2] < stichtag]
    if vorbei:
        n, ab, bis = max(vorbei, key=lambda z: z[2])
        return {"code": ABGELAUFEN, "text": STATUS_TEXT[ABGELAUFEN], "bis": bis, "ab": ab, "nachweis": n}
    kuenftig = [z for z in liste if z[1] > stichtag]
    return {"code": FEHLT, "text": STATUS_TEXT[FEHLT], "bis": None, "nachweis": None,
            "ab": min(z[1] for z in kuenftig) if kuenftig else None}


def ist_einsetzbar(status):
    return status["code"] in (GUELTIG, LAEUFT_AB)


def geplante_teilnahmen(mitarbeiter_ids=None, qualifikation_ids=None, ab=None):
    """{(mitarbeiter_id, qualifikation_id): Termin der nächsten geplanten Schulung} (angemeldet, Status geplant)."""
    ab = ab or timezone.localdate()
    qs = Teilnahme.objects.filter(schulung__status=Schulung.Status.GEPLANT, schulung__termin__gte=ab)
    if mitarbeiter_ids is not None:
        qs = qs.filter(mitarbeiter_id__in=list(mitarbeiter_ids))
    if qualifikation_ids is not None:
        qs = qs.filter(schulung__qualifikation_id__in=list(qualifikation_ids))
    ergebnis = {}
    for ma, q, termin in qs.order_by("schulung__termin").values_list("mitarbeiter_id", "schulung__qualifikation_id",
                                                                       "schulung__termin"):
        ergebnis.setdefault((ma, q), termin)
    return ergebnis


def _aktive_mitarbeiter():
    from apps.stammdaten.models import Mitarbeiter

    return Mitarbeiter.objects.filter(aktiv=True).order_by("nachname", "vorname", "personalnummer")


def mitarbeiter_im_team(team, datum):
    """IDs der Mitarbeiter, deren am ``datum`` gültiger Vertragsstand (Personal, C1) dem Team zugeordnet ist."""
    from apps.personal.models import Personalakte
    from apps.personal.services import aktuelle_staende

    akten = dict(Personalakte.objects.values_list("pk", "mitarbeiter_id"))
    staende = aktuelle_staende(list(akten), datum)
    return {akten[a] for a, s in staende.items() if s.team_id == team.pk}


def matrix_spalten(arbeitsplatz=None):
    """Spalten der Matrix: Anforderungen des Arbeitsplatzes, sonst alle Qualifikationen mit Anforderung (sonst alle
    aktiven). → [(qualifikation, pflicht oder None)]"""
    if arbeitsplatz is not None:
        return [(a.qualifikation, a.pflicht) for a in
                arbeitsplatz.qualifikationsanforderungen.select_related("qualifikation")
                .order_by("-pflicht", "qualifikation__code")]
    qs = Qualifikation.objects.filter(aktiv=True)
    mit_anf = qs.filter(anforderungen__isnull=False).distinct()
    return [(q, None) for q in (mit_anf if mit_anf.exists() else qs).order_by("code")]


def matrix_zeilen(mitarbeiter, spalten, stichtag):
    """Zeilen der Matrix für eine Seite Mitarbeiter → [{"ma", "zellen": [status…], "erfuellt": bool|None}]."""
    ma_ids = [m.pk for m in mitarbeiter]
    q_ids = [q.pk for q, _ in spalten]
    zr = zeitraeume(ma_ids, q_ids)
    geplant = geplante_teilnahmen(ma_ids, q_ids)
    zeilen = []
    for m in mitarbeiter:
        zellen = []
        for q, pflicht in spalten:
            s = status_am(zr.get((m.pk, q.pk), []), stichtag, q.vorlauf_tage)
            s.update(qualifikation=q, pflicht=pflicht, geplant=geplant.get((m.pk, q.pk)))
            zellen.append(s)
        pflichten = [z for z in zellen if z["pflicht"]]
        zeilen.append({"ma": m, "zellen": zellen,
                       "erfuellt": all(ist_einsetzbar(z) for z in pflichten) if pflichten else None})
    return zeilen


def mitarbeiter_status(mitarbeiter, stichtag=None):
    """Alle Qualifikationen, zu denen die Person Nachweise hat → [status] (für Detailseite und „Meine“)."""
    stichtag = stichtag or timezone.localdate()
    zr = zeitraeume([mitarbeiter.pk])
    quals = {q.pk: q for q in Qualifikation.objects.filter(pk__in=[q for _, q in zr])}
    geplant = geplante_teilnahmen([mitarbeiter.pk])
    ergebnis = []
    for (_, q_id), liste in zr.items():
        q = quals[q_id]
        s = status_am(liste, stichtag, q.vorlauf_tage)
        s.update(qualifikation=q, geplant=geplant.get((mitarbeiter.pk, q_id)))
        ergebnis.append(s)
    return sorted(ergebnis, key=lambda s: s["qualifikation"].code)


# ------------------------------------------------------------------ Abdeckung (anonym), Fristen, Hinweise

def abdeckung(arbeitsplatz_ids, stichtag=None, nur_pflicht=True):
    """Anonyme Abdeckung je Arbeitsplatz und Anforderung – ohne Namen (Hallenmonitor, spätere Schichtplanung).

    → [{"arbeitsplatz", "anforderung", "gueltig": Anzahl einsetzbar, "laeuft_ab": davon im Vorlauf,
        "ampel": "ok" | "knapp" | "unterdeckt"}]. „knapp“: Mindestanzahl nur erreicht, weil Nachweise im Vorlauf
    mitgezählt werden, oder die Abdeckung fällt nach deren Ablauf unter die Mindestanzahl."""
    stichtag = stichtag or timezone.localdate()
    anf = (Anforderung.objects.filter(arbeitsplatz_id__in=list(arbeitsplatz_ids), qualifikation__aktiv=True)
           .select_related("arbeitsplatz", "qualifikation").order_by("arbeitsplatz__code", "-pflicht",
                                                                     "qualifikation__code"))
    if nur_pflicht:
        anf = anf.filter(pflicht=True)
    anf = list(anf)
    if not anf:
        return []
    ma_ids = list(_aktive_mitarbeiter().values_list("pk", flat=True))
    zr = zeitraeume(ma_ids, {a.qualifikation_id for a in anf})
    zaehler = {}
    for q_id in {a.qualifikation_id for a in anf}:
        q = next(a.qualifikation for a in anf if a.qualifikation_id == q_id)
        g = l = 0
        for ma in ma_ids:
            s = status_am(zr.get((ma, q_id), []), stichtag, q.vorlauf_tage)
            if s["code"] == GUELTIG:
                g += 1
            elif s["code"] == LAEUFT_AB:
                g += 1
                l += 1
        zaehler[q_id] = (g, l)
    ergebnis = []
    for a in anf:
        g, l = zaehler[a.qualifikation_id]
        ampel = "unterdeckt" if g < a.mindestanzahl else ("knapp" if g - l < a.mindestanzahl else "ok")
        ergebnis.append({"arbeitsplatz": a.arbeitsplatz, "anforderung": a, "gueltig": g, "laeuft_ab": l,
                         "ampel": ampel})
    return ergebnis


def fristen(tage=None, stichtag=None, qualifikation=None):
    """Verlängerungsplanung: Nachweise aktiver Mitarbeiter, die ablaufen (Vorlauf der Qualifikation bzw. ``tage``)
    oder abgelaufen sind und nicht durch einen neueren ersetzt wurden. Mit Hinweis auf geplante Schulungen."""
    stichtag = stichtag or timezone.localdate()
    mitarbeiter = {m.pk: m for m in _aktive_mitarbeiter()}
    quals = {q.pk: q for q in Qualifikation.objects.filter(aktiv=True)}
    if qualifikation is not None:
        quals = {k: v for k, v in quals.items() if k == qualifikation.pk}
    zr = zeitraeume(list(mitarbeiter), list(quals))
    geplant = geplante_teilnahmen(list(mitarbeiter), list(quals))
    eintraege = []
    for (ma_id, q_id), liste in zr.items():
        q = quals[q_id]
        s = status_am(liste, stichtag, q.vorlauf_tage if tage is None else tage)
        if s["code"] in (LAEUFT_AB, ABGELAUFEN):
            eintraege.append({**s, "ma": mitarbeiter[ma_id], "qualifikation": q, "geplant": geplant.get((ma_id, q_id)),
                              "tage": (s["bis"] - stichtag).days,
                              "tage_abs": abs((s["bis"] - stichtag).days)})
    return sorted(eintraege, key=lambda e: (e["bis"], e["qualifikation"].code, e["ma"].nachname))


def hinweise_fuer(mitarbeiter, arbeitsplatz_id, stichtag=None):
    """Kurze Hinweise für die Person selbst (BDE-Terminal): Pflichtanforderungen des Arbeitsplatzes, die nicht gültig
    nachgewiesen sind oder bald ablaufen. Nur Hinweis – die Buchung wird nie verhindert."""
    stichtag = stichtag or timezone.localdate()
    anf = list(Anforderung.objects.filter(arbeitsplatz_id=arbeitsplatz_id, pflicht=True, qualifikation__aktiv=True)
               .select_related("qualifikation", "arbeitsplatz"))
    if not anf:
        return []
    zr = zeitraeume([mitarbeiter.pk], [a.qualifikation_id for a in anf])
    texte = []
    for a in anf:
        q = a.qualifikation
        s = status_am(zr.get((mitarbeiter.pk, q.pk), []), stichtag, q.vorlauf_tage)
        if s["code"] == FEHLT:
            texte.append(f"Für {a.arbeitsplatz.code} ist „{q.bezeichnung}“ erforderlich – kein gültiger Nachweis "
                         "hinterlegt. Bitte bei der Vorgesetzten / dem Vorgesetzten melden.")
        elif s["code"] == ABGELAUFEN:
            texte.append(f"„{q.bezeichnung}“ (erforderlich für {a.arbeitsplatz.code}) ist seit "
                         f"{s['bis'] + timedelta(days=1):%d.%m.%Y} abgelaufen. Bitte bei der Vorgesetzten / dem "
                         "Vorgesetzten melden.")
        elif s["code"] == LAEUFT_AB:
            texte.append(f"„{q.bezeichnung}“ läuft am {s['bis']:%d.%m.%Y} ab – Verlängerung einplanen.")
    return texte


# ------------------------------------------------------------------ Nachweise: Entwurf, Freigabe, Korrektur

def _datei_setzen(n, datei):
    inhalt = datei.read()
    if not inhalt:
        raise QualifikationFehler("Die Datei ist leer.")
    if len(inhalt) > MAX_DATEI:
        raise QualifikationFehler(f"Die Datei ist größer als {MAX_DATEI // (1024 * 1024)} MB.")
    name = (getattr(datei, "name", "") or "nachweis").rsplit("/", 1)[-1][:200]
    teile = name.rsplit(".", 1)
    endung = f".{teile[1][:10].lower()}" if len(teile) == 2 and teile[1].isalnum() else ""
    n.dateiname = name
    n.mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    n.sha256 = hashlib.sha256(inhalt).hexdigest()
    n.datei.save(f"{n.sha256[:16]}{endung}", ContentFile(inhalt), save=False)


def _pruefen(n):
    if n.gueltig_bis and n.gueltig_bis < n.gueltig_ab:
        raise QualifikationFehler("„Gültig bis“ darf nicht vor „gültig ab“ liegen.")
    if n.art == Nachweis.Art.ERTEILUNG and n.erworben_am and n.erworben_am > timezone.localdate():
        raise QualifikationFehler("Das Erwerbsdatum darf nicht in der Zukunft liegen.")
    if n.art != Nachweis.Art.ERTEILUNG:
        alt = n.korrektur_von
        if alt is None or alt.status != Nachweis.Status.FREIGEGEBEN or alt.art == Nachweis.Art.WIDERRUF:
            raise QualifikationFehler("Korrektur und Widerruf beziehen sich immer auf einen freigegebenen Nachweis.")
        if alt.mitarbeiter_id != n.mitarbeiter_id or alt.qualifikation_id != n.qualifikation_id:
            raise QualifikationFehler("Korrektur/Widerruf müssen Mitarbeiter und Qualifikation beibehalten.")
        if not n.quelle_text.strip():
            raise QualifikationFehler("Bitte den Grund der Korrektur bzw. des Widerrufs angeben.")


def entwurf_speichern(n, benutzer, datei=None):
    """Speichert einen Nachweis-Entwurf (neu oder geändert) und protokolliert ihn."""
    if n.pk and Nachweis.objects.filter(pk=n.pk, status=Nachweis.Status.FREIGEGEBEN).exists():
        raise QualifikationFehler("Freigegebene Nachweise sind unveränderlich – bitte eine Korrektur anlegen.")
    _pruefen(n)
    with transaction.atomic():
        if not n.pk:
            n.erstellt_von = _benutzer(benutzer)
        if datei:
            _datei_setzen(n, datei)
        n.status = Nachweis.Status.ENTWURF
        n.save()
        protokollieren(Qualifikationsprotokoll.Aktion.NACHWEIS_ENTWURF, mitarbeiter=n.mitarbeiter,
                       objekt=f"Entwurf #{n.pk}", daten=nachweis_daten(n), benutzer=benutzer)
    return n


def entwurf_loeschen(n, benutzer):
    if n.status != Nachweis.Status.ENTWURF:
        raise QualifikationFehler("Nur Entwürfe können gelöscht werden.")
    datei = n.datei.name
    with transaction.atomic():
        protokollieren(Qualifikationsprotokoll.Aktion.NACHWEIS_GELOESCHT, mitarbeiter=n.mitarbeiter,
                       objekt=f"Entwurf #{n.pk}", daten=nachweis_daten(n), benutzer=benutzer)
        n.delete()
        if datei:
            transaction.on_commit(lambda: Nachweis.datei.field.storage.delete(datei))


def _festschreiben(n, benutzer):
    """Vergibt Nummer und Prüfsumme und speichert den Nachweis als freigegeben (Trigger prüft die Prüfsumme)."""
    n.nummer = naechste_nummer(NK_NACHWEIS)
    n.status = Nachweis.Status.FREIGEGEBEN
    n.freigegeben_von = _benutzer(benutzer)
    n.freigegeben_am = timezone.now()
    n.pruefsumme = pruefsumme_nachweis(n)
    n.save()
    protokollieren(Qualifikationsprotokoll.Aktion.NACHWEIS_FREIGEGEBEN, mitarbeiter=n.mitarbeiter, objekt=n.nummer,
                   daten=nachweis_daten(n), grund=n.quelle_text, benutzer=benutzer)
    return n


def freigeben(n, benutzer):
    """Gibt einen Entwurf frei – danach unveränderlich. Liefert den Nachweis."""
    with transaction.atomic():
        # korrektur_von ist nullable (LEFT JOIN) – FOR UPDATE nur auf die eigene Zeile
        n = Nachweis.objects.select_for_update(of=("self",)).select_related(
            "korrektur_von", "qualifikation", "mitarbeiter").get(pk=n.pk)
        if n.status != Nachweis.Status.ENTWURF:
            raise QualifikationFehler("Der Nachweis ist bereits freigegeben.")
        _pruefen(n)
        if n.korrektur_von_id:
            alt = Nachweis.objects.select_for_update().get(pk=n.korrektur_von_id)
            if alt.folgenachweise.filter(status=Nachweis.Status.FREIGEGEBEN).exists():
                raise QualifikationFehler(f"{alt.nummer} wurde bereits korrigiert oder widerrufen.")
            if n.art == Nachweis.Art.WIDERRUF and n.gueltig_ab < alt.gueltig_ab:
                raise QualifikationFehler("Ein Widerruf kann frühestens ab Beginn der Gültigkeit wirken.")
        return _festschreiben(n, benutzer)


def folge_entwurf(alt, art, benutzer):
    """Legt einen Korrektur- oder Widerrufs-Entwurf zu einem freigegebenen Nachweis an (oder liefert den offenen)."""
    if alt.status != Nachweis.Status.FREIGEGEBEN or alt.art == Nachweis.Art.WIDERRUF:
        raise QualifikationFehler("Nur freigegebene Nachweise können korrigiert oder widerrufen werden.")
    if alt.folgenachweise.filter(status=Nachweis.Status.FREIGEGEBEN).exists():
        raise QualifikationFehler(f"{alt.nummer} wurde bereits korrigiert oder widerrufen.")
    offen = alt.folgenachweise.filter(status=Nachweis.Status.ENTWURF, art=art).first()
    if offen:
        return offen
    neu = Nachweis(mitarbeiter=alt.mitarbeiter, qualifikation=alt.qualifikation, korrektur_von=alt, art=art,
                   schulung=alt.schulung, erworben_am=alt.erworben_am, erstellt_von=_benutzer(benutzer))
    if art == Nachweis.Art.KORREKTUR:
        neu.quelle = Nachweis.Quelle.KORREKTUR
        neu.gueltig_ab, neu.gueltig_bis, neu.bemerkung = alt.gueltig_ab, alt.gueltig_bis, alt.bemerkung
        neu.dateiname, neu.mime, neu.sha256, neu.datei = alt.dateiname, alt.mime, alt.sha256, alt.datei.name
    else:
        neu.quelle = Nachweis.Quelle.SONSTIGE
        neu.gueltig_ab = max(timezone.localdate(), alt.gueltig_ab)
    neu.save()
    return neu


# ------------------------------------------------------------------ Schulungen und Unterweisungen

def schulung_daten(s, teilnehmer=None):
    daten = {f: getattr(s, f) for f in SCHULUNGSFELDER}
    daten["qualifikation"] = s.qualifikation.code
    if teilnehmer is not None:
        daten["teilnehmer"] = ", ".join(teilnehmer)
    return daten


def _teilnehmer_abgleichen(s, mitarbeiter):
    vorhanden = {t.mitarbeiter_id: t for t in s.teilnahmen.all()}
    neu = {m.pk for m in mitarbeiter}
    for ma_id, t in vorhanden.items():
        if ma_id not in neu:
            t.delete()
    Teilnahme.objects.bulk_create([Teilnahme(schulung=s, mitarbeiter_id=ma) for ma in neu - set(vorhanden)])
    return sorted(m.personalnummer for m in mitarbeiter)


def schulung_speichern(s, mitarbeiter, benutzer):
    """Legt eine geplante Schulung an (Nummer aus dem Nummernkreis) bzw. ändert sie samt Teilnehmerliste."""
    if s.pk and not Schulung.objects.filter(pk=s.pk, status=Schulung.Status.GEPLANT).exists():
        raise QualifikationFehler("Durchgeführte oder abgesagte Schulungen sind unveränderlich.")
    with transaction.atomic():
        neu = not s.pk
        if neu:
            s.nummer = naechste_nummer(NK_SCHULUNG)
            s.erstellt_von = _benutzer(benutzer)
        s.save()
        nummern = _teilnehmer_abgleichen(s, mitarbeiter)
        protokollieren(Qualifikationsprotokoll.Aktion.SCHULUNG_ANGELEGT if neu
                       else Qualifikationsprotokoll.Aktion.SCHULUNG_GEAENDERT, objekt=s.nummer,
                       daten=schulung_daten(s, nummern), benutzer=benutzer)
    return s


def schulung_abschliessen(s, ergebnisse, benutzer):
    """Schließt eine Schulung als durchgeführt ab. ``ergebnisse``: {teilnahme_id: Ergebnis}. Für erfolgreiche
    Teilnehmende entsteht je ein freigegebener Nachweis (Quelle Schulung, gültig ab Termin, Standard-Gültigkeit).
    Danach sind Schulung und Teilnehmerliste unveränderlich. Liefert die Anzahl erzeugter Nachweise."""
    with transaction.atomic():
        s = Schulung.objects.select_for_update().select_related("qualifikation").get(pk=s.pk)
        if s.status != Schulung.Status.GEPLANT:
            raise QualifikationFehler("Die Schulung ist bereits abgeschlossen oder abgesagt.")
        if s.termin > timezone.localdate():
            raise QualifikationFehler("Eine Schulung kann frühestens am Schulungstag abgeschlossen werden.")
        teilnahmen = list(s.teilnahmen.select_related("mitarbeiter"))
        if not teilnahmen:
            raise QualifikationFehler("Ohne Teilnehmende kann die Schulung nicht abgeschlossen werden.")
        erlaubt = {Teilnahme.Ergebnis.ERFOLGREICH, Teilnahme.Ergebnis.NICHT_BESTANDEN,
                   Teilnahme.Ergebnis.NICHT_ERSCHIENEN}
        liste, erzeugt = [], 0
        for t in teilnahmen:
            ergebnis = ergebnisse.get(t.pk)
            if ergebnis not in erlaubt:
                raise QualifikationFehler(f"Bitte das Ergebnis für {t.mitarbeiter.name} angeben.")
            t.ergebnis = ergebnis
            if ergebnis == Teilnahme.Ergebnis.ERFOLGREICH:
                n = Nachweis(mitarbeiter=t.mitarbeiter, qualifikation=s.qualifikation, art=Nachweis.Art.ERTEILUNG,
                             quelle=Nachweis.Quelle.SCHULUNG, quelle_text=f"{s.nummer} {s.titel}"[:200], schulung=s,
                             erworben_am=s.termin, gueltig_ab=s.termin,
                             gueltig_bis=gueltig_bis_vorschlag(s.qualifikation, s.termin),
                             erstellt_von=_benutzer(benutzer))
                t.nachweis = _festschreiben(n, benutzer)
                erzeugt += 1
            t.save()
            liste.append(f"{t.mitarbeiter.personalnummer}: {t.get_ergebnis_display()}")
        s.status = Schulung.Status.DURCHGEFUEHRT
        s.abgeschlossen_am = timezone.now()
        s.abgeschlossen_von = _benutzer(benutzer)
        s.save()
        protokollieren(Qualifikationsprotokoll.Aktion.SCHULUNG_DURCHGEFUEHRT, objekt=s.nummer,
                       daten=schulung_daten(s, liste), benutzer=benutzer)
    return erzeugt


def schulung_absagen(s, grund, benutzer):
    if not (grund or "").strip():
        raise QualifikationFehler("Bitte einen Grund für die Absage angeben.")
    with transaction.atomic():
        s = Schulung.objects.select_for_update().get(pk=s.pk)
        if s.status != Schulung.Status.GEPLANT:
            raise QualifikationFehler("Die Schulung ist bereits abgeschlossen oder abgesagt.")
        s.status = Schulung.Status.ABGESAGT
        s.bemerkung = (s.bemerkung + "\n" if s.bemerkung else "") + f"Abgesagt: {grund.strip()}"
        s.abgeschlossen_am = timezone.now()
        s.abgeschlossen_von = _benutzer(benutzer)
        s.save()
        protokollieren(Qualifikationsprotokoll.Aktion.SCHULUNG_ABGESAGT, objekt=s.nummer, grund=grund,
                       benutzer=benutzer)
    return s


def nachweis_abgerufen(n, benutzer, selbst=False):
    protokollieren(Qualifikationsprotokoll.Aktion.NACHWEIS_ABGERUFEN, mitarbeiter=n.mitarbeiter,
                   objekt=n.nummer or f"Entwurf #{n.pk}", grund="Abruf unter „Meine Qualifikationen“" if selbst else "",
                   benutzer=benutzer)
