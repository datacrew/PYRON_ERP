"""Geschäftslogik der Benachrichtigungszentrale (P6 D3): Abgleich, persönlicher Status, Zähler, E-Mail.

Abgleich
========
``abgleichen(benutzer)`` wertet alle Quellen aus ``quellen.py`` aus, die der Benutzer sehen darf und nicht
abbestellt hat, und schreibt seine Benachrichtigungen fort:

* neu gemeldeter Vorgang → neue Benachrichtigung (ungelesen);
* weiterhin gemeldet → Titel, Text, Stufe, Fälligkeit und Zuständigkeit werden aktualisiert; ein automatisch
  erledigter Vorgang, der wieder auftaucht, wird erneut geöffnet; ein ausgeblendeter Vorgang wird wieder
  eingeblendet, wenn seine Stufe dringender wird;
* nicht mehr gemeldet → automatisch erledigt (Vorgang abgeschlossen bzw. Quelle nicht mehr zugänglich/abbestellt).

Eine Quelle, die einen Fehler wirft, wird protokolliert und übersprungen; ihre offenen Benachrichtigungen bleiben
unverändert (kein falsches „erledigt"). Je Quelle werden höchstens ``MAX_JE_QUELLE`` Hinweise übernommen (die
dringendsten); ist die Liste abgeschnitten, werden für diese Quelle keine Vorgänge automatisch erledigt.

``alle_abgleichen()`` gleicht alle aktiven Benutzer mit Recht „Benachrichtigungen – lesen" ab (Zeitplan, 15 Min.).
"""
import logging
from dataclasses import dataclass, field

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.cache import PRAEFIX_KENNZAHLEN
from apps.core.events import veroeffentlichen
from apps.core.permissions import hat_recht

from .models import STUFE_RANG, Benachrichtigung, Einstellung, Protokoll
from .quellen import QUELLEN, Lauf

logger = logging.getLogger("erp.benachrichtigungen")

MODUL = "benachrichtigungen"
MAX_JE_QUELLE = 100
ZAEHLER_SEKUNDEN = 120
FELDER = ("kategorie", "stufe", "titel", "text", "url", "zustaendig_text", "mir_zugewiesen", "faellig_am")


@dataclass
class Ergebnis:
    neu: int = 0
    aktualisiert: int = 0
    erledigt: int = 0
    benutzer: int = 0
    fehler: list = field(default_factory=list)
    neue_dringende: list = field(default_factory=list)

    def addieren(self, anderes):
        self.neu += anderes.neu
        self.aktualisiert += anderes.aktualisiert
        self.erledigt += anderes.erledigt
        self.benutzer += anderes.benutzer
        self.fehler += [f for f in anderes.fehler if f not in self.fehler]

    @property
    def meldung(self):
        teile = [f"{self.neu} neu", f"{self.aktualisiert} aktualisiert", f"{self.erledigt} erledigt"]
        text = "Benachrichtigungen abgeglichen: " + ", ".join(teile)
        if self.benutzer > 1:
            text += f" ({self.benutzer} Benutzer)"
        if self.fehler:
            text += f". Fehler in Quelle(n): {', '.join(self.fehler)}"
        return text + "."

    def als_dict(self):
        return {"neu": self.neu, "aktualisiert": self.aktualisiert, "erledigt": self.erledigt,
                "benutzer": self.benutzer, "fehler": self.fehler}


# ------------------------------------------------------------------ Einstellungen / Zähler

def einstellung(benutzer):
    obj, _ = Einstellung.objects.get_or_create(benutzer=benutzer)
    return obj


def _zaehler_schluessel(benutzer_id):
    return f"{PRAEFIX_KENNZAHLEN}bn:{benutzer_id}"


def zaehler_verwerfen(benutzer_id):
    cache.delete(_zaehler_schluessel(benutzer_id))


def offene(benutzer):
    return Benachrichtigung.objects.filter(empfaenger=benutzer, erledigt_am__isnull=True)


def anzahl_ungelesen(benutzer):
    """Zahl der offenen, ungelesenen Benachrichtigungen (Glocke) – kurz gecacht, bei Änderungen verworfen."""
    schluessel = _zaehler_schluessel(benutzer.pk)
    wert = cache.get(schluessel)
    if wert is None:
        wert = offene(benutzer).filter(gelesen_am__isnull=True).count()
        cache.set(schluessel, wert, ZAEHLER_SEKUNDEN)
    return wert


def darf_lesen(benutzer):
    return bool(benutzer and benutzer.is_active and hat_recht(benutzer, MODUL, "lesen"))


def quellen_fuer(benutzer):
    """Quellen, die der Benutzer grundsätzlich sehen darf (für Einstellungen und Filter)."""
    return [q for q in QUELLEN.values() if q.erlaubt(benutzer)]


# ------------------------------------------------------------------ Abgleich

def _sortierung(h):
    return STUFE_RANG.get(h.stufe, 9), h.faellig_am or timezone.localdate().replace(year=9999)


def _gemeldet(benutzer, einst, lauf, erg):
    """→ (gemeldet {schluessel: (quelle, hinweis)}, gesperrte Quellen, unsichere Quellen)."""
    gemeldet, gesperrt, unsicher = {}, set(), set()
    aus = set(einst.quellen_aus or [])
    for q in QUELLEN.values():
        if q.code in aus or not q.erlaubt(benutzer):
            gesperrt.add(q.code)
            continue
        try:
            hinweise = q.ermitteln(lauf, benutzer)
        except Exception:  # Fehlerisolation: eine defekte Quelle bricht den Abgleich nie
            logger.exception("Benachrichtigungsquelle %s fehlgeschlagen", q.code)
            unsicher.add(q.code)
            if q.titel not in erg.fehler:
                erg.fehler.append(q.titel)
            continue
        if einst.nur_zugewiesen:
            hinweise = [h for h in hinweise if h.persoenlich or h.zustaendig_id == benutzer.pk]
        if len(hinweise) > MAX_JE_QUELLE:
            hinweise = sorted(hinweise, key=_sortierung)[:MAX_JE_QUELLE]
            unsicher.add(q.code)
        for h in hinweise:
            gemeldet.setdefault(h.schluessel, (q, h))
    return gemeldet, gesperrt, unsicher


def _werte(q, h, benutzer):
    return {"kategorie": q.kategorie, "stufe": h.stufe, "titel": h.titel[:200], "text": (h.text or "")[:500],
            "url": (h.url or "")[:300], "zustaendig_text": (h.zustaendig_text or "")[:150],
            "mir_zugewiesen": bool(h.persoenlich or h.zustaendig_id == benutzer.pk), "faellig_am": h.faellig_am}


@transaction.atomic
def abgleichen(benutzer, ausgeloest_von=None, lauf=None, protokollieren=True):
    """Gleicht die Benachrichtigungen eines Benutzers mit den Quellen ab. Liefert ein ``Ergebnis``."""
    erg = Ergebnis(benutzer=1)
    jetzt = timezone.now()
    if not darf_lesen(benutzer):
        return erg
    lauf = lauf or Lauf()
    einst = einstellung(benutzer)
    gemeldet, gesperrt, unsicher = _gemeldet(benutzer, einst, lauf, erg)
    bestehend = {b.schluessel: b for b in Benachrichtigung.objects.filter(empfaenger=benutzer).filter(
        Q(erledigt_am__isnull=True) | Q(schluessel__in=list(gemeldet)))}
    neu, geaendert = [], []
    for schluessel, (q, h) in gemeldet.items():
        werte = _werte(q, h, benutzer)
        b = bestehend.get(schluessel)
        if b is None:
            neu.append(Benachrichtigung(empfaenger=benutzer, quelle=q.code, schluessel=schluessel, erstmals_am=jetzt,
                                        aktualisiert_am=jetzt, **werte))
            continue
        aenderung = any(getattr(b, f) != v for f, v in werte.items())
        dringender = STUFE_RANG.get(werte["stufe"], 9) < STUFE_RANG.get(b.stufe, 9)
        if b.erledigt_am and (b.erledigung != Benachrichtigung.Erledigung.MANUELL or dringender):
            b.erledigt_am, b.erledigung, b.gelesen_am = None, "", None
            aenderung = True
        elif dringender:
            b.gelesen_am = None
        for f, v in werte.items():
            setattr(b, f, v)
        b.quelle = q.code
        b.aktualisiert_am = jetzt
        geaendert.append(b)
        erg.aktualisiert += aenderung
    for schluessel, b in bestehend.items():
        if schluessel in gemeldet or b.erledigt_am or b.quelle in unsicher:
            continue
        b.erledigt_am = jetzt
        b.erledigung = (Benachrichtigung.Erledigung.KEIN_RECHT if b.quelle in gesperrt
                        else Benachrichtigung.Erledigung.AUTOMATISCH)
        geaendert.append(b)
        erg.erledigt += 1
    Benachrichtigung.objects.bulk_create(neu, batch_size=200)
    if geaendert:
        Benachrichtigung.objects.bulk_update(geaendert, [*FELDER, "quelle", "aktualisiert_am", "gelesen_am",
                                                         "erledigt_am", "erledigung"], batch_size=200)
    erg.neu = len(neu)
    erg.neue_dringende = [b for b in neu if b.stufe == "danger" and b.mir_zugewiesen]
    Einstellung.objects.filter(pk=einst.pk).update(abgeglichen_am=jetzt)
    zaehler_verwerfen(benutzer.pk)
    if protokollieren and (erg.neu or erg.erledigt or erg.fehler):
        Protokoll.objects.create(aktion=Protokoll.Aktion.ABGLEICH, benutzer=ausgeloest_von, empfaenger=benutzer,
                                 neu=erg.neu, aktualisiert=erg.aktualisiert, erledigt=erg.erledigt,
                                 text=erg.meldung[:500])
    if erg.neu:
        veroeffentlichen("benachrichtigungen.neu", empfaenger=benutzer, anzahl=erg.neu)
    if erg.neue_dringende and einst.mail:
        _mail_nach_commit(benutzer, erg.neue_dringende)
    return erg


def empfaenger():
    """Aktive Benutzer mit Recht „Benachrichtigungen – lesen"."""
    return [u for u in get_user_model().objects.filter(is_active=True).order_by("pk") if darf_lesen(u)]


def alle_abgleichen(ausgeloest_von=None, fortschritt=None, benutzer_liste=None):
    """Gleicht alle (bzw. die angegebenen) Benutzer ab – gemeinsamer Lauf, ein Protokolleintrag."""
    lauf = Lauf()
    gesamt = Ergebnis()
    liste = benutzer_liste if benutzer_liste is not None else empfaenger()
    for i, u in enumerate(liste, start=1):
        gesamt.addieren(abgleichen(u, ausgeloest_von=ausgeloest_von, lauf=lauf, protokollieren=False))
        if fortschritt:
            fortschritt(int(i * 100 / len(liste)), f"{i} von {len(liste)} Benutzern abgeglichen")
    Protokoll.objects.create(aktion=Protokoll.Aktion.ABGLEICH, benutzer=ausgeloest_von, neu=gesamt.neu,
                             aktualisiert=gesamt.aktualisiert, erledigt=gesamt.erledigt, text=gesamt.meldung[:500])
    return gesamt


def bei_bedarf_abgleichen(benutzer):
    """Beim Öffnen der Zentrale: neu abgleichen, wenn der letzte Abgleich älter als die Einstellung ist."""
    minuten = getattr(settings, "ERP_BENACHRICHTIGUNG_AKTUALISIEREN_MINUTEN", 5)
    einst = einstellung(benutzer)
    if minuten <= 0:
        return None
    if einst.abgeglichen_am and (timezone.now() - einst.abgeglichen_am).total_seconds() < minuten * 60:
        return None
    return abgleichen(benutzer, ausgeloest_von=benutzer)


# ------------------------------------------------------------------ Persönlicher Status

def gelesen(benutzer, ids=None):
    """Markiert eigene offene Benachrichtigungen als gelesen (``ids=None`` = alle). Keine Protokollierung je Person
    (keine Lesezeit-Auswertung, siehe Doku)."""
    qs = offene(benutzer).filter(gelesen_am__isnull=True)
    if ids is not None:
        qs = qs.filter(pk__in=ids)
    n = qs.update(gelesen_am=timezone.now())
    zaehler_verwerfen(benutzer.pk)
    return n


@transaction.atomic
def ausblenden(benutzer, b):
    if b.empfaenger_id != benutzer.pk or b.erledigt_am:
        return False
    jetzt = timezone.now()
    Benachrichtigung.objects.filter(pk=b.pk).update(erledigt_am=jetzt, erledigung=Benachrichtigung.Erledigung.MANUELL,
                                                    gelesen_am=b.gelesen_am or jetzt)
    Protokoll.objects.create(aktion=Protokoll.Aktion.AUSGEBLENDET, benutzer=benutzer, empfaenger=benutzer,
                             erledigt=1, text=f"{b.titel}"[:500])
    zaehler_verwerfen(benutzer.pk)
    return True


@transaction.atomic
def wieder_einblenden(benutzer, b):
    if b.empfaenger_id != benutzer.pk or b.erledigung != Benachrichtigung.Erledigung.MANUELL:
        return False
    Benachrichtigung.objects.filter(pk=b.pk).update(erledigt_am=None, erledigung="")
    Protokoll.objects.create(aktion=Protokoll.Aktion.WIEDER, benutzer=benutzer, empfaenger=benutzer,
                             text=f"{b.titel}"[:500])
    zaehler_verwerfen(benutzer.pk)
    return True


@transaction.atomic
def einstellung_speichern(benutzer, quellen_aus, nur_zugewiesen, mail):
    einst = einstellung(benutzer)
    erlaubt = {q.code for q in QUELLEN.values()}
    einst.quellen_aus = sorted(set(quellen_aus) & erlaubt)
    einst.nur_zugewiesen = bool(nur_zugewiesen)
    einst.mail = bool(mail)
    einst.abgeglichen_am = None  # nächster Aufruf gleicht mit den neuen Einstellungen ab
    einst.save()
    Protokoll.objects.create(aktion=Protokoll.Aktion.EINSTELLUNG, benutzer=benutzer, empfaenger=benutzer,
                             text=(f"Abbestellt: {', '.join(einst.quellen_aus) or '–'}; nur zugewiesene: "
                                   f"{'ja' if einst.nur_zugewiesen else 'nein'}; E-Mail: "
                                   f"{'ja' if einst.mail else 'nein'}")[:500])
    return einst


# ------------------------------------------------------------------ E-Mail-Zusammenfassung

def mail_aktiv():
    if not getattr(settings, "ERP_BENACHRICHTIGUNG_MAIL", True):
        return False
    try:
        from apps.postfach.models import Postfach

        return Postfach.objects.filter(aktiv=True, fuer_versand=True).exists()
    except Exception:  # Postfach-Modul nicht verfügbar
        return False


def _link(pfad):
    basis = getattr(settings, "ERP_BASIS_URL", "") or ""
    return f"{basis.rstrip('/')}{pfad}" if pfad else ""


def _mail_senden(benutzer_id, eintraege):
    """Eine Zusammenfassung je Abgleich – läuft nach dem Commit, Fehler werden nur protokolliert."""
    benutzer = get_user_model().objects.filter(pk=benutzer_id, is_active=True).exclude(email="").first()
    if benutzer is None or not eintraege:
        return False
    zeilen = [f"- {titel}\n  {text}\n  {_link(url)}".rstrip() for titel, text, url in eintraege]
    text = ("Guten Tag,\n\nin der Benachrichtigungszentrale liegen neue dringende Hinweise für Sie vor:\n\n"
            + "\n".join(zeilen) + f"\n\nAlle Hinweise: {_link('/benachrichtigungen/')}\n\n"
            "Diese Zusammenfassung können Sie in der Benachrichtigungszentrale unter „Einstellungen“ abbestellen.\n")
    try:
        from apps.postfach.dienste import neue_message_id
        from apps.postfach.models import Postfach
        from apps.postfach.provider import AusgehendeMail, provider_fuer

        postfach = Postfach.standard_versand()
        if postfach is None:
            return False
        provider_fuer(postfach).senden(AusgehendeMail(
            an=[benutzer.email], betreff=f"ERP: {len(eintraege)} neue dringende Benachrichtigung(en)", text=text,
            message_id=neue_message_id(postfach.absender_adresse)))
        ergebnis = f"E-Mail-Zusammenfassung an {benutzer.get_username()} ({len(eintraege)} Hinweis(e))"
    except Exception as exc:  # Versandfehler dürfen den Abgleich nie stören
        logger.warning("Benachrichtigungs-E-Mail fehlgeschlagen: %s", exc)
        ergebnis = f"E-Mail-Versand an {benutzer.get_username()} fehlgeschlagen: {exc}"
    Protokoll.objects.create(aktion=Protokoll.Aktion.MAIL, empfaenger=benutzer, neu=len(eintraege),
                             text=ergebnis[:500])
    return True


def _mail_nach_commit(benutzer, neue):
    if not mail_aktiv() or not benutzer.email:
        return
    eintraege = [(b.titel, b.text, b.url) for b in neue[:20]]
    transaction.on_commit(lambda: _mail_senden(benutzer.pk, eintraege), robust=True)
