"""Rank the next review steps of a verified run by how many open requirements each one unblocks.

A step is workflow guidance derived from recorded declarations and dispositions. Completing
one never establishes compliance; it only removes a recorded reason a requirement is open.
"""
from __future__ import annotations

import os
from pathlib import Path
import stat
from typing import get_args

from . import models as m, sources
from .grounding import not_observable
from .revalidation import RevalidationError


class NoRun(LookupError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


# Earlier kinds unblock later ones (facts feed decisions, reviewed text feeds provisions).
KINDS = get_args(m.NextStepKind)
SOURCE_TOPICS = {topic: topic.replace("_", " ") for topic in get_args(m.SourceReviewTopic)} | {
    "amendments_repeal": "amendments and repeal", "application_transition_dates": "application and transition dates"}
MISSING_NOTE = "source note missing: "


def one_line(text: str) -> str:
    """Declared text for one line of output: control, bidi and line-break characters become spaces."""
    return " ".join("".join(char if char.isprintable() else " " for char in text).split())


def unblocks_text(count: int) -> str:
    if count == 0:
        return "unblocks no open requirement by itself"
    return f"unblocks {count} open requirement{'' if count == 1 else 's'}"


def _source_problems(problems: list[str]) -> str:
    """The recorded problems of one source, its missing review notes named in one phrase, and a
    reviewer's own gap text noted, never repeated."""
    missing = [SOURCE_TOPICS.get(topic := item.removeprefix(MISSING_NOTE), topic)
               for item in problems if item.startswith(MISSING_NOTE)]
    named = [item for item in problems if not item.startswith((MISSING_NOTE, "source review gap: "))]
    if missing:
        listed = " and ".join(filter(None, [", ".join(missing[:-1]), missing[-1]]))
        named.append("the source review has no notes on " + ("any of its seven topics" if len(missing) == len(SOURCE_TOPICS) else listed))
    if any(item.startswith("source review gap: ") for item in problems):
        named.append("the source review's own recorded gaps")
    return "; ".join(named)


def _step(kind: str, subject: str, unblocks: set[str], action: str, command: str | None = None) -> dict:
    return {"kind": kind, "subject": subject, "unblocks": len(unblocks), "requirements": sorted(unblocks),
            "action": one_line(action), "command": command}


def next_steps(bundle: m.RevalidationBundle, top: int = 3) -> list[dict]:
    declared = bundle.declarations
    open_requirements = {item.requirement.id for item in bundle.requirement_assessments if item.state != "supported"}
    requirements = [item for item in declared.requirements if item.id in open_requirements]
    by_obligation: dict[str, set[str]] = {}
    for requirement in requirements:
        for ref in requirement.obligation_refs:
            by_obligation.setdefault(ref.id, set()).add(requirement.id)
    decisions = {item.obligation.id: item for item in bundle.effective_applicability_decisions}
    obligations = {item.id: item for item in declared.obligations}
    steps = []

    selected_targets = {item.target_id for item in declared.sources}
    unselected = [target for target in declared.source_targets if target.id not in selected_targets]

    def citing(target_id: str) -> set[str]:
        return {requirement for obligation, mapped in by_obligation.items() if obligation in obligations
                and any(pin.source_target_id == target_id for pin in obligations[obligation].source_provisions)
                for requirement in mapped}

    def fetchable(target) -> bool:
        # The refusals `sources.fetch` makes before any network use, so a retry could never succeed.
        if target.intended_type == "synthetic_fixture" or not sources.LANGUAGE.fullmatch(target.language):
            return False
        try:
            sources.allowed_hosts(sources.TargetRequest(target.id, target.intended_url, tuple(target.redirect_hosts)))
        except sources.RetrievalFailure:
            return False
        return True

    retrieved = {item.source_target_id for item in bundle.source_attempts if item.retrieved_source}
    missing = []
    for target in unselected:
        if target.id in retrieved:
            steps.append(_step("source", target.id, citing(target.id),
                               f"Read the retrieved text of {target.id}, then select it as a source with an accountable review."))
        elif fetchable(target):
            missing.append(target)
        else:
            steps.append(_step("source", target.id, citing(target.id),
                               f"Download {target.id} by hand (the official fetch refuses it), then declare it as a selected source."))
    if missing:
        unblocks = set().union(*(citing(target.id) for target in missing))
        steps.append(_step("retrieve", "", unblocks,
                           f"Retrieve the official text of {len(missing)} declared source target{'' if len(missing) == 1 else 's'} "
                           "so provisions can be read.",
                           "eu-compliance-guard revalidate --fetch-official --input <declarations> --output <new run>"))
    # A selected source with open gaps blocks every open requirement that cites it. The run records
    # them as "Source <id>: <problem>".
    for item in declared.sources:
        prefix = f"Source {item.source.id}: "
        problems = [gap.removeprefix(prefix) for gap in bundle.gaps if gap.startswith(prefix)]
        blocked = citing(item.target_id)
        if problems and blocked:
            steps.append(_step("source", item.target_id, blocked,
                               f"Resolve the open gaps of source {item.source.id} ({item.target_id}): {_source_problems(problems)}."))

    relied: dict[str, set[str]] = {}
    for requirement in requirements:
        for ref in requirement.fact_refs:
            relied.setdefault(ref.id, set()).add(requirement.id)
    for obligation, decision in decisions.items():
        for ref in decision.fact_refs:
            relied.setdefault(ref.id, set()).update(by_obligation.get(obligation, set()))
    # A fact copied into several activities is one question, asked once.
    unobservable = not_observable(declared.scope)
    ready = {item.id for item in bundle.evidence if item.availability == "available"}
    for fact in {item.id: item for item in m.scope_facts(declared.scope)}.values():
        # `ground --apply` refuses organisational facts, so only technical ones are sent there.
        observable = fact.id not in unobservable
        name = f'"{one_line(fact.key)}"'
        ask = f"ask {fact.owner or 'the project owner'}."
        if m.open_fact(fact):
            steps.append(_step("fact", fact.id, relied.get(fact.id, set()),
                               f"Confirm {name} (now {fact.basis}{', with conflicting declarations' if fact.conflicts else ''})"
                               + (": look for code evidence." if observable else ": " + ask),
                               "eu-compliance-guard ground" if observable else None))
        elif any(identity not in ready for identity in fact.evidence_ids):
            steps.append(_step("fact", fact.id, relied.get(fact.id, set()),
                               f"Ground {name} again: its pinned evidence changed or is missing." if observable
                               else f"Confirm {name} again: its pinned evidence changed or is missing; " + ask,
                               "eu-compliance-guard ground" if observable else None))

    recorded = {item.obligation.id: item for item in declared.applicability_decisions}
    for obligation, mapped in sorted(by_obligation.items()):
        decision = decisions.get(obligation)
        if decision is None or decision.applicability != "unresolved":
            continue
        own = recorded.get(obligation)
        if own is None or own.applicability == "unresolved":
            pins = obligations[obligation].source_provisions if obligation in obligations else []
            where = ", ".join(pin.locator for pin in pins[:2]) + (f" and {len(pins) - 2} more" if len(pins) > 2 else "")
            steps.append(_step("applicability", obligation, mapped,
                               f"Record whether {obligation} applies" + (f" after reading {where}." if where else ".")))
            continue
        # A reviewer already decided: asking again changes nothing, so name what keeps the decision
        # from taking effect. The run's own problems are named; the reviewer's gap text is not repeated.
        blockers = [gap for gap in decision.gaps if gap not in own.gaps]
        if own.gaps:
            blockers.append("the decision's own recorded gaps")
        steps.append(_step("applicability", obligation, mapped,
                           f"Resolve what keeps the recorded '{own.applicability}' decision on {obligation} from taking "
                           f"effect: {'; '.join(blockers)}."))

    for requirement in requirements:
        if not requirement.obligation_refs:
            steps.append(_step("mapping", requirement.id, {requirement.id},
                               f"Map {requirement.id} to a candidate obligation; the report lists articles to read."))
        excluded = [ref.id for ref in requirement.obligation_refs
                    if ref.id in decisions and decisions[ref.id].applicability == "not_applicable"]
        if excluded:
            steps.append(_step("mapping", requirement.id, {requirement.id},
                               f"Remap or exclude {requirement.id}: {', '.join(excluded)} was reviewed as not applicable "
                               "and cannot support it."))

    dispositions = {item.obligation_id: item for item in bundle.obligation_dispositions}
    for obligation, mapped in sorted(by_obligation.items()):
        disposition = dispositions.get(obligation)
        # Evidence is reviewed only for a duty that applies: no review can pass for any other.
        if disposition is None or disposition.applicability != "applicable":
            continue
        methods = sorted(item.method for item in disposition.required_method_dispositions if item.outcome != "passed")
        if methods:
            steps.append(_step("review", obligation, mapped,
                               f"Review the evidence for {obligation}: {', '.join(methods)} not passed yet."))

    # An open requirement always has a step, even when its reason is not one of the kinds above.
    covered = set().union(*(step["requirements"] for step in steps))
    for requirement in requirements:
        if requirement.id not in covered:
            steps.append(_step("review", requirement.id, {requirement.id},
                               f"Resolve {requirement.id}: the report lists its open gaps."))

    unscreened = [item.family for item in bundle.family_screenings if item.applicability == "unresolved"]
    if unscreened:
        steps.append(_step("family", "", set(),
                           f"Screen {len(unscreened)} legal famil{'y' if len(unscreened) == 1 else 'ies'} (applicable or not applicable)."))

    steps.sort(key=lambda step: (-step["unblocks"], KINDS.index(step["kind"]), step["subject"]))
    return steps[:top]


def format_steps(steps: list[dict]) -> str:
    if not steps:
        return "No recorded step is open. That is not a compliance conclusion."
    lines = []
    for number, step in enumerate(steps, 1):
        unblocks = unblocks_text(step["unblocks"])
        lines.append(f"{number}. {step['action']} {unblocks[0].upper()}{unblocks[1:]}.")
        if step["command"]:
            lines.append(f"   {step['command']}")
    lines.append("Workflow guidance from the recorded run; not a compliance verdict.")
    return "\n".join(lines)


def latest_run(state: str | Path) -> Path | None:
    """Newest completed run: the run whose completion marker was written last, then the later name.

    A run directory's name is chosen by whoever starts the run, so it does not order runs; the
    marker, written last and once, does. None only when no completed run exists. Storage that
    cannot be read is `unsafe-path`, as `next --run` reports for the same directory, never a
    missing run and never an older run.
    """
    try:
        completed = []
        for item in Path(state).iterdir():
            if not item.name.startswith("run-") or not item.is_dir() or item.is_symlink():
                continue
            try:
                marker = os.stat(item / "complete.json", follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISREG(marker.st_mode):
                completed.append((marker.st_mtime_ns, item.name, item))
        if completed:
            return max(completed)[2]
    except FileNotFoundError:
        return None
    except OSError:
        raise RevalidationError("unsafe-path") from None
    return None
