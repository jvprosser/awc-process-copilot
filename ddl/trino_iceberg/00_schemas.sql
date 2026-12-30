-- Schemas in catalog iceberg-base.
-- car_insurance_claims is shared by claims and FNOL.
-- ddl/hive_iceberg/ stays until these scripts are applied on Trino
-- and the seed rows are selected back.

CREATE SCHEMA IF NOT EXISTS "iceberg-base"."car_insurance_claims";
CREATE SCHEMA IF NOT EXISTS "iceberg-base"."underwriting";
CREATE SCHEMA IF NOT EXISTS "iceberg-base"."retirement_distributions";
CREATE SCHEMA IF NOT EXISTS "iceberg-base"."agent_ops";
