# pSBI RAG

A self-hosted study platform for retrieval-augmented generation (RAG) over
guidelines on **possible serious bacterial infection (pSBI) in infants aged
0–59 days**. It runs two studies:

- **Evaluation study:** offline retrieval ablation on de-identified newborn
  records: query construction × vocabulary enrichment × BM25/SapBERT fusion
  weight, scored by Recall@K against attested reference sets.
- **Reviewer study:** clinicians rate pre-generated responses on an
  11-domain rubric and an accept axis, including a blinded RAG-on vs RAG-off
  comparison for the treatment question.

There is no live question-answering app. This is a research tool, not a
clinical decision support system.

Docs: [CLAUDE.md](CLAUDE.md) (agent rules) · [PRD.md](PRD.md) ·
[ARCHITECTURE.md](ARCHITECTURE.md) ·
[ARCHITECTURE-ESSENTIALS.md](ARCHITECTURE-ESSENTIALS.md) ·
[DEVIATIONS.md](DEVIATIONS.md)

---

## Status

Rebuilt from the predecessor `Hospital_RAG_Platform`, one module per phase
(ARCHITECTURE.md §13). Each phase ends at an operator checkpoint.

| Phase | Scope | Status |
|---|---|---|
| 0 | Docs, compose, Makefile, `.env.example`, postgres init | Done (approved 2026-11-25) |
| 1 | Core: config, crypto, audit, db, records ingestion (role check, negative label) | Done (approved 2026-11-25) |
| 2 | LLM gateway + guideline ingestion (layout, VLM, chunking), CorpusReview | Done (approved 2026-11-26) |
| 3 | Retrieval: BM25 + SapBERT core, fusion, rerank, confidence, conflict, priority | Done (approved 2026-11-26) |
| 4 | Evaluation study (four-level ablation) + model ablation + provenance | **Done, checkpoint pending** (orchestration ablation: OQ-9) |
| 5 | Agents, memory, grounding, batch response generation (RAG on/off) | Not started |
| 6 | Auth + reviewer workflow (queue, blinding, forced reasons, archive, IRR) + frontend | Not started |

Open questions blocking later phases: [PRD.md §7](PRD.md).

---

## Repository layout

```
backend/        FastAPI app, workers, scripts, tests (ported per phase)
frontend/       React + Vite + TS reviewer/admin UI (ported in Phase 2/6)
data/
  excerpt_guidelines/     ingested guideline PDFs + manifest.json (gitignored)
  guideline_sources/      full original publications, never ingested (gitignored)
  ingest_artifacts/       crops + VLM transcription cache (gitignored)
  patient_records/deidentified/cin_newborn_records/
                          DATASET.md + field_mapping.yaml (tracked); CSVs (gitignored)
  query_areas.yaml        four query areas (attested)
  clinical_concepts.yaml  vocabulary for Level 2 enrichment (attested)
  area_reference_sets.yaml  gold relevant chunks per area (attested)
  combined_query.yaml     combined question (needs three-area revision, OQ-2)
  reviewer_consent.yaml   reviewer consent text (attested)
  record_schema.json      patient record JSON schema
  PROVENANCE.json         pinned hashes (make provenance)
deploy/         nginx, postgres init, dev TLS
```

## Data

| File | Patients | Use |
|---|---|---|
| `ranking_dataset.csv` | 600: 100 each Critical / Substantial / Moderate / Low / Minimal / None | reviewer study |
| `ablation_rag_dataset.csv` | 7,529 (1,409 None) | evaluation study |

`triage_category = "None"` marks a negative case (not pSBI). Both files are
real de-identified data covered by the attestation in `DATASET.md`; they are
handled as PHI and never committed.

## Requirements

- Docker Engine + Compose v2
- Optional: NVIDIA GPU + Container Toolkit for local SapBERT / reranker
  (configure in `docker-compose.override.yml`)
- A self-hosted LLM gateway (text + vision) for Phases 2 and 5; the `dev`
  profile's stub gateway is enough for tests

## Setup

```bash
make env                        # creates .env from .env.example; then edit it
# generate a dev TLS cert (see deploy/tls/README.md)
openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -keyout deploy/tls/dev.key -out deploy/tls/dev.crt \
  -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost"
mkdir -p backend/results && chmod -R a+rwX backend/results data/ingest_artifacts
make build && make up           # PROFILE=dev by default (adds the stub gateway)
```

> The `.env` copied from the predecessor uses the old database and role
> names (`hospital_rag`, `hrag_*`). Regenerate it from `.env.example`.

Then (Phase 1):

```bash
make migrate                      # creates audit + records tables, RLS, triggers
make ingest-ranking               # 600 patients, role ranking
make ingest-ablation              # 7,529 patients, role ablation
```

Guideline corpus (Phase 2):

```bash
make prepare-guidelines           # validate manifest.json
make fetch-layout-models          # once, with network (or reuse the model cache volume)
make ingest-guidelines            # layout parse + VLM (cached) + chunk + embed + index
make carry-over-confirmations     # dry run; ARGS=--apply to confirm identical held chunks
```

Then sign in at `https://localhost/login` with `ADMIN_USERNAME` /
`ADMIN_PASSWORD` and open **Corpus review** to confirm or reject any held
chunk. To reproduce the predecessor's corpus exactly (the gold set matches
chunk text), set: `INGEST_VLM_TABLES=on`,
`INGEST_VLM_PROSE=ocr_only`,
`VISION_MODEL_ID=qwen3.6:35b`, `MODEL_ID=qwen3.6:35b`,
`EMBEDDING_BACKEND=local`, `EMBEDDING_MODEL_ID=BAAI/bge-large-en-v1.5`.

Retrieval (Phase 3) has no CLI of its own: it is the library both studies
call (`app.retrieval.hybrid.HybridRetriever`, ARCHITECTURE.md §7). It needs
`SAPBERT_BACKEND=local` and `SAPBERT_MODEL_ID` (the predecessor used
`cambridgeltl/SapBERT-from-PubMedBERT-fulltext`, in the model cache);
`RERANKER_*` only if a config sets `rerank: true`. The reviewer study reads
`data/selected_retrieval_config.yaml`, written after the evaluation study.

Evaluation study (Phase 4), with records and corpus ingested:

```bash
make ablation ARGS="--limit 50"   # smoke run (labelled limited)
make ablation                     # all 7,529 records x 4 areas x 24 configurations x K
make ablation ARGS="--resume <run_id>"
make ablation-plots RUN_ID=<run_id>
make ablation ARGS="--summarize-only <run_id>"   # recompute summary + figures from saved rows
make model-ablation               # retained encoder comparison (SapBERT / MedCPT / BGE + BM25)
make provenance                   # pin data/PROVENANCE.json after a run
```

Outputs go to `backend/results/ablation/<run_id>/` (`configuration.json`,
`per_query_results.jsonl`, `statistical_summary.json`, five PNGs:
`recall_at_k_vs_bm25_weight_by_k.png`, `recall_at_k_by_bm25_weight.png`,
`mrr_at_k_vs_bm25_weight_by_arm.png`, and, for the two gold-size-normalised
secondary metrics, `capped_recall_at_k_by_bm25_weight.png` and
`ndcg_at_k_by_bm25_weight.png`). Recall@K stays the primary metric. Rows
carry no query text. A run refuses to start if `query_areas.yaml`,
`area_reference_sets.yaml` or `clinical_concepts.yaml` is not attested, if a
gold passage is not retrievable, or with `SAPBERT_BACKEND=stub`. The model
ablation also needs `MODEL_ABLATION_BACKEND=local` and `MEDCPT_*_MODEL_ID`
(the predecessor used `ncbi/MedCPT-Query-Encoder` /
`ncbi/MedCPT-Article-Encoder`, in the model cache). To freeze the reviewer
study's retrieval, copy `data/selected_retrieval_config.example.yaml` to
`data/selected_retrieval_config.yaml` and fill it from the run (OQ-3).

Patient-record ingestion refuses unless the `DATASET.md` attestation is complete and names
the file, the file matches its role, and the two files share no patient key.
Re-running is a no-op for unchanged records. `make ingest-ranking
ARGS=--dry-run` validates and prints counts without writing.

Run `make help` for every target.

## Key environment variables

See `.env.example` for the full list. Study-critical:

| Var | Default | Meaning |
|---|---|---|
| `MODEL_ID`, `VISION_MODEL_ID`, `SAPBERT_MODEL_ID`, `RERANKER_MODEL_ID` | `<set-me>` | model ids; placeholders block use |
| `ABLATION_K_VALUES` | `2,4,…,20` | K grid |
| `ABLATION_BM25_WEIGHT_VALUES` | `0.0,0.2,…,1.0` | Level 3 weights |
| `SAPBERT_BACKEND` | `stub` | `local` for real runs; `stub` = fake vectors for tests |
| `ENCODER_DEVICE` | `auto` | SapBERT / MedCPT device |
| `ABLATION_AREA_QUESTION_REPEATS` | `3` | times a query carries its area opening |
| `ABLATION_MRR_K` | `12` | headline K for contrasts and MRR (OQ-10) |
| `ABLATION_FIGURE_K_VALUES` | `4,6,8,10` | K lines in the Recall@K-by-arm figure |
| `ABLATION_MRR_K_VALUES` | `4,6,8,10` | MRR@K panels and the lowest-adequate-K comparison |
| `SELECTED_RETRIEVAL_CONFIG_PATH` | `data/selected_retrieval_config.yaml` | frozen config for the reviewer study |
| `IRR_MIN_RATERS` | `3` | ratings before archive |
| `FORCED_REASON_BLOCK_SIZE` / `_PER_BLOCK` | `20` / `10` | forced-reason sampling |
| `STUDY_SEED` | set by operator | seeds all randomness |

## Testing

`make test`, `make lint` and `make typecheck` run in a local venv at
`backend/.venv` (gitignored):

```bash
cd backend
python3.11 -m venv .venv
# core deps from the lock, without the torch/CUDA stack (not needed for tests)
grep -viE '^(torch|nvidia-|triton|sentence-transformers|transformers|tokenizers|safetensors|huggingface-hub|scikit-learn|scipy|cuda-)' \
  requirements-lock.txt > /tmp/req-core.txt && .venv/bin/pip install -r /tmp/req-core.txt
.venv/bin/pip install --no-deps -e .
cd .. && PATH=backend/.venv/bin:$PATH make test lint typecheck
```

Unit tests are offline. Tests that read the real datasets skip when the CSVs
are absent. Postgres integration tests run only with `TEST_DATABASE_URL`;
see `backend/tests/integration/README.md`.
