"""Law lockfile and change impact (2.0 bolt 017).

`lock` records, from a verified run's retained official text, each act's version, source digest
and a digest per article, in `.eu-compliance-guard/eu-law.lock`. `impact` rebuilds that record
from a newer run and lists the articles that changed, then the obligations, decisions and
requirements that cite them: exactly those need review again. A digest that differs while the
source bytes are the same is no law change: another version of the tool read the text differently
(up to 2.6.1 an article was cut at 20,000 characters). Nothing is reopened or decided here; the
lock is evidence of what text a review saw. Offline, deterministic.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import articles, files, jurisdictions, models as m, revalidation as r

LOCK_NAME = "eu-law.lock"


def build(run_dir: str | os.PathLike) -> m.LawLock:
    from .view import catalogue, verify_run
    contents: dict[str, bytes] = {}
    bundle = verify_run(run_dir, contents)
    acts = catalogue(bundle, contents)
    targets = {item.id: item for item in bundle.declarations.source_targets}
    # The copies each act's text may come from, in the order `catalogue` reads them.
    copies: dict[str, list[tuple[str, str]]] = {}
    for attempt in bundle.source_attempts:
        if attempt.retrieved_source and attempt.retrieval.artifact_path in contents and attempt.retrieval.media_type:
            copies.setdefault(attempt.source_target_id, []).append((attempt.retrieval.artifact_path, attempt.retrieval.media_type))
    for selected in bundle.declarations.sources:
        path = "sources/" + selected.source.content_digest.removeprefix("sha256:") + ".bin"
        if path in contents:
            copies.setdefault(selected.target_id, []).append((path, selected.media_type))

    def source_digest(target_id: str) -> str:
        """The digest of the copy whose articles are locked: a retained PDF, say, has none."""
        found = copies[target_id]
        path = found[0][0] if len(found) == 1 else next(path for path, media_type in found if articles.parse(contents[path], media_type))
        return m.content_digest(contents[path])

    entries = []
    for target_id in sorted(acts):
        target = targets.get(target_id)
        version = jurisdictions.version(target.intended_identifier, target.intended_url) if target else None
        entries.append(m.LawLockEntry(
            target_id=target_id, version=(version["id"] + ("@" + version["date"] if version["jurisdiction"] == "UK" and version["date"] else ""))
            if version else None, source_digest=source_digest(target_id),
            articles=[m.LawLockArticle(key=key, digest=m.content_digest(f"{item['title']}\n{item['text']}".encode("utf-8")))
                      for key, item in sorted(acts[target_id].items())]))
    return m.LawLock(schema_version=1, lock_version=1, project_id=bundle.project_id, run_id=bundle.run.id, entries=entries)


def to_bytes(lock: m.LawLock) -> bytes:
    return (json.dumps(lock.model_dump(mode="json"), indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")


def write(lock: m.LawLock, path: str | os.PathLike) -> Path:
    """Atomically create or replace the lockfile, never through a link."""
    return files.write_bytes(path, to_bytes(lock))


def read(path: str | os.PathLike) -> m.LawLock:
    with r._parent(path) as (fd, name):
        raw = r._read_file(fd, name, limit=m.MAX_REQUEST_BYTES, retain=True)
    if raw.content is None:
        raise r.RevalidationError("io-failed")
    return m.parse_record(m.LawLock, raw.content)


def impact(old: m.LawLock, new: m.LawLock, declared: m.RevalidationInput) -> dict:
    """Articles that changed between two locks, and the declared records that cite them."""
    if old.project_id != new.project_id:
        raise r.RevalidationError("wrong-project")
    before = {item.target_id: item for item in old.entries}
    after = {item.target_id: item for item in new.entries}
    changes, reread = [], []
    touched: dict[str, set[str]] = {}
    keys: dict[str, set[str]] = {}
    # A locked act whose text the newer run did not retain cannot be compared: that is no law change.
    unchecked = sorted(set(before) - set(after))
    for target_id in sorted(set(after)):
        a = {x.key: x.digest for x in before[target_id].articles} if target_id in before else {}
        b = {x.key: x.digest for x in after[target_id].articles}
        changed = sorted(key for key in set(a) & set(b) if a[key] != b[key])
        if changed and before[target_id].source_digest == after[target_id].source_digest:
            reread.append({"target": target_id, "articles": changed})
            changed = []
        added, removed = sorted(set(b) - set(a)), sorted(set(a) - set(b))
        version = (before[target_id].version if target_id in before else None, after[target_id].version)
        if changed or added or removed or version[0] != version[1]:
            changes.append({"target": target_id, "version_before": version[0], "version_after": version[1],
                            "changed": changed, "added": added, "removed": removed})
        keys[target_id] = set(a) | set(b)
        touched[target_id] = set(changed) | set(removed)
    obligations = []
    for obligation in declared.obligations:
        cited = sorted({f"{pin.source_target_id} {articles.article_key(pin.locator)}" for pin in obligation.source_provisions
                        if articles.article_key(pin.locator) in touched.get(pin.source_target_id, set())})
        if cited:
            obligations.append({"obligation": obligation.id, "cites": cited})
    not_compared = sorted(obligation.id for obligation in declared.obligations
                          if any(pin.source_target_id in unchecked for pin in obligation.source_provisions))
    # A pin that names no locked provision (an annex, a recital, a mistyped number) has no digest to compare.
    pins = sorted({(obligation.id, pin.source_target_id, pin.locator) for obligation in declared.obligations
                   for pin in obligation.source_provisions if pin.source_target_id in after
                   and articles.article_key(pin.locator) not in keys[pin.source_target_id]})
    affected = {item["obligation"] for item in obligations}
    decisions = sorted(item.id for item in declared.applicability_decisions if item.obligation.id in affected)
    requirements = sorted(item.id for item in declared.requirements if any(ref.id in affected for ref in item.obligation_refs))
    return {"lock_run": old.run_id, "new_run": new.run_id, "changes": changes, "obligations": obligations,
            "decisions_to_review": decisions, "requirements_to_review": requirements,
            "not_retained": unchecked, "obligations_not_compared": not_compared,
            "read_differently": reread,
            "pins_not_compared": [{"obligation": o, "target": t, "locator": locator} for o, t, locator in pins]}


def format_impact(report: dict) -> str:
    unchecked = []
    if report["not_retained"]:
        unchecked.append(f"Not compared: the newer run has no article text of {', '.join(report['not_retained'])}"
                         + (f"; obligations citing it ({', '.join(report['obligations_not_compared'])}) were not checked."
                            if report["obligations_not_compared"] else "."))
    if report["pins_not_compared"]:
        unchecked.append("Not compared, because the lock holds only articles, sections and regulations found in the text: "
                         + "; ".join(f"{pin['target']} {pin['locator']} (obligation {pin['obligation']})"
                                     for pin in report["pins_not_compared"]) + ". Check these against the source yourself.")
    if report["read_differently"]:
        unchecked.append("Same source file, read differently by this version of the tool: "
                         + "; ".join(f"{item['target']} {', '.join(item['articles'])}" for item in report["read_differently"])
                         + ". The text did not change; run `lock` again to record it as read now.")
    if not report["changes"]:
        return "\n".join([f"No locked article changed between {report['lock_run']} and {report['new_run']}.", *unchecked])
    lines = [f"Law changes since the lock ({report['lock_run']} → {report['new_run']}):"]
    for item in report["changes"]:
        version = (f" (version {item['version_before'] or 'not recorded'} → {item['version_after'] or 'not recorded'})"
                   if item["version_before"] != item["version_after"] else "")
        parts = [f"changed {', '.join(item['changed'])}" if item["changed"] else "",
                 f"added {', '.join(item['added'])}" if item["added"] else "",
                 f"removed {', '.join(item['removed'])}" if item["removed"] else ""]
        lines.append(f"- {item['target']}{version}: " + ("; ".join(part for part in parts if part) or "same articles"))
    if report["obligations"]:
        lines.append("Review again (they cite a changed or removed article):")
        lines += [f"- obligation {item['obligation']} ({', '.join(item['cites'])})" for item in report["obligations"]]
        if report["decisions_to_review"]:
            lines.append(f"- applicability decisions: {', '.join(report['decisions_to_review'])}")
        if report["requirements_to_review"]:
            lines.append(f"- requirements: {', '.join(report['requirements_to_review'])}")
    else:
        lines.append("No declared obligation cites a changed or removed article.")
    lines += unchecked
    lines.append("Nothing was reopened or decided; a reviewer re-reads the changed text and records the outcome.")
    return "\n".join(lines)
