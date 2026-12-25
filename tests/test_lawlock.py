"""Law lockfile and change impact: offline, deterministic, from runs' retained official text."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from eu_compliance_guard import lawlock, models as m, revalidation as r
from eu_compliance_guard.__main__ import main

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/revalidation-synthetic.json"
OLD_DIGEST = "sha256:b89f4bb123cc3732e9560553b419757350e5bdab12f0f1f4a8bdc53dfd89f5a0"


def act(article_1: str) -> bytes:
    return ("FICTIONAL SOURCE — SYNTHETIC EXAMPLE ONLY\nArticle 1\nFictional review records\n" + article_1 + "\n"
            "Article 2\nFictional erasure\nThe fictional controller shall erase an account on request.\n").encode()


class LawLockTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="eucg-lock-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.root.chmod(0o700)
        (self.root / "revalidation-synthetic").mkdir()
        (self.root / "revalidation-synthetic/evidence.txt").write_bytes((FIXTURE.parent / "revalidation-synthetic/evidence.txt").read_bytes())
        self.input = self.root / "declarations.json"
        (self.root / "state").mkdir(mode=0o700)

    def run_with(self, text: bytes, name: str) -> Path:
        (self.root / "revalidation-synthetic/source.txt").write_bytes(text)
        raw = FIXTURE.read_text().replace("Fictional section 1", "Article 1").replace(OLD_DIGEST, m.content_digest(text))
        self.input.write_text(raw)
        r.run(self.input, self.root / "state" / name)
        return self.root / "state" / name

    def cli(self, *args):
        stdout = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
            code = main([str(arg) for arg in args])
        return code, stdout.getvalue()

    def test_lock_records_versions_and_article_digests_deterministically(self):
        run = self.run_with(act("The fictional controller shall retain a review record."), "run-1")
        lock = lawlock.build(run)
        self.assertEqual([item.target_id for item in lock.entries], ["target-example"])
        self.assertEqual([item.key for item in lock.entries[0].articles], ["Article 1", "Article 2"])
        self.assertEqual(lawlock.to_bytes(lawlock.build(run)), lawlock.to_bytes(lock))
        code, out = self.cli("lock", "--input", self.input, "--run", run)
        self.assertEqual(code, 0)
        self.assertIn("2 provision(s) locked", out)
        path = self.root / "eu-law.lock"
        self.assertEqual(lawlock.read(path), lock)
        self.assertEqual(path.read_bytes(), lawlock.to_bytes(lock))

    def test_impact_lists_changed_articles_and_only_the_records_citing_them(self):
        first = self.run_with(act("The fictional controller shall retain a review record."), "run-1")
        self.assertEqual(self.cli("lock", "--input", self.input, "--run", first)[0], 0)
        same = self.run_with(act("The fictional controller shall retain a review record."), "run-2")
        code, out = self.cli("impact", "--input", self.input, "--run", same, "--strict")
        self.assertEqual(code, 0)
        self.assertIn("No locked article changed", out)
        changed = self.run_with(act("The fictional controller shall retain a review record for five years."), "run-3")
        code, out = self.cli("impact", "--input", self.input, "--run", changed, "--json", "--strict")
        self.assertEqual(code, 1)
        report = json.loads(out)
        self.assertEqual(report["changes"], [{"target": "target-example", "version_before": None, "version_after": None,
                                              "changed": ["Article 1"], "added": [], "removed": []}])
        self.assertEqual([item["obligation"] for item in report["obligations"]], ["obligation-example", "obligation-unmapped"])
        self.assertIn("requirement-example", report["requirements_to_review"])
        self.assertTrue(report["decisions_to_review"])
        text = lawlock.format_impact(report)
        self.assertIn("changed Article 1", text)
        self.assertIn("Nothing was reopened or decided", text)

    def test_text_the_newer_run_did_not_retain_is_not_compared_and_other_projects_are_refused(self):
        first = self.run_with(act("The fictional controller shall retain a review record."), "run-1")
        lock = lawlock.build(first)
        empty = lock.model_copy(update={"entries": [], "run_id": "run-later"})
        report = lawlock.impact(lock, empty, r.load_input(self.input))
        self.assertEqual((report["changes"], report["obligations"]), ([], []))
        self.assertEqual(report["not_retained"], ["target-example"])
        self.assertEqual(report["obligations_not_compared"], ["obligation-example", "obligation-unmapped"])
        self.assertIn("Not compared", lawlock.format_impact(report))
        other = lock.model_copy(update={"project_id": "another-project"})
        with self.assertRaises(r.RevalidationError):
            lawlock.impact(lock, other, r.load_input(self.input))

    def test_a_removed_article_reopens_its_citers_and_a_new_version_is_reported(self):
        first = self.run_with(act("The fictional controller shall retain a review record."), "run-1")
        lock = lawlock.build(first)
        entry = lock.entries[0]
        without_1 = lock.model_copy(update={"run_id": "run-later", "entries": [entry.model_copy(update={
            "articles": [item for item in entry.articles if item.key != "Article 1"]})]})
        report = lawlock.impact(lock, without_1, r.load_input(self.input))
        self.assertEqual(report["changes"][0]["removed"], ["Article 1"])
        self.assertEqual([item["obligation"] for item in report["obligations"]], ["obligation-example", "obligation-unmapped"])
        self.assertIn("removed Article 1", lawlock.format_impact(report))
        # Same articles, new version: a change to show, but no article to reopen.
        newer = lock.model_copy(update={"run_id": "run-later", "entries": [entry.model_copy(update={"version": "v2"})]})
        report = lawlock.impact(lock, newer, r.load_input(self.input))
        self.assertEqual(report["changes"], [{"target": "target-example", "version_before": None, "version_after": "v2",
                                              "changed": [], "added": [], "removed": []}])
        self.assertEqual(report["obligations"], [])
        self.assertIn("(version not recorded → v2): same articles", lawlock.format_impact(report))

    def test_a_change_far_into_a_long_article_is_found(self):
        long = " ".join(f"({n}) the fictional controller shall keep fictional record {n};" for n in range(1000))
        self.assertGreater(len(long), 40000)
        lock = lawlock.build(self.run_with(act(long + " final words."), "run-1"))
        newer = lawlock.build(self.run_with(act(long + " changed final words."), "run-2"))
        report = lawlock.impact(lock, newer, r.load_input(self.input))
        self.assertEqual(report["changes"][0]["changed"], ["Article 1"])
        self.assertEqual([item["obligation"] for item in report["obligations"]], ["obligation-example", "obligation-unmapped"])

    def test_a_2_6_1_lock_is_readable_and_its_cut_article_is_no_law_change(self):
        long = " ".join(f"({n}) the fictional controller shall keep fictional record {n};" for n in range(1000))
        new = lawlock.build(self.run_with(act(long), "run-1"))
        # 2.6.1 digested the title and the first 20,000 characters; the short Article 2 is digested as before.
        title = "Fictional review records"
        (first, second), entry = new.entries[0].articles, new.entries[0]
        self.assertEqual(second.digest, m.content_digest(
            b"Fictional erasure\nThe fictional controller shall erase an account on request."))
        path = self.root / "eu-law.lock"
        path.write_text(json.dumps({"schema_version": 1, "lock_version": 1, "project_id": new.project_id, "run_id": "run-0", "entries": [
            {"target_id": entry.target_id, "version": None, "source_digest": entry.source_digest, "articles": [
                {"key": "Article 1", "digest": m.content_digest(f"{title}\n{long[:20000]}".encode())},
                {"key": "Article 2", "digest": second.digest}]}]}))
        report = lawlock.impact(lawlock.read(path), new, r.load_input(self.input))
        self.assertEqual((report["changes"], report["obligations"]), ([], []))
        self.assertEqual(report["read_differently"], [{"target": "target-example", "articles": ["Article 1"]}])
        text = lawlock.format_impact(report)
        self.assertIn("No locked article changed", text)
        self.assertIn("read differently by this version of the tool: target-example Article 1", text)

    def test_a_pin_the_lock_cannot_hold_is_reported_as_not_compared(self):
        lock = lawlock.build(self.run_with(act("Text."), "run-1"))
        self.input.write_text(self.input.read_text().replace("Article 1", "Annex III"))
        report = lawlock.impact(lock, lock, r.load_input(self.input))
        self.assertIn({"obligation": "obligation-example", "target": "target-example", "locator": "Annex III"},
                      report["pins_not_compared"])
        self.assertIn("target-example Annex III (obligation obligation-example)", lawlock.format_impact(report))

    def test_the_locked_source_digest_is_of_the_copy_the_articles_came_from(self):
        text = act("Text.")
        run = self.run_with(text, "run-1")
        from unittest import mock
        from eu_compliance_guard import view
        real = view.verify_run

        def with_a_pdf_attempt(run_dir, contents):
            bundle = real(run_dir, contents)
            contents["sources/pdf.bin"] = b"%PDF-1.7 fictional"
            attempt = mock.Mock(source_target_id="target-example", retrieved_source=True)
            attempt.retrieval = mock.Mock(artifact_path="sources/pdf.bin", media_type="application/pdf")
            return mock.Mock(wraps=bundle, declarations=bundle.declarations, source_attempts=[attempt],
                             project_id=bundle.project_id, run=bundle.run)

        with mock.patch.object(view, "verify_run", with_a_pdf_attempt):
            self.assertEqual(lawlock.build(run).entries[0].source_digest, m.content_digest(text))

    def test_a_missing_lock_or_a_linked_lockfile_fails_safely(self):
        run = self.run_with(act("Text."), "run-1")
        code, _ = self.cli("impact", "--input", self.input, "--run", run)
        self.assertEqual(code, 2)
        target = self.root / "elsewhere.lock"
        target.write_text("keep")
        (self.root / "eu-law.lock").symlink_to(target)
        code, _ = self.cli("lock", "--input", self.input, "--run", run)
        self.assertEqual(code, 2)
        self.assertEqual(target.read_text(), "keep")


if __name__ == "__main__":
    unittest.main()
