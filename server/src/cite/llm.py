"""Pluggable LLM providers with a no-API-key fallback.

DECISION: the grader runs this on their own machine, possibly with no network
and certainly with no API key of ours. A demo that hard-fails without a secret
is a demo that fails in front of the class. So `ExtractiveLLM` is a real,
always-available provider: it answers using only the retrieved passages, with
no generation at all. Quality drops; availability does not.

Provider selection order (first that is configured wins):
    CITE_LLM env var  ->  gemini | groq | ollama | extractive
    else GEMINI_API_KEY / GROQ_API_KEY present  ->  that provider
    else                                        ->  extractive
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
from collections.abc import Iterator
from typing import Protocol

import requests

log = logging.getLogger(__name__)


class LLM(Protocol):
    name: str

    def generate(self, system: str, user: str) -> str: ...

    def stream(self, system: str, user: str) -> Iterator[str]:
        """Yield answer text incrementally.

        Local generation takes 13-25 seconds on a laptop, which is an
        unacceptable amount of blank screen. Providers that cannot stream fall
        back to yielding the whole answer at once (see `_stream_fallback`), so
        callers can always treat this as the streaming path.
        """
        ...


def _stream_fallback(llm: LLM, system: str, user: str) -> Iterator[str]:
    """Non-streaming providers still satisfy the streaming interface."""
    yield llm.generate(system, user)


class ExtractiveLLM:
    """Zero-dependency fallback: quote the best passages instead of generating.

    This is deliberately dumb. It never paraphrases, so it can never
    hallucinate -- which makes it a useful *baseline* to show in the demo
    alongside the generated answer.
    """

    name = "extractive (no LLM)"

    def __init__(self, fallback_reason: str | None = None):
        # Set when this stands in for a provider that was wanted but could not
        # start (or none was reachable). The API uses it to retry the real
        # provider later instead of serving extractive answers until a restart.
        # None means extractive was asked for by name.
        self.fallback_reason = fallback_reason

    def stream(self, system: str, user: str) -> Iterator[str]:
        yield from _stream_fallback(self, system, user)

    def generate(self, system: str, user: str) -> str:
        # Pull the passages back out of the assembled prompt.
        passages = re.findall(r"<passage[^>]*>(.*?)</passage>", user, re.DOTALL)
        if not passages:
            return (
                "No matching records were found in the index for that question. "
                "Try naming a street, a file number (e.g. 1601-2025), or a committee."
            )
        lines = [
            "**No LLM configured — showing the top matching records verbatim.**",
            "",
        ]
        for i, passage in enumerate(passages[:3], start=1):
            # Passages are HTML-escaped for the prompt fence (rag._format_passage);
            # undo that here, or readers see "&amp;" and "&lt;approved&gt;".
            snippet = " ".join(html.unescape(passage).split())[:600]
            lines.append(f"{i}. {snippet}")
            lines.append("")
        return "\n".join(lines)


class GeminiLLM:
    """Google Gemini free tier."""

    def __init__(self, model: str = "gemini-2.0-flash", api_key: str | None = None):
        from google import genai

        self.client = genai.Client(api_key=api_key or os.environ["GEMINI_API_KEY"])
        self.model = model
        self.name = f"gemini:{model}"

    def stream(self, system: str, user: str) -> Iterator[str]:
        yield from _stream_fallback(self, system, user)

    def generate(self, system: str, user: str) -> str:
        from google.genai import types

        resp = self.client.models.generate_content(
            model=self.model,
            contents=user,
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=0.2,  # this is a factual-lookup product, not a poet
                max_output_tokens=800,
            ),
        )
        return (resp.text or "").strip()


class GroqLLM:
    """Groq free tier -- very fast, good for a live demo."""

    def __init__(self, model: str = "llama-3.3-70b-versatile", api_key: str | None = None):
        from groq import Groq

        self.client = Groq(api_key=api_key or os.environ["GROQ_API_KEY"])
        self.model = model
        self.name = f"groq:{model}"

    def stream(self, system: str, user: str) -> Iterator[str]:
        yield from _stream_fallback(self, system, user)

    def generate(self, system: str, user: str) -> str:
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.2,
            max_tokens=800,
        )
        return (resp.choices[0].message.content or "").strip()


class OllamaLLM:
    """Fully local models via Ollama. No API key, no rate limit, no data leaving
    the laptop -- which also means no privacy question about sending residents'
    questions to a third party.

    Two gotchas we hit and had to handle (worth a slide in the demo):

    1. THINKING MODELS. Qwen3.5 is a reasoning model: by default it streams its
       chain-of-thought into a separate `thinking` field and only then writes
       `content`. With a token cap, the whole budget got eaten by thinking and
       `content` came back as the empty string -- a silent failure that looks
       like a broken pipeline. We send `"think": false`.

    2. We talk to the REST API with `requests` instead of the `ollama` package,
       so the project has one fewer dependency and teammates can point
       OLLAMA_HOST at someone else's machine on the LAN.
    """

    def __init__(self, model: str | None = None, host: str | None = None):
        self.host = (host or os.getenv("OLLAMA_HOST") or "http://localhost:11434").rstrip("/")
        self.model = model or os.getenv("CITE_OLLAMA_MODEL") or "qwen3.5:9b"
        self.name = f"ollama:{self.model}"
        # Fail fast at construction so get_llm() can fall back cleanly, rather
        # than surfacing the error mid-question in front of the class.
        resp = requests.get(f"{self.host}/api/tags", timeout=5)
        resp.raise_for_status()
        available = {m.get("name", "") for m in resp.json().get("models", [])}
        if available and self.model not in available:
            raise RuntimeError(
                f"model {self.model!r} not pulled. Available: {sorted(available)}. "
                f"Run: ollama pull {self.model}"
            )

    def _payload(self, system: str, user: str, stream: bool) -> dict:
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": stream,
            "think": False,  # see gotcha #1 above
            "options": {
                "temperature": 0.2,   # factual lookup, not creative writing
                "num_ctx": 8192,      # must fit 6 retrieved passages + prompt
                "num_predict": 900,
            },
        }

    def stream(self, system: str, user: str) -> Iterator[str]:
        """Yield tokens as Ollama produces them.

        Ollama streams newline-delimited JSON objects, one per token-ish chunk.
        A malformed line is skipped rather than killing the whole response --
        a half-streamed answer is still useful to the reader.
        """
        with requests.post(
            f"{self.host}/api/chat",
            json=self._payload(system, user, stream=True),
            timeout=300,
            stream=True,
        ) as resp:
            resp.raise_for_status()
            produced = False
            thinking: list[str] = []
            for line in resp.iter_lines(decode_unicode=True):
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                except ValueError:
                    continue
                message = chunk.get("message") or {}
                piece = message.get("content") or ""
                if piece:
                    produced = True
                    yield piece
                elif message.get("thinking"):
                    thinking.append(message["thinking"])
                if chunk.get("done"):
                    break
            # Same salvage as generate(): a build that ignores think:false puts
            # the whole answer in `thinking`, and the UI would show "empty
            # response". Held back until the end so it is used only as a last
            # resort, never mixed into a real answer.
            if not produced and thinking:
                text = "".join(thinking).strip()
                if text:
                    yield text

    def generate(self, system: str, user: str) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "think": False,  # see gotcha #1 above
            "options": {
                "temperature": 0.2,   # factual lookup, not creative writing
                "num_ctx": 8192,      # must fit 6 retrieved passages + prompt
                "num_predict": 900,
            },
        }
        resp = requests.post(f"{self.host}/api/chat", json=payload, timeout=300)
        resp.raise_for_status()
        message = resp.json().get("message", {}) or {}
        content = (message.get("content") or "").strip()
        if not content:
            # Some builds ignore think:false; salvage the reasoning text rather
            # than showing the user a blank answer.
            content = (message.get("thinking") or "").strip()
        return content


def _ollama_available(host: str | None = None) -> bool:
    host = (host or os.getenv("OLLAMA_HOST") or "http://localhost:11434").rstrip("/")
    try:
        return requests.get(f"{host}/api/tags", timeout=2).status_code == 200
    except requests.RequestException:
        return False


def get_llm(name: str | None = None) -> LLM:
    """Factory with graceful degradation -- never raises, always returns an LLM."""
    name = (name or os.getenv("CITE_LLM") or "").lower().strip()

    if not name:
        # Prefer local Ollama: free, private, and always available offline.
        # Cloud providers are the fallback, extractive is the floor.
        if _ollama_available():
            name = "ollama"
        elif os.getenv("GEMINI_API_KEY"):
            name = "gemini"
        elif os.getenv("GROQ_API_KEY"):
            name = "groq"
        else:
            return ExtractiveLLM(fallback_reason="no LLM provider was reachable (is Ollama running?)")

    if name == "extractive":
        return ExtractiveLLM()

    try:
        if name == "gemini":
            return GeminiLLM()
        if name == "groq":
            return GroqLLM()
        if name == "ollama":
            return OllamaLLM()
    except Exception as exc:
        # Missing package, missing key, unreachable host -- all degrade to
        # extractive rather than taking the app down.
        log.warning("LLM provider %r unavailable (%s); falling back to extractive", name, exc)
        return ExtractiveLLM(fallback_reason=f"LLM provider {name!r} unavailable ({type(exc).__name__})")

    log.warning("unknown LLM provider %r; falling back to extractive", name)
    return ExtractiveLLM(fallback_reason=f"unknown LLM provider {name!r}")
