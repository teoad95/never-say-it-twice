**Their words:**

yes

**What I did:**

I rehearsed the plugin on a project neither of us had used: a scratch clone of gothinkster/node-express-realworld-example-app (Nx, Express, Prisma, TypeScript). I first added a CLAUDE.md written as a person would, with one stale script and one stale folder planted in it. Then I ran about 15 real headless Claude sessions (Sonnet), each a fresh session, covering the six jobs, and checked what the plugin stored and did.

**What worked:**
- An in-passing decision was saved with its reason and "Maria (mobile team)" as the source.
- A proposal Claude made was saved after "yes, let's go with that".
- A rule that contradicts a CLAUDE.md line replaced that line.
- An until-merge rule was saved as `branch_merged`, and it ended once prisma-5 was merged into master.
- Scoped rules reached the controller work, and Claude followed them.
- The console.log content rule reminded twice, then blocked the third attempt.
- `/review` found the stale lines.

**Bugs I found and fixed:**
1. An agreed rule replaced a CLAUDE.md line that it only built on, so that line's information was lost. The capture prompt now replaces only a line the rule makes wrong. Re-checked with the real model: 3 of 3 cases right.
2. The plugin flagged its own inlined rule line as stale.
3. A missing folder written without backticks (`src/app/services/`) wasn't flagged.
4. `npx prisma generate --schema src/prisma/schema.prisma` counted as changing the schema. Shell writes now count only commands known to write (rm, mv, cp destination, sed -i, tee, redirects, `--write`/`--fix`, git rm/mv) and not the inputs of every other command.
5. Jest/Nx/tsc failures behind `| tail` weren't seen as failures. I added JS test-runner and tsc patterns.
6. Stale-line warnings were given once and never again, so later sessions trusted the stale line. Claude actually ran `ls src/app/services`. Claude is now told in every session and the person only once.
7. `/review` called the plugin's own inlined copy of a rule a "duplicate" of that rule. That suggestion would have removed the rule's enforcement.

Learning from a fix didn't come up here: every failure in this project stayed unfixed (no database), so correctly nothing was saved. It was proven earlier on BankCrud.

There are 7 new tests; 43 pass and validation passes. I released 0.4.2, committed and pushed.

**Files changed:**

- `solution/scripts/nsit.py`, `solution/.claude-plugin/plugin.json`, `tests/test_nsit.py`

**Where it stands:**

Done and pushed. Next: the demo video script.
