"""Prüflauf, Sichtbarkeit und Bearbeitung der Befunde des Datenqualitäts-Cockpits (P6 D4).

Der Prüflauf führt alle aktiven Regeln aus (``regeln.py``) und gleicht ihre Treffer mit den gespeicherten Befunden ab:

* neuer Treffer → Befund „offen“ anlegen (Protokoll „Festgestellt“)
* bekannter Treffer → Titel, Ursache, Verweis und Stufe fortschreiben; war der Befund behoben, wird er wieder
  geöffnet (Protokoll „Wieder aufgetreten“). Akzeptierte Ausnahmen bleiben akzeptiert.
* nicht mehr gemeldeter Befund → automatisch „behoben“ (Protokoll „Behoben“)

Schlägt eine Regel fehl, bleiben ihre Befunde unverändert (keine falschen „behoben“-Meldungen); der Fehler steht im
Prüflauf. Manuell „behoben“ setzen ist bewusst nicht möglich – behoben ist ein Befund erst, wenn die Regel ihn nicht
mehr meldet („Erneut prüfen“ im Befund prüft die eine Regel sofort).
"""
import logging
import time
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.core.permissions import hat_recht

from .models import STATUS_AKTIV, Befund, Bereich, DQFehler, Lauf, Protokoll, Status
from .regeln import REGELN, regeln_fuer

logger = logging.getLogger(__name__)

MODUL = "datenqualitaet"
FORTSCHREIBEN = ("bereich", "quellmodul", "stufe", "titel", "ursache", "url", "objekt_text", "zuletzt_am")


def _k(wert, laenge):
    wert = str(wert or "")
    return wert if len(wert) <= laenge else wert[:laenge - 1] + "…"


@dataclass
class _Ergebnis:
    regeln: int = 0
    neu: int = 0
    wieder: int = 0
    behoben: int = 0
    fehler: list = field(default_factory=list)


# ====================================================================== Prüflauf

def pruefen(benutzer=None, codes=None, fortschritt=None):
    """Führt die Regeln aus (alle aktiven oder nur ``codes``) und gleicht die Befunde ab → ``Lauf``."""
    start = time.monotonic()
    erg = _Ergebnis()
    regeln = [r for r in regeln_fuer(codes) if r.aktiv]
    gemeldet = {}       # schluessel → (regel, treffer)
    geprueft = []       # Regeln ohne Fehler (nur deren Befunde dürfen automatisch behoben werden)
    for i, r in enumerate(regeln, 1):
        if fortschritt:
            fortschritt(int((i - 1) * 100 / len(regeln)), f"Prüfe {r.titel} …")
        try:
            treffer = list(r.funktion())
        except Exception as exc:  # Fehlerisolation je Regel
            logger.exception("Prüfregel %s fehlgeschlagen", r.code)
            erg.fehler.append(_k(f"{r.titel}: {exc}", 300))
            continue
        geprueft.append(r.code)
        for t in treffer:
            gemeldet[f"{r.code}:{t.schluessel}"[:160]] = (r, t)
    erg.regeln = len(geprueft)
    jetzt = timezone.now()

    with transaction.atomic():
        bestand = {b.schluessel: b for b in Befund.objects.select_for_update().filter(regel__in=geprueft)}
        neue, geaendert, protokoll = [], [], []
        for schluessel, (r, t) in gemeldet.items():
            werte = {"bereich": r.bereich, "quellmodul": r.quellmodul, "stufe": t.stufe or r.stufe,
                     "titel": _k(t.titel or r.titel, 200), "ursache": _k(t.ursache, 500), "url": _k(t.url, 300),
                     "objekt_text": _k(t.objekt_text, 200), "zuletzt_am": jetzt}
            b = bestand.get(schluessel)
            if b is None:
                neue.append(Befund(regel=r.code, schluessel=schluessel, erstmals_am=jetzt, **werte))
                continue
            for feld, wert in werte.items():
                setattr(b, feld, wert)
            if b.status == Status.BEHOBEN:
                b.status, b.behoben_am = Status.OFFEN, None
                erg.wieder += 1
                protokoll.append(Protokoll(befund=b, aktion=Protokoll.Aktion.WIEDER, zeitpunkt=jetzt,
                                           vorher=Status.BEHOBEN.label, nachher=Status.OFFEN.label,
                                           text=_k(t.ursache, 500)))
            geaendert.append(b)
        for schluessel, b in bestand.items():
            if schluessel not in gemeldet and b.status != Status.BEHOBEN:
                protokoll.append(Protokoll(befund=b, aktion=Protokoll.Aktion.BEHOBEN, zeitpunkt=jetzt,
                                           vorher=b.get_status_display(), nachher=Status.BEHOBEN.label))
                b.status, b.behoben_am = Status.BEHOBEN, jetzt
                geaendert.append(b)
                erg.behoben += 1
        if codes is None:
            # Befunde entfallener Regeln (z. B. nach einem Update) schließen
            for b in Befund.objects.select_for_update().exclude(regel__in=list(REGELN)).exclude(status=Status.BEHOBEN):
                protokoll.append(Protokoll(befund=b, aktion=Protokoll.Aktion.BEHOBEN, zeitpunkt=jetzt,
                                           vorher=b.get_status_display(), nachher=Status.BEHOBEN.label,
                                           text="Prüfregel entfällt."))
                b.status, b.behoben_am = Status.BEHOBEN, jetzt
                geaendert.append(b)
                erg.behoben += 1
        if neue:
            Befund.objects.bulk_create(neue, batch_size=500)
            erg.neu = len(neue)
            protokoll += [Protokoll(befund=b, aktion=Protokoll.Aktion.NEU, zeitpunkt=jetzt, nachher=Status.OFFEN.label,
                                    text=b.ursache) for b in neue]
        if geaendert:
            Befund.objects.bulk_update(geaendert, FORTSCHREIBEN + ("status", "behoben_am"), batch_size=500)
        if protokoll:
            Protokoll.objects.bulk_create(protokoll, batch_size=500)
        offen = Befund.objects.filter(status__in=STATUS_AKTIV).count()
        lauf = Lauf.objects.create(zeitpunkt=jetzt, benutzer=benutzer, regeln=erg.regeln, neu=erg.neu,
                                   wieder=erg.wieder, behoben=erg.behoben, offen=offen, fehler=erg.fehler,
                                   dauer_ms=int((time.monotonic() - start) * 1000))
    if fortschritt:
        fortschritt(100, "Prüfung abgeschlossen")
    veroeffentlichen("datenqualitaet.pruefung_abgeschlossen", lauf=lauf, neu=lauf.neu, offen=lauf.offen)
    return lauf


def lauf_meldung(lauf):
    text = (f"Prüfung abgeschlossen: {lauf.regeln} Regel(n), {lauf.neu} neu, {lauf.wieder} wieder aufgetreten, "
            f"{lauf.behoben} behoben, {lauf.offen} offen.")
    if lauf.fehler:
        text += f" {len(lauf.fehler)} Regel(n) fehlgeschlagen: " + "; ".join(lauf.fehler)
    return text


# ====================================================================== Sichtbarkeit

def darf_integritaet(user):
    """Integritätsbefunde (Trigger, Hash-Ketten) nur für die Verwaltung bzw. mit Recht „freigeben“."""
    return hat_recht(user, MODUL, "freigeben") or hat_recht(user, "verwaltung", "lesen")


def sichtbare_module(user):
    """Quellmodule, deren Befunde ``user`` sehen darf (Leserecht im Quellmodul)."""
    module = {r.quellmodul for r in REGELN.values()} | set(Befund.objects.values_list("quellmodul", flat=True)
                                                           .distinct())
    return {m for m in module if hat_recht(user, m, "lesen")}


def befunde_fuer(user):
    qs = Befund.objects.filter(quellmodul__in=sichtbare_module(user))
    if not darf_integritaet(user):
        qs = qs.exclude(bereich=Bereich.INTEGRITAET)
    return qs


def befund_sichtbar(user, b):
    return hat_recht(user, MODUL, "lesen") and hat_recht(user, b.quellmodul, "lesen") and (
        b.bereich != Bereich.INTEGRITAET or darf_integritaet(user))


def darf_bearbeiten(user, b):
    return befund_sichtbar(user, b) and hat_recht(user, MODUL, "aendern")


def moegliche_zustaendige(b):
    """Aktive Benutzer, die den Befund sehen und bearbeiten dürfen (Auswahl „zuständig“)."""
    from django.contrib.auth import get_user_model

    benutzer = get_user_model().objects.filter(is_active=True).order_by("last_name", "first_name", "username")
    return [u for u in benutzer if darf_bearbeiten(u, b)]


def regel_sichtbar(user, r):
    return hat_recht(user, r.quellmodul, "lesen") and (r.bereich != Bereich.INTEGRITAET or darf_integritaet(user))


def kennzahlen(qs):
    return qs.aggregate(
        offen=Count("pk", filter=Q(status__in=STATUS_AKTIV)),
        kritisch=Count("pk", filter=Q(status__in=STATUS_AKTIV, stufe="danger")),
        in_bearbeitung=Count("pk", filter=Q(status=Status.IN_BEARBEITUNG)),
        ohne_zustaendig=Count("pk", filter=Q(status__in=STATUS_AKTIV, zustaendig__isnull=True)),
        akzeptiert=Count("pk", filter=Q(status=Status.AKZEPTIERT)))


# ====================================================================== Bearbeitung

def _sperren(befund):
    return Befund.objects.select_for_update().get(pk=befund.pk)


def _name(user):
    if user is None:
        return "–"
    return (user.get_full_name() or user.username)[:150]


@transaction.atomic
def status_setzen(befund, status, benutzer, text=""):
    """Setzt den Bearbeitungsstatus (offen, in Bearbeitung, akzeptiert). „Akzeptiert“ verlangt eine Begründung."""
    b = _sperren(befund)
    if status not in (Status.OFFEN, Status.IN_BEARBEITUNG, Status.AKZEPTIERT):
        raise DQFehler("Behoben ist ein Befund erst, wenn die Prüfregel ihn nicht mehr meldet – „Erneut prüfen“ "
                       "verwenden.")
    if b.status == Status.BEHOBEN:
        raise DQFehler("Der Befund ist bereits behoben.")
    text = (text or "").strip()
    if status == Status.AKZEPTIERT and not text:
        raise DQFehler("Bitte begründen, warum der Befund als bewusste Ausnahme akzeptiert wird.")
    if b.status == status and not text:
        return b
    vorher = b.get_status_display()
    b.status, b.geaendert_am = status, timezone.now()
    b.save(update_fields=["status", "geaendert_am"])
    Protokoll.objects.create(befund=b, aktion=Protokoll.Aktion.STATUS, benutzer=benutzer, vorher=vorher,
                             nachher=b.get_status_display(), text=_k(text, 500))
    return b


@transaction.atomic
def zuweisen(befund, zustaendig, benutzer):
    b = _sperren(befund)
    if zustaendig is not None and not darf_bearbeiten(zustaendig, b):
        raise DQFehler(f"{_name(zustaendig)} darf diesen Befund nicht bearbeiten (Recht „Datenqualität ändern“ "
                       "und Leserecht im Quellmodul erforderlich).")
    if b.zustaendig_id == (zustaendig.pk if zustaendig else None):
        return b
    vorher = _name(b.zustaendig)
    b.zustaendig, b.geaendert_am = zustaendig, timezone.now()
    b.save(update_fields=["zustaendig", "geaendert_am"])
    Protokoll.objects.create(befund=b, aktion=Protokoll.Aktion.ZUWEISUNG, benutzer=benutzer, vorher=vorher,
                             nachher=_name(zustaendig))
    return b


def uebernehmen(befund, benutzer):
    """Befund sich selbst zuweisen und in Bearbeitung nehmen."""
    b = zuweisen(befund, benutzer, benutzer)
    if b.status == Status.OFFEN:
        b = status_setzen(b, Status.IN_BEARBEITUNG, benutzer)
    return b


@transaction.atomic
def notiz_setzen(befund, notiz, benutzer):
    b = _sperren(befund)
    notiz = (notiz or "").strip()
    if notiz == b.notiz:
        return b
    b.notiz, b.geaendert_am = notiz, timezone.now()
    b.save(update_fields=["notiz", "geaendert_am"])
    Protokoll.objects.create(befund=b, aktion=Protokoll.Aktion.NOTIZ, benutzer=benutzer, text=_k(notiz, 500))
    return b
