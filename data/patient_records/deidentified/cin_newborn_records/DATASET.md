---
# Operator attestation (ARCH-039 / DEVIATIONS #33). Every field below must be
# filled with real values before `scripts.ingest_deidentified_records` will run.
# Replace every TODO_CONFIRM.
source: "The Clinical Information Network (CIN)"
collection_period: "2021-01-01 to 2024-12-31"
site: "Newborn units of the CIN hospitals"
deidentification_method: "Removal of direct identifiers, inclusion of integer surrogate key"
deidentification_standard: "Local IRB-approved de-identification"
consent_basis: "KEMRI Scientific and Ethics Review Unit (SERU) approval KEMRI/SERU/CGMR-C/307/4901"
licence: "CC BY-NC-SA 4.0"
attested_by: "Timothy Tuti - Primary Investigator"
attested_date: "2026-10-13" 
---

# Dataset: cin_newborn_records

De-identified newborn records from the Clinical Information Network (CIN),
supplied by the operator for the pSBI RAG study platform. Two files, same
source, same EAV structure, covered by the attestation above (operator,
2026-11-25: they replace `rag_dataset.csv` and
`rag_dataset_negative_cases.csv` with exactly the same attestation details;
pSBI_RAG DEVIATIONS.md #3).

**This is real patient-derived data.** It is handled as PHI end to end:
envelope-encrypted at rest, field-level RBAC + RLS, full audit, never leaves
the deployment, never used for training. Dataset files are **not** committed
to version control (`.gitignore`).

## Files (2026-11-25 export)

| File | Patients | Rows | triage_category | Used for |
|---|---|---|---|---|
| `ranking_dataset.csv` | 600 | 20,398 | 100 each: Critical, Substantial, Moderate, Low, Minimal, None | reviewer study only |
| `ablation_rag_dataset.csv` | 7,529 | 256,609 | Critical 1,176 · Substantial 2,066 · Moderate 1,184 · Low 1,430 · Minimal 264 · None 1,409 | evaluation study only |

- The two files share **no** `key` (checked 2026-11-25; re-checked at
  ingestion).
- `triage_category = "None"` marks a **negative case**: the baby does not
  qualify as having pSBI. It is a real value, not "missing".
- Every patient has a `triage_category` row and 27–37 rows in total
  (demographics, encounter details, vitals, history/examination,
  interventions, maternal risk factors, medication).
- Negatives have almost no medication rows (4 in ranking, 33 in ablation, all
  `FALSE`); none has `antibiotics = TRUE`.

## Shape

- Format: EAV / long, columns `key, field_name, field_value, context`.
- One assessment snapshot per patient; `(key, field_name)` is unique.
- `key` is an integer surrogate id (no name / MRN in the source).
- `field_value == "NA"` means **not assessed** (same as the row being
  absent). `"FALSE"` means **assessed and absent / not given**. `"TRUE"`
  means assessed and present. This three-way distinction is preserved end to
  end.

## Known residual identifiers

- `admission_date_time` is retained as a full timestamp (C3, DEVIATIONS #36).
  It is kept for `day_of_life` reconstruction, vitals timestamping, and
  ordering, and is protected like every other field. If your de-identification
  basis requires date shifting or generalisation, add a `date_shift` /
  `generalise_month` transform for `admission_date_time` in `field_mapping.yaml`
  and re-ingest.

## Source variables (39) by context

| context | variables                                                                                                                                        |
|---|--------------------------------------------------------------------------------------------------------------------------------------------------|
| demographics | age_days, birth_weight (kg), gestational_age (weeks), sex, weight_now (kg)                                                                       |
| encounter_details | admission_date_time, birth_date_time *(added 2026-10-14; not mapped, never stored)*, care_setting (all "NBU"), triage_category (Critical / Substantial / Moderate / Low / Minimal) |
| vitals | capillary_refill (1–7 s), heart_rate, oxygen_saturation, respiratory_rate, temparature *(sic — °C)*                                              |
| history_examination | apnoea, bulging_fontanelle, central_cyanosis, convulsions, crackles, difficulty_breathing *(added 2026-10-14)*, difficulty_feeding, floppy, grunting, indrawing, irritable (all TRUE/FALSE) |
| interventions | antibiotics, cpap, feeds, fluids, kmc, oxygen, phenobarbital (all TRUE/FALSE)                                                                    |
| medication | ampicillin, ceftazidime, ceftriaxone, gentamicin, penicillin (all TRUE/FALSE)                                                                    |
| **maternal_risk_factors** *(added 2026-09-18)* | maternal_infection, prom (all TRUE/FALSE) — `prom` = premature/prolonged rupture of membranes (confirmed by operator, 2026-09-18) |

## Mapping

See `field_mapping.yaml`. Transforms of note: `birth_weight`/`weight_now`
kg→g; `sex` normalised to `male`/`female`; `triage_category` kept as given; a literal `"None"` is a negative-case label,
not null (pSBI_RAG DEVIATIONS.md #6). It is used only for stratification and
identifying negatives, never for retrieval, prompts or reviewers;
`birth_date_time` is deliberately unmapped, so it is dropped at ingestion; `temparature` misspelling mapped to `temperature_c`; the 23 boolean
sign/intervention/medication variables expand into
`examination_findings[]` / `interventions[]` / `medications[]`.
`date_of_birth` is derived (`admitted_at − age_days`, approximate).
`maternal_infection`/`prom` expand into `maternal_risk_factors[]` (schema
v1.4.0) — a maternal-history sign list, kept separate from the newborn's own
`examination_findings[]`.

## Limitations

- Single snapshot per patient (no trends).
- `care_setting` is constant in this extract.
- The triage balance in `ranking_dataset.csv` (100 per category) is a
  property of the sample, not of the source population.
- 6 `admission_date_time` values carry a date with no time (parsed as
  midnight UTC).
- Many fields are partially populated — this is expected and exercises the
  SCOPE-2.2 missing-information path.
