# ARCHITECTURE-ESSENTIALS.md

Critical decisions only. Full detail: [ARCHITECTURE.md](ARCHITECTURE.md).
**Keep in sync with ARCHITECTURE.md.**
**Status:** Phase 4 (evaluation study) done, checkpoint pending · Last updated 2026-11-26.

---

## 0. Hard rules

- Attested de-identified data only, handled as PHI. Never commit datasets.
- `ranking_dataset.csv` → reviewer study only; `ablation_rag_dataset.csv` →
  evaluation study only. No shared keys (checked at ingestion).
- `triage_category = "None"` = negative case (explicit label, not null).
  Triage is not in the record payload (schema 1.5.0); it lives only in
  `patient_record.triage_stratum` / `is_negative`, so it never reaches
  retrieval, a prompt or a reviewer.
- RAG-on responses report and cite ("Guideline X recommends…"), pass the
  grounding gate **and** the wording filter, and carry the disclaimer.
- RAG-off: treatment query only, study-only prompt under `app/eval/`, wording
  filter only, disclaimer.
- Reviewers are blind to the arm and can never see both arms of one
  patient's treatment query.
- CDS boundary is hard: next-step recommendation and local adaptation are
  stubs with no logic.
- No hardcoded model ids. Append-only audit. No PHI egress.
- No live query path. Phase checkpoints are hard stops.

## 1. Stack

FastAPI · PostgreSQL 16 (`corpus`, `records`, `memory`, `eval`, `audit`,
`iam`) · Qdrant · Redis + Celery · LangGraph (Postgres checkpointer) ·
`LLMGateway` → self-hosted gateway (+ vision model) · local SapBERT and
cross-encoder · React + Vite + TS behind nginx · docker-compose with a
`stub` gateway profile.

## 2. Two studies

| | Evaluation study | Reviewer study |
|---|---|---|
| Data | `ablation_rag_dataset.csv` (7,529; 1,409 negatives) | `ranking_dataset.csv` (600; 100 per category incl. 100 negatives) |
| Unit | record × 4 areas (`query_areas.yaml`) | record × {combined, treatment} |
| What varies | L1 × L2 × L3 (24 configs) × K | treatment: RAG on vs off |
| Output | Recall@K (primary), MRR@12; capped Recall@K, nDCG@K; paired bootstrap | 11-domain Likert + accept axis, IRR |
| LLM? | no (deterministic queries, retrieval only) | yes (batch generation) |

## 3. Ablation

| Level | Conditions | Real removal? |
|---|---|---|
| L1 | `present_only` vs `all_assessed` | yes: absent findings dropped |
| L2 | enrichment on vs off (`clinical_concepts.yaml`) | yes: component off |
| L3 endpoints | `bm25_weight` 0.0 (SapBERT only) / 1.0 (BM25 only) | yes: channel removed |
| L3 middle | `bm25_weight` 0.2, 0.4, 0.6, 0.8 | no: sensitivity sweep |

All 7,529 records. Failed queries are excluded from metrics but counted
(by arm, K, area, stratum). K ∈ {2, 4, …, 20}. Min-max weighted fusion. Gold =
`data/area_reference_sets.yaml`. Outputs to `backend/results/ablation/<run_id>/`.
Queries carry the area opening 3×; L2 = `raw` / `enriched` (area-scoped
concepts). Rows store no query text. Model ablation retained (SapBERT,
MedCPT, BGE each RRF + BM25); orchestration ablation pending OQ-9. The
winning config is frozen in
`data/selected_retrieval_config.yaml` for the reviewer study (selection
rule: OQ-3).

**Retrieval core (both studies, ARCH-007):** in-memory over the retrievable
corpus; Okapi BM25 on indexed term counts + SapBERT cosine; min-max fusion;
endpoints rank only the remaining channel's matches. `RetrievalConfig`
defaults: `selection: fused` (first `top_k`), no rerank, no floor (OQ-8).
Snapshot holds config, corpus fingerprint, per-chunk scores; audit holds the
query hash only.

## 4. Response generation (batch)

Per ranking record: R1 combined (assessment + severity + investigations,
RAG on), R2 treatment RAG on, R3 treatment RAG off → 1,800 responses.
RAG on = orchestrator graph: scope classifier → patient-record agent →
retrieval → synthesis → citation verifier → disclaimer. **Every patient and
response is included:** failures are regenerated until they pass (cap
`GENERATION_MAX_ATTEMPTS` = 5, then the patient is flagged to the operator);
every attempt is recorded. Failing attempts are never shown. Negatives: report what guidelines say for a baby
without signs of infection; no treatment/severity beyond cited text (RAG-off
exempt).

## 5. Reviewer workflow

- Consent → registration → admin approval.
- Rating = 11 domains (5-point Likert) + accept action (`full_accept`,
  `partial_accept`, `reject`, `out_of_scope`). No editing.
- Reason optional for the last three, but per action **across all
  reviewers**, 10 of every 20 consecutive submissions (seeded random)
  require one; allocated at submit under a lock.
- Open until 3 distinct raters → archived with ratings + per-domain
  Krippendorff's alpha (ordinal).
- Blinding: no `arm` in reviewer APIs; R2/R3 share one template.
  `rater_exposure UNIQUE (rater_id, blind_group_id)` enforces arm exclusion,
  so each treatment query needs 6 reviewers (5,400 ratings total).
- No triage or mortality question.

## 6. Guideline ingestion

Reused unchanged: operator manifest; Docling layout + OCR; VLM
transcription of tables/prose (held, cross-checked, cached by crop hash +
prompt version, accepted only from `VISION_MODEL_ID`); boilerplate,
headings, flowcharts; structure-aware chunking by `format_profile`; held
content confirmed on CorpusReview (admin only); only source text is
citable. Manifest-driven only (`make ingest-guidelines`, no upload route).
Gold passages match by chunk `text_sha256`, so re-ingests must reproduce
chunk text exactly.

## 7. Open questions

OQ-1 blinding display · OQ-2 three-area combined query · OQ-3 config
selection rule · OQ-7 response still failing at the attempt cap. (OQ-4,
OQ-5, OQ-6 resolved 2026-11-25.) See [PRD.md §7](PRD.md).
