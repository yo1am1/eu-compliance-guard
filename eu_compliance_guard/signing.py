"""Signed decisions (2.0 bolt 018): a reviewer signs what they decided, against what text.

`sign` builds a canonical record of one applicability decision: the decision, its obligation,
the locked digests of the articles it cites, the digests of the evidence it relies on, and the
project's commit. It signs that record with the reviewer's own SSH key (`ssh-keygen -Y sign`,
Git's signing format) and stores it in `.eu-compliance-guard/signatures/`. `verify` checks each
signature against an allowed-signers file and says whether the signed record still matches the
current decision, law and evidence. Signing records accountability; it never makes a decision.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile

from . import articles, files, lawlock, models as m, revalidation as r
from .errors import CodedError

NAMESPACE = "eucg-decision"
FORMAT = "eucg-decision-v1"
TIMEOUT = 60
MAX_SIGNATURE_BYTES = 4 * 1024 * 1024


class SigningError(CodedError):
    pass


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _commit(root: Path) -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    value = done.stdout.strip()
    return value if done.returncode == 0 and len(value) in (40, 64) and value.isalnum() else None


def record(declarations: str | os.PathLike, decision_id: str, lock: m.LawLock | None) -> dict:
    """The canonical record a signature covers, built from the current files."""
    path = Path(declarations)
    declared = r.load_input(path)
    decision = next((item for item in declared.applicability_decisions if item.id == decision_id), None)
    if decision is None:
        raise SigningError("unknown-id")
    obligation = next((item for item in declared.obligations if item.id == decision.obligation.id), None)
    entries = {item.target_id: item for item in (lock.entries if lock else [])}
    law = []
    for pin in obligation.source_provisions if obligation else []:
        entry, key = entries.get(pin.source_target_id), articles.article_key(pin.locator)
        digest = next((item.digest for item in entry.articles if item.key == key), None) if entry else None
        law.append({"target": pin.source_target_id, "version": entry.version if entry else None,
                    "article": key, "digest": digest})
    evidence = {item.evidence.id: item.evidence.digest for item in declared.evidence}
    return {"format": FORMAT, "project_id": declared.project_id,
            "decision": decision.model_dump(mode="json"),
            "obligation": obligation.model_dump(mode="json") if obligation else None,
            "law": sorted(law, key=lambda item: (item["target"], item["article"] or "")),
            "evidence": [{"id": identity, "digest": evidence.get(identity)} for identity in sorted(decision.evidence_ids)],
            "commit": _commit(path.parent)}


def _signatures(declarations: Path) -> Path:
    return declarations.parent / "signatures"


def check_principal(principal: str) -> None:
    if not principal or not principal.isprintable() or any(char.isspace() for char in principal) or len(principal) > 256:
        raise SigningError("bad-principal")


def shown(name: str) -> str:
    """A name from a file someone else may have written, for a terminal: quoted and escaped when it holds
    a space, a control character or a text-direction mark, so it cannot repaint or imitate our output."""
    return name if name.isprintable() and " " not in name else ascii(name)


def ssh_sign(data: bytes, key: str, namespace: str) -> str:
    """An armored `ssh-keygen -Y sign` signature over the bytes, with the signer's own key."""
    with tempfile.TemporaryDirectory(prefix="eucg-sign-") as folder:
        message = Path(folder) / "message"
        message.write_bytes(data)
        try:
            done = subprocess.run(["ssh-keygen", "-Y", "sign", "-f", key, "-n", namespace, str(message)],
                                  capture_output=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            raise SigningError("signing-failed") from None
        signature = Path(str(message) + ".sig")
        if done.returncode != 0 or not signature.is_file():
            raise SigningError("signing-failed")
        return signature.read_text(encoding="ascii")


def ssh_verify(data: bytes, armored: str, allowed_signers: str, principal: str, namespace: str) -> bool:
    """False only when ssh-keygen refused the signature. An allowed-signers file that cannot be read, or an
    ssh-keygen that cannot run, is an error: it says nothing about the signature."""
    if os.path.isdir(allowed_signers) or not os.access(allowed_signers, os.R_OK):
        raise SigningError("io-failed")
    try:
        check_principal(principal)
    except SigningError:
        return False  # no name we ever sign with; one too long would stop ssh-keygen from starting at all
    with tempfile.TemporaryDirectory(prefix="eucg-verify-") as scratch:
        sig = Path(scratch) / "message.sig"
        try:
            sig.write_text(armored, encoding="ascii")
            done = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", allowed_signers, "-I", principal, "-n", namespace,
                                   "-s", str(sig)], input=data, capture_output=True, timeout=TIMEOUT)
        except ValueError:  # not ASCII armor, or a name that cannot be an argument
            return False
        except (OSError, subprocess.SubprocessError):
            raise SigningError("signing-failed") from None
        return done.returncode == 0


def sign(declarations: str | os.PathLike, decision_id: str, key: str, principal: str, lock_path: str | None = None) -> Path:
    path = Path(declarations)
    lock = lawlock.read(lock_path or path.parent / lawlock.LOCK_NAME) if (lock_path or (path.parent / lawlock.LOCK_NAME).exists()) else None
    payload = record(path, decision_id, lock)
    decision = payload["decision"]
    if decision["applicability"] == "unresolved" or not decision["reviewer"]:
        raise SigningError("unreviewed-decision")  # only a decision a named reviewer recorded is signed
    check_principal(principal)
    armored = ssh_sign(_canonical(payload), key, NAMESPACE)
    folder = _signatures(path)
    folder.mkdir(mode=0o755, exist_ok=True)
    if folder.is_symlink():
        raise SigningError("unsafe-path")
    stored = {"format": FORMAT, "principal": principal, "payload": payload, "signature": armored}
    return files.write_bytes(folder / f"{decision_id}.json",
                               (json.dumps(stored, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"))


def verify(declarations: str | os.PathLike, allowed_signers: str, lock_path: str | None = None) -> list[dict]:
    path = Path(declarations)
    lock_file = Path(lock_path) if lock_path else path.parent / lawlock.LOCK_NAME
    lock = lawlock.read(lock_file) if lock_file.exists() else None
    results = []
    folder = _signatures(path)
    for file in sorted(folder.glob("*.json")) if folder.is_dir() and not folder.is_symlink() else []:
        try:
            with r._parent(file) as (fd, name):
                raw = r._read_file(fd, name, limit=MAX_SIGNATURE_BYTES, retain=True)
            if raw.content is None:
                raise OSError("not a regular file")
            stored = json.loads(raw.content.decode("utf-8"))
            payload, principal, armored = stored["payload"], stored["principal"], stored["signature"]
            decision_id, signed_bytes = payload["decision"]["id"], _canonical(payload)
        except (OSError, ValueError, KeyError, TypeError, RecursionError, r.RevalidationError):
            results.append({"decision": file.stem, "signature": "invalid", "changed": ["unreadable signature file"]})
            continue
        if decision_id != file.stem:
            # A valid signature copied over another decision's file must not stand in for it.
            results.append({"decision": file.stem, "signature": "invalid", "changed": ["file holds another decision"]})
            continue
        valid = isinstance(principal, str) and isinstance(armored, str) and \
            ssh_verify(signed_bytes, armored, allowed_signers, principal, NAMESPACE)
        try:
            current = record(path, decision_id, lock)
            changed = [part for part in ("decision", "obligation", "law", "evidence") if current[part] != payload.get(part)]
        except SigningError:
            changed = ["decision removed"]
        law = payload.get("law") if isinstance(payload.get("law"), list) else []
        pinned = all(isinstance(item, dict) and item.get("digest") for item in law)
        results.append({"decision": decision_id, "principal": principal, "signature": "valid" if valid else "invalid",
                        "commit": payload.get("commit"), "changed": changed, "law_pinned": pinned})
    # A reviewed decision with no signature file is listed, so a missing signature is never silent.
    signed = {item["decision"] for item in results}
    for decision in r.load_input(path).applicability_decisions:
        if decision.reviewer and decision.applicability != "unresolved" and decision.id not in signed:
            results.append({"decision": decision.id, "signature": "missing", "changed": []})
    return sorted(results, key=lambda item: item["decision"])


def format_verify(results: list[dict]) -> str:
    if not results:
        return "No signed decisions."
    lines = []
    for item in results:
        if item["signature"] == "missing":
            lines.append(f"- {shown(item['decision'])}: reviewed but not signed")
        elif item["signature"] != "valid":
            lines.append(f"- {shown(item['decision'])}: signature INVALID for this allowed-signers file" +
                         (f" ({', '.join(item['changed'])})" if item.get("changed") else ""))
        elif item["changed"]:
            lines.append(f"- {shown(item['decision'])}: signed by {shown(item['principal'])}, but since then changed: {', '.join(item['changed'])}"
                         " — review and sign again")
        elif not item.get("law_pinned", True):
            lines.append(f"- {shown(item['decision'])}: signed by {shown(item['principal'])}; decision and evidence unchanged, but the "
                         "signature pins no article text (signed without eu-law.lock): run lock and sign again")
        else:
            lines.append(f"- {shown(item['decision'])}: signed by {shown(item['principal'])}; decision, law and evidence unchanged")
    lines.append("A signature shows who recorded a decision against which text; it is not a compliance verdict.")
    return "\n".join(lines)
