"use strict";

const snapshot = JSON.parse(document.getElementById("snapshot").textContent);
const isV2 = document.getElementById("version-badge").dataset.version === "v2";
const tableByName = new Map(Object.entries(snapshot.tables));
const rows = name => tableByName.get(name)?.rows ?? [];
const classes = rows("onto_class");
const entities = rows("entity");
const claims = rows("claim");
const documents = rows("document");
const chunks = rows("chunk");
const evidenceRows = rows("claim_provenance");
const conflicts = rows("conflict_queue");
const rejected = rows("rejected_claim");
const index = (items, key) => new Map(items.map(item => [item[key], item]));
function group(items, getKey) {
  const result = new Map();
  for (const item of items) {
    const key = getKey(item);
    if (!result.has(key)) result.set(key, []);
    result.get(key).push(item);
  }
  return result;
}
const classById = index(classes, "class_id");
const propertyById = index(rows("onto_property"), "prop_id");
const entityById = index(entities, "entity_id");
const docById = index(documents, "doc_id");
const chunkById = index(chunks, "chunk_id");
const claimById = index(claims, "claim_id");
const evidenceByClaim = group(evidenceRows, row => row.claim_id);
const evidenceByChunk = group(evidenceRows, row => row.chunk_id);
const chunksByDoc = group(chunks, row => row.doc_id);
const entitiesByClass = group(entities, row => row.class_id);
const aliasesByEntity = group(rows("entity_alias"), row => row.entity_id);
const claimsBySubject = group(claims, row => row.subject_id);
const claimsByObject = group(claims.filter(row => row.object_id), row => row.object_id);
const conflictsByClaim = group(conflicts, row => row.existing_claim_id);
const conflictChunk = row => asJSON(row.incoming_json)?.evidence?.chunk_id;
const conflictsByChunk = group(conflicts, conflictChunk);
const routeLabels = {
  NEW: "신규", IDEMPOTENT_REPLAY: "동일 문서 재처리", CORROBORATION: "교차 확인",
  SPECIFICITY_OVERRIDE: "세부 범위 우선", SUPERSEDE: "개정", CONFLICT: "충돌",
};
const reasonLabels = {
  FAIL_QUOTE_NOT_FOUND: "원문에서 인용 찾기 실패", FAIL_VALUE_NOT_IN_QUOTE: "인용에 값 없음",
  FAIL_SCHEMA: "온톨로지 제약 위반", FAIL_NO_ENTITY: "엔티티 미확정",
};
const headings = {
  overview: ["개요", "문서 적재부터 클레임 검증까지 확인합니다."],
  ontology: ["온톨로지", "클래스 계층과 TBox 속성의 연결을 확인합니다."],
  graph: ["지식 그래프", "엔티티의 이웃 관계와 각 사실의 원문을 탐색합니다."],
  rdb: ["RDB 탐색", "테이블·뷰의 행과 외래 키 관계를 확인합니다."],
  provenance: ["출처 추적", "문서에서 청크를 선택하고 클레임의 인용 위치를 확인합니다."],
  quality: ["충돌 및 품질", "충돌 후보, 검증 거부 사유, 미해결 별칭을 검토합니다."],
  qa: ["질의응답", "질문별 답변, 실행 SQL, 인용 및 평가 결과를 확인합니다."],
};
const content = document.getElementById("content");
const number = value => value == null ? "미기록" : Number(value).toLocaleString("ko-KR");
const percent = value => value == null ? "미집계"
  : Number(value).toLocaleString("ko-KR", {style: "percent", maximumFractionDigits: 1});
const norm = value => String(value ?? "").normalize("NFKC").toLocaleLowerCase("ko-KR");
const labelClass = id => classById.get(id)?.label_ko ?? id ?? "미지정";
const labelProperty = id => propertyById.get(id)?.label_ko ?? id;
const labelEntity = id => entityById.get(id)?.label ?? id;
const routeTone = route => ({CONFLICT: "bad", CORROBORATION: "good", SUPERSEDED: "warn"})[route] ?? "accent";
const statusTone = status => ({OPEN: "bad", RESOLVED: "good", OK: "good", UNKNOWN: "warn", PARTIAL: "warn", ACTIVE: "good"})[status] ?? routeTone(status);

function asJSON(value) {
  if (typeof value !== "string") return value;
  try { return JSON.parse(value); } catch { return null; }
}

function el(tag, className = "", ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children.flat().filter(child => child !== undefined && child !== null && child !== false));
  return node;
}

function button(text, action, className = "button") {
  const node = el("button", className, text);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}

function link(text, view, ...keys) {
  const node = el("a", "link", text);
  node.href = "#" + [view, ...keys].map(encodeURIComponent).join("/");
  return node;
}

function panel(title, ...children) {
  return el("section", "panel", el("h2", "section-title", title), children);
}

function pill(text, tone = "") {
  return el("span", "pill " + tone, text);
}

function empty(text) {
  return el("p", "empty", text);
}

function details(label, value) {
  const node = el("details", "details");
  node.append(el("summary", "", label), el("pre", "", typeof value === "string" ? value : JSON.stringify(value, null, 2)));
  return node;
}

function input(label, placeholder, onInput) {
  const control = el("input", "input");
  control.type = "search";
  control.placeholder = placeholder;
  control.setAttribute("aria-label", label);
  control.addEventListener("input", () => onInput(norm(control.value).trim()));
  return control;
}

function select(label, options, current, onChange) {
  const control = el("select", "input");
  control.setAttribute("aria-label", label);
  for (const [value, title] of options) {
    const option = el("option", "", title);
    option.value = value;
    control.append(option);
  }
  control.value = current;
  control.addEventListener("change", () => onChange(control.value));
  return control;
}

function gridTable(headers, body) {
  const table = el("table", "");
  const head = el("tr", "", headers.map(title => {
    const th = el("th", "", title);
    th.scope = "col";
    return th;
  }));
  const data = body.map(cells => el("tr", "", cells.map(cell => el("td", "", cell))));
  table.append(el("thead", "", head), el("tbody", "", data));
  return el("div", "table-wrap", table);
}

function paged(target, records, draw, options = {}) {
  const {size = 20, blank = "표시할 항목이 없습니다.", start = 0} = options;
  if (!records.length) {
    target.replaceChildren(empty(blank));
    return;
  }
  const pages = Math.ceil(records.length / size);
  let page = Math.max(0, Math.min(start, pages - 1));
  const render = () => {
    const move = step => {
      page += step;
      render();
      const choices = target.querySelectorAll(":scope > .pager button");
      const preferred = choices[step === 1 ? 1 : 0];
      if (preferred && !preferred.disabled) preferred.focus();
      else target.querySelector(":scope > .pager button:not(:disabled)")?.focus();
    };
    const previous = button("이전", () => move(-1));
    const next = button("다음", () => move(1));
    previous.disabled = page === 0;
    next.disabled = page + 1 === pages;
    const marker = el("span", "muted", number(page + 1) + " / " + number(pages) + " 페이지 · " + number(records.length) + "건");
    marker.setAttribute("aria-live", "polite");
    target.replaceChildren(draw(records.slice(page * size, (page + 1) * size)));
    if (pages > 1) target.append(el("div", "pager", previous, marker, next));
  };
  render();
}

function route(locationHash = location.hash) {
  let parts;
  try { parts = locationHash.slice(1).split("/").map(decodeURIComponent); }
  catch { parts = []; }
  const [view, ...keys] = parts;
  return Object.hasOwn(headings, view) ? [view, ...keys] : ["overview"];
}

function renderPage() {
  const [view, ...keys] = route();
  const current = document.querySelector("#navigation a[aria-current]")?.hash;
  const handlers = {overview, ontology, graph, rdb, provenance, quality, qa};
  const [title, description] = headings[view];
  document.title = title + " · 온톨로지 검증 탐색기";
  document.getElementById("page-title").textContent = title;
  document.getElementById("page-description").textContent = description;
  for (const item of document.querySelectorAll("#navigation a")) {
    if (item.hash === "#" + view) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  content.replaceChildren();
  handlers[view](...keys);
  if (current && current !== "#" + view) {
    window.scrollTo(0, 0);
    document.getElementById("workspace").focus({preventScroll: true});
  }
}

function claimValue(claim) {
  if (claim.object_id) return labelEntity(claim.object_id);
  const raw = claim.value_text ?? claim.value_num;
  if (raw == null) return "값 미기록";
  return claim.unit && !String(raw).trim().endsWith(claim.unit) ? raw + " " + claim.unit : String(raw);
}

function claimLabel(claim) {
  return [labelEntity(claim.subject_id), labelProperty(claim.prop_id), claimValue(claim)].join(" · ");
}

function sourceLink(chunkId, claimId, title, ...target) {
  const chunk = chunkById.get(chunkId);
  if (!chunk) return el("span", "muted", title ?? chunkId ?? "출처 미기록");
  return link(title ?? (chunk.doc_id + " · " + chunk.page + "쪽"), "provenance", chunk.doc_id, chunkId, claimId ?? "", ...target);
}

function quoteCard(source, claimId = source.claim_id, ...target) {
  const doc = docById.get(source.doc_id);
  const chunk = chunkById.get(source.chunk_id);
  const page = source.page ?? chunk?.page;
  const title = [source.doc_id, source.doc_title ?? doc?.title, page != null ? page + "쪽" : null].filter(Boolean).join(" · ");
  const tone = source.role === "CORROBORATION" ? " corroborated" : "";
  return el("blockquote", "quote" + tone,
    el("p", "", source.quote ?? "인용문 미기록"),
    el("footer", "", sourceLink(source.chunk_id, claimId, title || undefined, ...target),
      source.role === "CORROBORATION" && pill("교차 확인", "good"),
      source.verified === 0 && pill("검증 미완료", "warn")));
}

function claimCard(claim, compact = false) {
  const sources = evidenceByClaim.get(claim.claim_id) ?? [];
  const pending = (conflictsByClaim.get(claim.claim_id) ?? []).some(row => row.status === "OPEN");
  return el("article", "fact",
    el("div", "fact-heading", el("strong", "", claimLabel(claim)),
      pill(routeLabels[claim.route] ?? claim.route, routeTone(claim.route)),
      pending && pill("충돌 확인 필요", "bad"),
      claim.status !== "ACTIVE" && pill(claim.status, statusTone(claim.status))),
    el("p", "metadata", [claim.claim_id, claim.scope && "범위 " + claim.scope,
      claim.valid_from && "시작 " + claim.valid_from, claim.valid_to && "종료 (제외) " + claim.valid_to,
      sources.length > 0 && number(new Set(sources.map(source => source.doc_id)).size) + "개 출처",
    ].filter(Boolean).join(" · ")),
    claim.condition_text && el("p", "condition", "조건 · " + claim.condition_text),
    Boolean(claim.has_unmodeled_condition) && !claim.condition_text && pill("세부 조건 확인 필요", "warn"),
    !compact && (sources.length ? sources.map(source => quoteCard(source)) : empty("기록된 원문 인용이 없습니다.")));
}

function stageStats(stage) {
  const entry = rows("pipeline_run").findLast(row => row.stage === stage && row.status === "OK");
  return entry ? asJSON(entry.stats_json) : null;
}

function routeDistribution(logged) {
  if (logged) {
    return [Object.entries(routeLabels).map(([key, label]) => [label, logged[key] ?? 0]), "최근 완료된 게이트키퍼 실행"];
  }
  const stored = group(claims, row => row.route);
  const corroboration = evidenceRows.filter(row => row.role === "CORROBORATION").length;
  return [Object.entries(routeLabels).map(([key, label]) => [label,
    key === "IDEMPOTENT_REPLAY" ? null : key === "CONFLICT" ? conflicts.length
      : key === "CORROBORATION" ? corroboration : (stored.get(key)?.length ?? 0),
  ]), "저장된 클레임·교차 출처·충돌 후보 집계"];
}

function bars(entries) {
  const maximum = Math.max(1, ...entries.map(([, count]) => count ?? 0));
  return el("ul", "bars", entries.map(([label, count]) => {
    const track = el("span", "bar-track", el("span", "bar-fill"));
    track.firstElementChild.style.width = 100 * (count ?? 0) / maximum + "%";
    track.setAttribute("aria-hidden", "true");
    return el("li", "", el("span", "", label), track, el("strong", "numeric", number(count)));
  }));
}

function gateRows() {
  const verified = new Set(evidenceRows.filter(row => row.verified === 1).map(row => row.claim_id)).size;
  const openConflicts = conflicts.filter(row => row.status === "OPEN").length;
  const coverage = rows("coverage_statement");
  const unapproved = coverage.filter(row => row.is_exhaustive && !row.approved_by).length;
  const shacl = snapshot.quality?.shacl;
  const conforms = shacl?.conforms;
  const pitfalls = snapshot.quality?.pitfalls;
  const critical = Array.isArray(pitfalls) ? pitfalls.filter(item => item.severity === "critical")
    .reduce((total, item) => total + item.count, 0) : null;
  return [
    ["검증된 출처", !claims.length ? "미집계" : verified === claims.length ? "통과" : "검토",
      number(verified) + " / " + number(claims.length) + "개 클레임", !claims.length ? "" : verified === claims.length ? "good" : "warn"],
    ["미해결 충돌", openConflicts ? "검토" : claims.length ? "통과" : "미집계", number(openConflicts) + "건", openConflicts ? "bad" : claims.length ? "good" : ""],
    ["SHACL 검사", conforms === true ? "통과" : conforms === false ? "실패" : "미기록",
      shacl?.violations != null ? "위반 " + number(shacl.violations) + "건" : null,
      conforms === true ? "good" : conforms === false ? "bad" : ""],
    ["OOPS! 핵심 항목", critical == null ? "미기록" : critical ? "검토" : "통과",
      critical == null ? null : number(critical) + "건", critical == null ? "" : critical ? "warn" : "good"],
    ["완전성 승인", unapproved ? "검토" : coverage.length ? "통과" : "미집계",
      "미승인 완전 열거 " + number(unapproved) + "건", unapproved ? "warn" : coverage.length ? "good" : ""],
  ];
}

function qualityGates() {
  return el("ul", "gate-list", gateRows().map(([label, status, remark, tone]) => el("li", "",
    el("div", "", el("strong", "", label), remark && el("small", "", remark)), pill(status, tone))));
}

function overview() {
  const extraction = stageStats("3.extract");
  const gate = stageStats("5.gatekeeper");
  const [routing, routeSource] = routeDistribution(gate);
  const verified = new Set(evidenceRows.filter(row => row.verified === 1).map(row => row.claim_id)).size;
  const routed = gate ? routing.reduce((total, [, count]) => total + count, 0) : null;
  const stages = [
    ["수집 청크", chunks.length, "OCR " + number(chunks.filter(chunk => chunk.source === "ocr").length) + "개"],
    ["추출 후보", extraction?.candidates, "최근 완료된 추출 실행"],
    ["검증 통과", routed ?? verified, gate ? "라우팅에 도달한 후보" : "검증 출처가 있는 클레임"],
    ["라우팅 분류", routing.filter(([, count]) => count > 0).length, "기록으로 확인된 분류"],
    ["충돌 후보", conflicts.length, "미해결 " + number(conflicts.filter(row => row.status === "OPEN").length) + "건"],
  ];
  const pipeline = panel("파이프라인",
    el("ol", "pipeline", stages.map(([label, value, note]) => el("li", "",
      el("span", "", label), el("strong", "numeric", typeof value === "number" ? number(value) : "미기록"), el("small", "", note)))));
  const sourceDocs = group(evidenceRows, row => row.doc_id);
  const docCards = documents.map(doc => {
    const sourceChunks = chunksByDoc.get(doc.doc_id) ?? [];
    const counts = [
      ["쪽", doc.page_count], ["청크", sourceChunks.length], ["OCR", sourceChunks.filter(row => row.source === "ocr").length],
      ["클레임", new Set((sourceDocs.get(doc.doc_id) ?? []).map(source => source.claim_id)).size],
    ];
    const card = link("", "provenance", doc.doc_id);
    card.className = "document-card";
    card.append(el("div", "card-top", el("span", "doc-id", doc.doc_id), pill(doc.doc_type)),
      el("h3", "", doc.title), doc.topic && el("p", "muted", doc.topic),
      el("dl", "doc-counts", counts.map(([label, value]) => el("div", "", el("dt", "", label), el("dd", "numeric", number(value))))));
    return card;
  });
  content.append(pipeline, el("div", "overview-split",
    panel("라우팅 분포", bars(routing), el("p", "metadata", routeSource)),
    panel("품질 게이트", qualityGates(), link("충돌 및 품질 열기 →", "quality"))),
  panel("문서 " + number(documents.length) + "종", docCards.length ? el("div", "document-grid", docCards) : empty("적재된 문서가 없습니다.")));
}

function classTree(selected) {
  const ordered = isV2
    ? classes.filter(cls => cls.origin === "seed").concat(classes.filter(cls => cls.origin !== "seed"))
    : classes;
  const byParent = group(ordered, row => classById.has(row.parent_id) ? row.parent_id : null);
  const visited = new Set();
  function branch(cls, depth) {
    visited.add(cls.class_id);
    const item = link(cls.label_ko, "ontology", cls.class_id);
    if (cls.class_id === selected) item.setAttribute("aria-current", "true");
    const row = el("div", "tree-row", item, el("span", "muted numeric", number((entitiesByClass.get(cls.class_id) ?? []).length)));
    if (isV2) row.insertBefore(classLayer(cls), row.lastElementChild);
    row.style.setProperty("--depth", Math.min(depth, 12));
    const nested = (byParent.get(cls.class_id) ?? []).filter(child => !visited.has(child.class_id));
    return el("li", "", row, nested.length ? el("ul", "", nested.map(child => branch(child, depth + 1))) : null);
  }
  const parts = (byParent.get(null) ?? []).map(root => branch(root, 0));
  for (const cls of classes) if (!visited.has(cls.class_id)) parts.push(branch(cls, 0));
  return el("ul", isV2 ? "tree tree-v2" : "tree", parts);
}

function classLayer(cls) {
  return cls.origin === "seed" ? pill("상위", "accent")
    : cls.origin === "induced" ? pill("도메인", "good") : pill("구분 미기록");
}

function ontology(classId) {
  const current = classById.get(classId) ?? classes.find(cls => !cls.parent_id) ?? classes[0];
  const approval = isV2 ? stageStats("2.tbox")?.approval : null;
  const approvalBadge = approval === "AUTO" ? pill("자동 채택", "warn")
    : approval === "APPROVED" || approval === "MANUAL" ? pill("사람 승인", "good") : null;
  const inspector = current ? panel(current.label_ko,
    el("p", "metadata", current.class_id + " · " + current.origin),
    el("div", "inline", isV2 && classLayer(current), pill(current.rigidity, "accent"),
      current.parent_id && link(labelClass(current.parent_id), "ontology", current.parent_id)),
    el("p", "", current.definition ?? "클래스 정의가 기록되지 않았습니다."),
    el("h3", "", "인스턴스 " + number((entitiesByClass.get(current.class_id) ?? []).length)))
    : panel("클래스 상세", empty("클래스를 적재하면 정의와 인스턴스가 표시됩니다."));
  if (current) {
    const instances = el("div");
    inspector.append(instances);
    paged(instances, entitiesByClass.get(current.class_id) ?? [], items => el("ul", "simple-list",
      items.map(entity => el("li", "", link(entity.label, "graph", entity.entity_id), el("code", "", entity.entity_id)))),
    {size: 10, blank: "이 클래스의 직접 인스턴스가 없습니다."});
  }
  const relations = el("div");
  const props = [...propertyById.values()];
  function draw(onlySelected) {
    paged(relations, onlySelected ? props.filter(prop => prop.domain === current?.class_id || prop.range === current?.class_id) : props,
      items => el("div", "property-graph", items.map(prop => el("div", "property-edge",
        classById.has(prop.domain) ? link(labelClass(prop.domain), "ontology", prop.domain) : el("span", "muted", prop.domain ?? "미지정"),
        el("span", "arrow", "→"), el("div", "", el("strong", "", prop.label_ko), el("small", "", prop.prop_id),
          prop.definition && el("small", "", prop.definition), prop.functional && pill("함수형"), prop.transitive && pill("이행적")),
        el("span", "arrow", "→"), classById.has(prop.range) ? link(labelClass(prop.range), "ontology", prop.range) : el("code", "", prop.range)))),
      {size: 15, blank: "표시할 속성이 없습니다."});
  }
  const scope = select("속성 범위", [["all", "전체 클래스"], ["selected", "선택 클래스"]], "all", value => draw(value === "selected"));
  scope.disabled = !current;
  draw(false);
  const tree = panel(isV2 ? "상위 온톨로지 → 도메인 클래스" : "클래스 계층",
    approvalBadge && el("div", "inline tree-approval", approvalBadge),
    classes.length ? classTree(current?.class_id) : empty("적재된 클래스가 없습니다."),
    isV2 && classes.length > 0 && !classes.some(cls => cls.origin === "induced") && empty("적재된 도메인 클래스가 없습니다."));
  content.append(el("div", "split", tree, inspector),
    panel("속성 그래프", el("div", "toolbar", scope, el("span", "muted", "도메인 → 속성 → 범위")), relations));
}

window.addEventListener("DOMContentLoaded", () => {
  renderPage();
  window.addEventListener("hashchange", renderPage);
});
