# DEVIATIONS.md — judgment calls (append-only)

One entry per decision. **Never edit or delete an entry**; supersede it with a
new one that names the old number. Keep entries short: decision, why, where.
Predecessor decisions are cited as `HRP#n` (Hospital_RAG_Platform
DEVIATIONS.md).

Format: `#n · YYYY-MM-DD · source (operator | claude) · title`, then the
decision and the reason.

---

**#1 · 2026-11-25 · operator · Fresh lean rebuild.** The predecessor became
unmanageable. The copied `backend/app`, `backend/scripts`,
`backend/tests`, `backend/alembic` and `frontend/src` were deleted; modules
are ported one at a time from `/home/ttuti/BRIDGE3.0/Hospital_RAG_Platform`
(read-only). Kept as copied: `data/`, `deploy/`, backend packaging files,
frontend tooling.

**#2 · 2026-11-25 · operator · Scope.** pSBI in infants 0–59 days only. Study
platform (evaluation + reviewers). No live Ask/query app.

**#3 · 2026-11-25 · operator · Datasets.** `ranking_dataset.csv` (600) →
reviewer study; `ablation_rag_dataset.csv` (7,529) → evaluation study. They
replace `rag_dataset.csv` and `rag_dataset_negative_cases.csv`; same source
and same attestation. Verified 2026-11-25 (16:22 export): no shared keys;
every patient has a triage row and full demographics, vitals, signs,
interventions and maternal fields.

**#4 · 2026-11-25 · operator · Negatives.** `triage_category = "None"` marks
a negative case (does not qualify as pSBI): 100 in ranking, 1,409 in
ablation. Observed: negatives have almost no medication rows (4 and 33, all
`FALSE`) and none has `antibiotics = TRUE`; treated as expected.

**#5 · 2026-11-25 · claude · Dataset attestation file updated.**
`DATASET.md` renamed from `newborn_nbu_2021` and its file list and counts
updated to the two new files. The attestation front matter is unchanged
(operator: same source, same details).

**#6 · 2026-11-25 · claude · Negative label replaces null mapping.** The
predecessor mapped a literal `"None"` triage value to null
(`none_literal_to_null`), which would make negatives look like "triage not
recorded". Phase 1 maps it to `is_negative = true` and
`triage_stratum = "None"`. `field_mapping.yaml` changes with the Phase 1
EAV port.

**#7 · 2026-11-25 · operator · Modules kept and dropped.** Kept: guideline
ingestion (layout + VLM + chunking), retrieval, memory, orchestrator graph,
scope classifier, the two CDS stubs, model and orchestration ablations,
CorpusReview page. Dropped: live answer path and `/query`, Ask page,
`eval/triage`, triage/mortality acceptability question.

**#8 · 2026-11-25 · claude · HITL escalation queue dropped.** Without a live
path there is no one to escalate to in real time. Gate failures and
`scope_boundary` routings during batch generation are recorded on the
response (`status = excluded`) by the escalation agent; no `hitl` schema,
SLA or Escalations page. Supersedable if the operator wants human review of
failures.

**#9 · 2026-11-25 · operator · Ablation structure.** L1 present-only vs
all-assessed; L2 enrichment on vs off; L3 `bm25_weight` endpoints 0.0/1.0
(channel removal) and middle weights 0.2–0.8 step 0.2 (sweep). SapBERT
weight = 1 − `bm25_weight`. K values kept from the predecessor
(2–20 step 2). Four query areas unchanged.

**#10 · 2026-11-25 · claude · `area_question` L1 condition dropped.** The
predecessor had a third L1 condition; the operator's structure has two.
24 configurations. Other predecessor defaults kept: min-max fusion, Okapi
BM25, enrichment scope `area`, MRR@12 secondary (HRP#183, #201, #207).

**#11 · 2026-11-25 · operator · Two query types per record.** (a) combined
assessment + severity classification + investigations, one response;
(b) treatment (`antibiotic_course`) alone.

**#12 · 2026-11-25 · claude · Combined query needs revision.**
`data/combined_query.yaml` (HRP#339) covers four areas. A three-area version
is needed and must be re-attested before Phase 5 (OQ-2).

**#13 · 2026-11-25 · operator · RAG vs no-RAG moves into the reviewer study.**
Not part of the evaluation study. Treatment query only: rated with RAG on and
RAG off. A reviewer who rates one arm cannot see or rate the other arm of the
same query.

**#14 · 2026-11-25 · claude · Arm exclusion is enforced at first exposure.**
The rule applies from the moment a reviewer is assigned or opens either arm,
not only after rating, so seeing an arm without rating it still blocks the
other. Enforced by a unique `(rater_id, blind_group_id)` constraint. Each
treatment query needs 6 distinct reviewers; minimum reviewer pool is 6.

**#15 · 2026-11-25 · operator · Blinded to arm.** Reviewers are not told
whether RAG was on. Supersedes HRP#329 (open "generated without guideline
retrieval" label). Display format that keeps blinding real is open (OQ-1).

**#16 · 2026-11-25 · operator · Checks on reviewer-facing responses.** RAG-on
responses pass the citation verifier and the wording filter; RAG-off pass the
wording filter only (as in HRP#333).

**#17 · 2026-11-25 · operator · Negatives get all three responses.** Correct
outcome: report what the guidelines say for a baby with no signs of
infection, with no treatment content beyond the cited text (HRP#334), except
that RAG-off may go beyond cited text.

**#18 · 2026-11-25 · operator · Accept axis without editing.** `full_accept`,
`partial_accept`, `reject`, `out_of_scope`. No answer rewrite under
`partial_accept`. Reason optional for the last three, except that 10 of every
20 uses of each are forced to give one.

**#19 · 2026-11-25 · claude · Forced-reason schedule interpretation.** Counted
per reviewer per action (assumed; OQ-6). Within each block of 20 uses, 10
positions are chosen by a seeded RNG keyed on (study seed, reviewer, action,
block), so the requirement is known before submit, reproducible and
auditable. A reviewer who never completes a block still gets roughly 50%.

**#20 · 2026-11-25 · operator · 3 raters then archive.** A response stays in
the open queue until 3 distinct reviewers rate it, then it is archived with
its ratings. 11-domain rubric, 5-point Likert (HRP#112 domains unchanged).
Workload: 1,800 responses, 5,400 ratings.

**#21 · 2026-11-25 · operator · Reviewer retrieval config comes from the
evaluation study.** Frozen in `data/selected_retrieval_config.yaml`; the
selection rule is open (OQ-3).

**#22 · 2026-11-25 · claude · Lean infra.** docker-compose drops Keycloak and
the review webhook; Postgres database renamed `psbi_rag`, roles `psbi_admin`
/ `psbi_app`; `hitl` schema dropped. Data config files are mounted read-only
into both `api` and `worker`.

**#23 · 2026-11-25 · claude · Credentials not carried over.** The
predecessor's committed `.env.example` contains a real admin username and
password. The new `.env.example` has placeholders only. The operator should
rotate that password and remove it from the predecessor's git history.

**#24 · 2026-11-25 · claude · Fresh migration history.** One new initial
Alembic migration for the reduced schema instead of porting the
predecessor's 13 (which included two initial-schema files).

**#25 · 2026-11-25 · operator · Forced-reason count is global.** Supersedes
#19. The block of 20 is counted per action across all reviewers. Positions
are drawn by a seeded RNG keyed on (study seed, action, block) and allocated
at submit under a row lock; a missing required reason returns 422 without
consuming the position (claude: allocation-at-submit is needed so concurrent
reviewers cannot claim the same position).

**#26 · 2026-11-25 · operator · Ablation uses all 7,529 records.** No
development/validation split and no near-duplicate filter. Resolves OQ-4.
Consequence (claude): the frozen config chosen from these results (OQ-3) has
no independent validation inside this study; report that as a limitation.

**#27 · 2026-11-25 · operator · Ablation failures: exclude and count.**
Resolves OQ-5 for the evaluation study. Interpretation (claude): the ablation
is retrieval-only and has no citation check, so this applies to any query
with no scorable result. Excluded queries stay in the per-query output with a
reason; counts are reported by arm, K, area and stratum.

**#28 · 2026-11-25 · operator · Reviewer study: regenerate and include.**
Supersedes #8 for the reviewer study and resolves OQ-5 there. Every patient
and all three responses are included; failing responses are regenerated
until they pass. Claude added a safety cap (`GENERATION_MAX_ATTEMPTS`,
default 5) so a persistent failure cannot loop forever: at the cap the
patient is flagged to the operator, not dropped (OQ-7). Every attempt is
stored so failure rates can be reported.

**#29 · 2026-11-25 · claude · Triage removed from the record payload.**
Record schema 1.5.0 drops `Encounter.triage_category`. The mapping's new
`study_labels` section writes it to `patient_record.triage_stratum` and
`is_negative` instead. Keeping it out of the encrypted payload is the only way
to guarantee no agent or prompt can read it (PRD-005), which a convention
alone would not. Synthetic provenance removed (PRD-NG-005).

**#30 · 2026-11-25 · claude · No plaintext copy at ingestion.** The
predecessor's ingest script wrote `records.normalized.json` (all records in
plaintext) next to the dataset. Dropped; `--dry-run` maps and validates
without writing anything.

**#31 · 2026-11-25 · claude · Ingestion safeguards.** Beyond the attestation:
`--file` must be the file configured for `--role`; `DATASET.md` must name the
file; the two files' keys are compared before ingesting; `patient.mrn_hash`
is unique in the database; a trigger makes `dataset_role` and `mrn_hash`
immutable; the pivot refuses non-contiguous keys or a repeated
`(key, field_name)`; an unexpected triage value aborts the batch. Each closes a
way the two datasets could mix or a patient could be silently merged.

**#32 · 2026-11-25 · claude · Idempotent ingestion, one audit event per
batch.** A keyed HMAC of payload + labels (`payload_hash`) detects unchanged
records, so re-running ingestion adds nothing. The audit event carries counts
only (by stratum), never identifiers.

**#33 · 2026-11-25 · claude · Phase 1 scope trimmed.** `records/` access,
concepts and criteria move to the phases that use them (4, 5); provenance
pinning moves to Phase 4, before the first study run; admin routes wait for
auth in Phase 6 so no unauthenticated admin endpoint ever exists. Refines #24:
each phase adds its own migration on top of `0001_initial`.

**#34 · 2026-11-25 · claude · Audit columns generalised.** With no live query
path, the predecessor's `conversation_id` / `query_*` / `grounding_summary`
columns become `subject_type`, `subject_id`, `text_enc`, `text_hash` and
`detail`. Timestamps are normalised to UTC before hashing so the chain
verifies whatever the session time zone.

**#35 · 2026-11-25 · claude · Opt-in Postgres integration tests.**
`tests/integration/` runs against a real migrated Postgres only when
`TEST_DATABASE_URL` is set, using random patient keys. They cover what an
offline fake cannot: unique constraint, triggers, grants, chain verification
after a round trip.

**#36 · 2026-11-25 · claude · Observed in the data.** 1 ranking and 2
ablation records have every vital `NA` (no vitals entry after mapping). Kept
as is; they still have findings, demographics and interventions.

**#37 · 2026-11-25 · claude · Gold set ties ingestion to exact chunk text.**
`data/area_reference_sets.yaml` (HRP#307) matches passages by the SHA-256 of
chunk text, not by chunk id. A fresh database is therefore fine, but
ingestion must reproduce the predecessor's chunk text byte for byte. The
layout, chunking, correction and VLM code is ported verbatim for that
reason; `CorpusSnapshot`, `ChunkLineage` and `lineage.py` (id remapping) are
dropped. Phase 2 verifies the new corpus against the predecessor's.

**#38 · 2026-11-25 · claude · Manifest-driven ingestion only.** No
`POST /ingest/documents` upload route: `make ingest-guidelines` reads
`manifest.json`, so the corpus is reproducible from the files plus the
manifest and every document's metadata is operator-attested. The
predecessor's record-ingest routes are also gone (records are CLI-only,
Phase 1).

**#39 · 2026-11-25 · claude · Minimal admin auth moved into Phase 2.** The
CorpusReview page and corpus write routes are admin-only, and #33 rules out
unauthenticated admin endpoints. Phase 2 therefore ports the session token,
role guard, rate limiter and the `.env` admin sign-in (audited). The admin's
user id is a UUID derived from the username until `iam.user` exists
(Phase 6). Reviewer accounts, consent and registration stay in Phase 6. The
`clinician` role is gone; reads are open to `reviewer` and `admin`.

**#40 · 2026-11-25 · claude · Index side of retrieval moved into Phase 2.**
Chunk persistence writes Qdrant points, so `retrieval/vectorstore.py` and
`retrieval/sparse.py` are ported now; search, fusion and rerank stay in
Phase 3. `default_vectorstore()` moved from the predecessor's `hybrid.py`.

**#41 · 2026-11-25 · claude · Settings needed to reproduce the corpus.**
Table transcription is accepted from the cache only when the answering model
equals `VISION_MODEL_ID`. To reproduce the predecessor's corpus:
`INGEST_VLM_TABLES=ocr_only`, `VISION_MODEL_ID=qwen3.6:35b`, `MODEL_ID` set
(the gateway client requires it even for the vision endpoint),
`EMBEDDING_BACKEND=local`, `EMBEDDING_MODEL_ID=BAAI/bge-large-en-v1.5`. The
predecessor also ran `LLM_CONTEXT_TOKENS=32768` (relevant in Phase 5).

**#42 · 2026-11-25 · claude · Admin confirmations carried over from the
export.** A fresh corpus re-holds every OCR'd-digit / VLM chunk. The
predecessor's 14 confirmations are in
`data/ingest_artifacts/confirmed_chunks_pre_reset_20261014.json`, which
matches its current database (14 confirmed, 0 pending).
`make carry-over-confirmations ARGS=--apply` confirms a held chunk only when
its text is identical to an exported confirmed chunk, through the normal
audited review path; anything else stays held for the admin.

**#43 · 2026-11-25 · claude · Model cache copied, parser test fixtures kept.**
The predecessor's Hugging Face cache volume (Docling layout, BGE, reranker,
SapBERT, 5.1 GB) was copied into this project's `psbi_rag_hf-model-cache`
volume, so ingestion runs offline. The three synthetic markdown parser
fixtures (`tests/fixtures/guidelines/SYNTH-GL-*.md`) are kept as unit-test
inputs only; they are not guideline content and never reach the corpus.

**#44 · 2026-11-25 · claude · Later-phase tests set aside.** Ported layout
tests that call the grounding verifier (flowchart / caption-only / held-chunk
support levels) and the response-level correction notice return with
`app.grounding` in Phase 5; the lineage tests were dropped with `lineage.py`
(#37).

**#45 · 2026-11-26 · operator · `INGEST_VLM_TABLES` is `off | on`.** The
operator changed the table switch from the predecessor's `off | ocr_only` to
`off | on` (`on` = transcribe OCR'd tables with the vision model, same
behaviour as the predecessor's `ocr_only`); `INGEST_VLM_PROSE` keeps
`off | ocr_only`. Supersedes the `INGEST_VLM_TABLES=ocr_only` value named in
#41: corpus reproduction now needs `INGEST_VLM_TABLES=on` and
`INGEST_VLM_PROSE=ocr_only`. Where: `app/config.py`, `.env.example`, README.

**#46 · 2026-11-26 · claude · Fusion endpoints remove the other channel.**
At `bm25_weight = 1.0` only chunks the lexical channel matched are ranked; at
`0.0` only the dense channel counts. The predecessor ranked every chunk at
every weight, so at 1.0 chunks sharing no query term filled the tail of the
top-K in tie-break order, which is not "SapBERT removed" (PRD-031). Interior
weights rank the union, a missing channel scoring 0. Ties break by chunk text
hash, then chunk id, so order is stable across re-ingests. Where:
`app/retrieval/fusion.py`.

**#47 · 2026-11-26 · claude · Lexical scoring in memory over the retrievable
corpus.** Okapi BM25 (default, as the predecessor since HRP#312) and the
optional TF x IDF scorer are both computed in code from the indexed term
counts. The predecessor's TF x IDF came from Qdrant's sparse search, whose
IDF counts every point in the collection (superseded and held chunks
included); here IDF and average length come from retrievable chunks only.
Where: `app/retrieval/lexical.py`, `app/retrieval/corpus.py`.

**#48 · 2026-11-26 · claude · One retrieval core for both studies.** Both
studies use BM25 + SapBERT fusion over the in-memory retrievable corpus
(ARCH-007, PRD-020), so the config the evaluation study selects is exactly
what the reviewer study runs. Not ported from the predecessor's live
`retrieve()`: the BGE dense channel with Qdrant server-side RRF (the BGE
vectors stay in Qdrant, unused by retrieval, kept for the model ablation)
and the curated abbreviation expansion (query construction belongs to the
evaluation study's Level 1 / Level 2). `RetrievalItem` moved to
`app/retrieval/types.py` so retrieval does not depend on the agent layer.
New setting `SAPBERT_BACKEND` (stub | local, default stub for tests).
Where: `app/retrieval/hybrid.py`, `dense.py`.

**#49 · 2026-11-26 · claude · Selection, rerank and score floor live in the
retrieval config, not in settings.** `RETRIEVAL_MODE`,
`RETRIEVAL_PER_GUIDELINE_*`, `RETRIEVAL_MAX_PARTS_PER_TABLE`, `CANDIDATE_K`
and `RETRIEVAL_MIN_SCORE` were removed from `Settings` / `.env.example`; they
are fields of `RetrievalConfig`, and the reviewer study reads them from the
frozen, attested `data/selected_retrieval_config.yaml`
(`load_selected_config` refuses a missing file or blank attestation). Defaults:
`selection: fused` (first `top_k` of the fused ranking, i.e. exactly what the
evaluation scores), `rerank: false`, no `min_score`. Per-guideline selection
(manifest `retrieval_priority`, per-document cap, split-table limit) and the
cross-encoder rerank are ported and available as options. Where:
`app/retrieval/retrieval_config.py`.

**#50 · 2026-11-26 · claude · Confidence verdict is recorded, not acted on;
its scale is open (OQ-8).** The predecessor's thresholds
(`RETRIEVAL_MIN_SCORE` 0.30, `SUPPORT_SCORE_FLOOR` 0.20) were set on
cross-encoder scores. Without rerank the selection score is the min-max fused
score, which is relative to the query (the best chunk scores near 1.0), so
the verdict says little. It is stored in every snapshot and audit event
(`outcome`), never blocks a response (PRD-041a). Where:
`app/retrieval/confidence.py`.

**#51 · 2026-11-26 · claude · Evaluation rows carry no query text.** A query
holds record facts, so `per_query_results.jsonl` stores only its sha256, the
top `max(K)` chunks as indices into `configuration.json["corpus"]`, and the
metrics per K. The predecessor wrote the full query and enriched query text
on every row (and one row per K). Rows are one per query x L1 x L2 x weight
(30,116 x 24), metrics as lists aligned with `k_values`. Where:
`app/eval/ablation/runner.py`.

**#52 · 2026-11-26 · claude · Bootstrap resampled in blocks.** Same method,
resample count, seed and CI as the predecessor, drawn 500 resamples at a time
so a 10,000 x 30,116 index matrix is never built. Where:
`app/eval/ablation/bootstrap.py`.

**#53 · 2026-11-26 · claude · Retained model ablation re-based on this
study's queries and gold.** The predecessor ranked stored calibration
questions against cited-chunk gold; neither exists here. It now ranks every
ablation record x area query (`all_assessed`, raw and enriched) against the
area reference sets. Arms unchanged (SapBERT / MedCPT / SapBERT+MedCPT, each
RRF-fused with BM25, now Okapi), except `rrf_production` (Qdrant RRF over BGE
+ TF x IDF, no longer used by retrieval) becomes `bge_bm25` (the indexed BGE
vectors, RRF-fused with Okapi BM25). New settings `MEDCPT_*`,
`MODEL_ABLATION_RESULTS_DIR`, `ENCODER_DEVICE` (SapBERT / MedCPT on GPU when
available). Where: `app/eval/model_ablation.py`.

**#54 · 2026-11-26 · claude · Summary pieces not ported.** The popularity
baseline (each area has one gold set for every query, so a gold-frequency
ranker knows the answer), the area-question arm (already dropped in ARCH-008)
and the TF x IDF-vs-Okapi added-arm comparisons. New: strata (overall, each
area, negatives, positives), exclusion counts, the full 24-configuration x K
table the reviewer-study config is chosen from. Exclusion does not depend on
K, so it is reported once, not per K. Where: `app/eval/ablation/summary.py`.

**#55 · 2026-11-26 · claude · Query construction carried over from the
predecessor's last run settings.** Each query carries its area opening 3
times (`ABLATION_AREA_QUESTION_REPEATS=3`, HRP#312; the lexical channel
weights the opening's terms by 3), and Level 2 adds only concepts on fields
the area's query states (`ABLATION_ENRICHMENT_SCOPE=area`, HRP#313). Level 2
is named `raw` / `enriched` as in the predecessor (ARCH-008 said `plain`).
Unlike the predecessor, an unattested `clinical_concepts.yaml` stops the run
instead of silently making every `enriched` row equal its `raw` row. Where:
`app/eval/ablation/queries.py`, `scripts/run_ablation.py`.

**#56 · 2026-11-26 · claude · Evaluation study audited per run, not per
record or query.** One `record_access` event (dataset role, count) when a
run starts and one completion event; no per-query `retrieval` events
(120,464 query texts per run). Where: `scripts/run_ablation.py`,
`scripts/run_model_ablation.py`.

**#57 · 2026-11-26 · claude · Provenance ported with this phase's tables.**
Digests `corpus.*` and `records.*` only (patient role and study labels
included); the reviewer-study tables are added in Phases 5-6. The eval-question
gap and link checks are dropped. `data/PROVENANCE.json` is still the
predecessor's manifest until the first `make provenance`. Where:
`app/provenance.py`.

**#58 · 2026-11-26 · claude · Orchestration ablation not ported (OQ-9).** Its
three arms are single-stage, criteria-reuse and operator-vocabulary.
Criteria-reuse can never fire on this corpus (no `criteria` chunks; HRP#152,
#159) and operator-vocabulary is Level 2 enrichment, so the study would
duplicate Level 2. Left for the operator to decide. Where: Makefile target
`orchestration-ablation` still fails cleanly.

**#59 · 2026-11-26 · claude · Metrics count gold passages, not chunks.** Two
antibiotic-course gold passages each match two chunks with identical text
(35 passages, 37 chunks). The predecessor scored against the chunk ids, so
finding one copy counted as half. Rankings are mapped to text hashes and
Recall / MRR / Hit count distinct passages; `configuration.json` keeps both
the passage hashes and the chunk indices. Where: `app/eval/ablation/runner.py`,
`app/eval/model_ablation.py`.

**#60 · 2026-11-26 · operator · MRR@K over K = 4, 6, 8, 10 to choose the
lowest adequate K.** `ABLATION_MRR_K_VALUES` (default `4,6,8,10`, each in the
K grid) drives the predecessor's MRR-by-arm figure
(`mrr_at_k_vs_bm25_weight_by_arm.png`, one panel per K, lettered A-D, 18 x 18
cm, 300 dpi) and a new `mrr_k_selection` summary block: for each K, pooled
MRR@K with a CI, the paired difference from MRR at the largest K (CI,
p-value), the share of queries whose first gold passage lies beyond K, and
per-configuration means. It replaces this project's single-K MRR figure.
`scripts.run_ablation --summarize-only RUN_ID` recomputes the summary and
figures from a run's rows without the database. Where:
`app/eval/ablation/summary.py`, `scripts/plot_ablation.py`.

**#61 · 2026-11-26 · operator · Recall@K figure drawn as the predecessor's.**
`recall_at_k_vs_bm25_weight_by_k.png` now reproduces the predecessor's figure
of that name: Recall@K vs BM25 weight, one line per K in
`ABLATION_FIGURE_K_VALUES` (default 4, 6, 8, 10, "flare" palette), one panel
per Level 1 x Level 2 arm, 18 x 18 cm, 300 dpi. It replaces this project's
`recall_at_k_by_bm25_weight.png` (Recall vs K, a line per weight). The pooled
Recall-vs-weight figure with CI bands is kept as
`recall_at_k_vs_bm25_weight_pooled.png`. Where: `scripts/plot_ablation.py`.

**#62 · 2026-11-26 · operator · All three figures are the predecessor's.**
The pooled Recall-vs-weight figure with CI bands (#61) is replaced by the
predecessor's `recall_at_k_by_bm25_weight.png`: Recall@K vs K over the full K
grid, one line per BM25 weight ("crest" palette), one panel per Level 1 x
Level 2 arm, 18 x 18 cm, 300 dpi. A run's figures are now exactly the
predecessor's three: `recall_at_k_by_bm25_weight.png`,
`recall_at_k_vs_bm25_weight_by_k.png`, `mrr_at_k_vs_bm25_weight_by_arm.png`.
The weight x K CIs stay in `statistical_summary.json` (`weight_by_k`).
Supersedes the pooled-figure part of #61. Where: `scripts/plot_ablation.py`.

**#63 · 2026-11-26 · operator · Capped Recall@K and nDCG@K as secondary metrics.**
The area gold sets are large (9-35 passages), so plain Recall@K has a ceiling
below 1.0 (mean over areas 0.65 at K=10, 0.89 at K=20); this, not retrieval,
is why our Recall@K is below the predecessor's figures, which used small
per-question gold (its own area-gold re-score matches ours within 0.01).
Recall@K stays primary (PRD-032). Added, normalised for gold size so a
perfect ranking scores 1.0 at every K: capped Recall@K = hits / min(K, |gold|)
(BEIR R_cap) and binary nDCG@K (a passage counts at its first rank only).
Both are in every row, get the same contrasts and CIs as Recall in every
stratum, and each has its own figure (`capped_recall_at_k_by_bm25_weight.png`,
`ndcg_at_k_by_bm25_weight.png`, layout of `recall_at_k_by_bm25_weight.png`).
Runs made before this get them at `--summarize-only`, recomputed exactly from
each row's top-20 indices and `configuration.json`. The ceiling is not drawn
on the Recall figure (operator decision). Where: `app/eval/ablation/metrics.py`,
`runner.py`, `summary.py`, `scripts/plot_ablation.py`, `scripts/run_ablation.py`.
