# Compile precedents from Trino

`scripts/compile_precedents.py` is an offline job. After `ddl/trino_iceberg/01_agent_ops.sql` has been applied, run it with `--from-trino` only. It reads `"iceberg-base"."agent_ops".entry_checkpoint_response`, groups repeated decisions, and can insert `CANDIDATE` rows into `"iceberg-base"."agent_ops".checkpoint_precedent`.

It does not change playbook CEL, and runtime agents never write `checkpoint_precedent`. A lead still approves, rejects, or graduates rows with SQL.

Do not pass `--input-file`. That flag writes bundled markdown from a JSONL export and is not the operating path.

## Before you run

The cluster must already have:

- `reason_code` on `entry_checkpoint_response`
- the `checkpoint_precedent` table

Both live in `"iceberg-base"."agent_ops"`. Fresh installs get them from `ddl/trino_iceberg/01_agent_ops.sql`.

The pack must declare `checkpoint_reason_codes` in `packs/<pack_id>/playbook/playbook.yaml`. The script uses those labels for structured codes and filters every operational read and write by `pack_id`. Claims uses `pack_id = 'claims'`.

Set a live Trino session. Leave stub mode off.

```bash
unset TRINO_STUB_MODE
export TRINO_HOST="<trino-host>"
export TRINO_JWT="<knox-jwt>"          # or KNOX_JWT
export TRINO_CATALOG="iceberg-base"    # default
export TRINO_PORT="443"                # default
export TRINO_HTTP_SCHEME="https"       # default
```

`TRINO_USER` is optional. When it is unset, the session user is the principal in the JWT.

## 1. Preview

From the repo root:

```bash
python3 scripts/compile_precedents.py --from-trino --pack-id claims --dry-run
```

This prints JSON and writes nothing. `--write-candidates --dry-run` is the same preview.

Each object is one candidate that cleared `--min-citations` (default `3` distinct `entry_id`s):

| Field | Meaning |
|---|---|
| `precedent_id` | Stable 16-character id. Same inputs always produce the same id. |
| `checkpoint_key` | Parent decision key, such as `subro_waiver_approved`. |
| `decision_value` | `PURSUE` or `WAIVE`. |
| `reason_code` | A declared code, or `OTHER` for scrubbed prose. |
| `source_type` | `STRUCTURED_CODE` or `CURATED_PROSE`. |
| `summary_text` | Playbook label for a structured code, or scrubbed notes for prose. |
| `citation_count` | Distinct `entry_id`s in the cluster. |
| `source_checkpoint_ids` | JSON list of the checkpoint ids behind the count. |
| `date_start`, `date_end` | Earliest and latest citation timestamps. |

Structured codes other than `OTHER` cluster on `(decision, reason_code)`. `OTHER` and blank codes cluster on scrubbed `response_notes`. Names, emails, phones, SSNs, VINs, policy numbers, and claim numbers are replaced before clustering.

A child key such as `subro_override_reason` is paired with the latest parent decision on the same entry. The child counts only when its `created_at` is at or after that parent. An older child from a flipped decision is ignored.

A pack with no declared reason codes prints `[]`.

## 2. Write candidates

```bash
python3 scripts/compile_precedents.py --from-trino --pack-id claims --write-candidates
```

The script prints the same JSON, then writes one statement per candidate. There is no semicolon and no `REFRESH`.

| Existing row | What this run does |
|---|---|
| none | `INSERT` with `status = 'CANDIDATE'`, `reviewed_by` and `reviewed_at` null |
| `CANDIDATE` | refreshes citation count, source ids, dates, summary, and `updated_at` |
| `APPROVED` | refreshes citation count, source ids, `date_end`, and `updated_at` only |
| `REJECTED` or `GRADUATED` | skips the row |

An approved summary, reviewer, and status stay as the lead left them. Re-running the job is safe.

Check the table:

```sql
SELECT precedent_id, checkpoint_key, decision_value, reason_code,
       source_type, citation_count, status, summary_text, updated_at
FROM "iceberg-base"."agent_ops".checkpoint_precedent
WHERE pack_id = 'claims'
ORDER BY checkpoint_key, decision_value, reason_code;
```

## 3. Review in SQL

Publishing is a separate lead statement. The compiler does not set `APPROVED`.

Approve a structured bullet and keep the playbook label, or replace `summary_text` with the wording chat should show:

```sql
UPDATE "iceberg-base"."agent_ops".checkpoint_precedent
SET status = 'APPROVED',
    summary_text = 'Repeat adverse carrier (batch recovery potential)',
    reviewed_by = 'lead',
    reviewed_at = CURRENT_TIMESTAMP,
    updated_at = CURRENT_TIMESTAMP
WHERE pack_id = 'claims'
  AND checkpoint_key = 'subro_waiver_approved'
  AND reason_code = 'REPEAT_ADVERSE_CARRIER';
```

`CURATED_PROSE` stays hidden until this same `APPROVED` update. Structured codes can still surface from live counts before approval. Prose cannot.

Hide a bullet:

```sql
UPDATE "iceberg-base"."agent_ops".checkpoint_precedent
SET status = 'REJECTED',
    reviewed_by = 'lead',
    reviewed_at = CURRENT_TIMESTAMP,
    updated_at = CURRENT_TIMESTAMP
WHERE pack_id = 'claims'
  AND precedent_id = '<precedent_id>';
```

`REJECTED` suppresses that `(decision, reason_code)` pair. The reader does not fall back to the bundled markdown for that checkpoint once any `APPROVED`, `REJECTED`, or `GRADUATED` row exists.

Retire a bullet only after a playbook CEL change for that pattern has landed:

```sql
UPDATE "iceberg-base"."agent_ops".checkpoint_precedent
SET status = 'GRADUATED',
    reviewed_by = 'lead',
    reviewed_at = CURRENT_TIMESTAMP,
    updated_at = CURRENT_TIMESTAMP
WHERE pack_id = 'claims'
  AND precedent_id = '<precedent_id>';
```

`GRADUATED` removes the advisory bullet. It does not edit `playbook.yaml`.

Underwriting uses the same statements against `"iceberg-base"."agent_ops".checkpoint_precedent` with `pack_id = 'underwriting'` after `python3 scripts/compile_precedents.py --from-trino --pack-id underwriting --write-candidates`.

## 4. What chat shows

With `TRINO_STUB_MODE` unset, `intake_and_route` and `get_checkpoint_precedent` read Trino. The cache is 60 seconds (`PRECEDENT_CACHE_TTL_SECONDS`). A checkpoint write clears that pack's cache immediately. An approval written directly in SQL shows up on the next read after the cache expires. No bundle rebuild is required.

For `subro_waiver_approved` on claims:

- Three distinct entries with `REPEAT_ADVERSE_CARRIER` show `Repeat adverse carrier (batch recovery potential)` while `PRECEDENT_AUTO_PUBLISH_CODES` is `1` (the default).
- An `APPROVED` row replaces that label with its `summary_text` and keeps the higher of the curated count and the live count.
- `OTHER` prose appears only when its row is `APPROVED` and the citation count is at least 3.
- `PRECEDENT_AUTO_PUBLISH_CODES=0` hides unapproved live counts and shows `APPROVED` rows only.

The bundled `packs/claims/precedents/subro_waiver_approved.md` file remains the stub-mode text and the fallback when Trino has no curated decision row and no qualifying live code. Post-migration operation does not regenerate that file.
