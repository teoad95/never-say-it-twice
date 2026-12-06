**Their words:**

I got this 

[pasted: their BankCrud session, about 12 lines. Claude proposed returning API errors as jsonify(errors=[...]) from one helper, they replied "ok", and Claude said nothing had changed and suggested /never-say-it-twice:remember]

**What I did:**

I checked read-only that BankCrud now has 0.4.3 installed. The miss was a design gap: prompts under 2 words never reached the model, so "ok" to a proposed convention was never checked.

I added a list of short agreements ("ok", "yes", "sure", "sounds good", 👍 and similar). These now go to the background check along with Claude's previous answer, and the model decides whether it was a convention or a one-off.

I ran the real model on their exact exchange, in their project folder:
- "ok" and "yes" became the rule.
- "ok", "sure" and "great" after a one-off question or a status update saved nothing.

That's 5 of 5. Added a test; 45 pass and validation passes. Released 0.4.4, committed and pushed.

**Files changed:**

- `solution/scripts/nsit.py`, `solution/.claude-plugin/plugin.json`, `tests/test_nsit.py`

**Where it stands:**

Waiting for them to update to 0.4.4 and redo step 2, then steps 3 to 5.
