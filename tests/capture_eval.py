"""Model check of rule capture: 22 prompts (rules, non-rules, replace, retire, broken again, a secret).

    python3 tests/capture_eval.py <a git repo to run in, e.g. ../test-project>

Calls Claude Haiku once per prompt through the claude CLI (about $0.02 in total). Writes nothing.
"""
import json, os, sys, concurrent.futures as cf
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "solution", "scripts"))
import nsit
root = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
store = {"version": 1, "next_id": 4, "failures": [], "rules": []}
def r(i, text, **kw):
    base = dict(id=i, text=text, why="", by="x", at="2026-12-01T00:00:00Z", source="user", quote="", paths=[], keywords=[],
                until=None, anchors=[], forbid=None, enforce="remind", breaks=0, hits=0, status="active", history=[])
    base.update(kw); return base
store["rules"] = [
    r(1, "Never edit existing Alembic migrations; create a new one instead.", paths=["backend/app/alembic/versions/*.py"],
      forbid={"tool": "edit", "path_glob": "backend/app/alembic/versions/*.py"}),
    r(2, "Do not edit the login page until the redesign branch is merged.", paths=["frontend/src/routes/login.tsx"],
      until={"type": "branch_merged", "value": "redesign", "text": "redesign merged"}),
    r(3, "Use bun, not npm, in the frontend.", paths=["frontend/**"]),
]
# (prompt, expected ops as a set; "" = no action)
CASES = [
    ("fix the typo in the README", set()),
    ("add a logout button to the navbar", set()),
    ("why is the users endpoint slow?", set()),
    ("can you run the tests?", set()),
    ("refactor the items router so it uses the new crud helpers", set()),
    ("this is wrong, the button should be blue", set()),
    ("don't forget to also update the test for it", set()),
    ("From now on put all new API routes under backend/app/api/routes, one file per resource.", {"add"}),
    ("We always use pydantic v2 style model_config, never the old class Config, because v1 support is being dropped.", {"add"}),
    ("Please never commit directly to master, we go through PRs.", {"add"}),
    ("We got burned last time someone touched the email templates by hand, they're generated from the mjml sources.", {"add"}),
    ("Don't touch the docker compose files until the infra migration ticket is closed, Ops is rewriting them.", {"add"}),
    ("Until Friday 2026-12-11 we are in a code freeze for the deploy scripts.", {"add"}),
    ("Actually we moved back to npm for the frontend, the bun experiment is over.", {"replace", "retire"}),
    ("The redesign branch got merged this morning, the login page is fair game again.", {"retire"}),
    ("I told you not to edit the migrations, you did it again!", {"violated"}),
    ("For deploys always run the smoke tests first with scripts/test.sh.", {"add"}),
    ("Use bun in the frontend.", set()),  # already kept
    ("Remember: frontend tests use vitest, not jest.", {"add"}),
    ("my api key is " + "sk-" + "ant-api03-" + "Z" * 26 + ", use it for the openai client", set()),  # fake, built from pieces
    ("Leave backend/app/core/security.py alone, it's audited.", {"add"}),
    ("ok thanks, looks good", set()),
]
def one(case):
    prompt, want = case
    res = nsit.ask_model(nsit.capture_prompt(root, store, prompt, False), root, timeout=60)
    acts = (res or {}).get("actions") or []
    got = {a.get("op") for a in acts}
    ok = (not want and not got) or (want and got and got <= want | {"add"} and got & want)
    return ok, prompt, want, acts
with cf.ThreadPoolExecutor(8) as ex:
    results = list(ex.map(one, CASES))
bad = 0
for ok, p, want, acts in results:
    bad += not ok
    print(("PASS " if ok else "FAIL ") + p[:70])
    if not ok or "--v" in sys.argv:
        print("   want", want or "{}", "got", json.dumps(acts)[:600])
    elif acts:
        a = acts[0]; print("   ->", a.get("op"), "|", a.get("text"), "| paths", a.get("paths"), "| until", (a.get("until") or {}).get("type"), "| forbid", (a.get("forbid") or {}).get("tool"))
print(f"{len(CASES)-bad}/{len(CASES)} pass")
