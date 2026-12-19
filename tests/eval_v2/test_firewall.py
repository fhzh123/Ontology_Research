import ast
import sqlite3
from pathlib import Path

import pytest

from kms.eval_v2.corpus import build_raw_corpus, open_corpus

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN = ("kms.v1", "kms.v2", "kms.store", "kms.ontology", "kms.extract", "kms.query", "kms.versions")


def _mini_kms(p: Path) -> Path:
    c = sqlite3.connect(p)
    c.executescript("""
    CREATE TABLE document(doc_id TEXT PRIMARY KEY, title TEXT);
    CREATE TABLE chunk(chunk_id TEXT PRIMARY KEY, doc_id TEXT, page INT, text TEXT);
    CREATE TABLE claim(claim_id TEXT, prop_id TEXT);
    INSERT INTO document VALUES('D01','t'); INSERT INTO chunk VALUES('D01:p001:001','D01',1,'hello');
    INSERT INTO claim VALUES('C1','x');""")
    c.commit(); c.close()
    return p


def test_raw_corpus_has_only_document_and_chunk(tmp_path):
    raw = tmp_path / "raw.db"
    man = build_raw_corpus(_mini_kms(tmp_path / "kms.db"), raw)
    assert man["chunks"] == 1
    tables = {r[0] for r in sqlite3.connect(raw).execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert tables == {"document", "chunk"}


def test_authorizer_denies_ontology_tables(tmp_path):
    kms = _mini_kms(tmp_path / "kms.db")
    conn = open_corpus(kms)          # even if pointed at a full KMS db, ontology tables are unreadable
    assert conn.execute("SELECT text FROM chunk").fetchone()[0] == "hello"
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("SELECT * FROM claim").fetchall()


@pytest.mark.parametrize("mod", ["generate.py", "qc.py"])
def test_generator_and_qc_do_not_import_the_systems(mod):
    p = ROOT / "kms" / "eval_v2" / mod
    if not p.exists():
        pytest.skip(f"{mod} not written yet")
    tree = ast.parse(p.read_text())
    names = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module] + \
            [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    bad = [n for n in names if n.startswith(FORBIDDEN)]
    assert not bad, f"{mod} imports system modules: {bad}"
