**Their words:**

yes

**What I did:**

I checked GitHub: the `gh` CLI is signed in as teoad95, and `tadamantidis/never-say-it-twice` does not exist, so I did not create or push anything.

I started hardening:
- I wrote a 22-prompt check of rule capture through the real model: non-rules, indirect rules, a contradiction, "it's merged", "you broke it again", an already-kept rule and an API key. All 22 got the right action.
- I fixed issues it showed in the rule fields: globs that guessed file names (the model now gets the real file names the message is about, and gets a note when a glob matches no file), a forbid covering only one of several globs, and a date rule ending at the start of its last day instead of after it.
- I wrote 21 regression tests (no model calls) covering every job plus secret redaction. All pass.
- I added both to the repo and documented them in the README.

**Files changed:**

- `solution/scripts/nsit.py`
- `tests/test_nsit.py`, `tests/capture_eval.py` (new)
- `README.md`

**Where it stands:**

Hardening under way, committed locally. Waiting for them: which GitHub account or name to publish under (teoad95 vs tadamantidis), and the go-ahead to create the public repo and push.
