"""Direct Ollama HTTP API client (TDD 11.1). Single attempt, no retries."""
import httpx

from pgagent.config.models import OllamaConfig
from pgagent.config.secrets import get_ollama_token
from pgagent.exceptions import AIServiceError


class OllamaClient:
    def __init__(self, cfg: OllamaConfig):
        self.cfg = cfg
        headers = {}
        token = get_ollama_token(cfg.token_env)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._http = httpx.Client(
            base_url=cfg.base_url.rstrip("/"),
            headers=headers,
            timeout=httpx.Timeout(cfg.read_timeout, connect=cfg.connect_timeout),
        )

    def close(self) -> None:
        self._http.close()

    def list_models(self) -> list[str]:
        try:
            r = self._http.get("/api/tags")
            r.raise_for_status()
            return [m.get("name", "") for m in r.json().get("models", [])]
        except (httpx.HTTPError, ValueError) as exc:
            raise AIServiceError(
                f"Ollama server at {self.cfg.base_url} is unavailable: {type(exc).__name__}"
            ) from exc

    def chat(self, messages: list[dict], *, json_mode: bool = False) -> str:
        payload: dict = {
            "model": self.cfg.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0},
        }
        if json_mode:
            payload["format"] = "json"
        try:
            r = self._http.post("/api/chat", json=payload)
            r.raise_for_status()
            content = r.json()["message"]["content"]
        except httpx.HTTPStatusError as exc:
            raise AIServiceError(
                f"Ollama returned HTTP {exc.response.status_code} "
                f"(is model '{self.cfg.model}' pulled?)"
            ) from exc
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise AIServiceError(
                f"Ollama request failed ({self.cfg.base_url}): {type(exc).__name__}"
            ) from exc
        return content
