# Scoring conditions (v1.3, checklist schema 3)

New v1.3 drafts use conditions. The trusted stored record chooses the format: schema 1/2 and v1.1/v1.2 records keep their previous reader/editor. A posted schema marker cannot change an existing record's format. No migration or seed change.

`condition_catalog()` derives stable IDs from rubric criterion/level/index; B3 uses the existing M IDs and item groups. OR levels split into individual conditions, AND levels form one condition. Clean conditions exclude every other choice. The server rejects conflicts and recomputes the minimum chosen level, ignoring posted normal levels. B3 level 4 is the no-M-item choice already established in the compact workflow. Rubric Markdown, JSON, thresholds and LevelSuggester implementations are unchanged.

Each selected low-level condition needs its own evidence and any required auxiliary field. The union alone is insufficient. JSON stores `criteria.<criterion>.conditions`, `.evidence`, `.extras`, `.unmatched` and `.level`; evidence maps stable condition IDs to sorted physical line numbers. The existing evidence_line rows store the union. The unmatched choice excludes all conditions, requires an explicit manual level and article uncoveredNotes; low manual levels still require evidence, under the `unmatched` evidence key.

Code tools only display hints. They never tick conditions or fill evidence. One-letter name hints exclude detected counters, template names and the confirmed problem-symbol table. Literal hints exclude template lines and common literal examples read from the rubric definition; they do not infer the statement's limits or decide whether a number is magic. Raters must inspect context.

The UI follows the supplied two-pane prototype. Condition text retargets evidence without unticking; gutter clicks and Shift ranges affect only that target. Every tab shows level/missing-evidence status, and line labels retain all criterion/condition references across tabs. Definitions come from the rubric and are available on hover/focus. Questions/uncovered notes remain visible below the criteria.

CSV appends conditions_B1/B2/B3 after all existing columns. Older payloads keep old export values, including empty override-reason keys. Descriptive schema-3 agreement reports status counts (both/only A/only B/neither), exact evidence-set agreement and aggregate line Jaccard for jointly selected conditions. Missing schema-3 pairs are reported and excluded. These metrics do not change kappa Strategies or decision thresholds.

Existing scoring tests explicitly retain historical schema-1/2 format selection through a test-only fixture; their rubric, persistence, validation and export implementations and assertions remain active. Tests marked `conditions` exercise the real new default selector, current HTTP save/reopen/export, old rubric versions under that selector and all condition rules. The CSV-header expectation extends only the suffix; the old prefix assertion remains.

Before merging, repeat a read-only production check that v1.3 scoring-record counts are zero. If not, stop. Do not merge automatically. Keep production audits, exported review payloads, measurements and screenshots out of GitHub.
