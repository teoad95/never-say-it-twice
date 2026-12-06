**Their words:**

this did not happen 

[pasted: step 4 of my instructions, about 5 lines: the grey "no migrate target" line at start, then Claude mentioning make migrate may be stale]

**What I did:**

I inspected BankCrud read-only. Steps 2 and 3 had passed: rule #9 was saved from their "ok", and print() was blocked after two breaks. The `make migrate` line was not in CLAUDE.md. It had been sent to Claude as a message, so the plugin saved it as rule #11. That exposed two bugs, which I fixed:

1. **No warning for a rule that can't run.** A rule naming a command the repo can't run was saved without warning; only file paths in rules were checked. Now `npm/pnpm/yarn/bun run x` and `make x` in a rule are checked:
   - when the rule is saved (the person's saved line says "but the repo has no Makefile", and Claude is told to ask);
   - at every session start for Claude, and once for the person.
2. **No Makefile or package.json at all counted as "can't tell".** So `make migrate` wouldn't have been flagged even in CLAUDE.md, and my step 4 instructions were wrong for BankCrud. It is now reported as "the repo has no Makefile" or "the repo has no package.json".

I verified both on a copy of BankCrud in my scratchpad (not their folder):
- first session start: the person sees the rule #11 warning;
- second session: the person sees nothing, and Claude still gets it.

Added a test; 46 pass and validation passes. Released 0.4.5, committed and pushed.

**Files changed:**

- `solution/scripts/nsit.py`, `solution/.claude-plugin/plugin.json`, `tests/test_nsit.py`

**Where it stands:**

Waiting for them to update to 0.4.5 and redo step 4.
