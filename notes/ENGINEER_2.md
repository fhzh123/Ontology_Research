# Engineer_2 (store) — DONE
- kms/store/{db,gatekeeper,closure,views,tier1}.py, tests/store (16 pass: `pytest tests/store`).
- connect() = autocommit (isolation_level=None); gatekeeper uses SAVEPOINT. Row factory sqlite3.Row.
- Routing: same claim_id (subject|prop|value|scope hash): same doc -> IDEMPOTENT_REPLAY (extra span row, no count), other doc -> CORROBORATION (+independent_sources).
  Same scope, different value: newer valid_from -> SUPERSEDE (old SUPERSEDED, valid_to set); functional -> CONFLICT (both claims status=CONFLICT, conflict_queue row); else NEW.
  Narrower non-empty scope vs '' or substring scope -> SPECIFICITY_OVERRIDE (both ACTIVE).
- Number check: every number in value_num/value_text must appear (as float) in quote. Unit-converted values (0.3 vs 30%) are rejected.
- Entity id = '{class}:{slug}' (slug = NFKC lower, non-word -> '_'); aliases NFKC+lower+collapse ws.
- closure: only prop 'partOf' (ACTIVE/CONFLICT claims); depth 0 self rows; cycle -> ValueError.
- views: v_fact, v_conflict, v_provenance, v_<snake_class> (includes subclasses; datatype+object cols; *_num for numeric). Call build_semantic_views after ingest.
- facts() inherits via entity_closure (run rebuild_closure first), inherited_from set.
