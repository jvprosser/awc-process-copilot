-- =============================================================================
-- Car Insurance Claims — Cloudera Hive + Apache Iceberg DDL
-- =============================================================================
-- Engine target : Cloudera Data Platform (CDP) Hive with STORED BY ICEBERG
-- Format        : Iceberg v2, Parquet data files (default write format)
-- Database      : car_insurance_claims
--
-- PURPOSE
--   Physical schema for a personal auto Property and Casualty (P&C) claims
--   warehouse, aligned to Association for Cooperative Operations Research and
--   Development (ACORD) / Object Management Group (OMG) P&C concepts and ready
--   for mapping into a Web Ontology Language (OWL) Terminological Box (TBox)
--   and Resource Description Framework (RDF) Assertion Box (ABox).
--
-- PLANNING DECISIONS (accepted)
--   D1  Lifecycle          : wide-row claim_lifecycle + claim_lifecycle_event (high-value add)
--   D2  Reserves           : claim_reserve + claim_reserve_component (+ txn)
--   D3  Parties            : party + person/organization + party roles
--   D4  Vehicle–Policy     : policy_insurable_object (=1 active link pattern)
--   D5  Reserve history    : claim_reserve_transaction allowed; is_current flag
--   D6  Identity           : surrogate keys; business keys documented for OWL
--   D7  Post-MVT axis      : light standards alignment in properties; then dict
--   D8  Coverage           : first-class coverage + policy_coverage
--   D9  Loss vs claim      : loss_event + claim
--   D10 Money              : DECIMAL(18,2) + ISO 4217 currency_code
--   D11 Codes              : ref_code_list / ref_code (SKOS-ready)
--   D12 PII                : person holds PII; organization for vendors/firms
--
-- HIGH-VALUE EXTENSION (accepted): drivers, geo_location, police report, fault,
--   injuries, damage assessment, claim folder/documents, settlement offers,
--   subrogation, recoveries, litigation, fraud/SIU assessment, other insurance,
--   lifecycle events.
--
-- ACRONYMS (defined once for agent / Large Language Model (LLM) context)
--   ACORD  Association for Cooperative Operations Research and Development
--   ABox   Assertion Box (OWL instance data)
--   BI     Bodily Injury
--   CDP    Cloudera Data Platform
--   DDL    Data Definition Language
--   FIBO   Financial Industry Business Ontology
--   FK     Foreign Key
--   FNOL   First Notice of Loss
--   IBNR   Incurred But Not Reported (reserve concept; not modeled as table yet)
--   IRI    Internationalized Resource Identifier
--   ISO    International Organization for Standardization
--   LLM    Large Language Model
--   MVT    Minimal Viable TBox
--   OEM    Original Equipment Manufacturer
--   OMG    Object Management Group
--   OWL    Web Ontology Language
--   P&C    Property and Casualty
--   PD     Property Damage
--   PII    Personally Identifiable Information
--   PK     Primary Key
--   RDF    Resource Description Framework
--   SHACL  Shapes Constraint Language
--   SIU    Special Investigations Unit (fraud investigation function)
--   SKOS   Simple Knowledge Organization System
--   SWRL   Semantic Web Rule Language
--   TBox   Terminological Box (OWL schema: classes, properties, axioms)
--   VIN    Vehicle Identification Number
--
-- ENTITY RELATIONSHIP SPINE (logical FK graph; not Hive-enforced)
--   party 1──1 person | organization
--   party 1──* party_postal_address
--   party 1──* policy_party_role *──1 insurance_policy
--   party 1──1 driver (driver is a person party specialization)
--   geo_location (first-class) <- loss_event, police_report
--   insurance_policy 1──* policy_coverage *──1 coverage
--   insurance_policy 1──* policy_insurable_object *──1 insurable_object
--   insurance_policy 1──* policy_driver *──1 driver
--   insurable_object 1──1 vehicle
--   loss_event 1──* claim
--   loss_event 1──* loss_driver *──1 driver
--   loss_event 0──1 geo_location
--   loss_event 0──* police_report
--   insurance_policy 1──* claim
--   claim 0──1 insurable_object (vehicle)
--   claim 0──1 policy_coverage
--   claim 1──* claim_party_role *──1 party
--   claim 1──* claim_lifecycle
--   claim 1──* claim_lifecycle_event
--   claim 1──* claim_reserve 1──* claim_reserve_component
--   claim_reserve 1──* claim_reserve_transaction
--   claim 1──* claim_payment
--   claim 1──* claim_recovery
--   claim 1──* repair_engagement *──1 party (vendor organization)
--   claim 1──* claim_injury *──1 party (injured person)
--   claim 1──* damage_assessment
--   claim 1──* fault_determination
--   claim 1──* claim_offer
--   claim 1──* subrogation_case
--   claim 1──* litigation_case
--   claim 1──* fraud_assessment
--   claim 1──* other_insurance
--   claim 1──1 claim_folder 1──* claim_document
--   subrogation_case / salvage / deductible -> claim_recovery
--
-- OWL / RDF MAPPING HINTS (see TBLPROPERTIES llm.* on each table)
--   Tables map to owl:Class; columns to owl:DatatypeProperty or coded concepts;
--   FK columns map to owl:ObjectProperty. Preferred IRI pattern (D6):
--     https://example.org/ins/id/{TableCamel}/{surrogate_id}
--   Business keys (claim_number, policy_number, vin) are owl:hasKey candidates.
--
-- AGENT / LLM PROPERTY CONVENTION (custom TBLPROPERTIES)
--   llm.domain                  Business domain tag
--   llm.ontology_class          Primary OWL class name for this table
--   llm.acord_concept           Closest ACORD information-model concept
--   llm.omg_pc_entity           Closest OMG P&C entity
--   llm.fibo_alignment          FIBO alignment note (often "extend")
--   llm.primary_key             Surrogate PK column(s)
--   llm.business_key            Natural / business key column(s)
--   llm.foreign_keys            Semicolon-separated child->parent.col refs
--   llm.object_properties       Suggested RDF object property names
--   llm.pii                     true|false|mixed — Personally Identifiable Info
--   llm.sensitivity             public|internal|confidential|restricted
--   llm.grain                   What one row represents
--   llm.partitioning_rationale  Why the Iceberg partition spec was chosen
--   llm.competency_questions    Questions this table helps answer
--   llm.related_tables          Neighbor tables for join discovery
--   llm.decision_refs           Planning decision ids that shaped this table
--   llm.notes                   Extra context for retrieval-augmented agents
--
-- NOTES
--   * Hive/Iceberg does not enforce PK/FK; relationships are documented for
--     humans, LLMs, and SHACL/OWL layers.
--   * Prefer CREATE EXTERNAL TABLE for Iceberg on Cloudera Hive.
--   * Adjust LOCATION via database managed location or cluster defaults.
-- =============================================================================






-- =============================================================================
-- REFERENCE / CODE LISTS (SKOS-ready controlled vocabularies)
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".ref_code_list (
  code_list_id        VARCHAR  COMMENT 'PK. Stable list identifier, e.g. CLAIM_STATUS, COVERAGE_TYPE, PARTY_ROLE_TYPE. Maps to skos:ConceptScheme.',
  code_list_name      VARCHAR  COMMENT 'Human-readable name of the code list for UI and agent display.',
  description         VARCHAR  COMMENT 'Long-form definition of the vocabulary purpose and ownership.',
  owning_steward      VARCHAR  COMMENT 'Data steward team (e.g. Claims, Actuarial, Underwriting).',
  is_acord_aligned    BOOLEAN COMMENT 'True when values are intended to align with ACORD codelist semantics.',
  created_at          TIMESTAMP(6) COMMENT 'Row creation timestamp (UTC recommended).'

)
COMMENT 'SKOS-ready registry of controlled vocabularies (code lists) used across the car insurance claims domain. Each list groups allowable code_value rows in ref_code. Agents should resolve free-text status fields to these lists before reasoning.'
WITH (
  format = 'PARQUET',
  format_version = 2
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".ref_code (
  code_list_id        VARCHAR  COMMENT 'FK -> ref_code_list.code_list_id. Concept scheme membership.',
  code_value          VARCHAR  COMMENT 'PK part. Machine code, e.g. OPEN, COLLISION, ADJUSTER. Maps to skos:Concept notation.',
  code_label          VARCHAR  COMMENT 'Display label (skos:prefLabel).',
  description         VARCHAR  COMMENT 'Definition (skos:definition). Critical for LLM disambiguation.',
  is_active           BOOLEAN COMMENT 'Soft-deprecate codes without breaking historical facts.',
  sort_order          INTEGER     COMMENT 'Optional UI / report ordering.',
  parent_code_value   VARCHAR  COMMENT 'Optional hierarchy within the same list (skos:broader).',
  external_acord_code VARCHAR  COMMENT 'Optional ACORD codelist value for interoperability.',
  created_at          TIMESTAMP(6) COMMENT 'Row creation timestamp (UTC recommended).'

)
COMMENT 'Allowable coded values for a ref_code_list. Use these codes in transactional tables (*_code columns) instead of free text so OWL enumerations and SHACL in-value constraints stay stable.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['code_list_id']
);


-- =============================================================================
-- PARTY MODEL (ACORD / OMG Party + Person / Organization)
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".party (
  party_id            BIGINT  COMMENT 'PK. Surrogate party identifier. OWL IRI local name candidate.',
  party_type_code     VARCHAR  COMMENT 'FK-code -> ref_code(PARTY_TYPE): PERSON | ORGANIZATION. Discriminator for person vs organization subtype tables.',
  created_at          TIMESTAMP(6) COMMENT 'Party record creation timestamp.',
  source_system       VARCHAR  COMMENT 'System of record that minted party_id (lineage for agents).'

)
COMMENT 'Canonical Party hub (ACORD/OMG). Every person or organization that can play roles on policies or claims has exactly one party_id. Do not store PII here; see person and party_postal_address.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['party_type_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".person (
  party_id                 BIGINT  COMMENT 'PK/FK -> party.party_id where party_type_code=PERSON.',
  first_name               VARCHAR  COMMENT 'PII. Given name.',
  last_name                VARCHAR  COMMENT 'PII. Family name.',
  birth_date               DATE    COMMENT 'PII. Date of birth (canonical name; was date_of_birth).',
  gender_code              VARCHAR  COMMENT 'Code -> ref_code(GENDER).',
  marital_status_code      VARCHAR  COMMENT 'Code -> ref_code(MARITAL_STATUS).',
  email_address            VARCHAR  COMMENT 'PII. Primary email (was email).',
  phone_number             VARCHAR  COMMENT 'PII. Primary phone in E.164 when possible.',
  customer_tenure_years    INTEGER     COMMENT 'Years as customer; underwriting/risk feature.',
  prior_claims_count       INTEGER     COMMENT 'Count of prior claims known at underwriting/servicing time.',
  prior_fraud_indicator    BOOLEAN COMMENT 'Prior fraud history indicator (was prior_fraud_flag).',
  created_at               TIMESTAMP(6) COMMENT 'Person detail creation timestamp.'

)
COMMENT 'Person subtype of Party. Holds demographic and contact PII for individual policyholders, claimants, adjusters (if persons), attorneys, etc. Migrated from legacy policyholders table plus other person roles.'
WITH (
  format = 'PARQUET',
  format_version = 2
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".organization (
  party_id                 BIGINT  COMMENT 'PK/FK -> party.party_id where party_type_code=ORGANIZATION.',
  legal_name               VARCHAR  COMMENT 'Registered legal name (e.g. body shop corporation).',
  trade_name               VARCHAR  COMMENT 'Doing-business-as / brand name shown on estimates.',
  organization_type_code   VARCHAR  COMMENT 'Code -> ref_code(ORGANIZATION_TYPE): REPAIR_VENDOR | LAW_FIRM | INSURER | LIENHOLDER | OTHER.',
  tax_identifier           VARCHAR  COMMENT 'Sensitive. Tax id when required for payments; protect like PII.',
  created_at               TIMESTAMP(6) COMMENT 'Organization detail creation timestamp.'

)
COMMENT 'Organization subtype of Party for repair vendors, law firms, lienholders, carriers, etc. Replaces denormalized body_shop_name / vendor_id strings on repair tables.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['organization_type_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".party_postal_address (
  address_id                        BIGINT  COMMENT 'PK. Surrogate address identifier.',
  party_id                          BIGINT  COMMENT 'FK -> party.party_id. Address owner.',
  address_type_code                 VARCHAR  COMMENT 'Code -> ref_code(ADDRESS_TYPE): MAILING | GARAGING | BILLING | PHYSICAL.',
  street_line_1                     VARCHAR  COMMENT 'PII. Address line 1 (was street_address).',
  street_line_2                     VARCHAR  COMMENT 'PII. Address line 2 optional.',
  city_name                         VARCHAR  COMMENT 'PII. City / locality.',
  country_subdivision_code          VARCHAR  COMMENT 'State/province code (was state). Prefer ISO 3166-2 subdivision where applicable.',
  postal_code                       VARCHAR  COMMENT 'PII. Postal/ZIP code (was zip_code).',
  country_code                      VARCHAR  COMMENT 'ISO 3166-1 alpha-2 country code.',
  valid_from_date                   DATE    COMMENT 'Address effective from (inclusive).',
  valid_to_date                     DATE    COMMENT 'Address effective to (inclusive); NULL = current.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Postal addresses for parties with type and validity window. Supports mailing vs garaging distinctions common in auto underwriting and claims.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['country_subdivision_code']
);


-- =============================================================================
-- POLICY AND COVERAGE
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".insurance_policy (
  policy_id                 BIGINT  COMMENT 'PK. Surrogate policy identifier.',
  policy_number             VARCHAR  COMMENT 'Business key. Human-facing policy number. owl:hasKey candidate.',
  issuing_insurer_party_id  BIGINT  COMMENT 'FK -> party/organization. Issuing carrier when multi-carrier warehouse.',
  policy_type_code          VARCHAR  COMMENT 'Code -> ref_code(POLICY_TYPE): PERSONAL_AUTO | ...',
  policy_status_code        VARCHAR  COMMENT 'Code -> ref_code(POLICY_STATUS): ACTIVE | LAPSED | CANCELLED | EXPIRED | PENDING.',
  effective_date            DATE    COMMENT 'Policy term start (inclusive).',
  expiration_date           DATE    COMMENT 'Policy term end (inclusive/exclusive per carrier rule — document in ETL).',
  cancellation_date         DATE    COMMENT 'Mid-term cancellation date if applicable.',
  annual_premium_amount     DECIMAL(18,2) COMMENT 'Annualized premium amount.',
  premium_currency_code     VARCHAR  COMMENT 'ISO 4217 currency code for premium (e.g. USD). CHAR(3) semantic; stored as STRING for Hive portability.',
  created_at                TIMESTAMP(6) COMMENT 'Policy record creation timestamp.'

)
COMMENT 'Insurance policy contract header (ACORD Policy / OMG Agreement subtype / FIBO Insurance Policy extension point). Coverage limits and deductibles live in policy_coverage, not as single booleans on this row.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['policy_status_code', 'year(effective_date)']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".policy_party_role (
  policy_party_role_id  BIGINT  COMMENT 'PK. Surrogate for a party playing a role on a policy.',
  policy_id             BIGINT  COMMENT 'FK -> insurance_policy.policy_id.',
  party_id              BIGINT  COMMENT 'FK -> party.party_id.',
  role_type_code        VARCHAR  COMMENT 'Code -> ref_code(PARTY_ROLE_TYPE): POLICYHOLDER | NAMED_INSURED | LIENHOLDER | AGENT | UNDERWRITER.',
  effective_date        DATE    COMMENT 'Role effective from.',
  expiration_date       DATE    COMMENT 'Role effective to; NULL = current.',
  is_primary_role       BOOLEAN COMMENT 'True for primary policyholder / primary named insured.',
  created_at            TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'ACORD/OMG Party Role on a Policy. Replaces a single policyholder_id FK on the policy header and supports lienholders and named insureds.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['role_type_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".coverage (
  coverage_id           BIGINT  COMMENT 'PK. Surrogate coverage product identifier.',
  coverage_type_code    VARCHAR  COMMENT 'Code -> ref_code(COVERAGE_TYPE): COLLISION | COMPREHENSIVE | BI_LIABILITY | PD_LIABILITY | RENTAL | MED_PAY | UMBI | UMPD | ...',
  coverage_name         VARCHAR  COMMENT 'Display name for the coverage product.',
  description           VARCHAR  COMMENT 'Business definition of what the coverage indemnifies.',
  is_active             BOOLEAN COMMENT 'Whether coverage may be newly bound.'

)
COMMENT 'Catalog of coverage types (ACORD coverage / OMG Coverage). Instantiated on policies via policy_coverage. Replaces has_collision_coverage / has_comprehensive_coverage booleans.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['coverage_type_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".policy_coverage (
  policy_coverage_id      BIGINT  COMMENT 'PK. Surrogate for coverage bound on a policy (OMG Policy Coverage Detail).',
  policy_id               BIGINT  COMMENT 'FK -> insurance_policy.policy_id.',
  coverage_id             BIGINT  COMMENT 'FK -> coverage.coverage_id.',
  deductible_amount       DECIMAL(18,2) COMMENT 'Deductible for this coverage.',
  coverage_limit_amount   DECIMAL(18,2) COMMENT 'Limit amount for this coverage.',
  limit_basis_code        VARCHAR  COMMENT 'Code -> ref_code(LIMIT_BASIS): PER_OCCURRENCE | PER_PERSON | COMBINED_SINGLE_LIMIT | AGGREGATE.',
  currency_code           VARCHAR  COMMENT 'ISO 4217 currency for deductible and limit amounts.',
  effective_date          DATE    COMMENT 'Coverage endorsement effective from.',
  expiration_date         DATE    COMMENT 'Coverage endorsement effective to; NULL = through policy term.',
  is_active               BOOLEAN COMMENT 'Whether this binding is currently active.',
  created_at              TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'OMG Policy Coverage Detail: link among Policy, Coverage, and (via claim.policy_coverage_id) Claim. Stores per-coverage deductible and limit instead of policy-level single limit/deductible.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['is_active']
);


-- =============================================================================
-- INSURABLE OBJECT / VEHICLE
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".insurable_object (
  insurable_object_id         BIGINT  COMMENT 'PK. Surrogate for any insurable object (vehicle, etc.).',
  insurable_object_type_code  VARCHAR  COMMENT 'Code -> ref_code(INSURABLE_OBJECT_TYPE): VEHICLE | ... OMG Insurable Object discriminator.',
  created_at                  TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'OMG Insurable Object hub. Vehicles and future object types (e.g. equipment) specialize this identifier. Claims and policy links should prefer insurable_object_id for polymorphism.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['insurable_object_type_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".vehicle (
  insurable_object_id                     BIGINT  COMMENT 'PK/FK -> insurable_object.insurable_object_id where type=VEHICLE. Legacy vehicle_id maps here.',
  vin                                     VARCHAR  COMMENT 'Vehicle Identification Number. owl:hasKey / inverse-functional candidate.',
  make_name                               VARCHAR  COMMENT 'Manufacturer make (was make).',
  model_name                              VARCHAR  COMMENT 'Model name (was model).',
  model_year                              INTEGER     COMMENT 'Model year (was year).',
  trim_name                               VARCHAR  COMMENT 'Trim level (was trim).',
  license_plate_number                    VARCHAR  COMMENT 'Plate number (was license_plate). Semi-sensitive.',
  registration_country_subdivision_code   VARCHAR  COMMENT 'Registration state/province (was registration_state).',
  primary_use_code                        VARCHAR  COMMENT 'Code -> ref_code(PRIMARY_USE): COMMUTE | PLEASURE | BUSINESS | FARM.',
  annual_mileage_amount                   INTEGER     COMMENT 'Stated annual mileage (was annual_mileage).',
  telematics_installed_indicator          BOOLEAN COMMENT 'Telematics device installed (was has_telematics_installed).',
  estimated_market_value_amount           DECIMAL(18,2) COMMENT 'Estimated market value (was INT estimated_market_value).',
  market_value_currency_code              VARCHAR  COMMENT 'ISO 4217 currency for market value.',
  created_at                              TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Vehicle specialization of Insurable Object (OMG Vehicle). Asset inventory for covered automobiles including VIN, specs, telematics, and usage.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['make_name', 'model_year']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".policy_insurable_object (
  policy_insurable_object_id  BIGINT  COMMENT 'PK. Surrogate for policy–object coverage link.',
  policy_id                   BIGINT  COMMENT 'FK -> insurance_policy.policy_id.',
  insurable_object_id         BIGINT  COMMENT 'FK -> insurable_object.insurable_object_id (vehicle).',
  effective_date              DATE    COMMENT 'Object added to policy effective from. Supports endorsements (D4).',
  expiration_date             DATE    COMMENT 'Removed/replaced effective to; NULL = current.',
  garaging_address_id         BIGINT  COMMENT 'Optional FK -> party_postal_address.address_id for garaging location.',
  is_primary_vehicle          BOOLEAN COMMENT 'Primary vehicle on the policy when multiple.',
  created_at                  TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Associative entity linking policies to insured vehicles/objects with effective dating. Enforces the industry pattern that coverage of an object under a policy can change over time without rewriting vehicle rows.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(effective_date)']
);


-- =============================================================================
-- LOSS EVENT AND CLAIM (FNOL)
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".loss_event (
  loss_event_id               BIGINT  COMMENT 'PK. Surrogate loss occurrence identifier.',
  loss_datetime               TIMESTAMP(6) COMMENT 'Best-known date/time of loss (may be date-only in source with 00:00).',
  loss_date                   DATE    COMMENT 'Loss calendar date; preferred partition/analytics field.',
  loss_cause_code             VARCHAR  COMMENT 'Code -> ref_code(LOSS_CAUSE): COLLISION | THEFT | WEATHER | VANDALISM | GLASS | OTHER.',
  location_id                 BIGINT  COMMENT 'FK -> geo_location.location_id. First-class loss scene (prefer over fragmented postal fields).',
  loss_location_postal_code   VARCHAR  COMMENT 'Optional postal/region code where loss occurred (legacy/denormalized).',
  loss_location_country_subdivision_code VARCHAR COMMENT 'State/province of loss location (denormalized convenience).',
  loss_description            VARCHAR  COMMENT 'Free-text FNOL narrative; useful for NLP agents; may contain PII.',
  created_at                  TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Real-world loss occurrence (peril event). Separated from claim (D9) so one loss can relate to multiple claims/coverages over time. Claim.fnol_report_datetime remains the notice timestamp.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(loss_date)', 'loss_cause_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim (
  claim_id                    BIGINT  COMMENT 'PK. Surrogate claim identifier.',
  claim_number                VARCHAR  COMMENT 'Business key. FNOL/case number. owl:hasKey candidate.',
  loss_event_id               BIGINT  COMMENT 'FK -> loss_event.loss_event_id. Occurrence underlying this claim.',
  policy_id                   BIGINT  COMMENT 'FK -> insurance_policy.policy_id. Policy against which claim is filed.',
  insurable_object_id         BIGINT  COMMENT 'FK -> insurable_object.insurable_object_id. Usually the damaged/involved vehicle.',
  policy_coverage_id          BIGINT  COMMENT 'FK -> policy_coverage.policy_coverage_id. Coverage path for the claim when known.',
  fnol_report_datetime        TIMESTAMP(6) COMMENT 'First Notice of Loss report timestamp (expanded from report_date).',
  claim_status_code           VARCHAR  COMMENT 'Code -> ref_code(CLAIM_STATUS): OPEN | CLOSED | REOPENED | DENIED | IN_LITIGATION.',
  fraudulent_claim_indicator  BOOLEAN COMMENT 'Fraud indicator (was is_fraudulent_flag). Prefer workflow classes in OWL for suspected vs confirmed.',
  litigation_indicator        BOOLEAN COMMENT 'True when claim is in litigation (broader than attorney_retained_flag).',
  subrogation_indicator       BOOLEAN COMMENT 'True when subrogation/recovery is pursued (was subrogation_flag).',
  total_loss_indicator        BOOLEAN COMMENT 'True when vehicle is total loss.',
  created_at                  TIMESTAMP(6) COMMENT 'Claim case creation timestamp.'

)
COMMENT 'Master claim / FNOL case (ACORD Claim / OMG Claim). Tracks status and risk indicators (fraud, litigation, subrogation, total loss). Financials, lifecycle, payments, and repairs are child tables. Attorney retention also represented via claim_party_role ATTORNEY.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(fnol_report_datetime)', 'claim_status_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_party_role (
  claim_party_role_id     BIGINT  COMMENT 'PK. Surrogate for a party playing a role on a claim.',
  claim_id                BIGINT  COMMENT 'FK -> claim.claim_id.',
  party_id                BIGINT  COMMENT 'FK -> party.party_id.',
  role_type_code          VARCHAR  COMMENT 'Code -> ref_code(PARTY_ROLE_TYPE): CLAIMANT | INSURED | ADJUSTER | ATTORNEY | ADVERSE_PARTY | WITNESS | MEDICAL_PROVIDER.',
  assigned_at             TIMESTAMP(6) COMMENT 'When the role assignment started (critical for adjuster cycle time).',
  unassigned_at           TIMESTAMP(6) COMMENT 'When the role assignment ended; NULL if current.',
  is_current_assignment   BOOLEAN COMMENT 'True for the active assignment of this role type (e.g. current adjuster).',
  created_at              TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'ACORD/OMG Party Role on a Claim. Replaces assigned_adjuster_id string and attorney_retained_flag-only modeling. Supports adjuster history, attorneys, claimants, and adverse parties.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['role_type_code', 'is_current_assignment']
);


-- =============================================================================
-- OPERATIONAL LIFECYCLE (D1 wide-row)
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_lifecycle (
  claim_lifecycle_id          BIGINT  COMMENT 'PK. Surrogate lifecycle record id (was milestone_id).',
  claim_id                    BIGINT  COMMENT 'FK -> claim.claim_id.',
  intake_datetime             TIMESTAMP(6) COMMENT 'Intake phase timestamp (was intake_timestamp).',
  triage_datetime             TIMESTAMP(6) COMMENT 'Triage phase timestamp.',
  inspection_datetime         TIMESTAMP(6) COMMENT 'Inspection phase timestamp.',
  settlement_offer_datetime   TIMESTAMP(6) COMMENT 'Settlement offer timestamp.',
  closed_datetime             TIMESTAMP(6) COMMENT 'Claim closed timestamp.',
  current_adjuster_party_id   BIGINT  COMMENT 'Denormalized FK -> party.party_id for current adjuster (optional convenience; authoritative history in claim_party_role).',
  last_updated_at             TIMESTAMP(6) COMMENT 'Last update to this lifecycle row.'

)
COMMENT 'Operational cycle-time wide row (D1): intake, triage, inspection, settlement offer, closed. Prefer claim_party_role for adjuster history. Future claim_lifecycle_event table may reify phases as events without replacing this mart-friendly row.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['bucket(current_adjuster_party_id, 16)']
);


-- =============================================================================
-- RESERVES (D2 / D5)
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_reserve (
  claim_reserve_id              BIGINT  COMMENT 'PK. Surrogate reserve header id (was reserve_id).',
  claim_id                      BIGINT  COMMENT 'FK -> claim.claim_id.',
  reserve_status_code           VARCHAR  COMMENT 'Code -> ref_code(RESERVE_STATUS): OPEN | CLOSED.',
  currency_code                 VARCHAR  COMMENT 'ISO 4217 currency for all amounts on this reserve header/components.',
  initial_loss_reserve_amount   DECIMAL(18,2) COMMENT 'Initial loss reserve set at setup (was initial_loss_reserve).',
  revised_reserve_total_amount  DECIMAL(18,2) COMMENT 'Current revised total reserve (was revised_reserve_total).',
  is_current                    BOOLEAN COMMENT 'D5: true for the current reserve header version used in reporting.',
  last_updated_at               TIMESTAMP(6) COMMENT 'Last actuarial/claims update (was last_updated).',
  created_at                    TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Claim reserve header (OMG Claim Amount / reserve patterns; ACME-style LossReserve). PD/BI/expense breakdowns are in claim_reserve_component. History of changes in claim_reserve_transaction.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['is_current', 'reserve_status_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_reserve_component (
  claim_reserve_component_id  BIGINT  COMMENT 'PK. Surrogate component id.',
  claim_reserve_id            BIGINT  COMMENT 'FK -> claim_reserve.claim_reserve_id.',
  reserve_type_code           VARCHAR  COMMENT 'Code -> ref_code(RESERVE_TYPE): LOSS_PD | LOSS_BI | EXPENSE_ALE | EXPENSE_LEGAL | EXPENSE_ADJUSTING | RENTAL | OTHER.',
  reserve_amount              DECIMAL(18,2) COMMENT 'Component reserve amount in header currency.',
  created_at                  TIMESTAMP(6) COMMENT 'Row creation timestamp.',
  last_updated_at             TIMESTAMP(6) COMMENT 'Last update timestamp.'

)
COMMENT 'Typed reserve components. Migrates legacy property_damage_reserve and bodily_injury_reserve columns into LOSS_PD and LOSS_BI codes; supports expense reserves aligned to industry Loss vs Expense patterns.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['reserve_type_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_reserve_transaction (
  claim_reserve_txn_id    BIGINT  COMMENT 'PK. Surrogate reserve ledger transaction id.',
  claim_reserve_id        BIGINT  COMMENT 'FK -> claim_reserve.claim_reserve_id.',
  transaction_datetime    TIMESTAMP(6) COMMENT 'When the reserve change was booked.',
  reserve_type_code       VARCHAR  COMMENT 'Code -> ref_code(RESERVE_TYPE). Component affected by the delta.',
  change_amount           DECIMAL(18,2) COMMENT 'Signed delta to the component reserve (positive increase / negative decrease).',
  reason_code             VARCHAR  COMMENT 'Code or short reason for the change (e.g. NEW_INFO, SETTLEMENT, REOPEN).',
  created_by_party_id     BIGINT  COMMENT 'Optional FK -> party.party_id of adjuster/actuarial user.',
  created_at              TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Reserve change history (D5). Enables audit of how case reserves evolved; current balances remain on claim_reserve / claim_reserve_component.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(transaction_datetime)', 'reserve_type_code']
);


-- =============================================================================
-- PAYMENTS / CLAIM AMOUNTS (ledger)
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_payment (
  claim_payment_id            BIGINT  COMMENT 'PK. Surrogate payment id (was transaction_id).',
  claim_id                    BIGINT  COMMENT 'FK -> claim.claim_id.',
  payment_datetime            TIMESTAMP(6) COMMENT 'Best-known payment timestamp.',
  payment_date                DATE    COMMENT 'Payment calendar date; partition-friendly (was transaction_date).',
  payment_category_code       VARCHAR  COMMENT 'Code -> ref_code(PAYMENT_CATEGORY): LOSS | EXPENSE | RENTAL | SALVAGE | MEDICAL | OTHER (was payment_category).',
  payment_amount              DECIMAL(18,2) COMMENT 'Gross amount paid for this transaction (was amount_paid).',
  deductible_applied_amount   DECIMAL(18,2) COMMENT 'Deductible applied on this payment (was deductible_applied).',
  currency_code               VARCHAR  COMMENT 'ISO 4217 currency code.',
  payee_party_id              BIGINT  COMMENT 'FK -> party.party_id. Payee as first-class party when known.',
  payee_type_code             VARCHAR  COMMENT 'Code -> ref_code(PAYEE_TYPE): INSURED | BODY_SHOP | CLAIMANT | ATTORNEY | LIENHOLDER | OTHER (was payee_type).',
  payment_status_code         VARCHAR  COMMENT 'Code -> ref_code(PAYMENT_STATUS): PENDING | ISSUED | CLEARED | VOID | STOPPED (was payment_status).',
  policy_coverage_id          BIGINT  COMMENT 'Optional FK -> policy_coverage.policy_coverage_id for coverage-level payment attribution.',
  created_at                  TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Financial ledger of claim disbursements (OMG Claim Amount payments / ACORD payment concepts). Categorized by payment type, payee party/type, deductible, and settlement status.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(payment_date)', 'payment_category_code']
);


-- =============================================================================
-- REPAIR / VENDOR ENGAGEMENT
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".repair_engagement (
  repair_engagement_id              BIGINT  COMMENT 'PK. Surrogate repair engagement id (was repair_id).',
  claim_id                          BIGINT  COMMENT 'FK -> claim.claim_id.',
  vendor_party_id                   BIGINT  COMMENT 'FK -> party.party_id (organization repair vendor). Replaces vendor_id + body_shop_name.',
  estimate_status_code              VARCHAR  COMMENT 'Code -> ref_code(ESTIMATE_STATUS): ESTIMATED | APPROVED | IN_REPAIR | COMPLETED | SUPPLEMENTED.',
  estimated_repair_hours            DECIMAL(8,2) COMMENT 'Estimated labor hours (precision widened from DECIMAL(5,2)).',
  parts_cost_oem_amount             DECIMAL(18,2) COMMENT 'OEM parts cost (was parts_cost_oem).',
  parts_cost_aftermarket_amount     DECIMAL(18,2) COMMENT 'Aftermarket parts cost (was parts_cost_aftermarket).',
  labor_cost_amount                 DECIMAL(18,2) COMMENT 'Labor cost (was labor_cost).',
  rental_car_days_count             INTEGER     COMMENT 'Rental days (was rental_car_days).',
  rental_car_total_amount           DECIMAL(18,2) COMMENT 'Rental total cost (was rental_car_total_cost).',
  currency_code                     VARCHAR  COMMENT 'ISO 4217 currency for money columns.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.',
  last_updated_at                   TIMESTAMP(6) COMMENT 'Last update timestamp.'

)
COMMENT 'Repair shop / vendor performance and estimate facts for a claim: hours, OEM vs aftermarket parts, labor, and rental car spend. Vendor identity is a Party/Organization.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['bucket(vendor_party_id, 32)']
);


-- =============================================================================
-- HIGH-VALUE EXTENSION: GEO_LOCATION
-- Table is geo_location (not location): LOCATION is reserved in Impala.
-- PK/FK column stays location_id.
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".geo_location (
  location_id                       BIGINT  COMMENT 'PK. Surrogate location identifier.',
  location_type_code                VARCHAR  COMMENT 'Code -> ref_code(LOCATION_TYPE): LOSS_SCENE | GARAGING | INTERSECTION | PARKING_LOT | HIGHWAY | OTHER.',
  location_name                     VARCHAR  COMMENT 'Optional place name (intersection name, landmark, facility).',
  street_line_1                     VARCHAR  COMMENT 'Street address line 1 when known.',
  street_line_2                     VARCHAR  COMMENT 'Street address line 2 optional.',
  city_name                         VARCHAR  COMMENT 'City / locality.',
  country_subdivision_code          VARCHAR  COMMENT 'State/province code.',
  postal_code                       VARCHAR  COMMENT 'Postal/ZIP code.',
  country_code                      VARCHAR  COMMENT 'ISO 3166-1 alpha-2.',
  latitude                          DECIMAL(9,6) COMMENT 'Optional geocode latitude (WGS84).',
  longitude                         DECIMAL(9,6) COMMENT 'Optional geocode longitude (WGS84).',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'First-class geographic location for loss scenes, garaging, and related claim geography. Prefer referencing location_id from loss_event and police_report instead of duplicating address fragments.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['country_subdivision_code']
);


-- =============================================================================
-- HIGH-VALUE EXTENSION: DRIVERS
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".driver (
  driver_id                         BIGINT  COMMENT 'PK. Surrogate driver identifier.',
  party_id                          BIGINT  COMMENT 'FK -> party.party_id (PERSON). Driver is a person party.',
  license_number                    VARCHAR  COMMENT 'PII/sensitive. Driver license number (mask in LLM contexts).',
  license_country_subdivision_code  VARCHAR  COMMENT 'Licensing state/province.',
  license_country_code              VARCHAR  COMMENT 'ISO 3166-1 alpha-2 of licensing authority country.',
  license_status_code               VARCHAR  COMMENT 'Code -> ref_code(LICENSE_STATUS): VALID | SUSPENDED | EXPIRED | REVOKED | UNKNOWN.',
  license_class_code                VARCHAR  COMMENT 'License class if captured (e.g. passenger auto).',
  date_first_licensed               DATE    COMMENT 'Optional first-licensed date for experience calculations.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Driver identity separate from policyholder. Links to person via party_id. Used by policy_driver (rated/declared drivers) and loss_driver (operators in the loss).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['license_country_subdivision_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".policy_driver (
  policy_driver_id                  BIGINT  COMMENT 'PK. Surrogate for driver listed/rated on a policy.',
  policy_id                         BIGINT  COMMENT 'FK -> insurance_policy.policy_id.',
  driver_id                         BIGINT  COMMENT 'FK -> driver.driver_id.',
  driver_relationship_code          VARCHAR  COMMENT 'Code -> ref_code(DRIVER_RELATIONSHIP): NAMED_INSURED | SPOUSE | CHILD | OTHER_RESIDENT | EXCLUDED | PERMISSIVE.',
  is_primary_driver                 BOOLEAN COMMENT 'True if primary rated driver.',
  is_excluded_driver                BOOLEAN COMMENT 'True if explicitly excluded from coverage.',
  effective_date                    DATE    COMMENT 'Driver added to policy effective from.',
  expiration_date                   DATE    COMMENT 'Driver removed/excluded effective to; NULL = current.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Drivers declared or rated on an auto policy (including excluded drivers). Distinct from the operator involved in a specific loss (see loss_driver).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['is_excluded_driver']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".loss_driver (
  loss_driver_id                    BIGINT  COMMENT 'PK. Surrogate for a driver involvement in a loss.',
  loss_event_id                     BIGINT  COMMENT 'FK -> loss_event.loss_event_id.',
  driver_id                         BIGINT  COMMENT 'FK -> driver.driver_id. Operator involved in the loss.',
  claim_id                          BIGINT  COMMENT 'Optional FK -> claim.claim_id when involvement is claim-scoped.',
  insurable_object_id               BIGINT  COMMENT 'Optional FK -> vehicle being operated at time of loss.',
  driver_role_code                  VARCHAR  COMMENT 'Code: INSURED_OPERATOR | ADVERSE_OPERATOR | PERMISSIVE_USER | UNKNOWN_OPERATOR.',
  was_cited_indicator               BOOLEAN COMMENT 'True if traffic citation issued to this driver.',
  impairment_suspected_indicator    BOOLEAN COMMENT 'Suspected impairment/alcohol/drugs if captured at FNOL.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Operators involved in a loss event (insured and adverse). Bridges driver identity to loss_event and optionally to claim and vehicle operated.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['driver_role_code']
);


-- =============================================================================
-- HIGH-VALUE EXTENSION: POLICE REPORT, FAULT, INJURY, DAMAGE
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".police_report (
  police_report_id                  BIGINT  COMMENT 'PK. Surrogate police report identifier.',
  loss_event_id                     BIGINT  COMMENT 'FK -> loss_event.loss_event_id.',
  claim_id                          BIGINT  COMMENT 'Optional FK -> claim.claim_id when report is claim-filed.',
  report_number                     VARCHAR  COMMENT 'Business key from agency (report/case number).',
  agency_name                       VARCHAR  COMMENT 'Reporting law-enforcement agency name.',
  agency_party_id                   BIGINT  COMMENT 'Optional FK -> party/organization for the agency.',
  report_datetime                   TIMESTAMP(6) COMMENT 'When the report was taken / filed.',
  report_date                       DATE    COMMENT 'Report calendar date for partitioning.',
  location_id                       BIGINT  COMMENT 'Optional FK -> geo_location.location_id of incident as recorded by police.',
  citation_issued_indicator         BOOLEAN COMMENT 'True if any citation issued (detail may be on loss_driver).',
  narrative_summary                 VARCHAR  COMMENT 'Short police narrative if stored; may contain PII.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Law-enforcement incident/police report associated with a loss (common FNOL artifact). Supports report number lookup and linkage to geo_location and claims.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(report_date)']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".fault_determination (
  fault_determination_id            BIGINT  COMMENT 'PK. Surrogate fault determination identifier.',
  claim_id                          BIGINT  COMMENT 'FK -> claim.claim_id.',
  loss_event_id                     BIGINT  COMMENT 'FK -> loss_event.loss_event_id.',
  at_fault_driver_id                BIGINT  COMMENT 'Optional FK -> driver.driver_id determined at fault (or primary at-fault).',
  at_fault_party_id                 BIGINT  COMMENT 'Optional FK -> party.party_id when fault is organizational/other.',
  insured_fault_percent             DECIMAL(5,2) COMMENT 'Insured comparative negligence percent (0-100).',
  adverse_fault_percent             DECIMAL(5,2) COMMENT 'Adverse party fault percent (0-100).',
  fault_basis_code                  VARCHAR  COMMENT 'Code -> ref_code(FAULT_BASIS): POLICE | ADJUSTER | LEGAL | SHARED | UNKNOWN.',
  determination_status_code         VARCHAR  COMMENT 'PRELIMINARY | FINAL | DISPUTED.',
  determination_datetime            TIMESTAMP(6) COMMENT 'When determination was recorded.',
  notes                             VARCHAR  COMMENT 'Free-text rationale; may be used by agents with care.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Liability / comparative negligence determination for a claim/loss. Supports subrogation and BI/PD allocation decisions.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['determination_status_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_injury (
  claim_injury_id                   BIGINT  COMMENT 'PK. Surrogate injury record id.',
  claim_id                          BIGINT  COMMENT 'FK -> claim.claim_id.',
  injured_party_id                  BIGINT  COMMENT 'FK -> party.party_id (PERSON) who was injured.',
  injury_severity_code             VARCHAR  COMMENT 'Code -> ref_code(INJURY_SEVERITY): MINOR | MODERATE | SEVERE | FATAL | UNKNOWN.',
  body_region_code                  VARCHAR  COMMENT 'Code -> ref_code(BODY_REGION): HEAD | NECK | BACK | UPPER_EXT | LOWER_EXT | CHEST | OTHER | MULTIPLE.',
  injury_description                VARCHAR  COMMENT 'Clinical/FNOL injury description; may contain sensitive health info.',
  medical_provider_party_id         BIGINT  COMMENT 'Optional FK -> party/organization treating provider.',
  treatment_start_date              DATE    COMMENT 'First treatment date if known.',
  treatment_end_date                DATE    COMMENT 'Treatment end / MMI date if known.',
  ambulance_used_indicator          BOOLEAN COMMENT 'Ambulance/EMS used.',
  hospitalization_indicator         BOOLEAN COMMENT 'Hospital admission occurred.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Bodily injury details for a claim beyond BI reserve amounts. Captures injured person, severity, body region, and care indicators for BI claims handling and litigation risk.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['injury_severity_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".damage_assessment (
  damage_assessment_id              BIGINT  COMMENT 'PK. Surrogate assessment identifier.',
  claim_id                          BIGINT  COMMENT 'FK -> claim.claim_id.',
  insurable_object_id               BIGINT  COMMENT 'FK -> insurable_object/vehicle assessed.',
  assessor_party_id                 BIGINT  COMMENT 'FK -> party (appraiser, adjuster, or vendor) performing assessment.',
  assessment_type_code              VARCHAR  COMMENT 'Code -> ref_code(ASSESSMENT_TYPE): STAFF_APPRAISAL | INDEPENDENT_APPRAISAL | DESK_REVIEW | DRONE | PHOTO.',
  assessment_datetime               TIMESTAMP(6) COMMENT 'When assessment was performed.',
  assessment_date                   DATE    COMMENT 'Assessment calendar date.',
  estimated_repair_amount           DECIMAL(18,2) COMMENT 'Estimated repair cost from this assessment.',
  actual_cash_value_amount          DECIMAL(18,2) COMMENT 'Actual cash value (ACV) if evaluated.',
  total_loss_indicator              BOOLEAN COMMENT 'Assessor opinion that unit is total loss.',
  currency_code                     VARCHAR  COMMENT 'ISO 4217 currency.',
  assessment_notes                  VARCHAR  COMMENT 'Free-text assessment summary.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Formal property-damage appraisal/assessment distinct from repair_engagement (shop estimate/work). Supports independent appraisals, ACV, and total-loss opinions.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(assessment_date)', 'assessment_type_code']
);


-- =============================================================================
-- HIGH-VALUE EXTENSION: CLAIM FOLDER / DOCUMENTS
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_folder (
  claim_folder_id                   BIGINT  COMMENT 'PK. Surrogate claim folder id.',
  claim_id                          BIGINT  COMMENT 'FK -> claim.claim_id. Typically 1:1 with claim.',
  folder_status_code                VARCHAR  COMMENT 'OPEN | CLOSED | ARCHIVED.',
  created_at                        TIMESTAMP(6) COMMENT 'Folder creation timestamp.',
  closed_at                         TIMESTAMP(6) COMMENT 'Folder closed/archived timestamp.'

)
COMMENT 'OMG Claim Folder: logical container for claim documents and artifacts. One folder per claim in most implementations.'
WITH (
  format = 'PARQUET',
  format_version = 2
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_document (
  claim_document_id                 BIGINT  COMMENT 'PK. Surrogate document id.',
  claim_folder_id                   BIGINT  COMMENT 'FK -> claim_folder.claim_folder_id.',
  claim_id                          BIGINT  COMMENT 'FK -> claim.claim_id (denormalized for partition/prune).',
  document_type_code                VARCHAR  COMMENT 'Code -> ref_code(DOCUMENT_TYPE): FNOL | POLICE_REPORT | PHOTO | ESTIMATE | MEDICAL | RELEASE | CORRESPONDENCE | OTHER.',
  document_title                    VARCHAR  COMMENT 'Display title.',
  mime_type                         VARCHAR  COMMENT 'MIME type (application/pdf, image/jpeg, ...).',
  storage_uri                       VARCHAR  COMMENT 'Object-store URI / path to binary (not stored in Iceberg row payload).',
  source_system                     VARCHAR  COMMENT 'ECM/FNOL system that holds the binary.',
  received_datetime                 TIMESTAMP(6) COMMENT 'When document was received.',
  received_date                     DATE    COMMENT 'Received calendar date.',
  related_police_report_id          BIGINT  COMMENT 'Optional FK -> police_report when document is that report scan.',
  related_damage_assessment_id      BIGINT  COMMENT 'Optional FK -> damage_assessment supporting docs.',
  pii_indicator                     BOOLEAN COMMENT 'True if document likely contains PII/PHI.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'OMG Claim Document metadata for files in a claim folder. Binary content remains in object storage referenced by storage_uri; this table is the catalog for agents and analytics.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(received_date)', 'document_type_code']
);


-- =============================================================================
-- HIGH-VALUE EXTENSION: OFFERS, SUBROGATION, RECOVERIES, LITIGATION, FRAUD
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_offer (
  claim_offer_id                    BIGINT  COMMENT 'PK. Surrogate settlement offer id.',
  claim_id                          BIGINT  COMMENT 'FK -> claim.claim_id.',
  offer_datetime                    TIMESTAMP(6) COMMENT 'When offer was extended.',
  offer_date                        DATE    COMMENT 'Offer calendar date.',
  offer_amount                      DECIMAL(18,2) COMMENT 'Amount offered to settle.',
  currency_code                     VARCHAR  COMMENT 'ISO 4217 currency.',
  offer_status_code                 VARCHAR  COMMENT 'Code -> ref_code(OFFER_STATUS): EXTENDED | ACCEPTED | REJECTED | COUNTERED | WITHDRAWN | EXPIRED.',
  offer_type_code                   VARCHAR  COMMENT 'FULL_SETTLEMENT | PARTIAL | POLICY_LIMITS | WALKAWAY.',
  payee_party_id                    BIGINT  COMMENT 'FK -> party.party_id receiving the offer.',
  policy_coverage_id                BIGINT  COMMENT 'Optional FK -> policy_coverage under which offer is made.',
  accepted_datetime                 TIMESTAMP(6) COMMENT 'Acceptance timestamp if accepted.',
  notes                             VARCHAR  COMMENT 'Offer rationale / conditions summary.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'OMG Claim Offer: settlement proposals to claimant/third party, with accept/reject/counter status. Distinct from claim_payment (money movement after agreement).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(offer_date)', 'offer_status_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".subrogation_case (
  subrogation_case_id               BIGINT  COMMENT 'PK. Surrogate subrogation case id.',
  claim_id                          BIGINT  COMMENT 'FK -> claim.claim_id.',
  adverse_party_id                  BIGINT  COMMENT 'FK -> party.party_id adverse responsible party when known.',
  adverse_carrier_party_id          BIGINT  COMMENT 'FK -> party/organization adverse insurer when known.',
  other_insurance_id                BIGINT  COMMENT 'Optional FK -> other_insurance.other_insurance_id.',
  subrogation_status_code           VARCHAR  COMMENT 'Code -> ref_code(SUBROGATION_STATUS): OPEN | DEMANDED | NEGOTIATING | RECOVERED | CLOSED_UNRECOVERABLE | WAIVED.',
  demand_amount                     DECIMAL(18,2) COMMENT 'Amount demanded from adverse party/carrier.',
  recovered_amount                  DECIMAL(18,2) COMMENT 'Amount recovered to date (also detailed in claim_recovery).',
  currency_code                     VARCHAR  COMMENT 'ISO 4217 currency.',
  opened_date                       DATE    COMMENT 'Subrogation case opened.',
  closed_date                       DATE    COMMENT 'Subrogation case closed.',
  statute_limitations_date          DATE    COMMENT 'Optional SOL / filing deadline.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Subrogation recovery case for a claim (expands claim.subrogation_indicator). Tracks adverse party/carrier, demand, status, and recovered totals.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['subrogation_status_code', 'year(opened_date)']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_recovery (
  claim_recovery_id                 BIGINT  COMMENT 'PK. Surrogate recovery (inflow) transaction id.',
  claim_id                          BIGINT  COMMENT 'FK -> claim.claim_id.',
  subrogation_case_id               BIGINT  COMMENT 'Optional FK -> subrogation_case.subrogation_case_id.',
  recovery_type_code                VARCHAR  COMMENT 'Code -> ref_code(RECOVERY_TYPE): SUBROGATION | SALVAGE | DEDUCTIBLE_RECOVERY | CONTRIBUTION | OTHER.',
  recovery_datetime                 TIMESTAMP(6) COMMENT 'When recovery was received/booked.',
  recovery_date                     DATE    COMMENT 'Recovery calendar date.',
  recovery_amount                   DECIMAL(18,2) COMMENT 'Amount recovered (inflow). Not a claim_payment.',
  currency_code                     VARCHAR  COMMENT 'ISO 4217 currency.',
  payer_party_id                    BIGINT  COMMENT 'FK -> party.party_id who paid the recovery (carrier, salvager, insured).',
  salvage_vendor_party_id           BIGINT  COMMENT 'Optional FK -> party for salvage buyer/yard.',
  payment_status_code               VARCHAR  COMMENT 'PENDING | RECEIVED | VOID.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Inbound recoveries (subrogation receipts, salvage proceeds, deductible recovery). Distinct from claim_payment outflows. Completes the financial picture with reserves and payments.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(recovery_date)', 'recovery_type_code']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".litigation_case (
  litigation_case_id                BIGINT  COMMENT 'PK. Surrogate litigation case id.',
  claim_id                          BIGINT  COMMENT 'FK -> claim.claim_id.',
  litigation_status_code            VARCHAR  COMMENT 'Code -> ref_code(LITIGATION_STATUS): PRE_SUIT | FILED | IN_DISCOVERY | SETTLED | DISMISSED | JUDGMENT | CLOSED.',
  docket_number                     VARCHAR  COMMENT 'Court docket / case number.',
  venue_name                        VARCHAR  COMMENT 'Court / venue name.',
  venue_country_subdivision_code    VARCHAR  COMMENT 'State/province of venue.',
  plaintiff_party_id                BIGINT  COMMENT 'FK -> party.party_id plaintiff.',
  defendant_party_id                BIGINT  COMMENT 'FK -> party.party_id defendant (often insured or carrier).',
  plaintiff_counsel_party_id        BIGINT  COMMENT 'FK -> party/organization plaintiff counsel.',
  defense_counsel_party_id          BIGINT  COMMENT 'FK -> party/organization defense counsel.',
  filed_date                        DATE    COMMENT 'Suit filed date.',
  served_date                       DATE    COMMENT 'Service date if tracked.',
  closed_date                       DATE    COMMENT 'Litigation closed date.',
  demand_amount                     DECIMAL(18,2) COMMENT 'Litigation demand amount if known.',
  currency_code                     VARCHAR  COMMENT 'ISO 4217 currency.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Litigation / suit case expanding claim.litigation_indicator. Captures docket, venue, parties, counsel, and key dates for legal ops and BI severity analytics.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['litigation_status_code', 'year(filed_date)']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".litigation_task (
  litigation_task_id        BIGINT    COMMENT 'PK. Surrogate litigation task id.',
  litigation_case_id        BIGINT    COMMENT 'FK -> litigation_case.litigation_case_id (nullable if suit row missing).',
  claim_id                  BIGINT    COMMENT 'FK -> claim.claim_id.',
  task_type_code            VARCHAR    COMMENT 'COMPLETE_FILE | ESCALATE_DISCOVERY | DRAFT_HOLD.',
  task_status_code          VARCHAR    COMMENT 'OPEN | DONE | CANCELLED.',
  due_date                  DATE      COMMENT 'Optional due date.',
  run_id                    VARCHAR    COMMENT 'Agent run that created the task.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Work item opened by LitigationAgent from playbook next_step (file completeness or discovery aging).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['task_status_code', 'year(created_at)']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_police_intake (
  claim_id                  BIGINT    COMMENT 'FK -> claim.claim_id.',
  incident_report_number    VARCHAR    COMMENT 'Agency incident / exchange-slip number from the policyholder.',
  source_code               VARCHAR    COMMENT 'POLICYHOLDER_APP.',
  collected_at              TIMESTAMP(6) COMMENT 'When the policyholder submitted the number.',
  run_id                    VARCHAR    COMMENT 'Optional agent run that prompted collection.'

)
COMMENT 'Policyholder-supplied police incident report number before a police_report row exists.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(collected_at)']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_outbound_message (
  message_id                BIGINT    COMMENT 'PK. Surrogate outbound message id.',
  claim_id                  BIGINT    COMMENT 'FK -> claim.claim_id.',
  channel_code              VARCHAR    COMMENT 'SMS.',
  to_phone                  VARCHAR    COMMENT 'PII. Destination phone (E.164 when possible).',
  body_text                 VARCHAR    COMMENT 'Curated message body. No carrier send.',
  purpose_code              VARCHAR    COMMENT 'COLLECT_INCIDENT_REPORT_NUMBER.',
  run_id                    VARCHAR    COMMENT 'Agent run that created the message.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Demo evidence for outbound SMS (no carrier). Policyholder is asked to enter the incident report number in the app.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['purpose_code', 'year(created_at)']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".pd_task (
  pd_task_id                BIGINT    COMMENT 'PK. Surrogate PD work-item id.',
  claim_id                  BIGINT    COMMENT 'FK -> claim.claim_id.',
  loss_event_id             BIGINT    COMMENT 'Optional FK -> loss_event.loss_event_id.',
  task_type_code            VARCHAR    COMMENT 'COLLECT_INCIDENT_NUMBER | REQUEST_POLICE_REPORT | DETERMINE_FAULT | PD_REVIEW.',
  task_status_code          VARCHAR    COMMENT 'OPEN | DONE | CANCELLED.',
  due_date                  DATE      COMMENT 'Optional due date.',
  incident_report_number    VARCHAR    COMMENT 'Agency incident number for REQUEST_POLICE_REPORT (from claim_police_intake).',
  run_id                    VARCHAR    COMMENT 'Agent run that created the task.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Work item opened by PdClaimsAgent from playbook next_step (collect incident number, police report request, fault, or PD review).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['task_status_code', 'year(created_at)']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".fraud_assessment (
  fraud_assessment_id               BIGINT  COMMENT 'PK. Surrogate fraud/SIU assessment id.',
  claim_id                          BIGINT  COMMENT 'FK -> claim.claim_id.',
  assessment_datetime               TIMESTAMP(6) COMMENT 'When assessment result was recorded.',
  assessment_date                   DATE    COMMENT 'Assessment calendar date.',
  siu_referral_indicator            BOOLEAN COMMENT 'True if referred to Special Investigations Unit (SIU).',
  outcome_code                      VARCHAR  COMMENT 'Code -> ref_code(FRAUD_ASSESSMENT_OUTCOME): SUSPECTED | CONFIRMED | CLEARED | INCONCLUSIVE | PENDING.',
  risk_score                        DECIMAL(7,4) COMMENT 'Optional model/investigative risk score.',
  assessor_party_id                 BIGINT  COMMENT 'FK -> party.party_id investigator/adjuster/SIU.',
  rationale_summary                 VARCHAR  COMMENT 'Short rationale; avoid dumping raw investigative PII into LLM prompts.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'OMG-style Fraud Assessment / SIU outcome for a claim. Expands claim.fraudulent_claim_indicator into suspected vs confirmed vs cleared with investigative metadata.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['outcome_code', 'year(assessment_date)']
);


CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".other_insurance (
  other_insurance_id                BIGINT  COMMENT 'PK. Surrogate other-insurance record id.',
  claim_id                          BIGINT  COMMENT 'FK -> claim.claim_id.',
  loss_event_id                     BIGINT  COMMENT 'Optional FK -> loss_event.loss_event_id.',
  other_insurance_type_code         VARCHAR  COMMENT 'Code -> ref_code(OTHER_INSURANCE_TYPE): ADVERSE_AUTO | INSURED_OTHER_AUTO | HEALTH | WORKERS_COMP | UMBRELLA | UNKNOWN.',
  carrier_party_id                  BIGINT  COMMENT 'FK -> party/organization of the other carrier.',
  carrier_name_raw                  VARCHAR  COMMENT 'Raw carrier name when party not yet mastered.',
  policy_number                     VARCHAR  COMMENT 'Other carrier policy number if known.',
  claim_number                      VARCHAR  COMMENT 'Other carrier claim number if known.',
  coverage_type_code                VARCHAR  COMMENT 'Optional coverage type on the other policy.',
  contact_phone                     VARCHAR  COMMENT 'PII/business contact phone for other carrier adjuster unit.',
  is_primary_on_loss                BOOLEAN COMMENT 'Whether other insurance is deemed primary.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Other / adverse insurance discovered on a loss or claim. Supports coordination of benefits, subrogation targeting, and adverse carrier linkage.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['other_insurance_type_code']
);


-- =============================================================================
-- HIGH-VALUE EXTENSION: LIFECYCLE EVENTS (complements D1 wide-row)
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".claim_lifecycle_event (
  claim_lifecycle_event_id          BIGINT  COMMENT 'PK. Surrogate lifecycle event id.',
  claim_id                          BIGINT  COMMENT 'FK -> claim.claim_id.',
  event_type_code                   VARCHAR  COMMENT 'Code -> ref_code(LIFECYCLE_EVENT_TYPE): INTAKE | TRIAGE | INSPECTION | APPRAISAL | OFFER | ACCEPTANCE | PAYMENT | REOPEN | CLOSE | SIU_REFERRAL | SUIT_FILED | OTHER.',
  event_datetime                    TIMESTAMP(6) COMMENT 'When the event occurred.',
  event_date                        DATE    COMMENT 'Event calendar date.',
  actor_party_id                    BIGINT  COMMENT 'FK -> party.party_id who performed/recorded the event (adjuster, system user, vendor).',
  related_claim_offer_id            BIGINT  COMMENT 'Optional FK -> claim_offer.claim_offer_id.',
  related_claim_payment_id          BIGINT  COMMENT 'Optional FK -> claim_payment.claim_payment_id.',
  related_damage_assessment_id      BIGINT  COMMENT 'Optional FK -> damage_assessment.damage_assessment_id.',
  event_notes                       VARCHAR  COMMENT 'Short event note.',
  created_at                        TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Event-stream complement to wide-row claim_lifecycle (D1 amended). Each phase/action is a row for sequencing, SLA analytics, and OWL process modeling. Wide-row remains useful for cycle-time marts.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(event_date)', 'event_type_code']
);


-- =============================================================================
-- FNOL (notice grain — not a claim)
-- =============================================================================

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".fnol (
  fnol_id                   BIGINT    COMMENT 'PK. Surrogate first-notice id (not a claim_id).',
  fnol_number               VARCHAR    COMMENT 'Business key, e.g. FNOL-2026-00088.',
  report_timestamp          TIMESTAMP(6) COMMENT 'When the notice was taken.',
  reported_by_relationship  VARCHAR    COMMENT 'POLICYHOLDER | AGENT | OTHER.',
  intake_channel            VARCHAR    COMMENT 'APP | PHONE | PORTAL.',
  intake_purpose_code       VARCHAR    COMMENT 'RECORD_ONLY_NOTIFICATION | CLAIM_INTAKE.',
  policy_id                 BIGINT    COMMENT 'FK -> insurance_policy.policy_id.',
  insurable_object_id       BIGINT    COMMENT 'FK -> insurable_object / vehicle.',
  loss_event_id             BIGINT    COMMENT 'FK -> loss_event.loss_event_id.',
  estimated_loss_amount     DECIMAL(18,2) COMMENT 'Reporter estimate at notice; not a reserve.',
  triage_status_code        VARCHAR    COMMENT 'OPEN | DENIED | INCIDENT_ONLY | ADJUSTER_REVIEW | CONVERTED.',
  claim_id                  BIGINT    COMMENT 'Nullable FK -> claim.claim_id after convert_fnol_to_claim.',
  run_id                    VARCHAR    COMMENT 'Optional agent run that last wrote triage.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'First notice of loss. One notice file; not a claim until convert_fnol_to_claim.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['triage_status_code', 'year(report_timestamp)']
);

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".fnol_injury (
  fnol_injury_id            BIGINT    COMMENT 'PK. Surrogate injury reported at FNOL.',
  fnol_id                   BIGINT    COMMENT 'FK -> fnol.fnol_id.',
  party_id                  BIGINT    COMMENT 'Optional injured party.',
  injury_severity_code      VARCHAR    COMMENT 'MINOR | MODERATE | SEVERE | UNKNOWN.',
  body_part_code            VARCHAR    COMMENT 'Optional body-part code.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Injury reported on a notice before a claim exists (not claim_injury).'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(created_at)']
);

CREATE TABLE IF NOT EXISTS "iceberg-base"."car_insurance_claims".fnol_third_party_vehicle (
  fnol_third_party_vehicle_id BIGINT COMMENT 'PK. Surrogate third-party vehicle at FNOL.',
  fnol_id                   BIGINT    COMMENT 'FK -> fnol.fnol_id.',
  vin                       VARCHAR    COMMENT 'Optional third-party VIN.',
  make_name                 VARCHAR    COMMENT 'Optional make.',
  model_name                VARCHAR    COMMENT 'Optional model.',
  license_plate_number      VARCHAR    COMMENT 'Optional plate.',
  created_at                TIMESTAMP(6) COMMENT 'Row creation timestamp.'

)
COMMENT 'Third-party vehicle on a notice before a claim exists.'
WITH (
  format = 'PARQUET',
  format_version = 2,
  partitioning = ARRAY['year(created_at)']
);


-- =============================================================================
-- END OF DDL
-- =============================================================================
-- Suggested follow-ons (not in this file):
--   1) Seed DML for ref_code_list / ref_code (including high-value code lists)
--   2) Iceberg tags/branches for medallion layers if used
--   3) SHACL shapes for triangle + temporal + fault percent rules
--   4) OWL MVT Turtle from llm.ontology_class / llm.object_properties
-- =============================================================================
