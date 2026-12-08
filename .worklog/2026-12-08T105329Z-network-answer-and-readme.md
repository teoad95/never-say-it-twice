**Their words:**

Does your plugin call a model or the network? Do we explain everything in readme?

**What I did:**

I checked the code for every way it could reach a model or the network:
- no network library is imported;
- the only outside call is `claude -p` in `ask_model`;
- every `git` command it runs is local (ls-files, log, branch, rev-parse, status, symbolic-ref, config, merge-base, grep), with no fetch, pull or push;
- the whole prompt is redacted before it's sent.

I read the three prompts. The README's "Network calls" section left some of what is sent out: the CLAUDE.md lines people wrote (in the decision check and /review), folder and branch names, and today's date. I replaced that sentence with a table of what each call sends, and added that nothing else leaves the machine. I also corrected the form answer they had pasted earlier. `./check` reports all good.

**Files changed:**

- README.md
- This entry

**Where it stands:**

Done; they can use the corrected form answer.
