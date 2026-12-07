-- =============================================================================
-- Retirement distributions — seed (demo 7001 / 7002 / 7003 / 7011–7017)
-- Prerequisite: retirement_distributions_iceberg.sql
-- =============================================================================
-- 7001 TERMINATION, no exceptions → ProcessDistribution
-- 7002 HARDSHIP missing substantiation → RequestSubstantiation (R2.2)
-- 7003 RMD underpaid → RmdReview (R2.3)
-- 7011 HARDSHIP invalid Safe Harbor category → HardshipCategoryReview (R2.4)
-- 7012 HARDSHIP amount exceeds need → ExcessAmountAudit (R2.5)
-- 7013 HARDSHIP missing self-cert → RequestSelfCertification (R2.6)
-- 7014 HARDSHIP QJSA / spousal consent missing → SpousalConsentValidation (R2.7)
-- 7015 HARDSHIP loan capacity remains → PlanLoanPrecheck (R2.8)
-- 7016 SECURE 2.0 emergency over $1,000 → EmergencyLimitCapReview (R2.9)
-- 7017 TERMINATION with active QDRO → LegalQdroReview (R2.10)
-- =============================================================================



-- Optional cleanup (uncomment for re-seed)
-- TRUNCATE TABLE distribution_outbound_notice;
-- TRUNCATE TABLE distribution_emergency_ytd;
-- TRUNCATE TABLE distribution_court_order;
-- TRUNCATE TABLE distribution_qdro;
-- TRUNCATE TABLE distribution_loan;
-- TRUNCATE TABLE distribution_hardship;
-- TRUNCATE TABLE distribution_rmd;
-- TRUNCATE TABLE distribution_exception;
-- TRUNCATE TABLE distribution_participant;
-- TRUNCATE TABLE distribution_plan;
-- TRUNCATE TABLE distribution_request;


INSERT INTO "iceberg-base"."retirement_distributions".distribution_plan
SELECT * FROM (
  SELECT '401k-alpha' AS plan_id, FALSE AS plan_subject_to_qjsa,
         FALSE AS plan_mandates_loan_exhaustion,
         TIMESTAMP '2026-01-01 00:00:00.000000' AS created_at
  UNION ALL
  SELECT '401k-qjsa', TRUE, FALSE, TIMESTAMP '2026-01-01 00:00:00.000000'
  UNION ALL
  SELECT '401k-loan-first', FALSE, TRUE, TIMESTAMP '2026-01-01 00:00:00.000000'
) s;


INSERT INTO "iceberg-base"."retirement_distributions".distribution_participant
SELECT * FROM (
  SELECT 'P-7001' AS participant_id, 'SINGLE' AS participant_marital_status,
         FALSE AS spousal_consent_verified,
         TIMESTAMP '2026-01-01 00:00:00.000000' AS created_at
  UNION ALL
  SELECT 'P-7002', 'SINGLE', FALSE, TIMESTAMP '2026-01-01 00:00:00.000000'
  UNION ALL
  SELECT 'P-7003', 'SINGLE', FALSE, TIMESTAMP '2026-01-01 00:00:00.000000'
  UNION ALL
  SELECT 'P-7011', 'SINGLE', FALSE, TIMESTAMP '2026-01-01 00:00:00.000000'
  UNION ALL
  SELECT 'P-7012', 'SINGLE', FALSE, TIMESTAMP '2026-01-01 00:00:00.000000'
  UNION ALL
  SELECT 'P-7013', 'SINGLE', FALSE, TIMESTAMP '2026-01-01 00:00:00.000000'
  UNION ALL
  SELECT 'P-7014', 'MARRIED', FALSE, TIMESTAMP '2026-01-01 00:00:00.000000'
  UNION ALL
  SELECT 'P-7015', 'SINGLE', FALSE, TIMESTAMP '2026-01-01 00:00:00.000000'
  UNION ALL
  SELECT 'P-7016', 'SINGLE', FALSE, TIMESTAMP '2026-01-01 00:00:00.000000'
  UNION ALL
  SELECT 'P-7017', 'SINGLE', FALSE, TIMESTAMP '2026-01-01 00:00:00.000000'
) s;


INSERT INTO "iceberg-base"."retirement_distributions".distribution_request
SELECT * FROM (
  SELECT CAST(7001 AS BIGINT) AS distribution_request_id,
         'OPEN' AS request_status_code,
         'TERMINATION' AS distribution_type_code,
         '401k-alpha' AS plan_id,
         'P-7001' AS participant_id,
         FALSE AS hold_or_aml_flag,
         CAST(25000.00 AS DECIMAL(18,2)) AS requested_amount,
         TIMESTAMP '2026-01-15 10:00:00.000000' AS created_at
  UNION ALL
  SELECT 7002, 'OPEN', 'HARDSHIP', '401k-alpha', 'P-7002', FALSE,
         CAST(8000.00 AS DECIMAL(18,2)), TIMESTAMP '2026-02-01 09:30:00.000000'
  UNION ALL
  SELECT 7003, 'OPEN', 'RMD', '401k-alpha', 'P-7003', FALSE,
         CAST(4500.00 AS DECIMAL(18,2)), TIMESTAMP '2026-03-01 11:00:00.000000'
  UNION ALL
  SELECT 7011, 'OPEN', 'HARDSHIP', '401k-alpha', 'P-7011', FALSE,
         CAST(5000.00 AS DECIMAL(18,2)), TIMESTAMP '2026-04-01 09:00:00.000000'
  UNION ALL
  SELECT 7012, 'OPEN', 'HARDSHIP', '401k-alpha', 'P-7012', FALSE,
         CAST(20000.00 AS DECIMAL(18,2)), TIMESTAMP '2026-04-02 09:00:00.000000'
  UNION ALL
  SELECT 7013, 'OPEN', 'HARDSHIP', '401k-alpha', 'P-7013', FALSE,
         CAST(3000.00 AS DECIMAL(18,2)), TIMESTAMP '2026-04-03 09:00:00.000000'
  UNION ALL
  SELECT 7014, 'OPEN', 'HARDSHIP', '401k-qjsa', 'P-7014', FALSE,
         CAST(4000.00 AS DECIMAL(18,2)), TIMESTAMP '2026-04-04 09:00:00.000000'
  UNION ALL
  SELECT 7015, 'OPEN', 'HARDSHIP', '401k-loan-first', 'P-7015', FALSE,
         CAST(6000.00 AS DECIMAL(18,2)), TIMESTAMP '2026-04-05 09:00:00.000000'
  UNION ALL
  SELECT 7016, 'OPEN', 'SECURE20_EMERGENCY', '401k-alpha', 'P-7016', FALSE,
         CAST(1500.00 AS DECIMAL(18,2)), TIMESTAMP '2026-04-06 09:00:00.000000'
  UNION ALL
  SELECT 7017, 'OPEN', 'TERMINATION', '401k-alpha', 'P-7017', FALSE,
         CAST(10000.00 AS DECIMAL(18,2)), TIMESTAMP '2026-04-07 09:00:00.000000'
) s;


INSERT INTO "iceberg-base"."retirement_distributions".distribution_exception
SELECT * FROM (
  SELECT 'EX-7002' AS exception_id,
         CAST(7002 AS BIGINT) AS distribution_request_id,
         'HARDSHIP_SUBSTANTIATION_MISSING' AS reason_code,
         'ExceptionQueue' AS queue,
         '["medical_bills","hardship_attestation"]' AS required_docs,
         TIMESTAMP '2026-02-01 09:35:00.000000' AS created_at
) s;


INSERT INTO "iceberg-base"."retirement_distributions".distribution_rmd
SELECT * FROM (
  SELECT CAST(7301 AS BIGINT) AS rmd_id,
         CAST(7003 AS BIGINT) AS distribution_request_id,
         CAST(2026 AS INT) AS tax_year,
         CAST(12500.00 AS DECIMAL(18,2)) AS required_amount,
         CAST(8000.00 AS DECIMAL(18,2)) AS paid_amount,
         CAST(4500.00 AS DECIMAL(18,2)) AS shortfall_amount,
         CAST('2026-12-31' AS DATE) AS deadline,
         TIMESTAMP '2026-03-01 11:05:00.000000' AS created_at
) s;


INSERT INTO "iceberg-base"."retirement_distributions".distribution_hardship
SELECT * FROM (
  SELECT CAST(7002 AS BIGINT) AS distribution_request_id,
         'MEDICAL' AS hardship_category,
         CAST(8000.00 AS DECIMAL(18,2)) AS documented_financial_need_amount,
         CAST(0.00 AS DECIMAL(18,2)) AS estimated_tax_withholding_amount,
         TRUE AS has_participant_self_certified,
         TRUE AS requires_substantiation_audit,
         TIMESTAMP '2026-02-01 09:32:00.000000' AS created_at
  UNION ALL
  SELECT 7011, 'VACATION', CAST(5000.00 AS DECIMAL(18,2)), CAST(0.00 AS DECIMAL(18,2)),
         TRUE, FALSE, TIMESTAMP '2026-04-01 09:05:00.000000'
  UNION ALL
  SELECT 7012, 'MEDICAL', CAST(5000.00 AS DECIMAL(18,2)), CAST(0.00 AS DECIMAL(18,2)),
         TRUE, FALSE, TIMESTAMP '2026-04-02 09:05:00.000000'
  UNION ALL
  SELECT 7013, 'TUITION', CAST(3000.00 AS DECIMAL(18,2)), CAST(0.00 AS DECIMAL(18,2)),
         FALSE, FALSE, TIMESTAMP '2026-04-03 09:05:00.000000'
  UNION ALL
  SELECT 7014, 'MEDICAL', CAST(4000.00 AS DECIMAL(18,2)), CAST(0.00 AS DECIMAL(18,2)),
         TRUE, FALSE, TIMESTAMP '2026-04-04 09:05:00.000000'
  UNION ALL
  SELECT 7015, 'FUNERAL', CAST(6000.00 AS DECIMAL(18,2)), CAST(0.00 AS DECIMAL(18,2)),
         TRUE, FALSE, TIMESTAMP '2026-04-05 09:05:00.000000'
) s;


INSERT INTO "iceberg-base"."retirement_distributions".distribution_loan
SELECT * FROM (
  SELECT CAST(7015 AS BIGINT) AS distribution_request_id,
         CAST(5000.00 AS DECIMAL(18,2)) AS available_plan_loan_capacity,
         CAST(0.00 AS DECIMAL(18,2)) AS outstanding_loan_balance,
         CAST(50000.00 AS DECIMAL(18,2)) AS max_loan_amount,
         TIMESTAMP '2026-04-05 09:06:00.000000' AS created_at
) s;


INSERT INTO "iceberg-base"."retirement_distributions".distribution_qdro
SELECT * FROM (
  SELECT CAST(7701 AS BIGINT) AS qdro_id,
         CAST(7017 AS BIGINT) AS distribution_request_id,
         TRUE AS is_active,
         'ACTIVE' AS order_status_code,
         'Alternate Payee' AS alternate_payee_name,
         'Domestic relations order hold' AS hold_reason,
         TIMESTAMP '2026-04-07 09:06:00.000000' AS created_at
) s;


INSERT INTO "iceberg-base"."retirement_distributions".distribution_court_order
SELECT * FROM (
  SELECT CAST(7801 AS BIGINT) AS court_order_id,
         CAST(7017 AS BIGINT) AS distribution_request_id,
         '2026-DR-4412' AS docket_number,
         'PENDING' AS status_code,
         TIMESTAMP '2026-04-07 09:07:00.000000' AS created_at
) s;


INSERT INTO "iceberg-base"."retirement_distributions".distribution_emergency_ytd
SELECT * FROM (
  SELECT CAST(7016 AS BIGINT) AS distribution_request_id,
         CAST(2026 AS INT) AS tax_year,
         CAST(0 AS INT) AS prior_count,
         TIMESTAMP '2026-04-06 09:06:00.000000' AS created_at
) s;
