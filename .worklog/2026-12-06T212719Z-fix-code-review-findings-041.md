**Their words:**

code review first

**What I did:**

The code-review agent reviewed the last commit's changes to `solution/` and reported 10 findings. I checked each against the code and agreed with all 10, then fixed them:
- **CLAUDE.md corruption:** a moved path written without backticks was replaced across the whole file, so a mention repeated in the file became `lib/lib/...` and paths inside longer paths were rewritten too. It's now replaced on that line only, as a whole mention, once.
- **Shell fixes counted as breaks:** a shell content check counted a `sed 's/print(/logger.info(/'` fix as a break. For sed/perl substitutions only the inserted text counts now, and docs files are skipped when a rule has no files.
- **Lost notes:** a plugin command run right after a background save lost the saved note. The note is now included in the command output.
- **Dead job files:** a dead job file made every turn wait 25 s. Only jobs started in the last minute are waited for, now for at most 8 s, and old job and pending files are pruned. If a job can't start, its file is removed.
- **Questions:** prompts ending in "?" no longer start a background capture.
- **Code-name check:** it now includes untracked files, treats git errors as "unknown", and skips naming-convention words like `snake_case`.
- **Line numbers:** CLAUDE.md line numbers below the managed block are now right, for both capture and review.
- **Make targets and scripts:** `make` targets declared several to a line, in `*.mk` files or through includes, and built-ins like `bun test`, are no longer flagged.
- **Waiting notes on tool calls:** they're no longer dropped when the call has nothing else to report. The pending file isn't touched when there's nothing pending.
- **Cleanup:** flagged items that are fixed or deleted are pruned, session-id cleaning is shared, and review no longer lists a stale rule twice.

The agent's report claimed `npm test` is a built-in. I kept flagging it, because npm fails without a `test` script. I added 6 tests; all 39 pass and validation passes. Released as 0.4.1, committed and pushed.

**Files changed:**

- `solution/scripts/nsit.py`, `solution/.claude-plugin/plugin.json`, `tests/test_nsit.py`

**Where it stands:**

Done and pushed. Next: an unseen-project rehearsal, then the video script.
