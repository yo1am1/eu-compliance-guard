# Implementation status

This page describes version 2.6.1 (2026-11-10): what exists, how it was verified, and what is
missing. The [changelog](../CHANGELOG.md) lists each release, the [roadmap](roadmap.md) what may
come next, and the [development history](development-history.md) the dated records behind this page.

## What exists

- **Declarations and runs.** Validated records for scope, facts, requirements, sources,
  obligations, decisions and evidence, with a JSON Schema generated from the models. `check` gives
  located errors. `revalidate` writes a private run that is never overwritten, and `--previous`
  compares it with an earlier one and withdraws support that relied on something that changed.
- **Law text.** Opt-in retrieval from six EU hosts and legislation.gov.uk, the version in force
  with a notice of newer consolidations, a law lockfile with change impact, and dates quoted from
  the text.
- **Code.** Grounding of facts in code lines, a static graph of Python and Rust, and a
  pull-request screen.
- **Guidance.** The next step, review-progress meters, article suggestions with their reasons, and
  an optional local model for ranking them (off by default).
- **Accountability.** SSH-signed decisions, sealed runs, a citation check, and six read-only MCP
  tools.
- **Records and reuse.** Draft Article 30 and DPIA exports, obligation packs with four unreviewed
  starter packs, and imports of EDPS Website Evidence Collector and SARIF results.
- **Claude Code plugin.** Slash commands, a band, a side panel, a static dashboard and a session
  hook.

## How it is verified

| Check | What it covers |
| --- | --- |
| `make check` | Unit tests on synthetic data and retained official texts, and drift between the models and the JSON Schema. Tests also enforce byte-identical output, the ban on new regular expressions, and the legal notice |
| `make e2e` | Every command, run as a user would on a fresh fictional project, offline, including the README's quick start |
| `make package` | The same end-to-end test on the built wheel |
| `make eval` | Article search and grounding against a fixed synthetic set, with a floor that tests enforce |
| `make semantic-check` | The optional model, with its real pinned files |
| `make plugin-check` | The plugin manifest, band and panel (needs Claude Code) |
| `make verify-hosts` | Reachability of each official host, by hand and with consent |

CI runs the first three and the semantic check, on Linux and, for the first two, on macOS as well.
It also screens each pull request with `pr-check`. Execution tests use fake transports and
processes: passing them does not show that real containment holds.

Not verified: signing with the Owner's own key, a connected MCP client such as Claude Code, and
the band and panel in a live interactive session.

## Known gaps

- `seal --check` sees a log cut short only against the last Git commit, and cannot tell that a run
  was replaced under a new id.
- `cite-check` does not read an attribution on its own line below a block quotation.
- Some data flows are guesses from method names. They are labelled ambiguous.
- A run compares only against the predecessor it names.

## Not built

An operational compliance audit, an API or hosted service, a reviewed legal corpus or reviewed
packs, scanners of our own, browser checks and managed remediation. Outputs are workflow evidence
for a named reviewer, never a verdict.
