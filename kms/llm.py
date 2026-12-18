"""Provider-agnostic LLM client with a disk cache. Owner: Manager.

    from kms.llm import get_llm, OfflineCacheMiss
    llm = get_llm()
    obj = llm.complete_json(system, user, MyPydanticModel)   # -> MyPydanticModel instance
    txt = llm.complete_text(system, user)
    txt = llm.ocr_image(png_bytes, hint="표는 마크다운 표로")  # vision OCR

Provider: KMS_LLM_PROVIDER=openai|anthropic|offline (auto from API keys).
offline: answers only from cache; a miss raises OfflineCacheMiss so callers can
fall back to rule-based logic. Every real call is cached by sha256 of its inputs,
so re-running the pipeline costs nothing.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
from pathlib import Path
from typing import Type, TypeVar

from pydantic import BaseModel, ValidationError

from .config import Settings, get_settings

T = TypeVar("T", bound=BaseModel)


class OfflineCacheMiss(RuntimeError):
    pass


class LLMClient:
    def __init__(self, settings: Settings | None = None):
        self.s = settings or get_settings()
        self.s.cache_dir.mkdir(parents=True, exist_ok=True)
        self._client = None
        self._lock = threading.Lock()
        self.calls = 0
        self.cache_hits = 0
        self.concurrency = int(os.getenv("KMS_CONCURRENCY") or 8)

    # ───────── public ─────────
    @property
    def offline(self) -> bool:
        return self.s.provider == "offline"

    def complete_text(
        self,
        system: str,
        user: str,
        max_tokens: int = 4000,
        *,
        fast: bool = False,
        timeout: float | None = None,
    ) -> str:
        key_parts = ("text", self.s.model, system, user) + (("fast",) if fast else ())
        key = self._key(*key_parts)
        return self._cached(key, lambda: self._call(system, [self._txt(user)], max_tokens, fast=fast, timeout=timeout))

    def complete_json(
        self,
        system: str,
        user: str,
        model: Type[T],
        max_tokens: int = 8000,
        retries: int = 2,
        *,
        fast: bool = False,
        timeout: float | None = None,
    ) -> T:
        schema = json.dumps(model.model_json_schema(), ensure_ascii=False)
        sys = (
            f"{system}\n\nReturn ONLY one JSON object (no prose, no code fences) that validates against this JSON Schema:\n{schema}"
        )
        key_suffix = ("fast",) if fast else ()
        key = self._key("json", self.s.model, sys, user, *key_suffix)
        eff_retries = 0 if fast else retries
        last_err = None
        for attempt in range(eff_retries + 1):
            prompt = user if attempt == 0 else f"{user}\n\nYour previous output was invalid: {last_err}. Return valid JSON only."
            k = key if attempt == 0 else self._key("json", self.s.model, sys, prompt, *key_suffix)
            raw = self._cached(k, lambda: self._call(sys, [self._txt(prompt)], max_tokens, fast=fast, timeout=timeout))
            try:
                return model.model_validate(_parse_json(raw))
            except (ValidationError, ValueError) as e:
                last_err = str(e)[:500]
                self._cache_path(k).unlink(missing_ok=True)
        raise ValueError(f"LLM JSON invalid after retries: {last_err}")

    def ocr_image(self, png: bytes, hint: str = "") -> str:
        system = (
            "You transcribe Korean securities-training slides/scans. Output the full text faithfully in reading order. "
            "Render tables as GitHub markdown tables. Do not summarize or add commentary. " + hint
        )
        digest = hashlib.sha256(png).hexdigest()
        key = self._key("ocr", self.s.vision_model, system, digest)
        return self._cached(key, lambda: self._call(system, [self._img(png), self._txt("Transcribe this page.")], 6000,
                                                    model=self.s.vision_model))

    # ───────── internals ─────────
    def _key(self, *parts: str) -> str:
        # provider is not part of the key: offline mode with the same KMS_LLM_MODEL replays the cache
        return hashlib.sha256("\x1e".join(parts).encode()).hexdigest()

    def _cache_path(self, key: str) -> Path:
        return self.s.cache_dir / key[:2] / f"{key}.json"

    def _cached(self, key: str, fn) -> str:
        p = self._cache_path(key)
        if p.exists():
            with self._lock:
                self.cache_hits += 1
            return json.loads(p.read_text())["out"]
        if self.offline:
            raise OfflineCacheMiss(key)
        out = fn()
        with self._lock:
            self.calls += 1
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(f".{threading.get_ident()}.tmp")  # atomic: parallel writers never leave half files
        tmp.write_text(json.dumps({"out": out}, ensure_ascii=False))
        tmp.replace(p)
        return out

    def _sdk(self, factory):
        with self._lock:
            if self._client is None:
                self._client = factory()
            return self._client

    def _txt(self, t: str) -> dict:
        return {"type": "text", "text": t}

    def _img(self, png: bytes) -> dict:
        return {"type": "image", "png_b64": base64.b64encode(png).decode()}

    def _call(
        self,
        system: str,
        parts: list[dict],
        max_tokens: int,
        model: str | None = None,
        *,
        fast: bool = False,
        timeout: float | None = None,
    ) -> str:
        model = model or self.s.model
        if self.s.provider == "anthropic":
            import anthropic

            client = self._sdk(lambda: anthropic.Anthropic(max_retries=6))
            if fast or timeout is not None:
                opts: dict = {}
                if fast:
                    opts["max_retries"] = 0
                if timeout is not None:
                    opts["timeout"] = timeout
                client = client.with_options(**opts)
            content = [
                {"type": "text", "text": p["text"]} if p["type"] == "text" else
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": p["png_b64"]}}
                for p in parts
            ]
            # system prompt (instructions + TBox + JSON schema) is identical across calls -> prompt cache
            sys_blocks = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
            kw: dict = {
                "model": model,
                "max_tokens": max_tokens,
                "system": sys_blocks,
                "messages": [{"role": "user", "content": content}],
            }
            if fast:
                kw["thinking"] = {"type": "between_tools"}
            if timeout is not None:
                kw["timeout"] = timeout
            r = client.messages.create(**kw)
            return "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        if self.s.provider == "openai":
            import openai

            client = self._sdk(lambda: openai.OpenAI(max_retries=6))
            if fast or timeout is not None:
                opts = {}
                if fast:
                    opts["max_retries"] = 0
                if timeout is not None:
                    opts["timeout"] = timeout
                client = client.with_options(**opts)
            content = [
                {"type": "text", "text": p["text"]} if p["type"] == "text" else
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{p['png_b64']}"}}
                for p in parts
            ]
            kw = {
                "model": model,
                "max_completion_tokens": max_tokens,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": content},
                ],
            }
            if timeout is not None:
                kw["timeout"] = timeout
            r = client.chat.completions.create(**kw)
            return r.choices[0].message.content or ""
        raise OfflineCacheMiss("offline provider")


def _parse_json(raw: str):
    raw = raw.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", raw, re.S)
    if m:
        raw = m.group(1).strip()
    start = min([i for i in (raw.find("{"), raw.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise ValueError("no JSON found")
    return json.loads(raw[start:raw.rstrip().rfind("}" if raw[start] == "{" else "]") + 1])


_llm: LLMClient | None = None


def get_llm() -> LLMClient:
    global _llm
    if _llm is None:
        _llm = LLMClient()
    return _llm
