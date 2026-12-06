**Their words:**

Rule did not added in C1

**What I did:**

I read their BankCrud session state, log and transcript read-only. Claude ran `pytest 2>&1 | tail -30`. Because of the pipe the command "succeeded" (tail's exit code 0) while its output said `command not found: pytest`, so the failure hook never fired. The only failure recorded was an unrelated `ls`, and Haiku correctly found no lesson in it.

I made three fixes:
- A successful Bash call whose output clearly shows a failure (command not found, traceback, ModuleNotFoundError, npm ERR!, fatal:, "N failed") is now recorded as a failure.
- Failures of read-only commands are ignored.
- Learned-from-failure reminders now say "this command failed before, use the way that works" instead of "undo it".

I added a test (26 pass). I replayed their exact C1 commands through the hooks with the real model on a scratch copy of BankCrud (not their project): it learned "Run tests with `.venv/bin/python -m pytest`…", and plain `pytest` then triggers the reminder. I bumped the version to 0.2.3, committed and pushed.

**Files changed:**

- `solution/scripts/nsit.py`, `tests/test_nsit.py`, `solution/.claude-plugin/plugin.json`

**Where it stands:**

Waiting for them to update to 0.2.3 and redo Block C.
