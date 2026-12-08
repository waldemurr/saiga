"""Download, cache and flatten real-world source corpora into plain text.

Rules
-----
* Every download lands in corpus/v1/_cache/<source_id>.txt with a sidecar
  metadata json (url, http status, byte size, sha256). A rebuild reuses the
  cache and does not touch the network unless --refresh is passed.
* Only flattened plain text is persisted; raw binaries are not committed.
* The harvester is stdlib-only (plus pdftotext for PDFs) so a build can be
  reproduced on a clean machine.
"""

from __future__ import annotations

import gzip
import json
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Any

from .common import CACHE_DIR, UA, clean_text, sha256_file, strip_html, write_json

XML_BLOCK = re.compile(r"</(?:p|div|section|tr|li|h[1-6]|title|text|head|para)>", re.I)


def _decompress(raw: bytes, encoding: str) -> bytes:
    enc = (encoding or "").lower()
    try:
        if "gzip" in enc:
            return gzip.decompress(raw)
        if "deflate" in enc:
            return zlib.decompress(raw, -zlib.MAX_WBITS)
    except Exception:
        return raw
    return raw


def http_get(url: str, timeout: int = 120, retries: int = 3) -> tuple[int, bytes, str]:
    """GET a URL with a realistic UA, gzip support and simple backoff."""
    last: Exception | None = None
    for _ in range(retries):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": UA,
                "Accept": "*/*",
                "Accept-Encoding": "gzip, deflate",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = _decompress(resp.read(), resp.headers.get("Content-Encoding", ""))
                return resp.status, raw, resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504):
                raise
            last = exc
        except Exception as exc:  # network flakiness
            last = exc
    raise RuntimeError(f"GET failed after {retries} attempts: {url}: {last}")


def _pdf_to_text(raw: bytes) -> str:
    if not shutil.which("pdftotext"):
        return ""
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(raw)
        tmp_path = tmp.name
    try:
        out = subprocess.run(
            ["pdftotext", "-layout", "-enc", "UTF-8", tmp_path, "-"],
            capture_output=True,
            timeout=300,
        )
        return out.stdout.decode("utf-8", "replace")
    except Exception:
        return ""
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def _json_to_text(obj: Any) -> str:
    """Flatten a JSON document into readable lines."""
    lines: list[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(value, (dict, list)):
                lines.append(f"{key}:")
                lines.append(_json_to_text(value))
            else:
                lines.append(f"{key}: {value}")
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, (dict, list)):
                lines.append(_json_to_text(item))
            else:
                lines.append(str(item))
    elif obj is not None:
        lines.append(str(obj))
    return "\n".join(lines)


def extract_text(kind: str, raw: bytes, content_type: str = "") -> str:
    """Convert downloaded bytes into plain text according to the source kind."""
    if kind == "pdf":
        return clean_text(_pdf_to_text(raw))
    if kind == "json":
        try:
            return clean_text(_json_to_text(json.loads(raw.decode("utf-8", "replace"))))
        except Exception:
            return clean_text(raw.decode("utf-8", "replace"))
    if kind == "xml":
        text = raw.decode("utf-8", "replace")
        text = XML_BLOCK.sub("\n", text)
        return clean_text(strip_html(text))
    if kind == "html":
        return clean_text(strip_html(raw.decode("utf-8", "replace")))
    text = raw.decode("utf-8", "replace")
    if "<" in text and ">" in text:
        text = strip_html(text)
    return clean_text(text)


def cache_paths(source_id: str) -> tuple[Path, Path]:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", source_id)
    return CACHE_DIR / f"{safe}.txt", CACHE_DIR / f"{safe}.meta.json"


def fetch_source(source: dict, refresh: bool = False) -> dict:
    """Fetch one source into the cache; returns its metadata dict."""
    source_id = source["id"]
    text_path, meta_path = cache_paths(source_id)

    if text_path.exists() and meta_path.exists() and not refresh:
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["cached"] = True
            return meta
        except Exception:
            pass

    status, raw, content_type = http_get(source["url"])
    text = extract_text(source.get("kind", "txt"), raw, content_type)

    text_path.parent.mkdir(parents=True, exist_ok=True)
    text_path.write_text(text, encoding="utf-8")

    meta = {
        "id": source_id,
        "url": source["url"],
        "http_status": status,
        "bytes": len(raw),
        "text_sha256": sha256_file(text_path),
        "content_type": content_type,
        "text_chars": len(text),
        "kind": source.get("kind", "txt"),
        "language": source.get("language", "en"),
        "license": source.get("license", "unknown"),
        "title": source.get("name", source_id),
        "cached": False,
    }
    write_json(meta_path, meta)
    return meta


def load_cached_text(source_id: str) -> str:
    text_path, _ = cache_paths(source_id)
    if text_path.exists():
        return text_path.read_text(encoding="utf-8")
    return ""


def cached_meta(source_id: str) -> dict:
    _, meta_path = cache_paths(source_id)
    if meta_path.exists():
        try:
            return json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}
