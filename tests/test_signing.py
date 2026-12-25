"""Signed decisions, the citation guard and the MCP server: offline, with a real throwaway SSH key."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from eu_compliance_guard import citations, mcp_server, models as m, revalidation as r, signing
from eu_compliance_guard.__main__ import main

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/revalidation-synthetic.json"
OLD_DIGEST = "sha256:b89f4bb123cc3732e9560553b419757350e5bdab12f0f1f4a8bdc53dfd89f5a0"
ACT = ("FICTIONAL SOURCE — SYNTHETIC EXAMPLE ONLY\nArticle 1\nFictional review records\n"
       "The fictional controller shall retain a review record.\n"
       "Article 2\nFictional erasure\nThe fictional controller shall erase an account on request.\n")
CATALOGUE = {"target-example": {
    "Article 1": {"title": "Fictional review records", "text": "The fictional controller shall retain a review record."},
    "Article 2": {"title": "Fictional erasure", "text": "The fictional controller shall erase an account on request."}}}


def cli(*args, stdin: str | None = None):
    stdout = io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
        code = main([str(arg) for arg in args])
    return code, stdout.getvalue()


class Project(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="eucg-sign-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.root.chmod(0o700)
        (self.root / "revalidation-synthetic").mkdir()
        (self.root / "revalidation-synthetic/evidence.txt").write_bytes((FIXTURE.parent / "revalidation-synthetic/evidence.txt").read_bytes())
        (self.root / "revalidation-synthetic/source.txt").write_bytes(ACT.encode())
        self.raw = FIXTURE.read_text().replace("Fictional section 1", "Article 1").replace(OLD_DIGEST, m.content_digest(ACT.encode()))
        self.input = self.root / "declarations.json"
        self.input.write_text(self.raw)
        (self.root / "state").mkdir(mode=0o700)
        self.run = self.root / "state/run-1"
        r.run(self.input, self.run)


@unittest.skipUnless(shutil.which("ssh-keygen"), "ssh-keygen is required")
class SigningTests(Project):
    def setUp(self):
        super().setUp()
        self.key = self.root / "key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "fictional", "-f", str(self.key)], check=True)
        self.allowed = self.root / "allowed_signers"
        self.allowed.write_text("reviewer@example.invalid " + (self.root / "key.pub").read_text())
        self.assertEqual(cli("lock", "--input", self.input, "--run", self.run)[0], 0)

    def sign(self):
        return cli("sign", "--decision", "decision-example", "--input", self.input, "--key", self.key,
                   "--principal", "reviewer@example.invalid")

    def test_a_signed_decision_verifies_and_reports_what_changed_since(self):
        code, out = self.sign()
        self.assertEqual(code, 0, out)
        self.assertNotIn("No eu-law.lock", out)
        stored = json.loads((self.root / "signatures/decision-example.json").read_text())
        self.assertEqual(stored["payload"]["law"][0]["article"], "Article 1")
        self.assertTrue(stored["payload"]["law"][0]["digest"].startswith("sha256:"))
        self.assertEqual(stored["payload"]["evidence"][0]["id"], "evidence-example")
        code, out = cli("verify", "--input", self.input, "--allowed-signers", self.allowed)
        self.assertEqual(code, 0, out)
        self.assertIn("decision, law and evidence unchanged", out)
        # The decision's rationale changes: the signature stays valid but no longer covers it.
        self.input.write_text(self.raw.replace("Fictional reviewer", "Another fictional reviewer"))
        code, out = cli("verify", "--input", self.input, "--allowed-signers", self.allowed, "--json")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)[0]["signature"], "valid")
        self.assertEqual(json.loads(out)[0]["changed"], ["decision"])

    def test_signing_without_a_lock_says_no_article_text_is_pinned(self):
        (self.root / "eu-law.lock").unlink()
        code, out = self.sign()
        self.assertEqual(code, 0, out)
        self.assertIn("No eu-law.lock was found", out)
        stored = json.loads((self.root / "signatures/decision-example.json").read_text())
        self.assertIsNone(stored["payload"]["law"][0]["digest"])
        code, out = cli("verify", "--input", self.input, "--allowed-signers", self.allowed)
        self.assertEqual(code, 0, out)
        self.assertIn("decision and evidence unchanged, but the signature pins no article text", out)
        self.assertNotIn("decision, law and evidence unchanged", out)

    def test_a_change_in_the_law_or_evidence_or_a_removed_decision_is_reported(self):
        self.assertEqual(self.sign()[0], 0)
        lock = self.root / "eu-law.lock"
        locked = json.loads(lock.read_text())
        locked["entries"][0]["articles"][0]["digest"] = "sha256:" + "0" * 64
        lock.write_text(json.dumps(locked))
        code, out = cli("verify", "--input", self.input, "--allowed-signers", self.allowed, "--json")
        self.assertEqual((code, json.loads(out)[0]["changed"]), (1, ["law"]))
        self.assertEqual(cli("lock", "--input", self.input, "--run", self.run)[0], 0)
        data = json.loads(self.raw)
        data["evidence"][0]["evidence"]["digest"] = "sha256:" + "1" * 64
        self.input.write_text(json.dumps(data))
        code, out = cli("verify", "--input", self.input, "--allowed-signers", self.allowed, "--json")
        self.assertEqual((code, json.loads(out)[0]["changed"]), (1, ["evidence"]))
        data = json.loads(self.raw)
        data["applicability_decisions"] = []
        self.input.write_text(json.dumps(data))
        code, out = cli("verify", "--input", self.input, "--allowed-signers", self.allowed, "--json")
        self.assertEqual((code, json.loads(out)[0]["changed"]), (1, ["decision removed"]))

    def test_a_tampered_record_or_an_unknown_signer_is_invalid(self):
        self.assertEqual(self.sign()[0], 0)
        stranger = self.root / "allowed_other"
        stranger.write_text("someone@example.invalid " + (self.root / "key.pub").read_text())
        code, out = cli("verify", "--input", self.input, "--allowed-signers", stranger, "--json")
        self.assertEqual((code, json.loads(out)[0]["signature"]), (1, "invalid"))
        path = self.root / "signatures/decision-example.json"
        stored = json.loads(path.read_text())
        stored["payload"]["decision"]["applicability"] = "not_applicable"
        path.write_text(json.dumps(stored))
        code, out = cli("verify", "--input", self.input, "--allowed-signers", self.allowed, "--json")
        self.assertEqual((code, json.loads(out)[0]["signature"]), (1, "invalid"))
        # A file without the signed parts is listed as invalid; it used to fail the whole command.
        stored["payload"] = {"decision": {"id": "decision-example"}}
        path.write_text(json.dumps(stored))
        code, out = cli("verify", "--input", self.input, "--allowed-signers", self.allowed, "--json")
        self.assertEqual((code, json.loads(out)[0]["signature"]), (1, "invalid"))

    def test_a_signature_copied_to_another_decision_is_invalid_and_unsigned_decisions_are_listed(self):
        code, out = cli("verify", "--input", self.input, "--allowed-signers", self.allowed, "--json")
        self.assertEqual((code, json.loads(out)), (0, [{"decision": "decision-example", "signature": "missing", "changed": []}]))
        self.assertEqual(self.sign()[0], 0)
        folder = self.root / "signatures"
        (folder / "decision-other.json").write_bytes((folder / "decision-example.json").read_bytes())
        code, out = cli("verify", "--input", self.input, "--allowed-signers", self.allowed, "--json")
        results = {item["decision"]: item for item in json.loads(out)}
        self.assertEqual(code, 1)
        self.assertEqual(results["decision-example"]["signature"], "valid")
        self.assertEqual((results["decision-other"]["signature"], results["decision-other"]["changed"]),
                         ("invalid", ["file holds another decision"]))
        (folder / "decision-other.json").unlink()
        (folder / "decision-other.json").symlink_to(folder / "decision-example.json")
        results = {item["decision"]: item for item in json.loads(cli("verify", "--input", self.input, "--allowed-signers",
                                                                       self.allowed, "--json")[1])}
        self.assertEqual(results["decision-other"]["signature"], "invalid")

    def test_only_a_reviewed_decision_with_a_plain_principal_is_signed(self):
        self.assertEqual(cli("sign", "--decision", "missing", "--input", self.input, "--key", self.key,
                             "--principal", "reviewer@example.invalid")[0], 2)
        self.assertEqual(cli("sign", "--decision", "decision-example", "--input", self.input, "--key", self.key,
                             "--principal", "two words")[0], 2)
        self.assertFalse((self.root / "signatures").exists())

    def test_hostile_signature_files_are_reported_and_cannot_paint_the_terminal(self):
        self.assertEqual(self.sign()[0], 0)
        folder = self.root / "signatures"
        (folder / "\x1b[2Kdecision-x: signed by alice.json").write_text("{}")
        (folder / "deep.json").write_text("[" * 200_000)
        (folder / "surrogate.json").write_text('{"payload":{"decision":{"id":"surrogate"},"x":"\\ud800"},"principal":"p","signature":"s"}')
        stored = json.loads((folder / "decision-example.json").read_text())
        stored["principal"], stored["payload"]["decision"]["id"] = "a" * 200_000, "long"  # too long for a command line
        (folder / "long.json").write_text(json.dumps(stored))
        code, out = cli("verify", "--input", self.input, "--allowed-signers", self.allowed)
        self.assertEqual(code, 1, out)
        self.assertNotIn("\x1b", out)
        self.assertIn("- long: signature INVALID", out)
        self.assertIn("- '\\x1b[2Kdecision-x: signed by alice': signature INVALID", out)
        self.assertIn("- deep: signature INVALID", out)
        self.assertIn("- surrogate: signature INVALID", out)
        self.assertIn("- decision-example: signed by reviewer@example.invalid; decision, law and evidence unchanged", out)
        self.assertEqual(signing.shown("Zoë@example.invalid"), "Zoë@example.invalid")
        self.assertEqual(signing.shown("a\u202eb"), "'a\\u202eb'")
        with self.assertRaises(signing.SigningError):
            signing.check_principal("alice\x1b[2K")

    def test_a_signature_that_could_not_be_checked_is_an_error_not_invalid(self):
        self.assertEqual(self.sign()[0], 0)
        for signers in (self.root / "missing", self.root):
            code, out = cli("verify", "--input", self.input, "--allowed-signers", signers)
            self.assertEqual((code, out), (2, ""))
        with mock.patch("subprocess.run", side_effect=FileNotFoundError("ssh-keygen")):
            self.assertEqual(cli("verify", "--input", self.input, "--allowed-signers", self.allowed), (2, ""))


class CitationTests(Project):
    def test_citations_and_quotations_are_checked_against_the_cited_article(self):
        text = ('Article 1 requires that "the fictional controller shall retain a review record". '
                'Article 2 says “the fictional controller shall retain a  review\nrecord”. See Articles 2 and 9.')
        report = citations.check(text, CATALOGUE)
        self.assertEqual([(item["article"], item["ok"]) for item in report["citations"]],
                         [("Article 1", True), ("Article 2", True), ("Article 9", False)])
        self.assertEqual([(item["attributed_to"], item["ok"]) for item in report["quotations"]],
                         [("Article 1", True), ("Article 2", False)])
        self.assertIn("attributed to Article 2, but it is in target-example Article 1", citations.format_check(report))
        self.assertTrue(citations.check('Article 2: "erase an account on request".', CATALOGUE)["ok"])
        self.assertFalse(citations.check('Article 2: "erase every account at once".', CATALOGUE)["ok"])

    def test_cli_reads_the_latest_run_and_fails_on_a_wrong_citation(self):
        good, bad = self.root / "good.md", self.root / "bad.md"
        good.write_text('Article 1: "shall retain a review record".')
        bad.write_text("Article 7 applies.")
        self.assertEqual(cli("cite-check", good, "--input", self.input, "--run", self.run)[0], 0)
        code, out = cli("cite-check", bad, "--input", self.input, "--run", self.run)
        self.assertEqual(code, 1)
        self.assertIn("Article 7: NOT FOUND", out)


class ActBeforeCitationTests(unittest.TestCase):
    ACTS = {"gdpr": {"Article 5": {"title": "", "text": "personal data shall be processed lawfully"},
                     "Article 6": {"title": "", "text": "processing shall be lawful only if"},
                     "Article 17": {"title": "", "text": "the right to obtain from the controller the erasure"}},
            "aia": {"Article 5": {"title": "", "text": "the following AI practices shall be prohibited"},
                    "Article 105": {"title": "", "text": "fictional amendment"}}}
    NAMES = {"gdpr": [["gdpr"]], "aia": [["ai", "act"]]}

    def check(self, text):
        return citations.check(text, self.ACTS, self.NAMES)

    def test_an_act_named_only_for_contrast_is_not_the_citations_act(self):
        for text in ("Unlike the GDPR, Article 105 applies.", "In addition to the GDPR, Article 105 sets dates.",
                     'The AI Act is stricter. Unlike the GDPR, Article 5 says "the following AI practices shall be prohibited".'):
            self.assertTrue(self.check(text)["ok"], text)
        self.assertFalse(self.check("Under the GDPR, Article 105 applies.")["ok"])

    def test_a_later_citation_does_not_excuse_a_misattributed_quotation(self):
        for text in ('Article 6 GDPR gives it. It says "the right to obtain from the controller the erasure", unlike Article 17.',
                     'Article 6 GDPR. The regulation says "the right to obtain from the controller" and nothing in Article 17 changes.'):
            self.assertFalse(self.check(text)["ok"], text)
        self.assertTrue(self.check('"The right to obtain from the controller" is what Article 17 GDPR says.')["ok"])

    def test_ordinary_words_are_not_uk_provisions(self):
        for text in ("It took 10 s 20 times", "size S 38", "reg 4 of the pool"):
            self.assertEqual(self.check(text)["citations"], [], text)
        uk = {"dpa": {"Section 170": {"title": "", "text": "unlawful obtaining of personal data"}}}
        self.assertTrue(citations.check("See s 170.", uk)["ok"])
        self.assertFalse(citations.check("See s 171.", uk)["ok"])

    def test_the_gdpr_followed_by_its_instrument_word_is_still_the_gdpr(self):
        for text in ("GDPR Regulation, Article 6 applies.", "GDPR Regulation Article 6"):
            self.assertEqual([(item["act"], item["ok"]) for item in self.check(text)["citations"]], [("gdpr", True)], text)
        self.assertEqual(self.check("ePrivacy Regulation, Article 6")["citations"][0]["act"], citations.UNRECOGNISED)


class McpTests(Project):
    def serve(self, *messages) -> list[dict]:
        stdin = io.StringIO("".join(json.dumps(item) + "\n" for item in messages) + "not json\n")
        stdout = io.StringIO()
        original = mcp_server._latest
        mcp_server._latest = lambda declarations: (None, CATALOGUE)
        self.addCleanup(setattr, mcp_server, "_latest", original)
        self.assertEqual(mcp_server.serve(str(self.input), stdin, stdout), 0)
        return [json.loads(line) for line in stdout.getvalue().splitlines()]

    def test_initialize_list_and_call_tools(self):
        responses = self.serve(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "cite_check", "arguments": {"text": "Article 9 applies."}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "article_search", "arguments": {"query": "erase an account", "top": 1}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "article_search", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 6, "method": "unknown"})
        self.assertEqual([item.get("id") for item in responses], [1, 2, 3, 4, 5, 6, None])
        self.assertEqual(responses[0]["result"]["serverInfo"]["name"], "eu-compliance-guard")
        self.assertEqual([tool["name"] for tool in responses[1]["result"]["tools"]], ["cite_check", "article_search", "ground", "pr_check", "timeline", "next_steps"])
        self.assertFalse(responses[2]["result"]["structuredContent"]["ok"])
        self.assertIn("Not legal advice", responses[2]["result"]["content"][0]["text"])
        self.assertEqual(responses[3]["result"]["structuredContent"]["results"][0]["article"], "Article 2")
        self.assertTrue(responses[4]["result"]["isError"])
        self.assertEqual(responses[5]["error"]["code"], -32601)
        self.assertEqual(responses[6]["error"]["code"], -32700)

    def test_hostile_messages_get_an_error_and_never_stop_the_server(self):
        stdin = io.StringIO("[" * 100000 + "]" * 100000 + "\n"
                            '{"jsonrpc":"2.0","id":8,"method":"ping","params":{"a":"[[[[' + "[" * 100 + '"}}\n'
                            '{"jsonrpc":"2.0","id":NaN,"method":"ping"}\n'
                            '{"jsonrpc":"2.0","id":{"a":1},"method":"ping"}\n'
                            '{"jsonrpc":"2.0","id":true,"method":"ping"}\n'
                            '{"jsonrpc":"2.0","id":7,"method":"ping"}\n')
        stdout = io.StringIO()
        self.assertEqual(mcp_server.serve(str(self.input), stdin, stdout), 0)
        responses = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([(item["id"], item.get("error", {}).get("code")) for item in responses],
                         [(None, -32700), (8, None), (None, -32700), (None, -32600), (None, -32600), (7, None)])
        self.assertTrue(mcp_server._too_deep("[" * 65 + "]" * 65))
        self.assertFalse(mcp_server._too_deep("[" * 64 + "]" * 64))

    def test_the_server_process_is_utf8_in_any_locale_and_survives_broken_bytes_and_a_closed_pipe(self):
        def server(data: bytes, stdout=subprocess.PIPE):
            return subprocess.run([sys.executable, "-m", "eu_compliance_guard", "mcp", "--input", str(self.input)],
                                  input=data, stdout=stdout, stderr=subprocess.PIPE, timeout=60, check=False,
                                  cwd=FIXTURE.parents[1], env={**os.environ, "PYTHONIOENCODING": "ascii:strict"})
        done = server('{"jsonrpc":"2.0","id":"é","method":"ping"}\n'.encode()
                      + b'{"jsonrpc":"2.0","id":"\xff","method":"ping"}\n{"jsonrpc":"2.0","id":2,"method":"ping"}\n')
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertEqual([(item["id"], "error" in item) for item in map(json.loads, done.stdout.splitlines())],
                         [("é", False), (None, True), (2, False)])
        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as closed:
            done = server(b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n', stdout=closed)
        self.assertEqual((done.returncode, done.stderr), (2, b"eu-compliance-guard: io-failed: output failed\n"))

    def test_an_unknown_protocol_version_is_answered_with_a_supported_one(self):
        versions = ["2024-11-05", "2099-01-01", None, ["x"]]
        answers = self.serve(*({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": version}}
                               for version in versions))
        self.assertEqual([item["result"]["protocolVersion"] for item in answers[:4]],
                         ["2024-11-05", *[mcp_server.PROTOCOL] * 3])

    def test_text_too_long_to_check_is_refused_not_cut(self):
        text = "x " * (citations.MAX_TEXT // 2) + "Article 99 applies."
        with self.assertRaises(mcp_server.ToolError):
            mcp_server.call(str(self.input), "cite_check", {"text": text})
        long = self.root / "long.md"
        long.write_text(text)
        self.assertEqual(cli("cite-check", long, "--input", self.input, "--run", self.run), (2, ""))

    def test_tools_read_the_real_project_and_latest_run(self):
        import os
        from unittest import mock
        from eu_compliance_guard import authoring
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root / "xdg")}):
            r.run(self.input, authoring.state_dir(self.input) / "run-latest")
            declarations = str(self.input)
            text, report = mcp_server.call(declarations, "cite_check", {"text": 'Article 2: "erase an account on request".'})
            self.assertTrue(report["ok"], text)
            _, steps = mcp_server.call(declarations, "next_steps", {"top": 2})
            self.assertLessEqual(len(steps["steps"]), 2)
            _, grounded = mcp_server.call(declarations, "ground", {})
            self.assertIsInstance(grounded, dict)
            diff = ("diff --git a/app/signup.py b/app/signup.py\n--- a/app/signup.py\n+++ b/app/signup.py\n"
                    "@@ -1 +1,2 @@\n x = 1\n+analytics_cookie = set_tracking_cookie(user.email)\n")
            text, screened = mcp_server.call(declarations, "pr_check", {"diff": diff})
            self.assertIn("attention", screened)
            with self.assertRaises(mcp_server.ToolError):
                mcp_server.call(declarations, "pr_check", {"diff": "  "})


if __name__ == "__main__":
    unittest.main()
