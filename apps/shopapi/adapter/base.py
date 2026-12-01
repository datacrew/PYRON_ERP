"""Adapter-Schnittstelle für Verkaufskanäle.

Jeder Adapter übersetzt die API eines Kanals in ein einheitliches Format:

* ``verbindung_testen()`` → kurzer Text (z. B. Shopname)
* ``bestellungen_abrufen(seit)`` → Liste normierter Bestellungen (siehe ``bestellung()``)
* ``bestand_melden([(KanalArtikel, menge)])`` → {sku: Fehlertext oder None}
* ``versand_melden(kanal_bestellung, trackingnummer, dienstleister)`` → None (Fehler als Exception)

HTTP läuft über ``requests`` mit Zeitlimit; 429 (Rate-Limit) und 5xx werden mit Wartezeit (``Retry-After`` bzw.
exponentiell) bis zu ``MAX_WIEDERHOLUNGEN`` Mal wiederholt, danach entsteht ein wiederholbarer Fehler, den die
Job-Queue mit Backoff erneut einplant. Alle Fehlermeldungen sind deutsch.
"""
import logging
import time
from decimal import Decimal, InvalidOperation

import requests

log = logging.getLogger(__name__)

ZEITLIMIT = 30
MAX_WIEDERHOLUNGEN = 3
MAX_WARTEN = 60


class KanalFehler(Exception):
    """Fehler bei der Kommunikation mit dem Kanal. ``wiederholbar`` = später erneut versuchen sinnvoll."""
    wiederholbar = False


class ZugangFehler(KanalFehler):
    """Zugangsdaten fehlen oder wurden abgelehnt – Wiederholen hilft nicht."""


class VerbindungsFehler(KanalFehler):
    wiederholbar = True


class RateLimitFehler(KanalFehler):
    wiederholbar = True


def betrag(wert, standard=Decimal(0)):
    """Text/Zahl → Decimal (leer/ungültig → ``standard``)."""
    if wert is None or wert == "":
        return standard
    try:
        return Decimal(str(wert).replace(",", "."))
    except (InvalidOperation, ValueError):
        return standard


def adresse(name="", strasse="", plz="", ort="", land="", email="", telefon="", zusatz=""):
    return {"name": (name or "").strip()[:200], "strasse": (strasse or "").strip()[:200],
            "zusatz": (zusatz or "").strip()[:200], "plz": (plz or "").strip()[:10], "ort": (ort or "").strip()[:100],
            "land": (land or "DE").strip().upper()[:2] or "DE", "email": (email or "").strip()[:254],
            "telefon": (telefon or "").strip()[:50]}


def position(sku, menge, preis, *, bezeichnung="", steuersatz=None, rabatt=0, externe_id="", listing_id=""):
    """Normierte Position. ``preis`` = Einzelpreis (brutto oder netto je ``preise_brutto`` der Bestellung),
    ``rabatt`` = Rabattbetrag der ganzen Zeile auf derselben Basis, ``steuersatz`` in % (None = Artikelsteuersatz)."""
    return {"sku": str(sku or "").strip(), "menge": str(betrag(menge)), "preis": str(betrag(preis)),
            "bezeichnung": (bezeichnung or "")[:300], "steuersatz": None if steuersatz is None else str(steuersatz),
            "rabatt": str(betrag(rabatt)), "externe_id": str(externe_id or ""), "listing_id": str(listing_id or "")}


def bestellung(externe_id, *, nummer="", datum=None, waehrung="EUR", kunde=None, lieferadresse=None,
               positionen=(), versandkosten=0, versand_steuersatz=None, gebuehren=None, preise_brutto=True,
               storniert=False, ueberspringen="", bemerkung="", summe=None):
    """Normierte Bestellung (JSON-serialisierbar, wird an der Kanal-Bestellung gespeichert).

    ``ueberspringen`` = Grund, die Bestellung (noch) nicht zu importieren (z. B. „Zahlung ausstehend“)."""
    return {"externe_id": str(externe_id), "nummer": str(nummer or externe_id), "datum": datum or "",
            "waehrung": (waehrung or "EUR").upper()[:3], "kunde": kunde or adresse(),
            "lieferadresse": lieferadresse, "positionen": list(positionen),
            "versandkosten": str(betrag(versandkosten)),
            "versand_steuersatz": None if versand_steuersatz is None else str(versand_steuersatz),
            "gebuehren": None if gebuehren is None else str(betrag(gebuehren)), "preise_brutto": bool(preise_brutto),
            "storniert": bool(storniert), "ueberspringen": ueberspringen, "bemerkung": bemerkung or "",
            "summe": None if summe is None else str(betrag(summe))}


def satz_aus_anteil(rate):
    """Steuersatz als Anteil (0.19) → Prozent (19.00)."""
    if rate in (None, ""):
        return None
    return (betrag(rate) * 100).quantize(Decimal("0.01"))


class KanalAdapter:
    typ = ""
    name = ""

    def __init__(self, kanal, session=None, schlafen=None):
        self.kanal = kanal
        self.session = session or requests.Session()
        self.schlafen = schlafen or time.sleep

    # ------------------------------------------------------------ Schnittstelle
    def verbindung_testen(self):
        raise NotImplementedError

    def bestellungen_abrufen(self, seit):
        raise NotImplementedError

    def bestand_melden(self, eintraege):
        raise NotImplementedError

    def versand_melden(self, kanal_bestellung, trackingnummer, dienstleister):
        raise NotImplementedError

    def webhook_pruefen(self, rohdaten, kopfzeilen):
        raise KanalFehler(f"Kanaltyp {self.name} unterstützt keine Webhooks.")

    # ------------------------------------------------------------ Hilfen
    def _token_pflicht(self):
        t = self.kanal.token()
        if not t:
            raise ZugangFehler("Es ist kein Zugangstoken hinterlegt (weder gespeichert noch als Umgebungsvariable).")
        return t

    def kopfzeilen(self):
        return {}

    @staticmethod
    def _fehlertext(antwort):
        try:
            daten = antwort.json()
        except ValueError:
            return (antwort.text or "").strip()[:300]
        if isinstance(daten, dict):
            for schluessel in ("errors", "error_description", "error", "message", "Message"):
                wert = daten.get(schluessel)
                if wert:
                    if isinstance(wert, list):
                        wert = "; ".join(str(e.get("message") if isinstance(e, dict) else e) for e in wert[:3])
                    elif isinstance(wert, dict):
                        wert = "; ".join(f"{k}: {v}" for k, v in list(wert.items())[:3])
                    return str(wert)[:300]
        return str(daten)[:300]

    def anfrage(self, methode, url, *, kopfzeilen=None, auth_kopf=True, **kwargs):
        """HTTP-Anfrage mit Rate-Limit-/Fehlerbehandlung → ``requests.Response`` (Status 2xx)."""
        kopf = {"Accept": "application/json", "User-Agent": "PYRON-ERP/1.0"}
        if auth_kopf:
            kopf.update(self.kopfzeilen())
        kopf.update(kopfzeilen or {})
        kwargs.setdefault("timeout", ZEITLIMIT)
        for versuch in range(MAX_WIEDERHOLUNGEN + 1):
            try:
                antwort = self.session.request(methode, url, headers=kopf, **kwargs)
            except requests.Timeout:
                fehler = VerbindungsFehler(f"Zeitüberschreitung bei der Verbindung zu {self.name}.")
            except requests.RequestException as exc:
                fehler = VerbindungsFehler(f"Keine Verbindung zu {self.name}: {exc.__class__.__name__}.")
            else:
                code = antwort.status_code
                if 200 <= code < 300:
                    return antwort
                if code == 429 or code >= 500:
                    warten = self._wartezeit(antwort, versuch)
                    fehler = (RateLimitFehler(f"{self.name}: Anfragelimit erreicht (HTTP 429) – erneuter Versuch "
                                              f"später.") if code == 429 else
                              VerbindungsFehler(f"{self.name}: Serverfehler (HTTP {code}) – erneuter Versuch "
                                                f"später."))
                    if versuch < MAX_WIEDERHOLUNGEN:
                        log.info("%s: HTTP %s, warte %.1f s (Versuch %s)", self.name, code, warten, versuch + 1)
                        self.schlafen(warten)
                        continue
                    raise fehler
                text = self._fehlertext(antwort)
                if code in (401, 403):
                    raise ZugangFehler(f"{self.name}: Zugriff verweigert (HTTP {code}) – Zugangsdaten bzw. "
                                       f"Berechtigungen der App prüfen. {text}".strip())
                if code == 404:
                    raise KanalFehler(f"{self.name}: Ressource nicht gefunden (HTTP 404) – Basis-URL/IDs prüfen. "
                                      f"{text}".strip())
                raise KanalFehler(f"{self.name}: Anfrage abgelehnt (HTTP {code}): {text}")
            if versuch < MAX_WIEDERHOLUNGEN:
                self.schlafen(min(2 ** versuch, MAX_WARTEN))
                continue
            raise fehler
        raise KanalFehler(f"{self.name}: unerwarteter Abbruch der Anfrage.")  # pragma: no cover

    @staticmethod
    def _wartezeit(antwort, versuch):
        wert = antwort.headers.get("Retry-After")
        try:
            sekunden = float(wert) if wert else 2 ** versuch
        except ValueError:
            sekunden = 2 ** versuch
        return max(0.0, min(sekunden, MAX_WARTEN))

    def json(self, methode, url, **kwargs):
        antwort = self.anfrage(methode, url, **kwargs)
        if not antwort.content:
            return {}
        try:
            return antwort.json()
        except ValueError as exc:
            raise KanalFehler(f"{self.name}: Antwort ist kein gültiges JSON.") from exc
