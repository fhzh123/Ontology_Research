-- KMS SQLite schema (contract v1). Owner: Manager. Change only via Manager.
-- Patterns from the research report, adapted to SQLite:
--   governance header (claim) + typed semantic views, span provenance (PROV-O style),
--   6-way ingest routing, LCWA coverage statements, closure table, conflict queue.
PRAGMA foreign_keys = ON;

-- ───────── Source plane ─────────
CREATE TABLE IF NOT EXISTS document (
  doc_id      TEXT PRIMARY KEY,          -- 'D01'..'D10' (number prefix of filename)
  title       TEXT NOT NULL,             -- filename without number/extension
  filename    TEXT NOT NULL,
  path        TEXT NOT NULL,
  doc_type    TEXT NOT NULL,             -- '교육자료' | '업무매뉴얼'
  topic       TEXT,                      -- e.g. '매매제도(KRX)'
  sha256      TEXT NOT NULL,
  page_count  INTEGER NOT NULL,
  ingested_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS chunk (
  chunk_id     TEXT PRIMARY KEY,         -- '{doc_id}:p{page:03d}:{seq:03d}'
  doc_id       TEXT NOT NULL REFERENCES document(doc_id),
  page         INTEGER NOT NULL,         -- 1-based
  seq          INTEGER NOT NULL,         -- order within page
  kind         TEXT NOT NULL,            -- heading|paragraph|table|list|ocr
  section_path TEXT NOT NULL DEFAULT '[]', -- JSON array of headings
  text         TEXT NOT NULL,
  char_start   INTEGER NOT NULL,         -- offset in document full text (pages joined by '\n\f\n')
  char_end     INTEGER NOT NULL,
  source       TEXT NOT NULL DEFAULT 'text' -- text|ocr
);
CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(chunk_id UNINDEXED, text, tokenize='trigram');

-- ───────── Ontology plane (TBox) ─────────
CREATE TABLE IF NOT EXISTS onto_class (
  class_id    TEXT PRIMARY KEY,          -- CamelCase, e.g. 'TradingSession'
  label_ko    TEXT NOT NULL,
  parent_id   TEXT REFERENCES onto_class(class_id),
  definition  TEXT,
  rigidity    TEXT NOT NULL DEFAULT 'rigid', -- OntoClean: rigid|anti-rigid|non-rigid
  origin      TEXT NOT NULL DEFAULT 'seed'   -- seed|induced
);

CREATE TABLE IF NOT EXISTS onto_property (
  prop_id     TEXT PRIMARY KEY,          -- camelCase, e.g. 'hasTradingHours'
  label_ko    TEXT NOT NULL,
  kind        TEXT NOT NULL,             -- object|datatype
  domain      TEXT REFERENCES onto_class(class_id),
  range       TEXT NOT NULL,             -- class_id or xsd:string|xsd:decimal|xsd:integer|xsd:time|xsd:date|xsd:boolean|xsd:duration
  transitive  INTEGER NOT NULL DEFAULT 0,
  functional  INTEGER NOT NULL DEFAULT 0, -- one value per subject+scope -> conflicts detectable
  definition  TEXT,
  origin      TEXT NOT NULL DEFAULT 'seed'
);

-- ───────── Instance plane (ABox) ─────────
CREATE TABLE IF NOT EXISTS entity (
  entity_id   TEXT PRIMARY KEY,          -- '{class_id}:{slug}' e.g. 'Exchange:krx'
  label       TEXT NOT NULL,             -- canonical Korean label
  class_id    TEXT NOT NULL REFERENCES onto_class(class_id),
  description TEXT
);
CREATE TABLE IF NOT EXISTS entity_alias (
  alias       TEXT NOT NULL,             -- normalized surface form
  entity_id   TEXT NOT NULL REFERENCES entity(entity_id),
  PRIMARY KEY (alias, entity_id)
);
CREATE TABLE IF NOT EXISTS unresolved_alias (
  alias TEXT PRIMARY KEY, candidate_class TEXT, first_chunk_id TEXT, note TEXT
);
-- transitive closure over partOf / subClassOf-of-entities (depth 0 = self)
CREATE TABLE IF NOT EXISTS entity_closure (
  ancestor_id TEXT NOT NULL REFERENCES entity(entity_id),
  descendant_id TEXT NOT NULL REFERENCES entity(entity_id),
  depth INTEGER NOT NULL,
  PRIMARY KEY (ancestor_id, descendant_id)
);

-- Governance header: one row per accepted fact
CREATE TABLE IF NOT EXISTS claim (
  claim_id     TEXT PRIMARY KEY,         -- 'C' + 10-hex of sha1(subject|prop|object/value|scope)
  subject_id   TEXT NOT NULL REFERENCES entity(entity_id),
  prop_id      TEXT NOT NULL REFERENCES onto_property(prop_id),
  object_id    TEXT REFERENCES entity(entity_id),  -- object properties
  value_text   TEXT,                     -- datatype properties: human-readable literal
  value_num    REAL,                     -- parsed numeric, if any
  unit         TEXT,                     -- '%','원','주','KST',...
  scope        TEXT NOT NULL DEFAULT '', -- normalized condition/qualifier key (e.g. '정규장', '매수')
  condition_text TEXT,                   -- residual natural-language condition ("단, ...")
  has_unmodeled_condition INTEGER NOT NULL DEFAULT 0,
  valid_from   TEXT, valid_to TEXT,      -- [from, to) ISO dates, NULL = open
  status       TEXT NOT NULL DEFAULT 'ACTIVE', -- ACTIVE|SUPERSEDED|CONFLICT
  route        TEXT NOT NULL,            -- NEW|IDEMPOTENT_REPLAY|CORROBORATION|SPECIFICITY_OVERRIDE|SUPERSEDE|CONFLICT
  confidence   REAL NOT NULL DEFAULT 0.5,
  independent_sources INTEGER NOT NULL DEFAULT 1,
  created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_claim_sp ON claim(subject_id, prop_id, scope);

-- PROV-O style provenance: every claim -> >=1 verified source span
CREATE TABLE IF NOT EXISTS claim_provenance (
  claim_id   TEXT NOT NULL REFERENCES claim(claim_id),
  chunk_id   TEXT NOT NULL REFERENCES chunk(chunk_id),
  doc_id     TEXT NOT NULL REFERENCES document(doc_id),
  role       TEXT NOT NULL,              -- PRIMARY|CORROBORATION
  quote      TEXT NOT NULL,              -- exact substring of chunk.text
  span_start INTEGER NOT NULL,           -- document-level char offsets of the quote
  span_end   INTEGER NOT NULL,
  verified   INTEGER NOT NULL DEFAULT 0, -- span round-trip check passed
  extractor  TEXT,                       -- 'llm:<model>' | 'rule'
  PRIMARY KEY (claim_id, chunk_id, quote)
);

CREATE TABLE IF NOT EXISTS conflict_queue (
  conflict_id  INTEGER PRIMARY KEY AUTOINCREMENT,
  existing_claim_id TEXT REFERENCES claim(claim_id),
  incoming_json TEXT NOT NULL,           -- the rejected/held candidate (ClaimCandidate JSON)
  reason       TEXT NOT NULL,
  status       TEXT NOT NULL DEFAULT 'OPEN', -- OPEN|RESOLVED
  created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS rejected_claim (
  rejected_id INTEGER PRIMARY KEY AUTOINCREMENT,
  incoming_json TEXT NOT NULL,
  reason TEXT NOT NULL                   -- FAIL_QUOTE_NOT_FOUND|FAIL_VALUE_NOT_IN_QUOTE|FAIL_SCHEMA|FAIL_NO_ENTITY
);

-- LCWA: "this list is complete" statements, need human approval to drive NOT_* answers
CREATE TABLE IF NOT EXISTS coverage_statement (
  coverage_id  INTEGER PRIMARY KEY AUTOINCREMENT,
  owner_id     TEXT NOT NULL REFERENCES entity(entity_id), -- list owner (e.g. Exchange:nxt)
  prop_id      TEXT NOT NULL REFERENCES onto_property(prop_id),
  scope        TEXT NOT NULL DEFAULT '',
  is_exhaustive INTEGER NOT NULL DEFAULT 0,
  evidence_chunk_id TEXT REFERENCES chunk(chunk_id),
  approved_by  TEXT                      -- NULL = not approved -> answers stay UNKNOWN
);

-- ───────── Ops ─────────
CREATE TABLE IF NOT EXISTS pipeline_run (
  run_id INTEGER PRIMARY KEY AUTOINCREMENT, stage TEXT NOT NULL, started_at TEXT, finished_at TEXT,
  status TEXT, stats_json TEXT
);
CREATE TABLE IF NOT EXISTS qa_log (
  qa_id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT NOT NULL, tier TEXT, sql TEXT,
  answer TEXT, citations_json TEXT, trace_json TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
