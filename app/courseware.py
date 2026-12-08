# -*- coding: utf-8 -*-
"""Local courseware library: sync Canvas slides, index page text, retrieve snippets.

Why a local library instead of reading Canvas online every run:

* Canvas has no server-side full-text search; answering one TD would mean
  downloading every slide deck again on every generation (slow, and the same
  bytes are paid for repeatedly).
* A local index lets us cut 5-10 relevant pages out of a 200-page deck and put
  only those into the LLM prompt, which keeps the token cost bounded.
* Everything stays reproducible offline and can be cited by file + page.

Layout::

    data/courseware/<course_key>/
        index.json          # per-file page text + metadata
        <safe_name>.pdf     # the downloaded source file
"""
from __future__ import annotations

import json
import re
import unicodedata
import urllib.request
from pathlib import Path

import pymupdf

import canvas
import paths

INDEX_VERSION = 1
ROOT = paths.DATA_DIR / "courseware"
INDEX_NAME = "index.json"
# Slides are the useful part; handouts/TDs are indexed too but ranked lower.
SLIDE_HINTS = ("cm", "cours", "diapo", "slide", "presentation", "ppt", "chapitre")
DOC_HINTS = ("td", "corrig", "exercice", "ds", "exam")
PAGE_CHAR_CAP = 4000
SNIPPET_CHAR_CAP = 900

_STOP = {
    "les", "des", "une", "que", "qui", "pour", "dans", "avec", "sur", "par",
    "est", "sont", "soit", "soient", "the", "and", "for", "with", "this",
    "that", "from", "lesquels", "ainsi", "alors", "donc", "comme", "plus",
    "nous", "vous", "ils", "elle", "son", "ses", "leur", "aux", "du", "au",
    "en", "et", "ou", "on", "un", "de", "la", "le", "il", "ne", "pas",
}


def course_key(course: str) -> str | None:
    for _cid, (key, name) in canvas.COURSES.items():
        if name == course or key == course:
            return key
    return None


def course_id(course: str) -> int | None:
    for cid, (_key, name) in canvas.COURSES.items():
        if name == course or _key == course:
            return cid
    return None


def _dir(course: str) -> Path:
    return ROOT / (course_key(course) or canvas.normalize(course).lower().replace(" ", "_"))


def _strip_accents(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)
    )


def _tokens(text: str) -> list[str]:
    text = _strip_accents(text).lower()
    return [t for t in re.findall(r"[a-z][a-z0-9]{2,}", text) if t not in _STOP]


def _safe(name: str) -> str:
    return canvas.safe_name(name)


def _pdf_pages(path: Path) -> list[dict]:
    pages: list[dict] = []
    try:
        doc = pymupdf.open(str(path))
    except Exception:
        return pages
    try:
        for index, page in enumerate(doc, 1):
            try:
                text = page.get_text("text")
            except Exception:
                text = ""
            text = re.sub(r"[ \t]+", " ", text or "").strip()
            if not text:
                continue
            pages.append({"page": index, "text": text[:PAGE_CHAR_CAP]})
    finally:
        doc.close()
    return pages


def _pptx_pages(path: Path) -> list[dict]:
    try:
        from pptx import Presentation
    except Exception:
        return []
    pages: list[dict] = []
    try:
        prs = Presentation(str(path))
        for index, slide in enumerate(prs.slides, 1):
            chunks: list[str] = []
            for shape in slide.shapes:
                if shape.has_text_frame:
                    chunks.append(shape.text_frame.text)
            text = re.sub(r"[ \t]+", " ", "\n".join(chunks)).strip()
            if text:
                pages.append({"page": index, "text": text[:PAGE_CHAR_CAP]})
    except Exception:
        return []
    return pages


def _file_kind(name: str) -> str:
    low = name.lower()
    if any(h in low for h in DOC_HINTS):
        return "doc"
    if any(h in low for h in SLIDE_HINTS):
        return "slide"
    return "other"


def _weight(name: str) -> float:
    return {"slide": 1.35, "other": 1.0, "doc": 0.75}[_file_kind(name)]


def _list_course_files(cid: int) -> list[dict]:
    files = canvas.api_get(f"/courses/{cid}/files?per_page=100&sort=updated_at&order=desc")
    seen = {f.get("id") for f in files}
    try:
        modules = canvas.api_get(f"/courses/{cid}/modules?include[]=items&per_page=100")
        for module in modules:
            for item in module.get("items", []) or []:
                if item.get("type") != "File":
                    continue
                fid = item.get("content_id")
                if not fid or fid in seen:
                    continue
                try:
                    detail = canvas.api_get(f"/files/{fid}")
                except Exception:
                    continue
                if isinstance(detail, dict) and detail.get("display_name"):
                    files.append(detail)
                    seen.add(fid)
    except Exception:
        pass
    out = []
    for f in files:
        name = str(f.get("display_name") or f.get("filename") or "")
        if not name.lower().endswith((".pdf", ".pptx", ".ppt")):
            continue
        out.append(f)
    return out


def _download(f: dict, target: Path) -> bool:
    size = f.get("size")
    if target.is_file() and (size is None or target.stat().st_size == size):
        return False
    url = f.get("url")
    if not url:
        detail = canvas.api_get(f"/files/{f['id']}")
        url = detail.get("url")
    if not url:
        raise RuntimeError(f"no download URL for {f.get('display_name')}")
    req = urllib.request.Request(url)  # signed URL: no Authorization header
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(target)
    return True


def load_index(course: str) -> dict:
    path = _dir(course) / INDEX_NAME
    if not path.is_file():
        return {"version": INDEX_VERSION, "course": course, "files": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"version": INDEX_VERSION, "course": course, "files": {}}
    if data.get("version") != INDEX_VERSION:
        data = {"version": INDEX_VERSION, "course": course, "files": {}}
    data.setdefault("files", {})
    return data


def _save_index(course: str, index: dict) -> None:
    target = _dir(course) / INDEX_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(target)


def sync(course: str, force: bool = False, log=print) -> dict:
    """Download every PDF/PPT of the course and (re)index changed files."""
    cid = course_id(course)
    if cid is None:
        raise RuntimeError(f"unknown course: {course}")
    index = load_index(course)
    folder = _dir(course)
    folder.mkdir(parents=True, exist_ok=True)
    downloaded = 0
    indexed = 0
    for f in _list_course_files(cid):
        fid = str(f.get("id"))
        name = str(f.get("display_name") or f.get("filename") or "")
        if not name:
            continue
        target = folder / _safe(name)
        entry = index["files"].get(fid) or {}
        changed = force or entry.get("updated_at") != f.get("updated_at")
        try:
            if changed or not target.is_file():
                if _download(f, target):
                    downloaded += 1
                    log(f"courseware: downloaded {name}")
        except Exception as exc:  # noqa: BLE001
            log(f"courseware: download failed {name}: {exc}")
            continue
        if entry.get("pages") and not changed:
            entry.update({"name": name, "path": str(target.resolve())})
            index["files"][fid] = entry
            continue
        pages = _pdf_pages(target) if target.suffix.lower() == ".pdf" else _pptx_pages(target)
        index["files"][fid] = {
            "name": name,
            "path": str(target.resolve()),
            "updated_at": f.get("updated_at"),
            "size": f.get("size"),
            "kind": _file_kind(name),
            "pages": pages,
        }
        indexed += 1
    _save_index(course, index)
    log(f"courseware: {course} -> {len(index['files'])} file(s), {downloaded} downloaded, {indexed} indexed")
    return index


def _df(index: dict) -> dict:
    df: dict[str, int] = {}
    for entry in index["files"].values():
        seen = set()
        for page in entry.get("pages") or []:
            for token in set(_tokens(page.get("text", ""))):
                if token not in seen:
                    seen.add(token)
        for token in seen:
            df[token] = df.get(token, 0) + 1
    return df


def search(course: str, query: str, limit: int = 8, index: dict | None = None) -> list[dict]:
    """Rank indexed pages against a free-text query (TD statement)."""
    index = index or load_index(course)
    terms = _tokens(query)
    if not terms or not index.get("files"):
        return []
    df = _df(index)
    total = max(1, sum(len(e.get("pages") or []) for e in index["files"].values()))
    scored: list[tuple[float, dict]] = []
    for entry in index["files"].values():
        weight = _weight(entry.get("name", ""))
        for page in entry.get("pages") or []:
            text = page.get("text", "")
            if not text:
                continue
            toks = _tokens(text)
            if not toks:
                continue
            counts: dict[str, int] = {}
            for token in toks:
                if token in terms:
                    counts[token] = counts.get(token, 0) + 1
            if not counts:
                continue
            score = 0.0
            for token, count in counts.items():
                idf = 1.0 + (total / (1 + df.get(token, 1))) ** 0.5
                score += (1.0 + count ** 0.5) * idf
            score *= weight / (len(toks) ** 0.25)
            scored.append((score, {
                "file": entry.get("name", ""),
                "page": page.get("page"),
                "text": text,
                "score": round(score, 3),
            }))
    scored.sort(key=lambda item: item[0], reverse=True)
    out = [item for _score, item in scored[:limit]]
    for item in out:
        item["snippet"] = _snippet(item["text"], terms)
        item.pop("text", None)
    return out


def _snippet(text: str, terms: list[str]) -> str:
    flat = re.sub(r"\s+", " ", text)
    low = _strip_accents(flat).lower()
    pos = -1
    for term in terms:
        found = low.find(term)
        if found >= 0 and (pos < 0 or found < pos):
            pos = found
    if pos < 0:
        return flat[:SNIPPET_CHAR_CAP]
    start = max(0, pos - SNIPPET_CHAR_CAP // 3)
    return flat[start:start + SNIPPET_CHAR_CAP]


def context_block(snippets: list[dict], max_chars: int = 7000) -> str:
    """Format retrieved pages for the LLM prompt, with citation labels."""
    if not snippets:
        return "（未提供课件片段：本地课件库为空或未命中。不要编造课件页码。）"
    lines: list[str] = []
    used = 0
    for item in snippets:
        head = f"[{item['file']} p.{item['page']}]"
        body = item.get("snippet", "")
        chunk = head + "\n" + body + "\n"
        if used + len(chunk) > max_chars:
            break
        lines.append(chunk)
        used += len(chunk)
    if not lines:
        return "（课件片段过长，已截断；不要编造课件页码。）"
    return "\n".join(lines)


def stats(course: str) -> dict:
    index = load_index(course)
    files = index.get("files", {})
    return {
        "course": course,
        "files": len(files),
        "pages": sum(len(e.get("pages") or []) for e in files.values()),
        "names": [e.get("name") for e in files.values()],
    }
