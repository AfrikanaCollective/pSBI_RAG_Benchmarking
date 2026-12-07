# CLAUDE.md — How to work in this repository

Instructions for any coding agent working on **pSBI RAG**. Read this before
touching code. Keep it short; detail lives in the docs below.

---

## 1. What this project is

A **study platform**, not a clinical product. It answers one research
question set about retrieval-augmented generation (RAG) for **possible serious
bacterial infection (pSBI) in young infants aged 0–59 days**:

1. **Evaluation study** (offline, on `ablation_rag_dataset.csv`): which
   retrieval design finds the right guideline text? A four-level ablation of
   query construction, vocabulary enrichment and BM25/SapBERT fusion weight.
2. **Reviewer study** (on `ranking_dataset.csv`): clinicians rate
   pre-generated RAG responses on an 11-domain rubric and an accept axis.
   For the treatment query only, they also rate responses generated **without**
   retrieval (RAG off), blinded to the arm.

There is **no live question-answering app**. Responses are generated in
batch and put in the review queue.

Read in this order:
1. [ARCHITECTURE-ESSENTIALS.md](ARCHITECTURE-ESSENTIALS.md): start here every session.
2. [PRD.md](PRD.md): requirements (`PRD-###`), non-goals (`PRD-NG-###`), open questions (`OQ-#`).
3. [ARCHITECTURE.md](ARCHITECTURE.md): full design (`ARCH-###`). Load only the section you need.
4. [DEVIATIONS.md](DEVIATIONS.md): every judgment call. Append-only.
5. [README.md](README.md): setup, run, phase status.

Code is **ported module by module** from the predecessor project at
`/home/ttuti/BRIDGE3.0/Hospital_RAG_Platform` (read-only reference; never
edit it). When you port a module, port only what this study needs, port its
tests with it, and note the source path in the module docstring.

---

## 2. Phase-checkpoint protocol (hard rule)

Work runs in phases (see README.md §Status and ARCHITECTURE.md §13). **Each
phase ends at a checkpoint the operator must explicitly approve.** Never
start the next phase without that approval. Never chain phases.

If a requirement conflicts with something found during implementation,
**stop and flag it**. Do not quietly work around it.

---

## 3. Non-negotiable rules

1. **Patient data is operator-attested de-identified data only.** A dataset is
   admitted only with a complete `DATASET.md` attestation and is then handled
   **exactly as PHI**: encrypted at rest, RBAC, audit, no egress, no
   training. Never invent patient data and never commit a dataset file
   (only `DATASET.md` and `field_mapping.yaml` are tracked).
2. **The two datasets never mix.** `ranking_dataset.csv` feeds only the
   reviewer study; `ablation_rag_dataset.csv` feeds only the evaluation
   study. They share no patient keys; ingestion checks this.
3. **No independent clinical advice (RAG-on responses).** Responses *report
   and cite* guideline text ("Guideline X recommends…", never "You should…").
   Enforced in the prompt templates **and** the deterministic wording filter.
   Every response carries a non-removable disclaimer.
4. **Grounding gate (RAG-on responses).** No claim segment reaches a reviewer
   unless its citation resolves to a chunk in that response's retrieval
   snapshot and its verbatim quote supports it.
5. **RAG-off is a study comparator only.** It exists only for the treatment
   query in the reviewer study. Its prompt lives under `backend/app/eval/`,
   never under `backend/app/agents/prompts/`. It passes the wording filter but
   not the grounding gate (nothing to cite).
6. **Reviewer blinding.** Reviewers never see whether a response was
   generated with RAG on or off, and a reviewer who has opened one arm of a
   patient's treatment query can never see or rate the other arm.
7. **The CDS boundary is hard.** Autonomous next-step recommendation from
   patient data and local adaptation of guidelines are **not implemented**.
   `local_adaptation_agent.py` and `next_step_recommender.py` are empty stubs;
   never add logic to them. `triage_category` never reaches retrieval or a
   prompt.
8. **No hardcoded model names.** All model ids come from config
   (`backend/app/config.py`) with placeholder defaults. Never guess a model id.
9. **Audit is append-only.** The app role has no UPDATE/DELETE on `audit.*`.
10. **PHI never leaves the deployment.** Model calls go only to the configured
    self-hosted gateway or local models. Logs are PHI-redacted.

---

## 4. Conventions

```
backend/app/            FastAPI app + services (see ARCHITECTURE.md §3 module map)
backend/app/db/models/  SQLAlchemy models, one file per Postgres schema
backend/app/schemas/    Pydantic models
backend/scripts/        operator CLIs (ingest, run studies, seed queue, plots)
backend/tests/          pytest (offline)
backend/results/        study outputs (gitignored)
frontend/src/           React + Vite + TS: reviewer + admin pages only
data/                   operator-attested config YAML, corpus, datasets
deploy/                 nginx, postgres init, dev TLS
```

- **Python 3.11+**, ruff (format + lint), mypy. Typed code.
- FastAPI routes are thin; logic lives in service modules.
- SQLAlchemy 2.0, Alembic migrations, Pydantic v2.
- Deterministic code, not model calls, for: scope classification, thresholds,
  citation resolution, quote integrity, wording filter, queue assignment,
  blinding, forced-reason sampling.
- Every LLM call goes through `app/llm/gateway.py:LLMGateway`.
- Reference `PRD-###` / `ARCH-###` in module docstrings and in tests.

## 5. Testing

- `make test` runs pytest offline (stub gateway, fixture fakes). No network.
- Every requirement implemented gets at least one test, in the same change.
- **Gating tests** (must always pass):
  - wording filter rejects directive phrasing;
  - grounding gate rejects unresolved / non-verbatim citations;
  - disclaimer present on 100% of generated responses;
  - audit has no UPDATE/DELETE path;
  - scope classifier routes next-step / local-adaptation requests to
    `scope_boundary`;
  - reviewer blinding: no API path reveals the RAG arm, and a reviewer can
    never fetch both arms of one patient's treatment query;
  - dataset isolation: ranking and ablation keys never overlap.

## 6. Docs to keep current (staleness is a defect)

- **README.md**: any change to functionality, env vars, setup or phase status.
- **ARCHITECTURE-ESSENTIALS.md**: in sync with ARCHITECTURE.md.
- **DEVIATIONS.md**: append an entry the moment a judgment call is made.
  Never edit or delete past entries (add a superseding entry instead). Keep
  each entry short: decision, why, where.

## 7. Secrets

`.env` is gitignored; `.env.example` is the committed template and must never
hold real credentials. The dev KEK (`backend/secrets/dev_kek.bin`) is for dev
only. TLS keys and certs in `deploy/tls/` are gitignored.

## 8. Commits

Work on a branch, not `master`/`main`. Commit or push only when the operator
asks. Reference requirement IDs in commit messages.
