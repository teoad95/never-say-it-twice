**Their words:**

Can we also configure the used model for this task? So if someone wants to use a more powerfull one.

**What I did:**

A web-fetch helper read the plugin manifest docs on `userConfig` for me. I added two plugin settings to `plugin.json`: Model (haiku, sonnet, opus, fable, off; default haiku) and Breaks before blocking (1–10; default 2). Users change them in `/config`; hooks receive them as `CLAUDE_PLUGIN_OPTION_*`, and the `NSIT_*` environment variables still take precedence.

I checked that the default, the option and the env override all resolve correctly, that `off` makes no model call, and that sonnet and haiku both extract a rule (5.9 s and 5.3 s). Calls were slower than the 2–4 s the README claimed, so I corrected that. I documented the settings. Validation and the 27 tests pass. I bumped the version to 0.3.0, committed and pushed.

**Files changed:**

- `solution/.claude-plugin/plugin.json`, `solution/scripts/nsit.py`, `README.md`

**Where it stands:**

Done and pushed. Still waiting for them to choose which improvements from the gap list to build next.
