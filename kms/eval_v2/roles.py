"""Model-family roles. The report requires: generator family != judge family, and the two
G1 verifiers from different families. Answering systems use Sonnet (same family as the
judge) -- this is disclosed in the report; it affects all three systems equally.

Override any role with env KMS_EVAL2_<ROLE>="provider:model", e.g. KMS_EVAL2_JUDGE=openai:gpt-5.1
"""
from __future__ import annotations

import os
from dataclasses import replace
from functools import lru_cache

from kms.config import get_settings
from kms.llm import LLMClient

ROLES: dict[str, tuple[str, str]] = {
    "generator": ("openai", "gpt-5.1"),             # writes candidate questions + answer records
    "verifier_a": ("anthropic", "claude-haiku-5-5"),  # G1 independent nugget derivation
    "verifier_b": ("openai", "gpt-4.1-mini"),         # G1, other family
    "judge": ("anthropic", "claude-sonnet-5-5"),      # OntoJudge-v2 L2/L3 NLI steps
    "reader": ("anthropic", "claude-haiku-5-5"),      # G4 SNI fixed reader (M0 / Oracle / ablation)
}


def role_spec(role: str) -> tuple[str, str]:
    env = (os.getenv(f"KMS_EVAL2_{role.upper()}") or "").strip()
    if env and ":" in env:
        p, m = env.split(":", 1)
        return p.strip(), m.strip()
    return ROLES[role]


@lru_cache(maxsize=None)
def get_role_llm(role: str) -> LLMClient:
    """Cached LLMClient for a role; shares the disk cache (keys include the model name)."""
    s = get_settings()
    provider, model = role_spec(role)
    if s.provider == "offline":      # replay the role's cache only (keys include the model)
        return LLMClient(replace(s, model=model))
    return LLMClient(replace(s, provider=provider, model=model))
