"""The lines a mod's scripts can write to the Papyrus log, read from their .psc source (FORMAT.md section 9).

Each `Debug.Trace(...)` call becomes one or more templates: the fixed text of its `+` chain, with a Gap for each value
that is only known in the game. A script usually logs through a function of its own (`Log("placed")`, which calls
`Debug.Trace("MyMod: " + asText)`), so a gap that is a parameter is filled from every call of that function.
rulecheck.py tests rules against the templates. Nothing here writes files."""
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
# Debug's own functions that write their text to the Papyrus log as it is, and their other parameters
_TRACES = {"trace", "traceconditional", "traceconditionalglobal", "traceandbox"}
_NOT_TEXT = {"aiseverity", "severity", "showtrace"}
_MAX_DEPTH = 4            # calls followed from a Trace back to the text it writes
_MAX_PER_CALL = 200       # a call that would give more lines than this keeps its gaps


@dataclass(frozen=True)
class Gap:
    """A value in a log line that is only known in the game; text is the script's own words for it."""
    text: str
    var: str = ""         # the name, lower-case, when the value is one plain name
    call: str = ""        # the function's name, lower-case, when the value is one call of a function of the script
    known: tuple = ()     # fixed texts the script gives it


@dataclass
class Line:
    parts: tuple          # str and Gap, in order, without the time the game puts first
    path: str
    line: int
    stamp: bool = True    # False for what follows a line break: the game puts the time only in front of the first line

    def show(self) -> str:
        return "".join(p if isinstance(p, str) else "{" + p.text + "}" for p in self.parts)

    def fixed(self) -> bool:
        """Whether the source shows any letters or digits of the line, in its own text or in a text a value can be."""
        return any(ch.isalnum() for p in self.parts for x in ([p] if isinstance(p, str) else p.known) for ch in x)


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
    """What the scripts can write: lines with text of their own, and the calls whose text is all a value."""
    files: int
    lines: list
    blank: list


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
    name = tokens[0].text.lower() if tokens[0].kind == "id" else ""
    if len(tokens) == 1:
        return Gap(text, var=name)
    whole_call = name and tokens[1].text == "(" and _close(tokens, 1) == len(tokens) - 1
    return Gap(text, call=name if whole_call else "")


class _Reader:
    def __init__(self, scripts: list[Script]):
        self.scripts = {s.name: s for s in scripts}
        self.sites: dict[str, list[Call]] = {}
        self.texts: dict[tuple, tuple] = {}        # (function, gap) -> the gap's known texts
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
        return c.name in _TRACES and (c.qualifier == "debug" or c.qualifier is None and "debug" in script.imports and
                                      self._home(script.name, c.name) is None)

    def calls_of(self, f: Function) -> list[Call]:
        """Every call that may run f. A call on some other object counts for each script with that function, and a
        script's call of its own function also runs the version of a script that extends it."""
        out = []
        for c in self.sites.get(f.name, []):
            caller = c.func.script
            if c.qualifier in (None, "self", "parent"):
                home = self._home(caller.parent if c.qualifier == "parent" else caller.name, f.name)
                if home is None and c.qualifier is None and f.script.name in caller.imports:
                    home = f.script.name
                if home == f.script.name or c.qualifier != "parent" and self._extends(f.script.name, caller.name):
                    out.append(c)
            elif c.qualifier == f.script.name or c.qualifier not in self.scripts and c.qualifier != "debug":
                out.append(c)
        return out

    def _texts(self, tokens: list[Token], f: Function, seen: set) -> list[str]:
        """The fixed texts an expression can give: its own, or those of the function or name it takes them from."""
        out = []
        for p in _template(tokens, f):
            if isinstance(p, str):
                out += [x for x in p.split("\n") if x]
            else:
                out += self._known(p, f, seen)
        return out

    def _known(self, gap: Gap, f: Function, seen: set) -> list[str]:
        """The fixed texts a gap can hold: what the function it calls returns, or what the script sets its name to.
        seen holds the names already followed, as `msg = msg + "x"` leads back to msg."""
        out = []
        local = gap.var and _local(f, gap.var)
        key = (f.script.name, f.name if local else "", gap.call, gap.var)
        if key in seen:
            return out
        seen.add(key)
        if gap.call:
            home = self._home(f.script.name, gap.call)
            for g in self.scripts[home].functions if home else []:
                for i, t in enumerate(g.body):
                    if g.name == gap.call and _is(t, "return"):
                        out += self._texts(_statement(g.body, i + 1), g, seen)
        elif gap.var and gap.var not in {n for n, _ in f.params}:
            sets = [(f, v) for _, v, _ in _assignments(f.body, gap.var)] if local else []
            if not sets:         # a name of the script itself: any of its functions may set it
                everywhere = Function("", f.script, [], f.script.tokens)
                sets = [(everywhere, v) for _, v, _ in _assignments(f.script.tokens, gap.var)]
            if self._record(gap.var, f.script):
                out.append(gap.text)
            for g, v in sets:       # a property's line ends in words such as Auto Const
                stop = next((n for n, t in enumerate(v) if _is(t, "auto", "const", "mandatory", "hidden")), len(v))
                out += self._texts(v[:stop], g, seen)
        elif gap.var:                # a parameter: the texts the function compares it with (asMenuName == "...")
            b = f.body
            out += [_literal(b[i + 2]) for i in range(len(b) - 2)
                    if b[i].text.lower() == gap.var and _is(b[i + 1], "==", "!=") and b[i + 2].kind == "str"]
        return list(dict.fromkeys(out))

    def _record(self, var: str, script: Script) -> bool:
        """Whether var is a property that holds a record. The Creation Kit fills one in by its record's name, and the
        log shows that name, so the property's own name counts as text the line can have."""
        t = script.tokens
        return any(_is(t[i], "property") and t[i + 1].text.lower() == var and
                   not _is(t[i - 1], "string", "int", "float", "bool") for i in range(1, len(t) - 1))

    def fill(self, parts: list, f: Function, line: int, depth: int = 0, seen: tuple = ()) -> list[Line]:
        """The lines `parts` gives when each gap that is a parameter of f is filled from the calls of f."""
        return [x for v in _use_params(_use_locals(parts, f), f) for x in self._fill(v, f, line, depth, seen)]

    def _with_known(self, p: Gap, f: Function) -> Gap:
        key = (id(f), p)
        if key not in self.texts:
            self.texts[key] = p.known or tuple(self._known(p, f, set()))
        return Gap(p.text, p.var, p.call, self.texts[key])

    def _fill(self, parts: list, f: Function, line: int, depth: int, seen: tuple) -> list[Line]:
        parts = [self._with_known(p, f) if isinstance(p, Gap) else p for p in parts]
        here = [Line(_merge(parts), f.script.path, line)]
        names = [n for n, _ in f.params]
        used = {p.var for p in parts if isinstance(p, Gap) and p.var in names and len(_assignments(f.body, p.var)) < 2}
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
                    filled.append(Gap(p.text, known=p.known) if isinstance(p, Gap) else p)
            own = sum(len(x) for x in parts if isinstance(x, str))
            lines = self.fill(filled, c.func, c.line, depth + 1, seen + (f,))
            if len(lines) > _MAX_PER_CALL:
                lines = [Line(_merge(filled), c.func.script.path, c.line)]
            if depth and letters < own:       # the line's text is at the outer call, not where this name comes from
                lines = [Line(x.parts, f.script.path, line) for x in lines]
            out += lines
        return out or here


def _statement(tokens: list[Token], at: int) -> list[Token]:
    """The tokens from `at` to the end of their line."""
    end = next((n for n in range(at, len(tokens)) if tokens[n].kind == "nl"), len(tokens))
    return tokens[at:end]


def _assignments(tokens: list[Token], var: str) -> list[tuple[str, list[Token], bool]]:
    """(operator, value, sure) of each statement that sets var. sure: it declares var, or no If or While is around it."""
    out, depth = [], 0
    for i in range(1, len(tokens) - 1):
        t = tokens[i]
        if t.kind != "id":
            continue
        if tokens[i - 1].kind == "nl":
            depth += _is(t, "if", "while") - _is(t, "endif", "endwhile")
        if tokens[i + 1].text in ("=", "+=") and t.text.lower() == var and tokens[i - 1].kind in ("nl", "id"):
            out.append((tokens[i + 1].text, _statement(tokens, i + 2), depth == 0 or tokens[i - 1].kind == "id"))
    return out


def _local(f: Function, var: str) -> bool:
    """Whether f declares var itself (`String s`): a type word, then the name, at the start of a line."""
    b = f.body
    return any(b[i].kind == "id" and b[i].text.lower() == var and b[i - 1].kind == "id" and b[i - 2].kind == "nl"
               and not _is(b[i - 1], "return", "if", "elseif", "while") for i in range(2, len(b)))


def _use_locals(parts: list, f: Function) -> list:
    """parts with each local variable that is set once put in as its value (and a gap for what `+=` adds later)."""
    out = []
    names = {n for n, _ in f.params}
    for p in parts:
        if isinstance(p, Gap) and p.var and p.var not in names and _local(f, p.var):
            sets = _assignments(f.body, p.var)
            if sets and sets[0][0] == "=" and sets[0][2] and all(op == "+=" for op, *_ in sets[1:]):
                value = _template(sets[0][1], f)
                if any(t.kind == "str" for t in sets[0][1]) or any(isinstance(x, Gap) and x.call for x in value):
                    out += value + ([Gap(p.text + "...", p.var)] if len(sets) > 1 else [])
                    continue
        out.append(p)
    return out


def _use_params(parts: list, f: Function) -> list[list]:
    """parts for each value a parameter of f can have when f sets it once itself (`asText = "MyMod: " + asText`)."""
    out: list[list] = [[]]
    names = {n for n, _ in f.params}
    for p in parts:
        ways = [[p]]
        sets = _assignments(f.body, p.var) if isinstance(p, Gap) and p.var in names else []
        if len(sets) == 1:
            op, value, sure = sets[0]
            new = ([p] if op == "+=" else []) + _template(value, f)
            ways = [new] if sure else [[p], new]
        out = [o + w for o in out for w in ways]
    return out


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


def read_source(folders: list[str]) -> Source:
    """Every line the .psc files in the folders (and their subfolders) can write to the Papyrus log."""
    paths: dict[str, str] = {}
    for folder in folders:
        if not os.path.isdir(folder):
            raise SetupError(f"--source {folder} isn't a folder. Give the folder that holds the mod's .psc files.")
        found = [os.path.join(d, n) for d, _, names in os.walk(folder) for n in names if n.lower().endswith(".psc")]
        if not found:
            raise SetupError(f"--source {folder} has no .psc files. Give the folder that holds the mod's scripts, "
                             "such as Data\\Scripts\\Source\\User.")
        for p in found:
            paths.setdefault(os.path.normcase(os.path.realpath(p)), p)
    scripts = [_parse(p, _read(p)) for _, p in sorted(paths.items())]
    reader = _Reader(scripts)
    lines, blank, seen = [], [], set()
    for s in scripts:
        for f in s.functions:
            for c in f.calls:
                if not reader.writes(c):
                    continue
                text = next((v for n, v in c.args if n not in _NOT_TEXT), [])
                for x in (y for whole in reader.fill(_template(text, f), f, c.line) for y in _physical(whole)):
                    if (x.parts, x.stamp) in seen:
                        continue
                    seen.add((x.parts, x.stamp))
                    (lines if x.fixed() else blank).append(x)
    log.debug("source: %d scripts, %d log lines, %d with no text of their own", len(scripts), len(lines), len(blank))
    return Source(len(scripts), lines, blank)
