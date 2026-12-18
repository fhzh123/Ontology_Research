"""Builds docs/architecture.html — the system/pipeline report — with live numbers from out/kms.db.
Owner: Manager.  Usage: python docs/build_report.py [db_path] [out_html]
"""
from __future__ import annotations

import html
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def q1(conn, sql, default=0):
    try:
        r = conn.execute(sql).fetchone()
        return r[0] if r and r[0] is not None else default
    except sqlite3.Error:
        return default


def qa(conn, sql):
    try:
        return conn.execute(sql).fetchall()
    except sqlite3.Error:
        return []


def collect(db: Path) -> dict:
    if not db.exists():
        return {"empty": True}
    c = sqlite3.connect(db)
    d = {
        "docs": q1(c, "select count(*) from document"),
        "pages": q1(c, "select sum(page_count) from document"),
        "chunks": q1(c, "select count(*) from chunk"),
        "ocr_chunks": q1(c, "select count(*) from chunk where source='ocr'"),
        "tables": q1(c, "select count(*) from chunk where kind='table'"),
        "classes": q1(c, "select count(*) from onto_class"),
        "induced_classes": q1(c, "select count(*) from onto_class where origin='induced'"),
        "props": q1(c, "select count(*) from onto_property"),
        "entities": q1(c, "select count(*) from entity"),
        "aliases": q1(c, "select count(*) from entity_alias"),
        "unresolved": q1(c, "select count(*) from unresolved_alias"),
        "claims": q1(c, "select count(*) from claim"),
        "prov": q1(c, "select count(*) from claim_provenance"),
        "verified": q1(c, "select count(*) from claim_provenance where verified=1"),
        "multi_src": q1(c, "select count(*) from claim where independent_sources>1"),
        "conflicts": q1(c, "select count(*) from conflict_queue"),
        "rejected": q1(c, "select count(*) from rejected_claim"),
        "coverage": q1(c, "select count(*) from coverage_statement"),
        "views": [r[0] for r in qa(c, "select name from sqlite_master where type='view' order by name")],
        "routes": dict(qa(c, "select route, count(*) from claim group by route")),
        "rej_reasons": dict(qa(c, "select reason, count(*) from rejected_claim group by reason")),
        "runs": qa(c, "select stage, status, stats_json from pipeline_run where run_id in (select max(run_id) from pipeline_run group by stage) order by stage"),
        "doc_rows": qa(c, """select d.doc_id, d.title, d.doc_type, d.page_count,
                 (select count(*) from chunk k where k.doc_id=d.doc_id),
                 (select count(distinct p.claim_id) from claim_provenance p where p.doc_id=d.doc_id)
                 from document d order by d.doc_id"""),
        "example": None,
    }
    ex = qa(c, """select e.label, p.label_ko, coalesce(o.label, cl.value_text), coalesce(cl.unit,''), cl.scope,
                  cl.claim_id, cl.route, pv.doc_id, k.page, pv.quote, pv.span_start, pv.span_end, k.chunk_id
                  from claim cl join entity e on e.entity_id=cl.subject_id
                  join onto_property p on p.prop_id=cl.prop_id
                  left join entity o on o.entity_id=cl.object_id
                  join claim_provenance pv on pv.claim_id=cl.claim_id and pv.role='PRIMARY'
                  join chunk k on k.chunk_id=pv.chunk_id
                  where cl.value_text is not null and cl.status='ACTIVE' and length(cl.value_text)<=12
                    and length(pv.quote) between 12 and 90
                  order by cl.independent_sources desc, length(pv.quote) limit 1""")
    if ex:
        d["example"] = dict(zip(["subj", "prop", "val", "unit", "scope", "claim_id", "route", "doc_id", "page", "quote",
                                 "s", "e", "chunk_id"], ex[0]))
    from_runs = qa(c, "select count(*) from pipeline_run")
    import os
    sys.path.insert(0, str(ROOT))
    from kms.config import get_settings
    st = get_settings()
    d["mode"] = f"{st.provider} · {st.model}" if st.provider != "offline" else "offline (규칙 기반 추출, LLM 미사용)"
    d["extractors"] = dict(qa(c, "select coalesce(extractor,'?'), count(*) from claim_provenance group by 1"))
    qa_row = qa(c, "select question, tier, answer from qa_log order by qa_id desc limit 1")
    d["qa"] = qa_row[0] if qa_row else None
    evp = ROOT / "out" / "eval" / "eval_result.json"
    d["eval"] = json.loads(evp.read_text()) if evp.exists() else None
    qp = ROOT / "out" / "quality.json"
    d["quality"] = json.loads(qp.read_text()) if qp.exists() else None
    return d


def esc(x) -> str:
    return html.escape(str(x if x is not None else "—"))


def n(x) -> str:
    return f"{x:,}" if isinstance(x, (int, float)) else esc(x)


def render(d: dict) -> str:
    empty = d.get("empty")
    g = (lambda k: n(d.get(k, "—"))) if not empty else (lambda k: "—")
    ex = (d.get("example") or {}) if not empty else {}
    ex_val = f"{ex.get('val','')}{ex.get('unit','')}" if ex else "09:00~15:30"
    trace = [
        ("PDF 원문", esc(ex.get("doc_id", "D01")) + f" · p.{esc(ex.get('page', 5))}",
         f"“{esc((ex.get('quote') or '정규시장 매매거래시간은 09:00~15:30')[:90])}”"),
        ("청크 · 스팬", esc(ex.get("chunk_id", "D01:p005:003")), f"문자 오프셋 [{esc(ex.get('s', 1204))}, {esc(ex.get('e', 1231))})"),
        ("후보 클레임", "규칙 추출" if str(d.get("mode","")).startswith("offline") else "LLM 구조화 추출", f"{esc(ex.get('subj', 'KRX 정규시장'))} · {esc(ex.get('prop', '거래시간'))}"),
        ("게이트키퍼", f"라우팅 {esc(ex.get('route', 'CORROBORATION'))}", "인용 왕복 검증 통과"),
        ("RDB 행", esc(ex.get("claim_id", "C3fa91c02d1")), f"claim + claim_provenance"),
        ("답변", "T1 온톨로지 사실", f"{esc(ex_val)} [출처 인용]"),
    ]
    trace_html = "".join(
        f'<li class="hop"><span class="hop-k">{k}</span><span class="hop-m">{m}</span><span class="hop-v">{v}</span></li>'
        for k, m, v in trace)

    routes = d.get("routes") or {}
    route_order = ["NEW", "CORROBORATION", "IDEMPOTENT_REPLAY", "SPECIFICITY_OVERRIDE", "SUPERSEDE", "CONFLICT"]
    route_desc = {
        "NEW": "처음 보는 사실", "CORROBORATION": "다른 문서가 같은 값을 지지 → 출처만 추가",
        "IDEMPOTENT_REPLAY": "같은 문서의 재적재 → 무시", "SPECIFICITY_OVERRIDE": "더 좁은 범위의 예외값",
        "SUPERSEDE": "더 최신 시행일의 값으로 승계", "CONFLICT": "단일값 속성에 다른 값 → 충돌 큐 격리"}
    tot = sum(routes.values()) or 1
    route_rows = "".join(
        f'<tr><td class="code">{r}</td><td>{route_desc[r]}</td><td class="num">{n(routes.get(r, 0))}</td>'
        f'<td><span class="bar {"warn" if r=="CONFLICT" else ""}" style="--w:{100*routes.get(r,0)/tot:.1f}%"></span></td></tr>'
        for r in route_order)

    doc_rows = "".join(
        f"<tr><td class='code'>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td class='num'>{n(r[3])}</td>"
        f"<td class='num'>{n(r[4])}</td><td class='num'>{n(r[5])}</td></tr>" for r in (d.get("doc_rows") or []))

    runs = "".join(
        f"<tr><td class='code'>{esc(s)}</td><td class='{ 'ok' if st=='OK' else 'bad'}'>{esc(st)}</td>"
        f"<td class='mono-s'>{esc((js or '')[:160])}</td></tr>" for s, st, js in (d.get("runs") or []))

    ev = d.get("eval") or {}
    pct = lambda x: f"{100*x:.0f}%" if isinstance(x, (int, float)) else "—"
    llm = ev.get("llm") or {}
    ev_line = (f"골든 역량질문 {n(ev.get('n', '—'))}문항 — LLM 채점 {n(llm.get('passed', '—'))}문항 정답 ({pct(llm.get('pass_rate'))}), "
               f"문자열 규칙 채점 {n(ev.get('passed', '—'))}문항 ({pct(ev.get('pass_rate'))}), "
               f"필수 키워드 포함률 {pct(ev.get('must_contain_rate'))}, 인용 정확도 {pct(ev.get('citation_accuracy'))}, "
               f"미수록 판별 {pct(ev.get('unknown_accuracy'))}") if ev else "골든 역량질문 평가는 <code>python -m kms.cli eval</code> 실행 후 채워집니다."
    views = ", ".join(f"<code>{esc(v)}</code>" for v in (d.get("views") or [])) or "빌드 후 생성"

    vals = dict(
        trace=trace_html, docs=g("docs"), pages=g("pages"), chunks=g("chunks"), ocr=g("ocr_chunks"), tables=g("tables"),
        classes=g("classes"), induced=g("induced_classes"), props=g("props"), entities=g("entities"), aliases=g("aliases"),
        unresolved=g("unresolved"), claims=g("claims"), prov=g("prov"), verified=g("verified"), multi=g("multi_src"),
        conflicts=g("conflicts"), rejected=g("rejected"), coverage=g("coverage"), route_rows=route_rows, doc_rows=doc_rows,
        runs=runs or "<tr><td colspan=3>아직 빌드 기록이 없습니다. <code>python -m kms.cli build</code>를 실행하세요.</td></tr>",
        ev_line=ev_line, views=views, mode=esc(d.get('mode', '—')),
        extractors=esc(', '.join(f'{k} {v:,}' for k, v in (d.get('extractors') or {}).items()) or '—'))
    out = TEMPLATE
    for k, v in vals.items():
        out = out.replace("{{" + k + "}}", str(v))
    return out


TEMPLATE = open(Path(__file__).with_name("report_template.html"), encoding="utf-8").read() if Path(__file__).with_name("report_template.html").exists() else ""


def main():
    db = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "out" / "kms.db"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "docs" / "architecture.html"
    out.write_text(render(collect(db)), encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
