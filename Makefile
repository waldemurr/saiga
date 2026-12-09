.PHONY: help run test test-unit test-integration test-corpus clean lint format lint-fix

help:
	@echo "AI Protection Core - Available commands:"
	@echo "  make run           - Build and start services (gateway + detection)"
	@echo "  make test          - Run all tests (unit + integration + corpus)"
	@echo "  make test-unit     - Run unit tests only"
	@echo "  make test-integration - Run integration tests only"
	@echo "  make test-corpus   - Run corpus gate only"
	@echo "  make publish       - Publish corpus v1 to Hugging Face (local, HF_TOKEN from env/.env)"
	@echo "  make fetch [REV=v1.0.0] - Fetch the corpus revision from HF into out/hf-REV"
	@echo "  make audit         - Audit the fetched corpus (script mix, coercion, straddles)"
	@echo "  make validate      - Validate corpus (schema balance dedup leakage gates)"
	@echo "  make validate-full - Validate + TF-IDF baseline"
	@echo "  make compare       - Layer-2 six-candidate comparison -> reports/compare-<ts>/"
	@echo "  make compare-env   - Create .venv-l2 (py3.11) with all candidate deps"
	@echo "  make compare-carve - (Re)carve the layer-2 holdout (configs/compare/holdout.json)"
	@echo "  make compare-fit C=A_jev - (Re)fit a single layer-2 candidate"
	@echo "  make compare-l3 A=... B=... - Fair A/B comparison of layer-3 approaches (legacy)"
	@echo "  make contracts     - Generate Python types from JSON Schema contracts"
	@echo "  make clean         - Remove build artifacts"
	@echo "  make lint          - Run linting"
	@echo "  make format        - Format code with black"
	@echo "  make lint-fix      - Run linting with auto-fix"

# Run all services
run:
	docker compose up -d

# Build and start services
build:
	docker compose build

# Stop services
stop:
	docker compose down

# Test all
test: test-unit test-integration test-corpus

# Unit tests
test-unit:
	cd gateway && python -m pytest tests/ -v --tb=short
	cd detection && python -m pytest tests/ -v --tb=short
	cd vault && python -m pytest tests/ -v --tb=short
	cd policy && python -m pytest tests/ -v --tb=short

# Integration tests
test-integration:
	@echo "Integration tests - TBD"

# Corpus gate
test-corpus:
	cd ci && python corpus_gate.py

# Generate Python types from JSON Schema contracts
contracts:
	cd contracts/v0/tools && python generate_types.py

# Clean build artifacts
clean:
	rm -rf __pycache__ */__pycache__ */**/__pycache__
	docker compose down -v

# Linting
lint:
	black --check gateway detection vault policy scripts ci
	mypy gateway detection vault policy scripts ci
	flake8 gateway detection vault policy scripts ci

# Format code
format:
	black gateway detection vault policy scripts ci
	mypy --config-file pyproject.toml gateway detection vault policy scripts ci

# Lint with auto-fix
lint-fix:
	black gateway detection vault policy scripts ci
	flake8 --fix gateway detection vault policy scripts ci

# ---- Corpus v1: fetch / audit / validate / compare / publish ----------------
# The HF repo is the corpus source of truth; `make fetch` materializes the
# pinned revision into out/hf-$(REV)/ (gitignored) and audit/validate/compare
# run on that snapshot. Corpus tooling runs through uv with ephemeral deps so
# the gateway's locked environment is never touched. Publishing is LOCAL ONLY:
# HF_TOKEN comes from env or .env at publish time; no token lives in CI.

UV ?= uv
UV_RUN = $(UV) run --no-project
HF_DEPS = --with pyarrow --with huggingface_hub
# The revision every corpus tool operates on (fetched by `make fetch`).
REV ?= $(shell awk '/^revision:/{print $$2; exit}' configs/dataset.yaml)

fetch: ## fetch REV (default: pinned in configs/dataset.yaml) into out/hf-$(REV)
	$(UV_RUN) $(HF_DEPS) python3 scripts/fetch_hf.py --revision "$(REV)"

audit: ## audit the fetched snapshot: script_mix, label coercion, straddles, manual sample
	$(UV_RUN) --with pandas $(HF_DEPS) python3 scripts/audit.py

publish: ## publish the frozen corpus to HF (public, CC-BY-4.0); DECONTAMINATE=1 to drop leaking val rows
	$(UV_RUN) $(HF_DEPS) python3 scripts/publish_hf.py \
		$(if $(DECONTAMINATE),--decontaminate)

validate: ## gates on out/hf-$(REV): schema balance dedup leakage script_mix
	$(UV_RUN) --with numpy --with pyyaml --with scikit-learn $(HF_DEPS) \
		python3 scripts/validate.py --source out/hf-$(REV) \
		schema balance dedup leakage script_mix label_coercion

validate-full: ## validation + baseline (TF-IDF vertical separability)
	$(UV_RUN) --with numpy --with pyyaml --with scikit-learn $(HF_DEPS) \
		python3 scripts/validate.py --source out/hf-$(REV) \
		schema balance dedup leakage script_mix label_coercion baseline

# ---- Layer-2 comparison harness (Task 6 / ADR-009) ---------------------------
# scripts/compare.py runs the six detection-layer candidates (A_jev, B_emb,
# C_ner, D_gliner, E_presidio, F_distill) on a shared holdout carved from the
# validation split only. Candidates run in isolated child processes pinned to
# 4 CPU cores (taskset -c 0-3); fitting may use the GPU, evaluation never does.
# The legacy layer-3 A/B harness moved to scripts/compare_l3.py.

.PHONY: compare compare-env compare-carve compare-fit compare-l3

PY_L2 ?= .venv-l2/bin/python
SPACY_MODELS = \
	https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl \
	https://github.com/explosion/spacy-models/releases/download/ru_core_news_sm-3.8.0/ru_core_news_sm-3.8.0-py3-none-any.whl

compare-env: ## create .venv-l2 (py3.11): torch cu128 + all six candidates' deps + spaCy models
	$(UV) venv --python 3.11 .venv-l2
	$(UV) pip install --python $(PY_L2) torch --index-url https://download.pytorch.org/whl/cu128
	$(UV) pip install --python $(PY_L2) pyarrow pyyaml numpy scikit-learn psutil \
		"transformers<5" sentencepiece protobuf sentence-transformers gliner \
		presidio-analyzer presidio-anonymizer spacy
	$(UV) pip install --python $(PY_L2) $(SPACY_MODELS)
	$(UV) pip freeze --python $(PY_L2) > adapters/requirements-l2.txt
	@echo "layer-2 env ready: $(PY_L2) (see adapters/requirements-l2.txt)"

compare-carve: ## (re)carve the shared holdout from the validation split (deterministic, seed 20261209)
	$(UV_RUN) --with pyarrow --with pyyaml python3 scripts/compare.py --carve-holdout

compare: ## run the six layer-2 candidates on the shared holdout -> reports/compare-<ts>/
	$(PY_L2) scripts/compare.py --run-all

compare-fit: ## (re)fit one candidate on the train split: make compare-fit C=A_jev
	$(PY_L2) scripts/compare.py --fit $(C)

compare-l3: ## legacy layer-3 A/B harness: make compare-l3 A=A-rag-tfidf-k8 B=B-ner-weaktag [LIMIT=300]
	$(UV_RUN) --with numpy --with scikit-learn $(HF_DEPS) python3 scripts/compare_l3.py \
		--a configs/compare/$(A).yaml --b configs/compare/$(B).yaml \
		$(if $(LIMIT),--limit $(LIMIT))
