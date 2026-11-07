# Checklist compact v1.3

New v1.3 drafts use checklist `schema_version: 2`. The trusted existing record chooses the format: v1.1/v1.2, original v1.3 checklist payloads, and existing NULL payloads retain their previous view and save path. Posting a schema marker cannot switch an existing record to compact mode. No migration or rubric source/threshold changes are needed.

Each criterion is a tab. Tab/Shift+Tab switch criteria, including from inputs. Questions precede the suggestion and level choices, evidence, and the single override reason. The full rubric stays in a collapsible Barem reference. A per-login marker in localStorage opens it on the first item; blocked storage falls back to the server session. Advisory tools and other information start collapsed.

B1 conditional fields use the same predicate in the service and browser. Zero repeats omit repeat details; N/A or any reported error omits units/reuse. B2 requires explicit name-list confirmation. B3 has six confirmed groups, direct M1–M11 flags and a line requirement for every checked item. Editing a group clears its confirmation. Suggestions require valid answers, including all group confirmations; Save always validates again on the server.

B1/B2 Strategies and their parameters remain unchanged. Compact B3 uses the existing item groups: systemic → 1, local → 2, another marked item → 3, no marked items → 4. The old B3 Strategy remains available to original records.

The browser selects suggestions until the rater changes the level. `criteria.*.selection_mode` records suggested/manual; the server recomputes suggested choices. A different selection requires `override_reason`. Compact records leave the legacy CriterionScore rationale empty; old records still read/write/export it.

Evidence is the union of active repeat, expression and marked-item lines. `criteria.*.evidence_overrides` stores added/removed lines so manual edits and gutter clicks survive further answer changes. Low levels still require evidence. CSV columns and order remain unchanged. Question agreement skips inactive questions, omits the removed blank-line question and uses `B3.Q1.compact` to avoid comparing its shorter answer with original B3.Q1; shared M-item comparisons remain available. Kappa Strategies are unchanged.

Before merging, perform a read-only production check that no scoring records use rubricConfigId v1.3. Stop if any exist. Never merge automatically.
