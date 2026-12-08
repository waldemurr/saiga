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
	@echo "  make compare A=... B=... - Fair A/B comparison of layer-3 approaches"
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

compare: ## fair A/B comparison: make compare A=A-rag-tfidf-k8 B=B-ner-weaktag [LIMIT=300]
	$(UV_RUN) --with numpy --with scikit-learn $(HF_DEPS) python3 scripts/compare.py \
		--a configs/compare/$(A).yaml --b configs/compare/$(B).yaml \
		$(if $(LIMIT),--limit $(LIMIT))
