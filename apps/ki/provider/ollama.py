"""Ollama (lokal oder im eigenen Netz): POST {url}/api/chat ohne Streaming."""
from .base import Adapter, AdapterFehler, Ergebnis


class OllamaAdapter(Adapter):
    name = "Ollama"

    def chat(self, konfig, nachrichten, max_tokens, temperatur=None):
        optionen = {"num_predict": max_tokens}
        if temperatur is not None:
            optionen["temperature"] = float(temperatur)
        kopf = {"Content-Type": "application/json"}
        if konfig.schluessel:  # z. B. Ollama hinter einem Reverse-Proxy mit Token
            kopf["Authorization"] = f"Bearer {konfig.schluessel}"
        daten = self.post_json(konfig, f"{konfig.url}/api/chat", {
            "model": konfig.modell, "messages": self.nachrichten_json(nachrichten), "stream": False,
            "options": optionen}, kopf)
        try:
            text = daten["message"].get("content") or ""
        except (KeyError, TypeError, AttributeError) as exc:
            raise AdapterFehler("Unerwartetes Antwortformat von Ollama.") from exc
        return Ergebnis(text=text, modell=daten.get("model") or konfig.modell,
                        tokens_eingabe=daten.get("prompt_eval_count"), tokens_ausgabe=daten.get("eval_count"))
