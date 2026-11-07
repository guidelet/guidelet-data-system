# Symbol lookup corrections

This change updates four unverified reference entries in both the JSON seed
and the rubric appendix: p02268 adds C; p02393 declares no variable names;
p02408 removes the prose word “số”; p02258 explains R as the code-array form of
R_t. It does not change scoring thresholds or levels. Regenerate rubric JSON
with `python -m app.scoring.rubric_source`; its source hash includes the lookup
appendix. Tests compare all parameters to the existing pre-presentation snapshot.

`flask rubric update-symbols` updates existing rows from the checked-in lookup,
without inserting or verifying rows. A missing row or any verified row aborts
the entire transaction, including earlier updates in the batch. Each row is
locked and refreshed before checking verified, sharing the verification lock.
Unchanged rows are left alone. After commit, each changed row is printed as
`SYMBOL_UPDATED` with its full before/after contents; the final
`SYMBOL_UPDATE_SUMMARY` reports checked/updated/unchanged counts. Capture the
output with tee to retain the audit. Repeating an unchanged update is a no-op.
The initial `seed-v13` command remains add-if-absent and never overwrites rows.

The read-only checker matches complete notation tokens. It excludes script/style
contents and the English article a/A followed by an ordinary prose word (for
example “separated by a single space”). Mathematical delimiters, punctuation,
conjunctions and explicit variable declarations keep actual notation matches,
including `$a$`, “integers a ,” and “Case i:”. Word fragments and R inside R_t
do not match. This is lexical evidence for human review, not verification.

## Only after separately approved deploy

In a tmux session, using the deployed environment, capture each step with tee:

```sh
set -o pipefail
flask rubric update-symbols 2>&1 | tee update-symbol-lookup.log
flask rubric check-symbols \
  --statements-dir /srv/guidelet/manifests/calib_20261013/statements \
  2>&1 | tee check-symbol-lookup.log
```

Check before and after that all 12 lookup rows remain unverified, with no added
or removed rows. Stop on any error; review before/after audit and statement
excerpts. The statement directory is the approved manifest copy, not original
raw. Checker logs include source_directory and SHA256 of every file read.
Never run `verify-symbols` as part of this update. Production updates and logs
are pending approved deploy and must not be claimed from local tests.
