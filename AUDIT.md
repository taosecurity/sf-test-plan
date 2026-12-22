# sf-test-plan: audits

## Release review of 0.6.1 (2026-12-22)

- Code review (`/code-review high --include-pre-existing --include-nits`) of the release diff, v0.6.0 onward, in five rounds on Opus. The two flags also show findings that are older than the change or minor. The rounds had 15, 10, 8, 7 and 4 findings, and 4, 2, 2, 2 and 0 of them were blocking. Round 5 was clean (0 blocking) on 1fc9404.
- All the blocking problems of rounds 1 and 2 were in `check --scripts`, an option that listed the log lines of a mod's compiled scripts beside each log rule. It showed good rules as "no match", so it was taken out at 1be2f72 and isn't part of 0.6.1.
- The blocking problems of rounds 3 and 4 were all in the docs. README, FORMAT.md and `--help` (fixed at bcaf8e3) and AGENTS.md (fixed at 1fc9404) showed several check ids without quotes, and Windows PowerShell 5.1 reads the 1.10 of such a list as 1.1, so the wrong check changed. Each of these two fixes has a test that failed first. The CHANGELOG also said too much about which text stays unchanged and which files README lists; both texts were corrected.
- Security review (`/security-review`): round 1 on v0.6.0..1fc9404 was clean (0 findings).
- Fixed from the 0.6.0 section below: control characters, such as those of a wrong `smoke:` value, are now shown as escapes in problem messages and error lines.
- Left as they are, since they need a file made by hand or an unusual setup: `import`, `logs`, `ngplus`, `--verbose` and the summary line print some text of a file, or its path, as it is; `rules --force`, `ngplus` and `import` replace one name of a hard-linked file without saying so; a dry run doesn't warn that a hard-linked plan will be refused; and `edit smoke --add` takes a wrapped line's indent when the check's key lines have none.

## Release review of 0.6.0 (2026-12-22)

- Code review (`/code-review high`) of the release diff, v0.5.2 onward, in seven rounds on Opus. Rounds 1 to 6 found 9, 12, 5, 1, 1 and 2 blocking problems, and round 7 was clean (0 blocking) on ee353fc.
- All the blocking problems of rounds 1 to 3 were in `check --source`, an option that tested each log rule against the lines a mod's scripts write. To be right it would have to follow Papyrus types, sums and calls, so it was taken out at 64eadc0 and isn't part of 0.6.0.
- In `edit`, round 4 found that an id given twice in one option (`--remove 1.2,1.2`) could delete the line after the smoke line (fixed at bae9fd8), and round 6 that `edit insert` refused a group number because a result of an older run named it (fixed at ee353fc). Each fix has a test that failed first.
- Rounds 5 and 6 each found one problem in the docs: they didn't say that `edit insert` can't see a plain pass in the results file (fixed at ea00430), and PRIVACY.md left out the plan that `edit --write` changes (fixed at ee353fc).
- Security review (`/security-review`): round 1 on v0.5.2..ee353fc was clean (0 findings).
- Left as they are, since each ends in a refusal or an odd message and never in a wrong plan: `edit smoke` stops when the results file is broken, a dry run doesn't warn that a read-only or linked plan will be refused, and a `--before` heading typed with closing `#` marks isn't matched.
- Later hardening, not from this release: `check`, `build` and `edit` print control characters from a wrong `smoke:` value as they are.

## Release review of 0.5.2 (2026-12-17)

- Code review (`/code-review high`) of the release diff, v0.5.1 onward, in three rounds on Opus. Round 1 found 1 blocking problem: `check-build` printed the plan's `zip:` path raw in its error messages and in `--verbose`, though the CHANGELOG said it was escaped like the other names; fixed at dd4a845 with a test. Round 2 found 1: the out-stream-colon known limit was skipped on Windows as well as on Linux and macOS, which dropped the only end-to-end Windows test of the colon refusal; fixed at 6721f62. Round 3 was clean (0 blocking) on 6721f62.
- Round 3's one non-blocking find: `--log /dev/stderr` on Linux is now refused as a symbolic link, the same way `--out` has refused such links since 0.5.1. Left as a possible next step.
- Security review (`/security-review`): round 1 on v0.5.1..6721f62 was clean (0 blocking).
- Both reviews ran on Opus, and 4 of the 11 rounds allowed were used.

## Release review of 0.5.1 (2026-11-27)

Backfilled on 2026-12-04 from NOTES.md; the review itself ran on the date in the heading.

- Code review (`/code-review high`) of the release diff, v0.5.0 onward, in nine rounds. Rounds 1 to 7 found 4, 3, 2, 1, 1, 1 and 1 blocking problems, and each was fixed with a test that failed first (or a docs correction) before the next round. Rounds 8 and 9 were clean (0 blocking), and round 9 was the last round allowed.
- The most serious fix came in round 6 and was refined in round 7: `check-build` could open a network path given on a plan's `zip:` line, which on Windows sends the user's sign-in to that server. Network paths, including the `\??\UNC\` form, are now refused before any file is opened. Other fixes covered `--log` refusing to overwrite a default output, escaped terminal output for names from zips, and wording errors in the README, CHANGELOG and AGENTS.md.
- Security review (`/security-review`): round 1 on v0.5.0..14aec39 was clean (0 findings; it tried 15 spellings of a network `zip:` value), and round 2 on the tests-only change after it was also clean.
- Findings that don't block (two older `--log` holes involving a symbolic link and a plan's zip line, plus nits) were kept as next-release candidates.
