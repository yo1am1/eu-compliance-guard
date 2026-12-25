# Claude Code plugin

The plugin adds slash commands, a band above the prompt, a side panel, a static dashboard and a session hook. Install it as the [README](../README.md#quick-start-claude-code) shows.
It runs on Linux and macOS; Windows is not supported.

**Band above the prompt.** This needs Claude Code 2.1.290 or later, in the terminal or
the desktop app. In projects with `.eu-compliance-guard/`, it shows two rows: the state
of the latest completed run (for example `In review, 1 of 2 requirements supported, 17
open gaps`) and the next step (for example `Next: Confirm the minimum age`). **Start**
works on that step with `/eucg-next`, **Open panel** opens the side panel, and **Hide**
folds the band to one line. With no run, or with no step open, the band offers **Run an
audit** instead. It shows counts and fixed-format fields only, never gap text.

**Side panel.** **Open panel** (or `/eucg-panel`) opens a pane beside the chat, docked in
the desktop app and in a wide fullscreen terminal. From top to bottom it lists:

- the state of the run, its age, and how its gap count compares with the run before it;
- the top three next steps, with **Start step 1**;
- the facts the owner still has to confirm, by id, each with its best code line from
  `ground`. **Confirm against the code** goes through them with `/eucg-next facts`;
- open gaps counted by area;
- review progress: points out of 10 for each kind of recorded review step. They are
  not a compliance score, and there is no total;
- buttons that open the dashboard, the report and the project graph in your browser, and
  buttons that list the gaps, review the diff, run an audit, refresh the panel or show help.

**Dashboard** opens a one-page view of review progress: the meters, the next best
steps and the owner's open questions, with a link to the full report. It is a single
self-contained HTML file written beside the report, with no build, no server and no
scripts (`view --run <run dir> --dashboard --open`).

**Report** writes a static HTML view of the verified run and opens it in your
browser. The page has no scripts, loads nothing and escapes every value. When the run
retains an act's text (a declared file or a `--fetch-official` retrieval), each declared
"Article N" reference expands to that article's text, and each requirement lists up to
three articles to read, ranked by a local text search. Both are unreviewed candidates:
the excerpt is not the consolidated version and a suggestion is not a mapping.

**Session hook.** In projects with `.eu-compliance-guard/`, it adds the active level,
the CLI command for this machine and a summary of the latest run. Set the default
level with `EUCG_DEFAULT_MODE` or `~/.config/eu-compliance-guard/config.json`
(`{"defaultMode": "lite"}`).

Runs are stored outside the repository in
`${XDG_STATE_HOME:-~/.local/state}/eu-compliance-guard/<project_id>/`, keyed by the
declared `project_id`. `eu-compliance-guard state-dir` prints and creates it with
mode 0700. A relative `XDG_STATE_HOME` is ignored, as the XDG Base Directory spec
requires, so the path never depends on the current folder. Keep runs out of Git.

## Fewer permission prompts

Each CLI step asks for permission by default. To allow the plugin's own CLI in a project,
add the exact command the session hook prints ("CLI for this machine"), with the plugin's
own path, to `.claude/settings.json` (or run `/permissions` and add it), for example:

```json
{
  "permissions": {
    "allow": ["Bash(uv run --project <plugin path> --locked --no-dev python -P -m eu_compliance_guard *)"]
  }
}
```

Never use a wildcard for `--project`: `--project *` would also let uv build and run any other
project's code, including a hostile repository's own package. Update the path after a plugin
update. The rule covers every CLI command, including the ones that write the project's
`.eu-compliance-guard/` records and `revalidate --fetch-official`; once it is allowed, asking
for your consent before network use is an instruction to the agent, not a prompt.
