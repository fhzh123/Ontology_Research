"""Measure end-to-end latency of kms ask, split by stage. Uncached questions only."""
import sys, time, json
t_import = time.time()
sys.path.insert(0, "/Users/selectstar/Github/.worktrees/Ontology_Engineering-Manager")
from kms.store.db import connect
from kms.query import router
from kms.store import tier1
from kms.llm import get_llm
from kms.config import get_settings
t_import = time.time() - t_import

llm = get_llm()
log = []
orig_call = llm._call
def timed_call(system, parts, max_tokens, model=None):
    t = time.time(); out = orig_call(system, parts, max_tokens, model)
    log.append(("llm", round(time.time() - t, 2), len(system), len(out))); return out
llm._call = timed_call
for name in ["find_entities", "facts", "describe_schema"]:
    f = getattr(tier1, name)
    def wrap(*a, _f=f, _n=name, **k):
        t = time.time(); r = _f(*a, **k); log.append((_n, round(time.time() - t, 3))); return r
    setattr(tier1, name, wrap)
orig_ret = router.retrieve_chunks
def ret(*a, **k):
    t = time.time(); r = orig_ret(*a, **k); log.append(("retrieve_chunks", round(time.time() - t, 3))); return r
router.retrieve_chunks = ret

conn = connect(get_settings().db_path)
qs = sys.argv[1:]
print(f"import {t_import:.2f}s")
for q in qs:
    log.clear(); t = time.time()
    a = router.answer(conn, q, log=False)
    tot = time.time() - t
    print(f"\n{tot:5.1f}s  [{a.tier}/{a.status}] {q}")
    for e in log: print("   ", e)
