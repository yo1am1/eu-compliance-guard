---
name: eucg-status
description: >
  Latest EU Compliance Guard run at a glance: run id and time, processing state,
  requirement and obligation counts by state, gap count, source attempts and
  freshness, and how old the assessment date is. One-shot, changes nothing. Use
  for "eucg status", "when did we last revalidate", "compliance status",
  /eucg-status.
---

Show where the project's legal revalidation stands, in one short card.

## Read

Use the CLI command from the SessionStart context, written `<cli>` below.

- Run `<cli> next --json --top 1`. Its `run` is the directory of the run completed last.
  On `no-run`, say `No run yet. Use /eucg-audit.` and stop. On `unsafe-path`, say the run
  storage could not be read safely, and stop; a run may exist.
- From `bundle.json`, read: `run.id`, `run.ended_at`, `run.state`,
  `declarations.scope.assessment_date`, `requirement_assessments[].state`,
  `obligation_dispositions[].applicability`, `len(gaps)`, and
  `source_attempts[].state` with `retrieval.comparison`.
- Count sources: `retrieved`, `retrieval_failed` (failed) and `translation_unverified`
  (unverified) from `source_attempts`; `same_bytes` (same) and `different_bytes` (changed)
  from their `retrieval.comparison`; `offline only` is each declared source
  (`declarations.sources`) whose `target_id` has no attempt in this run.
- Declarations changed since the run when `sha256sum .eu-compliance-guard/declarations.json` (`shasum -a 256` on macOS)
  differs from the bundle's `input_digest` (`sha256:<hex>`). Do not compare against the
  run's `input.json`: it is a normalized copy, so its bytes always differ.

## Output

```
run           <id>, ended <ended_at>, processing state <state>
assessed on   <date>, <N> days ago
requirements  <s> supported, <c> conflicting, <u> unresolved
obligations   <a> applicable, <n> not applicable, <u> unresolved
sources       <r> retrieved (<same> same bytes, <changed> changed), <f> failed, <u> unverified, <o> offline only
open gaps     <N>
declarations  <unchanged since this run | changed since this run>
```

Then run `<cli> score --run <run dir>` and show its meter lines as printed: review
progress, points out of 10 per meter, never a total. Do not add, average or restate
them as a compliance score.

If the user wants the full picture, offer the browser view:
`<cli> view --run <run dir> --open` (or the panel's Report button).

Close with one line: the step `next` ranked first, if any, then
`Processing state is not a compliance verdict.`
