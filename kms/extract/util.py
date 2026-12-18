"""Shared text helpers for extraction/canonicalisation. Owner: Engineer_1."""
from __future__ import annotations

import re
import unicodedata


def slug(label: str) -> str:
    """Entity slug: lowercase, Hangul kept, whitespace→'_', punctuation dropped."""
    s = unicodedata.normalize("NFKC", label).strip().lower()
    s = re.sub(r"[\s/·・]+", "_", s)
    s = re.sub(r"[^0-9a-z가-힣_+\-]", "", s)
    return re.sub(r"_+", "_", s).strip("_") or "x"


def entity_id(class_id: str, label: str) -> str:
    return f"{class_id}:{slug(label)}"


def clean(text: str) -> str:
    """Strip markdown/decoration for use in labels."""
    s = re.sub(r"</?br\s*/?>", " ", text)
    s = re.sub(r"[*★☆▶▷◆◈■□●○·•※]+", " ", s)
    return re.sub(r"\s+", " ", s).strip(" -:：,;")
