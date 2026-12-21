"""Azure OpenAI: POST {endpunkt}/openai/deployments/{deployment}/chat/completions?api-version=… mit api-key."""
from urllib.parse import quote

from .base import Adapter


class AzureOpenAIAdapter(Adapter):
    name = "Azure OpenAI"

    def chat(self, konfig, nachrichten, max_tokens, temperatur=None):
        url = (f"{konfig.url}/openai/deployments/{quote(konfig.modell, safe='')}/chat/completions"
               f"?api-version={quote(konfig.api_version, safe='-.')}")
        nutzlast = {"messages": self.nachrichten_json(nachrichten), "max_tokens": max_tokens}
        if temperatur is not None:
            nutzlast["temperature"] = float(temperatur)
        kopf = {"Content-Type": "application/json", "api-key": konfig.schluessel}
        return self.openai_ergebnis(self.post_json(konfig, url, nutzlast, kopf), konfig.modell)
