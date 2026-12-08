# never-say-it-twice

A Claude Code plugin that gives Claude a project memory. It picks up what you agree in passing, with who said it, when and why. It brings a rule back only in the folder or task it belongs to, and ends it when its condition comes true. It also follows files that move, learns from commands that fail, and blocks a rule that keeps getting broken instead of reminding Claude again.

You don't run anything. You talk to Claude as usual, and the plugin works through hooks.

## Demo

**[Watch the 2:56 demo](demo/never-say-it-twice-demo.mp4)** (captions, no sound). It shows real Claude Code sessions on a copy of the [RealWorld Express + Prisma API](https://github.com/gothinkster/node-express-realworld-example-app), with the plugin installed and nothing staged:

| | What you see |
|---|---|
| 1 | At startup the plugin flags two `CLAUDE.md` lines that point to a script and a folder that no longer exist. A decision said mid-question is kept as two rules, with who decided, when and why. |
| 2 | Opening a route file brings back the route-file rule. Opening the README brings back nothing. |
| 3 | A new decision contradicts a line someone wrote in `CLAUDE.md`. The plugin replaces that line, so the two never disagree. |
| 4 | Claude adds a `console.log` against a rule: a reminder, then a second one, and the third time the edit is blocked. |
| 5 | `npm run typecheck` fails and Claude finds what works. The plugin keeps the lesson, and the next session goes straight to it. |
| 6 | A rule that lasts "until the prisma-5 branch is merged" ends by itself at the next session after the merge. |
| + | A password given with an instruction is kept nowhere: the rule is saved, the password is not. |

## Install

```
/plugin marketplace add teoad95/never-say-it-twice
/plugin install never-say-it-twice@never-say-it-twice
```

Or try it from a clone without installing:

```bash
claude --plugin-dir /full/path/to/this-repo/solution
```

Requirements: `python3` (3.9 or later, standard library only), `git`, and the `claude` CLI signed in.

## What it does

| Job | How |
|---|---|
| **Remember what was agreed, and why** | Every message you send is checked for a decision. Messages that sound like a rule ("never…", "from now on…", "until…", "we got burned…", "Anna wants…") are checked right away, so you see what was kept before Claude answers. Everything else ("yes, keep it that way") is checked in the background, with Claude's previous answer as context, and what was kept is shown at the end of the turn. The model writes the rule with the reason, where it applies and when it ends, and who decided it when that's someone else ("Anna from platform"). The plugin adds who said it (`git config user.name`), when, and your words. Rules that apply everywhere go into a managed block in `CLAUDE.md`, so every later session loads them. |
| **Know when a rule stops applying** | Each rule can end on a date, when a branch is merged ("leave the login page alone until the redesign is merged"), or when a file appears or disappears. The plugin checks this at session start and on every prompt, ends rules whose condition came true, and tells Claude. Saying "the redesign is merged" or "we don't do that any more" also ends the rule. |
| **Notice when an instruction went stale** | The plugin records the files and code names each rule depends on. When one of them moves (`git mv`, or a rename it can pair up), the plugin rewrites the rule to the new path. Lines people wrote in `CLAUDE.md` are checked too. Moved paths are rewritten, with or without backticks. Paths, `npm run`/`pnpm`/`yarn`/`bun` scripts, `make` targets and code names (`load_settings()`, `BankRepository`) that no longer exist are flagged, and so is a kept rule whose command can't run (a `make` target in a repo with no Makefile). You're told once; Claude is told at every session start, until the line is fixed, to check with you before relying on it. |
| **Apply a rule only where it belongs** | A rule scoped to folders is written to `.claude/rules/never-say-it-twice/*.md` with `paths:` globs, which Claude Code loads only when Claude touches a matching file. A `PreToolUse` hook also shows the rule the first time Claude reads, edits or writes a matching file in a session. A rule tied to a kind of task ("when we deploy…") is shown only when your prompt is about that task. It's in no file, so it stays out everywhere else. |
| **Learn from what went wrong** | `PostToolUseFailure` records each failed Bash command (redacted), and `PostToolUse` catches commands that exit cleanly but print a failure, e.g. a test run piped through `tail`. When a later command works, the model (Haiku by default) decides whether it was the fix and whether the fix is a lasting fact about the project. If it is, the plugin saves a rule, e.g. *"Run frontend lint from `frontend/` with `npx biome check ./`, not `npm run lint` at the root, which needs bun"*. If Claude runs the wrong command again, it gets the lesson back. |
| **Keep the instructions clean** | The store is the source of truth, and the plugin rebuilds `CLAUDE.md`'s block from it each time, so lines are never just added. A rule that changes an existing one replaces it (the old one is kept as *replaced* in the history). When a new rule contradicts a line someone wrote in `CLAUDE.md`, that line is rewritten in place. Rules that end disappear from the files, and exact duplicates are never added. `/never-say-it-twice:review` also asks the model for duplicates and contradictions across the whole `CLAUDE.md` and the kept rules, and proposes the merged line. |
| **Stop a rule being broken again** | Rules that forbid a checkable action are enforced in `PreToolUse`: editing files matching a glob, running a command matching a regex, or **adding code** matching a pattern ("never use `print`, use the logger" → `\bprint\(` in `backend/**/*.py`; only code the change adds counts, not what was already there). That includes the same change made through the shell: `> file`, `mv`, `cp`, `sed -i`, `tee`, `rm`, while read-only commands and `git checkout -- file` stay allowed. The first two breaks get a loud reminder, and after that the action is **denied** with the rule, the reason, who agreed it and when. Saying "I told you not to touch the migrations" also counts as a break. |

### Commands

| Command | What it does |
|---|---|
| `/never-say-it-twice:memory` | Lists what's remembered: rule, why, who, when, where it applies, and stale flags (add `all` to include ended rules). |
| `/never-say-it-twice:remember <text>` | Saves something explicitly. |
| `/never-say-it-twice:forget <id>` | Ends a rule, which also unblocks it. |
| `/never-say-it-twice:review` | Runs the stale, moved and expired checks now, and lists rules that have never come up in 14 days so you can drop them. |

The hook answers these commands directly, so they need no Bash permission.

## What it writes, and where

Everything stays inside your project, so you can read it, diff it and commit it.

| Path | What |
|---|---|
| `.claude/never-say-it-twice/memory.json` | The store: every rule with `text`, `why`, `by`, `at`, your words, `paths`, `keywords`, `until`, `anchors`, `forbid`, break count, status and history. |
| `.claude/never-say-it-twice/RULES.md` | A readable copy of the store, ended rules included with the reason. |
| `CLAUDE.md` | One block between `<!-- never-say-it-twice:start -->` and `<!-- never-say-it-twice:end -->` with the rules that apply everywhere. It's rebuilt as a whole each time and never appended to. The plugin also changes two kinds of line outside it: a line a new rule contradicts (rewritten in place), and a backticked path whose file moved (updated to the new path). |
| `.claude/rules/never-say-it-twice/*.md` | One file per folder scope, with `paths:` frontmatter. |
| `.claude/never-say-it-twice/.state/` | Session scratch: which rules were shown, recent failures, background-capture results waiting to be shown, and a debug log. A `.gitignore` there keeps it out of git. |

**Secrets are never kept.** Everything passes through a redactor before it's written or sent to the model. The redactor strips known key formats (Anthropic and OpenAI keys, GitHub and npm tokens, AWS keys, Slack tokens, private keys, JWTs, bearer tokens), `NAME=value` pairs whose name says secret, token, password or key, phrases like "the password is …" or "use the staging DB password …", passwords in URLs, every value in the project's `.env*` files, and every value given to a password, secret, token or key name in its config files (`docker-compose.yml`, `*.yaml`, `*.ini`, `*.toml`…), wherever it appears afterwards, e.g. in a `sqlcmd -P …` command.

## Network calls

The plugin makes one kind of network call, in three situations: to check a message you send for a decision, to judge whether a command that worked after a failure was its fix, and in `/review` to look for duplicates and contradictions. Then it runs the local `claude` CLI:

```
claude -p --model <Model setting, default haiku> --tools "" --max-turns 1 --no-session-persistence --strict-mcp-config \
  --setting-sources "" --settings '{"disableAllHooks": true}' --output-format json
```

What each call sends to Anthropic, using your Claude login. The whole prompt goes through the redactor first (see Secrets above):

| When | What is sent |
|---|---|
| Checking a message for a decision | Your message, the end of Claude's previous answer, the kept rules, the lines people wrote in `CLAUDE.md`, the repo's folder, file and branch names, and today's date |
| Judging a fix after a failure | The failed commands with their errors, the command that worked, and the kept rules |
| `/never-say-it-twice:review` | The lines people wrote in `CLAUDE.md` and the kept rules |

Nothing else leaves your machine: every `git` command the plugin runs is local (it never fetches or pushes), and it makes no other network requests. A call costs about $0.001 and takes about 3–6 s with the default Haiku (pick another model in Settings). The child run has no tools, hooks or MCP servers, and `NSIT_CHILD=1` makes the plugin ignore it, so it can't recurse. Set the Model setting to `off` (or `NSIT_NO_MODEL=1`) to turn model calls off. The plugin then saves only rules phrased plainly ("never…", "always…", "until…") and those given through `/remember`.

## Settings

Open `/config` in Claude Code and find **never-say-it-twice**. Claude Code may also ask for these when the plugin is enabled.

| Setting | Default | |
|---|---|---|
| **Model** | `haiku` | The model that turns what you say into rules and failed commands into lessons. `sonnet`, `opus` or `fable` read indirect rules better but are slower and cost more. `off` makes no model calls and keeps only plainly stated rules and `/remember`. |
| **Breaks before blocking** | `2` | How many reminded breaks a rule gets before the plugin blocks the action. |

The same can be set with environment variables, which take precedence: `NSIT_MODEL`, `NSIT_BLOCK_AFTER`, and `NSIT_NO_MODEL=1` (same as `off`).

## Layout

```
solution/
  .claude-plugin/plugin.json
  hooks/hooks.json            SessionStart, UserPromptSubmit, PreToolUse, PostToolUse, PostToolUseFailure, Stop
  scripts/nsit.py             all the logic; `python3 nsit.py list|show|forget|review|render` works by hand too
  commands/*.md               memory, remember, forget, review
tests/                        regression tests and the capture check (not part of the installed plugin)
demo/                         the demo video
```

## Tests

```bash
python3 -m unittest discover -s tests -v          # 49 regression tests, no model calls
python3 tests/capture_eval.py ../some-git-repo    # 22 prompts through the real model: rule or not, add/replace/retire/broken
```

## How it was built

`.worklog/` has one entry per step of building it with Claude Code: what was asked, what was done, and where it stood.

## Limits

- Rule extraction is a model call. A rule said very indirectly can be missed: use `/never-say-it-twice:remember`.
- A branch merge is detected locally (`git merge-base`). Run `git fetch` to see merges made on the remote.
- Blocking only covers actions that can be checked mechanically: file globs, command regexes and code patterns. Other rules are reminders.
- Needs Python 3.9+ (`python3`, or `python` when there is no `python3`) and `git`. Tested on macOS. Windows has a locking fallback (`msvcrt`) covered by a simulated test, but no run on a real Windows machine.
