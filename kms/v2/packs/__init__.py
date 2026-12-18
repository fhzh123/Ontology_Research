"""Domain packs: optional alias dictionaries / prompt hints. Default = no pack (domain-neutral). Owner: Engineer_1."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from importlib import import_module


@dataclass(frozen=True)
class Pack:
    name: str
    aliases: dict[str, list[str]] = field(default_factory=dict)      # canonical token -> surface forms
    whole_only: dict[str, list[str]] = field(default_factory=dict)   # forms applied only when whole label equals them
    domain_hint: str = ""


def get_pack(name: str | None = None) -> Pack | None:
    """None/'' → no pack. Name falls back to env KMS_PACK. Unknown name raises ValueError."""
    name = name if name is not None else os.environ.get("KMS_PACK", "")
    if not name or name == "none":
        return None
    try:
        return import_module(f"kms.v2.packs.{name}").PACK
    except ModuleNotFoundError as e:
        raise ValueError(f"unknown pack: {name}") from e
