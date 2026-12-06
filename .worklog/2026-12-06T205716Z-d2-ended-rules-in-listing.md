**Their words:**

I D2 there is no rule #3 anymore

**What I did:**

I checked BankCrud read-only. Rule #3 had expired correctly at session start (the ui-refresh merge into main was detected), its scoped file was removed, and RULES.md lists it as ended with the reason. In D2 they ran `/never-say-it-twice:memory` without `all`, which shows only active rules. To avoid that confusion, I made the listing always end with a short "Ended: #3 (expired)..." line pointing to `all`, and updated the memory command to show it. Tests pass. I bumped the version to 0.2.5, committed and pushed.

**Files changed:**

- `solution/scripts/nsit.py`, `solution/commands/memory.md`, `solution/.claude-plugin/plugin.json`

**Where it stands:**

D1 and D2 pass. Waiting for them to continue with D3.
