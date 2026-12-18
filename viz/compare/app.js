"use strict";

const data = JSON.parse(document.getElementById("comparison-data").textContent);
const records = value => value && typeof value === "object" && !Array.isArray(value) ? value : {};
const list = value => Array.isArray(value) ? value : [];
const ont = records(data.ontology.systems);
const rdb = records(data.rdb.systems);
const qa = records(data.qa.systems);
const qual = records(data.qualitative.systems);
const discovered = [...new Set([...Object.keys(ont), ...Object.keys(rdb), ...Object.keys(qa), ...Object.keys(qual)])];
const preferred = [...new Set([...list(data.ontology.system_order), "v1", "v2"])];
const systems = discovered.length
  ? [...preferred.filter(id => discovered.includes(id)), ...discovered.filter(id => !preferred.includes(id))]
  : ["v1", "v2"];
const colors = ["#c98a00", "#006e62", "#7c426d", "#755e3d", "#146783"];
const tones = new Map(systems.filter(id => id !== "v1" && id !== "v2").map((id, i) => [id, colors[i % colors.length]]));
const num = new Intl.NumberFormat("ko-KR", {maximumFractionDigits: 2});
const percentage = new Intl.NumberFormat("ko-KR", {style: "percent", maximumFractionDigits: 1});
const count = value => Number.isFinite(value) ? num.format(value) : "—";
const rate = value => Number.isFinite(value) ? percentage.format(value) : "—";
const time = value => Number.isFinite(value) ? num.format(value / 1000) + "초" : "—";
const typeNames = {lookup:"단일 조회", time:"시간", numeric:"수치", procedure:"절차", negative:"부정", compare:"비교", conflict:"충돌", unknown:"미수록"};
const statusNames = {OK:"답변", UNKNOWN:"미수록", PARTIAL:"부분 답변", CONFLICT:"충돌", TIMEOUT:"시간 초과", ERROR:"오류"};
const typeName = value => typeNames[value] ?? value ?? "유형 미기록";
const tone = id => id === "v1" ? "#1f5fbf" : id === "v2" ? "#d7263d" : tones.get(id) ?? colors[0];
const statusTone = status => status === "OK" ? "good" : status === "ERROR" || status === "CONFLICT" ? "bad" : "warn";
const systemName = id => ont[id]?.label ?? qa[id]?.label ?? qual[id]?.label ?? rdb[id]?.label ?? id;
const has = value => value != null && typeof value === "object" && Object.keys(value).length > 0;
const normalized = value => String(value ?? "").normalize("NFKC").toLocaleLowerCase("ko-KR");
const readPath = (data, path) => path.split(".").reduce((value, key) => value?.[key], data);
const by = (source, key) => new Map(list(source).map(row => [row[key], row]));
const union = lists => [...new Set(lists.flat())];

function el(tag, className = "", ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children.flat(Infinity).filter(child => child != null && typeof child !== "boolean"));
  return node;
}

function setTone(node, id) {
  node.style.setProperty("--system-color", tone(id));
  return node;
}

function systemLabel(id) {
  return setTone(el("span", "system", el("i"), systemName(id)), id);
}

const blank = () => el("p", "empty", "데이터 대기");
const dash = () => el("span", "value-missing", "데이터 대기");
const tag = (label, type = "") => el("span", "tag " + type, label);

function block(title, body, note) {
  return el("div", "cluster", el("h3", "", title), body, note && el("p", "note", note));
}

function fold(title, ...body) {
  return el("details", "fold", el("summary", "", title), el("div", "fold-content", body));
}

function scroll(...children) {
  const container = el("div", "scroll", children);
  container.tabIndex = 0;
  container.setAttribute("aria-label", "가로로 스크롤할 수 있는 비교 영역");
  return container;
}

function grid(draw) {
  const node = el("div", "system-grid", systems.map(draw));
  node.style.setProperty("--systems", systems.length);
  return node;
}

function table(columns, dataRows, options = {}) {
  const {comparison = false, style = "", rowHeaders = false} = options;
  const head = el("tr", "", columns.map((name, i) => {
    const cell = el("th", i === 0 && comparison ? "sticky" : "", name);
    cell.scope = "col";
    if (comparison && i > 0) setTone(cell, systems[i - 1]);
    return cell;
  }));
  const body = dataRows.map(rows => el("tr", "", rows.map((value, i) => {
    const cell = el(i === 0 && rowHeaders ? "th" : "td", i === 0 && comparison ? "sticky" : "", value);
    if (i === 0 && rowHeaders) cell.scope = "row";
    if (comparison && i > 0) setTone(cell, systems[i - 1]);
    return cell;
  })));
  const element = el("table", "table " + (comparison ? "comparison " : "table-narrow ") + style, el("thead", "", head), el("tbody", "", body));
  element.style.setProperty("--systems", systems.length);
  const container = el("div", "frame", element);
  container.tabIndex = 0;
  container.setAttribute("aria-label", "비교 표");
  return container;
}

function matrix(metrics, style = "") {
  return table(["지표", ...systems.map(systemLabel)], metrics.map(([label, value]) => [
    label, ...systems.map(id => value(id) ?? dash()),
  ]), {comparison: true, style, rowHeaders: true});
}

function scalar(value, formatter = count, detail) {
  return Number.isFinite(value) ? el("div", "", el("strong", "", formatter(value)),
    detail && el("small", "meta", detail)) : null;
}

function bar(value, id, max, label = count(value)) {
  if (!Number.isFinite(value)) return dash();
  const fill = setTone(el("i", "bar-fill"), id);
  fill.style.width = Math.max(0, Math.min(1, value / Math.max(max, Number.EPSILON))) * 100 + "%";
  const track = el("span", "bar-track", fill);
  track.setAttribute("aria-hidden", "true");
  return el("span", "mini-bar", track, el("strong", "", label));
}

function summaryFor(id) {
  const report = records(qa[id]);
  return records(report.summary ?? report);
}

function accuracy(id) {
  const s = summaryFor(id);
  const llm = s.llm ?? s.judge;
  const llmRate = llm?.accuracy ?? llm?.pass_rate ?? s.llm_accuracy;
  if (Number.isFinite(llmRate)) return [llmRate, llm?.correct ?? llm?.passed, llm?.graded ?? llm?.n ?? s.n, "LLM 채점"];
  return [s.rule?.pass_rate ?? s.accuracy ?? s.pass_rate, s.rule?.passed ?? s.correct ?? s.passed,
    s.n ?? s.total, s.rule || s.scoring === "rule" ? "규칙 채점" : null];
}

function accuracyCell(id) {
  const [value, passed, total, method] = accuracy(id);
  const detail = [Number.isFinite(passed) && Number.isFinite(total) ? count(passed) + " / " + count(total) : null, method].filter(Boolean).join(" · ");
  return overviewValue(id, value, rate, 1, detail);
}

function latency(id) {
  const s = summaryFor(id);
  return records(s.latency ?? s);
}

function latencyValue(id, key) {
  const result = latency(id);
  if (result.n === 0) return null;
  return result[key];
}

function tableSize(src, name) {
  if (!Array.isArray(src)) return records(src)[name];
  return src.find(row => row.name === name)?.rows;
}

function overviewValue(id, value, formatter, max, detail) {
  if (!Number.isFinite(value)) return null;
  const fill = setTone(el("i", "bar-fill"), id);
  fill.style.width = Math.max(0, Math.min(1, value / Math.max(max, Number.EPSILON))) * 100 + "%";
  const track = el("span", "bar-track metric-track", fill);
  track.setAttribute("aria-hidden", "true");
  return el("div", "", el("div", "metric-line", el("strong", "", formatter(value)), track),
    detail && el("small", "meta", detail));
}

function summary() {
  const output = document.getElementById("summary-body");
  document.getElementById("system-legend").append(...systems.map(systemLabel));
  if (![ont, rdb, qa].some(source => systems.some(id => has(source[id])))) return output.append(blank());
  const classes = id => ont[id]?.metrics?.class_count ?? tableSize(rdb[id]?.tables, "onto_class");
  const claims = id => ont[id]?.metrics?.claim_count ?? tableSize(rdb[id]?.tables, "claim");
  const ranked = (get, format) => {
    const max = Math.max(0, ...systems.map(id => get(id) ?? 0));
    return id => overviewValue(id, get(id), format, max);
  };
  output.append(matrix([
    ["정답률", accuracyCell],
    ["응답 p50", ranked(id => latencyValue(id, "p50_ms"), time)],
    ["응답 p95", ranked(id => latencyValue(id, "p95_ms"), time)],
    ["3초 이내", id => {
      const ls = latency(id);
      const total = summaryFor(id).n ?? ls.n;
      return overviewValue(id, latencyValue(id, "within_3s_rate"), rate, 1,
        Number.isFinite(ls.within_3s) && Number.isFinite(total) ? count(ls.within_3s) + " / " + count(total) : null);
    }],
    ["클래스", ranked(classes, count)],
    ["클레임", ranked(claims, count)],
  ], "summary"));
  const scopes = systems.flatMap(id => {
    const path = ont[id]?.db_path ?? rdb[id]?.db;
    if (typeof path !== "string") return [];
    const dir = path.split("/").at(-2);
    const label = dir === "v1_full" || dir === "v2_full" ? "전체 빌드"
      : dir === "v1" || dir === "v2" ? "시험 빌드" : null;
    return label ? [systemName(id) + " " + label] : [];
  });
  if (data.ontology.report_note) output.prepend(el("p", "report-notice", data.ontology.report_note));
  if (scopes.length) output.append(el("p", "note", "온톨로지·RDB 범위 · " + scopes.join(" / ")));
}

const originNames = {seed:"시드", upper:"상위", induced:"유도"};
function roots(report) {
  if (Array.isArray(report.class_tree)) return report.class_tree;
  const nodes = list(report.classes).map(node => ({...node, children: []}));
  const ids = by(nodes, "class_id");
  return nodes.filter(node => {
    const parent = ids.get(node.parent_id);
    if (!parent || node === parent) return true;
    parent.children.push(node);
    return false;
  });
}

function ontologyTree(report) {
  const rows = roots(report);
  if (!rows.length) return blank();
  function row(node, depth, seen) {
    if (typeof node !== "object" || seen.has(node.class_id)) return null;
    const name = node.label_ko ?? node.class_id;
    const line = el("span", "tree-line", el("span", "", name,
      node.origin && tag(originNames[node.origin] ?? node.origin, "origin")),
    el("span", "count", count(node.entity_count) + " · " + count(node.claim_count)));
    line.title = [node.class_id, node.rigidity, node.definition].filter(Boolean).join(" · ");
    const child = list(node.children);
    if (!child.length) return el("li", "", line);
    const visited = new Set(seen).add(node.class_id);
    const branch = el("details", "", el("summary", "", line), el("ul", "", child.map(item => row(item, depth + 1, visited))));
    branch.open = depth < 2;
    return el("li", "", branch);
  }
  return el("div", "tree-scroll", el("ul", "tree", rows.map(node => row(node, 0, new Set()))));
}

function ontology() {
  const output = document.getElementById("ontology-body");
  if (!systems.some(id => has(ont[id]))) return output.append(blank());
  output.append(scroll(grid(id => {
    const report = records(ont[id]);
    const props = list(report.properties);
    const approval = {AUTO:"자동 채택", APPROVED:"사람 승인", MANUAL:"사람 승인"}[report.approval];
    return setTone(el("article", "sheet system-panel", el("h3", "", systemLabel(id), approval && tag(approval, report.approval === "AUTO" ? "warn" : "good")),
      report.domain_hint && el("p", "meta", report.domain_hint),
      has(report) && el("p", "meta", "클래스별 엔티티 · 클레임"),
      ontologyTree(report),
      props.length > 0 && fold("속성 " + count(props.length) + "개", table(["속성", "도메인 → 범위", "사용"], props.map(prop =>
        [prop.label_ko ?? prop.prop_id, el("code", "", [prop.domain, prop.range].join(" → ")), count(prop.usage_count)])))), id);
  })));

  const alignment = records(data.ontology.alignment);
  const matches = list(alignment.by_source_class);
  if (matches.length) {
    const rows = matches.flatMap(item => list(item.top_targets).map((target, i) => [
      i === 0 ? el("div", "", item.source_label_ko ?? item.source_class, el("div", "meta", item.source_class)) : "",
      el("div", "", target.target_label_ko ?? target.target_class, el("div", "meta", target.target_class)),
      target.target_upper ?? "—", count(target.pair_count), bar(target.ratio, alignment.target_system, 1, rate(target.ratio)),
    ]));
    output.append(block("원문 구간으로 본 클래스 대응",
      table([systemName(alignment.source_system), systemName(alignment.target_system), "상위 클래스", "겹치는 쌍", "대응 비율"], rows, {style:"mapping"}),
      "같은 청크에서 원문 인용이 겹친 클레임 쌍을 기준으로 클래스별 상위 대응을 표시합니다."));
  } else {
    output.append(block("원문 구간으로 본 클래스 대응", blank()));
  }

  const analysis = records(data.ontology.analysis);
  if (analysis.summary || list(analysis.findings).length) {
    output.append(block("온톨로지 비교 소견", el("div", "sheet",
      el("p", "", analysis.summary), analysis.model && el("p", "meta", analysis.model),
      list(analysis.findings).map(finding => fold(finding.topic ?? finding.id,
        el("div", "inspection-list",
          finding.advantage && el("p", "", el("strong", "", "장점 "), finding.advantage),
          finding.weakness && el("p", "", el("strong", "", "약점 "), finding.weakness),
          finding.evidence_example && el("p", "", el("strong", "", "근거 "), finding.evidence_example)))))));
  }
}

function coverage() {
  const output = document.getElementById("coverage-body");
  if (!systems.some(id => has(ont[id]))) return output.append(blank());
  output.append(matrix([
    ["최대 깊이", "max_depth", count],
    ["평균 분기수", "avg_branching_factor", count],
    ["인스턴스 없는 클래스", "empty_class_ratio", rate],
    ["미사용 속성", "unused_property_ratio", rate],
    ["OntoClean 위반", "ontoclean_violations", count],
  ].map(([label, path, formatter]) => [label, id => scalar(ont[id]?.metrics?.[path], formatter)]), "structural"));
  const input = records(data.ontology.coverage);
  const pairs = Object.entries(records(input.overall));
  if (!pairs.length) return output.append(block("원문 구간 커버리지", blank()));
  const direction = (key, pair) => {
    const [source, target] = key.split("->");
    return [pair.source_system ?? source, pair.target_system ?? target];
  };
  const pairName = (key, row) => direction(key, row).map(systemName).join(" → ");
  const coverageRatio = (id, value, n, total) => Number.isFinite(value)
    ? el("div", "", bar(value, id, 1, rate(value)), Number.isFinite(total) && el("small", "meta", count(n) + " / " + count(total)))
    : dash();
  output.append(block("원문 구간 커버리지",
    table(["방향", "클레임", "인용 구간", "공유 청크의 클레임"], pairs.map(([key, row]) => {
      const [source] = direction(key, row);
      return [pairName(key, row),
        coverageRatio(source, row.claim_ratio, row.covered_claims, row.total_claims),
        coverageRatio(source, row.span_ratio, row.covered_spans, row.total_spans),
        coverageRatio(source, row.common_chunk_claim_ratio, row.common_chunk_covered_claims, row.common_chunk_total_claims)];
    }), {rowHeaders:true}),
    Number.isFinite(input.chunk_overlap?.shared_chunks) ? "공유 청크 " + count(input.chunk_overlap.shared_chunks) + "개" : null));
  const docs = list(input.by_document);
  if (docs.length) output.append(fold("문서별 커버리지", table(["문서", ...pairs.map(([key, row]) => pairName(key, row))],
    docs.map(doc => [doc.doc_id + " · " + (doc.title ?? ""), ...pairs.map(([key, row]) => {
      const item = doc.pairs?.[key];
      return coverageRatio(direction(key, row)[0], item?.claim_ratio, item?.covered_claims, item?.total_claims);
    })]), {rowHeaders:true})));
}

function distribution(title, source, labels = {}) {
  const keys = union(systems.map(id => Object.keys(records(source(id)))));
  if (!keys.length) return block(title, blank());
  return block(title, matrix(keys.map(key => {
    const max = Math.max(1, ...systems.map(id => source(id)?.[key] ?? 0));
    return [labels[key] ?? key, id => bar(source(id)?.[key], id, max)];
  })));
}

function cite(ref) {
  const locator = [ref.doc_id, ref.doc_title, ref.page != null ? ref.page + "쪽" : null].filter(Boolean).join(" · ");
  return el("blockquote", "quote", locator && el("cite", "", locator), ref.quote);
}

function storage() {
  const output = document.getElementById("rdb-body");
  if (!systems.some(id => has(rdb[id]))) return output.append(blank());
  const measures = [
    ["테이블", "tables", value => Array.isArray(value) ? value.length : undefined, count],
    ["시맨틱 뷰", "views", value => Array.isArray(value) ? value.length : undefined, count],
    ["검증된 출처", "provenance.verified_rate", null, rate],
    ["클레임 없는 엔티티", "entities.zero_claim_rate", null, rate],
    ["중복 의심 엔티티 그룹", "duplicate_suspects.count", null, count],
    ["열린 충돌 큐", "conflicts.open", null, count],
    ["기각 클레임", "rejections.total", null, count],
    ["기각률", "rejections.reject_rate", null, rate],
    ["미해결 별칭", "unresolved_aliases", null, count],
  ];
  output.append(matrix(measures.map(([label, path, transform, format]) => [label, id => {
    const value = readPath(rdb[id], path);
    return scalar(transform ? transform(value) : value, format);
  }])));
  output.append(distribution("클레임 상태", id => rdb[id]?.claim_status, {ACTIVE:"활성", CONFLICT:"충돌", SUPERSEDED:"대체됨"}),
    distribution("6분류 라우팅", id => rdb[id]?.routes, {NEW:"신규", IDEMPOTENT_REPLAY:"동일 문서 재처리", CORROBORATION:"교차 확인",
      SPECIFICITY_OVERRIDE:"세부 범위 우선", SUPERSEDE:"개정", CONFLICT:"충돌"}),
    distribution("기각 사유", id => rdb[id]?.rejections?.by_reason),
    distribution("엔티티당 클레임 수", id => Object.fromEntries(list(rdb[id]?.entities?.histogram).map(row => [row.bucket, row.n]))));

  const docRows = new Map(systems.map(id => [id, by(rdb[id]?.claims_per_doc, "doc_id")]));
  const docIds = union(systems.map(id => [...docRows.get(id).keys()])).sort();
  if (docIds.length) output.append(block("문서별 클레임",
    table(["문서", ...systems.map(systemLabel)], docIds.map(docId => {
      const title = systems.map(id => docRows.get(id).get(docId)?.title).find(Boolean);
      const max = Math.max(1, ...systems.map(id => docRows.get(id).get(docId)?.claims ?? 0));
      return [[docId, title].filter(Boolean).join(" · "), ...systems.map(id => bar(docRows.get(id).get(docId)?.claims, id, max))];
    }), {comparison:true, rowHeaders:true})));

  for (const [key, title] of [["tables", "테이블별 행 수"], ["views", "시맨틱 뷰별 행 수"]]) {
    const rows = new Map(systems.map(id => [id, by(rdb[id]?.[key], "name")]));
    const names = union(systems.map(id => [...rows.get(id).keys()])).sort();
    if (names.length) output.append(fold(title, table(["이름", ...systems.map(systemLabel)], names.map(name =>
      [el("code", "", name), ...systems.map(id => Number.isFinite(rows.get(id).get(name)?.rows) ? count(rows.get(id).get(name).rows) : dash())]),
    {comparison:true, rowHeaders:true})));
  }

  output.append(block("중복 의심 및 충돌 예시", scroll(grid(id => {
    const report = rdb[id];
    const duplicates = list(report?.duplicate_suspects?.examples);
    const conflicts = list(report?.conflicts?.examples);
    return setTone(el("article", "sheet system-panel", el("h3", "", systemLabel(id)),
      !has(report) && blank(), duplicates.length > 0 && fold("중복 의심 그룹 " + count(duplicates.length) + "개",
        el("div", "inspection-list", duplicates.map(group => el("p", "", el("strong", "", group.norm_label),
          el("span", "meta", " · " + list(group.entities).map(entity => entity.entity_id).join(", ")))))),
      conflicts.length > 0 && fold("충돌 사례 " + count(conflicts.length) + "개", conflicts.map(item =>
        fold([item.subject, item.property, item.scope].filter(Boolean).join(" · ") || "충돌 #" + item.conflict_id,
          item.reason && el("p", "meta", item.reason), [["기존", item.existing], ["유입", item.incoming]].map(([label, side]) => side &&
            el("div", "cluster", el("strong", "", label + " · ", side.value), cite(side)))))),
      has(report) && !duplicates.length && !conflicts.length && el("p", "meta", "제공된 예시가 없습니다.")), id);
  }))));
}

const qaItems = new Map(systems.map(id => [id, by(qa[id]?.items ?? summaryFor(id).items, "id")]));

function timingHistogram() {
  const labels = ["≤1초", "1–2초", "2–3초", "3–5초", "5–10초", ">10초"];
  const boundaries = [1000, 2000, 3000, 5000, 10000, Infinity];
  const observations = systems.map(id => {
    const bins = Array(labels.length).fill(0);
    let n = 0;
    for (const result of qaItems.get(id).values()) {
      if (!Number.isFinite(result.latency_ms) || result.latency_ms < 0) continue;
      bins[boundaries.findIndex(value => result.latency_ms <= value)]++;
      n++;
    }
    return {id, bins, n};
  }).filter(row => row.n);
  if (!observations.length) return blank();
  const max = Math.max(1, ...observations.flatMap(row => row.bins));
  const chart = el("div", "hist-grid", labels.map((label, i) =>
    el("div", "bin", el("div", "bins-bars", observations.map(({id, bins}) => {
      const fill = el("i");
      fill.style.height = bins[i] ? Math.max(3, bins[i] / max * 117) + "px" : "0";
      const bar = setTone(el("div", "hist-bar", el("span", "", count(bins[i])), fill), id);
      bar.setAttribute("aria-label", systemName(id) + " " + label + " " + count(bins[i]) + "문항");
      bar.title = bar.getAttribute("aria-label");
      return bar;
    })), el("span", "bin-label", label))));
  return el("div", "chart", scroll(chart), el("div", "system-n", observations.map(({id, n}) =>
    el("span", "", systemLabel(id), " · " + count(n) + "문항"))));
}

function quantitative() {
  const output = document.getElementById("quant-body");
  if (!systems.some(id => has(qa[id]))) return output.append(blank());
  output.append(matrix([
    ["평가 문항", id => scalar(summaryFor(id).n)],
    ["LLM 채점 정답률", id => scalar(summaryFor(id).llm?.pass_rate, rate)],
    ["규칙 채점 통과율", id => scalar(summaryFor(id).rule?.pass_rate ?? summaryFor(id).pass_rate, rate)],
    ["인용 정확도", id => scalar(summaryFor(id).rule?.citation_accuracy ?? summaryFor(id).citation_accuracy, rate)],
    ["문항당 평균 LLM 호출", id => scalar(summaryFor(id).llm_calls?.mean)],
    ["지연 측정 조건", id => qa[id]?.latency_mode === "cold" ? "응답 캐시 비움" : qa[id]?.latency_mode],
  ]));
  output.append(block("응답 시간 분포", timingHistogram(), "막대는 시간이 기록된 문항 수입니다. 점선은 3초 이내와 3초 초과를 구분합니다."));
  const types = union(systems.map(id => Object.entries(records(summaryFor(id).by_type)).filter(([, row]) => row.n > 0).map(([key]) => key)));
  if (types.length) output.append(block("유형별 정확도", table(["문항 유형", ...systems.map(systemLabel)], types.map(type =>
    [typeName(type), ...systems.map(id => {
      const row = summaryFor(id).by_type?.[type];
      if (!row?.n) return dash();
      const measured = Number.isFinite(row.llm_accuracy);
      const value = measured ? row.llm_accuracy : row.rule_pass_rate ?? row.pass_rate;
      if (!Number.isFinite(value)) return dash();
      const numerator = measured ? row.llm_correct : row.rule_passed ?? row.passed;
      const caption = [Number.isFinite(numerator) ? count(numerator) + " / " + count(row.n) : null,
        measured ? "LLM 채점" : "규칙 채점"].filter(Boolean).join(" · ");
      return el("div", "", bar(value, id, 1, rate(value)), el("small", "meta", caption));
    })]), {comparison:true, rowHeaders:true})));
  else output.append(block("유형별 정확도", blank()));
}

function citations(item) {
  const content = list(item.citations);
  if (content.length) return content.map(cite);
  const matched = list(item.citation_matched);
  if (matched.length) return el("p", "meta", "일치한 출처 · " + matched.map(pair => pair.join(" · ")).join(", "));
  return el("p", "meta", "기록된 인용 없음");
}

function answerCard(id, result, scores) {
  return setTone(el("article", "case-answer", el("header", "", systemLabel(id)),
    result ? el("div", "",
      el("p", "", result.answer ?? result.error ?? "답변 미기록"),
      citations(result),
      scores && el("p", "meta", "루브릭 합계 " + count(Object.values(scores).reduce((sum, value) => sum + value, 0)) + "점"))
      : blank()), id);
}

function qualitative() {
  const output = document.getElementById("qual-body");
  if (!systems.some(id => has(qual[id]))) return output.append(blank());
  const input = data.qualitative;
  const rubric = list(input.rubric);
  const wins = input.head_to_head?.wins;
  if (rubric.length) output.append(block("루브릭 평균",
    matrix(rubric.map(item => [item.label ?? item.key, id => {
      const value = qual[id]?.mean?.[item.key];
      return bar(value, id, item.max ?? 5, count(value) + " / " + count(item.max ?? 5));
    }])), "모든 항목은 5점이 가장 좋습니다. 근거 없는 내용 항목은 그런 문장이 없을수록 점수가 높습니다."));

  if (has(wins)) output.append(block("승·무·패",
    matrix([
      ["승", id => scalar(wins[id])],
      ["무", id => scalar(wins[id] == null ? null : input.head_to_head?.draws)],
      ["패", id => scalar(wins[id] == null || Object.keys(wins).length !== 2 ? null :
        Object.entries(wins).find(([other]) => other !== id)?.[1])],
    ]), input.judge_model && "채점 모델 · " + input.judge_model));

  const evalItems = by(input.items, "id");
  const cases = Object.entries(records(input.examples)).flatMap(([category, items]) =>
    list(items).map(item => ({...evalItems.get(item.id), ...item, winningSystem: item.winner ?? category.replace(/_better$/, "")})));
  if (!cases.length) return output.append(block("대표 문항", blank()));
  output.append(block("대표 문항", el("div", "stack", cases.map(item =>
    el("article", "case", el("header", "case-head", el("h3", "", item.question),
      el("div", "meta", item.id, item.winningSystem && [" · ", systemName(item.winningSystem), " 우세"])),
      item.reason && el("p", "verdict", item.reason),
      scroll(grid(id => answerCard(id, item.answers?.[id] ?? qaItems.get(id).get(item.id), item.scores?.[id]))))))));
}

function control(label, choices) {
  const node = el("select");
  for (const [value, title] of choices) {
    const option = el("option", "", title);
    option.value = value;
    node.append(option);
  }
  return {node, field: el("label", "", label, node)};
}

function button(label, onClick) {
  const node = el("button", "button", label);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

function answerCell(item) {
  if (!item) return dash();
  const status = item.error ? "ERROR" : item.status;
  return el("div", "",
    el("div", "answer-meta",
      status && tag(statusNames[status] ?? status, statusTone(status)),
      typeof item.llm_correct === "boolean" && tag(item.llm_correct ? "LLM 정답" : "LLM 오답", item.llm_correct ? "good" : "bad"),
      Number.isFinite(item.latency_ms) && el("strong", "", time(item.latency_ms)),
      item.tier && el("span", "meta", item.tier)),
    fold("답변 및 인용", el("p", "answer-preview", item.answer ?? item.error ?? "답변 미기록"), citations(item),
      item.llm_reason && el("p", "meta", "채점 · " + item.llm_reason)));
}

function questions() {
  const output = document.getElementById("questions-body");
  const ids = union(systems.map(id => [...qaItems.get(id).keys()])).filter(Boolean).sort((a, b) => a.localeCompare(b, "ko", {numeric:true}));
  if (!ids.length) return output.append(blank());
  const items = ids.map(id => {
    const responses = systems.map(name => qaItems.get(name).get(id));
    const primary = responses.find(Boolean);
    return {id, type:primary.type, question:primary.question, responses,
      search:normalized([id, primary.question, ...responses.map(item => item?.answer)].join(" "))};
  });
  const search = el("input");
  search.type = "search";
  search.placeholder = "문항 ID, 질문, 답변";
  const types = union([items.map(item => item.type).filter(Boolean)]);
  const statuses = union(items.map(item => item.responses.flatMap(row => row?.error ? ["ERROR"] : row?.status ? [row.status] : [])));
  const category = control("문항 유형", [["", "전체"], ...types.map(type => [type, typeName(type)])]);
  const status = control("응답 상태", [["", "전체"], ...statuses.map(value => [value, statusNames[value] ?? value])]);
  const system = control("상태 필터 대상", [["", "모든 시스템"], ...systems.map(id => [id, systemName(id)])]);
  const match = el("p", "meta");
  match.setAttribute("aria-live", "polite");
  const result = el("div");
  output.append(el("div", "toolbar", el("label", "", "문항 검색", search), category.field, status.field, system.field, match), result);
  let page = 0;
  const pageSize = 12;
  function draw() {
    const query = normalized(search.value).trim();
    const selected = systems.indexOf(system.node.value);
    const found = items.filter(item => (!category.node.value || item.type === category.node.value) && item.search.includes(query)
      && (!status.node.value || (selected < 0 ? item.responses : [item.responses[selected]])
        .some(row => (row?.error ? "ERROR" : row?.status) === status.node.value)));
    match.textContent = count(found.length) + " / " + count(items.length) + "문항";
    if (!found.length) return result.replaceChildren(el("p", "empty", "검색 조건에 맞는 문항이 없습니다."));
    const first = page * pageSize;
    const tableRows = found.slice(first, first + pageSize).map(row => [
      el("div", "", el("small", "meta", row.id + " · " + typeName(row.type)), el("span", "question-title", row.question)),
      ...row.responses.map(answerCell),
    ]);
    result.replaceChildren(table(["문항", ...systems.map(systemLabel)], tableRows, {comparison:true, rowHeaders:true, style:"question-table"}));
    const pages = Math.ceil(found.length / pageSize);
    if (pages > 1) {
      function move(delta) {
        page += delta;
        draw();
        result.querySelector(delta < 0 ? ".pager button:first-child:not(:disabled)" : ".pager button:last-child:not(:disabled)")?.focus();
      }
      const previous = button("이전", () => move(-1));
      const next = button("다음", () => move(1));
      previous.disabled = page === 0;
      next.disabled = page + 1 === pages;
      result.append(el("div", "pager", previous, count(page + 1) + " / " + count(pages), next));
    }
  }
  function filter() { page = 0; draw(); }
  search.addEventListener("input", filter);
  for (const entry of [category, status, system]) entry.node.addEventListener("change", filter);
  draw();
}

summary();
ontology();
coverage();
storage();
quantitative();
qualitative();
questions();
