**Their words:**

yes lets fix the things that you mentioned previously

**What I did:**

I built the four improvements from my gap list and released them as 0.4.0.

- **Capture.** Prompts that sound like a rule are still checked right away, against a broader word list. Every other prompt of two or more words is now checked by a background job, with Claude's previous answer read from the transcript. A new Stop hook shows what the job kept at the end of the turn, and Claude gets it at its next step. The model also records who decided ("Anna from platform").
- **Code rules.** Rules can now forbid adding code matching a regex in some files. Edit, MultiEdit, Write and shell writes are checked; only added matches count.
- **Stale instructions.** CLAUDE.md lines are also checked for npm/pnpm/yarn/bun scripts, make targets, code names and paths without backticks. Each is flagged once, not on every prompt, which also fixes a repeating-notice bug; `/review` shows all.
- **Review.** `/review` asks the model for duplicates and contradictions across CLAUDE.md and the kept rules.

Real-model checks on scratch copies of the FastAPI test project:
- 8/8 capture cases right, including the four in-passing decisions the old filter missed, "ok do it" after a proposal, and no rule for one-off "ok"/"thanks".
- A headless session saved a rule in the background from "yes do that".
- Content enforcement caught Edit, but missed `printf "\nprint(...)" >> file`. I fixed that by decoding shell escapes.
- `/review` found the planted contradiction and both duplicates.

Testing also showed that the symbol search counted CLAUDE.md itself as code; I fixed it, along with the "rule ##1" formatting. 33 tests pass and validation passes. I updated the README, committed and pushed.

**Files changed:**

- `solution/scripts/nsit.py`, `solution/hooks/hooks.json`, `solution/.claude-plugin/plugin.json`, `tests/test_nsit.py`, `README.md`

**Where it stands:**

Done and pushed. Next options: a judge-style rehearsal on an unseen Node/TS project, then the video script.
