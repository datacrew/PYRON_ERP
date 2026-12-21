"""OpenAI bzw. OpenAI-kompatible Dienste (z. B. vLLM, LM Studio): POST {url}/chat/completions."""
from urllib.parse import urlparse

from .base import Adapter


class OpenAIAdapter(Adapter):
    name = "OpenAI"

    def chat(self, konfig, nachrichten, max_tokens, temperatur=None):
        kopf = {"Content-Type": "application/json"}
        if konfig.schluessel:
            kopf["Authorization"] = f"Bearer {konfig.schluessel}"
        if konfig.organisation:
            kopf["OpenAI-Organization"] = konfig.organisation
        nutzlast = {"model": konfig.modell, "messages": self.nachrichten_json(nachrichten)}
        # Die OpenAI-API erwartet für aktuelle Modelle max_completion_tokens; kompatible Server kennen max_tokens.
        host = urlparse(konfig.url).hostname or ""
        nutzlast["max_completion_tokens" if host.endswith("openai.com") else "max_tokens"] = max_tokens
        if temperatur is not None:
            nutzlast["temperature"] = float(temperatur)
        return self.openai_ergebnis(self.post_json(konfig, f"{konfig.url}/chat/completions", nutzlast, kopf),
                                    konfig.modell)
