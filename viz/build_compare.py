"""Generate the offline comparison report from the producer JSON files."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

_ASSETS = Path(__file__).with_name("compare")
_ROOT = _ASSETS.parents[1]
_DEFAULT_DIR = _ROOT / "out" / "compare"
_DOCS = _ROOT / "docs" / "v1_v2_comparison.html"


def _load(path: Path) -> dict:
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: expected a JSON object")
    return data


def _qa(directory: Path) -> dict:
    systems = {}
    for path in sorted(directory.glob("qa_*.json")):
        if path.stem.endswith(".sample"):
            continue
        data = _load(path)
        if isinstance(data.get("systems"), dict):
            metadata = {key: data[key] for key in ("latency_mode", "judge_model") if key in data}
            for name, system in data["systems"].items():
                if isinstance(system, dict):
                    systems[name] = {**metadata, **system}
        elif data:
            systems[path.stem.removeprefix("qa_")] = data
    return {"systems": systems}


def _publish(path: Path, html: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(html)
            file.flush()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def build(out_dir: Path, *, docs_path: Path | None = None) -> Path:
    """Return index.html. The standard out/compare build also publishes to docs."""
    directory = Path(out_dir)
    report = {
        "ontology": _load(directory / "ontology.json"),
        "rdb": _load(directory / "rdb.json"),
        "qa": _qa(directory),
        "qualitative": _load(directory / "qualitative.json"),
    }
    data = json.dumps(report, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    # The browser treats a closing script tag as markup even within an inert JSON block.
    data = data.replace("<", r"\u003c")
    template = (_ASSETS / "index.html").read_text(encoding="utf-8")
    for slot, name in (("STYLE", "style.css"), ("SCRIPT", "app.js")):
        template = template.replace(f"<!-- {slot} -->", (_ASSETS / name).read_text(encoding="utf-8"), 1)
    html = template.replace("<!-- DATA -->", data, 1)
    output = directory / "index.html"
    _publish(output, html)
    if docs_path is None and directory.resolve() == _DEFAULT_DIR:
        docs_path = _DOCS
    if docs_path is not None:
        _publish(docs_path, html)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out_dir", nargs="?", type=Path, default=_DEFAULT_DIR)
    parser.add_argument("--docs", type=Path)
    args = parser.parse_args()
    print(build(args.out_dir, docs_path=args.docs))
