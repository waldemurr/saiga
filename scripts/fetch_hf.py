#!/usr/bin/env python3
"""Fetch the published SAIGA corpus from the Hugging Face Hub.

The HF repo (waldemurr/saiga-corpus) is the source of truth for the corpus;
the local frozen build and parquet snapshots are not. This script downloads a
pinned revision into out/hf-<revision>/ so audit/validate/compare operate on
exact published bytes, and records the requested revision plus the resolved
commit sha in out/hf-<revision>/.revision.

Idempotent: when the directory already holds a .revision with the same
requested revision and resolved sha, the fetch is skipped unless --force.

The dataset is public; a token is only needed for private repos. HF_TOKEN is
taken from the environment or the repo-root .env. No token is ever written
into out/.

Usage:
  python3 scripts/fetch_hf.py                       # pinned revision (default v1.0.0)
  python3 scripts/fetch_hf.py --revision v1.0.1     # fetch a specific revision
  python3 scripts/fetch_hf.py --force               # re-download
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_REPO = "waldemurr/saiga-corpus"
DEFAULT_REVISION = "v1.0.0"


def log(msg: str) -> None:
    print("[fetch] %s" % msg, flush=True)


def load_env_token() -> str:
    """HF_TOKEN from the environment, else from the repo-root .env."""
    token = os.environ.get("HF_TOKEN") or os.environ.get("HF_HUB_TOKEN") or ""
    if token:
        return token
    env_file = REPO / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key in ("HF_TOKEN", "HF_HUB_TOKEN"):
                return value.strip().strip("'\"")
    return ""


def dataset_config() -> dict:
    import yaml

    path = REPO / "configs" / "dataset.yaml"
    if path.exists():
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {}


def dir_name(revision: str) -> str:
    return "hf-" + revision.replace("/", "_")


def resolve_sha(api, repo: str, revision: str) -> str | None:
    try:
        info = api.dataset_info(repo_id=repo, revision=revision)
        return info.sha
    except Exception as exc:  # noqa: BLE001
        log("cannot resolve %s @ %s: %s" % (repo, revision, exc))
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=None,
                        help="dataset repo (default: pinned in configs/dataset.yaml)")
    parser.add_argument("--revision", default=None,
                        help="tag / branch / sha (default: pinned, else %s)" % DEFAULT_REVISION)
    parser.add_argument("--dest", default=str(REPO / "out"),
                        help="parent directory for the snapshot (default: out/)")
    parser.add_argument("--force", action="store_true",
                        help="re-download even when .revision already matches")
    args = parser.parse_args()

    cfg = dataset_config()
    repo = args.repo or cfg.get("repo") or DEFAULT_REPO
    revision = args.revision or cfg.get("revision") or DEFAULT_REVISION

    from huggingface_hub import HfApi, snapshot_download

    api = HfApi(token=load_env_token() or None)
    sha = resolve_sha(api, repo, revision)

    dest = Path(args.dest) / dir_name(revision)
    marker = dest / ".revision"
    if not args.force and marker.exists():
        meta = json.loads(marker.read_text(encoding="utf-8"))
        if meta.get("requested_revision") == revision and (
                sha is None or meta.get("commit_sha") == sha):
            log("already fetched: %s @ %s (sha %s) -- skipping (use --force to re-download)"
                % (repo, revision, meta.get("commit_sha", "?")))
            return 0

    started = time.time()
    log("downloading %s @ %s -> %s" % (repo, revision, dest))
    snapshot_download(repo_id=repo, repo_type="dataset", revision=revision,
                      local_dir=str(dest), token=load_env_token() or None)

    parquets = sorted(dest.rglob("*.parquet"))
    if not parquets:
        log("ERROR: no parquet found under %s" % dest)
        return 1
    if sha is None:
        sha = resolve_sha(api, repo, revision)

    meta = {
        "repo": repo,
        "requested_revision": revision,
        "commit_sha": sha,
        "files": [str(p.relative_to(dest)) for p in parquets],
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    marker.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n",
                      encoding="utf-8")
    log("fetched %d parquet file(s), %.1fs" % (len(parquets), time.time() - started))
    log("pinned: %s" % marker)
    log("commit_sha: %s" % sha)
    return 0


if __name__ == "__main__":
    sys.exit(main())
