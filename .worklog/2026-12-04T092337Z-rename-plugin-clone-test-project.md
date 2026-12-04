**Their words:**

lets name it then never-say-it-twice and use the test project you suggest.

**What I did:**

I renamed the plugin to `never-say-it-twice` in both manifests; `claude plugin validate solution` now passes without the kebab-case warning. I cloned `fastapi/full-stack-fastapi-template` into a `test-project` folder next to the plugin repo (outside it, as `try-plugin` requires). I checked that it has no `CLAUDE.md` of its own and that no `CLAUDE.md` sits in the parent folders that would leak into tests; it only ships one project skill (`.claude/skills/library-skills`). The research workflow is still running.

**Files changed:**

- `.claude-plugin/marketplace.json`
- `solution/.claude-plugin/plugin.json`
- (outside the repo) cloned `../test-project`

**Where it stands:**

Waiting for them: they still need to confirm kick-off has happened before the first commit. Research results pending; I plan to start building once they're in.
