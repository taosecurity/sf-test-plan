"""0.5.2: the leftovers of the 0.5.1 review (--log and a symbolic link, --log and the plan's zip: line, the raw
zip: path in check-build text)."""
import io
import os
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sftestplan import cli  # noqa: E402


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sf test plan ")
        self.d = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def path(self, name):
        return os.path.join(self.d, name)

    def write(self, name, text):
        with open(self.path(name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return self.path(name)

    def zip(self, name, files):
        with zipfile.ZipFile(self.path(name), "w", zipfile.ZIP_DEFLATED) as zf:
            for n, data in files.items():
                zf.writestr(zipfile.ZipInfo(n, (2026, 1, 1, 0, 0, 0)), data)
        return self.path(name)


class LogSymlink(Base):
    def test_log_that_is_a_symbolic_link_is_refused(self):
        plan = self.write("p.testplan.md", "# T\nrun: a\n\n## 1 G\n- [ ] one\n  log: x\n")
        log = self.path("run.log")
        real = cli._is_link
        with mock.patch.object(cli, "_is_link", side_effect=lambda p: p == log or real(p)):
            code, out, err = run("check", plan, "--log", log)
        self.assertEqual(code, 2)
        self.assertIn("is a symbolic link", err)
        self.assertFalse(os.path.exists(log))


class LogOverPlanZip(Base):
    def test_check_build_log_may_not_name_the_zip_from_the_plan(self):
        # The zip: line names a file with a harmless extension, so only the new guard can refuse it.
        tested = self.zip("tested.dat", {"A.txt": b"a"})
        built = self.zip("built.zip", {"A.txt": b"a"})
        plan = self.write("p.testplan.md", "# T\nrun: a\nzip: tested.dat\n\n## 1 G\n- [ ] one\n  log: x\n")
        before = open(tested, "rb").read()
        code, out, err = run("check-build", plan, "--built", built, "--log", tested)
        self.assertEqual(code, 2)
        self.assertIn("tested zip", err)
        self.assertEqual(open(tested, "rb").read(), before)


class ZipPathText(Base):
    def test_check_build_text_escapes_a_control_character_in_the_zip_path(self):
        built = self.zip("built.zip", {"A.txt": b"a"})
        plan = self.write("p.testplan.md", "# T\nrun: a\nzip: ta\x1b[2Jb.zip\n\n## 1 G\n- [ ] one\n  log: x\n")
        result = {"same": False, "problems": ["The built zip has A.txt, but the tested zip does not."],
                  "warnings": [], "entries": []}
        with mock.patch.object(cli.builds, "compare", return_value=result):
            code, out, err = run("check-build", plan, "--built", built)
        self.assertEqual(code, 1)
        self.assertNotIn("\x1b", out)
        self.assertIn("ta\\u001b[2Jb.zip", out)

    def test_check_build_error_escapes_a_missing_zip_path_from_the_plan(self):
        # No mock: the zip: line names a file that doesn't exist, so the refusal itself names the path.
        built = self.zip("built.zip", {"A.txt": b"a"})
        plan = self.write("p.testplan.md", "# T\nrun: a\nzip: ta\x1b[2Jb.zip\n\n## 1 G\n- [ ] one\n  log: x\n")
        code, out, err = run("check-build", plan, "--built", built, "--verbose")
        self.assertEqual(code, 2)
        self.assertIn("doesn't exist", err)
        self.assertNotIn("\x1b", out + err)
        self.assertIn("ta\\u001b[2Jb.zip", err)


class StreamColonLimit(unittest.TestCase):
    """The out-stream-colon known limit skips the shared case only off Windows; Windows runs it through the tool."""

    def test_known_limit_holds_only_off_windows(self):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import test_shared_cases as shared
        case = shared.Shared("known")
        with mock.patch.object(shared, "WINDOWS", True), redirect_stdout(io.StringIO()):
            self.assertFalse(case.known("out-stream-colon"))
            self.assertTrue(case.known("s-long-path-prefix"))
        with mock.patch.object(shared, "WINDOWS", False), redirect_stdout(io.StringIO()):
            self.assertTrue(case.known("out-stream-colon"))
