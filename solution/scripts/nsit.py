#!/usr/bin/env python3
"""never-say-it-twice: a project memory for Claude Code.

One script, standard library only (Python 3.9+). Claude Code runs it as a hook:

    nsit.py hook <session-start|user-prompt|pre-tool|post-tool|post-tool-failure>

and you can run it by hand:

    nsit.py list | show <id> | forget <id> [reason] | review | render

What it keeps, all inside the project:
    .claude/never-say-it-twice/memory.json   every rule, with who said it, when, why, scope and history
    .claude/never-say-it-twice/RULES.md      the same, readable
    .claude/never-say-it-twice/.state/       per-session scratch (git-ignored)
    CLAUDE.md                                one managed block with the rules that apply everywhere
    .claude/rules/never-say-it-twice/*.md    rules scoped to folders (Claude Code loads them natively)

Model calls: when a prompt looks like it states a rule, or a failed shell command is followed by
one that works, it asks Claude Haiku through the local `claude` CLI (`claude -p`). Nothing else
leaves the machine, and everything is passed through redact() before it is sent or stored.
"""
import contextlib
import datetime as dt
try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt
import json
import os
import re
import subprocess
import sys
import time

PLUGIN = "never-say-it-twice"
STORE_DIR = os.path.join(".claude", PLUGIN)
RULES_DIR = os.path.join(".claude", "rules", PLUGIN)
BLOCK_START = "<!-- never-say-it-twice:start -->"
BLOCK_END = "<!-- never-say-it-twice:end -->"


def setting(env, option, default):
    """NSIT_* environment variable, else the plugin option the person set in /config, else the default."""
    for v in (os.environ.get(env), os.environ.get("CLAUDE_PLUGIN_OPTION_" + option)):
        if v not in (None, ""):
            return v
    return default


try:
    BLOCK_AFTER = max(1, int(float(setting("NSIT_BLOCK_AFTER", "BLOCK_AFTER", 2))))  # breaks before blocking
except ValueError:
    BLOCK_AFTER = 2
MODEL = setting("NSIT_MODEL", "MODEL", "haiku")
FILE_TOOLS = ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit")
EDIT_TOOLS = ("Edit", "MultiEdit", "NotebookEdit")
ACTIVE = "active"


# ---------------------------------------------------------------- small helpers

def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t=None):
    return (t or now()).isoformat().replace("+00:00", "Z")


def today():
    return dt.date.today().isoformat()


def run(args, cwd, timeout=10, stdin=None, env=None):
    try:
        p = subprocess.run(args, cwd=cwd, input=stdin, capture_output=True, text=True,
                           timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, "", str(e)


def git(root, *args, timeout=10):
    code, out, _ = run(["git", *args], root, timeout=timeout)
    return out.strip() if code == 0 else None


def project_root(cwd=None):
    cwd = cwd or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    top = git(cwd, "rev-parse", "--show-toplevel")
    return top or os.environ.get("CLAUDE_PROJECT_DIR") or cwd


def lock_file(f):
    """Exclusive lock until f is closed (flock on macOS/Linux, msvcrt on Windows)."""
    if fcntl:
        fcntl.flock(f, fcntl.LOCK_EX)
        return
    f.write(" ")
    f.flush()
    f.seek(0)
    while True:
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)  # retries for ~10 s, then raises
            return
        except OSError:
            continue


def rel(root, path):
    if not path:
        return ""
    p = os.path.abspath(os.path.join(root, path))
    try:
        r = os.path.relpath(p, root)
    except ValueError:  # Windows: another drive
        return p.replace(os.sep, "/")
    return r.replace(os.sep, "/")


def who(root):
    name = git(root, "config", "user.name") or os.environ.get("USER") or "the user"
    return name


# ---------------------------------------------------------------- secrets

SECRET_PATTERNS = [
    r"sk-(?:ant-)?[A-Za-z0-9_-]{16,}",
    r"(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{20,}",
    r"github_pat_[A-Za-z0-9_]{20,}",
    r"npm_[A-Za-z0-9]{20,}",
    r"AKIA[0-9A-Z]{16}",
    r"xox[abprs]-[A-Za-z0-9-]{10,}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)",
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}",  # JWT
    r"(?i)bearer\s+[A-Za-z0-9._~+/-]{12,}",
]
# KEY=value / "key": "value" where the key name says it is secret
SECRET_ASSIGN = re.compile(
    r"(?i)\b([A-Z0-9_.-]*(?:secret|token|passw(?:or)?d|pwd|api[_-]?key|access[_-]?key|private[_-]?key|"
    r"client[_-]?secret|credential|auth)[A-Z0-9_.-]*)(\s*[:=]\s*[\"']?)([^\s\"',;]{4,})")
URL_CREDS = re.compile(r"([a-z][a-z0-9+.-]*://)([^/\s:@]+):([^/\s@]+)@")


SECRET_KEY_NAME = re.compile(r"(?i)(secret|token|passw(?:or)?d|pwd|api[_-]?key|access[_-]?key|private[_-]?key|credential)")
CONFIG_FILE = re.compile(r"(?i)(^|/)(\.env[^/]*|[^/]*\.(ya?ml|ini|toml|cfg|conf|properties)|[^/]*settings[^/]*\.json|appsettings[^/]*\.json)$")
_secret_cache = {}


def env_values(root):
    """Secret values the project itself holds: everything in .env files, plus values given to
    password / secret / token / key names in its config files (docker-compose.yml, *.ini, ...).
    They get scrubbed wherever they show up, even in plain words ("the sa password is ...")."""
    if root in _secret_cache:
        return _secret_cache[root]
    vals = set()
    listed = git(root, "ls-files", "--cached", "--others", "--exclude-standard")
    if listed is None:  # not a git repo: look around the folder instead
        listed = []
        for d, subdirs, files in os.walk(root):
            subdirs[:] = [x for x in subdirs if x not in ("node_modules", ".git", ".venv", "venv", "dist", "build")]
            if os.path.relpath(d, root).count(os.sep) >= 3:
                subdirs[:] = []
            listed += [os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/") for f in files]
    else:
        listed = listed.splitlines()
    names = [n for n in listed if CONFIG_FILE.search(n)][:200]
    try:
        names += [n for n in os.listdir(root) if n.startswith(".env") and n not in names]  # usually git-ignored
    except OSError:
        pass
    for name in names:
        path = os.path.join(root, name)
        try:
            if os.path.getsize(path) > 200_000:
                continue
            with open(path, encoding="utf-8", errors="ignore") as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        is_env = os.path.basename(name).startswith(".env")
        for line in lines:
            m = re.match(r"\s*(?:export\s+)?-?\s*[\"']?([A-Za-z_][A-Za-z0-9_.-]*)[\"']?\s*[:=]\s*(.*)$", line)
            if not m or not (is_env or SECRET_KEY_NAME.search(m.group(1))):
                continue
            v = re.sub(r"^&\S+\s+", "", m.group(2).strip())  # YAML anchor: &name "value"
            v = v.split(" #")[0].strip().strip("\"'")
            if len(v) >= 6 and not v.startswith(("$", "*", "{", "[")) and \
                    v.lower() not in ("changethis", "change-me", "localhost", "true", "false", "required"):
                vals.add(v)
    _secret_cache[root] = vals
    return vals


SECRET_PHRASE = re.compile(r"(?i)\b((?:password|passwd|passphrase|pwd|secret|token|api ?key|access key|credentials?)"
                           r"(?:\s+(?:for|of|on|to)\s+(?:the\s+)?[\w.-]+(?:\s+(?:db|database|server|account))?)?"
                           r"(?:\s*(?:is|was|=|:|->|=>)\s*|\s+)[\"'`]?)([^\s,;\"'`]{6,})")


def secret_like(value):
    """A value after a secret word that looks like a credential, not a word ("password reset", "token budget")."""
    v = value.rstrip(".!?)")
    return len(v) >= 6 and (any(c.isdigit() for c in v) or any(c.isupper() for c in v[1:])
                            or any(not c.isalnum() for c in v))


def redact(text, root=None):
    if not text:
        return text
    text = str(text)
    if root:
        for v in sorted(env_values(root), key=len, reverse=True):
            text = text.replace(v, "[secret]")
    for pat in SECRET_PATTERNS:
        text = re.sub(pat, "[secret]", text)
    text = SECRET_ASSIGN.sub(lambda m: m.group(1) + m.group(2) + "[secret]", text)
    text = SECRET_PHRASE.sub(lambda m: m.group(1) + "[secret]" if secret_like(m.group(2)) else m.group(0), text)
    text = URL_CREDS.sub(lambda m: m.group(1) + "[secret]@", text)
    return text


def scrub(obj, root):
    if isinstance(obj, str):
        return redact(obj, root)
    if isinstance(obj, list):
        return [scrub(x, root) for x in obj]
    if isinstance(obj, dict):
        return {k: scrub(v, root) for k, v in obj.items()}
    return obj


# ---------------------------------------------------------------- store

def store_path(root, *parts):
    return os.path.join(root, STORE_DIR, *parts)


def empty_store():
    return {"version": 1, "next_id": 1, "rules": [], "failures": []}


@contextlib.contextmanager
def store_txn(root, write=True):
    """Locked read-modify-write of memory.json. Hooks can run in parallel."""
    os.makedirs(store_path(root, ".state"), exist_ok=True)
    gi = store_path(root, ".gitignore")
    if not os.path.exists(gi):
        with open(gi, "w") as f:
            f.write(".state/\n")
    with open(store_path(root, ".state", "lock"), "w") as lock:
        lock_file(lock)
        path = store_path(root, "memory.json")
        try:
            with open(path, encoding="utf-8") as f:
                store = json.load(f)
        except (OSError, ValueError):
            store = empty_store()
        before = json.dumps(store, sort_keys=True)
        yield store
        if write and json.dumps(store, sort_keys=True) != before:
            store = scrub(store, root)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(store, f, indent=2, ensure_ascii=False)
                f.write("\n")
            os.replace(tmp, path)
            render(root, store)


def active(store):
    return [r for r in store["rules"] if r.get("status") == ACTIVE]


def get_rule(store, rid):
    for r in store["rules"]:
        if str(r["id"]) == str(rid).lstrip("#"):
            return r
    return None


def norm(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def new_rule(store, root, text, why="", by=None, source="user", paths=None, keywords=None,
             until=None, anchors=None, forbid=None, quote=""):
    for r in active(store):
        if norm(r["text"]) == norm(text):
            return r, False  # already known: never add a duplicate
    rule = {
        "id": store["next_id"],
        "text": redact(text.strip(), root),
        "why": redact((why or "").strip().rstrip("."), root),
        "by": by or who(root),
        "at": iso(),
        "source": source,
        "quote": redact((quote or "")[:300], root),
        "paths": [p for p in (paths or []) if p],
        "keywords": [k.lower() for k in (keywords or []) if k],
        "until": until if until and until.get("type") not in (None, "", "none") else None,
        # only what exists today can go stale later; a guessed path would be flagged at once
        "anchors": [a for a in (anchors or []) if a and (exists(root, a) if looks_like_path(a) else symbol_exists(root, a))],
        "forbid": clean_forbid(forbid),
        "enforce": "remind",
        "breaks": 0,
        "hits": 0,
        "status": ACTIVE,
        "history": [],
    }
    store["next_id"] += 1
    store["rules"].append(rule)
    return rule, True


def clean_forbid(f):
    """Keep a forbid only if the plugin can check it: edit/write (file globs), bash (command regex),
    content (a regex for code that must not be added)."""
    if not isinstance(f, dict) or f.get("tool") not in ("edit", "write", "bash", "content"):
        return None
    for key in {"bash": "command_regex", "content": "content_regex"}.get(f["tool"], "").split():
        try:
            if not f.get(key) or re.compile(f[key]).search(""):
                return None  # missing, or matches everything
        except re.error:
            return None
    return f


def retire(rule, status, reason):
    rule["status"] = status
    rule["ended_at"] = iso()
    rule["ended_why"] = reason
    rule.setdefault("history", []).append({"at": iso(), "what": f"{status}: {reason}"})


# ---------------------------------------------------------------- per-session state

@contextlib.contextmanager
def session_state(root, session_id):
    path = store_path(root, ".state", f"session-{sid_of(session_id)}.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path) as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {"injected": [], "failures": []}
    yield st
    with open(path, "w") as f:
        json.dump(scrub(st, root), f)


def prune_state(root, days=3):
    d = store_path(root, ".state")
    try:
        for n in os.listdir(d):
            p = os.path.join(d, n)
            age = time.time() - os.path.getmtime(p)
            if (n.startswith(("session-", "pending-")) and age > days * 86400) or (n.startswith("job-") and age > 300):
                os.remove(p)  # a job file older than 5 minutes belongs to a capture that died
    except OSError:
        pass


# ---------------------------------------------------------------- matching

def glob_re(glob):
    """Glob to regex: ** spans folders, * and ? stay inside one, {a,b} alternates."""
    g = glob.strip()
    while g.startswith("./"):  # only a "./" prefix: .github/ must stay .github/
        g = g[2:]
    g = g.lstrip("/")
    out, i = "", 0
    while i < len(g):
        c = g[i]
        if g.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
            continue
        if g.startswith("**", i):
            out += ".*"
            i += 2
            continue
        if c == "*":
            out += "[^/]*"
        elif c == "?":
            out += "[^/]"
        elif c == "{":
            j = g.find("}", i)
            if j > i:
                out += "(?:" + "|".join(re.escape(x) for x in g[i + 1:j].split(",")) + ")"
                i = j + 1
                continue
            out += re.escape(c)
        else:
            out += re.escape(c)
        i += 1
    if not re.search(r"[*?{]", g) and "." not in os.path.basename(g):
        out += "(?:/.*)?"  # a bare folder name covers everything inside it
    return re.compile("^" + out + "$")


def path_matches(relpath, globs):
    for g in globs or []:
        try:
            if glob_re(g).match(relpath):
                return True
        except re.error:
            pass
    return False


def forbid_globs(rule):
    """Files a rule forbids changing: its forbid glob(s), or its scope when it has none. Not both: the scope
    can name the files to change instead ("edit the .mjml sources, not the generated .html")."""
    g = (rule.get("forbid") or {}).get("path_glob") or []
    g = [g] if isinstance(g, str) else list(g)
    return g or list(rule.get("paths") or [])


def command_matches(cmd, regex):
    if not regex:
        return False
    try:
        return re.search(regex, cmd) is not None
    except re.error:
        return regex in cmd


def keyword_matches(text, keywords):
    """Whole words, any ending: "test" matches "tests" and "testing", not "latest"."""
    t = norm(text)
    return any(re.search(r"\b" + re.escape(norm(k)) + r"\w*\b", t) for k in keywords or [] if norm(k))


# ---------------------------------------------------------------- model calls

def ask_model(prompt, root, timeout=40):
    """Ask Claude Haiku through the local claude CLI. Returns parsed JSON or None.

    The child run has no tools, no hooks, no settings and no MCP servers, and NSIT_CHILD stops
    this plugin from reacting to it, so it cannot recurse.
    """
    if os.environ.get("NSIT_NO_MODEL") or MODEL == "off":
        return None
    env = dict(os.environ, NSIT_CHILD="1")
    args = ["claude", "-p", "--model", MODEL, "--tools", "", "--max-turns", "1",
            "--no-session-persistence", "--strict-mcp-config", "--setting-sources", "",
            "--settings", '{"disableAllHooks": true}', "--output-format", "json"]
    code, out, err = run(args, root, timeout=timeout, stdin=redact(prompt, root), env=env)
    if code != 0 or not out:
        log(root, f"model call failed: {(err or out)[:300]}")
        return None
    try:
        text = json.loads(out).get("result") or ""
    except ValueError:
        text = out
    return first_json(text)


def first_json(text):
    dec = json.JSONDecoder()
    for m in re.finditer(r"[{\[]", text or ""):
        try:
            obj, _ = dec.raw_decode(text[m.start():])
            return obj
        except ValueError:
            continue
    return None


def log(root, msg):
    try:
        with open(store_path(root, ".state", "log.txt"), "a") as f:
            f.write(f"{iso()} {redact(msg, root)}\n")
    except OSError:
        pass


# ---------------------------------------------------------------- rendering

def rule_line(r):
    s = f"- {r['text']}"
    if r.get("why"):
        s += f" Why: {r['why'].rstrip('.')}."
    if r.get("until"):
        s += f" Until: {r['until'].get('text') or r['until'].get('value')}."
    s += f" ({r.get('by')}, {r['at'][:10]}, #{r['id']})"
    return s


def claude_md_path(root):
    for name in ("CLAUDE.md", os.path.join(".claude", "CLAUDE.md")):
        p = os.path.join(root, name)
        if os.path.exists(p):
            return p
    return os.path.join(root, "CLAUDE.md")


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def write_if_changed(path, text):
    if read(path) == text:
        return False
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return True


def render(root, store):
    rules = active(store)
    everywhere = [r for r in rules if not r["paths"] and not r["keywords"] and not r.get("inline")]
    scoped = [r for r in rules if r["paths"] and not r.get("inline")]

    # 1. CLAUDE.md: one managed block, replaced as a whole, never appended to.
    path = claude_md_path(root)
    text = read(path)
    if everywhere:
        block = "\n".join([BLOCK_START,
                           "## Agreed in this project",
                           "<!-- Kept by the never-say-it-twice plugin from what was said in sessions. "
                           "Change it by saying so to Claude, or with /never-say-it-twice:forget <id>. -->",
                           *[rule_line(r) for r in everywhere],
                           BLOCK_END])
    else:
        block = ""
    if text is None:
        if block:
            write_if_changed(path, block + "\n")
    elif BLOCK_START in text and BLOCK_END in text:
        a, b = text.index(BLOCK_START), text.index(BLOCK_END) + len(BLOCK_END)
        new = text[:a] + block + text[b:]
        if not block:
            new = re.sub(r"\n{3,}", "\n\n", new).rstrip() + "\n"
        write_if_changed(path, new)
    elif block:
        write_if_changed(path, text.rstrip() + "\n\n" + block + "\n")

    # 2. .claude/rules/never-say-it-twice/: one file per scope, loaded by Claude Code only when
    #    Claude touches a matching file.
    rdir = os.path.join(root, RULES_DIR)
    groups = {}
    for r in scoped:
        groups.setdefault(tuple(sorted(r["paths"])), []).append(r)
    wanted = set()
    for paths, rs in groups.items():
        name = re.sub(r"[^a-z0-9]+", "-", " ".join(paths).lower()).strip("-")[:60] or "scoped"
        wanted.add(name + ".md")
        body = ["---", "paths:", *[f'  - "{p}"' for p in paths], "---",
                f"# Agreed for {', '.join(paths)}",
                "<!-- Kept by the never-say-it-twice plugin. -->",
                *[rule_line(r) for r in rs]]
        write_if_changed(os.path.join(rdir, name + ".md"), "\n".join(body) + "\n")
    if os.path.isdir(rdir):
        for n in os.listdir(rdir):
            if n.endswith(".md") and n not in wanted:
                os.remove(os.path.join(rdir, n))
        if not os.listdir(rdir):
            os.rmdir(rdir)

    # 3. A readable copy of everything, ended rules included.
    write_if_changed(store_path(root, "RULES.md"), rules_md(store))


def describe_scope(r):
    bits = []
    if r["paths"]:
        bits.append("files " + ", ".join(r["paths"]))
    if r["keywords"]:
        bits.append("tasks about " + ", ".join(r["keywords"]))
    return "; ".join(bits) or "everywhere"


def rules_md(store):
    out = ["# What never-say-it-twice remembers", "",
           "Generated from memory.json. Active rules first, then ended ones with the reason.", ""]
    for r in active(store):
        out.append(f"## #{r['id']} {r['text']}")
        out.append(f"- said by {r['by']} on {r['at'][:10]} ({r['source']})")
        if r.get("why"):
            out.append(f"- why: {r['why']}")
        if r.get("quote"):
            out.append(f"- in their words: \"{r['quote']}\"")
        out.append(f"- applies to: {describe_scope(r)}")
        if r.get("until"):
            out.append(f"- ends when: {r['until'].get('text') or r['until'].get('value')}")
        if r.get("forbid"):
            out.append(f"- enforced: {r['enforce']} (broken {r['breaks']}x, blocks after {BLOCK_AFTER})")
        out.append("")
    ended = [r for r in store["rules"] if r["status"] != ACTIVE]
    if ended:
        out.append("## Ended")
        for r in ended:
            out.append(f"- ~~#{r['id']} {r['text']}~~ {r['status']} {r.get('ended_at', '')[:10]}: {r.get('ended_why', '')}")
    return "\n".join(out).rstrip() + "\n"


# ---------------------------------------------------------------- keeping rules true

def default_branch(root):
    ref = git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if ref:
        return ref
    for b in ("main", "master", "origin/main", "origin/master"):
        if git(root, "rev-parse", "--verify", "--quiet", b):
            return b
    return "HEAD"


def branch_merged(root, name):
    """True if the branch named (or best matching) `name` is merged into the default branch."""
    target = default_branch(root)
    short = target.split("/")[-1]
    targets = [t for t in (short, "origin/" + short) if git(root, "rev-parse", "--verify", "--quiet", t)] or [target]
    branches = [b for b in (git(root, "branch", "-a", "--format=%(refname:short)") or "").split() if "/" in b or b != "origin"]
    cands = [b for b in branches if b == name or b.endswith("/" + name)] or \
            [b for b in branches if name.lower() in b.lower()]
    cands = [b for b in cands if b.split("/")[-1] not in (short, "HEAD")]
    for b in cands:
        for t in targets:
            code, _, _ = run(["git", "merge-base", "--is-ancestor", b, t], root)
            if code == 0:
                return True
    if not cands:  # branch already deleted: look for its merge commit
        return any(git(root, "log", t, "--merges", "--oneline", "-i", f"--grep={name}", "-n", "1") for t in targets)
    return False


def renames(root):
    """old path -> new path, from recent commits and from the working tree."""
    moved = {}
    out = git(root, "log", "-M", "--diff-filter=R", "--name-status", "--format=", "-n", "200") or ""
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0].startswith("R"):
            moved.setdefault(parts[1], parts[2])
    out = git(root, "status", "--porcelain") or ""
    for line in out.splitlines():
        if " -> " in line:
            a, b = line[3:].split(" -> ", 1)
            moved[a.strip('"')] = b.strip('"')
    # an unstaged move shows as deleted + untracked: pair them by file name
    deleted = [l[3:] for l in out.splitlines() if l[:2].strip() == "D"]
    new = (git(root, "ls-files", "--others", "--exclude-standard") or "").splitlines()
    for d in deleted:
        same = [n for n in new if os.path.basename(n) == os.path.basename(d)]
        if len(same) == 1:
            moved.setdefault(d, same[0])
    return moved


def resolve_move(old, moved):
    """Follow renames of a file or of any folder above it."""
    seen = 0
    while old in moved and seen < 10:
        old, seen = moved[old], seen + 1
    if seen:
        return old
    for a, b in moved.items():
        if old.startswith(a.rstrip("/") + "/"):
            return b.rstrip("/") + old[len(a.rstrip("/")):]
    # whole folder moved: several files moved from a/... to b/...
    parts = old.split("/")
    for i in range(len(parts) - 1, 0, -1):
        prefix = "/".join(parts[:i]) + "/"
        targets = {b[:len(b) - len(a) + len(prefix)] for a, b in moved.items()
                   if a.startswith(prefix) and b.endswith(a[len(prefix):])}
        if len(targets) == 1:
            return targets.pop() + "/".join(parts[i:])
    return None


def looks_like_path(tok):
    return ("/" in tok or re.search(r"\.[A-Za-z0-9]{1,6}$", tok)) and not tok.startswith(("http", "-", "$")) \
        and " " not in tok and not re.search(r"[*?{}<>|]", tok)


def exists(root, p):
    return os.path.exists(os.path.join(root, p.rstrip("/")))


def symbol_exists(root, sym):
    # search the code, not the instructions that mention it
    code, _, _ = run(["git", "grep", "--untracked", "-q", "-w", "-F", sym, "--", ".", ":!CLAUDE.md",
                      ":!**/CLAUDE.md", ":!CLAUDE.local.md", ":!.claude"], root)
    return code != 1  # 1 = searched and not found; any other error (no git) means we can't tell


def maintain(root, store, force=False):
    """End rules whose condition came true, follow moved files, flag what went stale.
    Returns notes for Claude (and the person) about what changed."""
    notes = []
    moved = None
    for r in active(store):
        u = r.get("until")
        if u:
            t, v = u.get("type"), (u.get("value") or "").strip()
            done = False
            if t == "date" and v:
                done = today() > v[:10]  # "until Friday" includes Friday
            elif t == "branch_merged" and v:
                done = branch_merged(root, v)
            elif t == "file_exists" and v:
                done = exists(root, v)
            elif t == "file_missing" and v:
                done = not exists(root, v)
            if done:
                retire(r, "expired", f"its end condition came true: {u.get('text') or t + ' ' + v}")
                notes.append(f"Rule #{r['id']} no longer applies ({r['ended_why']}): \"{r['text']}\". Ignore it from now on.")
                continue
        for a in list(r.get("anchors") or []):
            if looks_like_path(a):
                if exists(root, a):
                    continue
                if moved is None:
                    moved = renames(root)
                to = resolve_move(a.rstrip("/"), moved)
                if to and exists(root, to):
                    update_mention(r, a.rstrip("/"), to)
                    notes.append(f"Rule #{r['id']} mentioned `{a}`, which moved to `{to}`. I updated the rule: \"{r['text']}\"")
                elif not r.get("stale"):
                    r["stale"] = f"`{a}` no longer exists"
                    notes.append(f"Rule #{r['id']} may be stale: it mentions `{a}`, which no longer exists. "
                                 f"Ask the person whether to update or drop it: \"{r['text']}\"")
            elif re.match(r"^[A-Za-z_][A-Za-z0-9_.]{2,}$", a) and not symbol_exists(root, a):
                if not r.get("stale"):
                    r["stale"] = f"`{a}` is no longer in the code"
                    notes.append(f"Rule #{r['id']} may be stale: `{a}` is no longer in the code. "
                                 f"Ask the person whether to update or drop it: \"{r['text']}\"")
    notes += check_claude_md(root, store, force)
    return notes


def update_mention(rule, old, new):
    for key in ("text", "why"):
        rule[key] = (rule.get(key) or "").replace(old, new)
    rule["paths"] = [p.replace(old, new) for p in rule["paths"]]
    rule["anchors"] = [new if a.rstrip("/") == old else a for a in rule["anchors"]]
    if rule.get("forbid") and rule["forbid"].get("path_glob"):
        g = rule["forbid"]["path_glob"]
        rule["forbid"]["path_glob"] = [x.replace(old, new) for x in g] if isinstance(g, list) else g.replace(old, new)
    rule.pop("stale", None)
    rule.setdefault("history", []).append({"at": iso(), "what": f"updated: {old} moved to {new}"})


PKG_BUILTINS = {"install", "i", "ci", "add", "remove", "rm", "uninstall", "init", "create", "exec", "dlx", "x", "publish",
                "version", "update", "upgrade", "outdated", "audit", "link", "login", "why", "info", "list", "ls", "run",
                "workspace", "workspaces", "pack", "prune", "rebuild", "config", "cache", "help"}
# built into the tool itself, so no package.json script is needed
TOOL_BUILTINS = {"bun": {"test", "build", "x", "upgrade", "repl", "pm"}, "yarn": {"dlx", "why"}, "pnpm": {"store", "env"}}


def package_scripts(root):
    """Script names from the project's package.json files, or None when it has none."""
    files = [f for f in (git(root, "ls-files", "*package.json") or "").splitlines() if "node_modules" not in f][:20]
    if not files:
        return None
    names = set()
    for f in files:
        try:
            names |= set((json.loads(read(os.path.join(root, f)) or "{}").get("scripts") or {}).keys())
        except ValueError:
            pass
    return names


def make_targets(root):
    files = [f for f in (git(root, "ls-files") or "").splitlines()
             if os.path.basename(f) in ("Makefile", "makefile", "GNUmakefile") or f.endswith(".mk")]
    if not files:
        return None
    targets = set()
    for f in files:
        for m in re.finditer(r"(?m)^([^\s:=#][^:=#]*?)\s*::?(?!=)", read(os.path.join(root, f)) or ""):
            targets |= set(m.group(1).split())  # "build test: deps" declares both
    if any(re.search(r"(?m)^\s*-?include\b", read(os.path.join(root, f)) or "") for f in files):
        targets.add("*")  # includes we may not resolve: don't claim a target is gone
    return targets


NOT_SYMBOLS = {"snake_case", "camelCase", "PascalCase", "kebab_case", "SCREAMING_SNAKE_CASE", "lowerCamelCase",
               "UpperCamelCase", "TypeScript", "JavaScript", "GitHub", "GitLab", "PostgreSQL", "MySQL", "SQLite",
               "FastAPI", "NextJS", "NodeJS", "OpenAPI", "GraphQL", "PyPI", "macOS", "iOS", "VSCode"}


def looks_like_symbol(tok):
    """A code name worth checking: snake_case, CamelCase or call(), not a plain word or an ENV_VAR."""
    if tok.rstrip("()") in NOT_SYMBOLS:
        return False
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(\(\))?", tok) or len(tok.rstrip("()")) < 4 or tok.isupper():
        return False
    return tok.endswith("()") or "_" in tok.strip("_") or bool(re.search(r"[a-z][A-Z]", tok))


def gone_reason(root, tok, cache):
    """Why a backticked mention no longer matches the code, or None if it still does."""
    m = re.match(r"^(npm|pnpm|yarn|bun)\s+(?:run\s+)?([\w:.-]+)", tok)
    if m and (m.group(2) in PKG_BUILTINS or m.group(2) in TOOL_BUILTINS.get(m.group(1), ())):
        return None
    if m:
        if "scripts" not in cache:
            cache["scripts"] = package_scripts(root)
        if cache["scripts"] is None:
            return "the repo has no package.json"
        if m.group(2) not in cache["scripts"]:
            return f"there is no `{m.group(2)}` script in package.json any more"
        return None
    m = re.match(r"^make\s+([\w.-]+)", tok)
    if m:
        if "targets" not in cache:
            cache["targets"] = make_targets(root)
        if cache["targets"] is None:
            return "the repo has no Makefile"
        if "*" not in cache["targets"] and m.group(1) not in cache["targets"]:
            return f"the Makefile has no `{m.group(1)}` target any more"
        return None
    if looks_like_symbol(tok) and not symbol_exists(root, tok.rstrip("()")):
        return f"`{tok}` is no longer in the code"
    return None


NEGATED = re.compile(r"(?i)\b(not|never|instead of|rather than|don'?t|do not|avoid|no longer|stop|without)\b[^.;:]{0,25}$")


def negated(text, tok):
    """`tok` is named as what NOT to run ("use X, not `npm run typecheck`"): it is meant to be missing."""
    i = text.find(f"`{tok}`")
    return i >= 0 and bool(NEGATED.search(text[:i]))


def missing_commands(root, text, cache=None):
    """(command, why) for `npm run x` / `make x` in a rule's text that the repo cannot run."""
    cache = {} if cache is None else cache
    out = []
    for tok in re.findall(r"`([^`\n]+)`", text):
        if negated(text, tok):
            continue
        if re.match(r"^(npm|pnpm|yarn|bun|make)\s", tok.strip()):
            why = gone_reason(root, tok.strip(), cache)
            if why:
                out.append((tok, why))
    return out


def check_claude_md(root, store=None, force=False):
    """Instructions written by people go stale too. Moved paths are fixed in place; paths, scripts, make
    targets and code names that are gone are flagged, once each (every time with force, for /review)."""
    path = claude_md_path(root)
    text = read(path)
    if not text:
        return []
    flagged = store.setdefault("flagged", {}) if store is not None else {}
    managed = ""
    if BLOCK_START in text and BLOCK_END in text:
        managed = text[text.index(BLOCK_START):text.index(BLOCK_END)]
    notes, moved, cache, seen = [], None, {}, set()
    lines = text.split("\n")

    def flag(key, note):
        seen.add(key)
        note += " The instruction may be stale; check with the person before relying on it."
        if force or key not in flagged:
            notes.append(note)
        flagged[key] = note  # kept so every new session can tell Claude, which remembers nothing

    own = {f"(#{r['id']})" for r in store.get("rules", [])} if store is not None else set()
    for n, line in enumerate(lines, 1):
        if managed and line in managed:
            continue
        if any(line.rstrip().endswith(tag) for tag in own):
            continue  # a rule the plugin wrote into a line; its anchors are checked with the rule
        ticked = re.findall(r"`([^`\n]+)`", line)
        bare = re.sub(r"`[^`\n]*`|https?://\S+", " ", line)
        paths = [(t, True) for t in ticked] + \
                [(t, False) for t in re.findall(r"(?<![\w/.-])((?:[\w.-]+/)+[\w.-]+\.[A-Za-z0-9]{1,6})(?![\w/])", bare)] + \
                [(t, False) for t in re.findall(r"(?<![\w/.-])((?:[\w.-]+/){2,})(?![\w])", bare)]  # src/app/services/
        for tok, is_ticked in paths:
            if not looks_like_path(tok) or tok.startswith(("~", "/")):
                continue
            if exists(root, tok):
                continue
            if moved is None:
                moved = renames(root)
            to = resolve_move(tok.rstrip("/"), moved)
            if to and exists(root, to):
                # this line only, and the whole mention only (not inside a longer path)
                pat = re.escape(f"`{tok}`") if is_ticked else r"(?<![\w/.`-])" + re.escape(tok) + r"(?![\w/`])"
                new_line = re.sub(pat, (f"`{to}`" if is_ticked else to).replace("\\", "\\\\"), lines[n - 1])
                if new_line != lines[n - 1]:
                    lines[n - 1] = new_line
                    notes.append(f"CLAUDE.md line {n} pointed at `{tok}`, which moved to `{to}`. I updated the line.")
            elif "/" in tok:
                flag(tok, f"CLAUDE.md line {n} mentions `{tok}`, which no longer exists.")
        for tok in ticked:
            if (looks_like_path(tok) and " " not in tok) or negated(line, tok):
                continue
            why = gone_reason(root, tok.strip(), cache)
            if why:
                flag(tok, f"CLAUDE.md line {n} says `{tok}`, but {why}.")
    for r in (active(store) if store is not None else []):
        for tok, why in missing_commands(root, r["text"], cache):
            flag(f"rule#{r['id']}:{tok}", f"Rule #{r['id']} says `{tok}`, but {why}.")
    for key in [k for k in flagged if k not in seen]:
        del flagged[key]  # fixed, or the line is gone: flag it again if it comes back
    if "\n".join(lines) != text:
        write_if_changed(path, "\n".join(lines))
    return notes


# ---------------------------------------------------------------- learning from what people say

TRIGGER = re.compile(
    r"(?i)\b(always|never|don'?t|do not|dont|stop|avoid|from now on|going forward|in (?:the )?future|until|unless|"
    r"because|since|prefer|instead|we use|we don'?t|must|should|shouldn'?t|make sure|remember|rule|convention|"
    r"leave .{1,40} alone|no more|wrong|again|told you|no longer|any ?more|is merged|got merged|was merged|"
    r"ok to|okay to|fine to|allowed|forbidden|not allowed|policy|only use|use .{1,30} not|"
    r"burned|bitten|frozen|freeze|owns|owned by|wants|decided|decision|agreed|standard|deprecated|legacy|"
    r"generated|by hand|keep it|that way|stick to|go with|on hold|off limits|hands off|careful|reserved)\b")


def last_assistant_text(transcript_path):
    """The assistant's last words before this prompt, so "yes, keep it that way" can be understood."""
    try:
        with open(transcript_path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 400_000))
            lines = f.read().decode("utf-8", "ignore").splitlines()
    except (OSError, TypeError):
        return ""
    for line in reversed(lines):
        try:
            m = (json.loads(line).get("message") or {})
        except ValueError:
            continue
        if m.get("role") == "assistant" and isinstance(m.get("content"), list):
            text = "\n".join(b.get("text", "") for b in m["content"] if b.get("type") == "text").strip()
            if text:
                return text
    return ""


def human_lines(root):
    """(line number in the real file, text) for CLAUDE.md lines people wrote: the managed block is skipped,
    not cut out, so numbers below it stay right."""
    text = read(claude_md_path(root)) or ""
    out, inside = [], False
    for n, line in enumerate(text.splitlines(), 1):
        if BLOCK_START in line:
            inside = True
        if not inside:
            out.append((n, line))
        if BLOCK_END in line:
            inside = False
    return out


def capture_prompt(root, store, prompt, explicit, previous=""):
    rules = "\n".join(f"#{r['id']}: {r['text']} [scope: {describe_scope(r)}]" for r in active(store)) or "(none)"
    human = "\n".join(f"L{n}: {l}" for n, l in human_lines(root)
                      if l.strip() and not l.startswith("<!--"))[:4000] or "(none)"
    tree = (git(root, "ls-files") or "").splitlines()
    dirs = sorted({"/".join(p.split("/")[:k]) + "/" for p in tree for k in (1, 2, 3) if p.count("/") >= k})[:150]
    # real file names the message may be about, so globs match what is actually there
    # ("docker compose files" here are compose.yml, not docker-compose.yml)
    if len(tree) <= 300:
        files = tree  # small repo: show every file
    else:
        stems = {w[:6] for w in re.findall(r"[a-z]{3,}", prompt.lower())} - {
            "never", "alway", "until", "becaus", "don", "the", "and", "for", "not", "use", "with", "there",
            "their", "about", "which", "should", "from", "this", "that", "all", "any", "you", "are", "must"}
        files = [f for f in tree if "/" not in f] + \
                [f for f in tree if "/" in f and any(st in f.lower() for st in stems)]
        files = files[:150]
    branches = (git(root, "branch", "-a", "--format=%(refname:short)") or "")[:600]
    mode = ("The person explicitly asked to remember it, so save it." if explicit else
            'One-off task requests ("fix this bug", "add a button"), questions and chit-chat are NOT rules: return no actions.')
    return f"""You keep the project memory for an AI coding assistant working in a git repo.
The person just sent the assistant the message below. Decide whether it states something to remember
for FUTURE sessions about how to work on THIS project: a decision, convention, preference, constraint,
a temporary instruction ("leave X alone until Y"), or a correction of how things really work.
{mode}

Today: {today()}
Folders in the repo: {", ".join(dirs) or "(unknown)"}
Files that may be relevant: {", ".join(files) or "(none)"}
Branches: {branches or "(none)"}

Rules already kept (id: text [scope]):
{rules}

Lines of CLAUDE.md written by people (line number: text):
{human}

The assistant's previous message, which the person may be answering ("yes, do that", "keep it that way"):
<<<
{previous[-1500:] or "(none)"}
>>>

The person's message:
<<<
{prompt[:4000]}
>>>

Return ONLY a JSON object:
{{"actions": [{{
  "op": "add" | "replace" | "retire" | "violated",
  "id": <id of the existing rule, for replace / retire / violated>,
  "claude_md_line": <line number of a people-written CLAUDE.md line this new rule makes WRONG, else null>,
  "text": "<the rule as one short imperative sentence, in English>",
  "why": "<the reason they gave, short; empty if none>",
  "paths": ["<repo-relative globs where the rule applies, e.g. frontend/** or backend/app/alembic/versions/*.py; [] if everywhere>"],
  "keywords": ["<1-3 task words if it only applies to a kind of task, e.g. deploy, release; [] otherwise>"],
  "until": {{"type": "none" | "date" | "branch_merged" | "file_exists" | "file_missing" | "condition", "value": "<YYYY-MM-DD, branch name, or path>", "text": "<the condition in words>"}},
  "anchors": ["<file paths or code identifiers the rule depends on, as written in the repo>"],
  "forbid": {{"tool": "edit" | "write" | "bash" | "content" | "none", "path_glob": ["<globs of files it covers>"], "command_regex": "<python regex for a shell command it forbids>", "content_regex": "<python regex for code that must not be added>"}},
  "by": "<name of the person or team the decision comes from, if the message says it is someone else's (e.g. Anna from platform); else empty>"
}}]}}

Guidance:
- "replace" when the message changes or contradicts a kept rule on the same subject: give the full new rule. Never add a second rule that contradicts one already kept.
- Set claude_md_line only when the new rule makes that CLAUDE.md line wrong (it says the opposite, or an old value
  the person just changed), because that line gets deleted and replaced. A line the rule builds on, mentions or
  agrees with is not wrong: leave it (null), or its information is lost.
- "retire" when the message says a kept rule's condition is met or it no longer applies (e.g. "the redesign is merged").
- "violated" when the person complains that the assistant broke a kept rule (e.g. "I told you not to touch the migrations").
- forbid only when the rule forbids a concrete, checkable action: "edit" = changing existing files matching path_glob, "write" = creating or changing them, "bash" = running a command matching command_regex, "content" = adding code matching content_regex to files matching path_glob (e.g. "never use print, use the logger" -> content_regex "\\bprint\\(", path_glob ["**/*.py"]; "views must not use db.session" -> "\\bdb\\.session\\b" in the views files). Otherwise tool "none". Regexes must be precise: they must not match code that follows the rule.
- If the person agrees to something the assistant proposed ("yes, let's always do that"), the rule is what was proposed. A plain "ok", "thanks" or "do it" for a one-off task is not a rule.
- Paths must match files that really exist (see the lists above); do not guess file names.
- Cover EVERY file or folder the person named or clearly meant ("views and the API" = both the views
  module and the api module). When in doubt between one file and its folder, list each file.
- When the person corrects the scope or wording of a kept rule ("rule 1 also applies to api.py"), use
  "replace" with the full corrected rule.
- Keep paths precise and only as wide as the person meant. Never put secret values (keys, tokens, passwords) in any field.
- No rule in the message: {{"actions": []}}"""


def apply_actions(root, store, actions, prompt):
    notes, saved = [], []
    for a in actions or []:
        if not isinstance(a, dict):
            continue
        op = a.get("op")
        old = get_rule(store, a.get("id")) if a.get("id") not in (None, "") else None
        if op == "retire" and old and old["status"] == ACTIVE:
            retire(old, "retired", "the person said it no longer applies")
            remove_inline(root, old)
            notes.append(f"Rule #{old['id']} retired: \"{old['text']}\". It no longer applies.")
            saved.append(f"retired #{old['id']}")
        elif op == "violated" and old and old["status"] == ACTIVE:
            old["breaks"] += 1
            old["history"].append({"at": iso(), "what": "the person said it was broken"})
            if not old.get("forbid") and clean_forbid(a.get("forbid")):
                old["forbid"] = clean_forbid(a.get("forbid"))  # now the plugin can catch it itself
            if old["breaks"] >= BLOCK_AFTER and old.get("forbid"):
                old["enforce"] = "block"
            notes.append(f"The person says rule #{old['id']} was broken ({old['breaks']}x): \"{old['text']}\". "
                         + ("From now on the plugin blocks that action." if old["enforce"] == "block" else
                            "Follow it strictly; one more break and the plugin will block that action."))
            saved.append(f"#{old['id']} broken {old['breaks']}x")
        elif op in ("add", "replace") and (a.get("text") or "").strip():
            forbid = a.get("forbid") or {}
            if forbid.get("tool") == "none":
                forbid = None
            if op == "replace" and old and old["status"] == ACTIVE and norm(old["text"]) == norm(a["text"]):
                # same wording, new scope / end / enforcement: update the rule itself, keep its id
                changed = update_in_place(root, old, a, forbid)
                if changed:
                    notes.append(f"Updated rule #{old['id']} ({', '.join(changed)}): \"{old['text']}\" "
                                 f"now applies to {describe_scope(old)}.")
                    saved.append(f"#{old['id']} updated: {', '.join(changed)}")
                continue
            by = (a.get("by") or "").strip()
            rule, is_new = new_rule(
                store, root, a["text"], a.get("why", ""), by=(f"{by} (via {who(root)})" if by else None),
                source="user", paths=a.get("paths"),
                keywords=a.get("keywords"), until=a.get("until"), anchors=a.get("anchors"),
                forbid=forbid, quote=prompt)
            if not is_new:
                continue
            if op == "replace" and old and old["status"] == ACTIVE:
                retire(old, "replaced", f"replaced by #{rule['id']}")
                rule["replaces"] = old["id"]
                remove_inline(root, old)
                notes.append(f"Rule #{old['id']} (\"{old['text']}\") is replaced by #{rule['id']}: \"{rule['text']}\"")
            line = a.get("claude_md_line")
            if isinstance(line, int) and replace_claude_md_line(root, line, rule):
                notes.append(f"CLAUDE.md line {line} said otherwise; I replaced it with rule #{rule['id']}.")
            tracked = (git(root, "ls-files") or "").splitlines()
            for g in rule["paths"]:
                if tracked and not any(path_matches(f, [g]) for f in tracked):
                    notes.append(f"Note: the scope `{g}` of rule #{rule['id']} matches no file in the repo yet. "
                                 "If that looks wrong, ask the person which files they meant.")
            if not saved:
                notes.append("(Rules are rebuilt from the plugin's store: never edit RULES.md, memory.json or "
                             ".claude/rules/never-say-it-twice/ by hand. If a saved rule's wording or scope is "
                             "wrong, tell the person they can just say the correction, e.g. \"rule 1 also applies "
                             "to X\", and it will be replaced.)")
            notes.append(f"Saved rule #{rule['id']} ({describe_scope(rule)}): \"{rule['text']}\""
                         + (f" Why: {rule['why']}" if rule["why"] else "")
                         + (f" Ends when: {rule['until'].get('text') or rule['until'].get('value')}." if rule.get("until") else ""))
            saved.append(f"#{rule['id']} {rule['text']}")
            for tok, why in missing_commands(root, rule["text"]):
                store.setdefault("flagged", {})[f"rule#{rule['id']}:{tok}"] = \
                    f"Rule #{rule['id']} says `{tok}`, but {why}. The instruction may be stale; check with the person before relying on it."
                notes.append(f"Careful: rule #{rule['id']} says `{tok}`, but {why}. Tell the person and ask whether "
                             "the command is right before relying on it.")
                saved[-1] += f" (but {why})"
    return notes, saved


def update_in_place(root, rule, a, forbid):
    changed = []
    fields = {
        "paths": [p for p in (a.get("paths") or []) if p],
        "keywords": [k.lower() for k in (a.get("keywords") or []) if k],
        "until": a.get("until") if a.get("until") and a["until"].get("type") not in (None, "", "none") else None,
        "forbid": clean_forbid(forbid),
        "why": redact((a.get("why") or "").strip().rstrip("."), root) or rule.get("why"),
    }
    for k, v in fields.items():
        if v != rule.get(k):
            rule.setdefault("history", []).append({"at": iso(), "what": f"{k}: {rule.get(k)} -> {v}"})
            rule[k] = v
            changed.append("scope" if k in ("paths", "keywords") else k)
    return list(dict.fromkeys(changed))


def replace_claude_md_line(root, n, rule):
    path = claude_md_path(root)
    text = read(path)
    if not text:
        return False
    lines = text.split("\n")
    if not (1 <= n <= len(lines)) or BLOCK_START in lines[n - 1] or not lines[n - 1].strip():
        return False
    old = lines[n - 1]
    indent = re.match(r"^(\s*(?:[-*]|\d+\.)?\s*)", old).group(1) or "- "
    lines[n - 1] = f"{indent}{rule['text']}" + (f" Why: {rule['why'].rstrip('.')}." if rule["why"] else "") + f" (#{rule['id']})"
    write_if_changed(path, "\n".join(lines))
    rule["inline"] = lines[n - 1]
    rule["history"].append({"at": iso(), "what": f"replaced CLAUDE.md line: {old.strip()}"})
    return True


def remove_inline(root, rule):
    if not rule.get("inline"):
        return
    path = claude_md_path(root)
    text = read(path) or ""
    if rule["inline"] in text:
        write_if_changed(path, text.replace(rule["inline"] + "\n", "").replace(rule["inline"], ""))


def heuristic_actions(prompt):
    """Used when no model is available: keep sentences that clearly state a rule."""
    acts = []
    for s in re.split(r"(?<=[.!?])\s+|\n+", prompt):
        if re.search(r"(?i)\b(always|never|don'?t|do not|from now on|until|must)\b", s) and len(s) > 12:
            why = ""
            m = re.search(r"(?i)\b(?:because|since|as)\b(.+)$", s)
            if m:
                why, s = m.group(1).strip(" ."), s[:m.start()].strip(" ,")
            paths = [t for t in re.findall(r"`([^`]+)`", s) if looks_like_path(t)]
            acts.append({"op": "add", "text": s.strip(), "why": why, "paths": paths, "anchors": paths})
    return acts


def command_reply(root, store, prompt):
    """/never-say-it-twice:<cmd> handled right here, so it needs no Bash permission."""
    m = re.match(r"^\s*/(?:never-say-it-twice:)?(memory|forget|review|remember)\b\s*(.*)$", prompt, re.S)
    if not m:
        return None
    cmd, arg = m.group(1), m.group(2).strip()
    if cmd == "memory":
        return listing(store, arg == "all")
    if cmd == "review":
        return review(root, store)
    if cmd == "forget":
        ids = re.findall(r"#?(\d+)", arg)
        if not ids:
            return "Say which rule to forget, e.g. /never-say-it-twice:forget 3"
        out = []
        for rid in ids:
            r = get_rule(store, rid)
            if r and r["status"] == ACTIVE:
                retire(r, "forgotten", "the person asked to forget it")
                remove_inline(root, r)
                out.append(f"Forgot #{rid}: {r['text']}")
            else:
                out.append(f"No active rule #{rid}.")
        return "\n".join(out)
    return None  # remember: handled by capture with explicit=True


def listing(store, include_ended=False):
    rules = active(store)
    if not rules and not include_ended:
        return "never-say-it-twice remembers nothing for this project yet."
    lines = [f"never-say-it-twice: {len(rules)} active rule(s)."]
    for r in rules:
        s = f"#{r['id']} {r['text']} | why: {r['why'] or '-'} | {r['by']}, {r['at'][:10]} | {describe_scope(r)}"
        if r.get("until"):
            s += f" | until {r['until'].get('text') or r['until'].get('value')}"
        if r.get("forbid"):
            s += (" | enforced: blocks" if r["enforce"] == "block" else
                  f" | enforced: reminds, then blocks after {BLOCK_AFTER} breaks") + f" (broken {r['breaks']}x so far)"
        if r.get("stale"):
            s += f" | STALE: {r['stale']}"
        lines.append(s)
    ended = [r for r in store["rules"] if r["status"] != ACTIVE]
    if include_ended:
        for r in ended:
            lines.append(f"({r['status']}) #{r['id']} {r['text']}: {r.get('ended_why', '')}")
    elif ended:
        lines.append("Ended: " + ", ".join(f"#{r['id']} ({r['status']})" for r in ended)
                     + ". Add `all` to see them and why: /never-say-it-twice:memory all")
    return "\n".join(lines)


def review(root, store):
    notes = maintain(root, store, force=True)
    out = notes[:] or ["Nothing expired, moved or went stale."]
    for r in active(store):
        if r.get("stale") and not any(f"Rule #{r['id']} " in n for n in notes):
            out.append(f"Rule #{r['id']} may be stale: {r['stale']}. \"{r['text']}\"")
    quiet = [r for r in active(store) if not r.get("hits") and (r["paths"] or r["keywords"] or r.get("forbid"))
             and (now() - dt.datetime.fromisoformat(r["at"].replace("Z", "+00:00"))).days >= 14]
    for r in quiet:
        out.append(f"Rule #{r['id']} has not come up in {((now() - dt.datetime.fromisoformat(r['at'].replace('Z', '+00:00'))).days)} days: "
                   f"\"{r['text']}\". Consider dropping it with /never-say-it-twice:forget {r['id']}.")
    out += overlaps(root, store)
    return "\n".join(out) + "\n\n" + listing(store)


def overlaps(root, store):
    """Ask the model for duplicates and contradictions across CLAUDE.md lines people wrote and kept rules."""
    rules = active(store)
    own = tuple(f"(#{r['id']})" for r in store["rules"])  # rules the plugin wrote into a line: not a duplicate
    lines = [(n, l) for n, l in human_lines(root)
             if l.strip() and not l.lstrip().startswith(("#", "<!--")) and not l.rstrip().endswith(own)]
    if len(lines) + len(rules) < 2:
        return []
    res = ask_model(f"""Below are the instructions an AI coding assistant follows in a project: lines of CLAUDE.md written
by people, and rules kept by a memory plugin. Find only real problems:
- "duplicate": two or more say the same thing (one should go, or they should merge into one line)
- "contradiction": they ask for opposite things
CLAUDE.md lines:
{chr(10).join(f"L{n}: {l}" for n, l in lines)[:6000] or "(none)"}
Kept rules:
{chr(10).join(f"#{r['id']}: {r['text']}" for r in rules) or "(none)"}
Return ONLY JSON: {{"findings": [{{"kind": "duplicate" | "contradiction", "lines": [<line numbers>], "rules": [<rule ids>],
"explain": "<short>", "suggestion": "<the one line that should replace them, or which to keep>"}}]}}
Return {{"findings": []}} if there are none.""", root)
    out = []
    for f in (res or {}).get("findings") or []:
        where = ", ".join([f"CLAUDE.md line {n}" for n in f.get("lines") or []] + [f"rule #{str(i).lstrip('#')}" for i in f.get("rules") or []])
        out.append(f"{(f.get('kind') or 'overlap').capitalize()}: {where}. {f.get('explain', '')} "
                   f"Suggestion: {f.get('suggestion', '')}")
    if out:
        out.append("To fix: propose the exact change and wait for the person. CLAUDE.md lines people wrote can be "
                   "edited directly; a kept rule is changed by the person saying so, or ended with /never-say-it-twice:forget <id>.")
    return out


# ---------------------------------------------------------------- hooks

def emit(event, context=None, message=None, extra=None):
    out = {}
    hso = {"hookEventName": event}
    if context:
        hso["additionalContext"] = context[:9500]
    if extra:
        hso.update(extra)
    if len(hso) > 1:
        out["hookSpecificOutput"] = hso
    if message:
        out["systemMessage"] = message[:1000]
    if out:
        print(json.dumps(out))


def hook_session_start(inp, root):
    prune_state(root)
    with store_txn(root) as store:
        notes = maintain(root, store)
        render(root, store)
        rules = active(store)
        scoped = [r for r in rules if r["paths"] or r["keywords"]]
    if not rules and not notes and not store.get("flagged"):
        return
    ctx = [f"[never-say-it-twice] This project has {len(rules)} remembered rule(s). Rules that apply everywhere "
           f"are in CLAUDE.md; {len(scoped)} scoped rule(s) are shown when you work in their files or tasks. "
           "When the person states a decision or convention, it is saved automatically. "
           "If the plugin blocks an action, do not work around it: tell the person why and ask."]
    ctx += notes
    # stale CLAUDE.md lines found in earlier sessions: Claude must hear it again, the person not
    ctx += [n for n in store.get("flagged", {}).values()
            if isinstance(n, str) and n.startswith(("CLAUDE.md", "Rule #")) and n not in notes]
    emit("SessionStart", "\n".join(ctx),
         f"never-say-it-twice: {len(rules)} rule(s)" + (f"; {len(notes)} change(s): " + " | ".join(notes)[:600] if notes else ""))


def sid_of(session_id):
    return re.sub(r"[^A-Za-z0-9_-]", "", session_id or "nosession")[:80]


@contextlib.contextmanager
def pending(root, session_id):
    """Notes from background captures, waiting to be shown to the person and told to Claude."""
    os.makedirs(store_path(root, ".state"), exist_ok=True)
    path = store_path(root, ".state", f"pending-{sid_of(session_id)}.json")
    with open(store_path(root, ".state", "pending.lock"), "w") as lock:
        lock_file(lock)
        try:
            with open(path) as f:
                notes = json.load(f)
        except (OSError, ValueError):
            notes = []
        before = json.dumps(notes, sort_keys=True)
        box = {"notes": notes}
        yield box
        if box["notes"]:
            if json.dumps(box["notes"], sort_keys=True) != before or not os.path.exists(path):
                with open(path, "w") as f:
                    json.dump(box["notes"], f)
        elif os.path.exists(path):
            os.remove(path)


def drain(root, session_id):
    """Take the waiting notes: context for Claude, plus lines the person has not seen yet."""
    if not os.path.exists(store_path(root, ".state", f"pending-{sid_of(session_id)}.json")):
        return [], []  # the usual case: no lock, no write
    with pending(root, session_id) as box:
        notes, box["notes"] = box["notes"], []
    return [c for n in notes for c in n["ctx"]], [m for n in notes if not n.get("shown") for m in n["msg"]]


def fresh_jobs(root, session_id):
    """Background captures of this session still running; a job file older than a minute is a dead job."""
    d = store_path(root, ".state")
    try:
        return [n for n in os.listdir(d) if n.startswith(f"job-{sid_of(session_id)}-")
                and time.time() - os.path.getmtime(os.path.join(d, n)) < 60]
    except OSError:
        return []


def capture(root, prompt, explicit, previous, session_id=None):
    """Ask the model whether the message holds a rule and apply what it says. Returns (ctx, msg)."""
    with store_txn(root, write=False) as store:
        snapshot = json.loads(json.dumps(store))
    text = re.sub(r"^\s*/(?:never-say-it-twice:)?remember\b", "", prompt).strip()
    res = ask_model(capture_prompt(root, snapshot, text, explicit, previous), root, timeout=45)
    actions = res.get("actions") if isinstance(res, dict) else None
    if actions is None:
        actions = heuristic_actions(text) if (explicit or os.environ.get("NSIT_NO_MODEL") or MODEL == "off") else []
    if not actions:
        return [], [], set()
    with store_txn(root) as store:
        notes, saved = apply_actions(root, store, actions, text)
        new_ids = {r["id"] for r in store["rules"]} - {r["id"] for r in snapshot["rules"]}
    return notes, (["never-say-it-twice: " + "; ".join(saved)] if saved else []), new_ids


def run_capture_job(path):
    """Background capture (`nsit.py capture-job <file>`): the person is not kept waiting for it."""
    try:
        with open(path) as f:
            job = json.load(f)
        root = job["root"]
        ctx, msg, _ = capture(root, job["prompt"], False, job.get("previous", ""))
        if ctx or msg:
            with pending(root, job["session_id"]) as box:
                box["notes"].append({"ctx": ctx, "msg": msg})
    except Exception as e:  # never let a background job leave noise behind
        try:
            log(job["root"], f"capture-job error: {e!r}")
        except Exception:
            pass
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def start_capture_job(root, inp, prompt, previous):
    os.makedirs(store_path(root, ".state"), exist_ok=True)
    path = store_path(root, ".state", f"job-{sid_of(inp.get('session_id'))}-{time.time():.6f}.json")
    with open(path, "w") as f:
        json.dump({"root": root, "session_id": inp.get("session_id"), "prompt": redact(prompt, root),
                   "previous": redact(previous, root)}, f)
    try:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "capture-job", path], cwd=root,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError as e:
        os.remove(path)  # a job file with no process behind it would make the Stop hook wait
        log(root, f"could not start capture job: {e!r}")


AGREE = re.compile(r"^\s*(ok(ay)?|k|yes|yep|yeah|yup|sure|agreed|deal|perfect|great|lgtm|sounds good|do it|go ahead|"
                   r"go for it|let'?s do (it|that)|👍|\+1)\s*[.!]*\s*$", re.I)


def hook_user_prompt(inp, root):
    prompt = inp.get("prompt") or ""
    ctx, msg = drain(root, inp.get("session_id"))  # what a background capture found since the last prompt
    with store_txn(root) as store:
        changes = maintain(root, store)  # e.g. the branch a rule waited for got merged
        ctx += changes
        msg += [f"never-say-it-twice: {c}" for c in changes]
        reply = command_reply(root, store, prompt)
        if reply is not None:
            emit("UserPromptSubmit", "\n".join(["[never-say-it-twice]"] + ctx + [
                "Result of the command, show it to the person as is:", reply]), " | ".join(msg) or None)
            return
    explicit = bool(re.match(r"^\s*/(?:never-say-it-twice:)?remember\b", prompt))
    is_command = prompt.lstrip().startswith("/") and not explicit
    just_saved = set()
    question = prompt.rstrip().endswith("?")
    # "ok" / "yes" / "sure" is how people agree to a convention Claude proposed; the model tells it from a one-off
    agrees = bool(AGREE.match(prompt))
    if not is_command and (explicit or TRIGGER.search(prompt) or agrees or (len(prompt.split()) >= 2 and not question)):
        previous = last_assistant_text(inp.get("transcript_path"))
        if explicit or TRIGGER.search(prompt):
            # sounds like a rule: decide now, so the person sees what was kept right away
            notes, saved, just_saved = capture(root, prompt, explicit, previous)
            ctx += notes
            msg += saved
        elif not (os.environ.get("NSIT_NO_MODEL") or MODEL == "off"):
            # anything else may still hold a decision ("yes, keep it that way"): check in the background
            start_capture_job(root, inp, prompt, previous)
    with store_txn(root) as store, session_state(root, inp.get("session_id")) as st:
        hits = [r for r in active(store) if r["keywords"] and r["id"] not in just_saved
                and r["id"] not in st["injected"] and keyword_matches(prompt, r["keywords"])]
        for r in hits:
            r["hits"] += 1
            st["injected"].append(r["id"])
            ctx.append(f"Agreed for this kind of task (#{r['id']}): {r['text']}" + (f" Why: {r['why']}" if r["why"] else ""))
            msg.append(f"never-say-it-twice: applied #{r['id']} ({describe_scope(r)})")
    if ctx or msg:
        emit("UserPromptSubmit", "[never-say-it-twice]\n" + "\n".join(ctx) if ctx else None, " | ".join(msg) or None)


def hook_stop(inp, root):
    """End of Claude's turn: wait briefly for a background capture, then show the person what it kept.
    Claude is told at its next step (prompt or tool call)."""
    if inp.get("stop_hook_active"):
        return
    # short wait for a capture that is almost done; anything slower is shown at the next prompt
    deadline = time.time() + 8
    while fresh_jobs(root, inp.get("session_id")) and time.time() < deadline:
        time.sleep(0.3)
    with pending(root, inp.get("session_id")) as box:
        msg = [m for n in box["notes"] if not n.get("shown") for m in n["msg"]]
        for n in box["notes"]:
            n["shown"] = True
    if msg:
        emit("Stop", None, " | ".join(msg))


SHELL_READ_GIT = {"status", "log", "diff", "show", "branch", "remote", "add", "commit", "checkout", "restore",
                  "stash", "fetch", "pull", "push", "switch", "merge", "rebase", "blame", "grep", "ls-files"}


def shell_writes(cmd, root):
    """Repo-relative paths a shell command may change: redirection targets, and paths named by a command
    that is not read-only (mv, cp, sed -i, tee, rm, a script...). Undoing with git checkout/restore is fine."""
    out = []

    def add(tok):
        tok = tok.strip("'\"")
        if tok and not tok.startswith("-") and not tok.startswith("&") and tok not in ("/dev/null",):
            out.append(rel(root, tok))

    for m in re.finditer(r"(?<![0-9&])>>?\s*([^\s;&|()<>]+)", cmd):
        add(m.group(1))
    for part in re.split(r"&&|\|\||;|\||\n", cmd):
        tok = re.findall(r"'[^']*'|\"[^\"]*\"|[^\s<>]+", re.sub(r">>?\s*\S+", " ", part))
        tok = [t for t in tok if t not in ("{", "}", "(", ")")]
        while tok and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok[0]):  # FOO=bar cmd
            tok = tok[1:]
        if not tok or tok[0] in READ_ONLY or tok[0] in ("cd", "printf", "test", "[", "true", "false", "sleep"):
            continue
        if tok[0] == "git" and len(tok) > 1 and tok[1] in SHELL_READ_GIT:
            continue
        if tok[0] == "git" and len(tok) > 1 and tok[1] in ("rm", "mv"):
            tok = tok[1:]
        name = os.path.basename(tok[0])
        in_place = any(t.startswith("-i") or t == "--in-place" for t in tok)
        fixes = any(t in ("--fix", "--write", "-w", "--in-place", "-i") for t in tok[1:])
        args = [t for t in tok[1:] if not t.startswith("-")]
        if name in ("rm", "mv", "touch", "tee", "truncate", "unlink", "shred", "rmdir", "mkdir", "chmod", "patch") \
                or (name in ("sed", "gsed", "perl") and in_place):
            for t in args:
                add(t)
        elif name in ("cp", "ln", "install", "rsync") and args:
            add(args[-1])  # the destination; the sources are only read
        elif name == "dd":
            for t in tok:
                if t.startswith("of="):
                    add(t[3:])
        elif fixes and name in ("prettier", "eslint", "black", "ruff", "gofmt", "rustfmt", "npx", "pnpm", "yarn", "bunx"):
            for t in args:
                if looks_like_path(t):
                    add(t)
        # any other command (node, npx prisma generate --schema x, jest, python script.py) only reads the
        # paths it is given; counting them as writes blocked harmless builds in a rehearsal
    return out


def edit_pairs(tool, ti, root, relpath):
    """(before, after) text of what a file tool is about to change."""
    if tool == "Edit":
        return [(ti.get("old_string") or "", ti.get("new_string") or "")]
    if tool == "MultiEdit":
        return [(e.get("old_string") or "", e.get("new_string") or "") for e in ti.get("edits") or []]
    if tool == "Write":
        return [(read(os.path.join(root, relpath)) or "", ti.get("content") or "")]
    if tool == "NotebookEdit":
        return [("", ti.get("new_source") or "")]
    return []


def adds_forbidden_code(rule, tool, ti, relpath, cmd, root):
    """True when the change adds code the rule forbids (more matches after than before), in its files."""
    f = rule["forbid"]
    try:
        rx = re.compile(f["content_regex"])
    except (re.error, KeyError):
        return False
    globs = forbid_globs(rule)
    if relpath and tool != "Read":
        if globs and not path_matches(relpath, globs):
            return False
        return any(len(rx.findall(new)) > len(rx.findall(old)) for old, new in edit_pairs(tool, ti, root, relpath))
    if cmd:  # code written through the shell: cat > views.py <<EOF ... EOF
        targets = shell_writes(cmd, root)
        in_scope = [t for t in targets if path_matches(t, globs)] if globs else \
            [t for t in targets if not t.lower().endswith((".md", ".txt", ".rst", ".log"))]
        if not in_scope:
            return False
        # printf "\\nprint(...)": decode shell escapes, or "\\n" hides the word boundary before print
        code = cmd.replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"').replace("\\'", "'")
        subs = re.findall(r"(?:^|[\s;'\"])s([/|#,:])((?:\\.|(?!\1).)*)\1((?:\\.|(?!\1).)*)\1", code)
        if subs and re.match(r"^\s*(sed|perl|gsed)\b", code.split("|")[0].split("&&")[-1].strip() or code):
            # s/old/new/: only what goes in counts; s/print(/logger.info(/ removes the forbidden code
            return any(len(rx.findall(new)) > len(rx.findall(old)) for _, old, new in subs)
        return bool(rx.search(code))
    return False


def hook_pre_tool(inp, root):
    tool = inp.get("tool_name", "")
    ti = inp.get("tool_input") or {}
    target = ti.get("file_path") or ti.get("notebook_path") or ti.get("path") or ""
    relpath = rel(root, target) if target else ""
    cmd = ti.get("command", "") if tool == "Bash" else ""
    if tool in ("Edit", "Write", "MultiEdit") and (relpath + "/").startswith((STORE_DIR + "/", RULES_DIR + "/")):
        # hand edits skip the rebuild and leave CLAUDE.md and the scoped rule files out of sync
        emit("PreToolUse", None, None, {"permissionDecision": "deny", "permissionDecisionReason": (
            f"{relpath} is generated by the never-say-it-twice plugin; do not edit it by hand. To change a rule, "
            "ask the person to say the correction in their own words (e.g. \"rule 1 also applies to bank_app/api.py\"), "
            "or to use /never-say-it-twice:remember <the corrected rule> or /never-say-it-twice:forget <id>.")})
        return
    ctx, waiting = drain(root, inp.get("session_id"))
    deny, applied = None, []
    with store_txn(root) as store, session_state(root, inp.get("session_id")) as st:
        for r in active(store):
            f = r.get("forbid")
            broken = False
            if f:
                if f["tool"] == "bash" and cmd:
                    broken = command_matches(cmd, f.get("command_regex"))
                elif f["tool"] in ("edit", "write") and relpath and tool != "Read":
                    is_new = tool == "Write" and not os.path.exists(os.path.join(root, relpath))
                    broken = path_matches(relpath, forbid_globs(r)) and not (f["tool"] == "edit" and is_new)
                elif f["tool"] in ("edit", "write") and cmd:
                    # the same change made through the shell (> file, mv, sed -i, tee ...) counts too
                    hit = [t for t in shell_writes(cmd, root) if path_matches(t, forbid_globs(r))]
                    if f["tool"] == "edit":
                        hit = [t for t in hit if os.path.exists(os.path.join(root, t))]
                    broken = bool(hit)
                elif f["tool"] == "content":
                    broken = adds_forbidden_code(r, tool, ti, relpath, cmd, root)
            if broken:
                r["hits"] += 1
                if r["enforce"] == "block" or r["breaks"] >= BLOCK_AFTER:
                    r["enforce"] = "block"
                    r["history"].append({"at": iso(), "what": f"blocked {tool} {relpath or cmd[:80]}"})
                    deny = (f"Blocked by never-say-it-twice, rule #{r['id']}: {r['text']}"
                            + (f" Why: {r['why']}." if r["why"] else "")
                            + f" It was agreed by {r['by']} on {r['at'][:10]} and has already been broken {r['breaks']} time(s), "
                              "so it is now enforced. Do not try another way around it. If the person really wants this, "
                              f"they can say the rule no longer applies, or run /never-say-it-twice:forget {r['id']}.")
                    break
                r["breaks"] += 1
                r["history"].append({"at": iso(), "what": f"broken by {tool} {relpath or cmd[:80]}"})
                left = BLOCK_AFTER - r["breaks"]
                later = (f"After {left} more time(s) the plugin blocks it." if left > 0 else "Next time the plugin blocks it.")
                if r["source"] == "failure":
                    ctx.append(f"STOP: this command failed before in this project (#{r['id']}). {r['text']}"
                               + (f" Why: {r['why']}." if r["why"] else "") + f" Use the way that works. {later}")
                else:
                    ctx.append(f"STOP: this action breaks rule #{r['id']}: {r['text']}"
                               + (f" Why: {r['why']}." if r["why"] else "")
                               + f" Undo it unless the person explicitly asked for it now. {later}")
                continue
            in_scope = (relpath and r["paths"] and path_matches(relpath, r["paths"])) or \
                       (cmd and r.get("forbid") is None and r["keywords"] and keyword_matches(cmd, r["keywords"]))
            if in_scope and r["id"] not in st["injected"]:
                st["injected"].append(r["id"])
                r["hits"] += 1
                ctx.append(f"Agreed for {describe_scope(r)} (#{r['id']}): {r['text']}"
                           + (f" Why: {r['why']}" if r["why"] else ""))
                applied.append(f"#{r['id']}")
    if deny:
        emit("PreToolUse", "[never-say-it-twice]\n" + "\n".join(ctx) if ctx else None,
             " | ".join(waiting + [f"never-say-it-twice blocked {tool}: {deny[:200]}"]),
             {"permissionDecision": "deny", "permissionDecisionReason": deny})
    elif ctx or waiting:
        stop = [c for c in ctx if c.startswith("STOP")]
        line = ("never-say-it-twice: " + stop[0][:200] if stop else
                f"never-say-it-twice: applied {', '.join(applied)} for {relpath or 'this command'}" if applied else None)
        emit("PreToolUse", "[never-say-it-twice]\n" + "\n".join(ctx) if ctx else None,
             " | ".join(waiting + ([line] if line else [])) or None)


def first_line_error(err):
    """The part of the output that shows the error: around the first recognised error line, else the end.
    (From filming: `npm run typecheck | tail; ls; grep package.json` ended with the package.json listing.)"""
    lines = [l for l in (err or "").splitlines() if l.strip() and not l.startswith("Exit code")]
    for i, l in enumerate(lines):
        if FAILED_OUTPUT.search(l):
            return "\n".join(lines[max(0, i - 3):i + 9])[:1500]
    return "\n".join(lines[-12:])[:1500]


def hook_post_tool_failure(inp, root):
    if inp.get("tool_name") != "Bash" or inp.get("is_interrupt"):
        return
    record_failure(inp, root, inp.get("error") or "", "PostToolUseFailure")


# A command can "succeed" and still have failed: `pytest 2>&1 | tail -30` exits with tail's 0.
FAILED_OUTPUT = re.compile(
    r"(?im)(command not found|: No such file or directory|^Traceback \(most recent call last\)|"
    r"^\w*(?:ModuleNotFound|Import|Syntax|Name)Error\b|^npm ERR!|^npm error\b|^fatal: |^error(?:\[\w+\])?: |"
    r"^E\s+\w+Error|=+ .*\b\d+ (?:failed|errors?)\b.* =+$|is not recognized as an internal or external command|"
    # JS: jest/vitest summaries, mocha, nx, tsc, pnpm, node
    r"^\s*Test (?:Suites|Files):.*\b\d+ failed|^\s*Tests:.*\b\d+ failed|^\s*\d+ failing\b|"
    r"Running targets? .* failed|\berror TS\d+:|^\s*ERR_PNPM_|^Error: Cannot find module|^\s*FAIL\s+\S+\.(?:[jt]sx?|mjs)\b)")


def tool_output(resp):
    if isinstance(resp, dict):
        return "\n".join(str(resp.get(k) or "") for k in ("stdout", "stderr", "output"))
    return str(resp or "")


def record_failure(inp, root, error, event):
    cmd = (inp.get("tool_input") or {}).get("command", "")
    if read_only(cmd):
        return  # a failed look-around (ls of a missing file) teaches nothing
    err = redact(first_line_error(error), root)
    with session_state(root, inp.get("session_id")) as st:
        st["failures"] = (st.get("failures") or [])[-9:] + [{"cmd": redact(cmd, root)[:500], "err": err, "t": time.time()}]
    with store_txn(root) as store:
        known = [r for r in active(store) if r["source"] == "failure" and r.get("forbid")
                 and command_matches(cmd, r["forbid"].get("command_regex"))]
    if known:
        r = known[0]
        emit(event, f"[never-say-it-twice] This failed the way the project already learned (#{r['id']}): {r['text']}")


READ_ONLY = {"cat", "ls", "head", "tail", "grep", "rg", "find", "echo", "which", "pwd", "wc", "less", "file",
             "type", "env", "printenv", "stat", "tree", "jq", "diff"}


def read_only(cmd):
    """A command that only looks around cannot be the fix for a failure."""
    for part in re.split(r"&&|\|\||;|\|", cmd):
        tok = part.strip().split()
        if not tok or tok[0] == "cd":
            continue
        if tok[0] == "git" and len(tok) > 1 and tok[1] in ("status", "log", "diff", "show", "branch", "remote"):
            continue
        if tok[0] not in READ_ONLY:
            return False
    return True


def hook_post_tool(inp, root):
    if inp.get("tool_name") != "Bash":
        return
    cmd = (inp.get("tool_input") or {}).get("command", "")
    if read_only(cmd):
        return
    out = tool_output(inp.get("tool_response"))
    if FAILED_OUTPUT.search(out):
        record_failure(inp, root, out, "PostToolUse")
        return
    with session_state(root, inp.get("session_id")) as st:
        # each failure gets compared with up to 3 later commands that did something; the model judges
        # whether one of them is the fix (the fix often shares no words with what failed)
        st["failures"] = [f for f in st.get("failures") or [] if time.time() - f["t"] < 900 and f.get("tries", 0) < 3]
        related = [f for f in st["failures"] if f["cmd"] != cmd]
        if not related:
            return
        for f in related:
            f["tries"] = f.get("tries", 0) + 1
    with store_txn(root, write=False) as store:
        kept = "\n".join(f"#{r['id']}: {r['text']}" for r in active(store)) or "(none)"
    tries = "\n".join(f"- `{f['cmd']}` failed with:\n{f['err']}" for f in related[-3:])
    res = ask_model(f"""An AI coding assistant is working in a git repo. These shell commands failed:
{tries}
Then this command succeeded:
- `{redact(cmd, root)[:500]}`

Does this show a lasting fact about how THIS project works (the right command, script, folder, tool,
flag or environment to use) that would stop a future session from failing the same way? Ignore typos,
flaky network errors, and failures that the later command did not fix or is unrelated to.
Rules already kept:
{kept}

Return ONLY JSON: {{"lesson": "<one imperative sentence, e.g. 'Run backend tests with `bash scripts/test.sh` from backend/, not plain `pytest`'>",
"why": "<what goes wrong otherwise, short>", "command_regex": "<python regex matching the wrong form of the command, or empty>",
"keywords": ["<1-2 task words, e.g. test>"], "paths": ["<folder globs it applies to, or []>"]}}
or {{"lesson": ""}} if there is nothing worth keeping or it is already kept. Never include secret values.""", root)
    log(root, f"lesson for {cmd[:80]!r}: {json.dumps(res)[:400]}")
    if not isinstance(res, dict) or not (res.get("lesson") or "").strip():
        return
    with session_state(root, inp.get("session_id")) as st:
        st["failures"] = [f for f in st.get("failures") or [] if f["cmd"] not in {r["cmd"] for r in related}]
    regex = (res.get("command_regex") or "").strip()
    if regex and command_matches(cmd, regex):
        regex = ""  # it must not match the command that works
    with store_txn(root) as store:
        rule, is_new = new_rule(store, root, res["lesson"], res.get("why", ""), by="learned from a failed command",
                                source="failure", paths=res.get("paths") or [], keywords=res.get("keywords") or [],
                                forbid={"tool": "bash", "command_regex": regex} if regex else None,
                                quote=related[-1]["cmd"])
    if is_new:
        emit("PostToolUse", f"[never-say-it-twice] Learned from the failure and saved it as rule #{rule['id']}: {rule['text']}",
             f"never-say-it-twice learned #{rule['id']}: {rule['text']}")


HOOKS = {
    "session-start": hook_session_start,
    "user-prompt": hook_user_prompt,
    "pre-tool": hook_pre_tool,
    "post-tool": hook_post_tool,
    "post-tool-failure": hook_post_tool_failure,
    "stop": hook_stop,
}


def main(argv):
    if len(argv) >= 2 and argv[0] == "hook":
        if os.environ.get("NSIT_CHILD"):
            return 0  # our own model call: never react to it
        try:
            inp = json.loads(sys.stdin.read(), strict=False)
        except ValueError:
            inp = {}
        root = project_root(inp.get("cwd"))
        try:
            HOOKS[argv[1]](inp, root)
        except Exception as e:  # a memory plugin must never break the session
            log(root, f"{argv[1]} error: {e!r}")
        return 0
    if len(argv) == 2 and argv[0] == "capture-job":
        run_capture_job(argv[1])
        return 0
    root = project_root()
    cmd = argv[0] if argv else "list"
    with store_txn(root, write=cmd in ("forget", "review", "render")) as store:
        if cmd == "list":
            print(listing(store, "--all" in argv))
        elif cmd == "show" and len(argv) > 1:
            r = get_rule(store, argv[1])
            print(json.dumps(r, indent=2) if r else "no such rule")
        elif cmd == "forget" and len(argv) > 1:
            print(command_reply(root, store, "/forget " + " ".join(argv[1:])))
        elif cmd == "review":
            print(review(root, store))
        elif cmd == "render":
            render(root, store)
            print("rendered")
        else:
            print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
