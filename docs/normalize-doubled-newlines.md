# Doubled-LF migration and ingestion

`doubled-lf-v1` splits on LF only, removes the empty sentinel after a final LF,
requires at least ten even lines, every even line blank after `strip()`, and no
CR. It retains odd lines and preserves final-LF status. Genuine blank lines at
odd positions survive. Inputs with fewer than ten even lines are ordinary:
neither normalized nor flagged for exclusion.

Idempotence is decision A: `(submissionId, rule)` is a unique normalization
journal key. The string-only preview is a single pass; the journal prevents a
second pass even if the normalized output itself matches the rule.

## Schema rollout and reviewed data migration

Alembic revision `d13600000007` creates only audit tables and append-only triggers.
It does not modify submission code, scores, evidence, checklists or membership.
Deployment does not invoke the data migration command. Downgrade refuses to
discard existing journal/snapshot data.

Production identities and approval hashes stay in a private JSON manifest, never
in the repository or PR. It has `rule` and `submissions`; each entry contains
`id`, `sha256_before`, `sha256_after` and `records_sha256`. Generate the scoring
hash with `records_digest()` over `record_snapshot()` results ordered by score
ID. Code or scoring-state drift aborts the whole batch before conversion.

After PR approval and schema installation, preview with a new private report:

```sh
flask warehouse normalize-doubled-lf \
  --approved-manifest /private/approval.json --report /private/preview.json
```

This transaction is READ ONLY. Only after approval to run production migration:

```sh
flask warehouse normalize-doubled-lf \
  --approved-manifest /private/approval.json --report /private/applied.json --apply
```

Apply locks source, scoring, membership and audit tables against concurrent
writes, checks the v1.4 gate, validates every entry, then commits atomically. Keep
ingest paused until the reviewed existing-source migration finishes. A journaled
rerun verifies source hashes and never remaps a scoring record twice. Use a new
report path on each invocation. If report output fails after commit, a rerun can
regenerate it from the persisted journal; audit data remains intact.

Before merge, independently check production READ ONLY and stop if v1.4 scoring
records exist. Production migration waits for PR approval. Reports and rehearsal
artifacts with production data must stay out of GitHub.

## Preserve original scoring decisions

The journal keeps submission ID, rule, before/after SHA-256, original code and
byte count, pending-review addresses and timestamp. Each original quality score
has a snapshot containing its full row, criterion scores, evidence rows and
calibration rows/checklists. Flush snapshots before live evidence changes.
PostgreSQL triggers reject journal/snapshot UPDATE or DELETE.

Only odd line addresses enter the active record, mapped to `(old + 1) // 2`.
Even evidence stays at its original address in the snapshot and pending-review
report, with score ID, criterion, condition where available, line and storage
location. Remove it from active evidence/checklist evidence without rounding.
Keep levels, totals, rationales and rubric versions unchanged, including when a
condition has no active evidence left.

Confirmed template ranges and kept candidate/manual IDs use the same mapping.
An even boundary is kept for review in its original form, not rounded; omit that
region from the active mask. Unknown mask IDs, unsupported checklist schemas and
invalid addresses abort the batch.

The report includes post-operation classification counts for the four reviewed
sets. After production execution, verify repairable is zero for the approved
scope. Raw Parquet is never changed; membership is not automatically replaced.

## Ingest and selection

Both Open-R1 insertion and CodeNet upsert normalize new repairable code and add
the journal in the same transaction. Preflight only plans the transformation.
Reingest accepts original/normalized hashes from the journal; changed sources
fail rather than restoring raw code or applying the rule twice. Existing doubled
sources without a journal require the reviewed migration, preventing an ingest
rerun from bypassing scoring snapshots.

Inputs with 80–99% blank even lines and at least ten even lines remain unchanged
in Warehouse but are excluded by CodeNet and mixed-source sampling queries.
Under-ten inputs are not flagged. Existing set memberships stay unchanged; quota
shortfalls still require review.
