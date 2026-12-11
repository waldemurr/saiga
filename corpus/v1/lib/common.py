"""Paths, IO, language detection and small deterministic helpers.

The corpus build is reproducible from (source list, seed). The only
non-deterministic component is the LLM generation stage; its output is persisted
in corpus/v1/_pool/*.jsonl and reused verbatim on subsequent builds, so a
rebuild with the same pool is byte-identical.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Iterable, Iterator

V1 = Path(__file__).resolve().parent.parent
REPO = V1.parent.parent

CACHE_DIR = V1 / "_cache"      # flattened real source text + metadata
# Pool directory is overridable so a second build (e.g. against a different
# LLM backend) can run in parallel without clobbering the primary pools.
POOL_DIR = Path(os.environ.get("SAIGA_POOL_DIR") or V1 / "_pool")
VERTICALS = ("beverage", "food", "metallurgy", "bank", "it", "medicine")

TAXONOMY = (
    "personal_data",
    "credentials",
    "source_code",
    "trade_secrets",
    "export_controlled",
)

SEED = 20261207
CREATED_AT = "2026-12-07"
UA = "saiga-corpus-v1/1.0 (SAIGA corpus v1 build; research use)"


# --------------------------------------------------------------------------- io

def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def read_jsonl(path: Path) -> list[dict]:
    out: list[dict] = []
    if not path.exists():
        return out
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def write_jsonl(path: Path, records: Iterable[dict]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
            n += 1
    return n


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------ text utils

_WS = re.compile(r"[ \t\u00a0]+")
_MULTI_NL = re.compile(r"\n{3,}")
_TAG = re.compile(r"<[^>]+>")
_NUM_ENTITY = re.compile(r"&#(x[0-9a-fA-F]+|[0-9]+);")
_LEAD_ENUM = re.compile(r"^\s*\(?[a-z0-9]{1,4}\)?[.\)]?\s+(?=[A-Za-zА-Я])")


def _decode_num_entity(match: re.Match) -> str:
    body = match.group(1)
    try:
        if body.lower().startswith("x"):
            return chr(int(body[1:], 16))
        return chr(int(body, 10))
    except Exception:
        return match.group(0)


def strip_html(text: str) -> str:
    """Minimal HTML -> text conversion (stdlib only)."""
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|li|tr|h[1-6]|section)>", "\n", text)
    text = _TAG.sub(" ", text)
    text = _NUM_ENTITY.sub(_decode_num_entity, text)
    text = re.sub(r"&[a-zA-Z]{2,8};", " ", text)
    for ent, rep in (
        ("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"),
        ("&gt;", ">"), ("&quot;", '"'),
    ):
        text = text.replace(ent, rep)
    return text


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = _NUM_ENTITY.sub(_decode_num_entity, text)
    text = text.replace("\u00ad", "")
    text = _WS.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = _MULTI_NL.sub("\n\n", text)
    return text.strip()


_CYR = re.compile("[\u0400-\u04FF]")
_LAT = re.compile("[A-Za-z]")


def detect_language(text: str) -> str:
    """Return 'ru' when the Cyrillic share of letters exceeds 20 percent."""
    cyr = len(_CYR.findall(text))
    lat = len(_LAT.findall(text))
    if cyr == 0 and lat == 0:
        return "en"
    return "ru" if cyr / (cyr + lat) > 0.20 else "en"


def normalize_key(text: str) -> str:
    """Dedup key: casefold plus collapsed whitespace and punctuation."""
    t = unicodedata.normalize("NFKC", text).casefold()
    t = re.sub(r"[^\w\s]+", " ", t, flags=re.UNICODE)
    return _WS.sub(" ", t).strip()


def sentences(text: str) -> Iterator[str]:
    """Split a block of text into sentence-ish units."""
    flat = text.replace("\n", " ")
    pattern = r"(?<=[.!?;:])\s+(?=[A-Z\u0410-\u042f0-9\"'(\u201c])"
    for part in re.split(pattern, flat):
        part = part.strip()
        if part:
            yield part


def env_flag(name: str, default: str = "0") -> bool:
    return os.environ.get(name, default).strip().lower() in {"1", "true", "yes", "on"}
