**Their words:**

I am in session 1 first command. I got this reply from claude 

[pasted: Claude's reply in their BankCrud session saying rule #1 was saved only for bank_app/views.py, not api.py, and offering to edit RULES.md by hand, about 6 lines]

**What I did:**

I read the stored rule in BankCrud read-only. Its scope was only `bank_app/views.py`. Cause: the model was shown only file names matching words of 4+ letters in the message, so "API" never surfaced `api.py`.

Fixes:
- In repos of up to 300 files, the model now sees every file.
- The prompt now says to cover every file the person meant, and to treat a scope correction as a replace.
- Claude is told never to hand-edit the generated rule files, and that the person can correct a rule in words.

I re-ran capture read-only on BankCrud: the scope is now views.py + api.py, "Rule 1 should also apply to api.py" gives a replace, and the ci.yml and templates rules come out right. Tests pass. I bumped the plugin version to 0.2.0 so the update is picked up, then committed and pushed.

**Files changed:**

- `solution/scripts/nsit.py`, `solution/.claude-plugin/plugin.json`

**Where it stands:**

Waiting for them to update the plugin, fix rule #1 by saying so, and continue the walkthrough.
