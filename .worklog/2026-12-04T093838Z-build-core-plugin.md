**Their words:**

/deep-research (the workflow finished; no new message from them since "yes")

**What I did:**

The deep-research workflow I started earlier finished; its agents read the official hooks, plugin and memory docs. I also had a web-fetch helper read the memory and CLI docs (path-scoped `.claude/rules` with `paths:` frontmatter, `claude -p` flags). I checked by hand that `claude -p --bare` fails with a Claude.ai login, and that `claude -p` with no tools, no hooks and no setting sources works (about 2 s, $0.0006).

I built the plugin in `solution/`: `scripts/nsit.py` (all the logic, Python standard library), `hooks/hooks.json` (SessionStart, UserPromptSubmit, PreToolUse, PostToolUse, PostToolUseFailure) and four commands (memory, remember, forget, review). I tested every hook with scripted input on a scratch copy of the test project, then end to end in headless Claude Code with only the plugin loaded:
- a rule said in session 1 was listed by `/never-say-it-twice:memory` in session 2
- Claude was reminded on the first two migration edits and blocked on the third
- a failed `npm run lint` followed by a working `npx biome check` became a saved rule
- a branch merge ended a rule
- a `git mv` updated both a rule and a CLAUDE.md line
- a contradicting CLAUDE.md line was replaced in place
- an API key in a prompt was not stored

Testing turned up bugs, which I fixed: guessed anchors were flagged stale at once, the merge check only looked at origin/master, failures were paired with read-only commands, there was a Python 3.9 f-string error, and `why` had a doubled period. I committed the core plugin, then wrote the README and added an MIT LICENSE (the validator asked for one; they didn't ask for it).

**Files changed:**

- `solution/scripts/nsit.py`, `solution/hooks/hooks.json`, `solution/commands/{memory,remember,forget,review}.md`
- `README.md` (replaced the challenge brief), `LICENSE`

**Where it stands:**

Core works on all six jobs. Not pushed: their own public GitHub repo still needs creating. Next: run `./check`, more edge cases, and a demo plan.
