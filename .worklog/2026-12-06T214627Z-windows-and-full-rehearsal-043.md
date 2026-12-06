**Their words:**

So everything works? Are we totally sure?

go for 1 and 2 and then tell me what exactly I should do for 3

**What I did:**

To the first message I answered no, and listed what was proven, what wasn't, and the Windows risk. Then I did items 1 and 2.

**1. Windows.**
- The script needed `fcntl`, which Windows doesn't have, so every hook would have failed there.
- I added an `msvcrt` locking fallback, path-separator and different-drive handling, and a hook command that uses `python` when there is no `python3`.
- A test simulates the Windows lock. I couldn't run it on a real Windows machine; the README now says so.

**2. Full rehearsal** on the unseen RealWorld Node/TS project, reset clean. About 20 fresh headless Sonnet sessions, all on the current code.
- Job 1: an in-passing decision was saved with "Maria from the mobile team" as the source, and a proposal was saved after "yes, let's go with that".
- Job 2: until-merge rule. The stale `lint:fix` line was mentioned by Claude in every new session.
- Job 3: scoped controller rules were followed.
- `npx prisma generate --schema …` was no longer counted as a break.
- Job 4: learning from a failure worked end to end. `npm run typecheck` failed, Claude found `npx tsc --noEmit -p tsconfig.app.json`, the plugin saved that lesson, and a new session given "npm run typecheck please" ran the right command "as the project's remembered rule says".
- Job 6: console.log reminded, reminded, then blocked.
- The rule ended after prisma-5 was merged, and `/review` worked.
- No secrets were stored.

**Also fixed:** npm 10+ prints `npm error`, not `npm ERR!`, so piped npm errors were missed.

44 tests pass and validation passes. Released 0.4.3, committed and pushed.

I checked BankCrud read-only: it still has 0.2.5 installed. I wrote them exact steps for item 3, the interactive check.

**Files changed:**

- `solution/scripts/nsit.py`, `solution/hooks/hooks.json`, `solution/.claude-plugin/plugin.json`, `tests/test_nsit.py`, `README.md`

**Where it stands:**

Waiting for them to run item 3 in BankCrud.
