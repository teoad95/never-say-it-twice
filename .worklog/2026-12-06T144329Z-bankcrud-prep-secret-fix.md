**Their words:**

lets work with Sources/Exams/Bankcrud

**What I did:**

I found the project at `Sources/Exam/BankCrud`, a git repo on main, Flask + SQL Server. There is also a copy without git under `Validata-Tasks/`. I looked at it read-only: README, file list, CI, and how tests run. Plain `pytest` is not on the PATH, while `.venv/bin/pytest` passes 41 tests: a natural failure for the plugin to learn from.

`docker-compose.yml` holds an SA password, so I tested redaction. It missed the password in plain words ("the sa password is ...") and in `-P ...` on a command line. I fixed it: values given to password/secret/token/key names in the project's config files are now scrubbed everywhere, as are "password is ..." phrases. I added a regression test (22 pass) and updated the README. I committed and pushed to their GitHub repo. I did not change anything in BankCrud.

**Files changed:**

- `solution/scripts/nsit.py`, `tests/test_nsit.py`, `README.md`

**Where it stands:**

Waiting for them to run the BankCrud walkthrough I gave.
