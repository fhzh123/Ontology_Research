import pytest

import kms.llm


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("KMS_LLM_PROVIDER", "offline")
    monkeypatch.delenv("KMS_PACK", raising=False)
    monkeypatch.setattr(kms.llm, "_llm", None)
    yield
    kms.llm._llm = None
