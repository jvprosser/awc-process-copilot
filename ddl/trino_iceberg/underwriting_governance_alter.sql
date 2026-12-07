-- =============================================================================
-- Underwriting governance columns for playbook 2.2.0
-- Prerequisite: underwriting_iceberg.sql already applied
-- =============================================================================
-- Adds the facts P00–P40 read. Existing rows stay null until
-- underwriting_governance_seed.sql runs.
-- =============================================================================



ALTER TABLE "iceberg-base"."underwriting".submissions ADD COLUMN naics_code            VARCHAR;
ALTER TABLE "iceberg-base"."underwriting".submissions ADD COLUMN has_ofac_match        BOOLEAN;
ALTER TABLE "iceberg-base"."underwriting".submissions ADD COLUMN siu_score             INTEGER;
ALTER TABLE "iceberg-base"."underwriting".submissions ADD COLUMN tax_lien_unresolved   BOOLEAN;

ALTER TABLE "iceberg-base"."underwriting".property_risk_scores ADD COLUMN has_survey_on_file    BOOLEAN;
ALTER TABLE "iceberg-base"."underwriting".property_risk_scores ADD COLUMN survey_age_months     INTEGER;
ALTER TABLE "iceberg-base"."underwriting".property_risk_scores ADD COLUMN wind_tier             INTEGER;
ALTER TABLE "iceberg-base"."underwriting".property_risk_scores ADD COLUMN has_recent_cat_run    BOOLEAN;
ALTER TABLE "iceberg-base"."underwriting".property_risk_scores ADD COLUMN construction_type     VARCHAR;
ALTER TABLE "iceberg-base"."underwriting".property_risk_scores ADD COLUMN year_built            INTEGER;
ALTER TABLE "iceberg-base"."underwriting".property_risk_scores ADD COLUMN wiring_updated        BOOLEAN;
ALTER TABLE "iceberg-base"."underwriting".property_risk_scores ADD COLUMN protection_class      VARCHAR;
ALTER TABLE "iceberg-base"."underwriting".property_risk_scores ADD COLUMN has_sprinklers        BOOLEAN;
ALTER TABLE "iceberg-base"."underwriting".property_risk_scores ADD COLUMN square_footage        INTEGER;

ALTER TABLE "iceberg-base"."underwriting".loss_history_summary ADD COLUMN claims_count_36m      INTEGER;
ALTER TABLE "iceberg-base"."underwriting".loss_history_summary ADD COLUMN total_incurred_36m    BIGINT;
ALTER TABLE "iceberg-base"."underwriting".loss_history_summary ADD COLUMN financial_score       INTEGER;
