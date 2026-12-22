"""`edit`: change a plan by command and leave every other byte as it was (FORMAT.md section 8).

A plan is handled as a list of lines that keep their own line endings, so joining them gives the file back byte for
byte. These functions only work out the new text; cli.py checks it, prints the change and writes it."""
from __future__ import annotations

import difflib
import logging
import re

from . import builds, parse
from .model import CHECK_KEYS, Check, Plan, SetupError

log = logging.getLogger("sf-test-plan")

_LINE_RE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")   # the parser's line breaks, kept on their lines
_RECORDED_ID_RE = re.compile(r"(?:^|; )(\d+\.\d+)(?=:| (?:pass|fail|skip)\b|;|$)")


def split_lines(text: str) -> list[str]:
    return _LINE_RE.findall(text)


def _body(line: str) -> str:
    return line.rstrip("\r\n")


def _ending(line: str) -> str:
    return line[len(_body(line)):]


def _eol(lines: list[str]) -> str:
    return next((_ending(x) for x in lines if _ending(x)), "\n")


# ---------------------------------------------------------------- insert

def _headings(text: str) -> list[tuple[int, str]]:
    """(line number, heading text) of every "## " heading outside comments."""
    found = []
    for n, raw, skip in parse._lines(text)[0]:
        m = None if skip else parse._H2_RE.match(raw)
        if m:
            found.append((n, m.group(1).strip()))
    return found


def _find_heading(text: str, before: str, path: str) -> int:
    want = before.strip()
    if want.startswith("##"):
        want = want.lstrip("#").strip()
    heads = _headings(text)
    found = [n for n, t in heads if t.casefold() == want.casefold()]
    if not found and want.isdigit():
        for n, t in heads:
            m = parse._GROUP_RE.match(t)
            if m and int(m.group(1)) == int(want):
                found.append(n)
    if len(found) == 1:
        return found[0]
    listing = ", ".join(f"'{builds.one_line(t)}'" for _, t in heads) or "(none)"
    what = "more than one heading" if found else "no heading"
    raise SetupError(f"{path} has {what} '{builds.one_line(before)}'. Give --before one of its '## ' headings, or a "
                     f"group number: {listing}.")


def insert_group(text: str, group_text: str, before: str, plan_path: str, group_path: str) -> str:
    """text with the group of group_text put before the heading `before`, in the plan's own line endings."""
    at = _find_heading(text, before, plan_path) - 1
    lines = split_lines(text)
    if parse._lines("".join(lines[:at]))[1]:     # a comment is still open where the group would go
        raise SetupError(f"{plan_path}:{at + 1}: a comment ends on the line of this heading, so the new group would land "
                         "inside the comment. Put the heading on a line of its own first.")
    glines, unclosed = parse._lines(group_text)
    if unclosed:
        raise SetupError(f"{group_path}:{unclosed}: this '<!--' comment never closes, so it would hide the rest of "
                         "the plan. Add '-->' where it should end.")
    content = [raw for _, raw, skip in glines if not skip and raw.strip()]
    heads = _headings(group_text)
    first = parse._H2_RE.match(content[0]) if content else None
    if not first or not parse._GROUP_RE.match(first.group(1).strip()) or len(heads) != 1:
        raise SetupError(f"{group_path} should hold one new group: a '## <number> <title>' heading first, then its "
                         "checks, and no other '## ' heading.")
    block = [_body(x) for x in split_lines(group_text.lstrip("﻿"))]
    while block and not block[0].strip():
        block.pop(0)
    while block and not block[-1].strip():
        block.pop()
    eol = _eol(lines)
    gap = [eol] if at and _body(lines[at - 1]).strip() else []
    log.debug("insert: %d lines before line %d of %s", len(block), at + 1, plan_path)
    return "".join(lines[:at] + gap + [x + eol for x in block] + [eol] + lines[at:])


# ---------------------------------------------------------------- smoke marks

def split_ids(values: list[str] | None) -> list[str]:
    """The ids of an option given once or more, each id once."""
    return list(dict.fromkeys(x for v in values or [] for x in re.split(r"[,\s]+", v) if x))


def change_smoke(text: str, plan: Plan, add: list[str], remove: list[str], path: str) -> tuple[str, list[str]]:
    """(the new text, notes) with `smoke: yes` added to the checks in add and taken off the checks in remove."""
    both = [i for i in add if i in remove]
    if both:
        raise SetupError(f"{', '.join(both)} is in both --add and --remove. Give each check once.")
    checks = {c.id: c for c in plan.checks()}
    other = {c.id: "a Log check" for c in plan.log_checks}
    other.update({c.id: "a New Game+ check" for c in plan.ngplus_checks})
    for cid in add + remove:
        if cid not in checks:
            if cid in other:
                raise SetupError(f"{builds.one_line(cid)} is {other[cid]}, which can't be in the smoke test.")
            raise SetupError(f"{path} has no check {builds.one_line(cid)}. Its checks are: {', '.join(checks)}.")
    notes, todo = [], []
    for cid in add:
        if checks[cid].smoke:
            notes.append(f"{cid} is already in the smoke test.")
        else:
            todo.append((checks[cid], True))
    for cid in remove:
        if not checks[cid].smoke:
            notes.append(f"{cid} isn't in the smoke test.")
        else:
            todo.append((checks[cid], False))
    lines = split_lines(text)
    eol = _eol(lines)
    # from the bottom of the file up, so the line numbers still to be used don't move
    for c, on in sorted(todo, key=lambda t: t[0].line, reverse=True):
        _set_smoke(lines, c, on, eol, path)
    return "".join(lines), notes


def _by_hand(lines: list[str], n: int, cid: str, path: str) -> None:
    if "<!--" in lines[n - 1] or "-->" in lines[n - 1]:
        raise SetupError(f"{path}:{n}: the line to change for {cid} holds a comment. Edit its smoke: line by hand.")


def _set_smoke(lines: list[str], c: Check, on: bool, eol: str, path: str) -> None:
    smoke = [n for n, key in c.body if key == "smoke"]
    for n in smoke:
        _by_hand(lines, n, c.id, path)
    if not on:
        for n in reversed(smoke):
            if not _ending(lines[n - 1]) and n > 1:   # the file's last line, with no line ending: keep it that way
                lines[n - 2] = _body(lines[n - 2])
            del lines[n - 1]
        return
    if smoke:   # a "smoke: no" line: change the last one, which is the one that counts
        n = smoke[-1]
        line = lines[n - 1]
        lines[n - 1] = line[:line.index(":") + 1] + " yes" + _ending(line)
        return
    # a key line's indent first: a wrapped line of text may be indented deeper
    body = sorted(c.body, key=lambda b: b[1] not in CHECK_KEYS)
    indent = next((m.group(0) for n, _ in body if (m := re.match(r"[ \t]{2,}|\t[ \t]*", lines[n - 1]))), "  ")
    new = f"{indent}smoke: yes"
    # before the first key line after the Expect text; else after the check's last line
    at = next((n - 1 for n, key in c.body if key in ("log", "logcheck", "note", "id")), None)
    if at is None:
        at = c.body[-1][0] if c.body else c.line
    if _ending(lines[at - 1]):
        lines.insert(at, new + eol)
    else:       # after the file's last line, which has no line ending
        lines[at - 1] += eol
        lines.insert(at, new)


# ---------------------------------------------------------------- guards and the diff

def _content(c: Check) -> tuple:
    return (c.step, c.expect, c.note, c.logcheck, tuple(c.log), c.smoke)


def moved_checks(old: Plan, new: Plan, smoke_ids: list[str]) -> list[str]:
    """Ids of old checks that are gone or read differently in the new plan (a smoke mark asked for aside)."""
    now = {c.id: c for c in new.checks() + new.log_checks + new.ngplus_checks}
    bad = []
    for c in old.checks() + old.log_checks + old.ngplus_checks:
        d = now.get(c.id)
        end = -1 if c.id in smoke_ids else None
        if d is None or _content(c)[:end] != _content(d)[:end]:
            bad.append(c.id)
    return bad


def recorded_ids(rows: list[dict], run: str) -> set[str]:
    """The check ids that the notes of a results file's rows name ("1.2 fail: ...; 2.1: ..."), in the rows of this run
    and the rows that name no run."""
    return {i for r in rows if r.get("run") in (None, "", run) and isinstance(r.get("notes"), str)
            for i in _RECORDED_ID_RE.findall(r["notes"])}


def diff(old: str, new: str, path: str) -> list[str]:
    """The change as unified diff lines, each safe to print."""
    a, b = ([_body(x) for x in split_lines(t.lstrip("﻿"))] for t in (old, new))
    return [builds.one_line(x) for x in difflib.unified_diff(a, b, path, f"{path} (edited)", lineterm="")]
