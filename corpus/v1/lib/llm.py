"""Client for the local MiniMax endpoint used to generate synthetic examples.

The generation stage needs an LLM; SAIGA runs one locally, and the same token
the desktop app uses is reused here. Two routes are supported:

* the Anthropic-compatible /messages route (preferred), and
* an OpenAI-compatible /chat/completions route.

Credentials are read from the runtime config (provider options) and fall back to
the desktop auth store. Nothing is written to disk: the generated pool is the
reproducibility artifact, not the credential.
"""

from __future__ import annotations

import json
import os
import random
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_TIMEOUT = 600
FENCE = chr(96) * 3


@dataclass
class LLMResult:
    text: str
    elapsed: float
    model: str


def _runtime_config() -> dict:
    # An explicit SAIGA_LLM_BASE_URL wins over the runtime config file: the
    # corpus build must be able to target a local backend even when
    # ~/.minimax/config.yaml points at the hosted endpoint.
    env_base = os.environ.get("SAIGA_LLM_BASE_URL")
    if env_base:
        return {
            "baseURL": env_base.rstrip("/"),
            "apiKey": os.environ.get("SAIGA_LLM_API_KEY", ""),
        }
    candidates = [
        os.environ.get("MINIMAX_CONFIG"),
        str(Path.home() / ".minimax" / "config.yaml"),
    ]
    for path in candidates:
        if path and Path(path).exists():
            try:
                import yaml

                data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
                prov = (data.get("provider") or {}).get("minimax") or {}
                opts = prov.get("options") or {}
                if opts.get("baseURL"):
                    return {
                        "baseURL": opts["baseURL"],
                        "apiKey": opts.get("apiKey") or "",
                    }
            except Exception:
                continue
    return {"baseURL": os.environ.get("SAIGA_LLM_BASE_URL", "http://localhost:8006/v1"),
    "apiKey": os.environ.get("SAIGA_LLM_API_KEY", ""),
}

def _desktop_token() -> str:
    """OAuth access token from the desktop auth store, if present."""
    store = Path.home() / ".minimax" / "auth"
    if not store.exists():
        return ""
    for path in sorted(store.rglob("auth.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        for record in (data.get("records") or {}).values():
            token = record.get("accessToken")
            if token:
                return token
    return ""


DEFAULT_MODEL = "Qwen3.8-27B-Turbo"


def _model() -> str:
    return os.environ.get("SAIGA_LLM_MODEL") or DEFAULT_MODEL


def _api_key() -> str:
    key = os.environ.get("MINIMAX_API_KEY") or os.environ.get("SAIGA_LLM_API_KEY")
    if key:
        return key
    cfg = _runtime_config()
    key = cfg.get("apiKey") or ""
    if key and len(key) > 10 and not key.lower().startswith("sk-x"):
        return key
    return _desktop_token()


def _base_url() -> str:
    env = os.environ.get("SAIGA_LLM_BASE_URL")
    if env:
        return env.rstrip("/")
    return _runtime_config()["baseURL"].rstrip("/")


def _no_think() -> bool:
    """Ask reasoning models to skip the thinking pass (llama.cpp template kwarg).

    Opt-in via SAIGA_LLM_NO_THINK=1 so the default request shape stays
    unchanged and reproducible builds against other backends are unaffected.
    """
    return os.environ.get("SAIGA_LLM_NO_THINK", "").strip().lower() in {
        "1", "true", "yes", "on",
    }


class LLMClient:
    """Small, retrying client for the local MiniMax endpoint."""

    def __init__(self, model: str | None = None, timeout: int = DEFAULT_TIMEOUT):
        self.model = model or _model()
        self.timeout = timeout
        self._lock = threading.Lock()
        self.calls = 0
        self.failures = 0
        self.output_tokens = 0

    def _post(self, url: str, payload: dict, auth: str) -> dict:
        body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + auth
        req = urllib.request.Request(url, data=body, headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))

    def complete(self, prompt: str, max_tokens: int = 16000, retries: int = 3) -> LLMResult:
        auth = _api_key()
        base = _base_url()
        attempts = [
            (base + "/chat/completions", "openai"),
            (base + "/messages", "anthropic"),
        ]
        last_error: Exception | None = None

        for _ in range(retries):
            for url, style in attempts:
                payload = {
                    "model": self.model,
                    "max_tokens": max_tokens,
                    "messages": [{"role": "user", "content": prompt}],
                }
                if style == "openai" and _no_think():
                    payload["chat_template_kwargs"] = {"enable_thinking": False}
                started = time.time()
                try:
                    data = self._post(url, payload, auth)
                except urllib.error.HTTPError as exc:
                    last_error = exc
                    continue
                except Exception as exc:  # noqa: BLE001 - network flakiness
                    last_error = exc
                    continue

                text = ""
                if isinstance(data.get("content"), list):
                    text = "".join(
                        part.get("text", "")
                        for part in data["content"]
                        if isinstance(part, dict)
                    )
                elif isinstance(data.get("choices"), list) and data["choices"]:
                    message = data["choices"][0].get("message") or {}
                    text = message.get("content") or ""
                usage = data.get("usage") or {}
                with self._lock:
                    self.calls += 1
                    self.output_tokens += int(usage.get("output_tokens") or 0)
                if text.strip():
                    return LLMResult(
                        text=text, elapsed=time.time() - started, model=self.model
                    )
                last_error = RuntimeError("empty completion")
            time.sleep(2.0)

        with self._lock:
            self.failures += 1
        raise RuntimeError("LLM call failed: %s" % last_error)


def parse_jsonl(text: str) -> list:
    """Parse a JSONL completion, tolerating code fences and stray prose."""
    cleaned = text.strip()
    if cleaned.startswith(FENCE):
        cleaned = cleaned.split(chr(10), 1)[-1] if chr(10) in cleaned else ""
        if cleaned.endswith(FENCE):
            cleaned = cleaned[: -3]
    records = []
    for line in cleaned.split(chr(10)):
        line = line.strip().rstrip(",")
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            records.append(obj)
    return records


def jitter(seconds: float, spread: float = 0.25) -> float:
    return max(0.0, seconds * (1.0 + random.uniform(-spread, spread)))
