# Command-line reference

Every command is read-only toward legal conclusions: none of them decides whether an obligation applies or whether a project complies.

## Install and overview

Install with `uv tool install git+https://github.com/yo1am1/eu-compliance-guard`, or from a
checkout with `uv tool install <path>` or `pip install <path>`. The package is not on PyPI. This
provides the `eu-compliance-guard` command (also `python -m eu_compliance_guard`). The
[README](../README.md#quick-start-command-line) has a first session to follow.

| Command | Purpose |
| --- | --- |
| `init --project-id <id> [--path <file>] [--assessment-date <date>] [--jurisdiction <j>]… [--synthetic]` | Write a valid starter declarations file; never overwrites |
| `check [--input <file>] [--previous <run dir>] [--json]` | Validate declarations: each problem with its JSON location, the observed digest of every selected file, whether each source target can be fetched, whether an offline run fits the output limits, and (with `--previous`) every record that needs a higher revision |
| `revalidate --input <file> --output <new run dir> [--offline \| --fetch-official] [--previous <run dir>]` | Assemble and publish a private run |
| `ground [--input <file>] [--top N] [--json] [--apply <fact>=<path>:<line>]…` | Rank code evidence for each assumed or unknown fact, and each fact whose pinned evidence changed, with a local index. `--apply` marks a confirmed technical fact `observed`, pinned to that file's digest |
| `state-dir [--input <file>]` | Print and create (0700) the private run storage for the declared `project_id` |
| `next [--run <run dir>] [--input <file>] [--top N] [--json]` | Rank the open steps of the newest (or given) run by how many open requirements each unblocks |
| `score [--run <run dir>] [--input <file>] [--against <run dir>] [--top N] [--json]` | Show the review progress of the newest (or given) run: separate meters, points out of 10, never a compliance score. Exit 0 whatever the points |
| `pr-check [--diff <file>\|-] [--input <file>] [--markdown\|--json] [--strict]` | Screen a diff's added lines for legal touchpoints, undeclared concepts and pinned evidence in changed files; `--strict` exits 1 when something needs attention |
| `view --run <run dir> [--dashboard] [--open]` | Verify a run and write `<parent>/views/<run>.html`, `<run>.dashboard.html` and `<run>.scorecard.json` (all 0600); print and optionally open the report, or with `--dashboard` the dashboard |
| `lock [--input <file>] [--run <run dir>] [--output <file>]` | Record each act's version and article digests from a run in `eu-law.lock` |
| `impact [--input <file>] [--run <run dir>] [--lock <file>] [--json] [--strict]` | List the articles changed since the lock and the obligations, decisions and requirements citing them |
| `sign --decision <id> --key <ssh key> --principal <name> [--input <file>] [--lock <file>]` | Sign a reviewed applicability decision against the locked law and its evidence |
| `verify --allowed-signers <file> [--input <file>] [--lock <file>] [--json]` | Check each signed decision: valid and current, changed since signing, or invalid |
| `cite-check <file\|-> [--input <file>] [--run <run dir>] [--json]` | Check cited articles and verbatim quotations against the retained official text |
| `pack build\|sign\|verify\|import\|starters …` | Draft, SSH-sign, verify and import reusable obligation packs (candidate obligations only); list the draft starter packs |
| `import-evidence --kind wec\|sarif <file> [--input <file>] [--json]` | Keep an EDPS Website Evidence Collector or SARIF result as untrusted evidence, summarised by concept |
| `accept <requirement>=<target>:<article> [--input <file>] [--json]` | Map a requirement to a candidate obligation citing an article; no decision |
| `graph [--input <file>] [--json] [--view [--open]]` | Map the project's Python and Rust files, functions, imports, calls and data flows (static) |
| `export ropa\|dpia [--input <file>] [--format md\|json\|csv] [--output <file>]` | Draft a record of processing activities (Art. 30(1)) or DPIA screening inputs (Art. 35, WP248 criteria) from the declarations |
| `timeline [--input <file>] [--run <run dir>] [--json]` | List application, entry-into-force and transposition dates quoted from the retained text, reached or upcoming against the assessment date |
| `seal [--run <run dir>] [--input <file>] [--key <ssh key> --principal <name>]` · `seal --check [--allowed-signers <file>] [--json]` | Append a run to the tamper-evident log `runs.log`; check the chain, the entries in the last Git commit, each entry's project, the sealed runs and signatures (exit 1 on a break) |
| `semantic status\|setup [--json]` | Optional semantic ranking of article suggestions: show whether it is on and ready, or download the pinned model once |
| `mcp [--input <file>]` | Serve `cite_check`, `article_search`, `ground`, `pr_check`, `timeline` and `next_steps` as read-only MCP tools over stdio |

```sh
eu-compliance-guard init --project-id shop --jurisdiction EU --jurisdiction DE
eu-compliance-guard check
runs=$(eu-compliance-guard state-dir)   # private, symlink-free run storage
eu-compliance-guard revalidate --input .eu-compliance-guard/declarations.json \
  --output "$runs/run-001" --offline
eu-compliance-guard revalidate --input .eu-compliance-guard/declarations.json \
  --previous "$runs/run-001" --output "$runs/run-002" --offline
eu-compliance-guard view --run "$runs/run-002" --open
```

Exit codes: 0 means the artifacts were published, even when the report is partial
(`check`: the declarations are valid). 1 means a check found something: `verify`,
`pack verify`, `seal --check`, `cite-check`, and the commands with `--strict`. 2 means invalid input or an unusable path;
diagnostics are fixed codes such as `invalid-input` or `output-exists`, never input
values. A line below the code says what to do next. Output that cannot be written (a closed pipe or a full disk) is
`io-failed: output failed` with exit 2, even when the command's work, such as a published
run or rewritten declarations, is already done. Characters the console cannot encode are
printed as backslash escapes. 130 means the run was interrupted.

## Declarations

`.eu-compliance-guard/declarations.json` is a versioned `RevalidationInput` record.
Its schema is `$defs.RevalidationInput` in
[`eu_compliance_guard/contract.schema.json`](../eu_compliance_guard/contract.schema.json).
A complete fictional example is [`fixtures/revalidation-synthetic.json`](../fixtures/revalidation-synthetic.json).
It holds the scope and facts, requirements, source targets, selected sources,
candidate obligations, applicability decisions, evidence references and reviews.

File paths resolve relative to the declarations file, or to the project folder (its
parent) when `"files_root": "project"`, which `init` sets for the default `.eu-compliance-guard/` folder (elsewhere it sets `"declarations_dir"`). Only explicitly selected
regular files are read; nothing is discovered, crawled or executed. Facts keep their
basis (`declared`, `observed`, `assumed`, `unknown`). A fact goes where its kind belongs:
`scope.technical` for what the software does ("sets analytics cookies"), which `ground` can
look for in the code; `scope.roles` and `scope.size_and_sector` for organisational facts only
the owner can confirm, which are never searched in code; and each activity's own lists for
its lawful basis, recipients, locations, stores and retention. Changing a versioned record
requires a higher `revision`; `check` names the exact location of every stale pin, and
with `--previous` every record that needs a higher revision, including those whose pins
must follow a raised revision.

## Run directories

The output parent must exist, belong to you and exclude group/other permissions, and
the run directory must be new. No component of an input, output or predecessor path may
be a symbolic link (`unsafe-path`, as for a missing output parent or an overlong name;
missing declarations, file or folder, are `io-failed` in every command); `state-dir` prints a resolved path, and on macOS
`$TMPDIR` lives under the `/var` symlink, so use `state-dir` or `pwd -P` paths. Runs use modes 0700/0600 and are never overwritten.
Each run holds:

- `input.json` (normalized declarations), `manifest.json`, `bundle.json` and `report.md`;
- the retained source bytes under `sources/`, and `comparison.json` when `--previous` was given;
- `complete.json`, which lists the exact digest of every artifact.

Evidence bodies are never copied or rendered. A directory without a valid completion
marker is incomplete; retry under a new path. A run path that names no directory, or a
run file that cannot be opened safely (permissions, a symbolic link), is `unsafe-path`
instead: correct the path or the permissions, because the run itself may be intact.

The report starts with what needs attention. Each reviewed deficiency or open
question sits beside its project requirement and location, declared legal
identifier and article, evidence reasoning and next review action. Missing
applicability or legal support stays a review gap, never an established violation.
An obligation reviewed as not applicable is not a violation either: its methods are
recorded as not assessed, which keeps the run partial, and a requirement mapped to it
stays unresolved.

## Official sources

The network is off by default. `--fetch-official` sends bounded GETs to the declared
source targets, and only to exact hosts registered per jurisdiction: for the EU
`eur-lex.europa.eu`, `curia.europa.eu`, `commission.europa.eu`,
`digital-strategy.ec.europa.eu`, `www.edpb.europa.eu` and `publications.europa.eu` (the
Publications Office's machine endpoint, Cellar); for the UK `www.legislation.gov.uk`. For
Cellar alone, its own same-host `http://` redirect is upgraded to https; every other
downgrade is refused. Requests carry the target's language as `Accept-Language`.
[docs/official-hosts.md](official-hosts.md) names each host's operator and purpose
and the last reachability check; `make verify-hosts` repeats that check with consent.
A base CELEX (`resource/celex/32002L0058`) returns the act as first published; for the
law in force use a consolidated CELEX such as `02002L0058-20091219`, and have a reviewer
confirm that it is the latest consolidation. `check` warns when an `eu_act` target uses a
base CELEX and lists each target's version ("consolidated 2009-12-19" or "as first
published"). Each article excerpt in the report names the version it comes from. With
`--fetch-official`, the same consent also asks the Publications Office's official SPARQL
endpoint, once per act target with a CELEX number, whether a newer consolidation exists.
The query is built only from the CELEX number. A newer version, or an answer that could
not be read, becomes a review gap on the run; the declarations are never changed.

- Requests use HTTPS on port 443 only, with no credentials and no proxy.
- DNS answers must all be public, and the connection is pinned to a validated
  address. TLS is verified.
- At most three validated redirects are followed. Limits are 8 MiB per response,
  20 s per target (45 s on legislation.gov.uk) and 300 s per run, which the act retrieval and
  the consolidation queries share.
- Fictional fixture targets are never contacted.

Each target gets a recorded attempt. Accepted bytes are retained as unreviewed
candidates, and login, challenge and error pages are rejected. Hosting alone
establishes neither binding status, completeness, applicability nor currency.

EUR-Lex answers scripted clients with a bot challenge, which is recorded as a safe
failure. Download the act yourself (PDF or HTML) and declare it as a selected
source; `/eucg-audit` walks through this, and `check` reports the digest to use.
Only text and HTML sources can support a mapping. A PDF can be declared and
reviewed, but it always remains a "needs manual identity review" gap, so also save
the HTML version of an act you want to rely on. Some official pages, such as EDPB's, change bytes on every request, so
exact-byte comparison reports them as changed. See the
[live smoke check](../memory-bank/bolts/002-legal-revalidation-cli/live-smoke-report.md).

### United Kingdom

UK law comes from legislation.gov.uk (The National Archives). Declare a target with
`"jurisdiction": "UK"`, `"intended_type": "national_act"` and a URL ending in `/data.htm`,
for example `https://www.legislation.gov.uk/uksi/2003/2426/data.htm` for PECR,
`/ukpga/2018/12/data.htm` for the Data Protection Act 2018 or `/eur/2016/679/data.htm` for
the UK GDPR. Without a date the site returns the latest revised text, which may list changes
not yet applied; `/YYYY-MM-DD/data.htm` returns the text on a date, and `/enacted` or `/made`
the text as first published (`check` warns about those). Provisions are read by their own
names: "Section 170" in an Act, "Regulation 6" in a statutory instrument, "Article 17" in
assimilated EU law; amendment notes are left out. legislation.gov.uk builds a large act on
demand, so its host may take up to 30 seconds before the first byte. The lock records UK
versions as `uksi/2003/2426` or `ukpga/2018/12@2026-01-01`. The newer-consolidation notice
is EU-only: for a dated UK text, check legislation.gov.uk for later changes yourself.

## Revalidation

`--previous` takes one explicitly selected run. Its completion marker, every listed
digest, declarations, manifest and required source bytes are verified first. A
corrupt, incomplete, cross-project or symlinked predecessor fails with exit 2. The
successor stores `comparison.json` and freshness overlays, and links the parent
without changing any predecessor file.

Relevant changes make historical reviews stale and withdraw affected support.
Withdrawn support stays withdrawn in later runs. It is restored only when the
obligation's applicability decision and every evidence review for it are new
revisions with a `reviewed_at` after the predecessor run and no later than the
current run. Withdrawn family screenings follow the same rule. Renewals are not counted
as new changes. A renewal recorded in the same run as another relevant change does not
count, because the review cannot be shown to follow that change: the run withdraws
support and says so, and the reviews must be renewed again after that run.
`check --previous` warns about withdrawn obligations and family screenings that the
declarations do not renew yet. A family screening that the declarations set back to
`unresolved` claims no support, so nothing is withdrawn from it; declaring an
applicability again is a changed record that needs a fresh `reviewed_at`. Any other new or changed review record, including one moved to a
renamed or re-added obligation, cannot carry support. An attestation dated after the
run that reads it is always a review gap.

Each run compares against the one predecessor you name. Naming an older run, or none,
compares against that state, so always use the newest completed run (`/eucg-audit`
offers it) unless you deliberately want another baseline. Offline and `--fetch-official` runs of the same tool version count as
the same configuration.
Missing evidence or an offline or failed refresh makes freshness unknown. Withdrawal
follows the reviews the predecessor declared, so a file it could not read does not
shield them from a later change; reading exactly the declared bytes again is no change. Matching
bytes establish only matching recorded inputs, never current law or renewed
approval. Incomplete dependency attribution and any known change to family
screenings withdraw support conservatively.

## Review progress

`score` (and the Review progress part of the HTML report, the dashboard and the panel) shows how far the
recorded review of one run has come. Each meter gives points out of 10 for one stage
of the review chain. There is no total, sum or average, and no meter is a compliance
score or verdict: they count recorded review steps of that run only. The decision is
recorded in [`docs/decisions/dashboard-review-progress.md`](decisions/dashboard-review-progress.md).

Points for `done` of `total` items: "not scored" when nothing is declared, 0 only when
none are closed, 10 only when all are, otherwise `10 × done ÷ total` rounded down and
kept between 1 and 9. Each meter names how many more items raise it.

| Meter | Counts | Raise it by |
| --- | --- | --- |
| Alignment | requirements the run records as supported | closing each requirement's named blockers (mapping, facts, evidence, origin, decisions, reviews) |
| Law text | obligations whose every pin points at a listed locator of a selected source with no open source gap (duties need a binding source) | retrieving or downloading the official text, reviewing it as a source and pinning listed locators |
| Facts | distinct declared facts that are declared or observed, without conflicts or changed evidence | `ground`, `ground --apply`, or the owner confirming organisational facts |
| Decisions | obligations with an accepted `applicable` or `not_applicable` decision | recording accountable applicability decisions |
| Mapping | requirements with at least one `obligation_refs` entry | mapping each requirement to a candidate obligation |
| Reviews | non-technical review methods of obligations that may apply, recorded as complete | recording accountable evidence reviews |

Alignment also shows a ceiling when this run cannot reach 10 for a structural
reason: technical methods (this workflow never runs them) or real sources an offline
run cannot confirm (`revalidate --fetch-official`). Unmapped or methodless
requirements are blockers, not ceilings. The eleven legal families appear as a
coverage line ("k of 11 families screened"), and record hygiene (requirements located
in project files, requirements with evidence referenced, origins unchanged) as
unscored counts. The status is one of `declarations incomplete`, `needs attention`
(a reviewer recorded insufficient evidence, a change needs re-review, declared
evidence or a requirement origin changed), `in review` or `recorded steps closed`;
none of them is a verdict. `--against` adds point changes only when that run is the
recorded parent and used the same tool version; the trend never changes the status.

![Review progress at the top of the report of the fictional FitBox project](images/report.webp)

`view` also writes `<parent>/views/<run>.scorecard.json` (0600) as data for other
tools. The plugin never needs it: its **Dashboard** button opens the static page above.
The file follows the `Scorecard` record in `eu_compliance_guard/contract.schema.json`.

## Accepting a suggestion

`accept REQ=TARGET:ARTICLE` (for example `accept req-delete=target-gdpr:Article 17`)
turns an article suggestion into a mapping in one step. The requirement gains a
candidate obligation that pins the article. An obligation that already pins the same
target and article is reused; otherwise one is created, as a duty when the target is
binding law and a recommendation otherwise, with no invented review methods. Revisions
rise and every pin follows. The file is validated and written atomically, never
through a link, and running it again changes nothing. No applicability decision is
recorded: the obligation stays unresolved until a named reviewer decides.
The article must exist in the target's text, read from `eu-law.lock` and the declared source
copies; otherwise `accept` fails with `unknown-article` and changes nothing. With no text to
check against yet, it says the article was not checked. `pack build` likewise refuses a pin
that the locked text does not have. `/eucg-next` offers this for mapping steps.

## Grounding assumptions in the code

`ground` builds a local index of the project's text files: no network, model or
embeddings, and no symlinks, dependency, build or hidden (dot) folders, minified files or
lockfiles. At most 2,000 files or 32 MB are read: code first, then documents and data, then
tests, and the output says when a limit was reached. It uses
Okapi BM25 over identifier-split tokens, and a lexicon of legal concepts expands each
query (tracking, special-category data, children, AI, subscriptions, retention and
more). For every assumed or unknown fact, and every fact whose pinned evidence changed
or is missing, it lists ranked `file:line` candidates, and it also lists touchpoints
that no fact covers. Organisational facts are flagged, because code can never show
them. `--apply` accepts a line only if it shares terms with the fact. It then records
the fact as `observed` with the file as evidence, which closes that fact's gap until
the file changes; `ground` then lists it again to be pinned anew. Pinning it anew, in
the same or another file, drops its code evidence for a changed or deleted file.
Repeated `--apply` values are all checked first: if one is refused, none is written.

## Project graph

`graph` maps the Python and Rust files under the files root: files, classes and functions,
the imports between files, and the calls between functions. It also lists the concepts
each function touches (personal data, tracking, AI and others), using the same rule as
the pull-request check. It only parses code: Python with `ast`, Rust with a small reader of
its own (2.4) that needs no Rust toolchain. Nothing is imported, compiled or run, links,
dependency and hidden folders are skipped as in `ground`, and a file that cannot be read or
parsed is counted as skipped.

For Rust, `fn` items are functions; `struct`, `enum`, `trait` and `union` items are classes;
methods are named `Type.method`. Calls resolve through the file's own items, `use` imports
(`crate::`, `super::`, `self::`) and `mod` declarations, then a unique name in the project;
a call written as a full path (`crate::net::send()`, `super::super::f()`) resolves without a `use`;
otherwise up to five candidates are kept as ambiguous. A method call (`.send()`) only reaches
methods, and common standard-library methods (`.clone()`, `.into()`, `.iter()` …) are never
linked. Macros are not expanded, so functions generated inside `macro_rules!` are missed.
Code that only a test build compiles is left out: `#[test]`, `#[tokio::test]`, a `cfg` that is
false without `test`, a file or block with `#![cfg(test)]`, the files of a `#[cfg(test)] mod name;`,
and `tests/` and `benches/`. Code behind `not(test)` or `any(test, feature = "x")` is kept. An imported
crate's name counts for the functions that use it, so `use reqwest::Client` makes
`Client::new().post(…)` a third-party call. Python and Rust names are never linked to each
other. See `docs/decisions/rust-graph.md` for the measurements.

Calls resolve the way Python looks names up: the same file first, then imported names
and modules (`import module` then `module.f()`, and dotted `pkg.module.f()`). A method called on `self`, `cls`, `super()` or a
class name resolves in that class, then in its project base classes. Calls into imported outside
modules and Python built-ins are never linked to project code. A method called on a value of unknown
type can only reach methods; one named like a string, list, dict or set method (`get`, `update`) is
kept only when the file uses a project class that has it, and is always `ambiguous`. A top-level
`src/` folder is treated as a source root; other source roots fall back to name matches. A name that only matches several definitions elsewhere is labelled
`ambiguous`, never guessed. The same files always give a byte-identical graph
(`--json`) with one digest. Static parsing misses dynamic calls, so paths through the
graph are possible paths, and an empty graph never shows compliance.

`ground` uses the graph to follow data. A flow is the shortest call path from a
function that handles personal, health or children's data to the first function that
reaches an AI model, tracking, a third party or marketing. Each hop carries its
`file:line`, and a flow through an ambiguous call is labelled `ambiguous`. A candidate
inside a flow shows that path. A flow with no pinned evidence on any of its functions
is listed under "data flows no fact covers", and pinning a line on it with `--apply`
accounts for it. The text output shows the first 25 such flows; `--json` lists up to 200.

`graph --view [--open]` writes `<state-dir>/views/graph.html`, and the panel's **Graph**
button opens it. Like the dashboard, it is one static file with no script and no
request, kept private (0600). It draws the functions on data flows or touching a concept,
and their neighbours, in a fixed layout: one column per file. Flows are highlighted and
ambiguous calls are dashed, and each box links to its details. Tables list each flow
with the facts pinned on it, and each fact with the requirements and obligations
(and their articles) that rely on it. How many functions were left out is always stated.

![Graph view of the fictional FitBox project](images/graph.webp)

## Pull-request check

`pr-check` reads a unified diff (a file or standard input) and the declarations: the
`--input` file, which must then exist (`io-failed` if it does not), or `.eu-compliance-guard/declarations.json` if
present. A declarations folder it cannot read is an `unsafe-path` error, never an
absent file. It lists the legal concepts in added lines with their candidate families, says
whether the declarations already mention each concept, and flags code evidence or
requirements that live in a changed file. It is deterministic and offline. Colour codes
from `git diff --color` are ignored; input that names no changed file (prose or a
`--stat` summary) or holds hunk lines a unified diff cannot (such as `--word-diff`
output) exits 2 with `invalid-input` instead of passing unread. A merge's combined diff
(`git show <merge>`) is screened too: a line added against any parent counts. With
declarations, it also maps the checked-out Python and Rust code (as `graph` does) and lists each
data flow whose functions gained an added line, with the facts pinned on that flow, or
says that no fact covers it. Each counts as an item to look at. Dependency, build, hidden and generated files, and file
types it does not read, are not screened; the output says how many changed files that was. In a monorepo,
run it from the repository top with `--input <project>/.eu-compliance-guard/declarations.json`;
diff paths are matched below that project's folder. To run it on
every pull request, copy [`examples/github/eu-compliance-guard-pr.yml`](../examples/github/eu-compliance-guard-pr.yml)
into `.github/workflows/`; it keeps one comment updated, and `--strict` can fail the
check. It is keyword screening: a diff with no touchpoints is not a clean bill.

```bash
git diff origin/main...HEAD | eu-compliance-guard pr-check --markdown
```

## Search evaluation

`make eval` scores article search and code grounding on a fixed synthetic set in
`fixtures/eval/`. The set is a fictional 28-article act written for this purpose (not
law), 40 developer-style requirements split into a tuning half and a held-out half, and
a small fictional code project with 10 facts. It reports top-1 and top-3 hits. A test
keeps the scores at or above `fixtures/eval/baseline.json`, and a search change ships
with its before/after numbers. The numbers measure ranking, not legal correctness.

## Law lockfile and change impact

`lock` records the law a run's reviews read. For each act whose text the run retained, it
stores the version (CELEX), the source digest and a digest per article, in
`.eu-compliance-guard/eu-law.lock`. The lockfile is deterministic and meant to be
committed with the declarations. After a newer run, for example one with
`--fetch-official` once the consolidated text has moved, `impact` compares that run with
the lock. It lists the changed, added and removed articles, then the obligations citing
them and their applicability decisions and mapped requirements: exactly those need
review again. An act whose text the newer run did not retain is reported as not compared,
never as removed, and so is a pin to an annex, a recital or a provision the text does not have. An
article whose digest differs although the source file is the same is reported as read differently by
this version of the tool, not as a law change. A lock from another project is refused. Nothing is reopened or
decided automatically. `--strict` exits 1 when a
declared obligation cites a changed article, so CI can flag it. It covers compared articles only:
pins listed as not compared do not change the exit code, so read that list.

## Exports

`export ropa` drafts a record of processing activities in the shape of GDPR Article 30(1):
the controller's establishment and roles, then one entry per declared activity with its
purpose, data subjects, personal data, lawful basis, recipients, locations and transfers,
storage and retention. Every fact keeps its basis (observed, declared, assumed, unknown),
and the record lists its gaps: empty fields, a missing establishment, assumed, unknown or
conflicting facts (controller roles included), undeclared locations and transfers, and what the
declarations do not hold: the controller's names and contact details and the security measures. `export dpia` drafts DPIA screening inputs: the
three cases of Article 35(3) (law) and the nine criteria of the WP29 guidelines endorsed by
the EDPB (WP248 rev.01, guidance), each with the words in the declarations that suggest it.
Signals are not answers, and "large scale" is never guessed. Both are drafts for a reviewer,
as Markdown (default), JSON or, for the record, CSV that compliance tools and spreadsheets
import; a CSV cell that would start a formula is kept as text. `--output` writes the file
atomically and never through a link.

## Application-date timeline

`timeline` reads the retained official text of the latest run and lists every clause that
names a calendar date and says that something applies, is applicable, comes into force, or
must be adopted by Member States (transposition). Each entry gives the date, the act and
article, the kind, and the clause word for word, and is marked reached or upcoming against
the declarations' assessment date (never today, so the output is deterministic). For example,
the AI Act's Article 113 yields 2 February 2025, 2 August 2025, 2 August 2026 and 2 August
2027; the Cyber Resilience Act's Article 71 yields 11 June 2026, 11 September 2026 and 11
December 2027 in the original text. Dates are only as current as the retained version:
Regulation (EU) 2026/1744 later moved the AI Act's high-risk dates (Annex III to 2 December
2027, Annex I to 2 August 2028), which a timeline of the original text cannot show; the
output says so, and `revalidate --fetch-official` flags a newer consolidated version. A date
that is only described ("the twentieth day following publication") is not computed, and the
date of a cited act ("Directive 2002/21/EC … of 7 March 2002") is not an application date.
A directive's dates bind Member States; when national law applies is a
reviewer's question. The timeline shows what the text says, never whether it applies.

## Signed decisions

`sign --decision ID --key ~/.ssh/id_ed25519 --principal you@example.org` signs one
applicability decision with your own SSH key (`ssh-keygen -Y sign`, the format Git uses).
A named reviewer must have recorded the decision first. The signed record holds the
decision, its obligation, the locked digest of each article it cites, the digests of the
evidence it relies on, and the project's commit. It is stored in
`.eu-compliance-guard/signatures/<decision>.json`. `verify --allowed-signers FILE` checks
each signature, then compares the signed record with the current files. It reports the
signature as valid and current, valid but out of date (naming what changed since: the
decision, the obligation, the law or the evidence), or invalid. A signature file must
hold the decision it is named after, and a reviewed decision with no signature is listed
as not signed (which does not fail the command). A decision signed before `lock` pins no
article text; `verify` says so instead of reporting the law unchanged. A signature shows who
recorded a decision against which text. It does not make the decision right.

## Sealed runs (tamper evidence)

A run's `complete.json` lists the digest of every artifact, which catches a damaged or
half-written run. It cannot catch tampering: whoever can write the run folder can change the
report and recompute the digests. `seal` closes that gap with a log kept in the project,
`.eu-compliance-guard/runs.log`. Each line holds a run's id, the digest of its `complete.json`,
and the digest of the line before it. `seal` appends the newest run (or `--run`); sealing the
same run twice changes nothing, and a run id already sealed with other contents is refused
(`seal-conflict`).

`seal --check` reads the log and reports, per entry: whether the chain holds, and whether the
run is intact, changed since it was sealed, or not on this machine (runs live outside the
repository, so a colleague's clone has the log but not the runs; that is not a failure). It
also names local runs that are not sealed. It exits 1 on a broken chain, a changed run, an entry of
another project or an invalid signature. In a Git repository it also compares the log with the last
commit and exits 1 when committed entries were cut or changed; `seal` refuses to add to such a log.
Entries that were never committed, and a shorter log that was itself committed, are not detected.
When a sealed run is missing here and an unsealed one exists, it says that it cannot tell whether
one replaced the other. A run id found in several run folders counts as changed if any copy differs
from what was sealed. With `--allowed-signers`, an entry without a signature is printed as
`NOT signed` (the exit code stays the same), and a signer's name is shown only once verified.

The log is only as strong as its anchor. Commit `runs.log` to Git: rewriting a sealed run then
also needs a visible rewrite of history. Or sign each entry with your SSH key
(`--key … --principal …`, checked with `--check --allowed-signers FILE`, the same files as
`sign` and `verify`). Without either, someone who can write both the runs and the log can
rewrite both.

## Citation guard and MCP tools

`cite-check FILE` (or `-` for standard input) checks text an agent wrote against the
retained official text of the latest run. Every "Article N" it cites must exist in a
retained act, also when it is written in brackets or Markdown ("(Article 5 GDPR)",
"**Article 5**"), without a space ("Art.5") or in a range or list ("Articles 5–7", both
ends; "Articles 13/14"). Every quotation of three words or more must appear, word for word, in the
article it is attributed to: the one cited before it in the same sentence, or the one in brackets
right after it (when both are there, in both), else the one cited after it in the same sentence
together with any cited earlier in the paragraph, else the last one cited earlier. The comparison ignores case, whitespace and the style of quotation marks. A
citation followed by an act's name or number ("Article 17 GDPR", "Article 5(3) of the
ePrivacy Directive", "Article 99 of Regulation (EU) 2016/679") is checked in that act only;
a well-known act the run did not retain, such as the DSA, is reported as not checked, and
so is a citation of an act the tool does not recognise ("Article 9 of the Product Liability
Directive" when that directive is not declared, or "Article 6 of the same Directive"). An act
named directly before the citation ("GDPR Article 17", "the AI Act (Article 5)") counts too,
unless it is there for contrast ("Unlike the GDPR, Article 105"). Text over 1,000,000 characters
is refused with `capacity-exceeded`; check it in parts. An attribution on its own line below a
block quotation is not read. Only the article is checked: a paragraph
or point ("Article 6(9)(z)"), a recital or an annex is not. UK
citations work the same way: "section 170 of the Data Protection Act 2018", "s. 170 DPA
2018", "regulation 6 of PECR", "Article 17 UK GDPR". A citation of "the GDPR" is never
checked in the UK GDPR, or the other way round. It
exits 1 when a citation or quotation does not match. It checks wording only, never legal
meaning.

`mcp` serves the same check, plus `article_search`, `ground`, `pr_check` (given a diff),
`timeline` and `next_steps`, as read-only tools over stdio for other agents. `ground` only proposes
lines; pinning one stays a person's step with `ground --apply`. For example
`claude mcp add eucg -- eu-compliance-guard mcp --input .eu-compliance-guard/declarations.json`.

## Optional semantic search

Article suggestions (in the report and the `article_search` tool) use word search: the words of
a requirement, plus a fixed legal vocabulary, against each article. That misses requirements
written in everyday words. An optional local embedding model can be merged in:

1. Install the extra: `uv tool install --force 'eu-compliance-guard[semantic] @
   git+https://github.com/yo1am1/eu-compliance-guard'` (on one line), or in a checkout run the CLI
   once with `uv run --extra semantic …` (for the plugin: the hook's CLI command with
   `--extra semantic` added; repeat after a plugin update).
2. Turn it on: `EUCG_SEMANTIC=on`, or `"semantic": true` in
   `~/.config/eu-compliance-guard/config.json`.
3. `semantic setup` downloads BAAI/bge-small-en-v1.5 (MIT, about 67 MB) from huggingface.co into
   `~/.cache/eu-compliance-guard/` and checks every file against a pinned SHA-256. A model with
   other bytes is never loaded. `semantic status` shows what is missing.

After that the model runs locally and offline. Suggestions merge the two rankings (reciprocal
rank fusion) and label each hit "word match", "semantic match" or both; the report says which
method ranked it. On 40 plain-language requirements against the real GDPR text, a right article
was in the top 3 for 28 with word search and for 34 with the hybrid (`make eval`). The model
only orders articles to read. It never maps a requirement, decides applicability or changes a
score, and if it fails, word search answers alone. Similarities are rounded before ranking so
small floating-point differences do not reorder results, but identical ranking on every CPU
and operating system is not proven; a default install without the extra stays byte-for-byte
deterministic. An act is embedded once and cached beside the model (about 12 s for the GDPR); the cache keeps
its newest 32 files.

## Obligation packs

A pack is one versioned JSON file of reviewed obligations: their conditions, exceptions
and exact article pins, the source targets those pins name, and the digest of each
article the reviewer read (taken from `eu-law.lock`). Pins name a target and an article,
never one project's source copy, controls or overlays, so a pack moves between projects.

- `pack build --id ID --title TITLE --output FILE [--obligation ID ...] [--status reviewed]`
  drafts a pack from this project's obligations.
- `pack sign FILE --key KEY --principal NAME` signs the file with the reviewer's SSH key
  and writes `FILE.sig` beside it.
- `pack verify FILE --allowed-signers SIGNERS` checks that signature.
- `pack import FILE --allowed-signers SIGNERS` (or `--unsigned`, on request) adds the
  pack's targets and obligations to the declarations. A record that already exists with
  different content is never overwritten. When the project's lock has different text for
  an article the pack was reviewed against, import names it.

Import never maps a requirement and never decides applicability: map with `accept`, then
a named reviewer records each decision.

### Starter packs

`pack starters` lists the draft packs shipped with the tool (2.3): GDPR core obligations for
an online service (13 obligations), ePrivacy cookies and electronic marketing (2), European
Accessibility Act services (2) and Cyber Resilience Act manufacturers (3). Each obligation
pins exact articles, states its conditions and exceptions from the text, and the pack
records each pinned article's digest, so `pack import` names any article whose text in your
project differs. They were written with AI assistance and reviewed by no one: they carry no
guarantee, are unsigned, and are imported with `pack import <path> --unsigned`. Directives
(ePrivacy, the EAA) bind Member States, and the national rules are not covered.
`scripts/build_starter_packs.py` rebuilds them from the official texts in
`fixtures/official/`.

## Importing other tools' results

`import-evidence --kind wec FILE` reads an EDPS Website Evidence Collector
`inspection.json`, and `--kind sarif FILE` reads a SARIF 2.1 log from any scanner. Both
are kept as untrusted evidence: a copy and a summary named by the file's digest, under
`.eu-compliance-guard/imports/`. The summary groups the findings by the concepts the
review uses: cookies, storage and beacons under tracking, third-party hosts under third
parties, missing HTTPS and forms sent without TLS under security. SARIF results are
classified by their rule, message and tags, and results that match no concept are kept as
unclassified. Tool text is shown as short, single lines with control characters removed,
and it is never followed. The declarations are never changed: a reviewer reads the
summary and declares the copy as evidence by hand. An empty import shows only that the
tool reported nothing.
