# data/eval2

This folder holds only the EVAL2 aggregate outputs: `results.json`, `gate_tierA.json`, `dataset_manifest.json`, the corpus manifest, and the concurrent-run backup of `results.json`.

The large artifacts live in Google Drive so the repository stays small:

**Google Drive folder:** https://drive.google.com/drive/folders/1o_nCNfJ5RhlOFZXF8gg6GU3-Z0fXcRS_

File: `eval2_artifacts_2026-12-19.zip` (about 1.0 MB, sha256 `3957739d5715b0b8c7dbe07e527721b397e42b5f1d7035a28f811b1e8d63e6b2`). It contains:

| Path | Contents |
|---|---|
| `eval2/frozen/` | Frozen 100-item dataset `eval_dataset_v2.jsonl`, manifest, G5 review queue, SHA256 (dataset sha256 `5cd1b223…baa1`) |
| `eval2/candidates.jsonl` | 500 OntoBench-Gen candidates |
| `eval2/qc_log.jsonl` | G1–G5 log for each candidate |
| `eval2/runs/` | v1 / v2 / rag answers, offline and online (`<system>_<regime>.jsonl`) |
| `eval2/judged/` | OntoJudge-v2 verdicts |
| `eval2/attribution.jsonl` | F0–F6 failure attribution |
| `eval2/concurrent_online_backup/` | First online run, with all three systems running at once |

To reproduce: unzip it into `out/` and run `python -m kms.eval_v2 report --out-dir out/eval2`.
