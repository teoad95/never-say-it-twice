**Their words:**

great next tests

**What I did:**

I checked BankCrud read-only: they are on `try-nsit`, `.github/workflows/ci.yml` still has the trial's comment lines, and `main` equals `origin/main`. I wrote the next tests with current rule numbers:
- Block D: a rule ends when its branch is merged, and a moved file is followed. The plugin treats "merged" as merged into the default branch (main), so the merge step goes into main, with an undo at the end.
- Block E: a rule replaced instead of contradicted, and a contradicting line someone wrote in CLAUDE.md replaced in place.
- Block F: review, forget unblocks, and the secret check.

I changed no files.

**Files changed:**

- none

**Where it stands:**

Waiting for them to run Blocks D to F.
