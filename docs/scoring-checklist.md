# Scoring checklist v1.3

The scoring page reads scope, definitions, complete questions, item groups and
all level conditions from the structured v1.3 rubric. It keeps historical
v1.1/v1.2 scoring and CSV behavior. Definitions open on the first v1.3 page in
each login session. Scope remains expanded; the level table uses 3, 2, 1, 4,
then B1 N/A. No level is selected automatically.

`scoring_checklist_v1.3.json` is the versioned companion rubric resource for
input controls, builtin-name hints and additional named thresholds extracted
from the existing rubric definitions (two-line repeats, two/three occurrences,
two units and one domain name). It does not replace or rewrite rubric prose.
Existing D1–D8 values are read from the original rubric parameters and take
precedence. Both resources are validated with Pydantic. Each saved checklist
records the rubric source hash, companion hash and effective parameters.

The web route delegates view construction to the checklist service. Source
queries stay in the scoring repository; hints never update scores or evidence.
Each criterion has its own LevelSuggester Strategy. Suggestions are recomputed
on the server, including during save. Client-supplied suggestions are ignored.
All questions require explicit answers, every selected important name needs a
label, and every marked B3 item needs lines. Level 4 requires all positive
conditions; level 1/2 evidence requirements remain enforced. Choosing another
level requires a separate override reason.
Entering or changing new checklist answers requires JavaScript. Without it,
question controls are disabled so edits cannot silently save stale hidden JSON.
An existing saved checklist remains readable; native edits of its levels and
override reasons still use the stored answers. Legacy scoring forms are unchanged.

## Advisory source tools

- Line counting reports every excluded line and reason, including prefix
  tournament templates and fast I/O. Raters confirm/correct the final count.
- Repeated-block candidates use normalized identifier/constant tokens and show
  both line groups; isolated input/output statements are not repeated blocks.
- Python declarations use ast. Python 2 or malformed syntax shows an explicit
  warning and allows manual names instead of inferring that no names exist.
  C/C++/Java use a tokenizer, not a full compiler or scope resolver.
- Unused-name hints compare declaration/use tokens, excluding recognized
  template lines and conventional entry/discard names. They can miss shadowing,
  reflection, macros and language-specific implicit uses; raters decide.
  Template names remain available for B2 selection with a template badge;
  D6 exclusions apply only to B1 line counts and B3 unused-code hints.
- Comment-code and repeated-question-mark hints remain advisory. Suspicious
  question-mark runs are highlighted, labelled as possible encoding errors and
  never lower a suggested level automatically. Indentation reuses the existing
  analyzer. Only verified database notation is displayed beside CodeNet tasks;
  Codeforces retains its source-exponent warning.

The tools are deliberately conservative; they do not prove semantic equivalence,
dead-code reachability, correct statement-variable roles or code correctness.

## Persistence and compatibility

Migration `d13600000006` only adds nullable JSONB `calibration_record.checklist`;
there is no backfill or default. Old rows retain NULL. Downgrade locks the table
before checking audit data, so an in-flight writer cannot race the check; it
refuses to discard non-NULL checklist data. Draft edits and corrections keep the
record's original rubricConfigId; legacy versions do not require a v1.3 checklist.

CSV preserves all 24 existing columns in order and appends source,
B1_suggested, B2_suggested, B3_suggested, override_reason, checklist, round.
Legacy checklist/suggestion fields are empty. CAL-0 rounds come from practiceRound;
CAL-C/D rounds come from the member column. Export does not invent missing
historical round data. Existing archived-set guards and per-round shuffle,
filters and navigation remain in force.

Calibration reports add descriptive CODENET/CODEFORCES strata, suppressing
kappa when fewer than 20 applicable pairs exist. Other sources remain labelled
in JSON rather than silently recoded. Per-question agreement compares structured
judgments (including name labels and individual B3 items), not free-text reasons
or evidence-line wording. Missing pairs are reported; legacy CSV without new
fields retains the previous report contract. Existing kappa Strategies and
bootstrap behavior are unchanged; exact question agreement is a separate metric.

## Validation and operation

Tests cover all 18 rubric anchors with synthetic code, four source languages,
a C++ tournament template, mandatory answers/overrides/evidence, CSV round trips,
legacy versions, source-stratum cutoffs and question agreement. PostgreSQL tests
upgrade actual schemas and preserve all old values while separately checking
the new NULL column. Local browser evidence is kept outside GitHub.

The development CAL-0-v2 review corpus is synthetic, with two fixed practice
rounds and explicit local fixture IDs. It is not an export of production members.
No production scoring record is created for browser acceptance.

Do not merge/deploy automatically. After separately approved deploy, confirm
the running image and Alembic head, then run a read-only count of quality_score
and criterion_score with rubricConfigId v1.3 and their calibration_record joins.
The required result is zero; stop and report if it differs. Store logs locally,
never in the PR. This post-deploy check is pending until deployment is approved.
