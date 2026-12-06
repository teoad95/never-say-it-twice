**Their words:**

I ran the C3 but I am not sure if used the rule

**What I did:**

I checked their BankCrud transcript read-only. The rule was not used: rule #4 (learned: run tests with `.venv/bin/python -m pytest`) is tied to the task word "test", but the prompt said "tests" and my matcher only accepted the exact word. Claude found the venv on its own after `ls -a`.

I made two fixes:
- Task words now match any ending ("test" → tests, testing; not "latest"), and each task rule is shown once per session.
- When a rule is applied, the person now sees a short `never-say-it-twice: applied #N (...)` line, both for task rules on prompts and for file-scoped rules on tool calls.

I added a test (27 pass), bumped the version to 0.2.4, committed and pushed.

**Files changed:**

- `solution/scripts/nsit.py`, `tests/test_nsit.py`, `solution/.claude-plugin/plugin.json`

**Where it stands:**

Waiting for them to update to 0.2.4 and redo C3.
