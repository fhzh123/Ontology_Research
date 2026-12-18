"""Canonical page text includes Markdown tables in place of their PDF lines."""
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re
import unicodedata

import pymupdf

from kms.llm import OfflineCacheMiss, get_llm
from kms.models import Chunk, Document

SEPARATOR = "\n\f\n"
LIMIT = 1200


@dataclass
class Parsed:
    document: Document
    chunks: list[Chunk]
    full_text: str
    needs_ocr: list[int]
    table_count: int


def identify(path):
    match = re.fullmatch(r"(\d+)[. _-]+(.+)", unicodedata.normalize("NFC", path.stem))
    if not match:
        raise ValueError(f"Missing document number: {path}")
    number, title = match.groups()
    return f"D{int(number):02d}", title


def _blocks(page):
    blocks = page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]
    tables = page.find_tables().tables
    pending = {i: t.to_markdown().strip() for i, t in enumerate(tables)}
    for block in blocks:
        group = []
        for line in block.get("lines", []):
            box = pymupdf.Rect(line["bbox"])
            center = (box.tl + box.br) / 2
            index = next((i for i, t in enumerate(tables) if center in pymupdf.Rect(t.bbox)), None)
            if index is None:
                group.extend(line["spans"])
                group.append(None)
                continue
            if group:
                yield _describe(group)
                group = []
            if index in pending:
                yield pending.pop(index), 0, False
        if group:
            yield _describe(group)
    for table in pending.values():
        yield table, 0, False


def _describe(group):
    text = "".join(s["text"] if s else "\n" for s in group).strip()
    font = max((s for s in group if s), key=lambda s: len(s["text"]))
    return text, round(font["size"], 1), bool(font["flags"] & 16)


def _parts(page, sections):
    blocks = list(_blocks(page))
    sizes = Counter()
    for text, size, _ in blocks:
        if size:
            sizes[size] += len(text)
    body = sizes.most_common(1)[0][0] if sizes else 10
    buffer = ""
    for text, size, bold in blocks:
        if not text:
            continue
        heading = size and len(text) <= 100 and (size >= body * 1.18 or bold and size >= body)
        if buffer and (heading or not size or len(buffer) + len(text) >= LIMIT or
                       (len(buffer) >= 100 and len(text) >= 100)):
            yield "paragraph", buffer
            buffer = ""
        if heading:
            while sections and sections[-1][0] <= size:
                sections.pop()
            sections.append((size, text))
            yield "heading", text
        elif not size:
            yield "table", text
        else:
            buffer = f"{buffer}\n{text}" if buffer else text
    if buffer:
        yield "paragraph", buffer


def _split(text, table):
    start = 0
    while len(text) - start > LIMIT:
        window = text[start + LIMIT // 2:start + LIMIT]
        pattern = r"\n" if table else r"[.!?。](?=\s)|\n"
        ends = [m.end() for m in re.finditer(pattern, window)]
        end = start + LIMIT // 2 + (ends[-1] if ends else len(window))
        yield text[start:end]
        start = end
    if start < len(text):
        yield text[start:]


def _scan(page, ocr):
    if ocr:
        png = page.get_pixmap(dpi=150, alpha=False).tobytes("png")
        try:
            return get_llm().ocr_image(png, hint="표는 마크다운 표로").strip()
        except OfflineCacheMiss:
            pass
    return ""


def _is_scan(page) -> bool:
    return len("".join(page.get_text().split())) < 80 and bool(page.get_image_info())


def _prefetch_ocr(pdf) -> None:
    """Render scan pages (sequentially: pymupdf is not thread-safe), OCR them in parallel.
    Results land in the LLM cache, so the ordered pass below reads them back for free."""
    llm = get_llm()
    if getattr(llm, "offline", True):  # test doubles / offline: skip prefetch, ordered pass handles it
        return
    pngs = [page.get_pixmap(dpi=150, alpha=False).tobytes("png") for page in pdf if _is_scan(page)]
    if len(pngs) < 2:
        return

    def one(png):
        try:
            llm.ocr_image(png, hint="표는 마크다운 표로")
        except Exception:  # the ordered pass retries and records needs_ocr
            pass

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=getattr(llm, "concurrency", 8)) as ex:
        list(ex.map(one, pngs))


def read_pdf(path: Path, ocr=False) -> Parsed:
    path = Path(path).resolve()
    doc_id, title = identify(path)
    doc_type, _, topic = title.removesuffix("_테스트용").partition("_")
    pages, chunks, sections, needs = [], [], [], []
    offset = table_count = 0
    with pymupdf.open(path) as pdf:
        doc = Document(doc_id=doc_id, title=title, filename=path.name, path=str(path),
                       doc_type=doc_type, topic=topic or None, page_count=len(pdf),
                       sha256=sha256(path.read_bytes()).hexdigest())
        if ocr:
            _prefetch_ocr(pdf)
        for number, page in enumerate(pdf, 1):
            raw = page.get_text()
            if _is_scan(page):
                result = _scan(page, ocr)
                if not result:
                    needs.append(number)
                    pages.append(raw)
                    offset += len(raw) + len(SEPARATOR)
                    continue
                parts = [("ocr", result)]
            else:
                parts = _parts(page, sections)
            texts = []
            seq = 0
            for kind, text in parts:
                if kind == "table":
                    table_count += 1
                if texts:
                    offset += 1
                texts.append(text)
                for piece in _split(text, kind == "table"):
                    seq += 1
                    chunks.append(Chunk(
                        chunk_id=f"{doc_id}:p{number:03d}:{seq:03d}", doc_id=doc_id,
                        page=number, seq=seq, kind=kind, section_path=[s for _, s in sections],
                        text=piece, char_start=offset, char_end=offset + len(piece),
                        source="ocr" if kind == "ocr" else "text"))
                    offset += len(piece)
            pages.append("\n".join(texts))
            offset += len(SEPARATOR)
    return Parsed(doc, chunks, SEPARATOR.join(pages), needs, table_count)


def parse_pdf(path: Path) -> tuple[Document, list[Chunk]]:
    parsed = read_pdf(path)
    return parsed.document, parsed.chunks
