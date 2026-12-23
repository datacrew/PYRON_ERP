"""Fachlogik der Szenarioplanung (P6 D5): Szenarien anlegen/kopieren, Annahmen pflegen, rechnen, abschließen.

Alle Änderungen betreffen nur die eigenen Tabellen (Szenario, Annahme, Lauf, Protokoll). Fertigung, Einkauf, Lager,
Stammdaten und Finanzbuchhaltung werden ausschließlich gelesen (``simulation.py``).

Statusmodell: Entwurf → abgeschlossen (mit Entscheidung und Entscheidungsgrundlage = aktueller Lauf, danach per
Trigger unveränderlich) oder Entwurf → verworfen → (wieder geöffnet) Entwurf. Ein abgeschlossenes Szenario lässt sich
als Kopie weiterentwickeln.
"""
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.core.nummernkreise import naechste_nummer

from . import simulation
from .models import NUMMERNKREIS, Annahme, Lauf, Protokoll, Szenario, SzenarioFehler

MODUL = "szenarioplanung"
S = Szenario.Status
A = Annahme.Art
P = Protokoll.Aktion


def max_annahmen():
    return int(getattr(settings, "ERP_SZENARIO_MAX_ANNAHMEN", 50))


def _wer(benutzer):
    return benutzer if getattr(benutzer, "is_authenticated", False) else None


def _k(text, laenge=500):
    text = str(text or "")
    return text if len(text) <= laenge else text[:laenge - 1] + "…"


def _protokoll(szenario, aktion, benutzer, text=""):
    Protokoll.objects.create(szenario=szenario, aktion=aktion, benutzer=_wer(benutzer), text=_k(text))


def _sperren(szenario):
    return Szenario.objects.select_for_update().get(pk=szenario.pk)


def _entwurf(sz):
    if sz.status != S.ENTWURF:
        raise SzenarioFehler(f"Szenario {sz.nummer} ist {sz.get_status_display().lower()} – Änderungen sind nur "
                             "im Entwurf möglich.")


def _zeitraum(von, bis):
    if not von or not bis:
        raise SzenarioFehler("Bitte den Betrachtungszeitraum angeben.")
    simulation.annahmen_pruefen(von, bis)


# ---------------------------------------------------------------------------------------------- Szenario

@transaction.atomic
def anlegen(bezeichnung, von, bis, beschreibung="", benutzer=None):
    bezeichnung = (bezeichnung or "").strip()
    if not bezeichnung:
        raise SzenarioFehler("Bitte eine Bezeichnung angeben.")
    _zeitraum(von, bis)
    sz = Szenario.objects.create(nummer=naechste_nummer(NUMMERNKREIS), bezeichnung=bezeichnung[:150],
                                 beschreibung=beschreibung or "", von=von, bis=bis, erstellt_von=_wer(benutzer))
    _protokoll(sz, P.ANGELEGT, benutzer, f"Betrachtung {von:%d.%m.%Y} – {bis:%d.%m.%Y}")
    return sz


@transaction.atomic
def aendern(szenario, benutzer=None, *, bezeichnung, von, bis, beschreibung=""):
    sz = _sperren(szenario)
    _entwurf(sz)
    bezeichnung = (bezeichnung or "").strip()
    if not bezeichnung:
        raise SzenarioFehler("Bitte eine Bezeichnung angeben.")
    _zeitraum(von, bis)
    aenderungen = []
    if (sz.von, sz.bis) != (von, bis):
        aenderungen.append(f"Betrachtung {von:%d.%m.%Y} – {bis:%d.%m.%Y}")
    if sz.bezeichnung != bezeichnung:
        aenderungen.append(f"Bezeichnung „{bezeichnung}“")
    if sz.beschreibung != (beschreibung or ""):
        aenderungen.append("Beschreibung")
    if not aenderungen:
        return sz
    sz.bezeichnung, sz.von, sz.bis, sz.beschreibung = bezeichnung[:150], von, bis, beschreibung or ""
    sz.geaendert_am = timezone.now()
    if "Betrachtung" in aenderungen[0]:
        sz.annahmen_stand = sz.geaendert_am   # Auslastungszeitraum geändert → Lauf neu rechnen
    sz.save()
    _protokoll(sz, P.GEAENDERT, benutzer, ", ".join(aenderungen))
    return sz


@transaction.atomic
def kopieren(szenario, benutzer=None, bezeichnung=None):
    """Neues Szenario (Entwurf) mit denselben Annahmen – auch aus abgeschlossenen oder verworfenen Szenarien."""
    quelle = Szenario.objects.get(pk=szenario.pk)
    neu = Szenario.objects.create(
        nummer=naechste_nummer(NUMMERNKREIS), bezeichnung=(bezeichnung or f"Kopie von {quelle.bezeichnung}")[:150],
        beschreibung=quelle.beschreibung, von=quelle.von, bis=quelle.bis, kopiert_von=quelle,
        erstellt_von=_wer(benutzer))
    felder = ("art", "artikel_id", "bestellung_id", "verzug_tage", "arbeitsplatz_id", "von", "bis",
              "stunden_je_tag", "bemerkung")
    Annahme.objects.bulk_create([Annahme(szenario=neu, **{f: getattr(a, f) for f in felder})
                                 for a in quelle.annahmen.all()])
    _protokoll(neu, P.KOPIERT, benutzer, f"Kopie von {quelle.nummer} ({quelle.annahmen.count()} Annahmen)")
    return neu


# ---------------------------------------------------------------------------------------------- Annahmen

def annahme_pruefen(a):
    """Prüft und bereinigt eine Annahme je Art (nicht benötigte Felder werden geleert)."""
    if a.art not in A.values:
        raise SzenarioFehler("Unbekannte Art der Annahme.")
    if a.art == A.MATERIAL:
        if not a.artikel_id:
            raise SzenarioFehler("Materialverspätung: bitte das Material angeben.")
        if not a.verzug_tage or a.verzug_tage < 1 or a.verzug_tage > 365:
            raise SzenarioFehler("Materialverspätung: der Verzug muss zwischen 1 und 365 Tagen liegen.")
        if a.bestellung_id and not a.bestellung.positionen.filter(artikel_id=a.artikel_id).exists():
            raise SzenarioFehler("Materialverspätung: die gewählte Bestellung enthält dieses Material nicht.")
        a.arbeitsplatz, a.von, a.bis, a.stunden_je_tag = None, None, None, None
        return a
    if not a.von or not a.bis:
        raise SzenarioFehler(f"{a.get_art_display()}: bitte den Zeitraum angeben.")
    if a.bis < a.von:
        raise SzenarioFehler(f"{a.get_art_display()}: das Ende liegt vor dem Beginn.")
    if (a.bis - a.von).days + 1 > simulation.max_tage():
        raise SzenarioFehler(f"{a.get_art_display()}: der Zeitraum ist auf {simulation.max_tage()} Tage begrenzt.")
    std = a.stunden_je_tag
    if std is not None and not (Decimal(0) < std <= Decimal(24)):
        raise SzenarioFehler(f"{a.get_art_display()}: Stunden je Tag müssen größer 0 und höchstens 24 sein.")
    if a.art == A.ZUSATZSCHICHT and std is None:
        raise SzenarioFehler("Zusatzschicht: bitte die zusätzlichen Stunden je Tag angeben.")
    if a.art == A.AUSFALL and not a.arbeitsplatz_id:
        raise SzenarioFehler("Maschinenausfall: bitte den Arbeitsplatz angeben.")
    a.artikel, a.bestellung, a.verzug_tage = None, None, None
    return a


@transaction.atomic
def annahme_speichern(annahme, benutzer=None):
    """Legt eine Annahme an oder ändert sie (``annahme.szenario`` muss gesetzt sein)."""
    sz = _sperren(annahme.szenario)
    _entwurf(sz)
    neu = annahme.pk is None
    if neu and sz.annahmen.count() >= max_annahmen():
        raise SzenarioFehler(f"Je Szenario sind höchstens {max_annahmen()} Annahmen möglich "
                             "(Einstellung ERP_SZENARIO_MAX_ANNAHMEN).")
    annahme_pruefen(annahme)
    annahme.szenario = sz
    annahme.save()
    sz.annahmen_stand = sz.geaendert_am = timezone.now()
    sz.save(update_fields=["annahmen_stand", "geaendert_am"])
    _protokoll(sz, P.ANNAHME_NEU if neu else P.ANNAHME_GEAENDERT, benutzer, annahme.text())
    return annahme


@transaction.atomic
def annahme_entfernen(annahme, benutzer=None):
    sz = _sperren(annahme.szenario)
    _entwurf(sz)
    text = annahme.text()
    annahme.delete()
    sz.annahmen_stand = sz.geaendert_am = timezone.now()
    sz.save(update_fields=["annahmen_stand", "geaendert_am"])
    _protokoll(sz, P.ANNAHME_ENTFERNT, benutzer, text)


# ---------------------------------------------------------------------------------------------- Rechnen

def lauf_aktuell(szenario, lauf):
    """Ein Lauf ist aktuell, wenn er nach der letzten Änderung von Annahmen/Zeitraum gerechnet wurde."""
    return bool(lauf and lauf.zeitpunkt >= szenario.annahmen_stand)


def rechnen(szenario, benutzer=None):
    """Simuliert das Szenario und hält das Ergebnis als unveränderlichen Lauf fest."""
    sz = Szenario.objects.get(pk=szenario.pk)
    _entwurf(sz)
    annahmen = [a.abbild() for a in sz.annahmen.select_related("artikel", "bestellung", "arbeitsplatz")]
    r = simulation.simulieren(sz.von, sz.bis, annahmen)
    with transaction.atomic():
        sz = _sperren(sz)
        _entwurf(sz)
        lauf = Lauf.objects.create(
            szenario=sz, benutzer=_wer(benutzer), annahmen=annahmen, ergebnis=r["ergebnis"], hinweise=r["hinweise"],
            auftraege=r["auftraege"], verschoben=r["verschoben"], frueher=r["frueher"],
            neu_gefaehrdet=r["neu_gefaehrdet"], entlastet=r["entlastet"],
            max_verschiebung_tage=r["max_verschiebung_tage"], dauer_ms=r["dauer_ms"])
        _protokoll(sz, P.GERECHNET, benutzer, lauf_meldung(lauf))
    veroeffentlichen("szenarioplanung.gerechnet", szenario=sz, lauf=lauf, benutzer=benutzer)
    return lauf


def lauf_meldung(lauf):
    return (f"{lauf.auftraege} Aufträge simuliert: {lauf.verschoben} später, {lauf.frueher} früher fertig, "
            f"{lauf.neu_gefaehrdet} Endtermine neu gefährdet, {lauf.entlastet} nicht mehr gefährdet.")


# ---------------------------------------------------------------------------------------------- Status

@transaction.atomic
def abschliessen(szenario, benutzer=None, entscheidung=""):
    """Schließt das Szenario mit Entscheidung ab; Entscheidungsgrundlage ist der aktuelle (letzte) Lauf."""
    sz = _sperren(szenario)
    _entwurf(sz)
    entscheidung = (entscheidung or "").strip()
    if not entscheidung:
        raise SzenarioFehler("Bitte die Entscheidung bzw. das Ergebnis festhalten.")
    lauf = sz.laeufe.first()
    if not lauf_aktuell(sz, lauf):
        raise SzenarioFehler("Bitte das Szenario zuerst mit den aktuellen Annahmen rechnen.")
    sz.status, sz.entscheidung, sz.entscheidungslauf = S.ABGESCHLOSSEN, entscheidung, lauf
    sz.abgeschlossen_von, sz.abgeschlossen_am = _wer(benutzer), timezone.now()
    sz.geaendert_am = sz.abgeschlossen_am
    sz.save()
    _protokoll(sz, P.ABGESCHLOSSEN, benutzer, entscheidung)
    return sz


@transaction.atomic
def verwerfen(szenario, benutzer=None, grund=""):
    sz = _sperren(szenario)
    _entwurf(sz)
    sz.status, sz.abgeschlossen_von, sz.abgeschlossen_am = S.VERWORFEN, _wer(benutzer), timezone.now()
    sz.entscheidung = (grund or "").strip()
    sz.geaendert_am = sz.abgeschlossen_am
    sz.save()
    _protokoll(sz, P.VERWORFEN, benutzer, grund)
    return sz


@transaction.atomic
def wieder_oeffnen(szenario, benutzer=None):
    sz = _sperren(szenario)
    if sz.status != S.VERWORFEN:
        raise SzenarioFehler("Nur verworfene Szenarien lassen sich wieder öffnen – abgeschlossene bitte kopieren.")
    sz.status, sz.abgeschlossen_von, sz.abgeschlossen_am = S.ENTWURF, None, None
    sz.geaendert_am = timezone.now()
    sz.save()
    _protokoll(sz, P.WIEDER_GEOEFFNET, benutzer)
    return sz
