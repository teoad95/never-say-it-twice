**Their words:**

will it be a better practise to have this stored in a vector db? For instance if I have them in a vector db I could work simultanouesly with other persons and update the rules for a repo

**What I did:**

I advised against a vector DB for this plugin. Rules are found by scope (folder globs, commands, task words), not by similarity. A shared DB would need a server, credentials and network calls in a plugin that gets judged on an unseen project. Git already shares rules with the team and gives review through PRs. I pointed out the real gap for working at the same time: one `memory.json` with an increasing `next_id` will conflict when two people add rules on different branches. I proposed one file per rule with collision-free ids, and offered to build it. I changed no files.

**Files changed:**

- none

**Where it stands:**

Waiting for them: whether to switch the store to one file per rule for team merging.
