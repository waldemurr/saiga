"""Shared library for building the SAIGA corpus v1 (vertical-specific T2 corpora).

Modules:
    common    - paths, io helpers, language detection, hashing
    harvest   - download, cache and flatten real source corpora
    topics    - per-vertical vocabulary and per-data-class cue terms
    extract   - mine must_allow snippets out of harvested real text
    llm       - client for the local MiniMax endpoint (synthetic generation)
    generate  - build grounded synthetic must_block / must_allow pools
    assemble  - dedup, stratify, split, write JSONL and manifests
"""
