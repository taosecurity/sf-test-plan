"""0.7.0: `check --rules FILE --scripts DIR` lists the log lines of compiled scripts beside each rule (FORMAT.md 9).

log_line_cases.json holds small made-up scripts: their source, and the instructions the Creation Kit's compiler made of
it. The tests write .pex files from those instructions."""
import ast
import hashlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sftestplan import cli, loglines, pex  # noqa: E402
from test_pex import PexWriter, wstr  # noqa: E402

with open(os.path.join(ROOT, "tests", "log_line_cases.json"), encoding="utf-8") as _f:
    CASES = json.load(_f)
OPS = {name: (op, fixed) for op, (name, fixed, _) in pex.OPCODES.items()}


def pex_bytes(name: str, script: dict) -> bytes:
    """A .pex 3.12 file with this script's variables and functions, all of them in one state."""
    table: dict[str, int] = {}

    def s(v):
        return struct.pack("<H", table.setdefault(v, len(table)))

    def value(a):
        kind, _, v = a.partition(":")
        if a == "None":
            return b"\0"
        if kind in ("ident", "str"):
            return (b"\x01" + s(v)) if kind == "ident" else (b"\x02" + s(ast.literal_eval(v)))
        if kind == "int":
            return b"\x03" + struct.pack("<i", int(v))
        return b"\x04" + struct.pack("<f", float(v)) if kind == "float" else b"\x05" + bytes([v == "True"])

    def pairs(items):
        return struct.pack("<H", len(items)) + b"".join(s(a) + s(b) for a, b in items)

    def function(f):
        code = b""
        for op, *args in f["code"]:
            number, fixed = OPS[op]
            code += bytes([number]) + b"".join(value(a) for a in args[:fixed])
            if pex.OPCODES[number][2]:
                code += value(f"int:{len(args) - fixed}") + b"".join(value(a) for a in args[fixed:])
        return (s(f["name"]) + s("None") + s("") + bytes(5) + pairs(f["params"]) + pairs(f["locals"])
                + struct.pack("<H", len(f["code"])) + code)

    body = s(script["extends"]) + s("") + bytes(5) + s("") + bytes(2)
    body += struct.pack("<H", len(script["variables"]))
    body += b"".join(s(n) + s(t) + bytes(6) for n, t in script["variables"].items())
    body += bytes(4) + struct.pack("<H", 1) + s("") + struct.pack("<H", len(script["functions"]))
    body += b"".join(function(f) for f in script["functions"])
    obj = s(name) + struct.pack("<I", len(body) + 4) + body
    head = struct.pack("<IBBHQ", 0xFA57C0DE, 3, 12, 4, 1) + wstr("") * 3
    return (head + struct.pack("<H", len(table)) + b"".join(wstr(x) for x in table) + b"\0" + bytes(2)
            + struct.pack("<H", 1) + obj)


# What each made-up case gives: (function, line). They are the cases the first try at this option got wrong, and more.
LINES = {
    "a value of each type": [("LampScript.A", "LAMP: {Bool}, {Int}, {Float}, {String}, {actor}, 5, {LampScript}")],
    "text set in two places": [("LampScript.A", "{...}"), ("LampScript.A", "LAMP: fixed")],
    "text from a function": [("LampScript.A", "{String}"), ("LampScript.A", "LAMP: state {String} by hand")],
    "a long text built in steps": [("LampScript.A", "LAMP: Report:" + "".join(f", oil{n} {{Int}}" for n in range(20)))],
    "a part that is added sometimes": [("LampScript.A", "LAMP: placed {Int}{...}")],
    "a parameter with text put in front": [("LampScript.B", "LAMP: ready")],
    "a parameter set after the call": [("LampScript.A", "ready")],
    "a parameter set twice": [("LampScript.Say", "LAMP: {...}")],
    "a function that another script replaces": [("BaseScript.Go", "BASE: started"), ("LampScript.B", "BASE: lit"),
                                               ("BaseScript.Go", "LAMP: started")],
    "an own function named Trace": [("LampScript.Go", "LAMP: ready")],
    "import Debug": [("LampScript.Go", "LAMP: ready")],
    "a line break": [("LampScript.A", "LAMP: report"), ("LampScript.A", "all {Int} lamps lit")],
    "a log function in another script": [("LampScript.A", "LAMP: wick {Int}"), ("LampScript.A", "LAMP: ready")],
    "a log function reached through a property": [("LampScript.A", "LAMP: refilled")],
    "a property of the script it extends": [("LampScript.A", "{String}filled")],
    "the other trace functions": [("LampScript.A", "{...}Init{...}lamp ready{...}"),
                                  ("LampScript.A", "{...}LAMP: stack{...}"), ("LampScript.A", "{...}LAMP: function{...}"),
                                  ("LampScript.A", "LAMP: only {Int}"), ("LampScript.A", "LAMP: box")],
    "a float parameter": [("LampScript.A", "LAMP: oil {Float}")],
    "a parameter counted down": [("LampScript.Left", "LAMP: left {Int}")],
    "a sum before the text": [("LampScript.A", "LAMP: {Int} lamps")],
    "a log function called by name": [("LampScript.A", "LAMP: {...}"), ("LampScript.A", "LAMP: ready")],
    "a log function that nothing calls": [("LampScript.Say", "LAMP: {String}")],
    "a log function that calls itself": [("LampScript.Say", "LAMP: {...}!"), ("LampScript.A", "LAMP: ready")],
    "a loop": [("LampScript.A", "{...}"), ("LampScript.A", "LAMP: both {Bool}")],
    "states and a property's own function": [("LampScript.Oil.set", "LAMP: oil {Int} -> {Int}"),
                                            ("LampScript.OnQuestInit", "LAMP: init"),
                                            ("LampScript.OnQuestInit", "LAMP: init while lit")],
    "a script without log calls": [],
}


class Folder(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sf test plan ")
        self.dir = self._tmp.name
        self.scripts = os.path.join(self.dir, "Scripts")

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, data):
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def case(self, name):
        for script, data in CASES[name].items():
            self.write(f"Scripts/{script}.pex", pex_bytes(script, data))

    def traces(self, *texts):
        """A script that writes these fixed texts."""
        code = [["callstatic", "ident:debug", "ident:Trace", "ident:::nonevar", f"str:{t!r}", "int:0"] for t in texts]
        fn = {"name": "A", "params": [], "locals": [["::nonevar", "None"]], "code": code}
        self.write("Scripts/Lamp.pex", pex_bytes("Lamp", {"extends": "Quest", "variables": {}, "functions": [fn]}))

    def check(self, *rules, forbid=(), plan="", scripts=None, more=(), **fields):
        """(exit code, stdout, stderr) of check --scripts with these regexes as expect rules r1, r2, ..."""
        text = "# Lamp\nrun: lamp-0.1.0\n\n## 1 Lamp\n- [ ] Look.\n" + "".join(
            f"- [ ] Step {n}.\n  log: r{n}\n" for n in range(1, len(rules) + 1)) + plan
        data = {"mod": "Lamp", "version": "0.1.0", "prefix": "LAMP:", "plugins": ["Lamp.esm"],
                "expect": [{"id": f"r{n}", "re": r} for n, r in enumerate(rules, 1)],
                "forbid": [{"id": f"f{n}", "re": r} for n, r in enumerate(forbid, 1)], **fields}
        args = ["check", self.write("Lamp.testplan.md", text), "--rules", self.write("rules.json", json.dumps(data))]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(args + ["--scripts", scripts or self.scripts, *more])
        return code, out.getvalue(), err.getvalue()


class ReadTests(Folder):
    def test_each_case(self):
        self.assertEqual(set(LINES), set(CASES))
        for name, want in LINES.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                for script, data in CASES[name].items():
                    with open(os.path.join(d, script + ".PEX"), "wb") as f:
                        f.write(pex_bytes(script, data))
                found = loglines.read([d])
                self.assertEqual([(x.where, x.show()) for x in found.lines], want)
                self.assertEqual(found.unread, [])

    def test_the_writer_keeps_the_code(self):
        for name, scripts in CASES.items():
            for script, data in scripts.items():
                with self.subTest(name):
                    got, = pex.scripts(pex_bytes(script, data))
                    self.assertEqual([[i, *a] for f in got.functions for i, a in f.code],
                                     [i for f in data["functions"] for i in f["code"]])

    def test_listing_is_what_0_6_0_gives(self):
        # check-build and compare-builds hash the listing, so one changed character would make old builds "differ".
        self.assertEqual(pex.listing(PexWriter().build()), [
            "pex 3.12 game 4", "object BeaconScript extends 'ScriptObject'", "  doc ''  const 0  userflags 0x0  autostate ''",
            "  variable Greeting : String  flags 0x0 = str:'Hello'  const 0", "  state ''", "    function OnInit",
            "      returns None  doc ''  userflags 0x0  flags 0x0", "      local ::t1 : Int",
            "         0 assign ident:::t1, int:5", "         1 return ident:::t1"])
        h = hashlib.sha256()
        for scripts in CASES.values():
            for script, data in scripts.items():
                h.update("\n".join(pex.listing(pex_bytes(script, data))).encode("utf-8"))
        self.assertEqual(h.hexdigest(), "9050d56bbceaa02c0adcca704b4e619383a2effc5438ac7e9045b1a6f2bf7865")

    def test_a_log_function_with_hundreds_of_calls(self):
        self.case("a log function in another script")
        data = json.loads(json.dumps(CASES["a log function in another script"]["LampScript"]))
        a = next(f for f in data["functions"] if f["name"] == "A")
        call = a["code"][-1]
        a["code"] += [[*call[:-1], f"str:'n{n}'"] for n in range(300)]
        self.write("Scripts/LampScript.pex", pex_bytes("LampScript", data))
        lines = [x.show() for x in loglines.read([self.scripts]).lines]
        self.assertEqual(len(lines), 302)
        self.assertIn("LAMP: n299", lines)


class CheckTests(Folder):
    def test_matching_lines_are_shown_with_a_sample(self):
        self.case("a log function in another script")
        code, out, err = self.check(r"LAMP: wick \d+", "ready")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("0 errors, 0 warnings\n\nLog lines of 2 compiled scripts in ", out)
        self.assertIn("expect r1: LAMP: wick \\d+\n  matches LampScript.A: LAMP: wick {Int}\n"
                      "    with [12:00:00] LAMP: wick 1\n", out)
        self.assertIn("expect r2: ready\n  matches LampScript.A: LAMP: ready\n", out)

    def test_one_rule_that_matches_two_lines_shows_both(self):
        self.traces("LAMP: wick ready", "LAMP: wick already ready")
        _, out, _ = self.check("LAMP: .* ready")
        self.assertEqual(out.count("  matches Lamp.A: "), 2)

    def test_bool_in_one_letter_case_only(self):
        self.case("a loop")
        _, out, _ = self.check("LAMP: both True", "LAMP: both true", "LAMP: both [Tt]rue", "LAMP: both (?i:FALSE)",
                               r"LAMP: both \w+", forbid=["LAMP: both false"])
        self.assertIn("LAMP: both True  (but not when the game writes true instead of True)", out)
        self.assertIn("LAMP: both true  (but not when the game writes True instead of true)", out)
        self.assertIn("LAMP: both false  (but not when the game writes False instead of false)", out)
        self.assertEqual(out.count("but not when"), 3)
        self.assertIn("forbid f1: LAMP: both false\n  matches", out)

    def test_no_match_shows_the_closest_lines_and_names_no_problem(self):
        self.case("text from a function")
        code, out, _ = self.check("LAMP: state (fried|refilled) by hand", "LAMP: other")
        self.assertEqual(code, 0)
        self.assertIn("no match with the sample values. The lines that share the most text with it, closest first:\n"
                      "    LampScript.A: LAMP: state {String} by hand\n", out)
        self.assertIn("expect r2: LAMP: other\n  no match with the sample values, and no line shares a word with it besides the "
                      "prefix\n", out)
        self.assertIn("0 errors, 0 warnings", out)
        _, out, _ = self.check("other", prefix="")
        self.assertIn("expect r1: other\n  no match with the sample values, and no line shares a word with it\n", out)

    def test_the_version_is_tried_for_a_text(self):
        self.case("a log function that nothing calls")
        _, out, _ = self.check("LAMP: {version}$")
        self.assertIn("expect r1: LAMP: 0\\.1\\.0$\n  matches LampScript.Say: LAMP: {String}\n    with [12:00:00] LAMP: 0.1.0\n", out)

    def test_only_the_whole_version_matches(self):
        self.traces("LAMP: started 0.1.0.1", "LAMP: started 10.1.0", "LAMP: started 0.1.0-beta", "LAMP: started v0.1.0.")
        _, out, _ = self.check("LAMP: started v?{version}")
        self.assertIn("expect r1: LAMP: started v?0\\.1\\.0\n  matches Lamp.A: LAMP: started v0.1.0.\n", out)
        self.assertEqual(out.count("  matches "), 1)

    def test_a_text_in_a_script_variable_is_not_followed(self):
        # Another function can change the variable between the assignment and the log line.
        code = [["assign", "ident:sState", "str:'idle'"], ["callmethod", "ident:Update", "ident:self", "ident:::nonevar"],
                ["strcat", "ident:::temp0", "str:'LAMP: '", "ident:sState"],
                ["callstatic", "ident:debug", "ident:Trace", "ident:::nonevar", "ident:::temp0", "int:0"]]
        fn = {"name": "A", "params": [], "locals": [["::nonevar", "None"], ["::temp0", "String"]], "code": code}
        self.write("Scripts/Lamp.pex", pex_bytes("Lamp", {"extends": "Quest", "variables": {"sState": "String"},
                                                          "functions": [fn]}))
        _, out, _ = self.check("LAMP: lit", r"LAMP: \w+$")
        self.assertNotIn("idle", out)
        self.assertIn("matches Lamp.A: LAMP: {String}\n", out)

    def test_the_time_is_on_a_calls_first_line_only(self):
        self.case("a line break")
        _, out, _ = self.check("^LAMP: report", r"^\[\d\d:\d\d:\d\d\] LAMP: report$", r"^all \d+ lamps")
        self.assertIn("expect r1: ^LAMP: report\n  no match", out)
        self.assertIn("report$\n  matches", out)
        self.assertIn("lamps\n  matches LampScript.A: all {Int} lamps lit\n    with all 1 lamps lit\n", out)

    def test_the_exit_code_is_the_plans(self):
        self.case("import Debug")
        self.assertEqual(self.check("nothing like it", forbid=["LAMP: ready"])[0], 0)
        self.assertEqual(self.check("LAMP: ready", plan="- [ ] Bad.\n  log: missing\n")[0], 1)

    def test_scripts_without_log_calls(self):
        self.case("a script without log calls")
        code, out, _ = self.check("LAMP: ready")
        self.assertEqual(code, 0)
        self.assertIn("never write to the Papyrus log", out)
        self.assertIn("-release", out)
        self.assertNotIn("expect r1", out)

    def test_a_script_that_cannot_be_read_is_named(self):
        self.case("import Debug")
        self.write("Scripts/Sub/Broken.pex", b"not a script")
        code, out, _ = self.check("LAMP: ready")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"Not read: .*Broken\.pex: not a little-endian PEX script\. Its log lines are missing here\.")
        self.assertIn("matches LampScript.Go", out)
        os.remove(os.path.join(self.scripts, "LampScript.pex"))
        self.assertIn("No script could be read", self.check("LAMP: ready")[1])

    def test_two_versions_of_one_script(self):
        self.case("import Debug")
        self.write("Scripts/Old/LampScript.pex", pex_bytes("LampScript", CASES["import Debug"]["LampScript"]))
        self.assertNotIn("Not read", self.check("LAMP: ready")[1])
        self.write("Scripts/Old/LampScript.pex", pex_bytes("LampScript", CASES["a loop"]["LampScript"]))
        self.assertIn("another version of the script LampScript was read first", self.check("LAMP: ready")[1])

    def test_a_second_compile_of_the_same_source_is_the_same_script(self):
        # The compiler can order the functions and number the temporary variables differently.
        self.case("a log function in another script")
        text = json.dumps(CASES["a log function in another script"]["LampScript"])
        again = json.loads(text.replace("::temp0", "::temp7"))
        again["functions"].reverse()
        self.assertNotEqual(again, json.loads(text))
        self.write("Scripts/Old/LampScript.pex", pex_bytes("LampScript", again))
        self.assertNotIn("Not read", self.check("LAMP: ready")[1])

    def test_the_heading_counts_each_script_once(self):
        self.case("import Debug")
        self.write("Scripts/Old/LampScript.pex", pex_bytes("LampScript", CASES["import Debug"]["LampScript"]))
        self.write("Scripts/Broken.pex", b"not a script")
        self.assertIn("\nLog lines of 1 compiled script in ", self.check("LAMP: ready")[1])

    def test_a_bad_regex_and_a_rule_without_one(self):
        self.case("import Debug")
        code, out, _ = self.check("LAMP: (ready", forbid=[None])
        self.assertEqual(code, 0)
        self.assertIn("not tried: the regex can't be read", out)
        self.assertIn("forbid rule without a 're' text: skipped", out)

    def test_control_characters_are_escaped(self):
        self.traces("LAMP: \x1b[2J\rready\u202e")
        _, out, _ = self.check("LAMP: .*ready", "\x1b")
        self.assertIn("LAMP: \\u001b[2J\\rready\\u202e", out)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\r", out)

    def test_repeated_option_joins_folders(self):
        self.case("a log function in another script")
        util = self.write("Other/x", b"")
        os.replace(os.path.join(self.scripts, "LampUtil.pex"), os.path.join(os.path.dirname(util), "LampUtil.pex"))
        _, out, _ = self.check("LAMP: ready", more=["--scripts", os.path.dirname(util)])
        self.assertIn("matches LampScript.A: LAMP: ready", out)

    def test_refusals_print_only_their_reason(self):
        self.case("import Debug")
        os.makedirs(os.path.join(self.dir, "empty"))
        for want, kw in (("isn't a folder", {"scripts": os.path.join(self.dir, "missing")}),
                         ("has no compiled script (.pex)", {"scripts": os.path.join(self.dir, "empty")}),
                         ("has 'logs'", {"logs": ["Lamp.log"]})):
            with self.subTest(want):
                code, out, err = self.check("LAMP: ready", **kw)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(want, err)
        err = io.StringIO()
        with redirect_stderr(err):
            code = cli.main(["check", os.path.join(self.dir, "Lamp.testplan.md"), "--scripts", self.scripts])
        self.assertEqual(code, 2)
        self.assertIn("--scripts needs --rules", err.getvalue())


if __name__ == "__main__":
    unittest.main()
