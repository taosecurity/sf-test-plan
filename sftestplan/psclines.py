"""The lines a mod's scripts can write to the Papyrus log, read from their .psc source (FORMAT.md section 9).

Each `Debug.Trace(...)` call becomes one or more templates: the fixed text of its `+` chain, with a Gap for each value.
A script usually logs through a function of its own (`Log("placed")`, which calls `Debug.Trace("MyMod: " + asText)`), so
a gap that is a parameter is filled from every call of that function. No other value is worked out: a gap may hold any
of the scripts' quoted texts, also joined together (Source.step), so what this reader doesn't follow makes a rule fit too easily rather than makes
a good rule look wrong. rulecheck.py tests rules against the templates. Nothing here writes files."""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field

from .model import SetupError

log = logging.getLogger("sf-test-plan")

_TOKEN_RE = re.compile(r"""
    (?P<skip> ;/.*?(?:/;|\Z) | ;[^\r\n]* | \{[^}]*\} | \\[ \t]*(?:\r\n|\r|\n) | [ \t\f\v]+ )
  | (?P<nl> \r\n|\r|\n )
  | (?P<str> "(?:\\.|[^"\\\r\n])*" )
  | (?P<id> [A-Za-z_]\w*(?::[A-Za-z_]\w*)* )
  | (?P<num> 0[xX][0-9A-Fa-f]+ | \d+(?:\.\d+)? )
  | (?P<op> [=!<>+\-*/%]= | && | \|\| | . )
""", re.X | re.S)
_ESCAPE_RE = re.compile(r"\\(.)")
_ESCAPES = {"n": "\n", "t": "\t"}
# Debug's own functions that write their text to the Papyrus log: as it is, or with more text around it
_TRACES = {"trace", "traceconditional", "traceconditionalglobal", "traceandbox"}
_TRACES_AROUND = {"tracestack", "tracefunction", "traceself"}
_NOT_TEXT = {"aiseverity", "severity", "showtrace"}      # their other parameters
_MAX_DEPTH = 4            # calls followed from a Trace back to the text it writes
_MAX_PER_CALL = 200       # a call that would give more lines than this keeps its gaps


@dataclass(frozen=True)
class Gap:
    """A value in a log line that is only known in the game; text is the script's own words for it."""
    text: str
    var: str = ""         # the name, lower-case, when the value is one plain name


@dataclass
class Line:
    parts: tuple          # str and Gap, in order, without the time the game puts first
    path: str
    line: int
    stamp: bool = True    # False for what follows a line break: the game puts the time only in front of the first line

    def show(self) -> str:
        return "".join(p if isinstance(p, str) else "{" + p.text + "}" for p in self.parts)

    def only_values(self) -> bool:
        """Whether the line has no letters or digits of its own, only a value."""
        return any(isinstance(p, Gap) for p in self.parts) and not any(
            ch.isalnum() for p in self.parts if isinstance(p, str) for ch in p)


@dataclass
class Token:
    kind: str
    text: str
    line: int
    start: int
    end: int


@dataclass
class Call:
    name: str
    qualifier: str | None     # "debug" in Debug.Trace(...); "?" when it isn't one name; None without a dot
    args: list
    line: int
    func: "Function"


@dataclass
class Function:
    name: str
    script: "Script"
    params: list              # (name, default value's tokens)
    body: list
    calls: list = field(default_factory=list)


@dataclass
class Script:
    path: str
    text: str
    tokens: list
    name: str = ""
    parent: str = ""
    imports: list = field(default_factory=list)
    functions: list = field(default_factory=list)


@dataclass
class Source:
    """What the scripts can write: the log lines, and the texts a value may hold, each on a line of its own."""
    files: int
    lines: list
    texts: str

    def __post_init__(self):
        self.bools = set(re.findall(r"\b(?:true|false)\b", self.texts, re.I))     # written out by a script itself
        self.texts = f"\n{self.texts}\nTrue\nFalse\nNone\ntrue\nfalse\nnone\n"
        self.lower = self.texts.lower()
        self.steps: dict[tuple, list] = {}      # step's answers: every line asks for the same ones
        self.ends: dict[tuple, bool] = {}       # and whole's

    # A value is read one character at a time. `run` is the part of a text that it is in the middle of: it starts with a
    # line break when it began where the text begins, and is "" when what came before isn't known.

    def whole(self, run: str, any_case: bool) -> bool:
        """Whether the value can stop here: a text ends with run."""
        if (run, any_case) not in self.ends:
            self.ends[run, any_case] = run in ("", "\n") or run + "\n" in (self.lower if any_case else self.texts)
        return self.ends[run, any_case]

    def step(self, run: str, ch: str, any_case: bool) -> list[str]:
        """The runs after one more character: the text goes on, or it was whole and the next text, a number or a mark
        follows. None means that no value reads like this."""
        key = run, ch, any_case
        if key in self.steps:
            return self.steps[key]
        texts, ch = (self.lower, ch.lower()) if any_case else (self.texts, ch)
        out = [run + ch] if run + ch in texts else []
        if self.whole(run, any_case):
            if run != "\n" and "\n" + ch in texts:
                out.append("\n" + ch)
            if not ch.isalpha():
                out.append("\n")
        self.steps[key] = out
        return out

    def holds(self, text: str, any_case: bool) -> bool:
        """Whether text can be a part of a value."""
        runs = {""}
        for ch in text:
            runs = {x for r in runs for x in self.step(r, ch, any_case)}
        return bool(runs)


def _tokens(text: str) -> list[Token]:
    out, line = [], 1
    for m in _TOKEN_RE.finditer(text):
        if m.lastgroup != "skip":
            out.append(Token(m.lastgroup, m.group(), line, m.start(), m.end()))
        line += len(re.findall(r"\r\n|\r|\n", m.group()))
    return out


def _is(t: Token, *words: str) -> bool:
    return t.kind in ("id", "op") and t.text.lower() in words


def _split(tokens: list[Token], sep: str) -> list[list[Token]]:
    """tokens cut at each sep outside brackets."""
    out, depth = [[]], 0
    for t in tokens:
        if t.kind == "op":
            depth += (t.text in "([") - (t.text in ")]")
            if t.text == sep and depth == 0:
                out.append([])
                continue
        out[-1].append(t)
    return out


def _close(tokens: list[Token], at: int) -> int:
    """The index of the bracket that closes the one at `at` (or the end of the tokens)."""
    depth = 0
    for i in range(at, len(tokens)):
        if tokens[i].kind == "op":
            depth += (tokens[i].text == "(") - (tokens[i].text == ")")
            if depth == 0:
                return i
    return len(tokens)


def _named(tokens: list[Token]) -> tuple[str, list[Token]]:
    """(name, value) of `asText = "x"`; the name is "" for a plain value."""
    if len(tokens) > 1 and tokens[0].kind == "id" and tokens[1].text == "=":
        return tokens[0].text.lower(), tokens[2:]
    return "", tokens


def _parse(path: str, text: str) -> Script:
    toks = _tokens(text)
    script = Script(path, text, toks)
    i = 0
    while i < len(toks):
        t = toks[i]
        first = i == 0 or toks[i - 1].kind == "nl"
        if first and _is(t, "scriptname", "import") and i + 1 < len(toks):
            if t.text.lower() == "import":
                script.imports.append(toks[i + 1].text.lower())
            else:
                script.name = toks[i + 1].text.lower()
                if i + 3 < len(toks) and _is(toks[i + 2], "extends"):
                    script.parent = toks[i + 3].text.lower()
        elif _is(t, "function", "event"):
            at = i + 1
            while at < len(toks) and toks[at].text != "(" and toks[at].kind != "nl":
                at += 1
            if at < len(toks) and toks[at].text == "(":
                end = _close(toks, at)
                params = []
                for p in _split([x for x in toks[at + 1:end] if x.kind != "nl"], ","):
                    eq = next((n for n, x in enumerate(p) if x.text == "="), len(p))
                    if eq:
                        params.append((p[eq - 1].text.lower(), p[eq + 1:]))
                i = end
                while i < len(toks) and toks[i].kind != "nl" and not _is(toks[i], "native"):
                    i += 1
                if i < len(toks) and toks[i].kind == "nl":      # a native function has no body
                    start = i
                    while i < len(toks) and not _is(toks[i], "endfunction", "endevent"):
                        i += 1
                    f = Function(toks[at - 1].text.lower(), script, params, toks[start:i])
                    f.calls = _calls(f)
                    script.functions.append(f)
        i += 1
    return script


def _calls(f: Function) -> list[Call]:
    out = []
    b = f.body
    for i in range(len(b) - 1):
        if b[i].kind != "id" or b[i + 1].text != "(":
            continue
        qualifier = None
        if i and b[i - 1].text == ".":
            alone = i > 1 and b[i - 2].kind == "id" and (i == 2 or b[i - 3].text != ".")
            qualifier = b[i - 2].text.lower() if alone else "?"
        inside = [t for t in b[i + 2:_close(b, i + 1)] if t.kind != "nl"]
        args = [_named(a) for a in _split(inside, ",")] if inside else []
        out.append(Call(b[i].text.lower(), qualifier, args, b[i].line, f))
    return out


def _literal(t: Token) -> str:
    """What a string token stands for, its escapes read."""
    return _ESCAPE_RE.sub(lambda m: _ESCAPES.get(m.group(1), m.group(1)), t.text[1:-1])


def _template(tokens: list[Token], f: Function, nested: bool = False) -> list:
    """The parts of a text expression: its string literals, and a Gap for each other value of the `+` chain."""
    if len(tokens) == 1 and tokens[0].text.isdigit():
        return [tokens[0].text]
    if not any(t.kind == "str" for t in tokens):
        terms = [tokens] if nested else _split(tokens, "+")      # (aiStage + 1) is a sum; Prefix + asText is text
        return [_gap(t, f) for t in terms if t]
    if any(_is(t, "==", "!=", "&&", "||", "<", ">", "<=", ">=") for t in _flat(tokens)):
        return [_gap(tokens, f)]
    parts = []
    for term in _split(tokens, "+"):
        if len(term) == 1 and term[0].kind == "str":
            parts.append(_literal(term[0]))
        elif len(term) == 1 and term[0].text.isdigit():
            parts.append(term[0].text)
        elif term and term[0].text == "(" and _close(term, 0) == len(term) - 1:
            parts += _template(term[1:-1], f, True)
        elif term:
            parts.append(_gap(term, f))
    return parts


def _flat(tokens: list[Token]) -> list[Token]:
    """The tokens outside every bracket."""
    out, depth = [], 0
    for t in tokens:
        depth -= t.text in (")", "]") and t.kind == "op"
        if depth == 0:
            out.append(t)
        depth += t.text in ("(", "[") and t.kind == "op"
    return out


def _gap(tokens: list[Token], f: Function) -> Gap:
    if len(tokens) == 3 and _is(tokens[1], "as") and _is(tokens[2], "string"):
        tokens = tokens[:1]
    text = " ".join(f.script.text[tokens[0].start:tokens[-1].end].split())
    return Gap(text, tokens[0].text.lower() if len(tokens) == 1 and tokens[0].kind == "id" else "")


class _Reader:
    def __init__(self, scripts: list[Script]):
        self.scripts = {s.name: s for s in scripts}
        self.sites: dict[str, list[Call]] = {}
        for s in scripts:
            for f in s.functions:
                for c in f.calls:
                    self.sites.setdefault(c.name, []).append(c)

    def _defines(self, script: str, name: str) -> bool:
        return script in self.scripts and any(f.name == name for f in self.scripts[script].functions)

    def _home(self, script: str, name: str) -> str | None:
        """The script whose function `name` an unqualified call in `script` runs: its own, else a parent's."""
        seen = set()
        while script in self.scripts and script not in seen:
            if self._defines(script, name):
                return script
            seen.add(script)
            script = self.scripts[script].parent
        return None

    def _extends(self, script: str, base: str) -> bool:
        seen = set()
        while script in self.scripts and script not in seen:
            seen.add(script)
            script = self.scripts[script].parent
            if script == base:
                return True
        return False

    def writes(self, c: Call) -> bool:
        """Whether c calls one of Debug's functions, by its full name or through `Import Debug`."""
        script = c.func.script
        if c.name not in _TRACES | _TRACES_AROUND:
            return False
        return c.qualifier == "debug" or (c.qualifier is None and "debug" in script.imports
                                          and self._home(script.name, c.name) is None)

    def written(self, c: Call) -> list[Line]:
        """The lines a call of one of Debug's functions can write."""
        texts = [_template(v, c.func) for n, v in c.args if n not in _NOT_TEXT]
        if c.name in _TRACES:
            parts = texts[0] if texts else []
        else:
            parts = [x for t in texts for x in (Gap("..."), *t)] + [Gap("...")]
        return self.fill(parts, c.func, c.line)

    def calls_of(self, f: Function) -> list[Call]:
        """Every call that may run f. A call on some other object counts for each script with that function, and a
        script's call of its own function also runs the version of a script that extends it."""
        out = []
        for c in self.sites.get(f.name, []):
            caller = c.func.script
            if c.qualifier in (None, "self", "parent") or c.qualifier in self.scripts:    # Lamp.Log(): Lamp is a script
                start = {None: caller.name, "self": caller.name, "parent": caller.parent}.get(c.qualifier, c.qualifier)
                home = self._home(start, f.name)
                if home is None and c.qualifier is None and f.script.name in caller.imports:
                    home = f.script.name
                if home == f.script.name or c.qualifier != "parent" and self._extends(f.script.name, start):
                    out.append(c)
            elif c.qualifier != "debug":
                out.append(c)
        return out

    def fill(self, parts: list, f: Function, line: int, depth: int = 0, seen: tuple = ()) -> list[Line]:
        """The lines `parts` gives when each gap that is a parameter of f is filled from the calls of f. A parameter
        that f itself sets stays a gap."""
        here = [Line(_merge(parts), f.script.path, line)]
        names = [n for n, _ in f.params]
        used = {p.var for p in parts if isinstance(p, Gap) and p.var in names and not _sets(f, p.var)}
        if not used or depth >= _MAX_DEPTH or f in seen:
            return here
        out = []
        for c in self.calls_of(f):
            values = {}
            for n, (name, default) in enumerate(f.params):
                values[name] = _template(default, f)
            for n, (name, tokens) in enumerate(c.args):
                name = name or (names[n] if n < len(names) else "")
                values[name] = _template(tokens, c.func)
            # a gap that belongs to the function f must not be taken for a name of the calling function
            filled, letters = [], 0
            for p in parts:
                if isinstance(p, Gap) and p.var in used:
                    filled += values.get(p.var, [])
                    letters += sum(len(x) for x in values.get(p.var, []) if isinstance(x, str))
                else:
                    filled.append(Gap(p.text) if isinstance(p, Gap) else p)
            own = sum(len(x) for x in parts if isinstance(x, str))
            lines = self.fill(filled, c.func, c.line, depth + 1, seen + (f,))
            if len(lines) > _MAX_PER_CALL:
                lines = [Line(_merge(filled), c.func.script.path, c.line)]
            if depth and letters < own:       # the line's text is at the outer call, not where this name comes from
                lines = [Line(x.parts, f.script.path, line) for x in lines]
            out += lines
        return out or here


def _sets(f: Function, var: str) -> bool:
    """Whether a statement of f sets var."""
    b = f.body
    return any(b[i].text.lower() == var and b[i - 1].kind == "nl" and b[i + 1].text in ("=", "+=")
               for i in range(1, len(b) - 1))


def _physical(line: Line) -> list[Line]:
    """line cut at its line breaks: papyrus-log-check reads each line of the log on its own."""
    rows: list[list] = [[]]
    for p in line.parts:
        first, *rest = p.split("\n") if isinstance(p, str) else [p]
        rows[-1].append(first)
        rows += [[x] for x in rest]
    return [Line(parts, line.path, line.line, n == 0) for n, r in enumerate(rows) if (parts := _merge(r))]


def _merge(parts: list) -> tuple:
    out: list = []
    for p in parts:
        if isinstance(p, str) and out and isinstance(out[-1], str):
            out[-1] += p
        elif p != "":
            out.append(p)
    return tuple(out)


def _read(path: str) -> str:
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise SetupError(f"can't read the script {path}: {e.strerror}. Check that you can open it.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:       # the Creation Kit saves scripts in the Windows code page
        return data.decode("cp1252", "replace")


def _texts(script: Script) -> list[str]:
    """The script's quoted texts and property names (a property that holds a record writes the record's name, which the
    Creation Kit fills it in by)."""
    t = script.tokens
    names = [t[i + 1].text for i in range(len(t) - 1) if _is(t[i], "property")]
    return [_literal(x) for x in t if x.kind == "str"] + names


def _unreadable(e: OSError):
    raise SetupError(f"can't open the folder {e.filename}: {e.strerror}. Check that you can open it.")


def read_source(folders: list[str]) -> Source:
    """Every line the .psc files in the folders (and their subfolders) can write to the Papyrus log."""
    paths: dict[str, str] = {}
    for folder in folders:
        if not os.path.isdir(folder):
            raise SetupError(f"--source {folder} isn't a folder. Give the folder that holds the mod's .psc files.")
        found = [os.path.join(d, n) for d, _, names in os.walk(folder, onerror=_unreadable) for n in names
                 if n.lower().endswith(".psc")]
        if not found:
            raise SetupError(f"--source {folder} has no .psc files. Give the folder that holds the mod's scripts, "
                             "such as Data\\Scripts\\Source\\User.")
        for p in found:
            paths.setdefault(os.path.normcase(os.path.realpath(p)), p)
    scripts = [_parse(p, _read(p)) for _, p in sorted(paths.items())]
    reader = _Reader(scripts)
    lines = {}
    for c in (c for s in scripts for f in s.functions for c in f.calls if reader.writes(c)):
        for x in (y for whole in reader.written(c) for y in _physical(whole)):
            lines.setdefault((x.parts, x.stamp), x)
    log.debug("source: %d scripts, %d log lines", len(scripts), len(lines))
    return Source(len(scripts), list(lines.values()), "\n".join(dict.fromkeys(x for s in scripts for x in _texts(s))))
