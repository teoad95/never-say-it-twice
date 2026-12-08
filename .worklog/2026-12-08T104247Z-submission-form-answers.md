**Their words:**

project name. Short Summary (one or two sentences) Full description. Plugin folder

Where .claude-plugin/plugin.json sits in your repo. Leave empty if it's in solution/. Does your plugin call a model or the network?*

**What I did:**

I wrote paste-ready answers for their hand-in form, drawn from the README and the code:
- the project name;
- a two-sentence summary;
- a full description covering the six jobs, secrets and commands;
- the plugin folder, which is left empty since plugin.json is in `solution/`;
- the model/network answer: yes. It runs the local `claude -p` CLI with Haiku by default, at three moments, sending redacted text; it can be turned off with the Model setting `off` or `NSIT_NO_MODEL=1`. It makes no other network calls.

No files changed besides this entry.

**Files changed:**

- This entry

**Where it stands:**

Done; waiting for them to fill in the form.
