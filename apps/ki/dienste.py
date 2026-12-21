"""Öffentliche Schnittstelle der KI-Anbindung für andere Module (z. B. späterer Assistent B2).

    from apps.ki import dienste as ki

    if ki.verfuegbar(["HILFE"]):
        try:
            antwort = ki.anfragen([ki.Nachricht("system", "…"), ki.Nachricht("user", frage)],
                                  kategorien=["HILFE"], zweck="Hilfe-Assistent", benutzer=request.user)
        except ki.KiFehler as exc:
            ...  # Funktion ohne KI weiter anbieten, Meldung str(exc) anzeigen

Grundsätze:
* Übermittelt wird nur an freigegebene (aktive) Anbieter und nur, wenn der Anbieter alle genannten Datenkategorien
  freigegeben hat. Abgelehnte Anfragen werden protokolliert.
* Ein Ausfall darf den ERP-Betrieb nicht blockieren: kurzes Verbindungs-Zeitlimit, Zeitlimit je Anbieter, und nach
  einem vorübergehenden Fehler wird der Anbieter für ``ERP_KI_SPERRE_SEKUNDEN`` übersprungen (sofortige Meldung statt
  erneuten Wartens). Fehler kommen immer als ``KiFehler`` – nie als Netzwerk-Ausnahme.
* ``ERP_KI_AKTIV=0`` schaltet jede Übermittlung systemweit ab (Notschalter).
* Das Protokoll enthält nur Metadaten und eine SHA-256-Prüfsumme, nie Anfrage- oder Antworttext.
* Diese Schicht führt keine Schreiboperationen an ERP-Daten aus (außer Protokoll und Teststatus des Anbieters).
"""
import hashlib
import json
import logging
import time
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from . import kategorien as K
from .models import KiAnbieter, KiProtokoll
from .provider import AdapterFehler, adapter_fuer

log = logging.getLogger(__name__)

ROLLEN = ("system", "user", "assistant")


class KiFehler(Exception):
    """Basisklasse – Aufrufer fangen nur diese."""


class KiNichtVerfuegbar(KiFehler):
    """KI abgeschaltet, kein passender Anbieter oder Anbieter nicht erreichbar."""


class KiNichtErlaubt(KiFehler):
    """Datenkategorien für den Anbieter nicht freigegeben oder Anfrage zu groß."""


@dataclass
class Nachricht:
    rolle: str
    inhalt: str

    def __post_init__(self):
        if self.rolle not in ROLLEN:
            raise ValueError(f"Unbekannte Rolle „{self.rolle}“ (erlaubt: {', '.join(ROLLEN)})")


@dataclass
class KiAntwort:
    text: str
    anbieter: str
    modell: str
    dauer_ms: int
    tokens_eingabe: int | None
    tokens_ausgabe: int | None
    protokoll_id: int


# Prüfanfrage des Verbindungstests – feste Texte ohne ERP-Daten
TEST_NACHRICHTEN = [Nachricht("system", "Antworte ausschließlich mit dem Wort OK."),
                    Nachricht("user", "Verbindungstest PYRON ERP")]


def eingeschaltet():
    return bool(getattr(settings, "ERP_KI_AKTIV", True))


def _sperr_schluessel(anbieter):
    return f"ki:sperre:{anbieter.pk}"


def gesperrt(anbieter):
    return bool(cache.get(_sperr_schluessel(anbieter)))


def _sperren(anbieter, meldung):
    sekunden = int(getattr(settings, "ERP_KI_SPERRE_SEKUNDEN", 60))
    if sekunden > 0:
        cache.set(_sperr_schluessel(anbieter), meldung or "gestört", sekunden)


def sperre_aufheben(anbieter):
    cache.delete(_sperr_schluessel(anbieter))


def anbieter_fuer(kategorien, anbieter=None):
    """Passenden aktiven Anbieter wählen: vorgegebener, sonst Standard, sonst erster aktiver mit allen Kategorien."""
    codes = K.pruefen(kategorien)
    if anbieter is not None:
        return anbieter if anbieter.aktiv and anbieter.erlaubt(codes) else None
    for kandidat in KiAnbieter.aktive():
        if kandidat.erlaubt(codes):
            return kandidat
    return None


def verfuegbar(kategorien=()):
    """Schnelle Prüfung ohne Netzwerkzugriff: Gibt es einen nutzbaren Anbieter für diese Kategorien?"""
    if not eingeschaltet():
        return False
    try:
        wahl = anbieter_fuer(kategorien)
    except ValueError:
        return False
    return wahl is not None and not gesperrt(wahl)


def _benutzer(benutzer):
    if benutzer is not None and getattr(benutzer, "is_authenticated", False):
        return benutzer, benutzer.get_username()
    return None, ""


def _pruefsumme(nachrichten):
    roh = json.dumps([[n.rolle, n.inhalt] for n in nachrichten], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(roh.encode("utf-8")).hexdigest()


def _protokoll(anbieter, benutzer, zweck, codes, status, meldung="", nachrichten=(), ergebnis=None, dauer_ms=None):
    user, name = _benutzer(benutzer)
    return KiProtokoll.objects.create(
        anbieter=anbieter, anbieter_name=anbieter.name if anbieter else "", art=anbieter.art if anbieter else "",
        modell=(ergebnis.modell if ergebnis and ergebnis.modell else (anbieter.modell if anbieter else ""))[:200],
        benutzer=user, benutzer_name=name, zweck=(zweck or "")[:150], kategorien=list(codes), status=status,
        meldung=(meldung or "")[:500], dauer_ms=dauer_ms,
        zeichen_gesendet=sum(len(n.inhalt) for n in nachrichten) if status == KiProtokoll.Status.OK
        or (status == KiProtokoll.Status.FEHLER and nachrichten) else 0,
        zeichen_empfangen=len(ergebnis.text) if ergebnis else 0,
        tokens_eingabe=ergebnis.tokens_eingabe if ergebnis else None,
        tokens_ausgabe=ergebnis.tokens_ausgabe if ergebnis else None,
        anfrage_sha256=_pruefsumme(nachrichten) if nachrichten and status != KiProtokoll.Status.ABGELEHNT else "")


def _senden(anbieter, nachrichten, max_tokens, temperatur):
    """→ (Ergebnis, dauer_ms); wirft AdapterFehler."""
    start = time.monotonic()
    try:
        ergebnis = adapter_fuer(anbieter.art).chat(anbieter.konfig(), nachrichten, max_tokens, temperatur)
    finally:
        dauer = int((time.monotonic() - start) * 1000)
    return ergebnis, dauer


def anfragen(nachrichten, *, kategorien, zweck, benutzer=None, anbieter=None, max_tokens=None, temperatur=None):
    """Sendet eine Chat-Anfrage an einen freigegebenen Anbieter → ``KiAntwort``; wirft nur ``KiFehler``.

    ``kategorien``: Codes aus ``apps.ki.kategorien`` für ALLE in den Nachrichten enthaltenen Daten (Pflicht; leer nur
    bei Anfragen ganz ohne ERP-Daten). ``zweck``: kurze Beschreibung für das Protokoll.
    """
    nachrichten = list(nachrichten)
    if not nachrichten or not all(isinstance(n, Nachricht) for n in nachrichten):
        raise ValueError("nachrichten muss eine nicht leere Liste von Nachricht-Objekten sein")
    if not zweck:
        raise ValueError("zweck ist Pflicht (für das Übermittlungsprotokoll)")
    codes = K.pruefen(kategorien)
    if K.TEST in codes:
        raise ValueError("Die Testkategorie ist dem Verbindungstest vorbehalten")
    if not eingeschaltet():
        raise KiNichtVerfuegbar("Die KI-Anbindung ist systemweit abgeschaltet (ERP_KI_AKTIV=0).")

    if anbieter is not None and anbieter.aktiv and not anbieter.erlaubt(codes):
        fehlend = ", ".join(K.name(c) for c in codes if c not in (anbieter.datenkategorien or []))
        meldung = f"Datenkategorie(n) für „{anbieter.name}“ nicht freigegeben: {fehlend}"
        _protokoll(anbieter, benutzer, zweck, codes, KiProtokoll.Status.ABGELEHNT, meldung)
        raise KiNichtErlaubt(meldung + ".")
    wahl = anbieter_fuer(codes, anbieter)
    if wahl is None:
        if anbieter is None and KiAnbieter.objects.filter(aktiv=True).exists():
            meldung = ("Kein freigegebener KI-Anbieter darf diese Datenkategorien erhalten: "
                       + (", ".join(K.name(c) for c in codes) or "–"))
            _protokoll(None, benutzer, zweck, codes, KiProtokoll.Status.ABGELEHNT, meldung)
            raise KiNichtErlaubt(meldung + ".")
        raise KiNichtVerfuegbar("Kein KI-Anbieter freigegeben." if anbieter is None
                                else f"KI-Anbieter „{anbieter.name}“ ist nicht freigegeben.")

    grenze = int(getattr(settings, "ERP_KI_MAX_ZEICHEN", 50000))
    umfang = sum(len(n.inhalt) for n in nachrichten)
    if grenze and umfang > grenze:
        meldung = f"Anfrage zu groß ({umfang} Zeichen, erlaubt {grenze})"
        _protokoll(wahl, benutzer, zweck, codes, KiProtokoll.Status.ABGELEHNT, meldung)
        raise KiNichtErlaubt(meldung + ".")
    if gesperrt(wahl):
        raise KiNichtVerfuegbar(f"KI-Anbieter „{wahl.name}“ ist vorübergehend gestört – bitte später erneut "
                                "versuchen.")

    try:
        ergebnis, dauer = _senden(wahl, nachrichten, max_tokens or wahl.max_tokens,
                                  temperatur if temperatur is not None else wahl.temperatur)
    except AdapterFehler as exc:
        if exc.voruebergehend:
            _sperren(wahl, exc.meldung)
        _protokoll(wahl, benutzer, zweck, codes, KiProtokoll.Status.FEHLER, exc.meldung, nachrichten)
        log.warning("KI-Anbieter %s: %s", wahl.name, exc.meldung)
        raise KiNichtVerfuegbar(f"KI-Anbieter „{wahl.name}“: {exc.meldung}") from exc
    eintrag = _protokoll(wahl, benutzer, zweck, codes, KiProtokoll.Status.OK, "", nachrichten, ergebnis, dauer)
    return KiAntwort(text=ergebnis.text, anbieter=wahl.name, modell=ergebnis.modell or wahl.modell, dauer_ms=dauer,
                     tokens_eingabe=ergebnis.tokens_eingabe, tokens_ausgabe=ergebnis.tokens_ausgabe,
                     protokoll_id=eintrag.pk)


def verbindung_testen(anbieter, benutzer=None):
    """Feste Prüfanfrage ohne ERP-Daten (auch für noch nicht freigegebene Anbieter) → (ok, meldung).

    Speichert das Ergebnis am Anbieter, protokolliert die Übermittlung und hebt bei Erfolg eine Störungssperre auf.
    Ist die KI systemweit abgeschaltet, wird nichts übermittelt.
    """
    if not eingeschaltet():
        return False, "Die KI-Anbindung ist systemweit abgeschaltet (ERP_KI_AKTIV=0) – kein Test möglich."
    codes = [K.TEST]
    try:
        ergebnis, dauer = _senden(anbieter, TEST_NACHRICHTEN, 16, None)
    except AdapterFehler as exc:
        ok, meldung = False, exc.meldung
        _protokoll(anbieter, benutzer, "Verbindungstest", codes, KiProtokoll.Status.FEHLER, meldung, TEST_NACHRICHTEN)
    else:
        ok = True
        meldung = (f"Verbindung erfolgreich: Modell „{ergebnis.modell or anbieter.modell}“ antwortet ({dauer} ms)."
                   + ("" if ergebnis.text.strip() else " Hinweis: leere Antwort (Tokenlimit des Tests)."))
        _protokoll(anbieter, benutzer, "Verbindungstest", codes, KiProtokoll.Status.OK, "", TEST_NACHRICHTEN,
                   ergebnis, dauer)
        sperre_aufheben(anbieter)
    anbieter.letzter_test_am = timezone.now()
    anbieter.letzter_test_ok = ok
    anbieter.letzter_test_meldung = meldung[:1000]
    # Eine bestehende Freigabe bleibt bei Fehlschlag erhalten (vorübergehende Störung); Deaktivieren ist bewusst
    # eine Entscheidung der Administration.
    anbieter.save(update_fields=["letzter_test_am", "letzter_test_ok", "letzter_test_meldung"])
    return ok, meldung


def freigeben(anbieter, benutzer):
    """Anbieter freigeben – nur nach erfolgreichem Verbindungstest mit den aktuellen Verbindungsdaten."""
    if not anbieter.letzter_test_ok:
        raise KiNichtErlaubt("Freigabe erst nach erfolgreichem Verbindungstest möglich.")
    anbieter.aktiv = True
    anbieter.freigegeben_am = timezone.now()
    anbieter.freigegeben_von = _benutzer(benutzer)[1]
    anbieter.save(update_fields=["aktiv", "freigegeben_am", "freigegeben_von", "geaendert_am"])
    sperre_aufheben(anbieter)


def deaktivieren(anbieter):
    anbieter.aktiv = False
    anbieter.save(update_fields=["aktiv", "geaendert_am"])
