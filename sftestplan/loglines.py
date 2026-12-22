"""The Papyrus log lines of compiled scripts, listed beside papyrus-log-check rules (`check --scripts`, FORMAT.md 9).

read() finds each call of Debug.Trace and its sister functions in .pex files and joins the instructions that lead to it
into a line: fixed text, with a Gap for each value ("Lamps: {Int} lit"). When a script logs through a function of its
own, there is one line for each call of that function. report() puts the lines beside each rule. It shows and never
judges: a rule with no line here can still be right, because a line can also come from another mod or the game.
"""
from __future__ import annotations

import ast
import itertools
import logging
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field

from . import pex
from .model import SetupError, one_line

log = logging.getLogger("sf-test-plan")

UNKNOWN = "..."                 # a text that isn't followed (it is set in more than one place, for example)
_TRACES = {"trace", "traceconditional", "traceconditionalglobal", "traceandbox"}    # the text is the first argument
_TRACES_AROUND = {"tracestack", "tracefunction", "traceself"}       # the game adds text of its own around it
_DYNAMIC = {"callfunction", "callfunctionnowait", "callglobalfunction", "callglobalfunctionnowait"}
_STAMP = "[12:00:00] "          # the game puts the time in front of every line it writes
_MAX_STEPS = 200                # joins followed back from one call
_MAX_SAMPLES = 128              # sample lines tried for one log line
_MAX_NEAREST = 3

# Which argument of an instruction is the variable it sets (every other instruction sets none).
_DEST = {name: 0 for name in (
    "iadd fadd isub fsub imul fmul idiv fdiv imod not ineg fneg assign cast cmp_eq cmp_lt cmp_le cmp_gt cmp_ge strcat "
    "array_create array_length array_getelement is struct_create struct_get try_lock_guards").split()}
_DEST.update({name: 1 for name in ("callparent array_findelement array_rfindelement array_findstruct array_rfindstruct "
                                   "array_getallmatchingstructs").split()})
_DEST.update(callmethod=2, callstatic=2, propget=2)


@dataclass(frozen=True)
class Gap:
    """A value in a line: its type, or UNKNOWN. param is set while it stands for that parameter of the function."""
    type: str
    param: str = ""


@dataclass(frozen=True)
class Line:
    where: str                          # "LampQuest.OnInit"
    parts: tuple[str | Gap, ...]
    first: bool = True                  # False for a line after a line break: the time is only on the first

    def show(self) -> str:
        return "".join(p if isinstance(p, str) else "{" + p.type + "}" for p in self.parts)

    def fixed(self) -> str:
        return " ".join(p for p in self.parts if isinstance(p, str))


@dataclass
class Found:
    scripts: int = 0                    # scripts read, each name once
    unread: list[tuple[str, str]] = field(default_factory=list)     # (path, reason)
    lines: list[Line] = field(default_factory=list)


class _Code:
    """A function with what is needed to follow its values."""

    def __init__(self, fn: pex.Function, script: pex.Script):
        self.fn, self.script = fn, script
        self.where = f"{fn.script}.{fn.name.removeprefix('::remote_')}"     # "::remote_Actor_OnDeath": a remote event
        self.params = [n.lower() for n, _ in fn.params]
        self.types = {n.lower(): t for n, t in script.variables.items()}
        self.types.update((n.lower(), t) for n, t in fn.params + fn.locals)
        self.types["self"] = fn.script
        self.own = {n.lower() for n, _ in fn.params + fn.locals}
        self.before: dict[int, list[int]] = defaultdict(list)       # instruction: those that can run just before it
        self.before[0].append(-1)
        for i, (name, args) in enumerate(fn.code):
            if name == "jmp":
                self.before[i + _int(args[0])].append(i)
                continue
            if name in ("jmpt", "jmpf"):
                self.before[i + _int(args[1])].append(i)
            if name != "return":
                self.before[i + 1].append(i)

    def setters(self, var: str, at: int) -> list[int]:
        """The instructions whose value var can hold when instruction `at` runs; -1 is the function's start."""
        found, seen, todo = [], set(), list(self.before[at])
        while todo:
            i = todo.pop()
            if i in seen:
                continue
            seen.add(i)
            if i < 0:
                found.append(i)
                continue
            name, args = self.fn.code[i]
            if name in _DEST and args[_DEST[name]].lower() == "ident:" + var:
                found.append(i)
            else:
                todo += self.before[i]
        return found

    def text(self, arg: str, at: int, steps: int = 0) -> list[str | Gap]:
        """The text an argument of instruction `at` holds."""
        kind, _, value = arg.partition(":")
        if arg == "None":
            return ["None"]
        if kind == "str":
            return [ast.literal_eval(value)]        # the listing writes a text with repr()
        if kind == "int":
            return [value]
        if kind != "ident":
            return [Gap(kind.capitalize())]         # Float and Bool: how the game writes them isn't certain
        var = value.lower()
        type_ = self.types.get(var, UNKNOWN)
        if type_.lower() != "string":
            return [Gap(type_)]
        if var not in self.own:                     # a script variable: another function can change it at any time
            return [Gap(type_)]
        setters = self.setters(var, at)
        if len(setters) != 1 or steps > _MAX_STEPS:
            return [Gap(UNKNOWN)]
        i = setters[0]
        if i < 0:
            return [Gap(type_, var if var in self.params else "")]
        name, args = self.fn.code[i]
        if name == "strcat":
            return self.text(args[1], i, steps + 1) + self.text(args[2], i, steps + 1)
        if name in ("assign", "cast"):
            return self.text(args[1], i, steps + 1)
        return [Gap(type_)]


def _int(value: str) -> int:
    return int(value.partition(":")[2])


@dataclass
class _Call:
    code: _Code
    at: int
    args: list[str] | None              # None when the call's arguments aren't seen


class _Scripts:
    def __init__(self, scripts: list[pex.Script]):
        self.scripts = {s.name.lower(): s for s in scripts}
        self.codes = [_Code(f, s) for s in self.scripts.values() for f in s.functions]
        for c in self.codes:                                # a variable of a script it extends has its type there
            for parent in self._parents(c.script.name.lower())[1:]:
                for n, t in self.scripts[parent].variables.items():
                    c.types.setdefault(n.lower(), t)
        self.named: dict[str, list[_Code]] = defaultdict(list)
        for c in self.codes:
            self.named[c.fn.name.lower()].append(c)
        self.calls: dict[int, list[_Call]] = defaultdict(list)      # id(code): its calls
        for c in self.codes:
            for i, (name, args) in enumerate(c.fn.code):
                self._note_call(c, i, name, args)

    def _note_call(self, code: _Code, i: int, name: str, args: list[str]) -> None:
        if name not in ("callmethod", "callparent", "callstatic"):
            return
        values = args[2:] if name == "callparent" else args[3:]
        called = _name(args[1] if name == "callstatic" else args[0])
        if name == "callstatic":
            start = _name(args[0])
        elif name == "callparent":
            start = code.script.parent.lower()
        else:
            start = code.types.get(_name(args[1]), "").lower()
        for target in self.named.get(called, []):
            if self._runs(start, target, name == "callmethod"):
                self.calls[id(target)].append(_Call(code, i, values))
        if called in _DYNAMIC:                              # CallFunction("Log", ...): its arguments are in an array
            for v in values:
                if v.startswith("str:"):
                    for target in self.named.get(ast.literal_eval(v[4:]).lower(), []):
                        self.calls[id(target)].append(_Call(code, i, None))

    def _parents(self, script: str) -> list[str]:
        """script and the scripts it extends, as far as they are here."""
        out: list[str] = []
        while script in self.scripts and script not in out:
            out.append(script)
            script = self.scripts[script].parent.lower()
        return out

    def _runs(self, start: str, target: _Code, method: bool) -> bool:
        """Whether a call on something of type `start` can run target: the function start has or gets from a script it
        extends, or the version of a script that extends start."""
        name, home = target.fn.name.lower(), target.fn.script.lower()
        for s in self._parents(start):
            if any(f.name.lower() == name for f in self.scripts[s].functions):
                if s == home:
                    return True
                break
        return method and home != start and start in self._parents(home)

    def lines(self) -> list[Line]:
        out: dict[Line, None] = {}          # keeps the order, drops a line that is there twice
        for code in self.codes:
            for i, (name, args) in enumerate(code.fn.code):
                if name != "callstatic" or _name(args[0]) != "debug":
                    continue
                called = _name(args[1])
                if called in _TRACES:
                    parts = code.text(args[3], i) if len(args) > 3 else [Gap(UNKNOWN)]
                elif called in _TRACES_AROUND:
                    parts = [Gap(UNKNOWN)]
                    for a in args[4:] if called == "traceself" else args[3:4]:
                        parts += [*code.text(a, i), Gap(UNKNOWN)]
                else:
                    continue
                for line in self._filled(code, parts, ()):
                    out.update((x, None) for x in _split(line))
        return list(out)

    def _filled(self, code: _Code, parts: list[str | Gap], inside: tuple) -> list[Line]:
        """The line, or one for each call of the function when the text comes in through its parameters."""
        if not any(isinstance(p, Gap) and p.param for p in parts):
            return [Line(code.where, tuple(parts))]
        calls = self.calls[id(code)]
        if not calls or code in inside:
            kept = UNKNOWN if calls else "String"
            return [Line(code.where, tuple(Gap(kept) if isinstance(p, Gap) and p.param else p for p in parts))]
        out = []
        for call in calls:
            filled: list[str | Gap] = []
            for p in parts:
                if isinstance(p, Gap) and p.param:
                    n = code.params.index(p.param)
                    known = call.args is not None and n < len(call.args)
                    filled += call.code.text(call.args[n], call.at) if known else [Gap(UNKNOWN)]
                else:
                    filled.append(p)
            out += self._filled(call.code, filled, inside + (code,))
        return out


def _name(arg: str) -> str:
    return arg.partition(":")[2].lower()


def _split(line: Line) -> list[Line]:
    """line cut at its line breaks (papyrus-log-check reads each line of a log on its own), its texts joined."""
    rows: list[list[str | Gap]] = [[]]
    for p in line.parts:
        first, *rest = p.split("\n") if isinstance(p, str) else [p]
        if isinstance(first, str) and rows[-1] and isinstance(rows[-1][-1], str):
            rows[-1][-1] += first
        elif first != "":
            rows[-1].append(first)
        rows += [[x] if x else [] for x in rest]
    return [Line(line.where, tuple(r), n == 0) for n, r in enumerate(rows)]


def read(folders: list[str]) -> Found:
    """The log lines of every .pex file in the folders and their subfolders. Raises SetupError for a folder that isn't
    there, can't be opened or has no .pex file; a script or subfolder that can't be read goes in Found.unread."""
    found = Found()
    scripts: dict[str, pex.Script] = {}
    listings: dict[str, list[str]] = {}
    for folder in folders:
        if not os.path.isdir(folder):
            raise SetupError(f"--scripts {folder} isn't a folder. Give the folder that holds the mod's compiled scripts (.pex).")
        paths = []

        def skipped(e: OSError) -> None:
            if e.filename == folder:
                raise SetupError(f"can't open --scripts {folder}: {e.strerror}. Give a folder you can read.")
            found.unread.append((e.filename, e.strerror))

        for top, dirs, names in os.walk(folder, onerror=skipped):
            dirs.sort()
            paths += [os.path.join(top, n) for n in sorted(names) if n.lower().endswith(".pex")]
        if not paths:
            raise SetupError(f"--scripts {folder} has no compiled script (.pex) in it or its subfolders. Give the folder the "
                             "compiler writes to. Scripts packed in a .ba2 archive must be extracted first.")
        for path in paths:
            try:
                with open(path, "rb") as f:
                    data = f.read()
                # The listing is the same for two compiles of one source; its debug lines change with a comment.
                listing = [x for x in pex.listing(data) if not x.startswith("debug ")]
                for script in pex.scripts(data):
                    scripts.setdefault(script.name.lower(), script)
                    if listings.setdefault(script.name.lower(), listing) != listing:
                        found.unread.append((path, f"another version of the script {script.name} was read first"))
            except OSError as e:
                found.unread.append((path, e.strerror or str(e)))
            except pex.PexError as e:
                found.unread.append((path, str(e)))
    found.scripts = len(scripts)
    found.lines = _Scripts(list(scripts.values())).lines()
    for line in found.lines:
        log.debug("log line %s: %s", line.where, one_line(line.show()))
    return found


# ---------------------------------------------------------------- beside the rules

def _values(gap: Gap) -> tuple[str, str]:
    """Two simple values to try for a gap."""
    kind = gap.type.lower()
    if kind == "bool":
        return "True", "False"
    if kind == "int":
        return "1", "0"
    if kind == "float":
        return "1.000000", "0.000000"
    if kind in ("string", UNKNOWN):
        return "text", ""
    return f"[{gap.type} <Name (01000800)>]", "None"


class _Samples:
    """A log line with simple values put in, as (True and False, true and false) pairs."""

    def __init__(self, line: Line, version: str):
        self.line = line
        gaps = [_values(p) for p in line.parts if isinstance(p, Gap)]
        self.bool = any(isinstance(p, Gap) and p.type.lower() == "bool" for p in line.parts)
        turns = (set(c) for n in range(len(gaps) + 1) for c in itertools.combinations(range(len(gaps)), n))
        self.pairs = []
        for second in itertools.islice(turns, _MAX_SAMPLES):    # first no gap has its second value, then one has, ...
            self._add([g[n in second] for n, g in enumerate(gaps)])
        if version and ("text", "") in gaps:            # a script often holds the mod's version in a property
            self._add([version if g == ("text", "") else g[0] for g in gaps])

    def _add(self, values: list[str]) -> None:
        upper = self._put(values)
        self.pairs.append((upper, self._put([v.lower() if v in ("True", "False") else v for v in values])
                           if self.bool else upper))

    def _put(self, values: list[str]) -> str:
        left = iter(values)
        return (_STAMP if self.line.first else "") + "".join(p if isinstance(p, str) else next(left) for p in self.line.parts)

    def match(self, rx: re.Pattern) -> tuple[str, str] | None:
        """(a sample the rule matches, a note on letter case or "") or None."""
        first = None
        for upper, lower in self.pairs:
            hit = bool(rx.search(upper)), bool(rx.search(lower))
            if hit[0] != hit[1]:
                yes, no = (upper, lower) if hit[0] else (lower, upper)
                return yes, f"but not when the game writes {_changed(yes, no)}"
            if hit[0] and first is None:
                first = upper, ""
        return first


def _changed(yes: str, no: str) -> str:
    """'true instead of True' for each word that differs between two samples of the same line."""
    pairs = dict.fromkeys(f"{b} instead of {a}" for a, b in zip(re.findall(r"\w+", yes), re.findall(r"\w+", no)) if a != b)
    return " and ".join(pairs)


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def _rule_words(rx: str) -> set[str]:
    """The words of a rule's regex: [Tt]rue counts as true, and \\d and the like as nothing."""
    text = re.sub(r"\[(\w)(\w)\]", lambda m: m[1] if m[1].lower() == m[2].lower() else " ", rx)
    text = re.sub(r"\\[A-Za-z0-9]", " ", text)
    return _words(re.sub(r"\\(.)", r"\1", text))


def _nearest(rx: str, lines: list[Line], common: set[str]) -> list[Line]:
    """The lines that share the most text with the rule, closest first (of two that share the same, the one with less
    other text). The words of the file's prefix don't count."""
    want = _rule_words(rx) - common
    scored = []
    for x in lines:
        words = _words(x.fixed()) - common
        shared = sum(map(len, want & words))
        if shared:
            scored.append((-shared, sum(map(len, words - want)), x))
    return [x for _, _, x in sorted(scored, key=lambda t: t[:2])[:_MAX_NEAREST]]


def report(rule_file: dict, folders: list[str], found: Found) -> list[str]:
    """The text `check --scripts` prints after the plan's report."""
    out = ["", f"Log lines of {found.scripts} compiled script{'' if found.scripts == 1 else 's'} in {', '.join(folders)}: "
               f"{len(found.lines)}"]
    out += [f"Not read: {path}: {why}. Its log lines are missing here." for path, why in found.unread]
    if not found.scripts:
        out.append("No script could be read, so there is nothing to compare the rules with.")
        return [one_line(x) for x in out]
    if not found.lines:
        out.append("The scripts that were read never write to the Papyrus log. A likely cause is a release compile: the "
                   "compiler's -release option takes the Debug calls out. Give the folder of a build made without it.")
        return [one_line(x) for x in out]
    out.append("Each rule is shown with the lines it can match. Nothing here says that a rule is wrong: compare them "
               "yourself. {Int}, {Bool} and the like stand for a value, and {...} for a text that wasn't followed. "
               "The game can write a {Bool} as True or as true.")
    prefix = rule_file.get("prefix")
    common = _rule_words(prefix) if isinstance(prefix, str) else set()
    version = rule_file.get("version", "")
    version = version if isinstance(version, str) else ""
    # As in papyrus-log-check: 1.0 doesn't match in 1.0.1, 1.0-beta or 0.1.0.
    whole = rf"(?<![0-9])(?<![0-9]\.){re.escape(version)}(?![.\-]?[0-9A-Za-z])" if version else ""
    samples = [_Samples(x, version) for x in found.lines]
    for kind in ("expect", "forbid"):
        for rule in rule_file.get(kind, []):
            if not isinstance(rule, dict) or not isinstance(rule.get("re"), str):
                out += ["", f"{kind} rule without a 're' text: skipped"]
                continue
            pattern = rule["re"].replace("{version}", re.escape(version))
            out += ["", f"{kind} {rule.get('id', '(no id)')}: {pattern}"]
            try:
                rx = re.compile(rule["re"].replace("{version}", whole))
            except (re.error, OverflowError, RecursionError) as e:
                out.append(f"  not tried: the regex can't be read ({e})")
                continue
            hits = [(s.line, m) for s in samples if (m := s.match(rx))]
            for line, (sample, note) in hits:
                out.append(f"  matches {line.where}: {line.show()}")
                if line.fixed() != line.show():         # a line without a value is its own sample
                    out.append(f"    with {sample}" + (f"  ({note})" if note else ""))
            if hits:
                continue
            near = _nearest(pattern, found.lines, common)
            if near:
                out.append("  no match with the sample values. The lines that share the most text with it, closest first:")
                out += [f"    {x.where}: {x.show()}" for x in near]
            else:
                out.append("  no match with the sample values, and no line shares a word with it"
                           + (" besides the prefix" if common else ""))
    return [one_line(x) if x else x for x in out]
