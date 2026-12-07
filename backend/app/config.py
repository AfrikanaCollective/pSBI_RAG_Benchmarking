"""Application configuration (ARCH-016; PRD-062).

Every setting comes from the environment / `.env` and is documented in
`.env.example`. No model id or secret is hardcoded: model ids default to the
`<set-me>` placeholder, which blocks any path that needs that model.

Ported from Hospital_RAG_Platform `app/config.py`, reduced to the settings
this study uses (live-answer, HITL-escalation, synthetic-data and
question-generation settings were dropped, DEVIATIONS.md #7, #8).
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Literal
from urllib.parse import urlparse

from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

PLACEHOLDER_MODEL_ID = "<set-me>"

# Hosts where a plaintext http:// gateway URL is acceptable (the compose stub
# and local dev loops). The real gateway must be https (PRD-061).
_GATEWAY_INSECURE_OK_HOSTS = frozenset({"llm-gateway", "localhost", "127.0.0.1", "0.0.0.0"})


def _csv(value: str) -> list[str]:
    return [x.strip() for x in value.split(",") if x.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    # ── app ──
    app_env: str = "dev"
    log_level: str = "INFO"
    api_base_path: str = "/api"
    request_id_header: str = "x-request-id"
    study_seed: int = 20261125

    # ── LLM gateway ──
    llm_gateway_url: str = "http://llm-gateway:8080"
    llm_gateway_api_key: str = ""
    llm_gateway_ca_bundle: str = ""
    llm_gateway_sni_hostname: str = ""
    model_id: str = PLACEHOLDER_MODEL_ID
    model_id_fallbacks: str = ""
    model_id_verified: bool = False
    llm_timeout_seconds: int = 60
    llm_max_retries: int = 2
    llm_context_tokens: int = 8192
    llm_output_reserve_tokens: int = 4096
    llm_chars_per_token: float = 3.2

    # ── embeddings / reranker (local) ──
    embedding_backend: Literal["local", "stub"] = "stub"
    embedding_model_id: str = PLACEHOLDER_MODEL_ID
    embedding_model_verified: bool = False
    embedding_query_prefix: str = ""
    embedding_doc_prefix: str = ""
    sapbert_backend: Literal["local", "stub"] = "stub"
    encoder_device: str = "auto"  # SapBERT / MedCPT: auto | cpu | cuda
    sapbert_model_id: str = PLACEHOLDER_MODEL_ID
    sapbert_model_verified: bool = False
    reranker_backend: Literal["local", "stub"] = "stub"
    reranker_model_id: str = PLACEHOLDER_MODEL_ID
    reranker_model_verified: bool = False
    reranker_device: str = "auto"
    reranker_batch_size: int = 16
    reranker_max_length: int = 512
    model_ablation_backend: Literal["local", "stub"] = "stub"
    medcpt_query_model_id: str = PLACEHOLDER_MODEL_ID
    medcpt_article_model_id: str = PLACEHOLDER_MODEL_ID
    medcpt_model_verified: bool = False
    model_ablation_results_dir: str = "results/model_ablation"

    # ── retrieval ──
    # Selection, rerank and score floor live in the retrieval config
    # (`app.retrieval.retrieval_config`), not here (DEVIATIONS.md #49).
    top_k: int = 8
    selected_retrieval_config_path: str = "data/selected_retrieval_config.yaml"

    # ── grounding (RAG-on responses) ──
    support_score_floor: float = 0.20
    min_supporting_chunks: int = 2
    grounding_entailment_mode: Literal["lexical", "model", "hybrid"] = "hybrid"
    generation_max_attempts: int = 5

    # ── evaluation study (ablation) ──
    ablation_k_values: str = "2,4,6,8,10,12,14,16,18,20"
    ablation_bm25_weight_values: str = "0.0,0.2,0.4,0.6,0.8,1.0"
    ablation_mrr_k: int = 12
    # MRR@K panels and the lowest-adequate-K comparison (DEVIATIONS.md #60)
    ablation_mrr_k_values: str = "4,6,8,10"
    ablation_figure_k_values: str = "4,6,8,10"  # K lines in the Recall@K-by-arm figure

    @property
    def ablation_figure_k_values_tuple(self) -> tuple[int, ...]:
        return tuple(int(x) for x in _csv(self.ablation_figure_k_values))

    ablation_fusion: Literal["minmax", "rrf"] = "minmax"
    ablation_rrf_k: int = 60
    ablation_lexical_scorer: Literal["okapi", "tfidf"] = "okapi"
    ablation_enrichment_scope: Literal["area", "record"] = "area"
    ablation_area_question_repeats: int = 3
    query_areas_path: str = "data/query_areas.yaml"
    area_reference_sets_path: str = "data/area_reference_sets.yaml"
    clinical_concepts_path: str = "data/clinical_concepts.yaml"
    ablation_results_dir: str = "results/ablation"

    # ── vector store ──
    qdrant_url: str = "http://qdrant:6333"
    qdrant_api_key: str = ""
    qdrant_guideline_collection: str = "guideline_chunks_v1"
    patient_record_vectors_enabled: bool = False

    # ── guideline ingestion ──
    sample_guidelines_dir: str = "data/excerpt_guidelines"
    ingest_min_parse_quality: float = 0.60
    ingest_parser: Literal["layout", "pypdf"] = "layout"
    ingest_ocr_engine: str = "rapidocr"
    ingest_ocr_force_page_below_chars: int = 200
    ingest_images_scale: float = 2.0
    ingest_margin_zone: float = 0.08
    ingest_boilerplate_repeat_ratio: float = 0.5
    ingest_boilerplate_min_pages: int = 3
    ingest_table_max_tokens: int = 700
    ingest_crop_dir: str = "data/ingest_artifacts/crops"
    ingest_vlm_tables: Literal["off", "on"] = "off"  # DEVIATIONS.md #45
    ingest_vlm_prose: Literal["off", "ocr_only"] = "ocr_only"
    vision_endpoint_path: str = "/generate-with-image"
    vision_model_id: str = PLACEHOLDER_MODEL_ID
    vision_model_id_verified: bool = False
    ingest_vlm_crop_scale: float = 3.0
    ingest_vlm_crop_pad_pt: float = 6.0
    ingest_vlm_max_image_mb: float = 8.0
    ingest_vlm_timeout_s: float = 300.0
    ingest_vlm_max_retries: int = 2
    ingest_vlm_cache_dir: str = "data/ingest_artifacts/vlm_cache"
    ingest_vlm_refresh: bool = False

    # ── patient records ──
    patient_records_dir: str = "data/patient_records"
    deidentified_attestation_required: bool = True
    ranking_dataset_file: str = "ranking_dataset.csv"
    ablation_dataset_file: str = "ablation_rag_dataset.csv"

    # ── databases / queues ──
    database_url: str = "postgresql+psycopg://psbi_app:change-me-app@postgres:5432/psbi_rag"
    # DDL-capable credential, used only by alembic/env.py (never the app).
    alembic_database_url: str = (
        "postgresql+psycopg://psbi_admin:change-me-admin@postgres:5432/psbi_rag"
    )
    redis_url: str = "redis://:change-me-redis@redis:6379/0"
    celery_broker_url: str = "redis://:change-me-redis@redis:6379/1"
    celery_result_backend: str = "redis://:change-me-redis@redis:6379/2"

    # ── auth ──
    auth_provider: Literal["devjwt", "session"] = "devjwt"
    devjwt_signing_key: str = "dev-only-change-me-32-bytes-minimum!!"
    devjwt_issuer: str = "psbi-rag-dev"
    google_client_id: str = ""
    admin_username: str = ""
    admin_password: str = ""
    signin_max_failures_per_account: int = 5
    signin_max_failures_per_ip: int = 20
    signin_window_seconds: int = 900

    # ── reviewer study ──
    reviewer_consent_path: str = "data/reviewer_consent.yaml"
    reviewer_completion_threshold: int = 5
    reviewer_max_resubmissions: int = 2
    review_batch_size: int = 12
    review_preview_emails: str = ""
    irr_min_raters: int = 3
    irr_metric: str = "krippendorff_alpha_ordinal"
    forced_reason_block_size: int = 20
    forced_reason_per_block: int = 10

    # ── secrets / crypto ──
    secrets_backend: Literal["env", "file", "vault"] = "file"
    crypto_kek_file: str = "./secrets/dev_kek.bin"
    vault_addr: str = ""
    vault_token: str = ""

    # ── retention ──
    retention_audit_days: int = 3650
    retention_context_days: int = 1825
    retention_conv_days: int = 730
    checkpoint_ttl_days: int = 30

    # ── CDS boundary: inert, never implemented (CLAUDE.md §3 rule 7) ──
    local_adaptation_enabled: bool = False

    # ── derived ──
    @property
    def fallback_model_ids(self) -> list[str]:
        return _csv(self.model_id_fallbacks)

    @property
    def preview_emails(self) -> frozenset[str]:
        return frozenset(e.lower() for e in _csv(self.review_preview_emails))

    @property
    def ablation_k_values_tuple(self) -> tuple[int, ...]:
        return tuple(int(x) for x in _csv(self.ablation_k_values))

    @property
    def ablation_mrr_k_values_tuple(self) -> tuple[int, ...]:
        return tuple(int(x) for x in _csv(self.ablation_mrr_k_values))

    @property
    def ablation_bm25_weight_values_tuple(self) -> tuple[float, ...]:
        return tuple(float(x) for x in _csv(self.ablation_bm25_weight_values))

    @property
    def vision_model_configured(self) -> bool:
        return not is_placeholder(self.vision_model_id)

    @property
    def vision_enabled(self) -> bool:
        """Image-model transcription of OCR tables."""
        return self.ingest_vlm_tables == "on" and self.vision_model_configured

    @property
    def vision_prose_enabled(self) -> bool:
        """Image-model transcription of OCR prose."""
        return self.ingest_vlm_prose == "ocr_only" and self.vision_model_configured

    def dataset_file_for_role(self, role: str) -> str:
        """The one CSV file name each study role may ingest (PRD-002)."""
        if role == "ranking":
            return self.ranking_dataset_file
        if role == "ablation":
            return self.ablation_dataset_file
        raise ValueError(f"unknown dataset role {role!r}")

    def validate_model_config(self, *, require_generation: bool) -> None:
        """Placeholder MODEL_ID blocks generation; an unverified id only warns."""
        if is_placeholder(self.model_id):
            msg = (
                f"MODEL_ID is the placeholder ({PLACEHOLDER_MODEL_ID!r}). Set it to a model id "
                "verified against the self-hosted gateway's documentation (PRD-062)."
            )
            if require_generation:
                raise RuntimeError(msg)
            logger.warning(msg)
        elif not self.model_id_verified:
            logger.warning("MODEL_ID=%r is set but MODEL_ID_VERIFIED=false.", self.model_id)

    def validate_gateway_transport(self) -> None:
        """Warn when the gateway URL is plaintext against a non-internal host."""
        parsed = urlparse(self.llm_gateway_url)
        if parsed.scheme != "https" and parsed.hostname not in _GATEWAY_INSECURE_OK_HOSTS:
            logger.warning(
                "LLM_GATEWAY_URL=%r is not https; use TLS for any non-stub gateway (PRD-061).",
                self.llm_gateway_url,
            )


def is_placeholder(model_id: str) -> bool:
    return model_id.strip() in ("", PLACEHOLDER_MODEL_ID)


@lru_cache
def get_settings() -> Settings:
    return Settings()
