"""A static graph view (2.0 bolt 016): one self-contained HTML file, no script, no request.

It focuses on what a reviewer needs: functions on data flows or touching a concept, and their
direct neighbours. The data flows lead, as a list and as the one coloured thing in the picture.
The layout is fixed (one column per file, functions in line order), so the same graph always
draws the same picture. Links between the picture and the lists are plain anchors. Every count says what was left out; nothing is dropped silently.
"""
from __future__ import annotations

from html import escape
from pathlib import Path

from . import authoring, graph as graphs, grounding, models as m
from .view import fiction, page, publish_views, section, table

MAX_SHOWN = 150
COLUMNS = 4
# Drawn at its natural size, so text keeps its size: a narrow screen scrolls the picture instead.
COLUMN_WIDTH, BOX_WIDTH, BOX_HEIGHT, ROW, HEADER = 272, 240, 44, 54, 34
GUTTER = 14
NAME_CHARS, TAG_CHARS, PATH_CHARS = 26, 34, 34

GRAPH_CSS = """
.picture{overflow-x:auto;margin-top:.75rem}.picture>svg{display:block}
.picture text{font:13px system-ui,-apple-system,"Segoe UI",sans-serif;fill:var(--muted)}
.picture .name{font:13px ui-monospace,SFMono-Regular,Menlo,Consolas,"DejaVu Sans Mono",monospace;fill:var(--fg)}
.picture rect{fill:var(--bg);stroke:var(--line)}.picture polyline{fill:none;stroke:var(--muted);stroke-width:1}
.picture polyline.ambiguous{stroke-dasharray:4 4}.picture marker path{fill:var(--muted)}
.picture .flow rect{stroke:var(--accent);stroke-width:2}.picture .flow .name{fill:var(--accent);font-weight:600}
.picture polyline.flow{stroke:var(--accent);stroke-width:2.5}.picture marker.flow path{fill:var(--accent)}
.picture a:hover rect{stroke:var(--fg)}
tr:target{background:var(--fill)}
@media print{.picture{overflow:visible}.picture>svg{max-width:100%;height:auto}}
"""


def _cut(text: str, limit: int, keep_end: bool = False) -> str:
    """Text for the picture; a cut is always marked, and the full text is in the title and the table."""
    if len(text) <= limit:
        return text
    return "…" + text[1 - limit:] if keep_end else text[:limit - 1] + "…"


def _route(x1: int, y1: int, x2: int, y2: int) -> str:
    """Points from one box to another that never pass behind a third: a line hidden by a box it does
    not touch would read as a call to that box. Lines run in the gutters and in the gap under a row."""
    middle, gap = BOX_HEIGHT // 2, (ROW - BOX_HEIGHT) // 2
    if x1 == x2:
        if abs(y1 - y2) == ROW:  # neighbours: bottom to top, or top to bottom
            points = [(x1 + 30, y1 + (BOX_HEIGHT if y2 > y1 else 0)), (x2 + 30, y2 + (0 if y2 > y1 else BOX_HEIGHT))]
        else:  # around the boxes between them
            edge = x1 + BOX_WIDTH
            points = [(edge, y1 + middle), (edge + GUTTER, y1 + middle), (edge + GUTTER, y2 + middle), (edge, y2 + middle)]
    else:  # leave and enter by the sides that face each other
        right = x2 > x1
        start, end, step = x1 + (BOX_WIDTH if right else 0), x2 + (0 if right else BOX_WIDTH), GUTTER if right else -GUTTER
        points = [(start, y1 + middle), (end, y2 + middle)]
        if abs(x2 - x1) > COLUMN_WIDTH:
            under = y1 + BOX_HEIGHT + gap
            points[1:1] = [(start + step, under), (end - step, under)]
    return " ".join(f"{x},{y}" for x, y in points)


def _words(items: list[str]) -> str:
    return ", ".join(item.replace("_", " ") for item in items)


def _anchor(node_id: str) -> str:
    return "n-" + node_id.removeprefix("node-")


def _touches(node: m.GraphNode) -> str:
    """The node's concepts, then the kinds of data that are not already among them."""
    data = [item for item in node.data if item not in node.concepts]
    return "; ".join(part for part in (_words(node.concepts), f"data: {_words(data)}" if data else "") if part)


def _law_links(declared: m.RevalidationInput) -> dict[str, list[str]]:
    """Fact id -> requirements and obligations that rely on it, with the provisions those obligations pin."""
    obligations = {item.id: item for item in declared.obligations}
    links: dict[str, set[str]] = {}
    for requirement in declared.requirements:
        for ref in requirement.fact_refs:
            links.setdefault(ref.id, set()).add(f"requirement {requirement.id}")
    for decision in declared.applicability_decisions:
        obligation = obligations.get(decision.obligation.id)
        where = ", ".join(pin.locator for pin in obligation.source_provisions[:3]) if obligation else ""
        for ref in decision.fact_refs:
            links.setdefault(ref.id, set()).add(f"obligation {decision.obligation.id}" + (f" ({where})" if where else ""))
    return {fact: sorted(items) for fact, items in links.items()}


def render(project: m.ProjectGraph, declared: m.RevalidationInput | None = None, project_id: str = "") -> str:
    nodes = {node.id: node for node in project.nodes}
    flows = graphs.flows(project)
    by_evidence = graphs.facts_by_evidence(declared) if declared else {}
    flow_nodes = {graphs.node_id(hop["location"].rpartition(":")[0], hop["name"]) for flow in flows for hop in flow["hops"]}
    calls = [edge for edge in project.edges if edge.kind == "calls"]
    interesting = flow_nodes | {node.id for node in project.nodes if node.kind == "function" and (node.concepts or node.data)}
    neighbours = {edge.target for edge in calls if edge.source in flow_nodes} | {edge.source for edge in calls if edge.target in flow_nodes}
    candidates = sorted(interesting | neighbours, key=lambda key: (key not in flow_nodes, -len(nodes[key].concepts),
                                                                   nodes[key].path, nodes[key].line))
    shown = set(candidates[:MAX_SHOWN])
    flow_edges = set()
    for flow in flows:
        hops = [graphs.node_id(hop["location"].rpartition(":")[0], hop["name"]) for hop in flow["hops"]]
        flow_edges.update(zip(hops, hops[1:]))

    # Fixed layout: files in path order, COLUMNS per band; functions in line order inside a file.
    files = sorted({nodes[key].path for key in shown})
    position: dict[str, tuple[int, int]] = {}
    bands, band_height, y = [], 0, 0
    for index, path in enumerate(files):
        if index and index % COLUMNS == 0:
            y += band_height + 14
            band_height = 0
        members = sorted((key for key in shown if nodes[key].path == path), key=lambda key: nodes[key].line)
        x = 1 + (index % COLUMNS) * COLUMN_WIDTH
        bands.append((path, x, y))
        for row, key in enumerate(members):
            position[key] = (x, y + HEADER + row * ROW)
        band_height = max(band_height, HEADER + len(members) * ROW)
    height = y + band_height
    width = 2 + (min(COLUMNS, max(1, len(files))) - 1) * COLUMN_WIDTH + BOX_WIDTH + GUTTER
    svg = [f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="group" '
           'aria-label="Files, functions and calls; the tables below hold the same facts"><defs>'
           + "".join(f'<marker id="{name}" class="{kind}" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="8" markerHeight="8" '
                     'markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L8 4L0 8z"/></marker>'
                     for name, kind in (("arrow-call", ""), ("arrow-flow", "flow"))) + "</defs>"]
    # Flow lines last, so no other call is drawn over one.
    for edge in sorted(calls, key=lambda item: ((item.source, item.target) in flow_edges, item.source, item.target)):
        if edge.source in position and edge.target in position and edge.source != edge.target:
            (x1, y1), (x2, y2) = position[edge.source], position[edge.target]
            flow = (edge.source, edge.target) in flow_edges
            kind = " ".join(name for name, on in (("flow", flow), ("ambiguous", edge.provenance == "ambiguous")) if on)
            svg.append(f'<polyline class="{kind}" points="{_route(x1, y1, x2, y2)}" '
                       f'marker-end="url(#arrow-{"flow" if flow else "call"})"/>')
    for path, x, top in bands:
        svg.append(f'<text x="{x}" y="{top + 20}"><title>{escape(path)}</title>{escape(_cut(path, PATH_CHARS, keep_end=True))}</text>')
    # Boxes in reading order, which is also the keyboard order; each clips its own text.
    for key, (x, top) in sorted(position.items(), key=lambda item: (item[1][1], item[1][0])):
        node = nodes[key]
        tags = _touches(node)
        on_flow = ' class="flow"' if key in flow_nodes else ""
        svg.append(f'<a href="#{_anchor(key)}"><title>{escape(f"{node.name} in {node.path}, line {node.line}")}</title>'
                   f'<svg x="{x}" y="{top}" width="{BOX_WIDTH}" height="{BOX_HEIGHT}"{on_flow}>'
                   f'<rect x="1" y="1" width="{BOX_WIDTH - 2}" height="{BOX_HEIGHT - 2}" rx="2"/>'
                   f'<text class="name" x="10" y="{18 if tags else 27}">{escape(_cut(node.name, NAME_CHARS, keep_end=True))}</text>'
                   + (f'<text x="10" y="35">{escape(_cut(tags, TAG_CHARS))}</text>' if tags else "") + "</svg></a>")
    svg.append("</svg>")

    def hop_text(hop: dict) -> str:
        key = graphs.node_id(hop["location"].rpartition(":")[0], hop["name"])
        name = f"<code>{escape(hop['name'])}</code>"  # a flow beyond the limit has no row to link to
        return (f'<a href="#{_anchor(key)}">{name}</a>' if key in shown else name) + f' <span class="muted">{escape(hop["location"])}</span>'

    flow_rows = []
    for flow in flows:
        facts = graphs.facts_on(flow, declared, by_evidence) if declared else []
        route = "".join(f"<li>{'to ' if number else ''}{hop_text(hop)}</li>" for number, hop in enumerate(flow["hops"]))
        flow_rows.append([f"{escape(_words(flow['data']))} to {escape(_words(flow['sinks']))}", f'<ol>{route}</ol>',
                          escape(", ".join(facts)) if facts else '<span class="warn">no fact covers it</span>',
                          escape(flow["provenance"])])
    law = _law_links(declared) if declared else {}
    fact_rows = [[f"<code>{escape(fact)}</code>", escape("; ".join(items))] for fact, items in sorted(law.items())]
    callees: dict[str, list[str]] = {}
    callers: dict[str, list[str]] = {}
    for edge in calls:  # one pass: scanning every call for each function shown took seconds on a large project
        callees.setdefault(edge.source, []).append(nodes[edge.target].name)
        callers.setdefault(edge.target, []).append(nodes[edge.source].name)
    function_rows = []
    for key in sorted(shown, key=lambda item: (nodes[item].path, nodes[item].line)):
        node = nodes[key]
        linked = [f"<p>{label} {escape(', '.join(sorted(names[key])))}</p>"
                  for label, names in (("Called by", callers), ("Calls", callees)) if key in names]
        function_rows.append((key, [f"<code>{escape(node.name)}</code>", f"<code>{escape(node.path)}:{node.line}</code>",
                                    escape(_touches(node)), "".join(linked)]))
    left_out = len(interesting | neighbours) - len(shown)
    functions = sum(node.kind == "function" for node in project.nodes)
    limits = []
    if left_out:
        limits.append(f"{left_out} more functions are left out here and listed by <code>graph --json</code>.")
    if len(flows) == graphs.MAX_FLOWS:
        limits.append(f"Only the first {graphs.MAX_FLOWS} data flows are listed.")
    if project.omitted_nodes or project.omitted_edges:
        limits.append(f"The project is larger than the graph's limits: {project.omitted_nodes} definitions and "
                      f"{project.omitted_edges} links are left out, ambiguous calls first.")
    name = project_id or "this project"
    plural = "" if len(flows) == 1 else "s"
    return page(f"Project graph: {name}", [
        f"<header><h1>Project graph: {escape(name)}</h1>",
        f'<p>{len(flows)} data flow{plural} found in {functions} function{"" if functions == 1 else "s"}. '
        f'<span class="muted">{project.parsed} of {project.files} Python and Rust files read, digest '
        f"<code>{escape(project.digest[7:19])}</code>.</span></p>",
        f'<p class="muted">{" ".join(limits)}</p>' if limits else "",
        fiction(bool(declared and declared.synthetic)), "</header>",
        section("flows", "Data flows", table(["Data and destination", "Route", "Facts on it", "Parsing"], flow_rows,
                "No flow from personal data to AI, tracking, third parties or marketing was found by parsing. "
                "That is not evidence that none exists.", ("13rem", "", "22%", "7rem"))),
        section("map", "Files and functions",
                ('<p class="muted">Functions on a data flow or touching a concept, and their neighbours. Blue marks a data flow; '
                 "a dashed line is an ambiguous call, with more than one possible target. "
                 '<a href="#functions">Skip the picture</a> or select a box for its details.</p>'
                 f'<div class="picture" tabindex="0" role="region" aria-label="Picture of files and functions">{"".join(svg)}</div>')
                if shown else '<p class="muted">No function touching a data flow or a concept was found by parsing.</p>'),
        section("law", "From law to code", table(["Fact", "Relied on by"], fact_rows, "")) if fact_rows else "",
        section("functions", "Functions shown", table(["Function", "Where", "Touches", "Calls and callers"],
                [row for _, row in function_rows], "", ("13rem", "", "26%", "26%"), [_anchor(key) for key, _ in function_rows]),
                "An empty cell means parsing found nothing to record.") if function_rows else "",
    ], project.notice, GRAPH_CSS)


def write(declarations: str | Path) -> Path:
    """Write `<state-dir>/views/graph.html` for the project the declarations describe."""
    path = Path(declarations)
    declared, root = grounding._declarations(path)
    project = graphs.build_graph(root, grounding._own_files(path, root))
    state = authoring.state_dir(path)
    publish_views(state / "graph", [("graph.html", render(project, declared, declared.project_id).encode("utf-8"))])
    return state / "views" / "graph.html"
