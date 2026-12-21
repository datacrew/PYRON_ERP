"""Gemeinsame Bausteine der KI-Adapter: Konfiguration, Ergebnis, Fehler und HTTP-Aufruf mit Zeitlimit."""
from dataclasses import dataclass, field

import requests

VERBINDUNGS_TIMEOUT = 5  # Sekunden für den Verbindungsaufbau – ein toter Server blockiert nicht das volle Zeitlimit


@dataclass
class AnbieterKonfig:
    art: str
    url: str
    modell: str
    api_version: str = ""
    organisation: str = ""
    schluessel: str = field(default="", repr=False)  # nie in repr/Logs/Tracebacks
    timeout: int = 30


@dataclass
class Ergebnis:
    text: str
    modell: str = ""
    tokens_eingabe: int | None = None
    tokens_ausgabe: int | None = None


class AdapterFehler(Exception):
    def __init__(self, meldung, voruebergehend=False, http_status=None):
        super().__init__(meldung)
        self.meldung = meldung
        self.voruebergehend = voruebergehend
        self.http_status = http_status


def _fehlertext(antwort):
    try:
        daten = antwort.json()
    except ValueError:
        return (antwort.text or "").strip()[:200]
    fehler = daten.get("error") if isinstance(daten, dict) else None
    if isinstance(fehler, dict):
        return str(fehler.get("message") or fehler.get("code") or "")[:200]
    return str(fehler or "")[:200]


def _bereinigen(text, konfig):
    """Entfernt einen ggf. vom Dienst zurückgespiegelten Schlüssel aus Fehlermeldungen."""
    if konfig.schluessel and len(konfig.schluessel) >= 4:
        text = text.replace(konfig.schluessel, "***")
    return text


class Adapter:
    name = "Basis"

    def chat(self, konfig, nachrichten, max_tokens, temperatur=None):  # pragma: no cover – abstrakt
        raise NotImplementedError

    def post_json(self, konfig, url, nutzlast, kopf):
        """POST mit JSON; wirft AdapterFehler mit verständlicher deutscher Meldung."""
        try:
            antwort = requests.post(url, json=nutzlast, headers=kopf,
                                    timeout=(min(VERBINDUNGS_TIMEOUT, konfig.timeout), konfig.timeout))
        except requests.Timeout as exc:
            raise AdapterFehler(f"Zeitüberschreitung nach {konfig.timeout} s.", voruebergehend=True) from exc
        except requests.ConnectionError as exc:
            raise AdapterFehler("Verbindung zum KI-Dienst fehlgeschlagen (Server nicht erreichbar).",
                                voruebergehend=True) from exc
        except requests.RequestException as exc:
            raise AdapterFehler(_bereinigen(f"Anfrage fehlgeschlagen: {exc.__class__.__name__}", konfig)) from exc
        status = antwort.status_code
        if status >= 400:
            detail = _bereinigen(_fehlertext(antwort), konfig)
            texte = {401: "Zugangsdaten abgelehnt", 403: "Zugriff verweigert",
                     404: "Modell, Deployment oder Endpunkt nicht gefunden", 429: "Anfragelimit bzw. Kontingent erreicht"}
            grund = texte.get(status, "Dienst meldet einen Fehler")
            raise AdapterFehler(f"{grund} (HTTP {status}){': ' + detail if detail else ''}",
                                voruebergehend=status == 429 or status >= 500, http_status=status)
        try:
            return antwort.json()
        except ValueError as exc:
            raise AdapterFehler("Antwort des KI-Dienstes ist kein gültiges JSON.") from exc

    @staticmethod
    def nachrichten_json(nachrichten):
        return [{"role": n.rolle, "content": n.inhalt} for n in nachrichten]

    @staticmethod
    def openai_ergebnis(daten, modell):
        """Antwortformat „chat/completions" (OpenAI, Azure, OpenAI-kompatible Server)."""
        try:
            text = daten["choices"][0]["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise AdapterFehler("Unerwartetes Antwortformat des KI-Dienstes.") from exc
        nutzung = daten.get("usage") or {}
        return Ergebnis(text=text, modell=daten.get("model") or modell,
                        tokens_eingabe=nutzung.get("prompt_tokens"), tokens_ausgabe=nutzung.get("completion_tokens"))
