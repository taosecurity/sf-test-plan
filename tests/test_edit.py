"""`edit`: insert a group and change smoke marks, keeping every other byte."""
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sftestplan import cli  # noqa: E402

PLAN = [
    "# Lamp test plan", "run: lamp-0.1.0", "",
    "## 1 Load", "",
    "- [ ] Start a game.", "  Expect: no error.", "  smoke: yes",
    "- [ ] Open the menu.", "  Expect: a Lamp entry.", "  log: loaded",
    "## 3 Save", "",
    "- [ ] Save and load.", "  smoke: no",
    "",
    "## Log checks", "",
    "- [ ] No lamp errors.",
]
GROUP = ["## 2 Lamp", "", "- [ ] Place a lamp.", "  Expect: light."]


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class EditTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.plan = os.path.join(self.dir, "Lamp.testplan.md")
        self.group = self.file("group.md", "\n".join(GROUP) + "\n")

    def file(self, name, text):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(text.encode("utf-8"))
        return path

    def write(self, lines=PLAN, eol="\n", bom="", last=True):
        self.file("Lamp.testplan.md", bom + eol.join(lines) + (eol if last else ""))

    def read(self):
        with open(self.plan, "rb") as f:
            return f.read().decode("utf-8")

    def insert(self, before, *more):
        return run("edit", "insert", self.plan, self.group, "--before", before, *more)

    def smoke(self, *more):
        return run("edit", "smoke", self.plan, *more)

    def test_dry_run_prints_the_change_and_writes_nothing(self):
        self.write()
        before = self.read()
        code, out, _ = self.insert("3 Save")
        self.assertEqual(code, 0, out)
        self.assertIn("+## 2 Lamp", out)
        self.assertIn("Dry run", out)
        self.assertEqual(self.read(), before)

    def test_insert_adds_only_the_group_in_each_line_ending_and_bom(self):
        for eol in ("\n", "\r\n", "\r"):
            for bom in ("", "﻿"):
                for last in (True, False):
                    self.write(eol=eol, bom=bom, last=last)
                    code, out, err = self.insert("## 3 Save", "--write")
                    self.assertEqual(code, 0, out + err)
                    at = PLAN.index("## 3 Save")
                    want = PLAN[:at] + [""] + GROUP + [""] + PLAN[at:]
                    self.assertEqual(self.read(), bom + eol.join(want) + (eol if last else ""), repr((eol, bom, last)))

    def test_insert_before_log_checks_and_by_group_number(self):
        for before, heading in (("log checks", "## Log checks"), ("3", "## 3 Save")):
            self.write()
            code, out, err = self.insert(before, "--write")
            self.assertEqual(code, 0, out + err)
            text = self.read()
            self.assertLess(text.index("## 2 Lamp"), text.index(heading))

    def test_insert_refuses_unknown_heading_and_a_heading_in_a_comment(self):
        self.write(PLAN + ["<!--", "## 9 Old", "-->"])
        for before in ("4", "9 Old"):
            code, _, err = self.insert(before, "--write")
            self.assertEqual(code, 2)
            self.assertIn("no heading", err)

    def test_insert_refuses_a_heading_on_the_line_where_a_comment_ends(self):
        self.write(PLAN + ["<!-- old notes", "-->## 9 Late", "- [ ] Look."])
        before = self.read()
        code, _, err = self.insert("9", "--write")
        self.assertEqual(code, 2)
        self.assertIn("a comment ends on the line of this heading", err)
        self.assertEqual(self.read(), before)

    def test_insert_sees_a_comment_that_holds_an_old_heading(self):
        self.write(PLAN + ["<!-- old notes", "## 8 Old -->## 9 Late", "- [ ] Look."])
        before = self.read()
        code, _, err = self.insert("9", "--write")
        self.assertEqual(code, 2)
        self.assertIn("a comment ends on the line of this heading", err)
        self.assertEqual(self.read(), before)

    def test_insert_with_a_used_number_fails_check(self):
        self.write()
        before = self.read()
        self.group = self.file("g.md", "## 1 Again\n- [ ] Again.\n")
        code, out, _ = self.insert("3", "--write")
        self.assertEqual(code, 1)
        self.assertIn("dup-group", out)
        self.assertEqual(self.read(), before)

    def test_insert_refuses_a_group_file_that_isnt_one_group(self):
        self.write()
        for text in ("- [ ] Loose.\n## 2 Lamp\n", "## 2 A\n- [ ] a.\n## 4 B\n- [ ] b.\n", "",
                     "## Log checks\n- [ ] a.\n", "## 2 A\n- [ ] a.\n<!-- open\n"):
            self.group = self.file("g.md", text)
            code, _, err = self.insert("3", "--write")
            self.assertEqual(code, 2, text)
            self.assertIn("g.md", err)

    def test_recorded_step_is_never_taken_and_results_are_kept(self):
        self.write()
        rows = json.dumps({"format": "sf-test-plan-results/1", "rows": [{"notes": "1.1 pass: ok; 2.1 fail: dark"}]})
        results = self.file("Lamp.testplan.results.json", rows)
        before = self.read()
        code, _, err = self.insert("3", "--write")
        self.assertEqual(code, 2)
        self.assertIn("2.1", err)
        self.assertEqual(self.read(), before)
        self.group = self.file("g.md", "## 4 Lamp\n- [ ] Place a lamp.\n")
        code, out, err = self.insert("3", "--write")
        self.assertEqual(code, 0, out + err)
        with open(results, "rb") as f:
            self.assertEqual(f.read().decode("utf-8"), rows)

    def test_a_result_of_another_run_does_not_block_the_number(self):
        for row, code in (({"run": "lamp-0.0.9"}, 0), ({"run": "lamp-0.1.0"}, 2), ({}, 2)):
            self.write()
            rows = [{**row, "notes": "2.1 fail: dark"}]
            self.file("Lamp.testplan.results.json", json.dumps({"format": "sf-test-plan-results/1", "rows": rows}))
            got, out, err = self.insert("3", "--write")
            self.assertEqual(got, code, f"{row}: {out}{err}")

    def test_smoke_add_and_remove_change_only_those_lines(self):
        for eol in ("\n", "\r\n"):
            for last in (True, False):
                self.write(eol=eol, last=last)
                code, out, err = self.smoke("--add", "1.2,3.1", "--remove", "1.1", "--write")
                self.assertEqual(code, 0, out + err)
                want = list(PLAN)
                want[want.index("  smoke: no")] = "  smoke: yes"
                want.insert(want.index("  log: loaded"), "  smoke: yes")
                del want[want.index("  smoke: yes")]
                self.assertEqual(self.read(), eol.join(want) + (eol if last else ""))

    def test_smoke_counts_a_repeated_id_once(self):
        # the line after 1.1's smoke line is blank, so nothing else would notice that it went too
        plan = PLAN[:8] + [""] + PLAN[8:]
        for ids in ("1.1,1.1", "1.1 1.1"):
            self.write(plan)
            code, out, err = self.smoke("--remove", ids, "--write")
            self.assertEqual(code, 0, out + err)
            self.assertEqual(self.read(), "\n".join(plan[:7] + plan[8:]) + "\n")
        self.write(plan)
        code, out, err = self.smoke("--add", "1.2,1.2", "--add", "1.2", "--write")
        self.assertEqual(code, 0, out + err)
        at = plan.index("  log: loaded")
        self.assertEqual(self.read(), "\n".join(plan[:at] + ["  smoke: yes"] + plan[at:]) + "\n")

    def test_smoke_at_the_end_of_a_file_with_no_line_ending(self):
        plan = PLAN[:8]
        self.write(plan, last=False)
        self.assertEqual(self.smoke("--remove", "1.1", "--write")[0], 0)
        self.assertEqual(self.read(), "\n".join(plan[:-1]))
        self.assertEqual(self.smoke("--add", "1.1", "--write")[0], 0)
        self.assertEqual(self.read(), "\n".join(plan))

    def test_smoke_keeps_wrapped_text_with_its_field(self):
        self.write(["# L", "run: a", "", "## 1 A", "- [ ] Do it", "  now.", "  Expect: it", "works.", "  note: n"])
        code, out, err = self.smoke("--add", "1.1", "--write")
        self.assertEqual(code, 0, out + err)
        self.assertIn("works.\n  smoke: yes\n  note: n\n", self.read())

    def test_smoke_line_gets_the_indent_of_the_key_lines(self):
        # a wrapped line of step text may be indented deeper than the check's own key lines
        for body, want in ((["      wraps here.", "  Expect: it works."], "  smoke: yes"),
                           (["      Tip: wraps here.", "  Expect: it works."], "  smoke: yes"),
                           (["      wraps here.", "\tExpect: it works."], "\tsmoke: yes"),
                           (["    wraps here."], "    smoke: yes")):
            self.write(["# L", "run: a", "", "## 1 A", "- [ ] Do a long thing that"] + body)
            code, out, err = self.smoke("--add", "1.1", "--write")
            self.assertEqual(code, 0, out + err)
            self.assertEqual(self.read().splitlines()[-1], want, body)

    def test_a_list_of_ids_is_shown_in_quotes(self):
        # without the quotes, Windows PowerShell 5.1 hands 1.10,3.1 over as 1.1,3.1, and the wrong check changes
        texts = {"--help": run("edit", "smoke", "--help")[1]}
        for name in ("README.md", "FORMAT.md", "AGENTS.md"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                texts[name] = f.read()
        for name, text in texts.items():
            shown = re.findall(r"(.)\d+\.\d+,\d+\.\d+(.)", text)
            self.assertTrue(shown, name)
            self.assertEqual(set(shown), {('"', '"')}, name)

    def test_smoke_refusals(self):
        self.write()
        before = self.read()
        for argv, word in ((("--add", "9.9"), "no check 9.9"), (("--add", "L.1"), "Log check"),
                           (("--add", "1.2", "--remove", "1.2"), "both"), ((), "--add")):
            code, _, err = self.smoke(*argv, "--write")
            self.assertEqual(code, 2, argv)
            self.assertIn(word, err)
        code, out, _ = self.smoke("--add", "1.1", "--write")
        self.assertEqual(code, 0)
        self.assertIn("already", out)
        self.assertEqual(self.read(), before)

    def test_a_plan_with_a_second_name_is_not_written(self):
        self.write()
        before = self.read()
        os.link(self.plan, os.path.join(self.dir, "Other.testplan.md"))
        for argv in (("smoke", self.plan, "--add", "1.2"), ("insert", self.plan, self.group, "--before", "3")):
            code, out, err = run("edit", *argv)
            self.assertEqual(code, 0, out + err)
            code, out, err = run("edit", *argv, "--write")
            self.assertEqual(code, 2, out + err)
            self.assertIn(f"The plan {self.plan} is a hard link", err)
            self.assertEqual(self.read(), before)
        os.remove(os.path.join(self.dir, "Other.testplan.md"))
        self.assertEqual(self.smoke("--add", "1.2", "--write")[0], 0)

    def test_two_byte_order_marks_get_one_answer(self):
        self.write(bom="\ufeff\ufeff")
        before = self.read()
        want = f"sf-test-plan: {self.plan} starts with two byte order marks"
        for argv in (("check", self.plan), ("build", self.plan), ("edit", "smoke", self.plan, "--add", "1.2", "--write"),
                     ("edit", "insert", self.plan, self.group, "--before", "3", "--write")):
            code, out, err = run(*argv)
            self.assertEqual((code, out), (2, ""), argv)
            self.assertTrue(err.startswith(want), err)
        self.assertEqual(self.read(), before)
        self.write(bom="\ufeff")
        self.assertEqual(run("check", self.plan)[0], 0)

    def test_smoke_line_with_a_comment_is_left_to_the_user(self):
        self.write(["# L", "run: a", "", "## 1 A", "- [ ] Do it.", "  smoke: yes <!-- why -->"])
        code, _, err = self.smoke("--remove", "1.1", "--write")
        self.assertEqual(code, 2)
        self.assertIn("comment", err)

    def test_style_errors_stop_the_write(self):
        self.write()
        before = self.read()
        style = self.file("s.json", '{"format": "sf-test-plan-style/1", "smoke": {"max": 1}}')
        code, out, _ = self.smoke("--add", "1.2", "--style", style, "--write")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.read(), before)

    def test_log_must_not_name_the_group_file(self):
        self.write()
        code, _, err = self.insert("3", "--log", self.group)
        self.assertEqual(code, 2)
        self.assertIn("group file", err)

    def test_control_characters_in_the_diff_are_escaped(self):
        self.write()
        self.group = self.file("g.md", "## 2 Lamp\n- [ ] Red \x1b[31m text.\n")
        code, out, err = self.insert("3")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("\x1b", out)


if __name__ == "__main__":
    unittest.main()
