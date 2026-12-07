# pSBI RAG — developer entrypoints. See README.md.
# Targets marked [Phase n] call code that is ported in that phase; they fail
# cleanly until then.
COMPOSE ?= docker compose
PROFILE ?= dev
EXEC    = $(COMPOSE) --profile $(PROFILE) exec api
BE      = cd backend &&
DATASET_DIR ?= data/patient_records/deidentified/cin_newborn_records

.PHONY: help env up down logs build ps migrate seed \
        ingest-ranking ingest-ablation \
        prepare-guidelines fetch-layout-models ingest-guidelines carry-over-confirmations \
        ablation ablation-plots model-ablation orchestration-ablation \
        generate-responses seed-review-queue \
        provenance provenance-check \
        test lint fmt typecheck lock

help: ## list targets
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
	  awk 'BEGIN{FS=":.*?## "}{printf "  %-24s %s\n", $$1, $$2}'

# ── stack ────────────────────────────────────────────────────────────────────
env: ## create .env from .env.example if missing (then edit it)
	@test -f .env && echo ".env exists, not overwritten" || cp .env.example .env

up: ## start the compose stack (PROFILE=dev|core)
	$(COMPOSE) --profile $(PROFILE) up -d

down: ## stop the compose stack
	$(COMPOSE) --profile $(PROFILE) down

logs: ## tail api + worker logs
	$(COMPOSE) --profile $(PROFILE) logs -f api worker

build: ## rebuild images
	$(COMPOSE) --profile $(PROFILE) build

ps: ## show service status
	$(COMPOSE) --profile $(PROFILE) ps

# ── database [Phase 1] ──────────────────────────────────────────────────────
migrate: ## alembic upgrade head
	$(EXEC) alembic upgrade head

seed: ## seed rubric domains, roles, admin account
	$(EXEC) python -m scripts.seed_db

# ── patient data [Phase 1] ──────────────────────────────────────────────────
ingest-ranking: ## ingest ranking_dataset.csv (reviewer study); ARGS="--dry-run" validates only
	$(EXEC) python -m scripts.ingest_deidentified_records \
	  --dataset-dir /app/$(DATASET_DIR) --file ranking_dataset.csv --role ranking --attest-deidentified $(ARGS)

ingest-ablation: ## ingest ablation_rag_dataset.csv (evaluation study) with attestation check
	$(EXEC) python -m scripts.ingest_deidentified_records \
	  --dataset-dir /app/$(DATASET_DIR) --file ablation_rag_dataset.csv --role ablation --attest-deidentified $(ARGS)

# ── guideline corpus [Phase 2] ──────────────────────────────────────────────
prepare-guidelines: ## validate data/excerpt_guidelines/ against manifest.json
	$(EXEC) python -m scripts.prepare_sample_guidelines --dir /app/data/excerpt_guidelines

fetch-layout-models: ## cache Docling layout/table + OCR weights (needs network once)
	$(EXEC) python -m scripts.fetch_layout_models

ingest-guidelines: ## ingest every manifest document with the layout parser (reuses VLM cache); ARGS="--only FILE"
	$(EXEC) python -m scripts.ingest_manifest_documents $(ARGS)

CONFIRMATIONS ?= data/ingest_artifacts/confirmed_chunks_pre_reset_20261014.json
carry-over-confirmations: ## confirm held chunks whose text is identical to an exported admin confirmation; dry run unless ARGS=--apply
	$(EXEC) python -m scripts.carry_over_review_confirmations --from-export /app/$(CONFIRMATIONS) $(ARGS)

# ── evaluation study [Phase 4] ──────────────────────────────────────────────
ablation: ## four-level ablation (L1 x L2 x L3, K grid) -> backend/results/ablation/<run_id>/; ARGS="--resume RUN_ID" or "--limit N"
	$(EXEC) python -m scripts.run_ablation --git-commit "$(GIT_COMMIT)" $(ARGS)

ablation-plots: ## figures for a run; RUN_ID=<id> (default: latest)
	$(EXEC) python -m scripts.plot_ablation $(if $(RUN_ID),--run-id $(RUN_ID),)

model-ablation: ## retained encoder ablation (SapBERT/MedCPT/BGE + BM25, RRF) -> backend/results/model_ablation/; ARGS="--limit N"
	$(EXEC) python -m scripts.run_model_ablation $(ARGS)

orchestration-ablation: ## retained orchestration ablation
	$(EXEC) python -m scripts.run_orchestration_ablation

# ── reviewer study [Phase 5-6] ──────────────────────────────────────────────
generate-responses: ## batch-generate R1 (combined, RAG on), R2/R3 (treatment, RAG on/off) for ranking records; ARGS="--limit N"
	$(EXEC) python -m scripts.generate_review_responses $(ARGS)

seed-review-queue: ## put generated, gate-passing responses into the open review queue
	$(EXEC) python -m scripts.seed_review_queue

# ── provenance ──────────────────────────────────────────────────────────────
GIT_COMMIT = $$(git rev-parse HEAD 2>/dev/null || echo uncommitted)
GIT_DIRTY  = $$(test -z "$$(git status --porcelain -- . ':!data/PROVENANCE.json' 2>/dev/null)" && echo false || echo true)

provenance: ## pin file hashes + db digests + git commit into data/PROVENANCE.json
	$(COMPOSE) --profile $(PROFILE) exec -T api python -m scripts.provenance pin \
	  --git-commit "$(GIT_COMMIT)" --git-dirty "$(GIT_DIRTY)" > data/PROVENANCE.json.tmp \
	  && mv data/PROVENANCE.json.tmp data/PROVENANCE.json || { rm -f data/PROVENANCE.json.tmp; exit 1; }

provenance-check: ## compare current state against data/PROVENANCE.json
	$(COMPOSE) --profile $(PROFILE) exec -T api python -m scripts.provenance check \
	  --git-commit "$(GIT_COMMIT)" < data/PROVENANCE.json

# ── quality ─────────────────────────────────────────────────────────────────
test: ## backend pytest (offline; includes gating tests)
	$(BE) pytest -q

lint: ## ruff check + format check
	$(BE) ruff check . && ruff format --check .

fmt: ## apply ruff formatting + fixes
	$(BE) ruff format . && ruff check --fix .

typecheck: ## mypy
	$(BE) mypy app

lock: ## regenerate backend/requirements-lock.txt (torch CUDA build pinned by constraints-torch-cuda.txt)
	$(BE) pip-compile --extra dev --extra local-models --strip-extras \
	  --extra-index-url https://download.pytorch.org/whl/cu126 -c constraints-torch-cuda.txt \
	  -o requirements-lock.txt pyproject.toml
