# sf-test-plan: audits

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
