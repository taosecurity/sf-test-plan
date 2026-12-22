"""Test papyrus-log-check rules against the lines a script can write (FORMAT.md section 9).

A line from psclines.py is fixed text with gaps. A rule can match it when some value for each gap makes a line its
regex finds. That is worked out by walking the regex and the line together, counting the letters a gap would have to
supply, and every hit is then proven: the line with those values put in must match under Python's own `re`."""
from __future__ import annotations

import logging
import re
from collections import deque
from dataclasses import dataclass
from re import _constants as _c, _parser     # the parsed form of a regex: the same parser re.compile uses

from .builds import one_line
from .model import Plan, Problem, SetupError
from .psclines import Gap, Line, Source

log = logging.getLogger("sf-test-plan")

_STAMP = "[00:00:00] "         # the game puts the time in front of every line
_OUTSIDE = "\u2026"            # stands for a value the rule doesn't look at
_SAMPLES = "1xX -_.A(\"[<:,/"   # values tried for "any character but ..." and the like
_WORD_RE = re.compile(r"[^\W\d_]+")
_ANY_WORD_RE = re.compile(r"x+")    # letters that only stand for "any letter" (see _SAMPLES)
_BOOL_RE = re.compile(r"\b(?:true|false)\b", re.I)
_VALUE_WORDS = {"true", "false", "none"}      # words a value often writes, so a rule may expect them in a gap
_VALUE_LETTERS = set("".join(_VALUE_WORDS) + "x")
_LONG = 40                     # a longer repeat count is treated as "any number", then proven like the rest


# ---------------------------------------------------------------- the regex as a graph

class _Graph:
    """States joined by steps: a step takes one character (a test and a sample), or none (perhaps with a place)."""

    def __init__(self, pattern: str):
        self.free: list[list[tuple[int, str]]] = []        # state -> (next state, "", "start" or "end")
        self.takes: list[list[tuple]] = []                 # state -> (next state, test, sample)
        parsed = _parser.parse(pattern)
        op, arg = parsed[0] if len(parsed) else (None, None)
        self.first = chr(arg) if op is _c.LITERAL and not parsed.state.flags & re.I else None   # for speed
        self.start = self._new()
        self.end = self._walk(parsed, self.start, parsed.state.flags)

    def _new(self) -> int:
        self.free.append([])
        self.takes.append([])
        return len(self.free) - 1

    def _take(self, at: int, test, sample: str) -> int:
        to = self._new()
        self.takes[at].append((to, test, sample))
        return to

    def _walk(self, items, at: int, flags: int) -> int:
        for op, arg in items:
            at = self._step(op, arg, at, flags)
        return at

    def _step(self, op, arg, at: int, flags: int) -> int:
        if op is _c.LITERAL:
            ch = chr(arg)
            if flags & re.I:
                return self._take(at, lambda x: x.lower() == ch.lower(), ch)
            return self._take(at, lambda x: x == ch, ch)
        if op in (_c.NOT_LITERAL, _c.ANY, _c.IN):
            test = _class_test(op, arg, flags)
            return self._take(at, test, _sample(op, arg, test))
        if op is _c.SUBPATTERN:
            _, add, remove, items = arg
            return self._walk(items, at, (flags | add) & ~remove)
        if op is _c.ATOMIC_GROUP:
            return self._walk(arg, at, flags)
        if op is _c.BRANCH:
            end = self._new()
            for items in arg[1]:
                self.free[self._walk(items, at, flags)].append((end, ""))
            return end
        if op in (_c.MAX_REPEAT, _c.MIN_REPEAT, _c.POSSESSIVE_REPEAT):
            low, high, items = arg
            for _ in range(min(low, _LONG)):
                at = self._walk(items, at, flags)
            if high is not _c.MAXREPEAT and high <= _LONG:
                end = self._new()
                for _ in range(high - low):
                    self.free[at].append((end, ""))
                    at = self._walk(items, at, flags)
                self.free[at].append((end, ""))
                return end
            loop = self._new()
            self.free[at].append((loop, ""))
            self.free[self._walk(items, loop, flags)].append((loop, ""))
            return loop
        to = self._new()
        if op is _c.AT and arg in (_c.AT_BEGINNING, _c.AT_BEGINNING_STRING):
            self.free[at].append((to, "start"))
        elif op is _c.AT and arg in (_c.AT_END, _c.AT_END_STRING):
            self.free[at].append((to, "end"))
        else:       # \b, a lookaround or a back-reference: let it through here; the proof decides
            self.free[at].append((to, ""))
            if op in (_c.GROUPREF, _c.GROUPREF_EXISTS):
                self.takes[to].append((to, lambda x: True, "x"))
        return to


def _class_test(op, arg, flags: int):
    if op is _c.ANY:
        return (lambda x: True) if flags & re.S else (lambda x: x != "\n")
    if op is _c.NOT_LITERAL:
        no = chr(arg)
        return (lambda x: x.lower() != no.lower()) if flags & re.I else (lambda x: x != no)
    negate = arg[0][0] is _c.NEGATE
    singles, ranges, kinds = set(), [], []
    for kind, value in arg[negate:]:
        if kind is _c.LITERAL:
            singles.add(chr(value))
        elif kind is _c.RANGE:
            ranges.append((chr(value[0]), chr(value[1])))
        else:
            kinds.append(_KINDS[value])
    known: dict[str, bool] = {}

    def test(x: str) -> bool:
        if x not in known:
            tries = {x, x.lower(), x.upper()} if flags & re.I else {x}
            known[x] = negate != any(y in singles or any(a <= y <= b for a, b in ranges) or any(k(y) for k in kinds)
                                     for y in tries)
        return known[x]
    return test


_KINDS = {
    _c.CATEGORY_DIGIT: str.isdecimal, _c.CATEGORY_NOT_DIGIT: lambda x: not x.isdecimal(),
    _c.CATEGORY_SPACE: str.isspace, _c.CATEGORY_NOT_SPACE: lambda x: not x.isspace(),
    _c.CATEGORY_WORD: lambda x: x.isalnum() or x == "_",
    _c.CATEGORY_NOT_WORD: lambda x: not (x.isalnum() or x == "_"),
}


def _sample(op, arg, test) -> str:
    """A character the class takes, for a gap: the first one of a plain list such as [Tt], or of [3-6]."""
    if op is _c.IN and arg[0][0] is not _c.NEGATE:
        first = next((v if k is _c.LITERAL else v[0] for k, v in arg if k in (_c.LITERAL, _c.RANGE)), None)
        if first is not None and (all(k is _c.LITERAL for k, _ in arg) or not any(test(x) for x in _SAMPLES)):
            return chr(first)
    return next((x for x in _SAMPLES if test(x)), "x")


# ---------------------------------------------------------------- one rule, one line

@dataclass
class Hit:
    line: Line
    sample: str                       # a whole log line that the rule matches
    needs: list                       # (cell, the value's own words, the text it must hold) for text not seen in the source
    swapped: str = ""                 # sample with true/false in the other letter case, when a value gives them
    others: tuple = ()                # sample with other values the rule takes, such as OFF for ON

    def letters(self) -> int:
        return sum(len(w) for *_, t in self.needs for w in _words(t))


def _cells(line: Line) -> list:
    out: list = list(_STAMP) if line.stamp else []
    for p in line.parts:
        out += list(p) if isinstance(p, str) else [p]
    return out


def _letters(cells: list) -> list:
    """For each cell that is a gap, the letters it plainly can hold (for speed: _may_hold decides)."""
    return [_VALUE_LETTERS.union("".join(c.known).lower()) if isinstance(c, Gap) else None for c in cells]


def _find(graph: _Graph, cells: list, letters: list | None) -> dict[int, str] | None:
    """The text each gap must hold for the rule to match, with as few letters as can be. letters limits what a gap
    may hold (see _letters); None lets it hold anything."""
    n = len(cells)
    tail = n
    while tail and isinstance(cells[tail - 1], Gap):
        tail -= 1
    came: dict[tuple, tuple | None] = {}
    todo = deque((0, (i, graph.start), None) for i in range(n + 1)
                 if graph.first is None or i < n and (isinstance(cells[i], Gap) or cells[i] == graph.first))
    while todo:
        cost, node, back = todo.popleft()
        if node in came:
            continue
        came[node] = back
        i, state = node
        if state == graph.end:
            texts: dict[int, str] = {}
            while back is not None:
                node, taken = back
                texts[node[0]] = taken + texts.get(node[0], "")
                back = came[node]
            return texts
        cell = cells[i] if i < n else None
        if isinstance(cell, Gap):
            for to, _, sample in graph.takes[state]:
                if (i, to) in came:
                    continue
                if not sample.isalpha():
                    todo.appendleft((cost, (i, to), (node, sample)))
                elif letters is None or sample.lower() in letters[i]:
                    todo.append((cost + 1, (i, to), (node, sample)))
            if (i + 1, state) not in came:
                todo.appendleft((cost, (i + 1, state), (node, "")))
        elif cell is not None:
            for to, test, _ in graph.takes[state]:
                if (i + 1, to) not in came and test(cell):
                    todo.appendleft((cost, (i + 1, to), (node, "")))
        for to, place in graph.free[state]:
            if place == "start" and i != 0 or place == "end" and i < tail:
                continue
            if (i, to) not in came:
                todo.appendleft((cost, (i, to), (node, "")))
    return None


def _words(text: str) -> list[str]:
    """The words of text that a rule asks for by name, in lower case."""
    return [w for w in _WORD_RE.findall(text.lower()) if not _ANY_WORD_RE.fullmatch(w)]


def _may_hold(gap: Gap, text: str) -> bool:
    """Whether the value can plainly be this text: numbers, marks, true/false/None, or texts the script gives it."""
    rest = text.lower()
    known = [k.lower() for k in gap.known if _words(k)]
    for k in sorted(known, key=len, reverse=True):
        rest = rest.replace(k, " ")
    # the rule may also start or stop partway through one of the texts
    ends = [k[n:] for k in known for n in range(1, len(k)) if rest.startswith(k[n:]) and _words(k[n:])]
    rest = rest[len(max(ends, key=len, default="")):]
    starts = [k[:n] for k in known for n in range(1, len(k)) if rest.endswith(k[:n]) and _words(k[:n])]
    rest = rest[:len(rest) - len(max(starts, key=len, default=""))]
    return any(rest in k for k in known) or all(w in _VALUE_WORDS for w in _words(rest))


def _other_values(gap: Gap, text: str) -> list[str]:
    """Values the gap can have in place of text: the script's own, true and false, and another number."""
    return [*gap.known, *(("true", "True", "false", "False") if _BOOL_RE.search(text) else ()), re.sub(r"\d", "0", text)]


def _hit(rule: "Rule", graph: _Graph, line: Line, cells: list, letters: list | None) -> Hit | None:
    texts = _find(graph, cells, letters)
    if texts is None:
        return None
    rx = rule.rx
    for outside in (_OUTSIDE, ""):
        def put(values: dict):
            return "".join(values.get(i, outside) if isinstance(c, Gap) else c for i, c in enumerate(cells))
        if rx.search(put(texts)):
            needs = []
            for i, t in sorted(texts.items()):
                if t and not _may_hold(cells[i], t):       # the rule may also take a text the script does give
                    text = next((k for k in cells[i].known if rx.search(put({**texts, i: k}))), None)
                    if text is None:
                        needs.append((i, cells[i].text, t))
                    else:
                        texts[i] = text
            sample = put(texts)
            swapped = put({i: _BOOL_RE.sub(lambda m: m.group().title() if m.group().islower() else m.group().lower(), t)
                           for i, t in texts.items()})
            others = [s for i, t in texts.items() if t for v in _other_values(cells[i], t)
                      if (s := put({**texts, i: v})) != sample and rx.search(s)]
            return Hit(line, sample, needs, swapped if swapped != sample else "", tuple(others))
    rule.unproven = rule.unproven or line       # a lookaround, say, that the sample didn't satisfy
    return None


def _plain_hit(rule: "Rule", graph: _Graph, line: Line, cells: list, letters: list) -> Hit | None:
    """The hit that needs nothing the source doesn't show. When a value can't hold the text the search gave it, the
    search runs again without that value, so the text is looked for in every value of the line."""
    letters = list(letters)
    while (h := _hit(rule, graph, line, cells, letters)) and h.needs:
        for i, _, _ in h.needs:
            letters[i] = _VALUE_LETTERS if letters[i] != _VALUE_LETTERS and letters[i] else set()
    return h


# ---------------------------------------------------------------- every rule

@dataclass
class Rule:
    id: str
    kind: str                         # "expect" or "forbid"
    rx: re.Pattern
    hits: list                        # lines whose fixed text gives all the rule's text
    near: Hit | None = None           # else the line that needs the fewest letters from its values
    unproven: Line | None = None      # a line that may match, but the sample made for it didn't
    untested: bool = False            # the source has a call that writes only a value, so it may write the rule's text


def load_rules(data: dict, path: str) -> list[Rule]:
    """The expect and forbid rules, compiled as papyrus-log-check does ({version} is the file's version)."""
    version = data.get("version")
    out = []
    for kind in ("expect", "forbid"):
        for r in data.get(kind, []):
            if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not isinstance(r.get("re"), str):
                raise SetupError(f"{path}: a rule in '{kind}' has no 'id' or no 're' text, so it can't be tested "
                                 "against the source. Give it both.")
            pattern = r["re"].replace("{version}", re.escape(version if isinstance(version, str) else ""))
            try:
                out.append(Rule(r["id"], kind, re.compile(pattern), []))
            except (re.error, RecursionError, OverflowError) as e:
                raise SetupError(f"{path}: the regex of {kind} rule '{one_line(r['id'])}' can't be used: {e}. Fix its 're'.")
    return out


def test_rules(rules: list[Rule], source: Source) -> None:
    """Fill in each rule's hits, or its nearest line when it has none."""
    lines = [(x, c, _letters(c)) for x in source.lines for c in [_cells(x)]]
    for r in rules:
        graph = _Graph(r.rx.pattern)
        for x, cells, letters in lines:
            h = _plain_hit(r, graph, x, cells, letters)
            if h:
                r.hits.append(h)
        if not r.hits:
            for x, cells, _ in lines:
                h = _hit(r, graph, x, cells, None)
                if h and not h.needs:
                    r.hits.append(h)
                elif h and (r.near is None or h.letters() < r.near.letters()):
                    r.near = h
        r.untested = bool(source.blank)
        log.debug("%s rule %s matches %d log lines", r.kind, one_line(r.id), len(r.hits))
        for h in r.hits:
            log.debug("    %s", _where(h.line))


# ---------------------------------------------------------------- the findings

def _where(line: Line) -> str:
    text = one_line(line.show())
    return f'{one_line(line.path)}:{line.line} "{text if len(text) <= 200 else text[:197] + "..."}"'


def _no_line(r: Rule, named: bool) -> tuple[str, str, str]:
    name = f"{r.kind} rule '{one_line(r.id)}'"
    if r.near is None and r.unproven:
        return "warning", "rule-value", (f"can't work out whether {name} matches {_where(r.unproven)}: its 're' has a part, "
                                         "such as a lookahead, that needs a real value. Test it on a real log line.")
    if r.near is None:
        if r.kind == "forbid":
            return "warning", "rule-no-line", (f"no log line in the source can match {name}, so it can only fail on a line "
                                               "the game or another mod writes. Check that this is what it is for.")
        if r.untested:
            return "warning", "rule-no-line", (f"no log line in the source has the text of {name}, unless a call under "
                                               "'Not tested' below writes it. Check its 're' against that call.")
        return "error" if named else "warning", "rule-no-line", (
            f"no log line in the source can match {name}, so it can never pass. Fix its 're', or add the folder of the "
            "script that writes the line with another --source.")
    values = " and ".join(f'{{{one_line(v)}}} holds text like "{one_line(t)}"' for _, v, t in r.near.needs)
    match = r.rx.search(r.near.sample)
    most = 2 * r.near.letters() > sum(ch.isalpha() for ch in match.group())
    if most:
        return "warning", "rule-no-line", (f"no log line in the source has the text of {name}. The closest is "
                                           f"{_where(r.near.line)}, which it matches only when {values}.")
    return "warning", "rule-value", (f"{name} matches {_where(r.near.line)} only when {values}. The source doesn't show "
                                     "that text, so check that the game can write it.")


def _overlaps(rules: list[Rule], uses: dict[str, set[str]]) -> list[tuple[Rule, Rule, Hit]]:
    """(rule, other rule, a line both match) for each two rules that get in each other's way. Two expect rules of
    different checks: the one that matches more lines comes first, as it is the one to narrow. A forbid rule and an
    expect rule: only when the forbid rule matches every line the expect rule can pass on."""
    out = []
    named = [r for r in rules if r.kind == "expect" and r.id in uses and r.hits]
    for n, a in enumerate(named):
        for b in named[n + 1:]:
            if uses[a.id] == uses[b.id]:
                continue
            shared = [h for h in b.hits if a.rx.search(h.sample)] or [h for h in a.hits if b.rx.search(h.sample)]
            if shared:
                out.append((a, b, shared[0]) if len(a.hits) >= len(b.hits) else (b, a, shared[0]))
        for b in rules:
            if b.kind == "forbid" and all(b.rx.search(s) for h in a.hits for s in (h.sample, *h.others)):
                out.append((b, a, a.hits[0]))
    return out


def apply(plan: Plan, data: dict, path: str, source: Source) -> None:
    """Test the rules of a rule file against the source, and add what is wrong to the plan's problems."""
    rules = load_rules(data, path)
    test_rules(rules, source)
    uses: dict[str, set[str]] = {}
    line: dict[str, int] = {}
    for c in plan.checks() + plan.log_checks + plan.ngplus_checks:
        for rid in c.log:
            uses.setdefault(rid, set()).add(c.id)
            line.setdefault(rid, c.line)

    def add(r: Rule, level: str, code: str, message: str) -> None:
        plan.problems.append(Problem(level, code, line.get(r.id, 0), message))

    for r in rules:
        if not r.hits:
            add(r, *_no_line(r, r.id in uses))
        elif all(h.swapped and not r.rx.search(h.swapped) for h in r.hits):
            add(r, "warning", "rule-case", f"{r.kind} rule '{one_line(r.id)}' takes true or false in one letter case, but "
                "Papyrus can write either (true or True). Use [Tt]rue and [Ff]alse in its 're'.")
    for r, other, h in _overlaps(rules, uses):
        named = f"expect rule '{one_line(other.id)}' (check {', '.join(sorted(uses[other.id]))})"
        if r.kind == "forbid":
            text = f"matches every line of {named}, so that check can't pass without failing this rule"
        else:
            text = f"also matches a line of {named}, so one line answers for both"
        add(r, "warning", "rule-also-matches", f"{r.kind} rule '{one_line(r.id)}' {text}: {_where(h.line)}.")
