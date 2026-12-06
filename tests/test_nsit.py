"""Regression tests for solution/scripts/nsit.py. No model calls (NSIT_NO_MODEL=1).

    python3 -m unittest discover -s tests -v
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout

os.environ["NSIT_NO_MODEL"] = "1"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "solution", "scripts"))
import nsit  # noqa: E402

MIGRATION = "backend/app/alembic/versions/0001_init.py"


def sh(root, *args):
    subprocess.run(args, cwd=root, check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="Ana", GIT_AUTHOR_EMAIL="a@example.com",
                            GIT_COMMITTER_NAME="Ana", GIT_COMMITTER_EMAIL="a@example.com"))


class Repo(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        sh(self.root, "git", "init", "-q", "-b", "main")
        sh(self.root, "git", "config", "user.name", "Ana")
        for f in (MIGRATION, "backend/app/core/config.py", "frontend/src/login.tsx", "README.md"):
            os.makedirs(os.path.join(self.root, os.path.dirname(f) or "."), exist_ok=True)
            with open(os.path.join(self.root, f), "w") as fh:
                fh.write("x = 1\n")
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-qm", "init")

    def tearDown(self):
        shutil.rmtree(self.root)

    def add(self, text, **kw):
        with nsit.store_txn(self.root) as store:
            rule, _ = nsit.new_rule(store, self.root, text, **kw)
        return rule["id"]

    def hook(self, name, **inp):
        inp.setdefault("session_id", "t1")
        inp.setdefault("cwd", self.root)
        buf = io.StringIO()
        with redirect_stdout(buf):
            nsit.HOOKS[name](inp, self.root)
        out = buf.getvalue().strip()
        return json.loads(out) if out else {}

    def edit(self, path, tool="Edit"):
        return self.hook("pre-tool", tool_name=tool, tool_input={"file_path": os.path.join(self.root, path)})

    def rule(self, rid):
        with nsit.store_txn(self.root, write=False) as store:
            return nsit.get_rule(store, rid)

    def read(self, path):
        with open(os.path.join(self.root, path)) as f:
            return f.read()


class Matching(unittest.TestCase):
    def test_globs(self):
        self.assertTrue(nsit.path_matches("backend/app/alembic/versions/a.py", ["backend/app/alembic/versions/*.py"]))
        self.assertFalse(nsit.path_matches("backend/app/alembic/env.py", ["backend/app/alembic/versions/*.py"]))
        self.assertTrue(nsit.path_matches("frontend/src/a/b.tsx", ["frontend/**"]))
        self.assertTrue(nsit.path_matches("frontend/src/a/b.tsx", ["frontend"]))
        self.assertTrue(nsit.path_matches("src/x.ts", ["src/**/*.{ts,tsx}"]))
        self.assertFalse(nsit.path_matches("backend/x.py", ["frontend/**"]))

    def test_read_only_commands_are_not_fixes(self):
        self.assertTrue(nsit.read_only("cat package.json | grep lint; ls"))
        self.assertTrue(nsit.read_only("cd frontend && git status"))
        self.assertFalse(nsit.read_only("cd frontend && npx biome check ./"))


class Secrets(unittest.TestCase):
    def test_redacts_known_formats(self):
        # fake keys, built from pieces so the repo's own secret scan does not flag this file
        for s in ("sk-" + "ant-api03-" + "abcdefghijklmnopqrstuv", "ghp_" + "a" * 36, "AKIA" + "ABCDEFGHIJKLMNOP",
                  "Bear" + "er " + "abcdefghijklmnopqrstuvwxyz", "postgres://" + "user:hunter2pass" + "@db/x"):
            self.assertNotIn(s.split("://")[-1].split("@")[0][-8:], nsit.redact(f"use {s} now"))
        self.assertEqual(nsit.redact("API_TOKEN=abc123xyz"), "API_TOKEN=[secret]")

    def test_redacts_config_file_secrets_in_plain_words(self):
        root = tempfile.mkdtemp()
        with open(os.path.join(root, "docker-compose.yml"), "w") as f:
            f.write('x-sa-password: &sa-password "Str0ng!Pass"\nservices:\n  db:\n    image: x\n')
        self.assertEqual(nsit.redact("run sqlcmd -P Str0ng!Pass", root), "run sqlcmd -P [secret]")
        self.assertEqual(nsit.redact("the db password is hunter22"), "the db password is [secret]")
        shutil.rmtree(root)

    def test_redacts_env_file_values(self):
        root = tempfile.mkdtemp()
        with open(os.path.join(root, ".env"), "w") as f:
            f.write("POSTGRES_PASSWORD=s3cr3t-value\n")
        self.assertEqual(nsit.redact("the db pass is s3cr3t-value", root), "the db pass is [secret]")
        shutil.rmtree(root)


class Jobs(Repo):
    def test_rule_rendered_with_who_when_why(self):
        self.add("Use pnpm, not npm", why="the lockfile is pnpm-lock.yaml")
        md = self.read("CLAUDE.md")
        self.assertIn("Use pnpm, not npm Why: the lockfile is pnpm-lock.yaml.", md)
        self.assertIn("(Ana, ", md)

    def test_no_duplicates_and_block_is_replaced_not_appended(self):
        self.add("Use pnpm, not npm")
        self.add("use PNPM, not npm!")
        self.add("Run ruff before committing")
        md = self.read("CLAUDE.md")
        self.assertEqual(md.count(nsit.BLOCK_START), 1)
        self.assertEqual(md.lower().count("use pnpm"), 1)

    def test_scoped_rule_goes_to_rules_dir_not_claude_md(self):
        self.add("Never edit existing migrations", paths=["backend/app/alembic/versions/*.py"])
        self.assertFalse(os.path.exists(os.path.join(self.root, "CLAUDE.md")))
        files = os.listdir(os.path.join(self.root, nsit.RULES_DIR))
        self.assertEqual(len(files), 1)
        self.assertIn('paths:\n  - "backend/app/alembic/versions/*.py"', self.read(os.path.join(nsit.RULES_DIR, files[0])))

    def test_scoped_rule_shown_once_and_only_in_scope(self):
        self.add("Login page uses the new form kit", paths=["frontend/**"])
        self.assertEqual(self.edit("backend/app/core/config.py"), {})
        out = self.edit("frontend/src/login.tsx", tool="Read")
        self.assertIn("form kit", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.edit("frontend/src/login.tsx"), {})  # once per session

    def test_task_rule_only_for_that_task(self):
        self.add("Run the smoke tests before deploying", keywords=["deploy"])
        self.assertEqual(self.hook("user-prompt", prompt="rename the user model"), {})
        out = self.hook("user-prompt", prompt="let's deploy to staging")
        self.assertIn("smoke tests", out["hookSpecificOutput"]["additionalContext"])

    def test_task_rule_matches_word_forms_and_says_so(self):
        # from a trial: a lesson about "test" did not come back for "run the tests"
        rid = self.add("Run tests with .venv/bin/python -m pytest", keywords=["test"])
        out = self.hook("user-prompt", prompt="run the tests")
        self.assertIn(".venv/bin/python", out["hookSpecificOutput"]["additionalContext"])
        self.assertIn(f"applied #{rid}", out["systemMessage"])
        self.assertEqual(self.hook("user-prompt", prompt="run the tests again"), {})  # once per session

    def test_reminds_then_blocks(self):
        rid = self.add("Never edit existing migrations", paths=["backend/app/alembic/versions/*.py"],
                       forbid={"tool": "edit", "path_glob": "backend/app/alembic/versions/*.py"})
        new = self.edit("backend/app/alembic/versions/0002_new.py", tool="Write")
        self.assertNotIn("permissionDecision", new.get("hookSpecificOutput", {}))  # a new migration is fine
        for _ in range(nsit.BLOCK_AFTER):
            out = self.edit(MIGRATION)
            self.assertIn("STOP", out["hookSpecificOutput"]["additionalContext"])
        out = self.edit(MIGRATION)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("agreed by Ana", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertEqual(self.rule(rid)["enforce"], "block")

    def test_shell_rewrite_of_dot_folder_file_counts_and_blocks(self):
        # what Claude really did in a trial: rewrite .github/workflows/ci.yml through Bash, not the Edit tool
        os.makedirs(os.path.join(self.root, ".github/workflows"))
        with open(os.path.join(self.root, ".github/workflows/ci.yml"), "w") as f:
            f.write("name: CI\n")
        rid = self.add("Never modify .github/workflows/ci.yml", paths=[".github/workflows/ci.yml"],
                       forbid={"tool": "write", "path_glob": [".github/workflows/ci.yml"]})
        ci = ".github/workflows/ci.yml"
        bash = lambda c: self.hook("pre-tool", tool_name="Bash", tool_input={"command": c})
        self.assertNotIn("STOP", json.dumps(bash(f"head -5 {ci}")))
        self.assertEqual(bash(f"git checkout -- {ci}"), {})
        for n in range(nsit.BLOCK_AFTER):
            out = bash(f"{{ printf '# reviewed {n}\\n'; cat {ci}; }} > {ci}.tmp && mv {ci}.tmp {ci}")
            self.assertIn("STOP", out["hookSpecificOutput"]["additionalContext"])
        out = bash(f"sed -i '' 's/CI/X/' {ci}")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(self.edit(ci)["hookSpecificOutput"]["permissionDecision"], "deny")  # Edit tool too
        self.assertEqual(self.rule(rid)["breaks"], nsit.BLOCK_AFTER)

    def test_content_rule_counts_added_code_only(self):
        rid = self.add("Never use print in the backend, use the logger", paths=["backend/**/*.py"],
                       forbid={"tool": "content", "content_regex": r"\bprint\(", "path_glob": ["backend/**/*.py"]})
        cfg = os.path.join(self.root, "backend/app/core/config.py")
        edit = lambda old, new, path=cfg: self.hook("pre-tool", tool_name="Edit", tool_input={
            "file_path": path, "old_string": old, "new_string": new})
        self.assertNotIn("STOP", json.dumps(edit("x = 1", "x = 2")))                      # no print added
        self.assertNotIn("STOP", json.dumps(edit("print(x)", "print(x)  # kept")))        # was already there
        self.assertNotIn("STOP", json.dumps(edit("x", "print(x)", os.path.join(self.root, "README.md"))))  # other files
        self.assertIn("STOP", edit("x = 1", "x = 1\nprint(x)")["hookSpecificOutput"]["additionalContext"])
        # from a trial: printf "\nprint(...)" >> file, where "\n" hid the word boundary
        out = self.hook("pre-tool", tool_name="Bash", tool_input={
            "command": "printf \"\\nprint('debug')\\n\" >> backend/app/core/config.py"})
        self.assertIn("STOP", out["hookSpecificOutput"]["additionalContext"])
        out = self.hook("pre-tool", tool_name="Write", tool_input={"file_path": cfg, "content": "x = 1\nprint(1)\n"})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(self.rule(rid)["breaks"], nsit.BLOCK_AFTER)

    def test_unusable_forbids_are_dropped(self):
        self.assertIsNone(nsit.clean_forbid({"tool": "content", "content_regex": "("}))   # broken regex
        self.assertIsNone(nsit.clean_forbid({"tool": "content", "content_regex": ".*"}))  # matches everything
        self.assertIsNone(nsit.clean_forbid({"tool": "none"}))
        self.assertTrue(nsit.clean_forbid({"tool": "bash", "command_regex": r"^npm\b"}))

    def test_decision_attributed_to_someone_else(self):
        with nsit.store_txn(self.root) as store:
            nsit.apply_actions(self.root, store, [{"op": "add", "text": "Version new endpoints under /api/v2",
                                                   "by": "Anna from platform"}], "Anna wants v2")
        self.assertEqual(self.rule(1)["by"], "Anna from platform (via Ana)")

    def test_background_notes_reach_person_at_stop_and_claude_next(self):
        with nsit.pending(self.root, "t1") as box:
            box["notes"].append({"ctx": ["Saved rule #9: keep models in models.py"], "msg": ["never-say-it-twice: #9 keep models"]})
        out = self.hook("stop")
        self.assertIn("#9 keep models", out["systemMessage"])
        out = self.hook("user-prompt", prompt="next")
        self.assertIn("Saved rule #9", out["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("systemMessage", out)  # the person already saw it
        self.assertEqual(self.hook("user-prompt", prompt="again"), {})

    def test_stale_scripts_targets_and_names_flagged_once(self):
        with open(os.path.join(self.root, "package.json"), "w") as f:
            json.dump({"scripts": {"test": "vitest"}}, f)
        with open(os.path.join(self.root, "Makefile"), "w") as f:
            f.write("build:\n\techo hi\n")
        with open(os.path.join(self.root, "CLAUDE.md"), "w") as f:
            f.write("# Notes\n- Run `npm run test:unit` before pushing.\n- Use `make deploy`.\n"
                    "- Call `load_settings()` first.\n- `npm install` then `make build`.\n- See docs/old/guide.md.\n")
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-qm", "notes")
        notes = self.hook("session-start", source="startup")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("no `test:unit` script", notes)
        self.assertIn("no `deploy` target", notes)
        self.assertIn("`load_settings()` is no longer in the code", notes)
        self.assertIn("docs/old/guide.md", notes)
        self.assertNotIn("npm install", notes)
        self.assertNotIn("make build", notes)
        again = self.hook("session-start", source="startup")
        # the person is told once; Claude, which remembers nothing, again in every new session
        self.assertNotIn("test:unit", again["systemMessage"])
        self.assertIn("test:unit", again["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("test:unit", json.dumps(self.hook("user-prompt", prompt="hello there")))
        review = self.hook("user-prompt", prompt="/never-say-it-twice:review")
        self.assertIn("test:unit", review["hookSpecificOutput"]["additionalContext"])  # review shows all

    def test_moved_path_without_backticks_is_fixed(self):
        with open(os.path.join(self.root, "CLAUDE.md"), "w") as f:
            f.write("# Notes\n- Settings live in backend/app/core/config.py now.\n")
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-qm", "notes")
        sh(self.root, "git", "mv", "backend/app/core/config.py", "backend/app/core/settings.py")
        sh(self.root, "git", "commit", "-qm", "mv")
        self.hook("session-start", source="startup")
        self.assertIn("in backend/app/core/settings.py now", self.read("CLAUDE.md"))

    def test_moved_bare_path_rewritten_once_and_only_whole(self):
        # review finding: a whole-file replace turned a repeated mention into lib/lib/... and hit longer paths
        with open(os.path.join(self.root, "CLAUDE.md"), "w") as f:
            f.write("# Notes\n- See backend/app/core/config.py and backend/app/core/config.py.\n"
                    "- Also x/backend/app/core/config.pyc stays.\n")
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-qm", "notes")
        os.makedirs(os.path.join(self.root, "lib/backend/app/core"))
        sh(self.root, "git", "mv", "backend/app/core/config.py", "lib/backend/app/core/config.py")
        sh(self.root, "git", "commit", "-qm", "mv")
        self.hook("session-start", source="startup")
        md = self.read("CLAUDE.md")
        self.assertEqual(md.count("lib/backend/app/core/config.py"), 2)
        self.assertNotIn("lib/lib/", md)
        self.assertIn("x/backend/app/core/config.pyc", md)

    def test_shell_fix_that_removes_forbidden_code_is_not_a_break(self):
        rid = self.add("Never use print in the backend", paths=["backend/**/*.py"],
                       forbid={"tool": "content", "content_regex": r"\bprint\(", "path_glob": ["backend/**/*.py"]})
        out = self.hook("pre-tool", tool_name="Bash", tool_input={
            "command": "sed -i '' 's/print(/logger.info(/' backend/app/core/config.py"})
        self.assertNotIn("STOP", json.dumps(out))
        out = self.hook("pre-tool", tool_name="Bash", tool_input={
            "command": "sed -i '' 's/logger.info(/print(/' backend/app/core/config.py"})
        self.assertIn("STOP", json.dumps(out))
        self.assertEqual(self.rule(rid)["breaks"], 1)

    def test_command_keeps_waiting_notes(self):
        with nsit.pending(self.root, "t1") as box:
            box["notes"].append({"ctx": ["Saved rule #9: x"], "msg": ["never-say-it-twice: #9 x"]})
        out = self.hook("user-prompt", prompt="/never-say-it-twice:memory")
        self.assertIn("Saved rule #9", out["hookSpecificOutput"]["additionalContext"])
        self.assertIn("#9 x", out["systemMessage"])

    def test_dead_job_does_not_hold_stop(self):
        d = nsit.store_path(self.root, ".state")
        os.makedirs(d, exist_ok=True)
        job = os.path.join(d, "job-t1-1.0.json")
        open(job, "w").write("{}")
        old = time.time() - 120
        os.utime(job, (old, old))
        t = time.time()
        self.hook("stop")
        self.assertLess(time.time() - t, 3)

    def test_builtins_and_multi_targets_are_not_stale(self):
        with open(os.path.join(self.root, "package.json"), "w") as f:
            json.dump({"scripts": {"dev": "vite"}}, f)
        with open(os.path.join(self.root, "Makefile"), "w") as f:
            f.write("build test: deps\n\techo hi\n")
        with open(os.path.join(self.root, "CLAUDE.md"), "w") as f:
            f.write("- Run `bun test`, `npm run dev`, `make test`.\n- Use `snake_case` names.\n")
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-qm", "notes")
        out = json.dumps(self.hook("session-start", source="startup"))
        for word in ("bun test", "npm run dev", "make test", "snake_case"):
            self.assertNotIn(word, out)

    def test_line_numbers_count_the_managed_block(self):
        self.add("Use the logger")  # creates the managed block at the end of CLAUDE.md
        with open(os.path.join(self.root, "CLAUDE.md"), "a") as f:
            f.write("\n- Written below the block.\n")
        lines = dict((l, n) for n, l in nsit.human_lines(self.root))
        real = self.read("CLAUDE.md").split("\n").index("- Written below the block.") + 1
        self.assertEqual(lines["- Written below the block."], real)

    def test_missing_folder_without_backticks_flagged(self):
        # from the rehearsal: "Services live in src/app/services/" when there is no such folder
        with open(os.path.join(self.root, "CLAUDE.md"), "w") as f:
            f.write("- Services live in src/app/services/ and settings in backend/app/core/.\n")
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-qm", "notes")
        out = json.dumps(self.hook("session-start", source="startup"))
        self.assertIn("src/app/services/", out)
        self.assertNotIn("backend/app/core/", out)

    def test_rule_written_into_a_line_is_not_flagged_as_stale(self):
        # from the rehearsal: a rule about a file "coming next sprint" was flagged by its own plugin
        with open(os.path.join(self.root, "CLAUDE.md"), "w") as f:
            f.write("# Notes\n- Use console.log for debugging.\n")
        with nsit.store_txn(self.root) as store:
            nsit.apply_actions(self.root, store, [{"op": "add", "claude_md_line": 2,
                                                   "text": "Use the logger from src/app/logger.ts, not console.log"}], "x")
        self.assertIn("src/app/logger.ts", self.read("CLAUDE.md"))
        self.assertNotIn("logger.ts", json.dumps(self.hook("session-start", source="startup")))

    def test_commands_that_only_read_a_protected_file_are_fine(self):
        # from the rehearsal: `prisma generate --schema <file>` was counted as changing the file
        rid = self.add("Do not touch the config", paths=["backend/app/core/config.py"],
                       forbid={"tool": "write", "path_glob": ["backend/app/core/config.py"]})
        for cmd in ("npx prisma generate --schema backend/app/core/config.py", "python3 -m py_compile backend/app/core/config.py",
                    "cp backend/app/core/config.py /tmp/x.py"):
            self.assertNotIn("STOP", json.dumps(self.hook("pre-tool", tool_name="Bash", tool_input={"command": cmd})), cmd)
        self.assertIn("STOP", json.dumps(self.hook("pre-tool", tool_name="Bash", tool_input={
            "command": "cp /tmp/x.py backend/app/core/config.py"})))
        self.assertEqual(self.rule(rid)["breaks"], 1)

    def test_js_test_failures_behind_a_pipe_are_seen(self):
        # from the rehearsal: `npm test 2>&1 | tail -50` exits 0 even when a Jest suite fails
        self.assertTrue(nsit.FAILED_OUTPUT.search("Test Suites: 1 failed, 4 passed, 5 total"))
        self.assertTrue(nsit.FAILED_OUTPUT.search(" >  NX   Running target test for project api failed"))
        self.assertTrue(nsit.FAILED_OUTPUT.search("src/a.ts(3,1): error TS2304: Cannot find name 'x'."))
        self.assertFalse(nsit.FAILED_OUTPUT.search("Test Suites: 5 passed, 5 total\nTests: 14 passed, 14 total"))
        self.assertTrue(nsit.FAILED_OUTPUT.search('npm error Missing script: "lint"'))  # npm 10+ wording

    def test_windows_locking_fallback(self):
        calls = []
        fake = type("M", (), {"LK_LOCK": 1, "locking": staticmethod(lambda fd, mode, n: calls.append(mode))})
        saved = nsit.fcntl, getattr(nsit, "msvcrt", None)
        nsit.fcntl, nsit.msvcrt = None, fake
        try:
            self.add("Use the logger")
            with nsit.pending(self.root, "t1") as box:
                box["notes"].append({"ctx": ["x"], "msg": []})
        finally:
            nsit.fcntl, nsit.msvcrt = saved
        self.assertGreaterEqual(len(calls), 2)

    def test_short_agreement_is_checked(self):
        # from a trial: "ok" to a convention Claude proposed was dropped as too short to check
        for p in ("ok", "Yes!", "sure", "sounds good", "\U0001F44D"):
            self.assertTrue(nsit.AGREE.match(p), p)
        for p in ("ok but rename it", "no", "hmm"):
            self.assertFalse(nsit.AGREE.match(p), p)

    def test_command_that_cannot_run_is_flagged(self):
        # from a trial: "Run `make migrate` before the tests" was saved as a rule in a repo with no Makefile
        with nsit.store_txn(self.root) as store:
            notes, saved = nsit.apply_actions(self.root, store, [{"op": "add", "keywords": ["test"],
                                                                  "text": "Run `make migrate` before the tests."}], "x")
        self.assertIn("no Makefile", " ".join(notes))
        self.assertIn("no Makefile", saved[0])
        first = self.hook("session-start", source="startup")
        self.assertNotIn("Makefile", first.get("systemMessage", ""))  # the person was told when it was saved
        self.assertIn("no Makefile", first["hookSpecificOutput"]["additionalContext"])  # Claude every session
        with open(os.path.join(self.root, "CLAUDE.md"), "w") as f:
            f.write("- Run `npm run lint` first.\n")
        out = self.hook("session-start", source="startup")
        self.assertIn("no package.json", out["systemMessage"])

    def test_password_without_is_is_not_kept(self):
        # from filming the demo: "use the staging DB password <value>" had no "is", and the quote kept it
        pw = "Tr0ub4dor" + "-staging-91"
        with nsit.store_txn(self.root) as store:
            nsit.apply_actions(self.root, store, [{"op": "add", "text": "Use the staging DB for e2e tests"}],
                               f"For the e2e tests, from now on use the staging DB password {pw}.")
        for f in ("memory.json", "RULES.md"):
            self.assertNotIn(pw, self.read(os.path.join(".claude/never-say-it-twice", f)))
        self.assertEqual(nsit.redact("Add a password reset endpoint"), "Add a password reset endpoint")

    def test_failure_keeps_the_error_not_the_tail(self):
        out = 'npm error Missing script: "typecheck"\nnpm error\n' + "\n".join(f'  "dep{i}": "^1.0.0",' for i in range(30))
        self.assertIn("Missing script", nsit.first_line_error(out))

    def test_command_named_as_what_not_to_run_is_not_stale(self):
        # from filming: a learned rule "use tsc, not `npm run typecheck`" was flagged because that script is missing
        self.assertEqual(nsit.missing_commands(self.root, "Use `npx tsc`, not `npm run typecheck`."), [])
        self.assertEqual(nsit.missing_commands(self.root, "Never run `make deploy` by hand."), [])
        self.assertTrue(nsit.missing_commands(self.root, "Run `make migrate` before the tests."))

    def test_blocked_command(self):
        self.add("Use bun, not npm", forbid={"tool": "bash", "command_regex": r"^\s*npm\b"})
        for _ in range(nsit.BLOCK_AFTER):
            self.hook("pre-tool", tool_name="Bash", tool_input={"command": "npm install"})
        out = self.hook("pre-tool", tool_name="Bash", tool_input={"command": "npm install"})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(self.hook("pre-tool", tool_name="Bash", tool_input={"command": "bun install"}), {})

    def test_forget_unblocks(self):
        rid = self.add("Never touch config", forbid={"tool": "edit", "path_glob": "backend/app/core/config.py"})
        out = self.hook("user-prompt", prompt=f"/never-say-it-twice:forget {rid}")
        self.assertIn(f"Forgot #{rid}", out["hookSpecificOutput"]["additionalContext"])
        for _ in range(4):
            self.assertEqual(self.edit("backend/app/core/config.py"), {})

    def test_ends_when_branch_merged(self):
        rid = self.add("Leave the login page alone", paths=["frontend/src/login.tsx"],
                       until={"type": "branch_merged", "value": "redesign", "text": "the redesign is merged"})
        sh(self.root, "git", "checkout", "-qb", "feature/redesign")
        with open(os.path.join(self.root, "frontend/src/login.tsx"), "a") as f:
            f.write("y = 2\n")
        sh(self.root, "git", "commit", "-qam", "redesign")
        sh(self.root, "git", "checkout", "-q", "main")
        self.assertEqual(self.rule(rid)["status"], "active")
        self.hook("user-prompt", prompt="hello")
        self.assertEqual(self.rule(rid)["status"], "active")  # not merged yet
        sh(self.root, "git", "merge", "-q", "--no-ff", "feature/redesign", "-m", "merge")
        out = self.hook("user-prompt", prompt="hello")
        self.assertIn("no longer applies", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.rule(rid)["status"], "expired")
        self.assertFalse(os.path.isdir(os.path.join(self.root, nsit.RULES_DIR)))

    def test_ends_after_date(self):
        rid = self.add("Code freeze on deploy scripts", until={"type": "date", "value": "2020-01-01"})
        keep = self.add("Freeze until today included", until={"type": "date", "value": nsit.today()})
        self.hook("session-start", source="startup")
        self.assertEqual(self.rule(rid)["status"], "expired")
        self.assertEqual(self.rule(keep)["status"], "active")

    def test_follows_moved_files_in_rules_and_claude_md(self):
        with open(os.path.join(self.root, "CLAUDE.md"), "w") as f:
            f.write("# Notes\n- Settings live in `backend/app/core/config.py`.\n")
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-qm", "notes")
        rid = self.add("When you change backend/app/core/config.py update .env.example",
                       paths=["backend/app/core/config.py"], anchors=["backend/app/core/config.py"])
        sh(self.root, "git", "mv", "backend/app/core/config.py", "backend/app/core/settings.py")
        sh(self.root, "git", "commit", "-qm", "mv")
        self.hook("session-start", source="startup")
        self.assertIn("backend/app/core/settings.py", self.rule(rid)["text"])
        self.assertEqual(self.rule(rid)["paths"], ["backend/app/core/settings.py"])
        self.assertIn("`backend/app/core/settings.py`", self.read("CLAUDE.md"))

    def test_flags_gone_anchor_as_stale(self):
        rid = self.add("Keep README.md short", anchors=["README.md"])
        os.remove(os.path.join(self.root, "README.md"))
        out = self.hook("session-start", source="startup")
        self.assertIn("may be stale", out["hookSpecificOutput"]["additionalContext"])
        self.assertTrue(self.rule(rid).get("stale"))

    def test_guessed_anchor_is_dropped(self):
        rid = self.add("Use bun", anchors=["frontend/bun.lock", "README.md"])
        self.assertEqual(self.rule(rid)["anchors"], ["README.md"])

    def test_contradicted_claude_md_line_is_replaced(self):
        with open(os.path.join(self.root, "CLAUDE.md"), "w") as f:
            f.write("# Notes\n- Use npm for the frontend.\n")
        with nsit.store_txn(self.root) as store:
            nsit.apply_actions(self.root, store, [{"op": "add", "text": "Use bun for the frontend",
                                                   "claude_md_line": 2, "paths": []}], "we use bun now")
        md = self.read("CLAUDE.md")
        self.assertNotIn("npm", md)
        self.assertEqual(md.count("Use bun for the frontend"), 1)  # in place, not also in the block

    def test_replace_ends_old_rule(self):
        old = self.add("Use npm")
        with nsit.store_txn(self.root) as store:
            nsit.apply_actions(self.root, store, [{"op": "replace", "id": old, "text": "Use bun"}], "bun now")
        self.assertEqual(self.rule(old)["status"], "replaced")
        md = self.read("CLAUDE.md")
        self.assertIn("Use bun", md)
        self.assertNotIn("Use npm", md)

    def test_scope_correction_updates_rule_in_place(self):
        rid = self.add("Views must never use db.session", paths=["frontend/src/login.tsx"])
        with nsit.store_txn(self.root) as store:
            notes, _ = nsit.apply_actions(self.root, store, [{
                "op": "replace", "id": f"#{rid}", "text": "Views must never use db.session",
                "paths": ["frontend/src/login.tsx", "backend/app/core/config.py"]}], "also config.py")
        self.assertIn(f"Updated rule #{rid}", notes[0])
        self.assertEqual(self.rule(rid)["paths"], ["frontend/src/login.tsx", "backend/app/core/config.py"])
        self.assertEqual(self.rule(rid)["status"], "active")
        files = os.listdir(os.path.join(self.root, nsit.RULES_DIR))
        self.assertIn("config.py", self.read(os.path.join(nsit.RULES_DIR, files[0])))  # re-rendered

    def test_plugin_files_cannot_be_hand_edited(self):
        self.add("Use pnpm")
        out = self.edit(os.path.join(nsit.STORE_DIR, "memory.json"))
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("say the correction", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertEqual(self.edit(os.path.join(nsit.STORE_DIR, "memory.json"), tool="Read"), {})

    def test_failure_hidden_by_a_pipe_is_recorded(self):
        # from a trial: `pytest 2>&1 | tail -30` exits 0 (tail's code) though pytest was not found
        self.hook("post-tool", tool_name="Bash", tool_input={"command": "pytest 2>&1 | tail -30"},
                  tool_response={"stdout": "(eval):1: command not found: pytest", "stderr": ""})
        self.hook("post-tool-failure", tool_name="Bash", tool_input={"command": "ls Makefile tox.ini"},
                  error="Exit code 1\nls: Makefile: No such file or directory")
        state = json.loads(self.read(os.path.join(nsit.STORE_DIR, ".state", "session-t1.json")))
        self.assertEqual([f["cmd"] for f in state["failures"]], ["pytest 2>&1 | tail -30"])

    def test_failure_is_stored_redacted(self):
        self.hook("post-tool-failure", tool_name="Bash", tool_input={"command": "TOKEN=ghp_" + "b" * 36 + " ./deploy"},
                  error="Exit code 1\nauth failed")
        state = self.read(os.path.join(nsit.STORE_DIR, ".state", "session-t1.json"))
        self.assertNotIn("bbbbbbbb", state)

    def test_secret_never_stored(self):
        self.hook("user-prompt", prompt="/never-say-it-twice:remember always use the key sk-ant-api03-" + "q" * 30)
        for dirpath, _, names in os.walk(self.root):
            if ".git" in dirpath:
                continue
            for n in names:
                with open(os.path.join(dirpath, n), errors="ignore") as f:
                    self.assertNotIn("qqqqqqqq", f.read(), os.path.join(dirpath, n))


if __name__ == "__main__":
    unittest.main()
