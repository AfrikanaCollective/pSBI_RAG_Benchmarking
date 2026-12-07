# ARCHITECTURE.md — pSBI RAG study platform

**Status:** Draft for Phase 0 checkpoint · **Last updated:** 2026-11-25

Requirements: [PRD.md](PRD.md). Short form:
[ARCHITECTURE-ESSENTIALS.md](ARCHITECTURE-ESSENTIALS.md). Judgment calls:
[DEVIATIONS.md](DEVIATIONS.md). Predecessor (read-only reference for
porting): `/home/ttuti/BRIDGE3.0/Hospital_RAG_Platform`.

---

## 0. Hard rules

See [CLAUDE.md §3](CLAUDE.md). In short: attested de-identified data only and
handled as PHI; ranking and ablation datasets never mix; RAG-on responses
report and cite, pass the grounding gate and the wording filter; RAG-off is
a blinded study comparator for the treatment query only; reviewers are blind
to the arm and never see both arms of one patient's treatment query; the CDS
boundary is hard; no hardcoded model ids; append-only audit; no PHI egress.

---

## 1. Overview (ARCH-001)

```
                 data/excerpt_guidelines/*.pdf + manifest.json
                                   │
                    ┌──────────────▼───────────────┐
                    │ Guideline ingestion (worker) │  layout parse · OCR · VLM
                    │  → chunks (Postgres corpus)  │  transcription · chunking
                    │  → vectors + BM25 (Qdrant)   │  held chunks → CorpusReview
                    └──────────────┬───────────────┘
                                   │ corpus snapshot
        ┌──────────────────────────┼───────────────────────────┐
        │                          │                           │
ablation_rag_dataset.csv           │                ranking_dataset.csv
        │                          │                           │
┌───────▼─────────┐                │                 ┌─────────▼──────────┐
│ Evaluation study│  results/      │  frozen config  │ Response generation│
│ L1 × L2 × L3    ├────────────────┼────────────────►│ (batch, orchestrator│
│ Recall@K, MRR   │  ablation/     │  (OQ-3)         │  graph; RAG on/off)│
└─────────────────┘                │                 └─────────┬──────────┘
                                   │                           │ 1,800 responses
                                   │                 ┌─────────▼──────────┐
                                   │                 │ Reviewer workflow  │
                                   │                 │ rubric + accept    │
                                   │                 │ blinding · 3 raters│
                                   │                 │ → archive + IRR    │
                                   │                 └────────────────────┘
```

There is no live query path (PRD-NG-001). The API serves only the reviewer
and admin UIs.

---

## 2. Stack (ARCH-002)

| Layer | Choice | Why |
|---|---|---|
| Backend | Python 3.11 + FastAPI | Pydantic schemas, ML ecosystem; reused code |
| RDBMS | PostgreSQL 16, schemas `corpus`, `records`, `memory`, `eval`, `audit`, `iam` | one system of record; RLS; LangGraph checkpointer |
| Vector store | Qdrant (self-hosted) | dense + sparse with payload filtering |
| Async | Redis + Celery | ingestion and batch generation jobs |
| Orchestration | LangGraph with Postgres checkpointer | typed state, deterministic routing |
| LLM | `LLMGateway` → self-hosted gateway (`MODEL_ID` + fallbacks); vision model for transcription | config-driven; no PHI egress |
| Embeddings | Local, config id; SapBERT for the study channel | no hardcoded model |
| Reranker | Local cross-encoder, config id | precision for citation-grade grounding |
| Auth | HS256 session token; Google / email + password / `.env` admin; consent → registration → approval | reviewer onboarding |
| Frontend | React + Vite + TS behind nginx | reviewer and admin pages |
| Deploy | docker-compose, one host; `stub` LLM gateway profile | offline dev/CI |

Dropped from the predecessor: Keycloak, review webhook, `hitl` schema.

---

## 3. Module map (ARCH-003)

Each row is ported in the phase shown, **only as far as this study needs**,
with its tests. Source paths are relative to the predecessor's `backend/`.

| Module (`backend/app/…`) | Purpose | Ported from | Phase |
|---|---|---|---|
| `config.py`, `logging.py`, `main.py`, `worker.py` | settings, redacting logger, app factory, Celery | same names | 1 |
| `provenance.py`, `scripts/provenance.py` | pin data hashes + git commit | same names | 4 |
| `crypto/` | `CryptoProvider` envelope encryption | `app/crypto/` | 1 |
| `audit/` | append-only hash-chained audit | `app/audit/` | 1 |
| `db/` | models (one file per schema), session; each phase adds its tables + migration | `app/db/` (reduced) | 1+ |
| `schemas/` | Pydantic models incl. `record.py` v1.4.0 | `app/schemas/` (reduced) | 1 |
| `ingestion/eav.py`, `ingestion/records.py`, `ingestion/sources/`, `scripts/ingest_deidentified_records.py` | EAV → record mapping, study labels, attestation guard, dataset role isolation | same | 1 |
| `records/concepts.py` | clinical concept vocabulary (Level 2 enrichment) | `app/records/concepts.py` | 4 |
| `records/access.py`, `records/criteria.py` | field-policy record access, criteria evaluation | `app/records/` | 5 |
| `llm/` | gateway, stub, stub server, usage | `app/llm/` | 2 |
| `auth/tokens.py`, `auth/admin.py`, `auth/rate_limit.py`, `api/deps.py`, `api/routes/auth.py` | session tokens, `.env` admin sign-in (rate-limited, audited), role guards | `app/auth/` (devjwt, rate_limit, admin sign-in), `app/api/deps.py` | 2 |
| `ingestion/` (pdf_parse, chunking, layout/, documents, review, corrections, page_provenance, topics, embed, chunk_persistence, corpus_access, tasks), `scripts/{prepare_sample_guidelines,fetch_layout_models,ingest_manifest_documents,carry_over_review_confirmations}.py` | guideline ingestion (manifest-driven only) | same (no `lineage`, no upload route) | 2 |
| `retrieval/vectorstore.py`, `retrieval/sparse.py` | index side: Qdrant collection, dense + sparse points | same | 2 |
| `citations/` | citation model | `app/citations/` | 2 |
| `retrieval/` (hybrid, corpus, lexical, dense, fusion, retrieval_config, rerank, confidence, conflict, priority, types) | BM25 + SapBERT core for both studies | `app/retrieval/`, `app/eval/unified_ablation/blend.py`, `app/eval/retrieval_tuning/offline_fusion.py`, `app/eval/model_ablation/encoders.py` | 3 |
| `eval/ablation/` (areas, queries, records, reference, metrics, bootstrap, runner, results, summary), `records/concepts.py`, `records/features.py`, `scripts/{run_ablation,plot_ablation}.py` | four-level ablation, metrics, bootstrap, query construction | `app/eval/unified_ablation/`, `ablation_config.py`, `metrics.py`, `bootstrap.py`, `question_gen/areas.py`, `area_reference.py`, `retrieval_tuning/offline_fusion.py` | 4 |
| `eval/model_ablation.py`, `scripts/run_model_ablation.py` (orchestration ablation: OQ-9) | retained on-demand studies | `app/eval/model_ablation/`, `app/eval/orchestration_ablation/` | 4 |
| `agents/`, `scope/`, `memory/`, `grounding/` | orchestrator graph, scope classifier, synthesis, citation verifier, wording filter, memory, CDS stubs | same (no `/query` wiring) | 5 |
| `eval/generation/` | batch generation of the 1,800 responses; RAG-off prompt | adapted from `app/eval/rag_vs_norag/` (answer, combined, retrieval), `app/eval/auto_seed.py` | 5 |
| `auth/` (rest) | reviewer accounts (Google / email + password), consent, registration, approval | `app/auth/` | 6 |
| `review/` | queue, assignment, blinding, forced reasons, rubric, IRR, archive | `app/rubric/` minus triage; blinding and forced reasons are new | 6 |
| `api/routes/` | `health` (1); `auth` (admin sign-in), `corpus` (2); reviewer `auth`, `admin`, `review_queue`, `rubric` (6) | same (no `query`, `conversations`, `hitl`, `eval`, `ingest`) | 1/2/6 |

**Not ported:** `api/routes/query.py`, `conversations.py`, `hitl.py`,
`hitl/` (escalation queue and SLA), `eval/triage.py`,
`data/triage_mortality.yaml` usage, synthetic record generator,
`question_gen` LLM narrative generation, `retrieval_tuning` sweep (subsumed by
Level 3), `rag_vs_norag` stages 0–5 as a standalone study.

Frontend pages: Login (admin sign-in) and CorpusReview in Phase 2; Register,
Consent, Pending, Review, Rate, Admin and reviewer sign-in in Phase 6.
Dropped: Query, Escalations.

---

## 4. Data model (ARCH-004)

Schemas created by `deploy/postgres/init/01_schemas_roles.sh`; tables by
Alembic. `0001_initial` (Phase 1) creates `audit` and `records` with RLS,
the audit append-only trigger and the role-immutability trigger; later
phases add their own migrations.

| Schema | Tables (main) |
|---|---|
| `corpus` | `document`, `document_version`, `chunk` (review state in `chunk.meta.review_status`); migration `0002_corpus` |
| `records` | `patient` (`mrn_enc`, unique `mrn_hash`, `dataset_id`, immutable `dataset_role ∈ {ranking, ablation}`), `patient_record` (`payload_enc`, `payload_hash`, `field_index`, `triage_stratum`, `is_negative`); `record_field_policy` added in Phase 5 |
| `memory` | `conversation`, `message` (one per generation run), `patient_context`, `langgraph_checkpoint` |
| `eval` | `study_query`, `response`, `generation_attempt`, `blind_group`, `rater_exposure`, `review_batch`, `rating_round`, `rubric_domain`, `rubric_rating`, `reason_schedule`, `irr_snapshot` |
| `audit` | `audit_event` (append-only, `prev_hash`/`row_hash`) |
| `iam` | `user`, `role`, `registration`, `consent`, `record_field_policy` |

Key `eval` entities (detail in §10):

- `study_query`: `(patient_id, query_type ∈ {combined, treatment})`, text,
  prompt and query versions.
- `response`: `(study_query_id, arm ∈ {rag_on, rag_off})`, `answer_enc`,
  segments, retrieval snapshot, model ids, gate result, compute record,
  `attempt_count`, `status ∈ {generating, queued, archived, flagged}`,
  `blind_group_id`.
- `generation_attempt`: every attempt per response with verdict, failure
  reason and compute record. The `arm` column
  is never serialised to reviewer-facing APIs.
- `blind_group`: one per treatment `study_query`; groups its two responses.
- `rater_exposure`: `UNIQUE (rater_id, blind_group_id)`. Written when a
  reviewer is first assigned or opens a response in the group.
- `rating_round`: `UNIQUE (response_id, rater_id)`; accept action,
  `reason_required`, `reason_enc`.

---

## 5. Patient data (ARCH-005)

- **Admission:** `ingest_deidentified_records` requires a complete
  `DATASET.md` attestation and a `--role {ranking|ablation}` flag bound to
  the file name. It refuses if any key already exists under the other role.
- **Mapping:** EAV `key, field_name, field_value, context` → canonical
  `PatientRecord` v1.4.0 via `field_mapping.yaml`. `NA` / absent = not
  assessed (no item); `FALSE` = assessed-negative (item, `present=False`);
  `TRUE` = assessed-positive.
- **Negatives:** `triage_category = "None"` → `is_negative = true`,
  `triage_stratum = "None"`. The mapping's `study_labels` section replaces
  the predecessor's `none_literal_to_null` (DEVIATIONS #6). `NA` means
  unrecorded; any other unexpected value aborts ingestion.
- **Triage isolation:** triage is not in the payload at all (record schema
  1.5.0 removed `Encounter.triage_category`); it lives only in
  `patient_record.triage_stratum` / `is_negative` (DEVIATIONS #29).
- **Safeguards:** role ↔ file binding; `DATASET.md` must name the file;
  cross-file key check; unique `mrn_hash` in the database; a trigger makes
  `dataset_role` immutable; contiguous keys and unique
  `(key, field_name)` enforced; idempotent re-ingest via a keyed payload
  fingerprint; one audit event per batch with counts only.
- Current files (2026-11-25 export):

  | File | Patients | Per triage category | Negatives |
  |---|---|---|---|
  | `ranking_dataset.csv` | 600 | 100 × 5 | 100 |
  | `ablation_rag_dataset.csv` | 7,529 | Critical 1,176 · Substantial 2,066 · Moderate 1,184 · Low 1,430 · Minimal 264 | 1,409 |

---

## 6. Guideline ingestion (ARCH-006)

Reused from the predecessor essentially unchanged.

- Operator manifest (`data/excerpt_guidelines/manifest.json`) supplies
  title, publisher, version, licence, `format_profile`, `source_pages`,
  `exclude_sections`, `retrieval_priority`, `table_sources`.
- `INGEST_PARSER=layout`: Docling layout + pdfplumber + RapidOCR, `pypdf`
  fallback; boilerplate detection; heading reconstruction; tables split by
  row group under `INGEST_TABLE_MAX_TOKENS`; flowcharts as atomic chunks with
  verified edges.
- Image-model transcription of tables (and prose where configured) through
  the gateway vision endpoint; always held and cross-checked against OCR;
  cached by content hash in `data/ingest_artifacts/vlm_cache/`.
- Structure-aware chunking by `format_profile`
  (`grade_recommendations` / `clinical_protocol` / `narrative`), 350–600
  tokens, ~15% prose overlap (overlap has no citation authority).
- Held content (OCR digits, VLM text, low parse quality) stays
  `review_status = pending` until an admin confirms it in CorpusReview.
  Only text-layer, OCR, attested-correction or verified-structure text is
  citable; model-generated text never is.
- `full` originals in `data/guideline_sources/` are never scanned.
- **Only ingestion path:** `make ingest-guidelines` reads `manifest.json`
  (no upload endpoint), so the corpus is reproducible from files + manifest.
  Admin confirmations of held chunks can be carried over from an export
  when the text is identical (`make carry-over-confirmations`).
- **Reproducibility check:** the gold set in `data/area_reference_sets.yaml`
  matches chunks by `text_sha256`, so a re-ingest must reproduce chunk text
  byte for byte; Phase 2 verifies this against the predecessor's corpus.

---

## 7. Retrieval (ARCH-007)

One core for both studies (`app/retrieval/hybrid.py:HybridRetriever`,
DEVIATIONS #48). Built once per run from Qdrant: the retrievable corpus
(active version, not held or excluded) is loaded into memory with its
indexed term counts, and SapBERT encodes every chunk's text.

- **Channels:** lexical = Okapi BM25 (`k1` 1.2, `b` 0.75; or TF x IDF) over
  the indexed, unstemmed term counts; dense = SapBERT [CLS] cosine. Both
  score every retrievable chunk; IDF and lengths come from that set only
  (#47). The BGE vectors in Qdrant are not used by retrieval.
- **Fusion:** min-max normalised weighted sum, `score = w·bm25 + (1−w)·sapbert`,
  `w = bm25_weight` (or weighted RRF). `w = 1.0` / `0.0` rank only the chunks
  the remaining channel matched (#46). Ties break by chunk text hash.
- **`RetrievalConfig`** (`retrieval_config.py`): `bm25_weight`, `fusion`,
  `lexical_scorer`, `top_k`, `selection` (`fused` = first `top_k` of the
  fused ranking; `per_guideline` = per-document cap in manifest
  `retrieval_priority` order, split-table limit), `rerank` (cross-encoder
  over the first `candidate_k`), `min_score`. Defaults: fused, no rerank, no
  floor (#49, OQ-8).
- **Output:** `RetrievalItem`s plus a snapshot (config, corpus fingerprint =
  hash of sorted chunk text hashes, model ids, per-chunk bm25 / sapbert /
  fused / rerank scores, confidence verdict, conflict flags). The query text
  is in the snapshot; the audit event (`action=retrieval`) holds only its hash.
- **Confidence** is recorded, never blocks (#50). **Conflicts** (same section
  in two active versions; lexical negation contradiction) are recorded.
- The reviewer study reads one frozen config file
  (`data/selected_retrieval_config.yaml`, with `source_run_id`,
  `selection_rule`, `attested_by`, `attested_on`) produced from the
  evaluation study (OQ-3); `load_selected_config` refuses it missing or
  unattested.

---

## 8. Evaluation study (ARCH-008)

Offline, on `ablation_rag_dataset.csv` only. Never CI-gated.

**Queries.** For each record × each of the four areas in
`data/query_areas.yaml`, a deterministic query is built from the area's
opening text (written `ABLATION_AREA_QUESTION_REPEATS` = 3 times; the
lexical channel weights its terms by 3) and the record facts the area lists
(`app/eval/ablation/areas.py`, `queries.py`). No LLM is used to build
ablation queries. Records are read from `dataset_role = 'ablation'` only.

**Levels.**

| Level | Conditions | Mechanism |
|---|---|---|
| L1 query construction | `present_only` · `all_assessed` | `present_only` drops assessed-negative findings from the query; `all_assessed` includes them as negated findings. Not-assessed fields are never included. |
| L2 vocabulary enrichment | `enriched` · `raw` | `enriched` appends concept labels and synonyms from `data/clinical_concepts.yaml` (scope `area`: only concepts on fields the area's query states); `raw` switches the component off. |
| L3 fusion weight | `bm25_weight ∈ {0.0, 0.2, 0.4, 0.6, 0.8, 1.0}` | 0.0 = SapBERT only, 1.0 = BM25 only (channel removed); 0.2–0.8 = sensitivity sweep. |

24 configurations × K ∈ {2, 4, …, 20}. The predecessor's `area_question` L1
condition is dropped.

**Gold.** `data/area_reference_sets.yaml`: the attested set of relevant
chunks per area. Recall@K = |retrieved@K ∩ gold| / |gold|.

**Statistics.** Primary Recall@K; secondary MRR@12. Paired bootstrap
(same query indices resampled for both arms) CIs and two-sided p-values for
L1, L2 and L3-endpoint contrasts. The weight sweep is descriptive; a
post-hoc best weight is labelled post hoc with a winner's-curse caveat.
Strata: overall, per area, negatives vs positives. All 7,529 records are
used (no split, no near-duplicate filter).

**Exclusions.** A query with no scorable result (empty retrieval, query
construction error) is excluded from that arm's metrics but recorded in
`per_query_results.jsonl` with `excluded = true` and a reason;
`statistical_summary.json` reports exclusion counts by arm, K, area and
stratum. Paired contrasts use only queries scorable in both arms, and say
how many were dropped.

**Outputs.** `backend/results/ablation/<run_id>/configuration.json`
(settings, file hashes and attestations, corpus fingerprint and chunk order,
gold as corpus indices), `per_query_results.jsonl` (one row per query × L1 ×
L2 × weight: query hash, top-20 chunk indices, Recall/MRR/Hit/capped
Recall/nDCG per K, or
`excluded` + reason; no query text, DEVIATIONS #51),
`statistical_summary.json` (per stratum: L1, L2, L3-endpoint contrasts and
all 24 configuration means at the headline K; overall: L3 curves, weight × K
grid, all configurations × K, post-hoc best weight, MRR K selection;
exclusions; capped Recall@K and nDCG@K, normalised for gold-set size, get the
same contrasts as Recall, which stays primary, DEVIATIONS #63), figures (Recall@K vs weight, a line per K in
`ABLATION_FIGURE_K_VALUES` = 4, 6, 8, 10, a panel per L1 × L2 arm; Recall@K
vs K, a line per weight, a panel per arm; MRR@K vs weight by arm, a panel per K in
`ABLATION_MRR_K_VALUES` = 4, 6, 8, 10; capped Recall@K and nDCG@K vs K, a
line per weight, a panel per arm, one figure each). Runs are resumable (`--resume RUN_ID`) and deterministic.

**Retained studies.** `model_ablation` (`app/eval/model_ablation.py`) runs
on demand on the same queries and gold: SapBERT, MedCPT, SapBERT + MedCPT
and BGE, each RRF-fused with Okapi BM25, raw and enriched (DEVIATIONS #53).
`orchestration_ablation` is not ported pending OQ-9.

---

## 9. Response generation (ARCH-009)

Batch job over `ranking_dataset.csv` (Celery or CLI), using the frozen
retrieval config. Per patient:

| Response | Query | Arm | Path |
|---|---|---|---|
| R1 | combined (assessment + severity + investigations) | rag_on | orchestrator graph |
| R2 | treatment (`antibiotic_course`) | rag_on | orchestrator graph |
| R3 | treatment (`antibiotic_course`) | rag_off | study prompt, no retrieval |

**RAG-on path (orchestrator graph).** scope classifier → patient-record agent
(authorised fields only; no `triage_stratum`) → retrieval agent → guideline
synthesis (fixed headings; claim segments with verbatim quotes) → citation
verifier (snapshot resolution, verbatim quote, entailment, wording) →
assemble + disclaimer. Memory: each run is a `memory.conversation` with its
messages and checkpoint; non-diagnostic per-patient context
(`guideline_match`, `stage_classification`, `missing_info`) may be written;
recommendation-shaped writes are rejected.

**RAG-off path.** Same question text, study-only prompt in
`backend/app/eval/generation/prompts/`, no retrieval, wording filter, then
disclaimer.

**Failures: regenerate and include.** Every patient and all three
responses are included. A RAG-on response that fails the grounding gate or
wording filter, or is routed to `scope_boundary`, and a RAG-off response
that fails the wording filter, is regenerated (new attempt, same inputs)
until it passes, up to `GENERATION_MAX_ATTEMPTS` (default 5). Each attempt is
kept (`eval.generation_attempt`: verdict, failure reason, compute), so
failure rates are reportable. If the cap is reached the run stops for that
patient and flags it to the operator (OQ-7); nothing is silently dropped and
no failing attempt is ever shown to reviewers. The escalation agent records
attempt outcomes instead of opening a human queue.

**Negatives.** Correct outcome: report what the guidelines say for a baby
with no signs of infection, no treatment/severity content beyond cited text
(RAG-off exempt from the cited-text limit).

**Stored per response:** `answer_enc`, segments, citations, retrieval
snapshot (chunk ids + scores), model ids, prompt version, gate verdict,
compute record (per-call tokens, latency, backend).

---

## 10. Reviewer workflow (ARCH-010)

**Onboarding.** Consent text from `data/reviewer_consent.yaml` (attested) →
registration → admin approval → `reviewer` role. Preview accounts
(`REVIEW_PREVIEW_EMAILS`) see items but are never assigned and cannot rate.

**Rating.** One `rating_round` per (response, reviewer): 11 rubric domains
(5-point Likert, anchors in `eval.rubric_domain`) + one accept action.

**Accept axis.**

| Action | Reason |
|---|---|
| `full_accept` | none |
| `partial_accept` / `reject` / `out_of_scope` | optional free text, **required when the forced-reason schedule says so** |

No answer editing (PRD-NG-007). The accept action does not change the
response; it is a rating.

**Forced-reason schedule (ARCH-011).** One global counter per action
(`partial_accept`, `reject`, `out_of_scope`) **across all reviewers**:
submissions of that action are numbered `n = 0, 1, 2, …`. Block
`b = n // 20`. For each block a seeded RNG
(`seed = H(STUDY_SEED, action, b)`) picks 10 of the 20 positions as
reason-required. Allocation happens **at submit**, under a row lock on the
action's counter (`eval.reason_schedule`): if position `n` requires a reason
and none was given, the API returns 422 without consuming `n` and the UI asks
for a reason; otherwise the rating is saved with `n` and
`reason_required`. Deterministic, concurrency-safe and auditable. Voluntary
reasons are always kept.

**Queue and archiving (ARCH-012).** A response is open while it has fewer
than `IRR_MIN_RATERS` (3) distinct ratings. At the third, it is archived:
`status = archived`, ratings frozen, per-domain IRR snapshot written. Open
items others have started come first, then fresh items; batches of
`REVIEW_BATCH_SIZE`; one draft at a time.

**Blinding and arm exclusion (ARCH-013).**
- Reviewer-facing serialisers have no `arm` field; R2 and R3 share one
  display template, the same heading and the same disclaimer. How citations
  are presented so the arm is not obvious is OQ-1.
- R2 and R3 of one patient form a `blind_group`. On first assignment or
  open of either, an `eval.rater_exposure (rater_id, blind_group_id,
  response_id)` row is inserted; the unique constraint makes a second arm
  impossible. Queue listing, item fetch and rating submit all filter on
  exposure; a fetch of the other arm returns 404.
- Each blind group needs 6 distinct reviewers. With 600 patients:
  1,800 responses, 5,400 ratings.

**IRR (ARCH-014).** Krippendorff's alpha, ordinal, per domain, over archived
responses; reported per query type, per arm, positives vs negatives.
Per-response alpha is indicative only.

---

## 11. Security (ARCH-015)

- TLS at nginx; private compose network; Postgres, Redis, Qdrant
  authenticated.
- Envelope encryption (`CryptoProvider`, AES-256-GCM, KEK from
  `SECRETS_BACKEND`): `patient_record.payload_enc`, `patient.mrn_enc`,
  `patient_context` payloads, `message.content_enc`, `response.answer_enc`,
  `rating_round.reason_enc`, audit text.
- RBAC route guards + RLS on `records.*` and `memory.patient_context`;
  `record_field_policy(role, purpose, field_path)`.
- Audit: append-only, hash-chained; one event per record access, retrieval,
  generation, rating, registration decision, chunk confirmation, config
  change, sign-in.
- No PHI in logs; patient-record vectors off; no training.

---

## 12. Config (ARCH-016)

All in `backend/app/config.py`, documented in `.env.example`. Study-critical
values:

| Var | Default |
|---|---|
| `ABLATION_K_VALUES` | `2,4,6,8,10,12,14,16,18,20` |
| `ABLATION_BM25_WEIGHT_VALUES` | `0.0,0.2,0.4,0.6,0.8,1.0` |
| `ABLATION_MRR_K` | `12` |
| `ABLATION_FUSION` | `minmax` |
| `ABLATION_LEXICAL_SCORER` | `okapi` |
| `ABLATION_ENRICHMENT_SCOPE` | `area` |
| `IRR_MIN_RATERS` | `3` |
| `REVIEW_BATCH_SIZE` | `12` |
| `FORCED_REASON_BLOCK_SIZE` / `FORCED_REASON_PER_BLOCK` | `20` / `10` (global per action) |
| `GENERATION_MAX_ATTEMPTS` | `5` |
| `STUDY_SEED` | operator-set |
| `SELECTED_RETRIEVAL_CONFIG_PATH` | `data/selected_retrieval_config.yaml` |

---

## 13. Phases (ARCH-017)

| Phase | Scope | Checkpoint evidence |
|---|---|---|
| 0 | Docs, compose, Makefile, `.env.example`, postgres init | operator review of docs |
| 1 | Core: config, logging, crypto, audit, db + initial migration, records ingestion with role check and negative label, health/admin skeleton | both datasets ingested; isolation + audit tests pass |
| 2 | LLM gateway + guideline ingestion (layout, VLM, chunking), corpus routes, CorpusReview page | corpus ingested from cache; held chunks visible |
| 3 | Retrieval | hybrid retrieval tests; smoke retrieval on corpus |
| 4 | Evaluation study (four-level ablation) + retained ablations + plots | first full run with exclusion counts; OQ-3 resolved |
| 5 | Agents, scope, memory, grounding, batch generation (RAG on/off) | all 1,800 responses generated and passing; attempt/failure stats; OQ-1, OQ-2, OQ-7 resolved |
| 6 | Auth, reviewer workflow (queue, blinding, forced reasons, archive, IRR), reviewer frontend | end-to-end review with test accounts; blinding tests pass |
