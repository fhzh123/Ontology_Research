"""Study 2 evaluation framework (research_docs/02_ontology_evaluation_dataset_pipeline).

Not to be confused with the v2 *system* (kms/v2). This package evaluates any system
(v1, v2, plain RAG, company system) on an ontology-blind, quality-gated dataset.

    corpus.py      raw_corpus.db (document+chunk only) + SQLite authorizer firewall   [Manager]
    roles.py       model-family roles (generator / verifiers / judge / reader)        [Manager]
    generate.py    OntoBench-Gen: anchors -> bridge graph -> A1..A8 candidates         [E7]
    qc.py          OntoBench-QC: G1..G5 -> eval_dataset_v2.jsonl                       [E3]
    schema.py      answer-record JSON Schema + validator                              [E8 Carbon]
    systems.py     adapters v1 / v2 / rag, Offline & Online runner                    [E5]
    judge.py       OntoJudge-v2 L1..L3                                                 [E2]
    attribute.py   F0..F6 waterfall                                                    [E2]
    quality_v2.py  Tier-A structural gate (LLM 0 calls)                               [E9 Grok]
    report.py      three HTML pages                                                    [E1]
    cli.py         python -m kms.eval_v2 <step>                                        [E8 Carbon]
See TASKS/EVAL2.md for the data contracts.
"""
