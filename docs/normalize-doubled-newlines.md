# Doubled-LF review gate

This change provides a pure inspection function and a one-pass preview. It does
not change stored submissions, scoring records, ingestion or selection, and it
contains no data migration. Production dry-run inventories stay in the ignored
`_review/normalize-doubled-newlines/` directory and must not be posted to GitHub.

Split on LF only and remove the empty sentinel after a final LF. An input is
repairable when it has at least ten even-numbered lines, every even-numbered line
is blank after `strip()`, and the input contains no CR. The preview retains odd
lines, joins them with LF and preserves whether the input ended in LF. It keeps
all characters on retained lines. Genuine blank lines on odd positions survive.

The review inventory also flags inputs with at least 80% blank even lines that
fail the repair rule. The reason distinguishes 80–99%, insufficient length and
CR; a short 100% case must not silently disappear from the diagnostic inventory.
Inputs outside those groups are unaffected. These are review classifications,
not automatic decisions to remove a submission from a set.

## Idempotence needs an explicit contract

The exact detection rule plus one-pass transformation cannot guarantee
idempotence for a function accepting only a string. For example, forty LF-only
blank lines satisfy the rule; their preview has twenty blank lines and still
satisfies it. A second independent pass would halve it again. The preview is
therefore explicitly named and documented as a single pass, not a general
idempotent normalizer. Tests cover repeated previews on ordinary doubled source,
but do not imply that the counterexample is safe.

Before implementing persistence, the reviewer must choose either to enforce
one application per submission using the normalization journal, or to withhold
automatic repair when the result still matches the rule. The latter changes
repair eligibility and requires approval.

## Next approval gate

Stop after presenting the read-only inventory and opening the PR. Only after
approval of that list may a subsequent change implement the migration, original
record snapshots, normalization journal and evidence conversion. Even-numbered
evidence must be listed for review, never silently rounded. Replacement proposals
must follow each set's original selection criteria and require separate approval
before membership changes. Raw Parquet must remain unchanged.

Future ingest normalization and exclusion from scoring-set selection are also
deferred to that approved implementation. Before merge, check production read
only and stop unless the v1.4 scoring-record count is zero. Production migration
additionally requires approval of the concrete dry-run inventory.
