"""Fachlogik der Vertragsverwaltung (P5 Feature E9) – einzige Stelle, an der Verträge ihren Zustand ändern.

Laufzeit und Fristen:

* Laufzeitende = Beginn + Erstlaufzeit − 1 Tag, sofern kein Ende angegeben ist; ohne beides ist der Vertrag
  unbefristet.
* Befristete Verträge sind zum Laufzeitende kündbar: letzter Kündigungstag = Laufzeitende − Kündigungsfrist
  (bei Monatsfristen von einem Monatsletzten aus wieder auf den Monatsletzten, z. B. 30.06. − 3 Monate = 31.03.).
* Mit Verlängerungsautomatik verlängert sich die Laufzeit ohne fristgerechte Kündigung um die eingestellten
  Monate; ist der letzte Kündigungstag der laufenden Periode verstrichen, gilt die Frist der nächsten Periode.
* Unbefristete Verträge sind mit Frist zum eingestellten Termin (Monats-, Quartals-, Halbjahres-, Jahresende oder
  jederzeit) kündbar, frühestens zum Ende der Mindestlaufzeit. Eine Frist wird hier nur für das Ende der
  Mindestlaufzeit überwacht; der nächstmögliche Kündigungstermin wird auf der Detailseite angezeigt.
* Jede Frist hat ein Erinnerungsdatum (Frist − „Erinnerung (Tage vorher)“, Wiedervorlagen am Tag selbst). Der
  tägliche Job ``vertraege.fristen`` verlängert fällige Verträge automatisch, beendet abgelaufene und erinnert den
  Verantwortlichen (Dashboard, Ereignis ``vertraege.frist_faellig`` und – falls eingerichtet – E-Mail) genau einmal
  je Frist.

Vertraulichkeit: vertrauliche Verträge (samt Fristen, Versionen, Dokumenten und Protokoll) sehen nur Superuser,
der Verantwortliche, der Ersteller und Mitglieder der berechtigten Gruppen (``sichtbare_vertraege``).

Versionen: jede Änderung schreibt einen vollständigen Vertragsstand (kanonisches JSON) mit Hashkette
(SHA-256 über Vorgänger-Prüfsumme + Inhalt) – per Datenbank-Trigger geprüft und unveränderbar.
"""
import calendar
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.core.nummernkreise import naechste_nummer

from .models import (Vertrag, VertragDokument, VertragFehler, VertragProtokoll, Vertragsfrist, Vertragstyp,
                     VertragVersion, sha256)
from .prozesse import PROZESS

logger = logging.getLogger(__name__)

Aktion = VertragProtokoll.Aktion
Status = Vertrag.Status
FristArt = Vertragsfrist.Art

# Felder des Vertragsstands (Versionen, Änderungserkennung)
STAMMFELDER = ("titel", "typ", "art", "partner", "partner_text", "referenz", "beschreibung", "beginn",
               "laufzeit_monate", "ende", "mindestlaufzeit_monate", "kuendigungsfrist_wert",
               "kuendigungsfrist_einheit", "kuendigung_ausrichtung", "automatische_verlaengerung",
               "verlaengerung_monate", "wert", "waehrung", "zahlungsrhythmus", "verantwortlich", "erinnerung_tage",
               "wiedervorlage", "wiedervorlage_text", "vertraulich")
STATUSFELDER = ("status", "gekuendigt_am", "gekuendigt_durch", "kuendigung_zum", "kuendigung_grund", "beendet_am",
                "freigegeben_am", "freigegeben_von", "nachweis_pruefsumme")


GRUPPEN_FEHLER = "Berechtigte Gruppen nur bei vertraulichen Verträgen angeben."


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def _name(benutzer):
    b = _benutzer(benutzer)
    return (b.get_full_name() or b.username) if b else "System"


def sichtbar_q(benutzer, praefix=""):
    """Q-Filter für Verträge, die der Benutzer sehen darf (``praefix`` z. B. ``"vertrag__"`` für Fristen)."""
    if getattr(benutzer, "is_superuser", False):
        return Q()
    if not getattr(benutzer, "pk", None):
        return Q(**{f"{praefix}vertraulich": False})
    gruppen = Vertrag.gruppen.through.objects.filter(group__user=benutzer).values("vertrag_id")
    return (Q(**{f"{praefix}vertraulich": False}) | Q(**{f"{praefix}verantwortlich": benutzer})
            | Q(**{f"{praefix}erstellt_von": benutzer}) | Q(**{f"{praefix}pk__in": gruppen}))


def sichtbare_vertraege(benutzer, qs=None):
    qs = Vertrag.objects.all() if qs is None else qs
    return qs.filter(sichtbar_q(benutzer))


def darf_sehen(benutzer, v):
    return sichtbare_vertraege(benutzer, Vertrag.objects.filter(pk=v.pk)).exists()


def _gruppen_ids(v):
    return sorted(v.gruppen.values_list("pk", flat=True)) if v.pk else []


def protokollieren(aktion, text="", *, vertrag=None, benutzer=None):
    bezug = (vertrag.nummer if vertrag else "")[:40]
    return VertragProtokoll.objects.create(aktion=aktion, vertrag=vertrag, bezug=bezug,
                                           text=(text or "")[:500], benutzer=_benutzer(benutzer))


# ------------------------------------------------------------------ Datumsrechnung

def _monatsletzter(d):
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def monate_addieren(d, monate):
    m = d.month - 1 + monate
    jahr, monat = d.year + m // 12, m % 12 + 1
    return d.replace(year=jahr, month=monat, day=min(d.day, calendar.monthrange(jahr, monat)[1]))


def ende_aus_laufzeit(beginn, monate):
    """Laufzeitende einer Periode von ``monate`` Monaten ab ``beginn`` (z. B. 01.01. + 12 → 31.12.)."""
    return monate_addieren(beginn, monate) - timedelta(days=1)


def frist_abziehen(d, wert, einheit):
    """Letzter Tag, an dem eine Erklärung mit dieser Frist zum Termin ``d`` zugehen muss."""
    if einheit == Vertrag.Fristeinheit.TAGE:
        return d - timedelta(days=wert)
    if einheit == Vertrag.Fristeinheit.WOCHEN:
        return d - timedelta(weeks=wert)
    erg = monate_addieren(d, -wert)
    return _monatsletzter(erg) if d == _monatsletzter(d) else erg


def frist_addieren(d, wert, einheit):
    if einheit == Vertrag.Fristeinheit.TAGE:
        return d + timedelta(days=wert)
    if einheit == Vertrag.Fristeinheit.WOCHEN:
        return d + timedelta(weeks=wert)
    return monate_addieren(d, wert)


def periodenende(d, ausrichtung):
    A = Vertrag.Ausrichtung
    if ausrichtung == A.JEDERZEIT:
        return d
    if ausrichtung == A.MONATSENDE:
        return _monatsletzter(d)
    schritt = {A.QUARTALSENDE: 3, A.HALBJAHRESENDE: 6, A.JAHRESENDE: 12}[ausrichtung]
    monat = ((d.month - 1) // schritt + 1) * schritt
    return _monatsletzter(date(d.year, monat, 1))


def _verlaengertes_ende(ende, monate):
    return ende_aus_laufzeit(ende + timedelta(days=1), monate)


def kuendigungstermin(v, stichtag=None):
    """Nächstmöglicher ordentlicher Kündigungstermin ab ``stichtag`` → (wirksam zum, letzter Kündigungstag)."""
    stichtag = stichtag or timezone.localdate()
    wert, einheit = v.kuendigungsfrist_wert or 0, v.kuendigungsfrist_einheit
    if v.ende:
        termin = v.ende
        letzter = frist_abziehen(termin, wert, einheit)
        if v.automatische_verlaengerung and v.verlaengerung_monate:
            for _ in range(600):
                if letzter >= stichtag:
                    break
                termin = _verlaengertes_ende(termin, v.verlaengerung_monate)
                letzter = frist_abziehen(termin, wert, einheit)
        return termin, letzter
    fruehest = frist_addieren(stichtag, wert, einheit)
    if v.mindestlaufzeit_monate:
        fruehest = max(fruehest, ende_aus_laufzeit(v.beginn, v.mindestlaufzeit_monate))
    termin = periodenende(fruehest, v.kuendigung_ausrichtung)
    return termin, frist_abziehen(termin, wert, einheit)


# ------------------------------------------------------------------ Versionen

def _wert(obj, feld):
    w = getattr(obj, f"{feld}_id") if feld in ("art", "partner", "verantwortlich", "freigegeben_von") \
        else getattr(obj, feld)
    if isinstance(w, (date, Decimal)):
        return w.isoformat() if isinstance(w, date) else str(w)
    return w


def vertragsstand(v):
    """Vollständiger Vertragsstand als Dict (Grundlage der Versionen und des PDF-Nachweises)."""
    stand = {f: _wert(v, f) for f in STAMMFELDER + STATUSFELDER}
    stand.update(nummer=v.nummer, version=v.version, art_text=str(v.art), partner_text_anzeige=v.partner_name,
                 gruppen=_gruppen_ids(v),
                 verantwortlich_text=_name(v.verantwortlich) if v.verantwortlich_id else "")
    return stand


def _kanonisch(daten):
    return json.dumps(daten, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _speichern(v, felder, anlass, benutzer, aenderungen=None):
    """Speichert die Felder mit neuer Versionsnummer und schreibt die Version (Hashkette)."""
    letzte = v.versionen.order_by("-version").first()
    v.version = (letzte.version if letzte else 0) + 1
    v.geaendert_am = timezone.now()
    v.save(update_fields=list(dict.fromkeys([*felder, "version", "geaendert_am"])))
    inhalt = _kanonisch(vertragsstand(v))
    vorgaenger = letzte.pruefsumme if letzte else ""
    VertragVersion.objects.create(vertrag=v, version=v.version, anlass=anlass[:200], aenderungen=aenderungen or [],
                                  inhalt=inhalt, vorgaenger_pruefsumme=vorgaenger,
                                  pruefsumme=sha256(vorgaenger + inhalt), benutzer=_benutzer(benutzer))
    return v


def versionen_pruefen(v):
    """Prüft die Hashkette aller Versionen → Liste der fehlerhaften Versionsnummern (leer = in Ordnung)."""
    fehler, vorgaenger = [], ""
    for ver in v.versionen.order_by("version"):
        if ver.vorgaenger_pruefsumme != vorgaenger or not ver.pruefsumme_ok:
            fehler.append(ver.version)
        vorgaenger = ver.pruefsumme
    return fehler


def vergleich(alt, neu):
    """Unterschiede zweier Versionen → Liste (Feld, alt, neu)."""
    a, n = json.loads(alt.inhalt), json.loads(neu.inhalt)
    return [(k, a.get(k), n.get(k)) for k in sorted(set(a) | set(n)) if a.get(k) != n.get(k) and k != "version"]


# ------------------------------------------------------------------ Prüfung & Anlage

def _d(wert, feld="Betrag"):
    if wert is None or wert == "":
        return Decimal("0.00")
    try:
        return Decimal(str(wert).replace(",", "."))
    except (InvalidOperation, ValueError):
        raise VertragFehler(f"{feld}: „{wert}“ ist keine gültige Zahl.") from None


def _pruefen(v):
    if not (v.titel or "").strip():
        raise VertragFehler("Bitte eine Bezeichnung angeben.")
    if v.typ != Vertragstyp.SONSTIG and not v.partner_id:
        raise VertragFehler("Kunden- und Lieferantenverträge brauchen einen Geschäftspartner als Vertragspartner.")
    if v.partner_id:
        if v.typ == Vertragstyp.KUNDE and not v.partner.ist_kunde:
            raise VertragFehler(f"{v.partner.name} ist nicht als Kunde gekennzeichnet.")
        if v.typ == Vertragstyp.LIEFERANT and not v.partner.ist_lieferant:
            raise VertragFehler(f"{v.partner.name} ist nicht als Lieferant gekennzeichnet.")
    if v.typ == Vertragstyp.SONSTIG and not v.partner_id and not (v.partner_text or "").strip():
        raise VertragFehler("Bitte einen Vertragspartner (Geschäftspartner oder Freitext) angeben.")
    if not v.beginn:
        raise VertragFehler("Bitte den Vertragsbeginn angeben.")
    if v.ende is None and v.laufzeit_monate:
        v.ende = ende_aus_laufzeit(v.beginn, v.laufzeit_monate)
    if v.ende and v.ende < v.beginn:
        raise VertragFehler("Das Laufzeitende liegt vor dem Vertragsbeginn.")
    if v.automatische_verlaengerung:
        if not v.ende:
            raise VertragFehler("Die Verlängerungsautomatik braucht ein Laufzeitende bzw. eine Erstlaufzeit.")
        if not v.verlaengerung_monate:
            raise VertragFehler("Bitte angeben, um wie viele Monate sich der Vertrag verlängert.")
    v.wert = _d(v.wert)
    if abs(v.wert) >= Decimal("1e12"):
        raise VertragFehler("Der Betrag ist zu groß.")
    v.wert = v.wert.quantize(Decimal("0.01"))
    if v.wert < 0:
        raise VertragFehler("Der Betrag darf nicht negativ sein.")
    v.waehrung = (v.waehrung or "EUR").strip().upper()
    if len(v.waehrung) != 3 or not v.waehrung.isalpha():
        raise VertragFehler("Die Währung muss ein dreistelliger ISO-Code sein (z. B. EUR).")
    if not v.art_id:
        raise VertragFehler("Bitte eine Vertragsart wählen.")


def vertrag_anlegen(benutzer=None, gruppen=None, **felder):
    with transaction.atomic():
        v = Vertrag(**felder)
        v.erstellt_von = _benutzer(benutzer)
        _pruefen(v)
        v.nummer = naechste_nummer("VERTRAG", timezone.localdate())
        v.version = 0
        if gruppen and not v.vertraulich:
            raise VertragFehler(GRUPPEN_FEHLER)
        v.save()
        if gruppen:
            v.gruppen.set(gruppen)
        _speichern(v, [], "Vertrag angelegt", benutzer)
        protokollieren(Aktion.ANGELEGT, f"{v.titel} – {v.partner_name}", vertrag=v, benutzer=benutzer)
        fristen_berechnen(v)
    return v


def _sperren(v):
    return (Vertrag.objects.select_for_update(of=("self",)).select_related("art", "partner", "verantwortlich")
            .get(pk=v.pk))


def vertrag_aendern(v, daten, benutzer=None, anlass=""):
    """Übernimmt geänderte Stammfelder (dict Feld → Wert), schreibt Version, Protokoll und Fristen neu."""
    with transaction.atomic():
        v = _sperren(v)
        if not v.bearbeitbar:
            raise VertragFehler(f"Vertrag ist {v.get_status_display().lower()} und kann nicht mehr geändert werden.")
        alt = {f: _wert(v, f) for f in STAMMFELDER}
        daten = dict(daten)
        gruppen_alt = _gruppen_ids(v)
        gruppen_neu = sorted(g.pk if hasattr(g, "pk") else int(g) for g in daten.pop("gruppen")) \
            if "gruppen" in daten else gruppen_alt
        for feld, wert in daten.items():
            if feld not in STAMMFELDER:
                raise VertragFehler(f"Feld „{feld}“ ist nicht änderbar.")
            setattr(v, feld, wert)
        if (v.status == Status.ENTWURF and v.laufzeit_monate and _wert(v, "laufzeit_monate") != alt["laufzeit_monate"]
                and _wert(v, "ende") == alt["ende"]):
            v.ende = None   # Erstlaufzeit geändert, Ende nicht → Ende neu aus der Erstlaufzeit berechnen
        _pruefen(v)
        if gruppen_neu and not v.vertraulich:
            raise VertragFehler(GRUPPEN_FEHLER)
        geaendert = [f for f in STAMMFELDER if _wert(v, f) != alt[f]]
        if not geaendert and gruppen_neu == gruppen_alt:
            return v
        if v.status != Status.ENTWURF and "typ" in geaendert:
            raise VertragFehler("Der Vertragstyp eines freigegebenen Vertrags kann nicht geändert werden.")
        namen = [str(Vertrag._meta.get_field(f).verbose_name) for f in geaendert]
        aenderungen = [{"feld": f, "alt": alt[f], "neu": _wert(v, f)} for f in geaendert]
        if gruppen_neu != gruppen_alt:
            v.gruppen.set(gruppen_neu)
            namen.append("Berechtigte Gruppen")
            aenderungen.append({"feld": "gruppen", "alt": gruppen_alt, "neu": gruppen_neu})
        _speichern(v, geaendert, anlass or ("Nachtrag/Änderung: " + ", ".join(namen)), benutzer,
                   aenderungen=aenderungen)
        protokollieren(Aktion.GEAENDERT, ", ".join(namen), vertrag=v, benutzer=benutzer)
        fristen_berechnen(v)
    return v


# ------------------------------------------------------------------ Statuswechsel

def nachweis_text(v, benutzer, zeitpunkt):
    return "\n".join([
        f"Vertragsfreigabe {v.nummer} (Version {v.version + 1})",
        f"Bezeichnung: {v.titel}",
        f"Typ/Art: {v.get_typ_display()} / {v.art}",
        f"Vertragspartner: {v.partner_name}",
        f"Laufzeit: {v.beginn:%d.%m.%Y} – {f'{v.ende:%d.%m.%Y}' if v.ende else 'unbefristet'}",
        f"Kündigungsfrist: {v.kuendigungsfrist_text}",
        "Verlängerung: " + (f"automatisch um {v.verlaengerung_monate} Monate" if v.automatische_verlaengerung
                            else "keine"),
        f"Betrag: {v.wert} {v.waehrung} ({v.get_zahlungsrhythmus_display()})",
        f"Freigegeben von: {_name(benutzer)} am {timezone.localtime(zeitpunkt):%d.%m.%Y %H:%M}",
    ])


def freigeben(v, benutzer=None):
    """Entwurf → Aktiv. Mit aktiver Workflow-Definition „vertraege.freigabe“ nur nach genehmigter Freigabe."""
    with transaction.atomic():
        v = _sperren(v)
        if v.status != Status.ENTWURF:
            raise VertragFehler("Nur Vertragsentwürfe können freigegeben werden.")
        _pruefen(v)
        if "apps.workflows" in settings.INSTALLED_APPS:
            from apps.workflows import sperre

            sperre.pruefen(v, PROZESS, VertragFehler, benutzer)
        jetzt = timezone.now()
        v.nachweis = nachweis_text(v, benutzer, jetzt)
        v.nachweis_pruefsumme = sha256(v.nachweis)
        v.status, v.freigegeben_am, v.freigegeben_von = Status.AKTIV, jetzt, _benutzer(benutzer)
        _speichern(v, ["status", "freigegeben_am", "freigegeben_von", "nachweis", "nachweis_pruefsumme"],
                   "Freigegeben", benutzer)
        protokollieren(Aktion.FREIGEGEBEN, f"SHA-256 {v.nachweis_pruefsumme[:16]}…", vertrag=v, benutzer=benutzer)
        fristen_berechnen(v)
        veroeffentlichen("vertraege.freigegeben", vertrag=v, benutzer=_benutzer(benutzer))
    return v


def kuendigen(v, *, durch=Vertrag.Kuendiger.EIGEN, am=None, zum=None, grund="", benutzer=None):
    """Kündigung erfassen: Vertrag läuft bis „wirksam zum“ und endet dann (Job oder „Beenden“)."""
    with transaction.atomic():
        v = _sperren(v)
        if v.status != Status.AKTIV:
            raise VertragFehler("Nur aktive Verträge können gekündigt werden.")
        if durch not in Vertrag.Kuendiger.values:
            raise VertragFehler("Bitte angeben, wer gekündigt hat.")
        am = am or timezone.localdate()
        termin, _letzter = kuendigungstermin(v, am)
        if zum is None:
            zum = termin
        elif zum < termin and durch != Vertrag.Kuendiger.EINVERNEHMLICH:
            raise VertragFehler(f"Fristgerecht ist die Kündigung frühestens zum {termin:%d.%m.%Y} möglich – "
                                "für ein früheres Ende „einvernehmlich (Aufhebung)“ wählen.")
        if zum < v.beginn:
            raise VertragFehler("Das Vertragsende kann nicht vor dem Vertragsbeginn liegen.")
        v.status, v.gekuendigt_am, v.gekuendigt_durch = Status.GEKUENDIGT, am, durch
        v.kuendigung_zum, v.kuendigung_grund = zum, (grund or "")[:300]
        _speichern(v, ["status", "gekuendigt_am", "gekuendigt_durch", "kuendigung_zum", "kuendigung_grund"],
                   f"Gekündigt zum {zum:%d.%m.%Y}", benutzer)
        protokollieren(Aktion.GEKUENDIGT, f"{v.get_gekuendigt_durch_display()} am {am:%d.%m.%Y} zum {zum:%d.%m.%Y}"
                       + (f": {grund}" if grund else ""), vertrag=v, benutzer=benutzer)
        fristen_berechnen(v)
        veroeffentlichen("vertraege.gekuendigt", vertrag=v, zum=zum, benutzer=_benutzer(benutzer))
    return v


def verlaengern(v, monate=None, benutzer=None, automatisch=False):
    """Laufzeitende um ``monate`` (Standard: Verlängerungsmonate des Vertrags) fortschreiben."""
    with transaction.atomic():
        v = _sperren(v)
        if v.status != Status.AKTIV:
            raise VertragFehler("Nur aktive Verträge können verlängert werden.")
        if not v.ende:
            raise VertragFehler("Unbefristete Verträge brauchen keine Verlängerung.")
        monate = int(monate or v.verlaengerung_monate or 0)
        if monate <= 0:
            raise VertragFehler("Bitte eine Verlängerung in Monaten (> 0) angeben.")
        alt = v.ende
        v.ende = _verlaengertes_ende(alt, monate)
        art = "automatisch" if automatisch else "manuell"
        _speichern(v, ["ende"], f"Laufzeit {art} verlängert bis {v.ende:%d.%m.%Y}", benutzer,
                   aenderungen=[{"feld": "ende", "alt": alt.isoformat(), "neu": v.ende.isoformat()}])
        protokollieren(Aktion.VERLAENGERT, f"{art} um {monate} Monate: {alt:%d.%m.%Y} → {v.ende:%d.%m.%Y}",
                       vertrag=v, benutzer=benutzer)
        fristen_berechnen(v)
        veroeffentlichen("vertraege.verlaengert", vertrag=v, ende=v.ende, automatisch=automatisch)
    return v


def beenden(v, datum=None, benutzer=None, grund=""):
    with transaction.atomic():
        v = _sperren(v)
        if v.status not in Vertrag.LAUFENDE_STATI:
            raise VertragFehler("Nur aktive oder gekündigte Verträge können beendet werden.")
        datum = datum or v.kuendigung_zum or min(v.ende or timezone.localdate(), timezone.localdate())
        v.status, v.beendet_am = Status.BEENDET, datum
        _offene_auto_fristen_entfernen(v)
        _speichern(v, ["status", "beendet_am"], f"Beendet zum {datum:%d.%m.%Y}", benutzer)
        protokollieren(Aktion.BEENDET, f"zum {datum:%d.%m.%Y}" + (f": {grund}" if grund else ""), vertrag=v,
                       benutzer=benutzer)
        veroeffentlichen("vertraege.beendet", vertrag=v, datum=datum)
    return v


def stornieren(v, grund, benutzer=None):
    with transaction.atomic():
        v = _sperren(v)
        if v.status != Status.ENTWURF:
            raise VertragFehler("Nur Vertragsentwürfe können storniert werden – laufende Verträge kündigen.")
        if not (grund or "").strip():
            raise VertragFehler("Bitte einen Stornogrund angeben.")
        v.status = Status.STORNIERT
        _offene_auto_fristen_entfernen(v)
        _speichern(v, ["status"], f"Storniert: {grund}", benutzer)
        protokollieren(Aktion.STORNIERT, grund, vertrag=v, benutzer=benutzer)
    return v


# ------------------------------------------------------------------ Fristen

def _offene_auto_fristen_entfernen(v):
    Vertragsfrist.objects.filter(vertrag=v, automatisch=True, erledigt=False).delete()


def soll_fristen(v, heute=None):
    """Automatische Fristen aus den Vertragsdaten → Liste (art, datum, bezeichnung, erinnern_ab)."""
    heute = heute or timezone.localdate()
    vorlauf = timedelta(days=v.erinnerung_tage or 0)
    soll = []
    if v.status in Vertrag.ENDSTATI:
        return soll
    if v.status == Status.GEKUENDIGT:
        soll.append((FristArt.ENDE, v.kuendigung_zum, "Vertragsende (gekündigt)", v.kuendigung_zum - vorlauf))
    elif v.ende and v.automatische_verlaengerung:
        termin, letzter = kuendigungstermin(v, heute)
        soll.append((FristArt.KUENDIGUNG, letzter,
                     f"Letzter Kündigungstag zum {termin:%d.%m.%Y} (sonst Verlängerung um {v.verlaengerung_monate} "
                     "Monate)", letzter - vorlauf))
        soll.append((FristArt.VERLAENGERUNG, termin,
                     f"Automatische Verlängerung um {v.verlaengerung_monate} Monate", termin - vorlauf))
    elif v.ende:
        soll.append((FristArt.ENDE, v.ende, "Vertragsende (keine automatische Verlängerung) – Anschluss prüfen",
                     v.ende - vorlauf))
    elif v.mindestlaufzeit_monate:
        min_ende = periodenende(ende_aus_laufzeit(v.beginn, v.mindestlaufzeit_monate), v.kuendigung_ausrichtung)
        letzter = frist_abziehen(min_ende, v.kuendigungsfrist_wert or 0, v.kuendigungsfrist_einheit)
        if letzter >= heute:
            soll.append((FristArt.MINDESTLAUFZEIT, letzter,
                         f"Letzter Kündigungstag zum Ende der Mindestlaufzeit ({min_ende:%d.%m.%Y})",
                         letzter - vorlauf))
    if v.wiedervorlage:
        soll.append((FristArt.WIEDERVORLAGE, v.wiedervorlage, v.wiedervorlage_text or "Wiedervorlage",
                     v.wiedervorlage))
    return soll


def fristen_berechnen(v, heute=None):
    """Gleicht die automatischen, offenen Fristen mit dem Soll ab (Erinnerungsstatus gleicher Fristen bleibt)."""
    soll = {(art, datum): (bez, ab) for art, datum, bez, ab in soll_fristen(v, heute)}
    vorhanden = list(Vertragsfrist.objects.filter(vertrag=v, automatisch=True))
    erledigt = {(f.art, f.datum) for f in vorhanden if f.erledigt}
    for f in vorhanden:
        if f.erledigt:
            continue
        schluessel = (f.art, f.datum)
        if schluessel not in soll:
            f.delete()
            continue
        bez, ab = soll.pop(schluessel)
        if (f.bezeichnung, f.erinnern_ab) != (bez[:200], ab):
            f.bezeichnung, f.erinnern_ab = bez[:200], ab
            f.save(update_fields=["bezeichnung", "erinnern_ab"])
    neu = [Vertragsfrist(vertrag=v, art=art, datum=datum, bezeichnung=bez[:200], erinnern_ab=ab)
           for (art, datum), (bez, ab) in soll.items() if (art, datum) not in erledigt]
    Vertragsfrist.objects.bulk_create(neu)


def frist_anlegen(v, *, datum, bezeichnung, art=FristArt.SONSTIG, erinnern_ab=None, bemerkung="", benutzer=None):
    if not v.bearbeitbar:
        raise VertragFehler("Für beendete oder stornierte Verträge können keine Fristen angelegt werden.")
    if not datum or not (bezeichnung or "").strip():
        raise VertragFehler("Bitte Datum und Bezeichnung der Frist angeben.")
    if art not in (FristArt.SONSTIG, FristArt.WIEDERVORLAGE):
        raise VertragFehler("Manuell können nur sonstige Fristen und Wiedervorlagen angelegt werden.")
    erinnern_ab = erinnern_ab or (datum - timedelta(days=v.erinnerung_tage or 0) if art == FristArt.SONSTIG
                                  else datum)
    if erinnern_ab > datum:
        raise VertragFehler("Das Erinnerungsdatum darf nicht nach der Frist liegen.")
    with transaction.atomic():
        f = Vertragsfrist.objects.create(vertrag=v, art=art, datum=datum, bezeichnung=bezeichnung.strip()[:200],
                                         erinnern_ab=erinnern_ab, automatisch=False, bemerkung=bemerkung[:300])
        protokollieren(Aktion.FRIST, f"Frist {datum:%d.%m.%Y} angelegt: {f.bezeichnung}", vertrag=v,
                       benutzer=benutzer)
    return f


def frist_erledigen(f, benutzer=None, bemerkung=""):
    with transaction.atomic():
        f = Vertragsfrist.objects.select_for_update(of=("self",)).select_related("vertrag").get(pk=f.pk)
        if f.erledigt:
            raise VertragFehler("Die Frist ist bereits erledigt.")
        f.erledigt, f.erledigt_am, f.erledigt_von = True, timezone.now(), _benutzer(benutzer)
        if bemerkung:
            f.bemerkung = bemerkung[:300]
        f.save(update_fields=["erledigt", "erledigt_am", "erledigt_von", "bemerkung"])
        protokollieren(Aktion.FRIST, f"Frist {f.datum:%d.%m.%Y} erledigt: {f.bezeichnung}"
                       + (f" ({bemerkung})" if bemerkung else ""), vertrag=f.vertrag, benutzer=benutzer)
    return f


def offene_fristen(heute=None, benutzer=None):
    """Offene Fristen laufender Verträge im Erinnerungszeitraum oder überfällig (mit ``benutzer``: nur sichtbare)."""
    heute = heute or timezone.localdate()
    qs = Vertragsfrist.objects.filter(erledigt=False, erinnern_ab__lte=heute,
                                      vertrag__status__in=Vertrag.LAUFENDE_STATI)
    if benutzer is not None:
        qs = qs.filter(sichtbar_q(benutzer, "vertrag__"))
    return qs.select_related("vertrag", "vertrag__partner").order_by("datum", "pk")


def kalender(von, bis, *, nur_offen=True, verantwortlich=None, typ="", benutzer=None):
    qs = (Vertragsfrist.objects.filter(datum__gte=von, datum__lte=bis)
          .exclude(vertrag__status__in=Vertrag.ENDSTATI)
          .select_related("vertrag", "vertrag__partner", "vertrag__verantwortlich").order_by("datum", "pk"))
    if nur_offen:
        qs = qs.filter(erledigt=False)
    if verantwortlich is not None:
        qs = qs.filter(vertrag__verantwortlich=verantwortlich)
    if typ:
        qs = qs.filter(vertrag__typ=typ)
    if benutzer is not None:
        qs = qs.filter(sichtbar_q(benutzer, "vertrag__"))
    return qs


@dataclass
class PruefErgebnis:
    geprueft: int = 0
    verlaengert: list = field(default_factory=list)
    beendet: list = field(default_factory=list)
    erinnert: list = field(default_factory=list)
    mails: int = 0

    @property
    def meldung(self):
        return (f"{self.geprueft} Verträge geprüft: {len(self.verlaengert)} automatisch verlängert, "
                f"{len(self.beendet)} beendet, {len(self.erinnert)} Fristen erinnert ({self.mails} E-Mails).")

    def als_dict(self):
        return asdict(self)


def fristen_pruefen(benutzer=None, fortschritt=None, heute=None):
    """Täglicher Lauf: automatische Verlängerung, Beendigung abgelaufener Verträge, Erinnerungen."""
    heute = heute or timezone.localdate()
    erg = PruefErgebnis()
    laufend = list(Vertrag.objects.filter(status__in=Vertrag.LAUFENDE_STATI).order_by("pk"))
    erg.geprueft = len(laufend)
    for i, v in enumerate(laufend, 1):
        try:
            if v.status == Status.AKTIV and v.ende and v.ende < heute:
                if v.automatische_verlaengerung and v.verlaengerung_monate:
                    while v.ende < heute:
                        v = verlaengern(v, benutzer=benutzer, automatisch=True)
                    erg.verlaengert.append(f"{v.nummer} bis {v.ende:%d.%m.%Y}")
                else:
                    beenden(v, datum=v.ende, benutzer=benutzer, grund="Laufzeit abgelaufen")
                    erg.beendet.append(v.nummer)
                    continue
            elif v.status == Status.GEKUENDIGT and v.kuendigung_zum and v.kuendigung_zum < heute:
                beenden(v, datum=v.kuendigung_zum, benutzer=benutzer, grund="Kündigung wirksam")
                erg.beendet.append(v.nummer)
                continue
            with transaction.atomic():
                fristen_berechnen(v, heute)
        except VertragFehler as exc:
            logger.warning("Fristenprüfung %s: %s", v.nummer, exc)
        if fortschritt and i % 50 == 0:
            fortschritt(int(80 * i / max(erg.geprueft, 1)), f"{i} von {erg.geprueft} Verträgen geprüft")
    with transaction.atomic():
        faellig = list(offene_fristen(heute).filter(erinnert_am__isnull=True)
                       .select_related("vertrag__verantwortlich", "vertrag__erstellt_von"))
        if faellig:
            Vertragsfrist.objects.filter(pk__in=[f.pk for f in faellig]).update(erinnert_am=timezone.now())
        je_empfaenger = {}
        for f in faellig:
            v = f.vertrag
            protokollieren(Aktion.ERINNERT, f"{f.datum:%d.%m.%Y} {f.bezeichnung}", vertrag=v, benutzer=benutzer)
            erg.erinnert.append(f"{v.nummer}: {f.datum:%d.%m.%Y} {f.bezeichnung}")
            empfaenger = v.verantwortlich or v.erstellt_von
            if empfaenger is not None and empfaenger.is_active and empfaenger.email:
                je_empfaenger.setdefault(empfaenger.pk, (empfaenger, []))[1].append(f)
        erg.mails = erinnerung_senden(je_empfaenger, heute)
        if faellig:
            veroeffentlichen("vertraege.frist_faellig", fristen=faellig)
        protokollieren(Aktion.PRUEFLAUF, erg.meldung, benutzer=benutzer)
    if fortschritt:
        fortschritt(100, erg.meldung)
    return erg


# ------------------------------------------------------------------ E-Mail-Erinnerung

def mail_aktiv():
    if not getattr(settings, "ERP_VERTRAEGE_MAIL", True) or "apps.postfach" not in settings.INSTALLED_APPS:
        return False
    from apps.postfach.models import Postfach

    return Postfach.objects.filter(aktiv=True, fuer_versand=True).exists()


def _link(pfad):
    return f"{(getattr(settings, 'ERP_BASIS_URL', '') or '').rstrip('/')}{pfad}"


def _mail_senden(adresse, betreff, text):
    try:
        from apps.postfach.dienste import neue_message_id
        from apps.postfach.models import Postfach
        from apps.postfach.provider import AusgehendeMail, provider_fuer

        postfach = Postfach.standard_versand()
        if postfach is None:
            return
        provider_fuer(postfach).senden(AusgehendeMail(an=[adresse], betreff=betreff, text=text,
                                                      message_id=neue_message_id(postfach.absender_adresse)))
    except Exception as exc:  # Versandfehler dürfen die Fristenprüfung nie abbrechen
        logger.warning("Vertragserinnerung an %s fehlgeschlagen: %s", adresse, exc)


def erinnerung_senden(je_empfaenger, heute):
    """Eine Sammel-E-Mail je Empfänger nach dem Commit → Anzahl eingeplanter E-Mails."""
    if not je_empfaenger or not mail_aktiv():
        return 0
    for empfaenger, fristen in je_empfaenger.values():
        zeilen = []
        for f in fristen:
            v = f.vertrag
            zeilen.append(f"- {f.datum:%d.%m.%Y}: {f.bezeichnung}\n  {v.nummer} {v.titel} ({v.partner_name})\n  "
                          f"{_link(reverse('vertraege:detail', args=[v.pk]))}")
        text = (f"Guten Tag {empfaenger.get_full_name() or empfaenger.username},\n\nfolgende Vertragsfristen stehen "
                f"an (Stand {heute:%d.%m.%Y}):\n\n" + "\n".join(zeilen)
                + f"\n\nFristenkalender: {_link(reverse('vertraege:kalender'))}\n\nPYRON ERP")
        betreff = f"Vertragsfristen: {len(fristen)} Termin(e) – nächster am {fristen[0].datum:%d.%m.%Y}"
        transaction.on_commit(lambda a=empfaenger.email, b=betreff, t=text: _mail_senden(a, b, t), robust=True)
    return len(je_empfaenger)


# ------------------------------------------------------------------ Dokumente (DMS)

def dokument_hochladen(v, daten, dateiname, *, titel="", benutzer=None):
    """Neues DMS-Dokument (Dokumentart „Vertrag“, Partner des Vertrags) anlegen und verknüpfen."""
    from apps.dms import services as dms
    from apps.dms.models import Dokumentart

    if v.status == Status.STORNIERT:
        raise VertragFehler("Stornierte Verträge erhalten keine Dokumente mehr.")
    with transaction.atomic():
        try:
            dok = dms.dokument_anlegen(daten, dateiname, art=Dokumentart.VERTRAG,
                                       titel=(titel or f"{v.nummer} {v.titel}")[:200], partner=v.partner,
                                       benutzer=benutzer, quelle_text=f"Vertrag {v.nummer}")
        except dms.DmsFehler as exc:
            raise VertragFehler(str(exc)) from None
        return dokument_verknuepfen(v, dok, benutzer=benutzer, bemerkung="hochgeladen")


def dokument_verknuepfen(v, dokument, benutzer=None, bemerkung=""):
    if v.status == Status.STORNIERT:
        raise VertragFehler("Stornierte Verträge erhalten keine Dokumente mehr.")
    with transaction.atomic():
        vd, neu = VertragDokument.objects.get_or_create(
            vertrag=v, dokument=dokument,
            defaults={"bemerkung": (bemerkung or "")[:200], "verknuepft_von": _benutzer(benutzer)})
        if not neu:
            raise VertragFehler(f"Dokument {dokument.nummer} ist bereits mit dem Vertrag verknüpft.")
        protokollieren(Aktion.DOKUMENT, f"{dokument.nummer} verknüpft: {dokument.titel}", vertrag=v, benutzer=benutzer)
    return vd


def dokument_entfernen(vd, benutzer=None):
    """Hebt nur die Verknüpfung auf – das DMS-Dokument selbst bleibt unverändert erhalten."""
    with transaction.atomic():
        v, dok = vd.vertrag, vd.dokument
        vd.delete()
        protokollieren(Aktion.DOKUMENT, f"Verknüpfung zu {dok.nummer} entfernt", vertrag=v, benutzer=benutzer)


# ------------------------------------------------------------------ Kennzahlen

def kennzahlen(heute=None, benutzer=None):
    """Kennzahlen der Übersicht (mit ``benutzer``: nur über die für ihn sichtbaren Verträge)."""
    heute = heute or timezone.localdate()
    vertraege = Vertrag.objects.all() if benutzer is None else sichtbare_vertraege(benutzer)
    k = vertraege.aggregate(
        entwurf=Count("pk", filter=Q(status=Status.ENTWURF)),
        aktiv=Count("pk", filter=Q(status=Status.AKTIV)),
        gekuendigt=Count("pk", filter=Q(status=Status.GEKUENDIGT)),
        endet_90=Count("pk", filter=Q(status__in=Vertrag.LAUFENDE_STATI, automatische_verlaengerung=False,
                                      ende__gte=heute, ende__lte=heute + timedelta(days=90))))
    offen = Vertragsfrist.objects.filter(erledigt=False, vertrag__status__in=Vertrag.LAUFENDE_STATI)
    if benutzer is not None:
        offen = offen.filter(sichtbar_q(benutzer, "vertrag__"))
    k.update(offen.aggregate(fristen_ueberfaellig=Count("pk", filter=Q(datum__lt=heute)),
                             fristen_bald=Count("pk", filter=Q(datum__gte=heute, erinnern_ab__lte=heute))))
    werte = {Vertragstyp.KUNDE: Decimal("0.00"), Vertragstyp.LIEFERANT: Decimal("0.00"),
             Vertragstyp.SONSTIG: Decimal("0.00")}
    for typ, wert, rhythmus in vertraege.filter(status__in=Vertrag.LAUFENDE_STATI, waehrung="EUR") \
            .exclude(zahlungsrhythmus=Vertrag.Rhythmus.EINMALIG).values_list("typ", "wert", "zahlungsrhythmus"):
        werte[typ] += wert * Vertrag.ZAHLUNGEN_JE_JAHR.get(rhythmus, 1)
    k["jahreswert_kunden"] = werte[Vertragstyp.KUNDE]
    k["jahreswert_lieferanten"] = werte[Vertragstyp.LIEFERANT] + werte[Vertragstyp.SONSTIG]
    return k
