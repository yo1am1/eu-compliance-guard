"""Project files: a replaced file keeps the privacy its owner gave it, and concurrent commands lose no write."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from eu_compliance_guard import files, revalidation as r, seal
from eu_compliance_guard.__main__ import main

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/revalidation-synthetic.json"


class WriteBytesTests(unittest.TestCase):
    def test_a_replaced_file_never_gains_permission_bits(self):
        with tempfile.TemporaryDirectory(prefix="eucg-files-") as folder:
            previous = os.umask(0o022)
            self.addCleanup(os.umask, previous)
            path = Path(folder) / "ropa.md"
            files.write_bytes(path, b"first")
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)
            path.chmod(0o600)  # the owner makes an export private, then exports again
            files.write_bytes(path, b"second")
            self.assertEqual((path.read_bytes(), path.stat().st_mode & 0o777), (b"second", 0o600))
            path.chmod(0o666)
            files.write_bytes(path, b"third", mode=0o600)  # and a private kind of file is never widened either
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(os.listdir(folder), ["ropa.md"])


class ConcurrentCommandTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="eucg-files-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.root.chmod(0o700)
        shutil.copytree(FIXTURE.parent / "revalidation-synthetic", self.root / "revalidation-synthetic")
        self.input = self.root / "declarations.json"
        self.input.write_bytes(FIXTURE.read_bytes())

    def together(self, *calls):
        """Run the calls at once, each pausing between its read and its write, so an unlocked pair overlaps."""
        swap, failures = files._swap_in, []

        def slow(*args, **kwargs):
            threading.Event().wait(0.2)
            swap(*args, **kwargs)

        def attempt(call):
            try:
                call()
            except Exception as error:
                failures.append(error)
        with mock.patch.object(files, "_swap_in", slow):
            threads = [threading.Thread(target=attempt, args=(call,)) for call in calls]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(failures, [])

    def test_two_runs_sealed_at_once_are_both_in_the_log(self):
        runs = [self.root / "run-1", self.root / "run-2"]
        for run in runs:
            r.run(self.input, run)
        self.together(*(lambda run=run: seal.seal(self.input, run) for run in runs))
        report = seal.check(self.input, self.root)
        self.assertEqual((len(report["entries"]), report["unsealed"], report["ok"]), (2, [], True))

    def test_two_mappings_accepted_at_once_are_both_declared(self):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.together(*(lambda n=n: main(["accept", f"requirement-unmapped=target-example:Article {n}",
                                              "--input", str(self.input)]) for n in (3, 4)))
        declared = {item["id"] for item in json.loads(self.input.read_text())["obligations"]}
        self.assertLessEqual({"obligation-target-example-article-3", "obligation-target-example-article-4"}, declared)

    def test_a_folder_that_cannot_be_opened_keeps_its_fixed_code(self):
        (self.root / "link").symlink_to(self.root)
        for path, code in ((self.root / "missing/x.json", "io-failed"), (self.root / "link/x.json", "unsafe-path")):
            with self.assertRaises(r.RevalidationError) as raised, files.locked(path):
                pass
            self.assertEqual(raised.exception.code, code)


if __name__ == "__main__":
    unittest.main()
