<div align="center">

# EU Compliance Guard

[![CI](https://github.com/yo1am1/eu-compliance-guard/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/yo1am1/eu-compliance-guard/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/yo1am1/eu-compliance-guard?color=1f3f77)](https://github.com/yo1am1/eu-compliance-guard/releases/latest)
[![License: AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-blue)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776ab)

</div>

EU Compliance Guard keeps a record of the EU and UK legal review of a software project. For each
requirement you declare, it shows the articles of law it may touch, the code behind each fact,
and what a named reviewer decided. Whatever nobody has answered yet stays listed as a gap. When
the project or the law changes, it says which decisions need another look.

It is for developers and small teams who prepare a review with a lawyer or privacy officer. It
is a command-line tool and a [Claude Code](https://claude.com/claude-code) plugin, and it works
offline unless you ask it to download official law text or the optional search model.

**It never says whether a project complies.** People decide that; the tool keeps the record.

**Version 2.6.1.** [Changelog](CHANGELOG.md) · [Roadmap](docs/roadmap.md) · [Limits](#limits)

![A tour: declarations and a first run, review progress, article text beside each requirement, code evidence for a fact, a pull request screened, the project graph, a citation check, a rewritten report detected, and the dashboard](docs/images/overview.webp)

The recording shows FitBox, a fictional project. [More images](docs/tour.md).

## Quick start (command line)

You need Linux or macOS and [uv](https://docs.astral.sh/uv/), which also fetches Python 3.12 or
later if you have none.

```sh
uv tool install git+https://github.com/yo1am1/eu-compliance-guard
```

In your project's folder, create the declarations file and import a draft pack of 13 GDPR
obligations to start from:

```sh
eu-compliance-guard init --project-id shop --jurisdiction EU
pack=$(eu-compliance-guard pack starters | grep -o '/.*eu-gdpr-core.pack.json')
eu-compliance-guard pack import "$pack" --unsigned
```

Open `.eu-compliance-guard/declarations.json` and add your first requirement to the
`"requirements"` list:

```json
{
  "id": "req-delete", "revision": 0, "project_id": "shop", "synthetic": false,
  "statement": "Users can delete their account and all their personal data.",
  "activity_ids": [], "fact_refs": [], "obligation_refs": [], "evidence_ids": []
}
```

Then check the file, map the requirement to an article, and write the first report:

```sh
eu-compliance-guard check
eu-compliance-guard accept "req-delete=target-eu-gdpr:Article 17"
runs=$(eu-compliance-guard state-dir)
eu-compliance-guard revalidate --input .eu-compliance-guard/declarations.json --output "$runs/run-001"
eu-compliance-guard next
eu-compliance-guard view --run "$runs/run-001" --open
```

`next` names the step that unblocks the most requirements. Here it is to get the official text:
run `revalidate` again with `--fetch-official` and a new `--output` folder, which downloads the
GDPR from the EU Publications Office. After that `lock` pins the articles you read, and
`cite-check` and `timeline` have a text to work with. The declarations and `eu-law.lock` are meant
to be committed with the project; the runs stay in a private folder outside it.

The [command-line reference](docs/cli.md) covers every command, option and exit code. To give
another agent the read-only tools over MCP, run `claude mcp add eucg -- eu-compliance-guard mcp`.

## Quick start (Claude Code)

```text
/plugin install eu-compliance-guard --marketplace yo1am1/eu-compliance-guard
```

On older Claude Code versions, run `/plugin marketplace add yo1am1/eu-compliance-guard`,
then `/plugin install eu-compliance-guard@eu-compliance-guard`. The plugin runs its own copy of
the tool with uv, which downloads Pydantic on first use. Without uv it needs a `python3` (3.12
or later) that has Pydantic installed; the session hook says so when neither is available.

1. Run `/eucg-audit` in your project. It creates the declarations, drafts requirements and facts
   from the code (marked `assumed` or `unknown`), and writes a private report.
2. Answer the open questions, and add reviews as the named reviewer. The agent never fills in a
   reviewer, a review time or a legal decision.
3. Run `/eucg-audit` again after changes. It offers the previous run for comparison, so a changed
   dependency makes an earlier review stale.

| Command | What it does |
| --- | --- |
| `/eucg-audit [--fetch-official] [--previous <run>]` | Prepares declarations, runs the private report and ranks what needs attention |
| `/eucg-next` | Walks through the step that unblocks the most open requirements |
| `/eucg-review [target]` | Maps a diff to the eleven candidate legal families and the facts to declare |
| `/eucg-pr [target]` | Screens a branch or PR diff for legal touchpoints; can set up the GitHub Action |
| `/eucg-gaps`, `/eucg-status` | The open gaps of the latest run, or the run at a glance |
| `/eucg-panel` | Opens the side panel with next steps, owner questions and gaps by area |
| `/eucg [lite\|full\|strict\|off]` | Sets how closely the agent watches for legal touchpoints while coding |
| `/eucg-help` | Reference card |

The [plugin guide](docs/plugin.md) describes the band, side panel, dashboard, session hook and
permission settings.

## What it does

| Area | What you get | Commands |
|---|---|---|
| Review | Declared requirements, facts, sources and obligations, checked with located errors. Private runs compared with an earlier run. Review progress as separate meters, with no total | `init` `check` `revalidate` `next` `score` `accept` `view` |
| Law text | Official text from [verified hosts](docs/official-hosts.md), downloaded only when you ask: EUR-Lex and the Publications Office for the EU, legislation.gov.uk for the UK. A lockfile with a digest per article, the decisions a law change reopens, and the dates an act states | `revalidate --fetch-official` `lock` `impact` `timeline` |
| Code | The code lines that could back a fact. A static graph of Python and Rust that follows personal data to network, storage and model calls. A pull-request screen, with a [GitHub workflow](examples/github/eu-compliance-guard-pr.yml) | `ground` `graph` `pr-check` |
| Accountability | Decisions signed with the reviewer's SSH key. Runs sealed in a hash-chained log, so a rewritten report is detected. A check of the articles and quotations an agent wrote | `sign` `verify` `seal` `cite-check` |
| Records | Drafts of a record of processing (GDPR Article 30) and DPIA screening inputs (Article 35), with every gap listed. Signed obligation packs and four unreviewed starter packs. Imports of EDPS Website Evidence Collector and SARIF results as untrusted evidence | `export` `pack` `import-evidence` |
| Other agents | An MCP server with six read-only tools: `cite_check`, `article_search`, `ground`, `pr_check`, `timeline`, `next_steps` | `mcp` |

The tool never changes your code. It writes its own records under `.eu-compliance-guard/`, its
private runs, and the files you name with `--output`.

![Architecture: four ways in (Claude Code plugin, command line, MCP server, GitHub Action) over the review loop of declare, run, see and a person decides, which reads the law text, the project's code and the trust records](docs/architecture.svg)

## Limits

- No output is a compliance verdict, legal advice or an exhaustive search of EU law. The eleven
  candidate families are screening keys, not a corpus. Reports and other text, Markdown and HTML
  output end with the same notice: the named reviewer decides and is responsible, and the tool
  comes without warranty (see `LICENSE` and `NOTICE`).
- The starter packs are AI-assisted drafts. No lawyer reviews packs or outputs, and nothing is
  guaranteed.
- Reviewer names are self-attested unless a decision is signed with `sign`. A signature shows who
  recorded a decision against which text, not that it is right.
- Retrieval checks cannot prove a document's identity or currency; a reviewer must. National
  hosts and PDFs need manual review.
- A run's checksums detect accidental change or a partial write, not tampering: anyone who can
  write the private run folder can rewrite a report and its checksums. `seal` adds the run to a
  hash-chained log in the project (`runs.log`). Once that log is committed to Git or signed with
  an SSH key, `seal --check` detects a later change to a sealed run, and committed entries cut from the log.
  Entries never committed can be cut unseen. It proves nothing against
  someone who can rewrite the log and its Git history, or who holds the key.
- Linux and macOS only, and CI runs the checks on both. The CLI refuses Windows, and the plugin's
  hook and band assume POSIX paths.
- Article suggestions use word search. An [optional local model](docs/cli.md#optional-semantic-search),
  off by default, improves them for requirements in everyday words. It only orders what to read.
- Processing budgets are cooperative, not a hard CPU or filesystem deadline.
- The dashboard shows one run's review progress from a local file; it manages nothing.
- Not built: scanners of our own, a Graphify import, an API, a hosted service and remediation
  automation.

## Documentation

| Document | Contents |
| --- | --- |
| [Command-line reference](docs/cli.md) | Every command, the declarations file, runs and official sources |
| [Plugin guide](docs/plugin.md) | Band, side panel, dashboard, session hook and permissions |
| [A look at the output](docs/tour.md) | Real output for the fictional project, image by image |
| [Official hosts](docs/official-hosts.md) | The verified EU and UK hosts and how they are checked |
| [Implementation status](docs/implementation-status.md) | What exists, how it was verified, and the known gaps |
| [Design records](docs/decisions/), [specifications](specs_v2/README.md), [memory bank](memory-bank/) | Decisions and measurements, requirements, plans and work records |
| [Historical specifications](specs/eu-compliance-audit/requirements.md) | Preserved snapshots from [agentic-setup](https://github.com/yo1am1/agentic-setup); their paths and draft labels describe that repository |

## Contributing and licence

[CONTRIBUTING.md](CONTRIBUTING.md) explains the setup, the checks and the conventions, and the
[code of conduct](CODE_OF_CONDUCT.md) applies. Report vulnerabilities privately as the
[security policy](SECURITY.md) describes.

The licence is [GNU AGPL-3.0-only](LICENSE) from version 1.2.0; 1.0.0 and 1.1.0 stay MIT. If you
modify the tool or run it as a service, publish your source under the AGPL and credit EU
Compliance Guard as [NOTICE](NOTICE) requires. Contributions need your agreement that the author
may relicense them, so the project can also offer a paid service. Dependencies keep
[their own licences](THIRD_PARTY_NOTICES.md).
