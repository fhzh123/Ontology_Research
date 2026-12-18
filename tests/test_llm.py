"""Unit tests for kms.llm (fast mode, cache keys, byte-identical legacy requests)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import anthropic
import httpx2
import openai
import pytest
from pydantic import BaseModel

from kms.config import Settings
from kms.llm import LLMClient, OfflineCacheMiss


class _SampleOut(BaseModel):
    answer: str
    score: int


def _make_settings(tmp_path: Path, provider: str = "anthropic", model: str = "claude-sonnet-5-5") -> Settings:
    return Settings(
        provider=provider,
        model=model,
        vision_model=model,
        pdf_dir=tmp_path,
        out_dir=tmp_path / "out",
        cache_dir=tmp_path / "cache",
    )


def _legacy_key(*parts: str) -> str:
    """Exact pre-v2 cache key calculation."""
    return hashlib.sha256("\x1e".join(parts).encode()).hexdigest()


def _legacy_json_sys(system: str, model: type[BaseModel]) -> str:
    schema = json.dumps(model.model_json_schema(), ensure_ascii=False)
    return (
        f"{system}\n\nReturn ONLY one JSON object (no prose, no code fences) that validates against this JSON Schema:\n{schema}"
    )


def test_cache_key_byte_identical_when_fast_false(tmp_path):
    s = _make_settings(tmp_path, provider="offline", model="claude-sonnet-5-5")
    llm = LLMClient(s)

    system = "시스템 프롬프트"
    user = "정규장 시작 시각은?"

    # Pre-seed cache at exact legacy paths (as v1 wrote them)
    legacy_txt_key = _legacy_key("text", s.model, system, user)
    txt_cache = s.cache_dir / legacy_txt_key[:2] / f"{legacy_txt_key}.json"
    txt_cache.parent.mkdir(parents=True, exist_ok=True)
    txt_cache.write_text(json.dumps({"out": "09:00"}, ensure_ascii=False))

    legacy_sys = _legacy_json_sys(system, _SampleOut)
    legacy_json_key = _legacy_key("json", s.model, legacy_sys, user)
    json_cache = s.cache_dir / legacy_json_key[:2] / f"{legacy_json_key}.json"
    json_cache.parent.mkdir(parents=True, exist_ok=True)
    json_cache.write_text(json.dumps({"out": '{"answer":"09:00","score":1}'}, ensure_ascii=False))

    # Default (omitted fast) and explicit fast=False hit the exact legacy cache entries
    assert llm.complete_text(system, user) == "09:00"
    assert llm.complete_text(system, user, fast=False) == "09:00"
    res1 = llm.complete_json(system, user, _SampleOut)
    res2 = llm.complete_json(system, user, _SampleOut, fast=False)
    assert res1 == _SampleOut(answer="09:00", score=1)
    assert res2 == _SampleOut(answer="09:00", score=1)
    assert llm.cache_hits == 4
    assert llm.calls == 0

    # fast=True appends "fast" to the key parts and therefore misses the legacy cache
    with pytest.raises(OfflineCacheMiss) as exc_txt:
        llm.complete_text(system, user, fast=True)
    assert str(exc_txt.value) == _legacy_key("text", s.model, system, user, "fast")

    with pytest.raises(OfflineCacheMiss) as exc_json:
        llm.complete_json(system, user, _SampleOut, fast=True)
    assert str(exc_json.value) == _legacy_key("json", s.model, legacy_sys, user, "fast")


def test_anthropic_request_bytes_identical_when_fast_false(tmp_path):
    """Prove serialized HTTP request body & headers for fast=False match the legacy SDK call byte-for-byte."""
    captured: list[httpx2.Request] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        captured.append(req)
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5-5",
                "content": [{"type": "text", "text": '{"answer":"ok","score":7}'}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 10, "output_tokens": 10},
            },
        )

    transport = httpx2.MockTransport(handler)
    system = "너는 KMS 답변기다."
    user = "KRX 정규장 시각"

    # 1) Legacy baseline call directly through Anthropic SDK (exact pre-v2 code path)
    legacy_client = anthropic.Anthropic(
        api_key="test-key",
        max_retries=6,
        http_client=httpx2.Client(transport=transport),
    )
    legacy_client.messages.create(
        model="claude-sonnet-5-5",
        max_tokens=4000,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": [{"type": "text", "text": user}]}],
    )
    legacy_json_sys = _legacy_json_sys(system, _SampleOut)
    legacy_client.messages.create(
        model="claude-sonnet-5-5",
        max_tokens=8000,
        system=[{"type": "text", "text": legacy_json_sys, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": [{"type": "text", "text": user}]}],
    )

    # 2) LLMClient with fast=False (default & explicit)
    llm_default = LLMClient(_make_settings(tmp_path / "d"))
    llm_default._client = anthropic.Anthropic(
        api_key="test-key",
        max_retries=6,
        http_client=httpx2.Client(transport=transport),
    )
    llm_default.complete_text(system, user)
    llm_default.complete_json(system, user, _SampleOut)

    llm_explicit = LLMClient(_make_settings(tmp_path / "e"))
    llm_explicit._client = anthropic.Anthropic(
        api_key="test-key",
        max_retries=6,
        http_client=httpx2.Client(transport=transport),
    )
    llm_explicit.complete_text(system, user, fast=False)
    llm_explicit.complete_json(system, user, _SampleOut, fast=False)

    assert len(captured) == 6
    legacy_txt_req, legacy_json_req = captured[0], captured[1]
    def_txt_req, def_json_req = captured[2], captured[3]
    exp_txt_req, exp_json_req = captured[4], captured[5]

    # Exact byte-for-byte request payload equality
    assert def_txt_req.content == legacy_txt_req.content
    assert exp_txt_req.content == legacy_txt_req.content
    assert def_json_req.content == legacy_json_req.content
    assert exp_json_req.content == legacy_json_req.content
    assert b"thinking" not in def_txt_req.content
    assert b"thinking" not in def_json_req.content

    # Identical URL, method, headers, and timeout extensions
    for cand, ref in ((def_txt_req, legacy_txt_req), (exp_txt_req, legacy_txt_req),
                      (def_json_req, legacy_json_req), (exp_json_req, legacy_json_req)):
        assert cand.method == ref.method
        assert str(cand.url) == str(ref.url)
        assert dict(cand.headers) == dict(ref.headers)
        assert cand.extensions.get("timeout") == ref.extensions.get("timeout")


def test_openai_request_bytes_identical_when_fast_false(tmp_path):
    """Prove serialized OpenAI HTTP request body & headers for fast=False match the legacy SDK call byte-for-byte."""
    captured: list[httpx2.Request] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        captured.append(req)
        return httpx2.Response(
            200,
            json={
                "id": "chatcmpl_1",
                "object": "chat.completion",
                "created": 1,
                "model": "gpt-5.1",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
            },
        )

    transport = httpx2.MockTransport(handler)
    system, user = "sys", "usr"

    legacy_client = openai.OpenAI(
        api_key="test-key",
        max_retries=6,
        http_client=httpx2.Client(transport=transport),
    )
    legacy_client.chat.completions.create(
        model="gpt-5.1",
        max_completion_tokens=4000,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": [{"type": "text", "text": user}]},
        ],
    )

    llm = LLMClient(_make_settings(tmp_path, provider="openai", model="gpt-5.1"))
    llm._client = openai.OpenAI(
        api_key="test-key",
        max_retries=6,
        http_client=httpx2.Client(transport=transport),
    )
    assert llm.complete_text(system, user, fast=False) == "ok"

    assert len(captured) == 2
    assert captured[1].content == captured[0].content
    assert str(captured[1].url) == str(captured[0].url)
    assert dict(captured[1].headers) == dict(captured[0].headers)


def test_fast_true_thinking_no_sdk_retry_no_json_retry_and_timeout(tmp_path):
    """fast=True sends thinking={'type':'between_tools'}, disables SDK & JSON retries, passes timeout, and uses 'fast' cache key."""
    reqs: list[httpx2.Request] = []
    mode = {"status": 200, "text": '{"answer":"빠른답","score":3}'}

    def handler(req: httpx2.Request) -> httpx2.Response:
        reqs.append(req)
        if mode["status"] != 200:
            return httpx2.Response(mode["status"], json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}})
        return httpx2.Response(
            200,
            json={
                "id": "msg_fast",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5-5",
                "content": [
                    {"type": "thinking", "thinking": "ignored", "signature": "sig"},
                    {"type": "text", "text": mode["text"]},
                ],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 5, "output_tokens": 5},
            },
        )

    llm = LLMClient(_make_settings(tmp_path))
    llm._client = anthropic.Anthropic(
        api_key="test-key",
        max_retries=6,
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
    )

    # 1) Normal fast=True JSON call: thinking={"type":"between_tools"} + timeout=2.6 + cached under "fast" key
    out = llm.complete_json("sys", "질문1", _SampleOut, retries=3, fast=True, timeout=2.6)
    assert out == _SampleOut(answer="빠른답", score=3)
    assert len(reqs) == 1
    body = json.loads(reqs[0].content.decode())
    assert body["thinking"] == {"type": "between_tools"}
    assert reqs[0].extensions["timeout"]["read"] == pytest.approx(2.6)

    expected_fast_key = _legacy_key("json", llm.s.model, _legacy_json_sys("sys", _SampleOut), "질문1", "fast")
    assert (llm.s.cache_dir / expected_fast_key[:2] / f"{expected_fast_key}.json").exists()

    # Re-calling fast=True hits cache; fast=False does NOT hit the fast cache entry
    assert llm.complete_json("sys", "질문1", _SampleOut, fast=True) == out
    assert len(reqs) == 1
    assert llm.cache_hits == 1

    # 2) JSON retry = 0 when fast=True (even if caller leaves retries=2 default)
    reqs.clear()
    mode["text"] = "not valid json"
    with pytest.raises(ValueError):
        llm.complete_json("sys", "질문_invalid_json", _SampleOut, retries=2, fast=True)
    assert len(reqs) == 1  # exactly 1 attempt, 0 JSON retries

    # 3) SDK retry = 0 when fast=True on retryable HTTP 500/529 (whereas base client has max_retries=6)
    reqs.clear()
    mode["status"] = 500
    with pytest.raises(anthropic.APIStatusError):
        llm.complete_text("sys", "질문_500", fast=True, timeout=1.5)
    assert len(reqs) == 1  # 0 SDK retries
    assert json.loads(reqs[0].content.decode())["thinking"] == {"type": "between_tools"}
    assert reqs[0].extensions["timeout"]["read"] == pytest.approx(1.5)
