"""Anbieteradapter hinter einer gemeinsamen Schnittstelle.

Jeder Adapter implementiert ``chat(konfig, nachrichten, max_tokens, temperatur) -> Ergebnis`` und wirft bei
Problemen ``AdapterFehler`` (mit Kennzeichen ``voruebergehend`` für Zeitüberschreitung, Netzwerk, HTTP 429/5xx).
Neue Anbieter: Klasse von ``Adapter`` ableiten und in ``ADAPTER`` eintragen (siehe docs/KI.md).
"""
from .base import Adapter, AdapterFehler, AnbieterKonfig, Ergebnis
from .azure import AzureOpenAIAdapter
from .ollama import OllamaAdapter
from .openai_kompatibel import OpenAIAdapter

ADAPTER = {"OLLAMA": OllamaAdapter, "OPENAI": OpenAIAdapter, "AZURE_OPENAI": AzureOpenAIAdapter}


def adapter_fuer(art):
    try:
        return ADAPTER[art]()
    except KeyError as exc:
        raise AdapterFehler(f"Unbekannte Anbieterart „{art}“.") from exc


__all__ = ["ADAPTER", "Adapter", "AdapterFehler", "AnbieterKonfig", "Ergebnis", "adapter_fuer"]
