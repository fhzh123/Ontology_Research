"""Runtime config from env / .env. Owner: Manager."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    provider: str          # openai | anthropic | offline
    model: str
    vision_model: str
    pdf_dir: Path
    out_dir: Path
    cache_dir: Path

    @property
    def db_path(self) -> Path:
        return self.out_dir / "kms.db"


def _default_provider() -> str:
    explicit = os.getenv("KMS_LLM_PROVIDER")
    if explicit:
        return explicit
    if os.getenv("ANTHROPIC_API_KEY"):
        return "anthropic"
    if os.getenv("OPENAI_API_KEY"):
        return "openai"
    return "offline"


DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-5.1", "offline": "offline"}


def get_settings() -> Settings:
    provider = _default_provider()
    model = os.getenv("KMS_LLM_MODEL", DEFAULT_MODELS.get(provider, "offline"))
    return Settings(
        provider=provider,
        model=model,
        vision_model=os.getenv("KMS_VISION_MODEL", model),
        pdf_dir=Path(os.getenv("KMS_PDF_DIR", "/Users/selectstar/Github/Ontology_Research")),
        out_dir=Path(os.getenv("KMS_OUT_DIR", str(REPO_ROOT / "out"))),
        cache_dir=Path(os.getenv("KMS_CACHE_DIR", "/Users/selectstar/Github/Ontology_Research/.cache/llm")),  # shared by all worktrees
    )
