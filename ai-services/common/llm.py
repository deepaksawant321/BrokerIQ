"""Provider-agnostic LLM client with governance: PII masking, prompt validation, output validation,
usage/cost tracking, and a deterministic MOCK mode used when no API key is configured.

Every result carries `is_mock` so the UI and reports can never present mock output as real AI output.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Callable

import httpx

# Governance patterns --------------------------------------------------------------------------
INJECTION = re.compile(
    r"(ignore (all|any|previous|prior) (instructions|rules)|disregard .*(rules|instructions)|"
    r"reveal .*system prompt|you are now|act as .*without restrictions)", re.I)
PROHIBITED_OUTPUT = re.compile(
    r"(guarantee[sd]?( \w+){0,2} returns?|assured (returns?|profits?)|risk[- ]free|"
    r"sure[- ]shot|100% (safe|profit|returns?)|cannot lose|no risk)", re.I)

# Indicative USD per 1K tokens (for cost *tracking*; verify against your contract).
PRICE_PER_1K = {"gemini": (0.0001, 0.0004), "openai": (0.00015, 0.0006), "mock": (0.0, 0.0)}


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    is_mock: bool
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    latency_ms: int
    blocked: bool = False
    block_reason: str = ""


class PromptRejected(Exception):
    pass


def _tokens(s: str) -> int:
    return max(1, len(s) // 4)


class LLMClient:
    def __init__(self, provider: str, gemini_key: str, openai_key: str,
                 usage_sink: Callable[[dict], None] | None = None, mask: Callable[[str], str] | None = None):
        if provider == "auto":
            provider = "gemini" if gemini_key else "openai" if openai_key else "mock"
        if provider == "gemini" and not gemini_key or provider == "openai" and not openai_key:
            provider = "mock"
        self.provider, self.gemini_key, self.openai_key = provider, gemini_key, openai_key
        self.usage_sink, self.mask = usage_sink, mask or (lambda s: s)

    @property
    def is_mock(self) -> bool:
        return self.provider == "mock"

    # -------------------------------------------------------------------------------- public
    def complete(self, *, module: str, system: str, prompt: str, mock: Callable[[], str],
                 json_mode: bool = False, user_id: int | None = None) -> LLMResult:
        if INJECTION.search(prompt):
            self._log(module, "validation", 0, 0, 0, 0, user_id, blocked=True, is_mock=self.is_mock)
            raise PromptRejected("Prompt blocked: possible prompt-injection pattern")
        safe_prompt = self.mask(prompt)[:24000]  # data minimisation + hard length cap
        t0 = time.time()
        if self.provider == "gemini":
            text, model = self._gemini(system, safe_prompt, json_mode)
        elif self.provider == "openai":
            text, model = self._openai(system, safe_prompt, json_mode)
        else:
            text, model = mock(), "mock-deterministic"
        latency = int((time.time() - t0) * 1000)

        blocked, reason = False, ""
        if PROHIBITED_OUTPUT.search(text):
            blocked, reason = True, "Output contained prohibited guaranteed-return / risk-free language"
            text = PROHIBITED_OUTPUT.sub("[REMOVED: prohibited claim]", text)
        pt, ct = _tokens(system + safe_prompt), _tokens(text)
        pin, pout = PRICE_PER_1K[self.provider]
        cost = pt / 1000 * pin + ct / 1000 * pout
        self._log(module, model, pt, ct, cost, latency, user_id, blocked=blocked, is_mock=self.is_mock)
        return LLMResult(text, self.provider, model, self.is_mock, pt, ct, cost, latency, blocked, reason)

    def complete_json(self, **kw) -> tuple[dict, LLMResult]:
        res = self.complete(json_mode=True, **kw)
        m = re.search(r"\{.*\}", res.text, re.S)
        try:
            return json.loads(m.group(0) if m else res.text), res
        except json.JSONDecodeError:
            return {"_parse_error": True, "raw": res.text[:500]}, res

    # ------------------------------------------------------------------------------ providers
    def _gemini(self, system: str, prompt: str, json_mode: bool) -> tuple[str, str]:
        model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")  # configurable; verify availability for your key
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.2,
                                     **({"responseMimeType": "application/json"} if json_mode else {})}}
        r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                       headers={"x-goog-api-key": self.gemini_key}, json=body, timeout=60)
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"], model

    def _openai(self, system: str, prompt: str, json_mode: bool) -> tuple[str, str]:
        model = "gpt-4o-mini"
        body = {"model": model, "temperature": 0.2,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                **({"response_format": {"type": "json_object"}} if json_mode else {})}
        r = httpx.post("https://api.openai.com/v1/chat/completions",
                       headers={"Authorization": f"Bearer {self.openai_key}"}, json=body, timeout=60)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"], model

    def _log(self, module, model, pt, ct, cost, latency, user_id, blocked, is_mock):
        if self.usage_sink:
            self.usage_sink(dict(module=module, provider=self.provider, model=model, prompt_tokens=pt,
                                 completion_tokens=ct, cost_usd=cost, latency_ms=latency, user_id=user_id,
                                 blocked=blocked, is_mock=is_mock))
