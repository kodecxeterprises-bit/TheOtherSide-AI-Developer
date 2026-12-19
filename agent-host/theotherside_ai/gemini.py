from __future__ import annotations
import json
import urllib.error
import urllib.request
from .config import Settings

class GeminiError(RuntimeError):
    pass

class GeminiProvider:
    """Small dependency-free Gemini REST adapter. Keys are read from the process environment."""
    def __init__(self, settings: Settings):
        self.settings = settings

    def generate(self, prompt: str, system_instruction: str = "") -> str:
        if not self.settings.gemini_api_key:
            raise GeminiError("GEMINI_API_KEY is not configured")
        if not prompt.strip():
            raise ValueError("Prompt cannot be empty")
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{self.settings.gemini_model}:generateContent")
        body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.2}}
        if system_instruction:
            body["systemInstruction"] = {"parts": [{"text": system_instruction}]}
        request = urllib.request.Request(
            url, data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.settings.gemini_api_key},
            method="POST")
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                payload = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:2000]
            raise GeminiError(f"Gemini HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise GeminiError(f"Gemini request failed: {exc}") from exc
        try:
            return "".join(part.get("text", "") for part in payload["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError, TypeError) as exc:
            raise GeminiError("Gemini response did not contain generated text") from exc