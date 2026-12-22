# sf-test-plan formats

This file is the contract between the plan file, the builder, the page and other tools. Format version 1 (sf-test-plan 0.1.0).

## 1. The test plan (Markdown)

A plan is a UTF-8 text file, usually named `<Mod>.testplan.md`. It reads well as plain Markdown and on GitHub.

```markdown
# Beacon Mod test plan
run: beacon-0.1.0
mod: Beacon Mod
version: 0.1.0
zip: BeaconMod-0.1.0.zip

Free text here is the page's introduction. It can be several paragraphs.

## Before you start
- Install BeaconMod-0.1.0.zip with your mod manager.
- Turn on Papyrus logging (see the mod's README).

## 1 Install and load
Text right after a group heading is the group's introduction.

- [ ] Start a new game.
  Expect: no error message.
  smoke: yes
- [ ] Open Settings > Gameplay.
  Expect: a "Beacon" group with "Show Debug Messages (PC only)".

## 2 Main feature
- [ ] Type `player.additem 0001A2B3 1` in the console.
  Expect: a beacon in your inventory.
  log: placed, beacon-ready
  id: 2.1
```

### Rules

1. **Title.** The first `# ` line is the title. It is required.
2. **Header keys.** `key: value` lines right after the title (a blank line between the title and the first key is allowed). A blank line after the keys ends the header, so a later line such as `Warning: back up your saves.` is introduction text. Keys are case-insensitive.
   - `run` (required): a short id for this test round, such as `beacon-0.1.0`. Marks are saved under it, so a new build gets a new `run` and starts with empty marks. Allowed characters: letters, digits, `.`, `_`, `-`; 1 to 64 characters.
   - `mod`, `version`, `zip` (optional): shown in the page's facts box. `check-build` reads `zip` as the tested zip, relative to the plan's folder; a network path there (starting with `\\`, `//` or `\??\`) is refused.
   - `ngplus` (optional): the shared New Game+ page, as an `http://` or `https://` address or a path relative to this page (see 14). Any other value (another scheme such as `javascript:`, a drive path such as `C:\...`, a `//host` address) is an error (`bad-ngplus`).
   - Any other header key is a warning (`unknown header key`).
3. **Introduction.** Any text after the header and before the first `## ` heading. Markdown inline only (see 6).
4. **Before you start.** A `## Before you start` heading (case-insensitive) holds a bullet list (`- ` or `* `). It becomes the numbered setup list. Its items are not checks.
5. **Groups.** `## <n> <title>`, where `<n>` is a whole number. Group numbers must be unique, and they need not be in order or without gaps. A `## ` heading without a number (other than Before you start) is an error. Text after the heading and before the first check is the group's introduction.
6. **Checks.** `- [ ] <step>` (also `- [x]`, `* [ ]`; the box state in the file is ignored). Indented lines (2 or more spaces, or a tab) right after it belong to the check:
   - `Expect: <text>`: what the tester should see. Optional. Several `Expect:` lines join with a space.
   - `smoke: yes`: the check is in the smoke test (see 7). `smoke: no` is the default.
   - `log: <rule id>[, <rule id> ...]`: papyrus-log-check rule ids that also prove this check.
   - `note: <text>`: a hint shown under the step in muted text.
   - `id: <g>.<n>`: pins the check's id. `<g>` must equal the group number.
   - `logcheck: <text>`: something to check in the logs for this check (see 13).
   - Any other indented line that isn't `key:` continues the field above it (the step, its Expect, its note or its logcheck text), joined with a space. So does an unindented line right after the check with no blank line between (Markdown's lazy continuation), unless it starts a new bullet. An indented `key:` with an unknown key is a warning, and the line is kept as step text.
7. **Ids.** By default a check's id is `<group>.<position>` (1-based, counting checks in that group). A pinned `id:` overrides it. Ids must be unique; a duplicate is an error. Later default ids don't move when an earlier check is pinned.
8. **Smoke test.** If any check has `smoke: yes`, the page shows those checks first, in file order, in a "Smoke test" box, and the rest fold into "Deep checks (optional)". A smoke list of more than 12 checks is a warning.
9. **Inline Markdown** allowed in the intro, group intros, steps, Expect and notes: `` `code` ``, `**bold**`, `*italic*`, `[text](https://...)` (http and https links only). Everything else is shown as literal text. Raw HTML is never passed through: `<` and `&` are escaped.
10. **Comments.** Text inside `<!-- ... -->` is ignored, also across lines. A comment that never closes hides the rest of the file and gives an `unclosed-comment` warning.
11. **Copy buttons.** A `` `code` `` span whose whole text is a console or PowerShell command (the `COMMAND_PATTERN` in `sftestplan/model.py`) gets a Copy button on the page.
12. **Log checks.** A `## Log checks` heading (case-insensitive) holds checks that someone checks in the logs after play, not on the page. They use the usual `- [ ]` lines with `Expect:`, `log:`, `note:`, `logcheck:` and `id:`, and text before the first one is the section's introduction. The page shows them as a table "Checks in the logs" with no Pass/Fail control, and they never count in the tally, the export or the results row. Their ids are `L.1`, `L.2`, ... in file order; a pinned `id:` may be `L.<n>` or any `<g>.<n>` that no other check uses (so a converted plan keeps its old numbers). `smoke: yes` there is an error (`smoke-log-check`), and a Log checks section with no checks is an `empty-group` warning. A plan still needs at least one ordinary check.
13. **Check in the log.** `logcheck: <text>` on an ordinary check shows a muted line "Check in the log: <text>" under the step. Use it when part of a check is proved by the log and someone must read the log for it; `log:` ids are for lines `sf-test-plan logs` can check by itself.
14. **New Game+.** A `## New Game+` heading (also `## NG+`, case-insensitive) holds the mod's own New Game+ checks, in the usual `- [ ]` syntax with `Expect:`, `log:`, `note:` and `logcheck:`; text before the first one is the section's introduction. They are left off the mod's page. When the header has `ngplus:`, the page shows a line "New Game+ checks for this mod are on the shared New Game+ page" with that link. An `id:` there is an error (`bad-id`), because `sf-test-plan ngplus` numbers the checks in the shared plan; `smoke:` there is a warning and is ignored. An empty section is fine: it means the shared crossing checks cover the mod. `sf-test-plan ngplus --base <base plan> --order <order.json> --out <shared plan> [--force] <plan> ...` writes one shared plan: the base plan's title, `run:`, Before you start and groups first (with their numbers, ids and smoke checks), then one group per mod that has New Game+ checks, titled with the mod's `mod:` name and starting "Skip this group if the mod isn't installed.", then the base's Log checks. Its introduction gains "This page covers N mods." The order file is a JSON list of mod names: a mod's group number is the base's highest group number plus its 1-based place in the list, new mods are added at the end (the file is created if missing, and written only when it changes), and a mod that left keeps its place, so saved marks never move when mods come and go. A new base group numbered above the base's highest group moves every mod's group, and saved marks for those groups then show on the wrong checks, so add later shared checks at the end of an existing base group. Exit codes: 0 written; 1 a plan has errors (nothing is written); 2 bad input, such as a plan with no `mod:`, one mod given twice, a base plan with its own New Game+ section (put those checks in a numbered base group), a bad order file, an `--out` that is one of the inputs or that exists without `--force`, a read-only `--out` or a symbolic link. `--help` exits 0. Then run `sf-test-plan build` on the shared plan.

### Problems `check` reports

Each problem has a level (`error` or `warning`), the file, the line number, and a message that says the fix.

| Code | Level | When |
|---|---|---|
| `no-title` | error | no `# ` line |
| `no-run` | error | no `run:` key |
| `bad-run` | error | `run` has characters outside the allowed set or is too long |
| `group-no-number` | error | a `## ` heading other than Before you start, Log checks and New Game+ has no number |
| `dup-group` | error | two groups share a number |
| `dup-id` | error | two checks share an id |
| `bad-id` | error | a pinned id isn't `<g>.<n>` or its group part doesn't match, or a New Game+ check has `id:` |
| `bad-ngplus` | error | the `ngplus:` header value isn't an http(s) address or a relative path |
| `orphan-key` | error | an indented `Expect:`/`smoke:`/`log:`/`logcheck:`/`note:`/`id:` line with no check above it |
| `no-checks` | error | the plan has no checks |
| `check-outside-group` | error | a `- [ ]` line before the first group or under Before you start |
| `empty-group` | warning | a group, or the Log checks section, has no checks |
| `smoke-log-check` | error | a check under Log checks has `smoke: yes` |
| `unknown-key` | warning | an unknown header key or check key, or `smoke:` on a New Game+ check |
| `big-smoke` | warning | more than 12 smoke checks |
| `unclosed-comment` | warning | a `<!--` with no `-->` after it |
| `unknown-log-id` | error | (only with `--rules`) a `log:` id not in the rule file's `expect` or `forbid` ids |
| `style-smoke` | style file's `level` | (only with `--style`) the number of smoke checks is outside the style file's `smoke` `min` and `max` |
| `style-date` | style file's `level` | (only with `--style` and `iso_dates`) a date isn't written as YYYY-MM-DD |
| `style-sentence` | style file's `level` | (only with `--style` and `full_sentences`) a step, Expect, note, logcheck, setup item or introduction paragraph isn't a full sentence |
| `style-banned` | style file's `level` | (only with `--style`) a word or phrase on the style file's `banned` list |
| `rule-no-line` | warning | (only with `--source`) no log line in the source has a rule's text (see 9) |
| `rule-value` | warning | (only with `--source`) a rule fits a line only when a value holds text the source doesn't show, or it can't be worked out (see 9) |
| `rule-also-matches` | warning | (only with `--source`) one line answers for two rules (see 9) |
| `rule-case` | warning | (only with `--source`) a rule takes true or false in one letter case only (see 9) |

Exit codes for `check` and `build`: 0 = no errors (warnings allowed), 1 = errors, 2 = the file can't be read or the options are wrong.

## 2. The page

`build` writes one HTML file with the CSS and the script inline. It loads nothing from the network. The builder embeds:

- `<script type="application/json" id="tp-config">{"format":"sf-test-plan-page/1","run":...,"title":...,"tool":"sf-test-plan 0.1.0"}</script>`
- Each check as `<li class="check" data-id="2.1" data-group="2" data-smoke="0|1" data-log="placed beacon-ready">` holding `<div class="what"><div>step html</div><div class="expect">Expect: ...</div><div class="hint">note</div></div>`. The script adds the Pass/Fail/Skip control and the note box.
- `<span id="saved" class="saved"></span>` for the save status, the tally bar `<div class="bar" id="tally" data-total="N">`, and the toolbar `<div class="tools" id="tools">` holding `button`s with `data-act="export|import|copy|reset"` and a hidden `<input type="file" id="importfile" accept=".json,application/json">`.
- Smoke checks inside `<section id="smoke">`, the rest inside `<details id="deep">` when smoke is set; otherwise groups are `<section class="group" id="g<n>">`.
- `<code class="cmd">` on spans that match the command pattern (the script adds the Copy button).
- The Log checks (rule 12) as `<section class="ref" id="log-checks">` holding a table with one `<tr data-id="L.1">` per check (columns #, What, Expected), and a check's `logcheck:` line (rule 13) as `<div class="bylog logcheck">Check in the log: ...</div>`.
- `<script type="application/json" id="tp-logchecks">[...]</script>`, always present (an empty list when there is nothing): one object per Log check, `{"id", "kind": "log only", "what", "expect", "log"}`, then one per ordinary check with a `logcheck:` line, `{"id", "kind": "in-game", "what": <the logcheck text>, "expect", "log", "step"}`. Text fields are plain text (no HTML or Markdown marks), `log` is the list of `log:` ids. A log reviewer reads this instead of the HTML.
- With `build --rules FILE`, a `<section class="ref" id="log-lines">` table "What the log lines mean": one row per `expect` and `forbid` rule of the rule file, with its `id`, its `re` as code, "Expected" or "Must not appear", and its `means`.

### Embedding the page in another page (`render --fragment`)

`render <plan>` writes the same full page as `build`, to `--out` or to stdout (the check report then goes to stderr). With `--fragment` it writes only `<div class="sf-test-plan" data-run="<run>">`, which holds the intro and facts in `<section class="tp-intro">` (no `<h1>`: the host page has its own heading), the topbar, Before you start, the smoke box, the deep checks or the groups, the log-checks table, the log-lines table, the Results log, and the `tp-config` and `tp-logchecks` JSON. It has no `<style>`, no inline script, no footer and no "done" box. Its `tp-config` is the same as the full page's (`plan` included), so marks saved on one are found on the other.

`--assets DIR` also writes `sf-test-plan.js` (the page script), `sf-test-plan.css` (the whole page's style sheet) and `sf-test-plan-fragment.css` (the same rules scoped to `.sf-test-plan`, the one to link beside a fragment; the host may use or replace either) into DIR. A file there with the same bytes is left alone; one with other bytes is replaced only with `--force`.

A host page must:

- hold one fragment only (its ids, such as `#tally` and `#smoke`, are fixed);
- load `<script src="sf-test-plan.js"></script>` after the fragment, because the script reads the page when it runs (this works on a page whose content security policy allows no inline scripts);
- have `<meta name="viewport" content="width=device-width, initial-scale=1">` if it should fit a phone screen.

The page saves marks in `localStorage` under `sf-test-plan:<run>:<plan>`, where `<plan>` is the `plan` value in tp-config: the first 12 hex digits of the SHA-256 of `<folder>/<file>` (the plan's own folder name and file name, lower case), `mod` (case and extra spaces ignored) and `run`, joined with newlines. Browsers share one storage area for every `file://` page, so this keeps two plans with the same `run` apart, while rebuilds of one plan in its folder share marks; editing the title keeps them, and moving or renaming the plan file starts empty (Export first). Marks are keyed by step id. Stored marks for ids the page doesn't have (from another build) are kept as they are, so two builds open at once never erase each other's marks; Reset clears only the page's own steps and says how many other marks it kept. **When a new build changes its steps, give it a new `run:`**, so its marks start fresh and no old mark sits on a renumbered step. If storage throws, the page keeps marks in memory and says so in `#saved`. When another tab of the same page saves (or the browser's site data is cleared), this page takes that save, so marks, clears and Reset carry over; only a note typed here that wasn't saved yet is laid on top of it.

The saved copy is a JSON object `{"format": "sf-test-plan-store/1", "run": ..., "saved": <ISO time>, "checks": {<id>: {r, n, at, src, pn}}}`. A copy with no `format`, or with exactly `sf-test-plan-store/1`, is format 1. A copy with any other `format` that starts with `sf-test-plan-store/<n>`, where `n` is a whole number of 1 or more, whatever follows it (such as `/2`, `/1.1`, `/1.0` or `/2-rc`), comes from a newer sf-test-plan: the page reads none of it and never writes over it, so its marks are safe for that newer version (pages built by 0.1.x don't check the format). From then until the page is reloaded, it is memory-only: changes, Import and Reset work on the marks in memory, `#saved` says the page found marks from a newer sf-test-plan (use Export, or open the plan with that version), Import and Reset say they saved nothing, and the page doesn't take over other tabs' saves or clears. A reload checks the saved copy again. When the saved copy can't be read (it isn't JSON, its `format` is another name such as `sf-test-plan-store/0`, or it has no `checks` object), the page keeps the marks it shows, writes nothing, and `#saved` warns that the next saved change replaces the unreadable copy; the next good save or read clears the warning, and Reset says the saved copy couldn't be read.

Import merges by id: the newer `at` wins, except that a mark with `src: "log"` never replaces a mark the tester set on the page. A newer log mark may replace an older log mark, but a note the tester typed on that check stays. Typing a note doesn't change where a log mark came from, but like any change it moves the entry's `at`, so a log file older than the tester's last change to that step doesn't replace it.

## 3. Marks file (`marks.json`)

Written by the page's Export button and by `sf-test-plan logs`. Read by `import` and the page's Import button.

```json
{
  "format": "sf-test-plan-marks/1",
  "run": "beacon-0.1.0",
  "title": "Beacon Mod test plan",
  "exported": "2026-11-19T21:04:00Z",
  "tool": "sf-test-plan 0.1.0",
  "checks": [
    {"id": "1.1", "r": "pass", "n": "", "t": "Start a new game.", "g": 1, "at": "2026-11-19T20:58:10Z", "src": "page"}
  ]
}
```

- `r` is `pass`, `fail`, `skip` or `""` (no mark, only a note). `n` is the note, `t` the step text (plain, at most 300 characters), `g` the group number, `at` an ISO 8601 UTC time, `src` `page` or `log` (where the mark came from). Optional `ns: "page"` says the note was typed by a person; the page's Import reads it, so a later log import keeps that note even when the mark came from the log. `sf-test-plan import` ignores `ns` (every note goes into the results notes). When one id appears twice in the file, `import` takes the newer `at`, except that a log mark (`src: "log"`) never replaces an earlier entry that has a mark or note and isn't a log mark.
- A reader must refuse a different major format (`sf-test-plan-marks/2`), and must ignore unknown fields.
- When the page imports a file whose `run` differs from its own, it asks before merging. Merging goes by `id`: the newer `at` wins, except that a log mark never replaces a mark the tester set on the page.

## 4. Results file (`<plan>.results.json`)

Written next to the plan by `import`. Newest round first. `build` shows it as the page's "Results log".

```json
{
  "format": "sf-test-plan-results/1",
  "rows": [
    {"date": "2026-11-19", "run": "beacon-0.1.0", "test": "Smoke test", "happened": "7 pass, 1 fail, 0 skip, 2 not run",
     "notes": "1.2 fail: no Beacon group in Gameplay options."}
  ]
}
```

`happened` counts every plan check: a check with no mark is "not run", also a deep check in a smoke round (`test` is "Smoke test" until a deep check is marked, then "Full test"). `date`, `test`, `happened` and `notes` match the private kit's results.json rows, so either tool can read them.

## 5. papyrus-log-check input (`logs`)

`sf-test-plan logs` reads the JSON report papyrus-log-check (0.3.0 or later) writes: a `mods` list, each with `mod`, `status` and `rules`, each rule with `kind`, `id` and `status` (`PASS`, `FAIL`, `NOT SEEN`). It uses the `mods` entry whose `mod` equals the plan's `mod:` key (case-insensitive), or the one named by `--mod`, or the only entry; otherwise it stops with exit 2 and lists the mods in the report. If that entry's status is `NOT LOADED`, it writes no marks and says so (exit 0). For a `forbid` rule, PASS means the forbidden line never appeared. For each check with `log:` ids:
- every listed rule PASS gives `r: pass`;
- any listed rule FAIL gives `r: fail`, with the rule ids and status in `n`;
- otherwise the check gets no entry in the marks file (an empty entry could replace a tester's mark), and the command's printed lines say which rule wasn't seen.
Marks it writes have `src: "log"`.

A Log check (rule 12) with `log:` ids gets one printed line, `<id> log check PASS|FAIL|NOT SEEN: <each rule and its status>.` (FAIL when any listed rule failed, PASS when all passed, otherwise NOT SEEN), but never an entry in the marks file, since the page has no control for it. `rules` (section 6) also counts the `log:` ids of Log checks.

## 6. Starter rule file (`rules`)

`sf-test-plan rules` writes a papyrus-log-check rule file (the format is in papyrus-log-check's README). It reads only the plan and, with `--from`, an existing rule file.

- Without `--from`, the file holds `mod` (the plan's `mod:`, or the plan file's name without its `.testplan.md` or `.md` ending, so `My.Mod.testplan.md` gives `My.Mod`; a plain-text ending such as `.txt` is removed too, along with a `.testplan` before it (`Beacon.testplan.txt` gives `Beacon`), and any other name stays whole, so `Cool.Mod` gives `Cool.Mod`; a name that starts with a dot gives `My Mod`), `version` (the plan's `version:`), `plugins` (`--plugin` names, default `<tag>.esm`), `prefix`, an `expect` list and an empty `forbid` list. `<tag>` is the mod name with only letters and digits kept (`MyMod` if none are left). `prefix` is the `--prefix` text (default `<tag>:`) with regex characters escaped.
- Each `log:` id, in the order the plan first names it, gets one `expect` rule `{"id", "re", "means"}`. `re` is the prefix text, a space and the id, with regex characters escaped. `means` lists the steps that name the id (`Step 1.1: <step text>`, joined with `; `). The step text is plain text and is never cut short (unlike the 300-character `t` field of a marks file).
- `--prefix` text has surrounding spaces removed before it is used, and an empty `--prefix` is an error (exit 2).
- With `--from`, every field and rule of that file is kept in its order, and only ids that are in neither its `expect` nor its `forbid` are added to the end of `expect`. Only string ids count: a rule whose `id` isn't a string is kept but holds no id. When `--prefix` is given, the file's `prefix` field is replaced by the new prefix (regex characters escaped, with a `^` in front and a `$` at the end when the old prefix had them; an old prefix that already matches exactly the `--prefix` text, such as `^BCN\:` for `BCN:`, is left as it is), new patterns start with it, and the command prints a note when the field changed ("set the file's prefix to ..." when the file had none). The note and the WARNING below are printed only once the write is allowed (the output doesn't exist, or `--force` is given). A changed `prefix` is written even when no id is missing. Rules already in the file keep their patterns, so rules added earlier with the `<tag>:` fallback should be deleted before rerunning with `--prefix`; they are then added again with the new prefix. Entries in `expect` or `forbid` that aren't objects are kept as they are. Without `--prefix`, new patterns start with the file's `prefix` when that matches one fixed text: a leading `^` and a trailing `$` are ignored, and a backslash before a character that isn't a letter or digit (`\:`, `\.`) stands for that character, so `^BCN\:` gives `BCN:`. When it doesn't (such as `^(A|B):` or `MyMod:\s`), or the file has no `prefix`, they start with `<tag>:` and the command prints a WARNING saying so.
- `--plugin` can't be used with `--from` (exit 2): the file's own `plugins` list is kept, so edit it there.
- The output has one top-level field per line and one rule per line. It is UTF-8 with LF line ends.
- The default output is the `--from` file, or else the plan's path with `.testplan.md` (or `.md`) replaced by `.logrules.json`. An existing file is replaced only with `--force`, and the plan itself is never an output. The file is written to a temporary file in the same folder and then moved into place, so a failed write leaves the old file as it was. A replaced file gets its old permission bits back after the move. The output file itself must not be a symbolic link, a read-only file or anything other than a regular file: when something would be written and the output path is one of those (a link even when it points nowhere), the command refuses with exit 2, names where the path came from (`--out`, `--from` or the default name), and asks for another name with `--out`. Only the file is checked, not the folders above it. Text that can't be saved as UTF-8 (such as a lone `\ud800` escape in the `--from` file) is an error that says where it can come from (the `--from` file, else `--prefix` or the plan), checked before anything is printed (exit 2). The ids and patterns it prints are ASCII (other characters are shown as JSON escapes such as `\u00e9`), while the file itself keeps them as UTF-8. File paths are printed as they are. Output is always UTF-8, whatever the console's code page, and a path character that isn't valid Unicode prints as `?`, while the `--log` file writes it with escapes such as `\udcff`. When the mod name comes from such a file name, those characters are left out of it. A refused run (the output is a link, read-only or not a regular file, or it already exists without `--force`) prints only its error, on stderr, and nothing on stdout. When no id is missing and the prefix doesn't change, or the plan has no `log:` ids, nothing is written and the exit code is 0.

## 7. Style rules file (`--style`)

`sf-test-plan check <plan> --style <file>` and `sf-test-plan build <plan> --style <file>` also check the plan against a project's own writing rules. The file is JSON (UTF-8):

```json
{"format": "sf-test-plan-style/1", "level": "error", "smoke": {"min": 3, "max": 12}, "iso_dates": true,
 "full_sentences": true, "banned": ["obviously", {"word": "just", "use": "nothing (leave it out)"}]}
```

- `format` is required and must be `sf-test-plan-style/1`. Every other key is optional, and a rule that is left out isn't checked.
- `level` (`error` or `warning`, default `error`) is the level of every style problem. Style errors make `check` exit 1 and stop `build` like other errors; warnings don't.
- `smoke`: the number of `smoke: yes` checks must be at least `min` and at most `max` (either may be left out). Code `style-smoke`, reported for the whole file. The fixed `big-smoke` warning (more than 12) still applies too.
- `iso_dates: true`: a date written another way (`11/23/2026`, `2026/11/23`, `23.11.2026`, `Nov 23, 2026`, `November 23 2026`, `23 November 2026`) is `style-date`, and the message gives the YYYY-MM-DD form. A slash date is read month first unless the first number is over 12.
- `full_sentences: true`: each step, note and Before you start item, and each paragraph of the plan's, a group's, the Log checks' or the New Game+ introduction, must start with a capital letter, a digit, a quote or a code span (after any leading `**`, `*`, `_` or `[`), and end with `.`, `!`, `?` or `:` (a closing `)`, `]`, quote, `**`, `*` or `_` after it is fine). `Expect:` and `logcheck:` text follows a label on the page, so it may start in lower case, but it must still end that way. Titles are exempt, and an introduction paragraph that is a list, table, quote or code block is skipped. Code `style-sentence`.
- `banned`: a list of words or phrases, each a string or `{"word": "...", "use": "what to write instead"}`. A match is whole-word and case-insensitive, and the words of a phrase match with any spacing between them. Code `style-banned`; the message gives `use` when it is set.
- Dates and banned words are looked for in every line except the data key lines (`run:`, `mod:`, `version:`, `zip:`, `ngplus:`, `smoke:`, `log:`, `id:`) and comments; fenced ```` ``` ```` code blocks, text in `` `code` `` spans, link targets and `<https://...>` links are skipped. The rules cover ordinary checks, Log checks and New Game+ checks alike, while `smoke` counts only the checks on the page.
- An unknown key (also inside `smoke` or a `banned` object), a value of the wrong type, `min` more than `max`, a negative count, an empty banned word, a bad `format`, or a file that isn't JSON is exit 2, with a message naming the key. `build` also refuses an `--out` that is the style file.
- `examples/style.json` is a made-up example; `examples/Beacon.testplan.md` passes it.

## 8. Editing a plan (`edit`)

`edit insert <plan> <group file> --before HEADING` and `edit smoke <plan> [--add IDS] [--remove IDS]` change a plan file. Both take `--write`, `--rules`, `--style`, `--verbose` and `--log`.

- Without `--write` the command prints the change as a unified diff and the `check` summary of the new text, and writes nothing.
- Every byte outside the change stays as it was: each line keeps its own line ending, and a byte-order mark and a missing last line ending are kept. The plan must be UTF-8. The file is written to a temporary file in the same folder and then moved into place.
- `insert`: the group file holds one `## <number> <title>` heading as its first line that isn't blank or a comment, then the group's text and checks, and no other `## ` heading. Blank lines around it are dropped, one blank line is put after it (and before it when the line above isn't blank), and it takes the plan's line ending. A comment in it that never closes is refused.
- `--before` is a `## ` heading's text (case ignored; a leading `##` is allowed), or a group number. It must name exactly one heading, and that heading can't be on the line where a comment ends.
- `smoke`: `IDS` are check ids, separated by commas or spaces, and the option can be repeated. Only ordinary checks can be in the smoke test. `--add` changes a `smoke: no` line to `yes`, or adds a `smoke: yes` line; `--remove` deletes the check's `smoke:` lines. A line that holds a comment is refused: edit it by hand. A check that is already as asked gets a note.
- Nothing is written when the new plan has an error (exit 1), when a check that was there would be gone or read differently (its smoke mark aside), or when a check the edit adds would take an id that the plan's results file names (exit 2).
- The ids in a results file are read from each row's `notes`, in the form `import` writes (`2.1 fail: ...; 3.1: ...`). An id written some other way isn't seen. A check that has no result and no note in any row isn't named there.
- With `--write`, a plan that is a symbolic link, read-only or not a regular file is refused (exit 2).
- Exit codes: 0 written, a dry run, or nothing to change; 1 the new plan would have errors; 2 bad input or a refused edit.

## 9. Testing rules against the source (`check --source`)

`check <plan> --rules FILE --source DIR` (repeat `--source` for several folders) reads every `.psc` file in the folders and their subfolders, works out the lines the scripts can write to the Papyrus log, and tests each `expect` and `forbid` rule of the rule file against them. It writes nothing. `--source` without `--rules` is exit 2, as is a folder with no `.psc` files.

**The lines.** Each call of `Debug.Trace`, `Debug.TraceConditional`, `Debug.TraceConditionalGlobal` and `Debug.TraceAndBox` gives a line: the fixed text of its `+` chain, with `{...}` for each value. `Debug.TraceStack`, `Debug.TraceFunction` and `Debug.TraceSelf` give one too, with `{...}` around their text for what the game adds. When a script logs through a function of its own, the text is filled in from every call of that function, unless the function changes that parameter. A line break in the text starts a new line, as in the log. The time the game puts in front of a call's first line is added before a rule is tried. A rule's `re` is compiled as papyrus-log-check compiles it (`{version}` is the rule file's `version`).

**The values.** `check` doesn't work out which value a `{...}` has. It may hold any quoted text or property name in the scripts, several of them joined together, `true`, `false` or `None` in either letter case, numbers and marks. A rule may start or stop partway through such a text. A rule matches a line when its `re` finds the line for some of these values, and every such match is tried on a made-up line. When a rule fits several lines, only the lines that need the fewest letters from their values count.

**The problems.** The line number of a problem is the first check that names the rule, or none.

| Code | Level | When |
|---|---|---|
| `rule-no-line` | warning | no line can match the rule, or most of its text would have to come from values the source doesn't show |
| `rule-value` | warning | the rule fits a line only when a value holds the text in the message, which the source doesn't show, or it can't be worked out (such as a lookahead) |
| `rule-also-matches` | warning | two `expect` rules named by different checks share a line, or a `forbid` rule matches every line of a named `expect` rule whatever its values are |
| `rule-case` | warning | the rule takes `true` or `false` from a value in one letter case only, and Papyrus can write either (not reported when a quoted text in the scripts has the word in that case) |

They are all warnings, so they don't change the exit code: a line can also come from the game, the plugin or a script outside the folders. After the problems and the summary, `check` prints `Source:` with the number of scripts and log lines, and how many of the lines are only a value.

**Limits.** No warning isn't proof that a rule works: a rule passes when the scripts have its texts somewhere and a line has room for them, even if the script never puts them there. The fewer lines are only a value, the more the check finds. User logs (`TraceUser`, `TraceLog`) aren't read, and the severity is ignored. Values set in the plugin (such as a property's text) aren't seen. A rule file with `logs` is refused (exit 2), as its rules are for other logs than the Papyrus log. `explain` and `ignore` rules aren't tested. A rule that matches two lines, one of which belongs to no rule, isn't reported: `--verbose` lists the lines each rule matches.
