**Their words:**

How will I ensure that I updated it?

**What I did:**

I checked their Claude Code plugin records read-only. `installed_plugins.json` shows never-say-it-twice installed for BankCrud at version 0.2.0, from commit 2754945 (the fix), updated at 14:55 UTC. The installed `nsit.py` contains the new code. I explained how they can check this themselves: `/plugin`, the same file, a grep, or a behaviour check. I also reminded them to restart Claude so the hooks load the new version. I changed no files.

**Files changed:**

- none

**Where it stands:**

Their update is confirmed. Waiting for them to restart Claude, correct rule #1 in words and continue the walkthrough.
