# Security policy

## Supported versions

| Version | Security fixes |
| --- | --- |
| The [latest release](https://github.com/yo1am1/eu-compliance-guard/releases/latest) | Yes |
| Any older release | No; upgrade to the latest |

Fixes ship as a new release and are not backported. To upgrade the plugin, run
`claude plugin update eu-compliance-guard@eu-compliance-guard`. To upgrade the command-line tool,
run `uv tool upgrade eu-compliance-guard`.

## Reporting a vulnerability

Please report vulnerabilities privately through
[GitHub private vulnerability reporting](https://github.com/yo1am1/eu-compliance-guard/security/advisories/new),
not in a public issue. Include the version, the command or plugin action involved, and
a minimal synthetic reproduction. Never include real audit evidence or personal data.
If GitHub does not show you the form, open an issue that says only that you have a security
report and need a private channel, with no details.

You can expect an acknowledgement within a week. Fixes are released under a new version
and credited in the changelog unless you prefer otherwise.

## Scope

In scope: the CLI, the Claude Code plugin (skills, hooks, band and panel), the MCP server,
the generated report and dashboard pages, and the GitHub Action example. Examples:

- reading or writing outside the declared project or private run folder, including
  through symbolic links;
- a report, dashboard or panel that executes or loads anything from untrusted input;
- network access without consent, or to a host outside the official registry;
- a signature, lockfile or digest check that can be bypassed;
- untrusted imported content treated as instructions.

Out of scope: the legal correctness of any output. The tool never gives legal advice or
a compliance verdict, and a named reviewer decides. Also out of scope are the limits the
[README](README.md#limits) states, such as rewriting a run and its checksums without a sealed log.
