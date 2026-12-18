function relationDiagram(name) {
  const connections = [];
  for (const [source, table] of tableByName) {
    const foreignKeys = group(table.foreignKeys, key => key.id);
    for (const keys of foreignKeys.values()) {
      const target = keys[0].table;
      if (source === name || target === name) connections.push({source, target, keys});
    }
  }
  const card = (table, fields) => el("div", "erd-table", link(table, "rdb", table), el("code", "", fields.join(", ")));
  return connections.length ? el("div", "erd", connections.map(({source, target, keys}) => el("div", "erd-edge",
    card(source, keys.map(key => key.from)), el("span", "arrow", "→"),
    card(target, keys.map(key => key.to ?? "PK"))))) : empty("이 항목에 연결된 외래 키가 없습니다.");
}

function rdb(requested) {
  const relations = [...tableByName];
  const name = tableByName.has(requested) ? requested : tableByName.has("claim") ? "claim" : relations[0]?.[0];
  const table = tableByName.get(name);
  if (!table) { content.append(panel("데이터베이스", empty("열 수 있는 테이블이나 뷰가 없습니다."))); return; }
  const list = (title, isView) => {
    const options = relations.filter(([, item]) => (item.type === "view") === isView);
    return el("div", "catalog-group", el("h3", "", title), options.length ? el("ul", "catalog",
      options.map(([key, value]) => {
        const item = link(key, "rdb", key);
        if (key === name) item.setAttribute("aria-current", "true");
        return el("li", "", item, el("span", "muted numeric", number(value.count)));
      })) : empty("등록된 항목이 없습니다."));
  };
  const preview = el("div");
  const columns = table.columns.map(col => col.name);
  const searchable = table.rows.map(row => norm(Object.values(row).join(" ")));
  function update(query = "") {
    paged(preview, table.rows.filter((row, i) => searchable[i].includes(query)), items =>
      gridTable(columns, items.map(row => columns.map(column => row[column] == null
        ? el("span", "muted", "NULL") : el("span", "cell", String(row[column]))))),
    {size: 15, blank: query ? "필터와 일치하는 행이 없습니다." : "저장된 행이 없습니다."});
  }
  update();
  const inspector = el("div", "stack",
    panel(name, el("div", "toolbar", input("행 필터", "모든 열에서 검색", update),
      pill((table.type === "view" ? "뷰" : "테이블") + " · " + number(table.count) + "행")),
      table.count > table.rows.length && el("p", "metadata", "스냅샷에 임베드된 " + number(table.rows.length) + "행에서 검색합니다."),
      preview),
    panel("ERD · 외래 키", relationDiagram(name),
      el("h3", "", "열 정의"),
      gridTable(["열", "자료형", "키"], table.columns.map(col => [el("code", "", col.name), col.type || "미지정", col.pk ? "PK " + col.pk : ""]))));
  content.append(el("div", "split rdb-split", panel("테이블 및 뷰", list("테이블", false), list("뷰", true)), inspector));
}

function spansFor(chunk, sources, focusedClaim, citation) {
  const chars = Array.from(chunk.text);
  const markSpans = [];
  function findQuote(quote) {
    if (!quote) return null;
    const found = chunk.text.indexOf(quote);
    if (found < 0) return null;
    const start = Array.from(chunk.text.slice(0, found)).length;
    return {start, end: start + Array.from(quote).length};
  }
  for (const row of sources) {
    if (!row.quote) continue;
    let start = row.span_start - chunk.char_start;
    let end = row.span_end - chunk.char_start;
    if (!Number.isInteger(start) || start < 0 || end <= start || chars.slice(start, end).join("") !== row.quote) {
      const match = findQuote(row.quote);
      if (!match) continue;
      ({start, end} = match);
    }
    const style = [row.role === "CORROBORATION" ? "cross" : "", row.claim_id === focusedClaim ? "chosen" : ""]
      .filter(Boolean).join(" ");
    markSpans.push({start, end, style});
  }
  for (const row of conflictsByChunk.get(chunk.chunk_id) ?? []) {
    const match = findQuote(asJSON(row.incoming_json)?.evidence?.quote);
    if (match) markSpans.push({...match, style: "conflicting"});
  }
  const hasRecordedCitation = sources.some(row => row.claim_id === focusedClaim && row.quote === citation?.quote);
  const chosen = hasRecordedCitation ? null : findQuote(citation?.quote);
  if (chosen) markSpans.push({...chosen, style: "chosen"});
  const boundaries = [...new Set([0, chars.length, ...markSpans.flatMap(span => [span.start, span.end])])].sort((a, b) => a - b);
  const text = el("div", "source-text");
  for (let i = 1; i < boundaries.length; i++) {
    const start = boundaries[i - 1];
    const end = boundaries[i];
    const fragment = chars.slice(start, end).join("");
    const mark = markSpans.filter(span => span.start <= start && span.end >= end);
    text.append(mark.length ? el("mark", [...new Set(mark.map(span => span.style))].join(" "), fragment) : fragment);
  }
  return text;
}

function provenance(docId, chunkId, claimId, qaId, citationIndex) {
  const doc = docById.get(docId) ?? documents[0];
  if (!doc) { content.append(panel("문서", empty("원문을 추적할 문서가 없습니다."))); return; }
  const docChunks = [...(chunksByDoc.get(doc.doc_id) ?? [])].sort((a, b) => a.page - b.page || a.seq - b.seq);
  const chunk = docChunks.find(item => item.chunk_id === chunkId) ?? docChunks[0];
  const picker = select("문서 선택", documents.map(item => [item.doc_id, item.doc_id + " · " + item.title]),
    doc.doc_id, value => { location.hash = "#provenance/" + encodeURIComponent(value); });
  const chunkList = el("div");
  function filterChunks(query = "") {
    const filtered = docChunks.filter(item => !query || norm([item.page, item.kind, item.chunk_id, item.section_path, item.text].join(" ")).includes(query));
    const selectedIndex = filtered.findIndex(item => item.chunk_id === chunk?.chunk_id);
    paged(chunkList, filtered, items => el("ul", "chunk-list", items.map(item => {
      const sources = evidenceByChunk.get(item.chunk_id) ?? [];
      const itemLink = link("", "provenance", doc.doc_id, item.chunk_id);
      if (item === chunk) itemLink.setAttribute("aria-current", "true");
      itemLink.append(el("span", "chunk-top", el("strong", "", item.page + "쪽"), el("span", "muted", item.kind),
        item.source === "ocr" && pill("OCR", "accent"), (conflictsByChunk.get(item.chunk_id) ?? []).length > 0 && pill("충돌", "bad")),
      el("span", "chunk-preview", item.text.trim().slice(0, 95)),
      el("small", "muted", number(new Set(sources.map(row => row.claim_id)).size) + "개 클레임"));
      return el("li", "", itemLink);
    })), {size: 10, start: Math.floor(Math.max(selectedIndex, 0) / 10), blank: "조건에 맞는 청크가 없습니다."});
  }
  filterChunks();
  const sourcePanel = panel("문서 및 청크", picker, el("p", "metadata", number(doc.page_count) + "쪽 · " + number(docChunks.length) + "개 청크"),
    input("청크 검색", "쪽 번호, 종류, 원문 검색", filterChunks), chunkList);
  if (!chunk) {
    content.append(el("div", "split", sourcePanel, panel("원문", empty("선택한 문서에 청크가 없습니다."))));
    return;
  }
  const sources = evidenceByChunk.get(chunk.chunk_id) ?? [];
  const qaRecord = qaId ? rows("qa_log").find(item => String(item.qa_id) === qaId) : null;
  const source = asJSON(qaRecord?.citations_json)?.[citationIndex];
  const citation = source?.chunk_id === chunk.chunk_id ? source : null;
  const relatedIds = [...new Set(sources.map(row => row.claim_id))].filter(id => claimById.has(id));
  relatedIds.sort((a, b) => Number(b === claimId) - Number(a === claimId));
  const section = asJSON(chunk.section_path);
  const incoming = conflictsByChunk.get(chunk.chunk_id) ?? [];
  const legend = sources.length || incoming.length || citation ? el("div", "inline",
    (relatedIds.includes(claimId) || citation) && pill("선택한 인용", "accent"),
    sources.some(row => row.role !== "CORROBORATION") && pill("기본 인용", "warn"),
    sources.some(row => row.role === "CORROBORATION") && pill("교차 확인", "good"),
    incoming.length > 0 && pill("충돌 후보 인용", "bad")) : null;
  const active = panel(doc.doc_id + " · " + chunk.page + "쪽",
    el("p", "metadata", [chunk.chunk_id, ...(Array.isArray(section) ? section : [])].join(" · ")),
    legend, spansFor(chunk, sources, claimId, citation));
  if (incoming.length) active.append(el("p", "metadata", link("충돌 후보 " + number(incoming.length) + "건 보기 →", "quality", String(incoming[0].conflict_id))));
  const cards = el("div");
  paged(cards, relatedIds, items => el("div", "", items.map(id => claimCard(claimById.get(id)))), {size: 12, blank: "이 청크에 연결된 적재 클레임이 없습니다."});
  content.append(el("div", "split provenance-split", sourcePanel,
    el("div", "stack", active, panel("연결된 클레임 " + number(relatedIds.length) + "건", cards))));
}

function conflictCard(record) {
  const candidate = asJSON(record.incoming_json);
  const previous = claimById.get(record.existing_claim_id);
  const source = chunkById.get(candidate?.evidence?.chunk_id);
  const subject = candidate?.subject?.canonical_label ?? candidate?.subject?.label;
  const value = candidate?.object?.canonical_label ?? candidate?.object?.label ?? candidate?.value_text ?? candidate?.value_num;
  const incoming = [subject, labelProperty(candidate?.prop_id), value].filter(part => part != null).join(" · ");
  return el("article", "fact conflict",
    el("div", "fact-heading", el("strong", "", "충돌 #" + record.conflict_id), pill(record.status, statusTone(record.status))),
    el("p", "", record.reason), el("p", "metadata", record.created_at),
    previous && el("div", "conflict-fact", el("h3", "", "기존 클레임"), claimCard(previous)),
    el("h3", "", "유입 후보"),
    incoming && el("p", "", incoming),
    candidate?.condition_text && el("p", "condition", "조건 · " + candidate.condition_text),
    candidate?.evidence && quoteCard({...candidate.evidence, doc_id: source?.doc_id}, ""),
    details("후보 데이터", candidate ?? record.incoming_json));
}

function reportMetrics(entries) {
  return el("dl", "report-metrics", entries.map(([label, value]) => el("div", "", el("dt", "", label), el("dd", "", value))));
}

function qualityReport(report) {
  const view = el("div");
  if (report.ontoqa) {
    const metrics = report.ontoqa;
    view.append(reportMetrics([
      ["관계 풍부도", percent(metrics.relationship_richness)],
      ["상속 풍부도", number(metrics.inheritance_richness)],
      ["속성 풍부도", number(metrics.attribute_richness)],
      ["인스턴스 보유 클래스", percent(metrics.class_population)],
    ]));
  }
  const severity = {critical: ["핵심", "bad"], important: ["중요", "warn"], minor: ["경미", ""]};
  const findings = report.pitfalls?.filter(item => item.count > 0) ?? [];
  const shacl = report.shacl?.results ?? [];
  if (findings.length) view.append(gridTable(["OOPS! 검사", "심각도", "발견 수", "대상"], findings.map(item =>
    [item.code + " · " + item.title, pill(...(severity[item.severity] ?? [item.severity])), number(item.count),
      details("대상 보기", (item.items ?? []).join("\n"))])));
  if (shacl.length) view.append(details("SHACL 위반·경고 상세", shacl));
  view.append(details("품질 보고서 전체 · OntoQA, OOPS!, SHACL", report));
  return view;
}

function quality(conflictId) {
  const queue = el("div");
  const ordered = [...conflicts].sort((a, b) => Number(String(b.conflict_id) === conflictId) - Number(String(a.conflict_id) === conflictId)
    || Number(b.status === "OPEN") - Number(a.status === "OPEN") || b.conflict_id - a.conflict_id);
  const updateConflicts = status => paged(queue, ordered.filter(row => !status || row.status === status),
    items => el("div", "", items.map(conflictCard)), {size: 8, blank: "표시할 충돌 후보가 없습니다."});
  updateConflicts("");
  const reasonCounts = [...group(rejected, row => row.reason)].sort((a, b) => b[1].length - a[1].length);
  const rejects = el("div");
  const filterRejected = reason => paged(rejects, rejected.filter(row => !reason || row.reason === reason),
    items => gridTable(["ID", "사유", "후보 및 원문"], items.map(row => {
      const parsed = asJSON(row.incoming_json);
      const chunkId = parsed?.evidence?.chunk_id;
      return [String(row.rejected_id), el("div", "", reasonLabels[row.reason] ?? row.reason, el("small", "metadata", row.reason)),
        el("div", "", chunkId && sourceLink(chunkId), details("후보 데이터", parsed ?? row.incoming_json))];
    })), {size: 12, blank: "표시할 검증 거부 항목이 없습니다."});
  filterRejected("");
  const aliases = el("div");
  const unresolved = rows("unresolved_alias");
  paged(aliases, unresolved, items => gridTable(["별칭", "후보 클래스", "최초 출처", "메모"], items.map(row =>
    [row.alias, row.candidate_class ? labelClass(row.candidate_class) : "미정", sourceLink(row.first_chunk_id), row.note ?? ""])),
  {size: 15, blank: "미해결 별칭이 없습니다."});
  const report = snapshot.quality;
  content.append(panel("품질 게이트", qualityGates()),
  panel("온톨로지 품질 보고서", report ? qualityReport(report) : empty("온톨로지 품질 보고서가 전달되지 않았습니다.")),
  panel("충돌 후보 " + number(conflicts.length) + "건", el("div", "toolbar", select("충돌 상태", [["", "전체 상태"], ["OPEN", "미해결"], ["RESOLVED", "해결됨"]],
    "", updateConflicts)), queue),
  panel("검증 거부 " + number(rejected.length) + "건", reasonCounts.length ? bars(reasonCounts.map(([reason, values]) => [reasonLabels[reason] ?? reason, values.length])) : null,
    reasonCounts.length > 0 && el("div", "toolbar", select("거부 사유", [["", "전체 사유"], ...reasonCounts.map(([reason]) => [reason, reasonLabels[reason] ?? reason])], "", filterRejected)), rejects),
  panel("미해결 별칭 " + number(unresolved.length) + "건", aliases));
}

function qaCard(record) {
  const trace = asJSON(record.trace_json);
  const citations = asJSON(record.citations_json);
  const status = trace?.status;
  return el("article", "fact",
    el("div", "fact-heading", el("h3", "", record.question),
      record.tier && pill(record.tier, "accent"), status && pill(status, statusTone(status))),
    el("p", "metadata", [record.created_at, "QA #" + record.qa_id].filter(Boolean).join(" · ")),
    el("p", "answer", record.answer ?? "답변 미기록"),
    record.sql ? details("실행 SQL", record.sql) : el("p", "metadata", "기록된 SQL 없음"),
    Array.isArray(citations) && citations.length
      ? citations.map((source, i) => quoteCard(source, source.claim_id, record.qa_id, i))
      : el("p", "metadata", "기록된 인용 없음"));
}

function evaluationReport(result) {
  if (!result) return empty("제공된 평가 결과가 없습니다.");
  const summary = result.summary ?? result;
  const view = el("div", "", reportMetrics([
    ["통과 문항", number(summary.passed) + " / " + number(summary.n ?? summary.total)],
    ["전체 통과율", percent(summary.pass_rate)],
    ["일반 문항 정확도", percent(summary.positive_accuracy)],
    ["미수록 문항 정확도", percent(summary.unknown_accuracy)],
    ["인용 정확도", percent(summary.citation_accuracy)],
  ]));
  const tiers = Object.entries(summary.tier_distribution ?? {});
  if (tiers.length) view.append(el("h3", "", "Tier 분포"), bars(tiers.map(([tier, count]) => [tier === "null" ? "미기록" : tier, count])));
  if (Array.isArray(result.items) && result.items.length) {
    const items = el("div");
    const update = filter => paged(items, result.items.filter(item => filter !== "failed" || !item.passed),
      entries => gridTable(["질문", "Tier", "결과", "인용 정확도", "응답 상세"], entries.map(item => [
        el("div", "", item.question, el("small", "metadata", [item.id, item.type].filter(Boolean).join(" · "))),
        item.tier ?? "미기록", item.passed ? pill("통과", "good") : pill("실패", "bad"),
        percent(item.citation_accuracy), details("응답 보기", item.error ?? item.answer ?? "답변 미기록"),
      ])), {size: 12, blank: "조건에 맞는 평가 문항이 없습니다."});
    view.append(el("div", "toolbar", select("평가 결과 필터", [["all", "전체 평가 문항"], ["failed", "실패 문항만"]], "all", update)), items);
    update("all");
  }
  view.append(details("전체 평가 결과", result));
  return view;
}

function qa() {
  const result = snapshot.evaluation;
  const logs = [...rows("qa_log")].reverse();
  const logBody = el("div");
  const toolbar = el("div", "toolbar");
  let tier = "";
  let query = "";
  function update() {
    const found = logs.filter(row => (!tier || row.tier === tier) && norm([row.question, row.answer, row.sql].join(" ")).includes(query));
    paged(logBody, found, items => el("div", "", items.map(qaCard)), {size: 12, blank: "조건에 맞는 질의응답 기록이 없습니다."});
  }
  toolbar.append(input("QA 검색", "질문, 답변, SQL 검색", value => { query = value; update(); }),
    select("질의 계층", [["", "전체 Tier"], ...[...new Set(logs.map(row => row.tier).filter(Boolean))].map(item => [item, item])],
      "", value => { tier = value; update(); }));
  update();
  content.append(panel("질의응답 기록 " + number(logs.length) + "건", toolbar, logBody),
    panel("역량 질문 평가", evaluationReport(result)));
}
