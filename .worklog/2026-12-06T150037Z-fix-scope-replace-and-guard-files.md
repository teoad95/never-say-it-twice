**Their words:**

perfect it works, updated the first rule.

**What I did:**

I checked their BankCrud store and session transcript read-only. The plugin had not changed the rule. Haiku answered "replace #1" with the same wording and a wider scope, but my duplicate check threw it away because the text matched. Claude then edited `memory.json` and `RULES.md` by hand, so the scoped rule file still said views.py only.

I fixed two things:
- A replace with the same wording now updates the rule in place, with history.
- The PreToolUse hook now denies hand edits to the plugin's own files and tells Claude to have the person correct rules in words.

I added two tests (24 pass), bumped the version to 0.2.1, committed and pushed.

**Files changed:**

- `solution/scripts/nsit.py`, `tests/test_nsit.py`, `solution/.claude-plugin/plugin.json`

**Where it stands:**

Waiting for them to update to 0.2.1 and restart; the next session start rebuilds the out-of-sync rule file.
