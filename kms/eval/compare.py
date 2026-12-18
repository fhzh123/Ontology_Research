"""Compare answer functions on the same golden questions. Owner: Engineer_5.

`compare({"v1": fn, "v2": fn, "company": fn})` runs each callable through
`run_eval` and writes `compare.json` plus `compare.html` under `out/eval/`.
Per-system score files go to `compare_<name>.json` so the comparison does
not overwrite `eval_result.json`.

`HttpAnswerer` posts the question to an internal HTTP endpoint and maps the
JSON body onto `Answer`. The URL and field names are caller configuration;
this module does not embed an endpoint. The client timeout is a transport
limit, not the 3 second SLA. SLA is the latency column on the scored item.

The regression gate freezes the 36 v1 questions whose LLM judge was correct.
`load_frozen_ids` prefers `out/v1_full/eval/eval_result.json` when that file
is present and otherwise reads the committed `frozen_v1_ids.json`. The gate
passes only when all 36 are present and `llm_correct` is true. A missing
judge bit is ungraded, which is not a pass. Rule `passed` is not the gate.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from html import escape
from pathlib import Path
from typing import Any, Callable, Optional

from kms.config import REPO_ROOT, get_settings
from kms.eval.run import run_eval
from kms.models import Answer, Citation

FROZEN_PATH = Path(__file__).resolve().parent / "frozen_v1_ids.json"
BASELINE_PATH = REPO_ROOT / "out" / "v1_full" / "eval" / "eval_result.json"
_NAME = re.compile(r"[^A-Za-z0-9_.-]+")


def compare(
    systems: dict[str, Callable[[str], Any]],
    conn=None,
    *,
    use_llm: bool = False,
) -> dict:
    """Score each system on the golden set and write a JSON + HTML table."""
    if not systems:
        raise ValueError("systems must be a non-empty dict of name → answer_fn")
    out_dir = get_settings().out_dir / "eval"
    out_dir.mkdir(parents=True, exist_ok=True)

    scored: dict[str, dict] = {}
    for name, fn in systems.items():
        dest = out_dir / f"compare_{_safe_name(name)}.json"
        scored[name] = run_eval(conn, fn, use_llm=use_llm, dest=dest)

    first = next(iter(scored.values()))
    by_name = {name: {it["id"]: it for it in summary["items"]} for name, summary in scored.items()}
    rows = []
    for item in first["items"]:
        row: dict[str, Any] = {"id": item["id"], "question": item["question"]}
        for name in systems:
            it = by_name[name][item["id"]]
            row[name] = {
                "status": it.get("status"),
                "tier": it.get("tier"),
                "latency_ms": it.get("latency_ms"),
                "llm_calls": it.get("llm_calls"),
                "passed": it.get("passed"),
                "llm_correct": it.get("llm_correct"),
            }
        rows.append(row)

    report = {
        "systems": list(systems),
        "summary": {name: _compact(summary) for name, summary in scored.items()},
        "regression": {name: check_regression(summary["items"]) for name, summary in scored.items()},
        "rows": rows,
    }
    json_path = out_dir / "compare.json"
    html_path = out_dir / "compare.html"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    html_path.write_text(_render_html(report), encoding="utf-8")
    report["json_path"] = str(json_path)
    report["html_path"] = str(html_path)
    return report


def load_frozen_ids(path: Path | None = None) -> list[str]:
    """v1 LLM-correct question ids. Live baseline wins over the committed list."""
    src = Path(path) if path is not None else (BASELINE_PATH if BASELINE_PATH.is_file() else FROZEN_PATH)
    data = json.loads(src.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "items" in data:
        ids = [it["id"] for it in data["items"] if it.get("llm_correct") is True]
    elif isinstance(data, dict) and "ids" in data:
        ids = list(data["ids"])
    elif isinstance(data, list):
        ids = list(data)
    else:
        raise ValueError(f"unrecognized frozen-id file: {src}")
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate frozen ids in {src}")
    return ids


def check_regression(items: list[dict], frozen_ids: list[str] | None = None) -> dict:
    """Fail unless every frozen id is present and llm_correct is true.

    Ungraded items (no llm_correct bit) do not count as held. The frozen
    list itself must stay at 36, the size of the v1 LLM-correct set.
    """
    frozen = list(load_frozen_ids() if frozen_ids is None else frozen_ids)
    by_id = {it["id"]: it for it in items}
    held: list[str] = []
    lost: list[str] = []
    ungraded: list[str] = []
    missing: list[str] = []
    for qid in frozen:
        it = by_id.get(qid)
        if it is None:
            missing.append(qid)
            continue
        if "llm_correct" not in it or it.get("llm_correct") is None:
            ungraded.append(qid)
            continue
        if it["llm_correct"] is True:
            held.append(qid)
        else:
            lost.append(qid)
    return {
        "passed": len(frozen) == 36 and not lost and not ungraded and not missing,
        "frozen": len(frozen),
        "held": held,
        "lost": lost,
        "ungraded": ungraded,
        "missing": missing,
    }


class HttpAnswerer:
    """POST a question to an internal system and adapt the JSON into Answer.

    `request_fields` is a JSON object. String values may contain `{question}`.
    `response_fields` maps Answer attributes to dotted paths in the response.
    Missing `status` becomes OK. Missing `tier` becomes "company".
    `citations` is optional; when present each object is validated as Citation.
    `llm_calls`, when present, is stored on `Answer.trace` for the latency table.
    Transport failures raise so `run_eval` records an error and not-within-3s.
    """

    def __init__(
        self,
        url: str,
        request_fields: dict | None = None,
        response_fields: dict | None = None,
        timeout: float = 30.0,
        headers: dict | None = None,
    ):
        self.url = url
        self.request_fields = request_fields if request_fields is not None else {"question": "{question}"}
        self.response_fields = response_fields if response_fields is not None else {
            "answer": "answer",
            "status": "status",
            "tier": "tier",
            "citations": "citations",
            "llm_calls": "llm_calls",
        }
        self.timeout = timeout
        self.headers = dict(headers or {})

    def __call__(self, question: str) -> Answer:
        body = json.dumps(_fill(self.request_fields, question), ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", **self.headers}
        req = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError:
            raise
        if not isinstance(payload, dict):
            raise TypeError("company endpoint must return a JSON object")
        return _answer_from_payload(payload, question, self.response_fields)


def _answer_from_payload(payload: dict, question: str, fields: dict) -> Answer:
    answer = _dig(payload, fields.get("answer", "answer"))
    status = _dig(payload, fields.get("status", "status")) if "status" in fields else None
    tier = _dig(payload, fields.get("tier", "tier")) if "tier" in fields else None
    citations = _dig(payload, fields["citations"]) if fields.get("citations") else None
    llm_calls = _dig(payload, fields["llm_calls"]) if fields.get("llm_calls") else None
    trace: dict[str, Any] = {}
    if llm_calls is not None:
        trace["llm_calls"] = int(llm_calls)
    return Answer(
        question=question,
        answer="" if answer is None else str(answer),
        status=status or "OK",
        tier=str(tier) if tier else "company",
        citations=_citations(citations),
        trace=trace,
    )


def _citations(raw: Any) -> list[Citation]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise TypeError("citations must be a list")
    return [Citation.model_validate(item) for item in raw]


def _fill(obj: Any, question: str) -> Any:
    if isinstance(obj, str):
        return obj.replace("{question}", question)
    if isinstance(obj, dict):
        return {k: _fill(v, question) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_fill(v, question) for v in obj]
    return obj


def _dig(obj: Any, path: str) -> Any:
    cur = obj
    for part in str(path).split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _compact(summary: dict) -> dict:
    latency = summary.get("latency") or {}
    return {
        "n": summary.get("n"),
        "pass_rate": summary.get("pass_rate"),
        "p50_ms": latency.get("p50_ms"),
        "p95_ms": latency.get("p95_ms"),
        "within_3s": latency.get("within_3s"),
        "within_3s_rate": latency.get("within_3s_rate"),
        "llm_calls": summary.get("llm_calls"),
        "result_path": summary.get("result_path"),
    }


def _safe_name(name: str) -> str:
    cleaned = _NAME.sub("_", name).strip("._")
    return cleaned or "system"


def _render_html(report: dict) -> str:
    names = report["systems"]
    head = ["문항", "질문"]
    for name in names:
        head.extend([f"{name} 상태", f"{name} 계층", f"{name} 지연ms", f"{name} LLM호출", f"{name} 규칙", f"{name} LLM정답"])
    summary_rows = []
    for name in names:
        s = report["summary"][name]
        gate = report["regression"][name]
        if gate["passed"]:
            gate_txt = f"유지 {len(gate['held'])}/36"
        elif gate["ungraded"] and not gate["lost"] and not gate["missing"]:
            gate_txt = f"미채점 {len(gate['ungraded'])}"
        else:
            gate_txt = f"실패 lost={len(gate['lost'])} ungraded={len(gate['ungraded'])} missing={len(gate['missing'])}"
        summary_rows.append(
            "<tr>"
            f"<td>{escape(name)}</td>"
            f"<td>{_num(s.get('pass_rate'))}</td>"
            f"<td>{_num(s.get('p50_ms'))}</td>"
            f"<td>{_num(s.get('p95_ms'))}</td>"
            f"<td>{_num(s.get('within_3s_rate'))}</td>"
            f"<td>{escape(gate_txt)}</td>"
            "</tr>"
        )
    body = []
    for row in report["rows"]:
        cells = [f"<td>{escape(str(row['id']))}</td>", f"<td>{escape(str(row['question']))}</td>"]
        for name in names:
            cell = row[name]
            cells.append(f"<td>{escape(_cell(cell.get('status')))}</td>")
            cells.append(f"<td>{escape(_cell(cell.get('tier')))}</td>")
            cells.append(f"<td>{escape(_cell(cell.get('latency_ms')))}</td>")
            cells.append(f"<td>{escape(_cell(cell.get('llm_calls')))}</td>")
            cells.append(f"<td>{escape(_cell(cell.get('passed')))}</td>")
            cells.append(f"<td>{escape(_cell(cell.get('llm_correct')))}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    headers = "".join(f"<th>{escape(h)}</th>" for h in head)
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>v1 / v2 / company 비교</title>
<style>
body {{ font-family: sans-serif; margin: 24px; }}
table {{ border-collapse: collapse; width: 100%; margin-bottom: 24px; }}
th, td {{ border: 1px solid #ccc; padding: 4px 8px; vertical-align: top; font-size: 13px; }}
th {{ background: #f4f4f4; text-align: left; }}
</style>
</head>
<body>
<h1>v1 / v2 / 사내 시스템</h1>
<p>지연은 answer 함수의 벽시계입니다. 3초 기준은 검증이 끝난 최종 답이며, LLM 판정 시간은 포함하지 않습니다.</p>
<table>
<thead><tr><th>시스템</th><th>규칙 통과율</th><th>p50 ms</th><th>p95 ms</th><th>3초 이내</th><th>v1 정답 36 회귀</th></tr></thead>
<tbody>
{''.join(summary_rows)}
</tbody>
</table>
<table>
<thead><tr>{headers}</tr></thead>
<tbody>
{''.join(body)}
</tbody>
</table>
</body>
</html>
"""


def _cell(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _num(value: Optional[float]) -> str:
    if value is None:
        return ""
    return f"{value:.4g}"
