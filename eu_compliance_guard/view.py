"""Static, escaped HTML view of one verified run; a derived file, never part of the run.

The view is written beside the run directory (``<parent>/views/<run>.html``) so the
immutable run and its completion marker stay untouched. It holds no scripts, loads
nothing, and renders recorded metadata only; it is not a compliance verdict.
"""
from __future__ import annotations

from collections import Counter
from html import escape
import json
import os
from pathlib import Path
import stat
from urllib.parse import quote

from .notice import LEGAL_NOTICE
from .errors import CodedError
from . import articles, grounding, jurisdictions, models as m, nextstep, revalidation as r, scorecard

# One set of colours and one stylesheet for the report, the dashboard and the project graph: a cool
# near-grey ramp, one ink-blue accent (links, focus, the next action), amber and red only beside a word.
LIGHT = {"bg": "#fcfcfd", "fg": "#171a1f", "muted": "#555c67", "line": "#dadde3", "fill": "#eef0f3", "accent": "#1f3f77",
         "warn": "#7d4a00", "warnbg": "#fff6e5", "bad": "#a3201a"}
DARK = {"bg": "#121418", "fg": "#e7e9ed", "muted": "#a2a9b5", "line": "#2f343c", "fill": "#22262d", "accent": "#a3bff0",
        "warn": "#ecbd6c", "warnbg": "#2a2213", "bad": "#f39a91"}


def _tokens(scheme: dict[str, str]) -> str:
    return ":root{" + ";".join(f"--{name}:{value}" for name, value in scheme.items()) + "}"


# --ref is the reference column: ids, dates and counts line up in it down the whole page.
CSS = _tokens(LIGHT) + "@media screen and (prefers-color-scheme:dark){" + _tokens(DARK) + """}
:root{--ref:13rem;color-scheme:light dark}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:1rem/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;overflow-wrap:anywhere}
main,footer{max-width:70rem;margin:0 auto;padding:2.5rem 1.5rem 0}
h1,h2{line-height:1.25;font-weight:600;text-wrap:balance}
h1{font-size:1.75rem;margin:0}h2{font-size:1.25rem;margin:0}
p{margin:.5rem 0 0;max-width:46rem;text-wrap:pretty}
a{color:var(--accent);text-underline-offset:.15em;text-decoration-thickness:1px}a:hover{text-decoration-thickness:2px}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
code{font:.875em/1.5 ui-monospace,SFMono-Regular,Menlo,Consolas,"DejaVu Sans Mono",monospace}
.muted{color:var(--muted)}.small{font-size:.875rem}.num{font-variant-numeric:tabular-nums}
.warn{color:var(--warn)}.bad{color:var(--bad)}.tag.ok{font-weight:600}
.law{font-family:"Iowan Old Style","Palatino Linotype",Palatino,Georgia,"Liberation Serif",serif}
.fiction{max-width:none;margin:1.25rem 0 0;padding:.75rem 1rem;border:1px solid var(--warn);background:var(--warnbg);color:var(--warn)}
section,.contents{margin-top:2.25rem}section>h2,.contents>h2{padding-top:.75rem;border-top:1px solid var(--fg)}
.record{display:grid;grid-template-columns:var(--ref) minmax(0,1fr) 10rem minmax(0,1fr);margin:1.25rem 0 0;font-size:.9375rem}
.record dt{color:var(--muted)}.record dt,.record dd{margin:0;padding:.375rem .75rem .375rem 0;border-top:1px solid var(--line)}
.lead{font-size:1.25rem;font-weight:600;line-height:1.35;color:var(--accent)}
.steps{list-style:none;margin:.75rem 0 0;padding:0}
.steps>li{display:grid;grid-template-columns:var(--ref) minmax(0,1fr);padding:.625rem 0;border-top:1px solid var(--line)}
.steps p{margin:0}
.contents ul{columns:3;column-gap:2rem;list-style:none;margin:.75rem 0 0;padding:0}.contents li{padding:.125rem 0;break-inside:avoid}
table{width:100%;margin-top:.75rem;border-collapse:collapse;table-layout:fixed;font-size:.9375rem}
col.ref{width:var(--ref)}
th,td{text-align:left;vertical-align:top;padding:.5rem 1.25rem .5rem 0;border-bottom:1px solid var(--line)}
th:last-child,td:last-child{padding-right:0}
thead th{color:var(--muted);font-weight:500;font-size:.875rem}tbody th{font-weight:600}tbody th p{margin:0;font-weight:400}
td p{margin:0;max-width:none}td p+p,td p+details{margin-top:.25rem}td ul,td ol{list-style:none;margin:0;padding:0}td li+li{margin-top:.25rem}
.points{display:flex;align-items:center;gap:.75rem}.points>span:first-child{min-width:2.75rem}
.bar{display:block;width:8rem;height:.25rem}.bar i{display:block;height:100%;background:var(--line)}
.bar b{display:block;height:100%;background:var(--muted)}
details{margin-top:.5rem}summary{cursor:pointer}summary:hover{text-decoration:underline;text-underline-offset:.15em}
.group{margin-top:1rem}.group>summary{font-weight:600}.count{margin-left:.375rem;color:var(--muted);font-weight:400;font-variant-numeric:tabular-nums}
.excerpt blockquote{margin:.5rem 0;font-size:1.0625rem;line-height:1.6;white-space:pre-line}
.suggest{margin-top:.5rem;font-size:.875rem}
footer{padding-bottom:3rem;color:var(--muted);font-size:.875rem}footer p{max-width:none}footer p:first-child{padding-top:.75rem;border-top:1px solid var(--line)}
@media (max-width:44rem){
:root{--ref:7.5rem}main,footer{padding:1.5rem 1rem 0}footer{padding-bottom:2rem}
.contents ul{columns:1}.contents li{padding:.25rem 0}.scroll{overflow-x:auto}.scroll table{min-width:60rem}
.record,.steps>li{grid-template-columns:var(--ref) minmax(0,1fr)}.bar{width:4rem}.points{display:block}
th,td{padding-right:.75rem}}
@media print{
html{font-size:10pt}main,footer{max-width:none;padding:0}.contents{display:none}
a{color:inherit}tr,.steps>li,.record>*{break-inside:avoid}h2,summary{break-after:avoid}thead{display:table-header-group}
details::details-content{display:block;content-visibility:visible;height:auto}.bar i,.bar b,.fiction{print-color-adjust:exact}}
"""


def page(title: str, body: list[str], closing: str, css: str = "") -> str:
    """The shell every page shares: no script, no request, and the legal notice last."""
    return "\n".join([
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">",
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">",
        f"<title>{escape(title)} - EU Compliance Guard</title><style>{CSS}{css}</style></head><body><main>",
        *(part for part in body if part),
        f"</main><footer><p>{escape(closing)}</p><p>{escape(LEGAL_NOTICE)}</p></footer></body></html>",
    ])


def fiction(synthetic: bool) -> str:
    """Said once per page, at the top, for a synthetic project."""
    return ('<p class="fiction"><strong>Fictional data.</strong> This project holds synthetic declarations: every conclusion '
            "on this page is fictional and establishes no real legal duty.</p>") if synthetic else ""


class ViewError(CodedError):
    pass


def _tag(value: str, confirmed: bool = True) -> str:
    """``confirmed=False`` never styles a value as ok, e.g. fetched bytes that still need review."""
    kind = "ok" if confirmed and value in ("supported", "applicable", "passed", "retrieved", "completed", "same_bytes") else (
        "bad" if value in ("conflicting", "observed_failure", "retrieval_failed", "different_bytes") else "")
    return f'<span class="tag {kind}">{escape(value)}</span>'


def table(headers: list[str], rows: list[list[str]], empty: str, widths: tuple[str, ...] = (),
          ids: list[str] | None = None) -> str:
    """A ruled table. The first column is the page's reference column unless ``widths`` says otherwise;
    a table of four or more columns scrolls inside its own region on a narrow screen."""
    if not rows:
        return f'<p class="muted">{escape(empty)}</p>'
    columns = "".join(f'<col style="width:{width}">' if width else "<col>" for width in widths) or '<col class="ref">'
    head = "".join(f'<th scope="col">{escape(item)}</th>' for item in headers)
    anchors = [f' id="{escape(identity, quote=True)}"' for identity in ids] if ids else [""] * len(rows)
    body = "".join(f"<tr{anchor}>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for anchor, row in zip(anchors, rows))
    result = f"<table><colgroup>{columns}</colgroup><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
    if len(headers) < 4:
        return result
    return f'<div class="scroll" tabindex="0" role="region" aria-label="{escape(", ".join(headers), quote=True)}">{result}</div>'


def section(identity: str, heading: str, body: str, note: str = "") -> str:
    return (f'<section id="{identity}"><h2>{escape(heading)}</h2>'
            + (f'<p class="muted">{escape(note)}</p>' if note else "") + body + "</section>")


def _list(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{escape(item)}</li>" for item in items) + "</ul>" if items else '<span class="muted">none</span>'


def _gap_area(gap: str) -> str:
    subject, _, detail = gap.partition(": ")
    if not detail:
        return "coverage"
    return "source target" if subject.startswith("Source target ") else subject.split(" ", 1)[0].lower()


def _gap_subject(gap: str, area: str) -> tuple[str, str]:
    """(the id a recorded gap names, what is open); the group heading already says the area."""
    subject, _, detail = gap.partition(": ")
    return subject.split(" ", 2 if area == "source target" else 1)[-1], detail


# Most actionable areas first; long, low-signal groups start collapsed.
AREAS = [("requirement", "Requirements", True), ("obligation", "Candidate obligations", True),
         ("historical", "Changed since the previous run", True), ("source target", "Source targets", True),
         ("source", "Selected sources", True), ("evidence", "Evidence", True), ("fact", "Facts to confirm", False),
         ("family", "Legal families to screen", False)]


def _attention(gaps: list[str]) -> str:
    """Every recorded gap, grouped by area, and by the item it names inside an area."""
    known = {key for key, _, _ in AREAS}
    groups: dict[str, list[str]] = {}
    for gap in gaps:
        area = _gap_area(gap)
        groups.setdefault(area if area in known else "coverage", []).append(gap)
    if not groups:
        return '<p class="muted">No open gaps recorded. That is not a compliance conclusion.</p>'
    parts = []
    for key, label, is_open in [*AREAS, ("coverage", "Coverage and scope", True)]:
        found = groups.get(key)
        if not found:
            continue
        if key == "coverage":  # no single item to name: the recorded sentence stays whole
            body = table(["What is open"], [[escape(gap)] for gap in found], "", ("100%",))
        else:
            items: dict[str, list[str]] = {}
            for gap in found:
                subject, detail = _gap_subject(gap, key)
                items.setdefault(subject, []).append(detail)
            body = table(["Item", "What is open"], [[f"<code>{escape(subject)}</code>", _list(details)]
                                                    for subject, details in items.items()], "")
        parts.append(f'<details class="group"{" open" if is_open else ""}><summary>{escape(label)} '
                     f'<span class="count">{len(found)}</span></summary>{body}</details>')
    return "".join(parts)


def _value(value) -> str:
    return "not known" if value in (None, "", [], {}) else value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _open_facts(bundle: m.RevalidationBundle) -> list[m.Fact]:
    """Assumed, unknown or conflicting facts, each once: the questions for the owner."""
    return list({item.id: item for item in m.scope_facts(bundle.declarations.scope)
                 if m.open_fact(item)}.values())


def _owner_questions(bundle: m.RevalidationBundle) -> str:
    """The open facts as questions, with the requirements that rely on them."""
    relied: dict[str, list[str]] = {}
    for requirement in bundle.declarations.requirements:
        for pin in requirement.fact_refs:
            relied.setdefault(pin.id, []).append(requirement.id)
    facts = _open_facts(bundle)
    if not facts:
        return '<p class="muted">Every declared fact is marked declared or observed.</p>'
    rows = [[escape(fact.key), escape(_value(fact.value)), escape(_basis(fact)), escape(fact.owner or "the project owner"),
             _list(relied.get(fact.id, []))] for fact in facts]
    return table(["Question", "Current answer", "Basis", "Who to ask", "Requirements relying on it"], rows, "",
                 ("34%", "", "", "", "22%"))


def _basis(fact: m.Fact) -> str:
    """A declared fact is open only because its declarations conflict, so that is said beside the basis."""
    return fact.basis + (", conflicting declarations" if fact.conflicts else "")


def _command(step: dict) -> str:
    return f'<p><code>{escape(step["command"])}</code></p>' if step["command"] else ""


def _next_step(card: m.Scorecard, steps: list[dict], declared: m.RevalidationInput) -> str:
    """The one next action: the only text on the page set in the accent colour besides links."""
    if card.next_step is None or not steps:
        return section("next-step", "Next step", "<p>No recorded step is open. That is not a compliance conclusion.</p>")
    title, action = scorecard.step_title(card.next_step, declared), steps[0]["action"]
    if action.startswith(title):  # the same words again, with a little more
        title, action = action.removesuffix("."), ""
    return section("next-step", "Next step",
                   f'<p class="lead">{escape(title)}</p>' + (f"<p>{escape(action)}</p>" if action else "") + f'{_command(steps[0])}'
                   f'<p class="muted">{nextstep.unblocks_text(steps[0]["unblocks"]).capitalize()}.</p>')


def _to_do(steps: list[dict]) -> str:
    """The steps ranked after the next one."""
    if len(steps) < 2:
        return ""
    items = "".join(f'<li><span class="muted num">Unblocks {step["unblocks"]}</span>'
                    f'<div><p>{escape(step["action"])}</p>{_command(step)}</div></li>' for step in steps[1:])
    return section("to-do", "To do after that", f'<ol class="steps">{items}</ol>'
                   '<p class="muted"><code>eu-compliance-guard next</code> lists the ranked steps.</p>',
                   "Ranked by how many open requirements each step unblocks. Workflow guidance, not a verdict.")


def _bar(item: m.ScoreDimension) -> str:
    """A thin bar beside the number, decorative; it is only as long as this run could reach."""
    if item.points is None:
        return ""
    reachable = item.ceiling.points if item.ceiling else 10
    filled = 100 * item.points // reachable if reachable else 0
    return (f'<span class="bar" aria-hidden="true"><i style="width:{10 * reachable}%">'
            f'<b style="width:{filled}%"></b></i></span>')


def _open_items(item: m.ScoreDimension) -> str:
    if not item.open_total:
        return ""
    rows = "".join(f"<li><code>{escape(entry.id)}</code>" + (f", {escape(entry.method)}" if entry.method else "")
                   + f': <span class="muted">{escape(", ".join(scorecard.TAG_LABELS[tag] for tag in entry.reasons))}</span></li>'
                   for entry in item.open_items)
    more = f'<li class="muted">and {item.open_total - len(item.open_items)} more</li>' if item.open_total > len(item.open_items) else ""
    return f"<details><summary>Open items ({item.open_total})</summary><ul>{rows}{more}</ul></details>"


def _counted(counts: list[m.ScoreCount]) -> str:
    return ", ".join(escape(scorecard.tag_text(item)) for item in counts)


def _meter_detail(item: m.ScoreDimension, offline: bool) -> str:
    """The report's extra lines under a meter; a count that is also an open reason is written once."""
    lines = []
    others = [count for count in item.counts if count not in item.reasons]
    if others:
        lines.append(f"Recorded: {_counted(others)}")
    if item.reasons:
        lines.append(f"Open: {_counted(item.reasons)}")
    if item.ceiling:
        lines.append(escape(scorecard.ceiling_text(item.ceiling, offline)).capitalize())
    return "".join(f'<p class="muted">{line}</p>' for line in lines) + _open_items(item)


def _register(card: m.Scorecard, detailed: bool) -> str:
    """The meters as rows of one ruled table. Never added or averaged, so there is no total row."""
    focus = card.next_step.focus if card.next_step else None

    def row(name: str, points: str, body: str, here: bool = False) -> str:
        mark = '<p class="muted small">The next step is here</p>' if here else ""
        return f'<tr><th scope="row">{escape(name)}{mark}</th><td class="num">{points}</td><td>{body}</td></tr>'

    unscored = '<span class="muted">not scored</span>'
    rows = []
    for item in card.dimensions:
        text = f"{item.done} of {item.total} {escape(scorecard.UNITS[item.key])}"
        if item.points is None:
            text = "Nothing declared: " + text
        hint = scorecard.raise_text(item)
        rows.append(row(scorecard.LABELS[item.key], unscored if item.points is None else f'<span class="points"><span>{escape(scorecard.points_text(item.points))}</span>{_bar(item)}</span>',
                        f"<p>{text}" + (f' <span class="muted">({escape(hint)})</span>' if hint and detailed else "") + "</p>"
                        + (_meter_detail(item, card.offline) if detailed else ""), focus == item.key))
    screening = card.screening
    rows.append(row("Screening", unscored, f"<p>{screening.screened} of {screening.total} legal families screened"
                    + ('. Screen them with <code>/eucg-audit</code>' if screening.screened < screening.total else "") + "</p>"
                    + (f'<p class="muted">Applies {screening.applicable}, does not apply {screening.not_applicable}, '
                       f"withdrawn {screening.withdrawn}</p>" if detailed else ""),
                    bool(card.next_step and card.next_step.kind == "family")))
    rows.append(row("Record hygiene", unscored, "<p>" + "; ".join(
        f"{item.done} of {item.total} {escape(scorecard.HYGIENE_LABELS[item.key])}" for item in card.hygiene) + "</p>"))
    return ('<table class="register"><colgroup><col class="ref"><col style="width:22%"><col></colgroup><thead><tr><th scope="col">Meter</th>'
            '<th scope="col">Points</th><th scope="col">What it counts</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table>")


def _review_progress(card: m.Scorecard) -> str:
    """The report's register: every meter with its breakdown and open items."""
    trend = ""
    if card.trend is not None and card.trend.comparable:
        trend = ('<p class="muted">Since the parent run: ' + ", ".join(
            f"{escape(scorecard.LABELS[item.key])} {escape(scorecard.points_text(item.points_before))} to "
            f"{escape(scorecard.points_text(item.points_after))}" for item in card.trend.deltas) + "</p>")
    how = "".join(f"<li><b>{escape(scorecard.LABELS[key])}</b>: {escape(scorecard.UNITS[key])}. {escape(scorecard.HOW_TO_RAISE[key])}</li>"
                  for key in m.SCORE_KEYS)
    return section("review-progress", "Review progress", _register(card, detailed=True) + trend
                   + "<details><summary>How points work</summary><p>Each meter counts closed items of one kind: none closed is 0, all "
                   "closed is 10, otherwise ten times the closed share rounded down, kept between 1 and 9. A meter with nothing "
                   "declared is not scored. Meters are never added or averaged; no total exists.</p>"
                   f"<ul>{how}</ul></details>", card.notice)


def _status(card: m.Scorecard) -> str:
    """The status, with what needs attention named beside it."""
    counts = ", ".join(f'<span class="{"bad" if item.key == "reviewer_recorded_insufficient" else "warn"}">'
                       f"{escape(scorecard.ATTENTION_LABELS[item.key])} ×{item.count}</span>" for item in card.attention)
    return escape(scorecard.STATUS_LABELS[card.status]) + (f": {counts}" if counts else "")


def _record(bundle: m.RevalidationBundle, card: m.Scorecard) -> str:
    """The report's head: which run this is and the state it was left in."""
    attempts = Counter(item.state for item in bundle.source_attempts)
    days = card.assessed_days_before_run
    ended = bundle.run.ended_at
    rows = [
        ("Run", f"<code>{escape(bundle.run.id)}</code>"),
        ("Ended", f'<time datetime="{escape(ended, quote=True)}">{escape(_ended(ended))}</time>' if ended else _ended(None)),
        ("Assessment date", escape(card.assessment_date)
         + ("" if days is None else f', {days} day{"" if days == 1 else "s"} before the run')),
        ("Status", _status(card)),
        ("Report assembly", f"{escape(card.run_state)} (processing state only)"),
        ("Official sources", "offline, none requested" if card.offline
         else f"{attempts['retrieved']} of {len(bundle.source_attempts)} attempts retrieved"),
        ("Open gaps", str(len(bundle.gaps))),
        ("Outside the meters", f"{card.notes_outside} of the open gaps"),
    ]
    return '<dl class="record">' + "".join(f"<dt>{name}</dt><dd>{value}</dd>" for name, value in rows) + "</dl>"


def _digest(value: str | None) -> str:
    if value is None:
        return '<span class="muted">none</span>'
    return f'<code title="{escape(value, quote=True)}">{escape(value.removeprefix("sha256:")[:12])}…</code>'


EXCERPT_CHARS = 700


def catalogue(bundle: m.RevalidationBundle, contents: dict[str, bytes]) -> dict[str, dict[str, dict]]:
    """Articles per source target: this run's retrieved bytes first, else the declared retained file."""
    found: dict[str, dict[str, dict]] = {}
    for attempt in bundle.source_attempts:
        retrieval = attempt.retrieval
        if attempt.retrieved_source and retrieval.artifact_path in contents and retrieval.media_type:
            parsed = articles.parse(contents[retrieval.artifact_path], retrieval.media_type)
            if parsed:
                found[attempt.source_target_id] = parsed
    for selected in bundle.declarations.sources:
        path = "sources/" + selected.source.content_digest.removeprefix("sha256:") + ".bin"
        if selected.target_id not in found and path in contents:
            parsed = articles.parse(contents[path], selected.media_type)
            if parsed:
                found[selected.target_id] = parsed
    return found


def source_catalogue(bundle: m.RevalidationBundle, contents: dict[str, bytes]) -> dict[str, dict[str, dict]]:
    """Articles per declared source id, from that source's own retained bytes."""
    found: dict[str, dict[str, dict]] = {}
    for selected in bundle.declarations.sources:
        path = "sources/" + selected.source.content_digest.removeprefix("sha256:") + ".bin"
        if path in contents:
            parsed = articles.parse(contents[path], selected.media_type)
            if parsed:
                found[selected.source.id] = parsed
    return found


def _article(pin: m.ProvisionRef, acts: dict[str, dict[str, dict]], by_source: dict[str, dict[str, dict]],
             versions: dict[str, dict | None] | None = None) -> str:
    """A pin naming a source shows that source's text; only an unpinned target falls back to the target's."""
    key = articles.article_key(pin.locator)
    target = pin.source_id or pin.source_target_id
    pool = by_source.get(pin.source_id, {}) if pin.source_id else acts.get(pin.source_target_id, {})
    item = pool.get(key) if key else None
    if item is None:
        return ""
    text = item["text"] if len(item["text"]) <= EXCERPT_CHARS else item["text"][:EXCERPT_CHARS].rsplit(" ", 1)[0] + " …"
    title = f'<span class="law">{escape(item["title"])}</span>' if item["title"] else "untitled"
    return (f'<details class="excerpt"><summary>{escape(key)}, {title}</summary>'
            f'<blockquote class="law">{escape(text)}</blockquote><p class="muted small">Unreviewed candidate text from the retained '
            f"<code>{escape(target)}</code> bytes; "
            f"{escape(jurisdictions.version_note((versions or {}).get(pin.source_target_id)))}</p></details>")


def _suggestions(statement: str, index: articles.ArticleIndex) -> str:
    found = index.suggest(statement, top=3)
    if not found:
        return ""
    hybrid = index.method != "words"

    def why(item) -> str:
        words = f'matched {grounding.explain(item["matched"])}'
        if not hybrid:
            return words
        return articles.via_text(item) + (f"; {words}" if item["matched"] else "")

    def title(item) -> str:
        return item["title"] if len(item["title"]) <= 60 else item["title"][:60].rsplit(" ", 1)[0] + " …"

    names = "".join(f'<li>{escape(item["article"])} <span class="law">{escape(title(item))}</span> '
                    f'<span class="muted">({escape(item["source"])}; {escape(why(item))})</span></li>' for item in found)
    note = ("Word and semantic search suggestion (local model bge-small-en-v1.5), not a mapping." if hybrid
            else "Text search suggestion, not a mapping.")
    return f'<div class="suggest">Articles to read:<ul>{names}</ul><span class="muted">{note}</span></div>'


def render_html(bundle: m.RevalidationBundle, contents: dict[str, bytes] | None = None,
                card: m.Scorecard | None = None) -> str:
    """Every dynamic value passes through html.escape; nothing executes or loads."""
    card = card or scorecard.score(bundle)
    acts = catalogue(bundle, contents or {})
    by_source = source_catalogue(bundle, contents or {})
    index = articles.ArticleIndex(acts)
    declared = bundle.declarations
    obligations = {item.id: item for item in declared.obligations}
    # Official law, guidance, proposals and engineering practice must not look alike: a pinned
    # reference shows its source's declared type, an unpinned one its target's intended type.
    source_types = {item.source.id: item.source.type for item in declared.sources}
    target_types = {item.id: item.intended_type for item in declared.source_targets}
    versions = {item.id: jurisdictions.version(item.intended_identifier, item.intended_url) for item in declared.source_targets}
    decisions = {item.obligation.id: item for item in bundle.effective_applicability_decisions}
    requirement_rows = []
    for assessment in bundle.requirement_assessments:
        requirement = next(item for item in declared.requirements if item.id == assessment.requirement.id)
        location = f"{requirement.origin.path}, {requirement.locator}" if requirement.origin else "declared in JSON"
        requirement_rows.append([f"<code>{escape(requirement.id)}</code>", escape(requirement.statement) + _suggestions(requirement.statement, index),
                                 escape(location),
                                 _tag(assessment.state), _list(assessment.gaps)])
    obligation_rows = []
    for disposition in bundle.obligation_dispositions:
        obligation = obligations[disposition.obligation_id]
        decision = decisions[disposition.obligation_id]
        references = "".join(f"<li>{escape(f'{pin.source_id or pin.source_target_id}, {pin.locator}')} "
                             f"({escape(source_types.get(pin.source_id) or target_types.get(pin.source_target_id) or 'type not declared')})"
                             f"{_article(pin, acts, by_source, versions)}</li>" for pin in obligation.source_provisions)
        methods = "".join(f"<li>{escape(item.method)}: {_tag(item.outcome)}</li>" for item in disposition.required_method_dispositions)
        obligation_rows.append([f"<code>{escape(obligation.id)}</code>", escape(f"{obligation.family}, {obligation.classification}"),
                                f"<ul>{references}</ul>" if references else '<span class="muted">none declared</span>',
                                f'{_tag(decision.applicability)}<p class="muted">{escape(decision.reviewer or "no reviewer")}</p>',
                                f"<ul>{methods}</ul>" if methods else '<span class="muted">none declared</span>'])
    attempt_rows = []
    for item in bundle.source_attempts:
        retrieval = item.retrieval
        accepted = retrieval.admission == "accepted"
        state = _tag(item.state, accepted)
        if retrieval.admission and not accepted:  # fetched is not admitted: say so beside the state
            state += f'<p class="warn">{escape(retrieval.admission.replace("_", " "))}: {escape(retrieval.admission_reason)}</p>'
        if item.failure:
            state += f"<p>{escape(item.failure.code)}: {escape(item.failure.safe_message)}</p>"
        attempt_rows.append([f"<code>{escape(item.source_target_id)}</code>", escape(item.intended_type), state,
                             _tag(retrieval.comparison, accepted), escape(str(retrieval.status or "no response")),
                             f"<code>{escape(retrieval.final_url or retrieval.requested_url)}</code>"])
    family_rows = [[escape(item.family), _tag(item.applicability), escape(item.reviewer or "no reviewer"), _list(item.gaps)]
                   for item in bundle.family_screenings]
    # Older runs did not record the historical obligation; fall back to the current run's dispositions.
    by_disposition = {item.id: item.obligation_id for item in bundle.obligation_dispositions}
    comparison = ""
    if bundle.comparison is not None:
        comparison = (
            f'<p>Historical run <code>{escape(bundle.comparison.previous_run_id)}</code>.</p>'
            + table(["ID or path", "Dependency", "Change", "Before", "After"],
                [[escape(item.identity), escape(item.kind),
                  _tag("added" if item.before is None else "removed" if item.after is None else "changed"),
                  _digest(item.before), _digest(item.after)]
                 for item in bundle.comparison.changes],
                "Recorded dependencies unchanged.", ("34%", "", "", "", ""))
            + table(["Historical obligation", "Freshness", "Changed dependencies", "Review actions and uncertainty"],
                [[f"<code>{escape(item.obligation_id or by_disposition.get(item.obligation_disposition_id, item.obligation_disposition_id))}</code>",
                  _tag(item.freshness), _list(item.changed_dependencies), _list(item.reasons)]
                 for item in bundle.current_assessments], "No historical dispositions.", ("13rem", "7rem", "", "")))
    steps = nextstep.next_steps(bundle, 3)
    # (id, heading, number of entries, body, note)
    sections = [
        ("questions", "Questions for the project owner", len(_open_facts(bundle)), _owner_questions(bundle),
         "Open facts stay review gaps until the owner confirms them."),
        ("attention", "What needs attention", len(bundle.gaps), _attention(bundle.gaps),
         "Review gaps are open questions, not established violations. Reviewed deficiencies record a named reviewer's assessment."),
        ("requirements", "Requirements", len(requirement_rows),
         table(["ID", "Statement", "Location", "State", "Gaps"], requirement_rows, "No requirements declared: a coverage gap.",
               ("13rem", "", "14%", "7rem", "24%")), ""),
        ("obligations", "Candidate obligations", len(obligation_rows),
         table(["ID", "Family", "Declared legal references", "Applicability", "Methods"], obligation_rows,
               "No candidate obligations declared: a coverage gap.", ("13rem", "14%", "", "9rem", "17%")), ""),
        ("retrieval", "Official-source retrieval", len(attempt_rows),
         table(["Target", "Type", "State", "Compared", "HTTP", "URL"], attempt_rows, "No retrieval was requested for this run.",
               ("13rem", "9rem", "", "9rem", "5.5rem", "26%")),
         "Official hosting establishes neither binding status, completeness, applicability nor currency."),
        ("families", "Eleven candidate legal families", len(family_rows),
         table(["Family", "Applicability", "Reviewer", "Gaps"], family_rows, "", ("13rem", "9rem", "9rem", "")), ""),
    ]
    if comparison:
        sections.insert(5, ("comparison", "Predecessor comparison", len(bundle.comparison.changes), comparison,
                            "Matching recorded inputs renew neither legal currency nor reviewer approval."))
    contents_list = "".join(f'<li><a href="#{identity}">{escape(heading)}</a> <span class="count">{count}</span></li>'
                            for identity, heading, count, _, _ in sections)
    to_do = _to_do(steps)
    return page(f"Review report: {bundle.project_id}", [
        f"<header><h1>Review report: {escape(bundle.project_id)}</h1>",
        fiction(bundle.synthetic) or '<p class="muted">Recorded declarations and self-attested reviews. Not a compliance verdict.</p>',
        _record(bundle, card), "</header>",
        _next_step(card, steps, bundle.declarations),
        '<nav class="contents" aria-labelledby="contents"><h2 id="contents">Contents</h2><ul>'
        + ('<li><a href="#to-do">To do after that</a> <span class="count">' + str(len(steps) - 1) + "</span></li>" if to_do else "")
        + f'<li><a href="#review-progress">Review progress</a></li>{contents_list}</ul></nav>',
        to_do,
        _review_progress(card),
        *(section(identity, heading, body, note) for identity, heading, _, body, note in sections),
    ], "Generated from the verified run bundle. Report assembly describes processing only; "
       "no compliance verdict, legal approval or exhaustive law search is established.")


def _ended(value: str | None) -> str:
    """'2026-11-05T08:19:01.4Z' -> '2026-11-05 08:19 UTC': the same date form as the assessment date."""
    return f"{value[:10]} {value[11:16]} UTC" if value and len(value) >= 16 else "not ended"


# A page read at a glance: longer lists end with their count and a pointer to the full report.
DASHBOARD_QUESTIONS = 8


def render_dashboard(bundle: m.RevalidationBundle, card: m.Scorecard | None = None, report: str | None = None) -> str:
    """Where the review stands and what to do next, on one screen: the next step, the meters as one
    register, the steps after it and the owner's questions. Details stay in the full report."""
    card = card or scorecard.score(bundle)
    steps = nextstep.next_steps(bundle, 3)
    link = f' <a href="{escape(quote(report))}">Read the full report</a>' if report else ""
    questions = _open_facts(bundle)
    rest = len(questions) - DASHBOARD_QUESTIONS
    asked = table(["Basis", "Question", "Who to ask"],
                  [[escape(_basis(fact)), escape(fact.key), escape(fact.owner or "the project owner")]
                   for fact in questions[:DASHBOARD_QUESTIONS]], "", ("var(--ref)", "", "28%"))
    if rest > 0:
        asked += f'<p class="muted">{rest} more {"is" if rest == 1 else "are"} in the full report.</p>'
    return page(f"Review progress: {bundle.project_id}", [
        f"<header><h1>Review progress: {escape(bundle.project_id)}</h1>",
        f'<p>{_status(card)}. <span class="muted">Run ended {escape(_ended(bundle.run.ended_at))}.</span>{link}</p>',
        fiction(bundle.synthetic), "</header>",
        _next_step(card, steps, bundle.declarations),
        section("meters", "Meters", _register(card, detailed=False), card.notice),
        _to_do(steps),
        section("questions", "Questions for the owner", asked) if questions else "",
    ], "Details are in the full report." if report else "Generated from the verified run bundle.")


def verify_run(run_dir: str | os.PathLike, contents: dict[str, bytes] | None = None) -> m.RevalidationBundle:
    """Accept a run only when its marker and every listed artifact digest match."""
    from .history import load_run
    try:
        return load_run(run_dir, sources_out=contents)[0]
    except r.RevalidationError as error:
        raise ViewError(error.code) from None


def publish_views(anchor: Path, files: list[tuple[str, bytes]]) -> None:
    """Write files into `<anchor's parent>/views/` (0700 folder, 0600 files).

    Each file goes to a temporary name and is renamed into place, never through a symlink;
    the parent must be private. Failures surface as ViewError codes.
    """
    try:
        with r._parent(anchor) as (parent_fd, _):
            r._private_parent(parent_fd)
            try:
                os.mkdir("views", 0o700, dir_fd=parent_fd)
            except FileExistsError:
                pass
            views_fd = os.open("views", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent_fd)
            try:
                info = os.fstat(views_fd)
                if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
                    raise ViewError("privacy-unavailable")
                for name, content in files:
                    temporary = "." + name + ".tmp"
                    try:
                        os.unlink(temporary, dir_fd=views_fd)
                    except FileNotFoundError:
                        pass
                    r._write(views_fd, temporary, content, float("inf"))
                    os.replace(temporary, name, src_dir_fd=views_fd, dst_dir_fd=views_fd)
                os.fsync(views_fd)
            finally:
                os.close(views_fd)
    except r.RevalidationError as error:
        raise ViewError(error.code) from None
    except OSError:
        raise ViewError("io-failed") from None


def write_view(run_dir: str | os.PathLike, dashboard: bool = False) -> Path:
    """Write ``<parent>/views/<run>.html`` and ``<run>.scorecard.json`` (0700 directory, 0600 files).

    Each file is written to a temporary name and renamed into place, never through a symlink;
    an older view of the same run is replaced. Returns the HTML path.
    """
    if not os.fspath(run_dir):
        raise ViewError("unsafe-path")  # Path("") is ".": never fall back to the working directory.
    run_dir = Path(run_dir)
    contents: dict[str, bytes] = {}
    bundle = verify_run(run_dir, contents)
    card = scorecard.score(bundle)
    html = render_html(bundle, contents, card).encode("utf-8")
    files = [(run_dir.name + ".scorecard.json", scorecard.to_json(card)),
             (run_dir.name + ".dashboard.html", render_dashboard(bundle, card, run_dir.name + ".html").encode("utf-8")),
             (run_dir.name + ".html", html)]
    publish_views(run_dir, files)
    return run_dir.parent / "views" / (run_dir.name + (".dashboard.html" if dashboard else ".html"))
