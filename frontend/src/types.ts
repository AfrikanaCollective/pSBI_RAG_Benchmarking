// API shapes shared with the backend (keep aligned with app/api/routes/*).

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  user_id: string;
  roles: string[];
}

export interface MeResponse {
  user_id: string;
  roles: string[];
}

// GET /corpus/review-queue item (app/api/routes/corpus.py).
export interface HeldChunk {
  id: string;
  document_version_id: string;
  document_title: string | null;
  version_label: string | null;
  section_path?: string | null;
  page_start: number;
  page_end: number;
  chunk_type: string;
  text: string;
  figure_ref?: { page?: number; bbox?: number[]; image_sha256?: string | null } | null;
  meta: Record<string, unknown>;
  review_reasons: string[];
}
