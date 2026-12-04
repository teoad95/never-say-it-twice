**Their words:**

Where do we store the intends or requests?

**What I did:**

I explained where the plugin keeps what people say: it does not store prompts as such, only the rules pulled out of them, each with a short redacted quote of the message, in `.claude/never-say-it-twice/memory.json` (readable copy in `RULES.md`). Failed commands live only in the per-session `.state/` folder, and nothing else is written. I changed no files.

**Files changed:**

- none

**Where it stands:**

Answered; waiting for them (their GitHub repo for pushing, and whether they want full prompt history stored).
