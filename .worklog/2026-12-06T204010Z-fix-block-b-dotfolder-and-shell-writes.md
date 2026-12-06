**Their words:**

Block B did not work

**What I did:**

I read their BankCrud store, state and session transcript read-only. Rule #2 (never modify `.github/workflows/ci.yml`) was saved correctly, but it was never counted as broken, for two reasons:
- My glob code used `lstrip("./")`, which turned `.github/...` into `github/...`, so no rule on a dot-folder could ever match.
- After they approved the exception, Claude changed the file through Bash (`> tmp && mv tmp ci.yml`) instead of the Edit tool, and only Edit/Write were checked.

I fixed the glob prefix handling. I added shell-write detection: redirects, plus paths given to commands that change files (mv, cp, sed -i, tee, rm...). Read-only commands and `git checkout -- file` stay allowed. I added a test that replays the trial's commands (25 pass), noted it in the README, bumped the version to 0.2.2, committed and pushed.

**Files changed:**

- `solution/scripts/nsit.py`, `tests/test_nsit.py`, `README.md`, `solution/.claude-plugin/plugin.json`

**Where it stands:**

Waiting for them to revert ci.yml, update to 0.2.2, restart, and redo Block B.
