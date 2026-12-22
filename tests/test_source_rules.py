"""`check --rules --source`: each rule tested against the lines the scripts can write."""
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sftestplan import cli, psclines  # noqa: E402

MAIN = r'''Scriptname Lamp:MainScript extends Lamp:BaseScript
{ A comment with Debug.Trace("LAMP: in braces") }
String Property ModVersion = "0.1.0" Auto Const
String Property Label Auto Const
; Debug.Trace("LAMP: in a comment")
;/ Debug.Trace("LAMP: in a block comment") /;
Event OnQuestInit()
    Log("started, version " + ModVersion)
EndEvent
Function Place(ObjectReference akLamp, String asWhere)
    Log("placed " + akLamp + " in " + asWhere + \
        ", lit " + akLamp.IsEnabled())
    String more = "count " + Lamps
    more += ", oil " + Oil
    Log(more)
    Log("switch " + OnOff(true) + " after stage " + (aiStage + 1))
EndFunction
Function Setup()
    Place(LampRef, "the hall")
    Place(LampRef, asWhere = "the \"red\" room")
    Log(asText = "ready")
    Log("already ready")
EndFunction
String Function OnOff(Bool abOn)
    If abOn
        Return "ON"
    EndIf
    Return "OFF"
EndFunction
Function Named()
    Debug.Trace(Label + ": hello")
    Debug.Trace(Label)
EndFunction
Int Function Fast(Int a) native
Event OnMenuOpenCloseEvent(String asMenuName, Bool abOpening)
    Log("menu " + asMenuName + " open")
EndEvent
'''
BASE = '''Scriptname Lamp:BaseScript extends Quest
Function Log(String asText)
    Debug.Trace("LAMP: " + asText)
EndFunction
'''
OTHER = '''Scriptname Lamp:OtherScript extends Quest
Function Log(String asText)
    Debug.Trace("LAMP: other: " + asText, 1)
EndFunction
Function Go()
    Log("started")
EndFunction
'''


def rule(rid, rx):
    return {"id": rid, "re": rx}


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class SourceRuleTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.src = os.path.join(self.dir, "Source")
        os.makedirs(os.path.join(self.src, "Lamp"))
        self.script("MainScript.psc", MAIN)
        self.script("BaseScript.psc", BASE)
        self.script("OtherScript.psc", OTHER)

    def script(self, name, text, encoding="utf-8"):
        with open(os.path.join(self.src, "Lamp", name), "wb") as f:
            f.write(text.encode(encoding))

    def only(self, text):
        """One script that writes one line: a wrapper nobody calls would count as a line that may hold anything."""
        for name in os.listdir(os.path.join(self.src, "Lamp")):
            os.remove(os.path.join(self.src, "Lamp", name))
        self.script("MainScript.psc", f"Scriptname Lamp:MainScript\nFunction A()\nDebug.Trace({text})\nEndFunction\n")

    def lines(self):
        return [x.show() for x in psclines.read_source([self.src]).lines]

    def check(self, expect=(), forbid=(), checks=None, *more, version="0.1.0"):
        """Run check on a plan with one check per rule id (or the given lists of ids)."""
        ids = checks if checks is not None else [r["id"] for r in expect]
        plan = os.path.join(self.dir, "Lamp.testplan.md")
        with open(plan, "w", encoding="utf-8") as f:
            f.write("# Lamp\nrun: lamp-0.1.0\n\n## 1 Lamp\n")
            for n, i in enumerate(ids, 1):
                f.write(f"- [ ] Step {n}.\n  log: {i}\n")
        rules = os.path.join(self.dir, "Lamp.logrules.json")
        with open(rules, "w", encoding="utf-8") as f:
            json.dump({"mod": "Lamp", "version": version, "prefix": "LAMP: ", "expect": list(expect),
                       "forbid": list(forbid)}, f)
        return run("check", plan, "--rules", rules, "--source", self.src, *more)

    def codes(self, *args, **kw):
        code, out, err = self.check(*args, **kw)
        self.assertEqual(err, "")
        return re.findall(r"(error|warning) (rule-[a-z-]+): .*?rule '([^']+)'", out)

    # ---- the lines

    def test_lines_come_from_the_wrapper_calls_and_not_from_comments(self):
        lines = self.lines()
        self.assertIn("LAMP: started, version {ModVersion}", lines)
        self.assertIn("LAMP: placed {LampRef} in the hall, lit {akLamp.IsEnabled()}", lines)
        self.assertIn('LAMP: placed {LampRef} in the "red" room, lit {akLamp.IsEnabled()}', lines)
        self.assertIn("LAMP: ready", lines)
        self.assertIn("LAMP: {more}", lines)
        self.assertIn("LAMP: other: started", lines)
        self.assertNotIn("LAMP: started", lines)            # another script's Log has its own start
        self.assertFalse([x for x in lines if "comment" in x or "braces" in x])

    def test_the_debug_functions_that_hand_their_text_to_trace_are_read(self):
        self.script("MainScript.psc", 'Scriptname Lamp:MainScript\nFunction A()\n'
                    'Debug.TraceConditional("LAMP: lit", bShow, 1)\n'
                    'Debug.TraceConditionalGlobal(ShowTrace = gShow, TextToPrint = "LAMP: dark")\n'
                    'debug.traceandbox("LAMP: broken " + iCount)\n'
                    'Debug.TraceUser("Lamp", "LAMP: user log")\nEndFunction\n')
        lines = self.lines()
        for text in ("LAMP: lit", "LAMP: dark", "LAMP: broken {iCount}"):
            self.assertIn(text, lines)
        self.assertFalse([x for x in lines if "user log" in x])

    def test_a_script_in_the_windows_code_page_is_read(self):
        self.script("MainScript.psc", MAIN.replace("the hall", "the café"), "cp1252")
        self.assertIn("LAMP: placed {LampRef} in the café, lit {akLamp.IsEnabled()}", self.lines())

    def test_a_wrapper_that_joins_two_names_is_followed(self):
        self.script("OtherScript.psc", '''Scriptname Lamp:OtherScript extends Quest
String Property Prefix = "OIL: " Auto Const
Function Say(String asText)
    Debug.Trace(Prefix + asText)
EndFunction
Function Go()
    Say("filled")
    Say(1 + aiCount)
EndFunction
''')
        lines = self.lines()
        self.assertIn("{Prefix}filled", lines)
        self.assertEqual(self.codes([rule("oil", "OIL: filled$")]), [])

    # ---- texts a value can be

    def body(self, code, more=""):
        """One script: a function with this code, then more functions."""
        self.only('"LAMP: fixed"')
        self.script("MainScript.psc", "Scriptname Lamp:MainScript\nFunction A()\n" + code +
                    '\nDebug.Trace("LAMP: fixed")\nEndFunction\n' + more)

    def test_a_call_whose_whole_text_is_one_value_is_tested_by_its_known_texts(self):
        self.body('String msg\nIf lit\nmsg = "LAMP: on"\nElse\nmsg = "LAMP: off"\nEndIf\nDebug.Trace(msg)\nDebug.Trace(T())',
                  'String Function T()\nReturn "LAMP: built"\nEndFunction\n')
        self.assertEqual(self.codes([rule("on", "LAMP: on$"), rule("built", "LAMP: built$")]), [])

    def test_a_value_is_made_of_whole_texts_numbers_and_marks(self):
        self.body('String more = "count " + Lamps\nmore += ", oil " + Oil\nDebug.Trace("LAMP: " + more + " by hand")\n'
                  'Debug.Notification("refilled")')
        good = ["LAMP: count 3, oil 12", r"LAMP: count \d+, oil .* by hand$", "LAMP: refilled by hand", "LAMP: .*fill",
                "LAMP: .*oil", "LAMP: cou"]
        for rx in good:
            self.assertEqual(self.codes([rule("r", rx)]), [], rx)
        # words in another order, a word cut short before more text, another letter case, a word no text has
        for rx in ("LAMP: oil count", "LAMP: refill by hand", "LAMP: Refilled", "LAMP: emptied"):
            self.assertTrue(self.codes([rule("r", rx)]), rx)
        self.assertEqual(self.codes([rule("r", "(?i)lamp: REFILLED BY")]), [])

    def test_a_text_built_from_itself_is_followed_once(self):
        self.body('String msg = "Report:"\n' + "".join(f'msg = msg + ", oil{n} " + Oil\n' for n in range(8)) +
                  'Debug.Trace("LAMP: " + msg)')
        with mock.patch.object(psclines, "_template", wraps=psclines._template) as made:
            self.assertIn("LAMP: {msg}", self.lines())
        self.assertLess(made.call_count, 100)
        self.assertEqual(self.codes([rule("r", "LAMP: Report:, oil0 ")]), [])

    def test_text_added_inside_an_if_may_be_missing(self):
        self.body('String note\nIf full\nnote = "; refilled"\nEndIf\nDebug.Trace("LAMP: placed " + n + note)')
        self.assertEqual(self.codes([rule("bare", r"LAMP: placed \d+$"), rule("full", r"LAMP: placed \d+; refilled$")]), [])

    def test_a_log_function_that_changes_its_own_parameter(self):
        self.body('Say("ready")\nTell("")', '''Function Say(String asText)
    asText = "LAMP: " + asText
    Debug.Trace(asText)
EndFunction
Function Tell(String asWho)
    If asWho == ""
        asWho = "nobody"
    EndIf
    Debug.Trace("LAMP: told " + asWho + ".")
EndFunction
''')
        self.assertIn("{asText}", self.lines())
        self.assertEqual(self.codes([rule(f"r{n}", rx) for n, rx in enumerate(
            ("LAMP: ready$", "LAMP: told nobody", r"LAMP: told \."))]), [])

    def test_a_parameter_set_after_the_trace_or_twice(self):
        self.body('Say("ready")\nTell("steady")', '''Function Say(String asText)
    Debug.Trace(asText)
    asText = "Lamp mod: " + asText
    Debug.Notification(asText)
EndFunction
Function Tell(String asText)
    If asText == ""
        asText = "(empty)"
    EndIf
    If bLoud
        asText = asText + "!"
    EndIf
    Debug.Trace("LAMP: " + asText)
EndFunction
''')
        self.assertEqual(self.codes([rule("say", r"\] ready$"), rule("tell", "LAMP: steady$")]), [])

    def test_a_log_function_with_very_many_callers(self):
        self.body("\n".join(f'Say("oil {n}")' for n in range(210)) + '\nSay("ready")', '''Function Say(String asText)
    Write(asText)
EndFunction
Function Write(String asLine)
    Debug.Trace("LAMP: " + asLine)
EndFunction
''')
        self.assertEqual(self.codes([rule("r", "LAMP: ready$")]), [])

    def test_a_call_through_a_property_named_after_its_script(self):
        self.script("MainScript.psc", MAIN + "LampMain Property LampMain Auto Const\n")
        self.script("LampMain.psc", "Scriptname LampMain extends LampBase\n")
        self.script("LampBase.psc", 'Scriptname LampBase\nFunction Say(String s)\nDebug.Trace("OIL: " + s)\nEndFunction\n')
        self.script("OtherScript.psc", 'Scriptname Lamp:OtherScript\nFunction Go()\nLampMain.Say("filled")\nEndFunction\n')
        self.assertIn("OIL: filled", self.lines())

    def test_a_property_of_a_parent_script(self):
        self.script("BaseScript.psc", BASE + 'String Property Prefix = "OIL: " Auto Const\n')
        self.script("OtherScript.psc", 'Scriptname Lamp:OtherScript extends Lamp:BaseScript\nFunction Go()\n'
                    'Debug.Trace(Prefix + "filled")\nEndFunction\n')
        self.assertEqual(self.codes([rule("oil", "OIL: filled$")]), [])

    def test_the_debug_functions_that_put_more_text_around_theirs(self):
        self.body('Debug.TraceSelf(Self, "Init", "lamp ready")\nDebug.TraceStack("lamp stack")\n'
                  'Debug.TraceFunction("lamp function")')
        self.assertEqual(self.codes([rule("a", "lamp ready"), rule("b", "lamp stack"), rule("c", "lamp function"),
                                     rule("d", "Init.*lamp ready")], checks=["a, d", "b", "c"]), [])

    def test_a_script_that_replaces_its_parents_log_function(self):
        self.script("OtherScript.psc", '''Scriptname Lamp:OtherScript extends Lamp:MainScript
Function Log(String asText)
    Debug.Trace("OIL: " + asText)
EndFunction
''')
        lines = self.lines()
        self.assertIn("LAMP: ready", lines)
        self.assertIn("OIL: ready", lines)          # MainScript's own calls, on an object with OtherScript

    def test_a_trace_function_of_a_parent_is_not_debugs(self):
        self.script("BaseScript.psc", BASE + 'Function Trace(String asText)\nDebug.Trace("OIL: " + asText)\nEndFunction\n')
        call = 'Scriptname Lamp:OtherScript extends Lamp:BaseScript\nFunction Go()\nTrace("filled")\nEndFunction\n'
        self.script("OtherScript.psc", call)
        lines = self.lines()
        self.assertIn("OIL: filled", lines)
        self.assertNotIn("filled", lines)
        self.script("OtherScript.psc", call.replace("Lamp:BaseScript", "Quest\nImport Debug"))
        self.assertIn("filled", self.lines())

    def test_a_line_break_starts_a_new_log_line(self):
        self.body(r'Debug.Trace("LAMP: report\nall lamps lit")')
        self.assertEqual(self.codes([rule("first", "LAMP: report$"), rule("next", "^all lamps lit$"),
                                     rule("both", r"LAMP: report\s+all")]), [("warning", "rule-no-line", "both")])

    def test_every_value_a_rule_takes_is_looked_at(self):
        self.body('Debug.Trace("LAMP: state " + S())\nDebug.Trace("LAMP: " + n + " broken, lit " + b)',
                  'String Function S()\nIf full\nReturn "refilled"\nEndIf\nReturn "drained"\nEndFunction\n')
        self.assertEqual(self.codes([rule("state", "LAMP: state (fried|refilled|drained)")]), [])
        expect = [rule("state", "LAMP: state (refilled|drained)"), rule("n", r"LAMP: \d+ broken, lit ([Tt]rue|[Ff]alse)")]
        for bad in ("state refilled", "state drained", "[1-9] broken", "lit [Tt]rue", "lit [Ff]alse"):
            self.assertEqual(self.codes(expect, [rule("bad", bad)]), [], bad)
        self.assertEqual(self.codes(expect, [rule("bad", "broken, lit")]), [("warning", "rule-also-matches", "bad")])

    def test_a_forbid_rule_for_one_value_does_not_fail_every_line(self):
        self.body('Debug.Trace("LAMP: owner is " + sName)\nDebug.Trace("LAMP: version " + ModVersion)')
        self.assertEqual(self.codes([rule("owner", "LAMP: owner is .*"), rule("version", "LAMP: version {version}")],
                                    [rule("empty", "LAMP: owner is $"), rule("old", r"LAMP: version (?!0\.1\.0)")]), [])

    # ---- a rule no line can match

    def test_a_rule_no_line_can_match(self):
        self.body('Debug.Trace("----------")')        # a line with no words doesn't change the answer
        code, out, _ = self.check([rule("gone", "LAMP: steady"), rule("ok", "LAMP: fixed$")], [rule("bad", "LAMP: x")])
        self.assertEqual(code, 0, out)
        self.assertIn("warning rule-no-line: no log line in the source can match expect rule 'gone', so it can only pass on", out)
        self.assertIn("warning rule-no-line: no log line in the source can match forbid rule 'bad', so it can only fail on", out)
        self.assertNotIn("'ok'", out)
        self.assertIn("0 errors, 2 warnings", out)
        self.assertIn("Source: 1 script, 2 log lines\n", out)

    def test_a_forbid_rule_or_one_no_check_names_is_a_warning(self):
        self.only('"LAMP: ready"')
        self.assertEqual(self.codes([rule("ok", "LAMP: ready"), rule("spare", "LAMP: x")], [rule("bad", "cannot be bound")],
                                    ["ok"]), [("warning", "rule-no-line", "spare"), ("warning", "rule-no-line", "bad")])

    def test_text_only_a_value_could_hold_is_named(self):
        code, out, _ = self.check([rule("menu", "LAMP: menu ShopMenu open"), rule("moved", "LAMP: moved it away")])
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"warning rule-value: expect rule 'menu' matches .*MainScript\.psc:\d+ "
                              r'"LAMP: menu \{asMenuName\} open" only when \{asMenuName\} holds text like "ShopMenu"')
        self.assertIn("warning rule-no-line: no log line in the source has the text of expect rule 'moved'", out)

    def test_words_in_the_wrong_order_are_named(self):
        self.only('"LAMP: placed lamp at " + akSpot')
        self.script("OtherScript.psc", 'Scriptname Lamp:OtherScript\nFunction Go()\nDebug.Trace("LAMP: " + n + " lamps lit")'
                    "\nEndFunction\n")
        _, out, _ = self.check([rule("placed", "LAMP: lamp placed")])
        self.assertIn('which it matches only when {n} holds text like "lamp placed"', out)

    def test_values_a_script_shows_and_plain_values_are_fine(self):
        self.assertEqual(self.codes([
            rule("a", r"LAMP: started, version {version}$"), rule("b", r"^\[\d\d:\d\d:\d\d\] LAMP: ready"),
            rule("c", r"LAMP: switch (ON|OFF) after stage \d+"), rule("d", r"LAMP: placed .* in the hall, lit [Tt]rue"),
            rule("e", r"LAMP: count [3-6], oil \d+"), rule("f", r'(?i)lamp: PLACED \[?.*"red" room')]), [])

    def test_the_text_is_looked_for_in_every_value_of_the_line(self):
        self.script("OtherScript.psc", '''Scriptname Lamp:OtherScript extends Quest
Quest Property LampQuest Auto Const
Function Go(Form akWick)
    String oil = "none left with it"
    If full
        oil = "with refilled"
    EndIf
    String note = ""
    If trimmed
        note = "; lamp refilled with " + akWick + " (full now " + full + ")"
        note = "; lamp refilled with " + akWick + " (full " + full + ")"
    EndIf
    Debug.Trace("OIL: from lamp " + oil + " by hand" + note)
    Debug.Trace("OIL: stage of " + LampQuest)
EndFunction
''')
        self.assertEqual(self.codes([rule("a", r"OIL: .*lamp refilled with .* \(full [Tt]rue"), rule("b", r"OIL: stage of \[.*LampQuest")]), [])

    def test_a_lookahead_the_sample_cannot_meet_is_said_plainly(self):
        self.only('"LAMP: " + n')
        code, out, _ = self.check([rule("odd", r"LAMP: (?!1)\S")])
        self.assertEqual(code, 0, out)
        self.assertIn("can't work out whether expect rule 'odd' matches", out)

    # ---- letter case, and lines that answer for two checks

    def test_true_in_one_letter_case(self):
        self.assertEqual(self.codes([rule("x", "LAMP: placed .*, lit True"), rule("y", "LAMP: placed .*, lit [Tt]rue")],
                                    checks=["x, y"]), [("warning", "rule-case", "x")])

    def test_a_script_that_writes_true_itself(self):
        self.body('Debug.Trace("LAMP: lit " + Lit())',
                  'String Function Lit()\nIf full\nReturn "true"\nEndIf\nReturn "false"\nEndFunction\n')
        self.assertEqual(self.codes([rule("lit", "LAMP: lit true")]), [])
        self.assertEqual(self.codes([rule("lit", "LAMP: lit True")]), [("warning", "rule-case", "lit")])

    def test_a_line_that_ends_in_a_value_does_not_answer_for_every_rule(self):
        self.body('Debug.Trace("LAMP: " + sNote)\nDebug.Trace("LAMP: ready")\nDebug.Trace("LAMP: steady")')
        self.assertEqual(self.codes([rule("a", "LAMP: ready"), rule("b", "LAMP: .*steady")]), [])

    def test_a_rule_that_matches_another_checks_line(self):
        rules = [rule("ready", "LAMP: .*ready"), rule("again", "LAMP: already ready")]
        code, out, _ = self.check(rules)
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r":5: warning rule-also-matches: expect rule 'ready' also matches a line of expect rule "
                              r"'again' \(check 1\.2\), so one line answers for both: .*MainScript\.psc:\d+ "
                              r'"LAMP: already ready"')
        self.assertEqual(self.codes(rules, checks=["ready, again"]), [])     # one check may use both
        self.assertEqual(self.codes([rule("ready", "LAMP: ready"), rules[1]]), [])

    def test_a_forbid_rule_that_fails_the_line_a_check_needs(self):
        self.assertEqual(self.codes([rule("ready", "LAMP: ready")], [rule("bad", "ready")]),
                         [("warning", "rule-also-matches", "bad")])
        # it fails only one of the lines the check can pass on
        self.assertEqual(self.codes([rule("any", "LAMP: .*ready")], [rule("bad", "already")]), [])

    def test_verbose_lists_every_line_a_rule_matches(self):
        code, _, err = self.check([rule("ready", "LAMP: .*ready")], (), None, "--verbose")
        self.assertEqual(code, 0)
        self.assertIn("expect rule ready matches 2 log lines", err)
        self.assertIn('"LAMP: already ready"', err)

    # ---- the report and bad input

    def test_the_source_line_and_the_calls_that_write_only_a_value(self):
        _, out, _ = self.check([rule("ready", "LAMP: ready")])
        n = len(psclines.read_source([self.src]).lines)
        self.assertIn(f"Source: 3 scripts, {n} log lines, 1 of them only a value\n", out)

    def test_control_characters_in_a_script_are_escaped(self):
        self.only('"LAMP: \x1b[2J" + v')
        _, out, _ = self.check([rule("x", "LAMP: .*word")])
        self.assertIn("\\u001b[2J", out)
        self.assertNotIn("\x1b", out)

    def test_bad_input_is_exit_2_with_the_fix(self):
        empty = os.path.join(self.dir, "Empty")
        os.makedirs(empty)
        plan, rules = (os.path.join(self.dir, n) for n in ("Lamp.testplan.md", "Lamp.logrules.json"))
        self.check([rule("a", "LAMP")])
        for argv, text in (((plan, "--source", self.src), "--source needs --rules"),
                           ((plan, "--rules", rules, "--source", empty), "has no .psc files"),
                           ((plan, "--rules", rules, "--source", plan), "isn't a folder")):
            code, _, err = run("check", *argv)
            self.assertEqual(code, 2)
            self.assertIn(text, err)
        code, _, err = self.check([rule("a", "LAMP: (")])
        self.assertEqual(code, 2)
        self.assertIn("the regex of expect rule 'a' can't be used", err)
        with open(rules, encoding="utf-8") as f:
            data = json.load(f)
        with open(rules, "w", encoding="utf-8") as f:
            json.dump({**data, "expect": [rule("a", "LAMP")], "logs": ["lamp_plugin.log"]}, f)
        code, _, err = run("check", plan, "--rules", rules, "--source", self.src)
        self.assertEqual(code, 2)
        self.assertIn("its 'logs' names other logs", err)
        code, _, err = self.check([{"id": "a"}])
        self.assertEqual(code, 2)
        self.assertIn("has no 'id' or no 're' text", err)

    def test_a_folder_that_cannot_be_opened_is_named(self):
        def walk(top, onerror=None):
            onerror(PermissionError(13, "Permission denied", os.path.join(top, "Lamp")))
            return iter(())
        with mock.patch.object(psclines.os, "walk", walk):
            code, _, err = self.check([rule("a", "LAMP")])
        self.assertEqual(code, 2)
        self.assertIn("can't open the folder", err)


if __name__ == "__main__":
    unittest.main()
