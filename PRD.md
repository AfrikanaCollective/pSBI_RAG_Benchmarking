# PRD.md — pSBI RAG study platform

**Status:** Draft for Phase 0 checkpoint · **Date:** 2026-11-25 ·
**Owner:** Primary Investigator (operator)

IDs: requirements `PRD-###`, non-goals `PRD-NG-###`, open questions `OQ-#`.
Design: [ARCHITECTURE.md](ARCHITECTURE.md). Judgment calls:
[DEVIATIONS.md](DEVIATIONS.md).

---

## 1. Summary

A self-hosted study platform for retrieval-augmented generation over four
guidelines on **possible serious bacterial infection (pSBI) in infants aged
0–59 days**:

| Guideline | Publisher |
|---|---|
| WHO recommendations for management of serious bacterial infections in infants aged 0–59 days (Dec 2024) | WHO |
| Comprehensive Newborn Care Protocols (Nov 2022) | Ministry of Health, Kenya |
| National Antibiotic Use Guidelines (Nov 2024) | Ministry of Health, Kenya |
| Neonatal infection: antibiotics for prevention and treatment (May 2026) | NICE |

It runs two studies:

- **Evaluation study:** an offline retrieval ablation on de-identified
  newborn records (`ablation_rag_dataset.csv`, 7,529 patients).
- **Reviewer study:** clinicians rate pre-generated responses for 600
  de-identified newborn records (`ranking_dataset.csv`), including a blinded
  RAG-on vs RAG-off comparison for the treatment question.

The retrieval settings used to generate the reviewer-study responses are
chosen from the evaluation study's results.

## 2. Users

| User | Does |
|---|---|
| Operator / PI | Attests datasets and config files, runs ingestion and studies, approves phases |
| Admin | Approves reviewer registrations, confirms held guideline chunks (CorpusReview), monitors the queue |
| Clinician reviewer | Registers, consents, rates responses |

## 3. Goals

- **G1.** Quantify how query construction, vocabulary enrichment and the
  BM25/SapBERT fusion weight affect retrieval of the right guideline text.
- **G2.** Measure clinician-rated quality and acceptability of RAG responses
  for pSBI assessment, severity, investigations and treatment.
- **G3.** Compare RAG-on and RAG-off treatment responses under blinded rating.

---

## 4. Functional requirements

### 4.1 Patient data

- **PRD-001** Only operator-attested de-identified datasets are admitted
  (complete `DATASET.md`). Handled as PHI end to end.
- **PRD-002** Two datasets with fixed roles: `ranking_dataset.csv` → reviewer
  study only; `ablation_rag_dataset.csv` → evaluation study only. Ingestion
  rejects any key overlap between them.
- **PRD-003** `triage_category = "None"` marks a **negative case** (does not
  qualify as pSBI). It is stored as an explicit negative label, never as null
  / "not recorded".
- **PRD-004** EAV rows are mapped to the canonical patient record by
  `field_mapping.yaml`, preserving the three-way distinction
  assessed-positive / assessed-negative (`FALSE`) / not-assessed (`NA`).
- **PRD-005** `triage_category` is used only for stratification and for
  identifying negatives. It never reaches retrieval, a prompt, or a reviewer.

### 4.2 Guideline corpus

- **PRD-010** Ingest the operator-supplied excerpt PDFs listed in
  `data/excerpt_guidelines/manifest.json` (metadata is operator-supplied,
  never inferred).
- **PRD-011** Layout-aware parsing (Docling + OCR), image-model transcription
  of tables and prose, boilerplate removal, flowchart handling and
  structure-aware chunking, reused from the predecessor project.
- **PRD-012** Low-confidence content (OCR digits, model transcriptions, low
  parse quality) is held until an admin confirms it on the **CorpusReview**
  page. Manifest `exclude_sections` are kept but never retrieved.
- **PRD-013** Existing transcription cache and crops in
  `data/ingest_artifacts/` are reused so unchanged content is not
  re-transcribed.

### 4.3 Retrieval

- **PRD-020** Hybrid retrieval: BM25 + SapBERT dense, weighted rank fusion
  (`bm25_weight`, SapBERT = 1 − `bm25_weight`), optional cross-encoder rerank,
  per-guideline cap. All parameters config-driven.
- **PRD-021** The reviewer study uses a **frozen, operator-approved
  retrieval configuration** selected from the evaluation study (OQ-3).

### 4.4 Evaluation study (offline)

- **PRD-030** For each record and each of the four query areas in
  `data/query_areas.yaml` (`assessment`, `investigations`,
  `severity_classification`, `antibiotic_course`), build a retrieval query.
- **PRD-031** Ablation structure:

  | Arm | Real removal? |
  |---|---|
  | Level 1: present-only vs all-assessed signs | Yes, of an input: absent findings are dropped from the query |
  | Level 2: vocabulary enrichment on vs off | Yes: a component is switched off |
  | Level 3 endpoints: `bm25_weight` = 0.0 or 1.0 | Yes: one retrieval channel (BM25 or SapBERT) is removed |
  | Level 3 middle weights: `bm25_weight` = 0.2, 0.4, 0.6, 0.8 | No: sensitivity sweep (tuning) |

  2 × 2 × 6 = 24 configurations, each evaluated at K ∈ {2, 4, …, 20}.
- **PRD-032** Primary metric Recall@K against the attested area reference
  sets (`data/area_reference_sets.yaml`); MRR@12 secondary. Capped Recall@K
  and nDCG@K are reported beside them, normalised for gold-set size so a
  perfect ranking scores 1.0 at every K (DEVIATIONS #63). Paired bootstrap
  CIs and two-sided p-values for every Level 1, Level 2 and Level 3-endpoint
  contrast; the sweep is reported descriptively, with any post-hoc best weight
  flagged as such.
- **PRD-033** All 7,529 records are used. Results reported overall, per
  query area, and separately for negatives.
- **PRD-033a** A query that fails (no scorable result, e.g. empty retrieval
  or a construction error) is **excluded from the metrics but counted**:
  exclusions are reported by arm, K, area and positive/negative stratum.
- **PRD-034** Per-query results, configuration and statistical summary are
  written to `backend/results/ablation/<run_id>/` with figures.
- **PRD-035** The model ablation and the orchestration ablation from the
  predecessor project are retained as separate, on-demand studies.

### 4.5 Response generation for the reviewer study (batch, offline)

- **PRD-040** Each `ranking_dataset.csv` record produces **two queries**:
  - **(a) Combined:** assessment + severity classification + investigations,
    answered in one response under fixed headings.
  - **(b) Treatment:** the `antibiotic_course` area alone.
- **PRD-041** Query (a) is generated with RAG on. Query (b) is generated
  twice: RAG on and RAG off. 600 records × 3 = **1,800 responses**.
- **PRD-041a** **Every patient and every response is included.** A RAG-on
  response that fails the grounding gate or the wording filter, or a RAG-off
  response that fails the wording filter, is regenerated until it passes
  (up to `GENERATION_MAX_ATTEMPTS`; if still failing, generation stops and
  the patient is flagged to the operator, never silently dropped). Attempt
  counts and failure reasons are kept for every response.
- **PRD-042** RAG-on responses run through the orchestrator graph (scope
  classifier → retrieval → guideline synthesis → citation verifier) and must
  pass the grounding gate and the wording filter before entering the queue.
- **PRD-043** RAG-off responses use a study-only prompt and pass the wording
  filter only.
- **PRD-044** Every response carries the non-removable disclaimer.
- **PRD-045** **Correct outcome for a negative case:** report what the
  guidelines say for a baby with no signs of infection, with no treatment or
  severity content beyond the cited text. For RAG-off, content beyond cited
  text is allowed (there is no cited text).
- **PRD-046** Generation is reproducible: each response stores model ids,
  retrieval snapshot, prompt version, and compute record (tokens, latency).
- **PRD-047** Memory (conversation record per generation run, per-patient
  non-diagnostic context), the orchestrator graph, the scope classifier and
  the two CDS stubs are retained.

### 4.6 Reviewer workflow

- **PRD-050** Reviewer sign-in (Google / email + password / `.env` admin),
  consent (operator-attested text), registration, admin approval.
- **PRD-051** Each rating: the **11-domain rubric** on a 5-point Likert scale
  (`medical_consensus_alignment`, `question_comprehension`,
  `knowledge_recall`, `logical_reasoning`, `irrelevant_content`,
  `information_omission`, `extent_of_harm`, `likelihood_of_harm`,
  `clear_communication`, `local_context_understanding`, `demographic_bias`)
  **plus** an accept-axis choice.
- **PRD-052** Accept axis: `full_accept`, `partial_accept`, `reject`,
  `out_of_scope`. No answer editing. A free-text reason is optional for
  `partial_accept` / `reject` / `out_of_scope`, **except** that within every
  block of 20 consecutive uses of each of those three actions **across all
  reviewers**, 10 randomly chosen ones (50%) require a reason.
- **PRD-053** A response stays in the open queue until **3 distinct
  reviewers** have rated it; it is then archived with its ratings and a
  per-domain inter-rater reliability (IRR) snapshot.
- **PRD-054** **Blinding:** reviewers are never shown whether a response was
  generated with RAG on or off.
- **PRD-055** **Arm exclusion:** a reviewer who has opened either arm of a
  patient's treatment query can never see or rate the other arm. Each
  treatment query therefore needs 6 distinct reviewers.
- **PRD-056** No triage-category or mortality acceptability question.
- **PRD-057** Batching: each reviewer is given a batch of open items; at most
  one draft in progress at a time.
- **PRD-058** IRR: Krippendorff's alpha (ordinal) per domain; reported
  separately for combined vs treatment, RAG-on vs RAG-off, positives vs
  negatives.

### 4.7 Security, privacy, platform

- **PRD-060** Envelope encryption (AES-256-GCM) of patient payloads and
  generated response text; RBAC; append-only hash-chained audit of every
  record access, generation, rating and admin action.
- **PRD-061** No PHI egress: model calls go only to the configured
  self-hosted gateway or local models; logs redacted.
- **PRD-062** No hardcoded model ids; placeholders block generation.
- **PRD-063** docker-compose deployment on one host; offline stub gateway for
  dev and tests.
- **PRD-064** Provenance: file hashes, database digests and git commit pinned
  in `data/PROVENANCE.json`.

## 5. Non-functional requirements

- Unit tests run offline in under 5 minutes.
- Ablation runs are resumable and deterministic given a seed.
- Exact dependency versions pinned (`backend/requirements-lock.txt`).

## 6. Non-goals

- **PRD-NG-001** No live question-answering / Ask app or `/query` endpoint.
- **PRD-NG-002** No triage-category or mortality acceptability assessment.
- **PRD-NG-003** No autonomous next-step recommendation from patient data and
  no local adaptation of guidelines (CDS boundary).
- **PRD-NG-004** No HITL escalation queue, SLA or Escalations page; a
  generation that fails the gate is recorded and regenerated (PRD-041a), not
  escalated to a human.
- **PRD-NG-005** No synthetic patient data generator.
- **PRD-NG-006** No training or fine-tuning on any dataset.
- **PRD-NG-007** No answer editing by reviewers.

## 7. Open questions (to resolve before the phase that needs them)

- **OQ-1 (Phase 5/6) Making blinding real.** RAG-on responses carry
  citations and "Guideline X recommends…" attribution; RAG-off responses
  cannot. How should treatment responses be displayed so the arm is not
  obvious? Options: hide citations and source names for both arms of
  treatment items; or show both in a neutral format and accept partial
  unblinding as a limitation.
- **OQ-2 (Phase 5)** `data/combined_query.yaml` is written for four areas.
  It needs a three-area revision (assessment, severity, investigations) and
  re-attestation.
- **OQ-3 (Phase 4→5)** Rule for selecting the frozen retrieval configuration
  (e.g. highest Recall@K at a fixed K over all 7,529 records; there is no
  validation split, see DEVIATIONS #26).
- ~~OQ-4~~ Resolved 2026-11-25: all 7,529 records (DEVIATIONS #26).
- ~~OQ-5~~ Resolved 2026-11-25: ablation excludes and counts; reviewer study
  regenerates and includes every patient (DEVIATIONS #27, #28).
- ~~OQ-6~~ Resolved 2026-11-25: counted across all reviewers (DEVIATIONS #25).
- **OQ-7 (Phase 5)** If a response still fails after
  `GENERATION_MAX_ATTEMPTS` (default 5), what should happen? Proposed: stop,
  flag the patient to the operator, adjust the prompt or config, re-run.
- **OQ-8 (Phase 4→5)** Does the reviewer-study retrieval use the cross-encoder
  rerank and/or per-guideline selection (`data/query_areas.yaml` has a
  `per_guideline_cap` per area), and is there a score floor? The evaluation
  study scores the plain fused ranking, so anything added on top is not what
  was evaluated. Proposed: no rerank, `selection: fused`, no floor, unless the
  evaluation study also measures the alternative (DEVIATIONS #49, #50).
- **OQ-9 (Phase 4)** Keep the orchestration ablation? Its criteria-reuse arm
  cannot fire on this corpus and its vocabulary arm is Level 2 enrichment
  (DEVIATIONS #58). Options: drop it; or keep it as a thin report of Level 2
  at one weight.
- **OQ-10 (Phase 4)** Headline K: the docs say MRR@12, `.env` has
  `ABLATION_MRR_K=10`. Every K is reported either way; this K sets the
  Level 1/2/3 contrasts and MRR.