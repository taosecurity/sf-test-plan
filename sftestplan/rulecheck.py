"""Test papyrus-log-check rules against the lines a script can write (FORMAT.md section 9).

A line from psclines.py is fixed text with gaps. A rule can match it when some value for each gap makes a line its
regex finds, with nothing in the gaps but what a value can hold (Source.step). That is worked out by walking the
regex and the line together, and every hit is then proven: the line with those values put in must match under Python's
own `re`."""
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
_BOOL_RE = re.compile(r"\b(?:true|false)\b", re.I)
_LONG = 40                     # a longer repeat count is treated as "any number", then proven like the rest


# ---------------------------------------------------------------- the regex as a graph

class _Graph:
    """States joined by steps: a step takes one character (a test, a sample, and whether the rule names that very
    character), or none (perhaps with a place)."""

    def __init__(self, pattern: str):
        self.free: list[list[tuple[int, str]]] = []        # state -> (next state, "", "start" or "end")
        self.takes: list[list[tuple]] = []                 # state -> (next state, test, sample, named)
        self.any_case = False                              # whether any part of the rule ignores letter case
        parsed = _parser.parse(pattern)
        op, arg = parsed[0] if len(parsed) else (None, None)
        self.first = chr(arg) if op is _c.LITERAL and not parsed.state.flags & re.I else None   # for speed
        self.start = self._new()
        self.end = self._walk(parsed, self.start, parsed.state.flags)

    def _new(self) -> int:
        self.free.append([])
        self.takes.append([])
        return len(self.free) - 1

    def _take(self, at: int, test, sample: str, named: bool = False) -> int:
        to = self._new()
        self.takes[at].append((to, test, sample, named))
        return to

    def _walk(self, items, at: int, flags: int) -> int:
        for op, arg in items:
            at = self._step(op, arg, at, flags)
        return at

    def _step(self, op, arg, at: int, flags: int) -> int:
        if op is _c.LITERAL:
            ch = chr(arg)
            if flags & re.I:
                self.any_case = True
                return self._take(at, lambda x: x.lower() == ch.lower(), ch, True)
            return self._take(at, lambda x: x == ch, ch, True)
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
                self.takes[to].append((to, lambda x: True, "x", False))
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
    sample: str              # a whole log line that the rule matches
    letters: int             # how many letters of the rule its values supply
    swapped: str             # sample with true/false in the other letter case ("" when no value gives them)
    needs: list              # (the value's own words, the text it must hold) for each text the source doesn't show

    def missing(self) -> int:
        return sum(ch.isalpha() for _, t in self.needs for ch in t)


def _cells(line: Line) -> list:
    out: list = list(_STAMP) if line.stamp else []
    for p in line.parts:
        out += list(p) if isinstance(p, str) else [p]
    return out


def _put(cells: list, texts: dict, outside: str) -> str:
    """The line with each value filled in: from texts, else with outside."""
    return "".join(texts.get(i, outside) if isinstance(c, Gap) else c for i, c in enumerate(cells))


def _find(graph: _Graph, cells: list, source: Source | None) -> tuple[dict[int, str], int] | None:
    """(the text each gap must hold for the rule to match, its letters), with as few letters as can be. A gap holds only
    what a value can hold by the source (without a source, anything)."""
    n = len(cells)
    tail = n
    while tail and isinstance(cells[tail - 1], Gap):
        tail -= 1
    came: dict[tuple, tuple | None] = {}
    any_case = graph.any_case
    # a node is a cell, a state, and the text that the gap is in the middle of (see Source)
    todo = deque((0, (i, graph.start, ""), None) for i in range(n + 1)
                 if graph.first is None or i < n and (isinstance(cells[i], Gap) or cells[i] == graph.first))
    while todo:
        cost, node, back = todo.popleft()
        if node in came:
            continue
        came[node] = back
        i, state, run = node
        if state == graph.end:
            texts: dict[int, str] = {}
            while back is not None:
                node, taken = back
                texts[node[0]] = taken + texts.get(node[0], "")
                back = came[node]
            return texts, cost
        cell = cells[i] if i < n else None
        whole = not isinstance(cell, Gap) or source is None or source.whole(run, any_case)
        if isinstance(cell, Gap):
            for to, _, sample, named in graph.takes[state]:
                runs = source.step(run, sample, any_case) if source and named else [""]
                for r in runs:
                    if named and sample.isalpha():
                        todo.append((cost + 1, (i, to, r), (node, sample)))
                    else:
                        todo.appendleft((cost, (i, to, r), (node, sample)))
            if whole:
                todo.appendleft((cost, (i + 1, state, "\n" if state != graph.start else ""), (node, "")))
        elif cell is not None:
            for to, test, _, _ in graph.takes[state]:
                if test(cell):
                    todo.appendleft((cost, (i + 1, to, "\n"), (node, "")))
        for to, place in graph.free[state]:
            if not (place == "start" and i != 0 or place == "end" and (i < tail or not whole)):
                todo.appendleft((cost, (i, to, run), (node, "")))
    return None


def _hit(rule: "Rule", graph: _Graph, line: Line, cells: list, source: Source, any_text: bool = False) -> Hit | None:
    found = _find(graph, cells, None if any_text else source)
    if found is None:
        return None
    texts, letters = found
    needs = []
    if any_text:
        values = [(cells[i].text, t) for i, t in sorted(texts.items()) if any(ch.isalpha() for ch in t)]
        needs = [(v, t) for v, t in values if not source.holds(t, graph.any_case)] or values

    def swap(m: re.Match) -> str:
        w = m.group()
        return w if w in source.bools else w.title() if w.islower() else w.lower()
    for outside in (_OUTSIDE, ""):
        sample = _put(cells, texts, outside)
        if rule.rx.search(sample):
            swapped = _put(cells, {i: _BOOL_RE.sub(swap, t) for i, t in texts.items()}, outside)
            return Hit(line, sample, letters, swapped if swapped != sample else "", needs)
    rule.unproven = rule.unproven or line       # a lookaround, say, that the sample didn't satisfy
    return None


# ---------------------------------------------------------------- every rule

@dataclass
class Rule:
    id: str
    kind: str                         # "expect" or "forbid"
    rx: re.Pattern
    hits: list                        # the lines that fit it with the fewest letters from their values
    near: Hit | None = None           # else the line that needs the fewest letters the source lacks
    unproven: Line | None = None      # a line that may match, but the sample made for it didn't


def load_rules(data: dict, path: str) -> list[Rule]:
    """The expect and forbid rules, compiled as papyrus-log-check does ({version} is the file's version)."""
    if data.get("logs"):
        raise SetupError(f"{path}: its 'logs' names other logs to check than the Papyrus log, so its rules can't be "
                         "tested against scripts. Leave out --source for this file.")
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
    lines = [(x, _cells(x)) for x in source.lines]
    for r in rules:
        graph = _Graph(r.rx.pattern)
        hits = [h for x, cells in lines if (h := _hit(r, graph, x, cells, source))]
        # a line that ends in a value could hold the text of nearly every rule, so only the lines that fit best count
        fewest = min((h.letters for h in hits), default=0)
        r.hits = [h for h in hits if h.letters == fewest]
        if not hits:
            near = [h for x, cells in lines if (h := _hit(r, graph, x, cells, source, True))]
            r.near = min(near, key=lambda h: (h.missing(), h.letters), default=None)
        log.debug("%s rule %s matches %d log lines", r.kind, one_line(r.id), len(r.hits))
        for h in r.hits:
            log.debug("    %s", _where(h.line))


# ---------------------------------------------------------------- the findings

def _where(line: Line) -> str:
    text = one_line(line.show())
    return f'{one_line(line.path)}:{line.line} "{text if len(text) <= 200 else text[:197] + "..."}"'


def _no_line(r: Rule) -> tuple[str, str]:
    """(code, message) for a rule with no hits. Always a warning: the source can't show what the plugin sets."""
    name = f"{r.kind} rule '{one_line(r.id)}'"
    if r.near is None and r.unproven:
        return "rule-value", (f"can't work out whether {name} matches {_where(r.unproven)}: its 're' has a part, "
                              "such as a lookahead, that needs a real value. Test it on a real log line.")
    if r.near is None:
        return "rule-no-line", (f"no log line in the source can match {name}, so it can only "
                                f"{'pass' if r.kind == 'expect' else 'fail'} on a line that something else writes. Fix its "
                                "'re', or add the folder of the script that writes the line with another --source.")
    values = " and ".join(f'{{{one_line(v)}}} holds text like "{one_line(t)}"' for v, t in r.near.needs)
    match = r.rx.search(r.near.sample)
    if 2 * r.near.missing() > sum(ch.isalpha() for ch in match.group()):
        return "rule-no-line", (f"no log line in the source has the text of {name}. The closest is "
                                f"{_where(r.near.line)}, which it matches only when {values}.")
    return "rule-value", (f"{name} matches {_where(r.near.line)} only when {values}. The source doesn't show that text, "
                          "so check that the game can write it.")


def _overlaps(rules: list[Rule], uses: dict[str, set[str]]) -> list[tuple[Rule, Rule, Hit]]:
    """(rule, other rule, a line both match) for each two rules that get in each other's way. Two expect rules of
    different checks: the one that matches more lines comes first, as it is the one to narrow. A forbid rule and an
    expect rule: only when the forbid rule matches every line the expect rule can pass on, whatever its values are."""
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
            if b.kind == "forbid" and all(b.rx.search(x) for h in a.hits for x in (
                    h.sample, _put(_cells(h.line), {}, _OUTSIDE), _put(_cells(h.line), {}, ""))):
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

    def add(r: Rule, code: str, message: str) -> None:
        plan.problems.append(Problem("warning", code, line.get(r.id, 0), message))

    for r in rules:
        if not r.hits:
            add(r, *_no_line(r))
        elif all(h.swapped and not r.rx.search(h.swapped) for h in r.hits):
            add(r, "rule-case", f"{r.kind} rule '{one_line(r.id)}' takes true or false in one letter case, but "
                "Papyrus can write either (true or True). Use [Tt]rue and [Ff]alse in its 're'.")
    for r, other, h in _overlaps(rules, uses):
        named = f"expect rule '{one_line(other.id)}' (check {', '.join(sorted(uses[other.id]))})"
        if r.kind == "forbid":
            text = f"matches every line of {named}, so that check can't pass without failing this rule"
        else:
            text = f"also matches a line of {named}, so one line answers for both"
        add(r, "rule-also-matches", f"{r.kind} rule '{one_line(r.id)}' {text}: {_where(h.line)}.")
