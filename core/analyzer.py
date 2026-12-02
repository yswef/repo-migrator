# Developer: Yusuf Al-Hamzi (email not supplied)
"""Read-only analysis of a repository (works on a bare mirror clone)."""
from collections import Counter
from datetime import datetime, timezone

from . import patterns as P
from .gitutil import GitError, run_git, log

FIELDS = "%H%x1f%P%x1f%an%x1f%ae%x1f%cn%x1f%ce%x1f%at%x1f%B%x1e"


def load_commits(repo):
    out = run_git(["log", "--branches", "--remotes", "--tags", "--format=" + FIELDS], repo, raw=True, quiet=True)
    commits = []
    for rec in out.split("\x1e"):
        rec = rec.lstrip("\n")
        if not rec.strip():
            continue
        f = rec.split("\x1f", 7)
        if len(f) < 8:
            continue
        commits.append({
            "sha": f[0].strip(), "parents": f[1].split(), "an": f[2], "ae": f[3], "cn": f[4], "ce": f[5],
            "at": int(f[6] or 0), "msg": f[7],
        })
    return commits


def list_branches(repo):
    fmt = "%(refname)%09%(objectname)%09%(committerdate:unix)%09%(authorname)%09%(subject)"
    rows = run_git(["for-each-ref", "--format=" + fmt, "refs/heads", "refs/remotes"], repo, quiet=True)
    seen, branches = {}, []
    for line in rows.splitlines():
        parts = line.split("\t", 4)
        if len(parts) < 5:
            continue
        ref, sha, ts, author, subject = parts
        if ref.startswith("refs/heads/"):
            name, kind = ref[len("refs/heads/"):], "local"
        else:
            pieces = ref.split("/", 3)
            if len(pieces) < 4 or pieces[3] == "HEAD":
                continue
            name, kind = pieces[3], "remote"
        if name in seen and (kind == "remote" or seen[name]["kind"] == "local"):
            continue
        item = {"name": name, "kind": kind, "ref": ref, "sha": sha, "ts": int(ts or 0), "author": author,
                "subject": subject, "ai_name": P.is_ai_branch(name)}
        if name in seen:
            branches[branches.index(seen[name])] = item
        else:
            branches.append(item)
        seen[name] = item
    return branches


def _count(repo, args):
    try:
        return int(run_git(["rev-list", "--count"] + args, repo, quiet=True) or 0)
    except GitError:
        return 0


def _iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M") if ts else ""


def scan(repo, user=None, patterns=None, progress=None):
    user = user or {}
    uemail = (user.get("email") or "").lower()
    uname = (user.get("name") or "").lower()

    def is_you(name, email):
        if uemail:
            return (email or "").lower() == uemail
        return bool(uname) and (name or "").lower() == uname

    def say(msg):
        if progress:
            progress(msg)

    say("branches")
    branches = list_branches(repo)
    if not branches:
        raise GitError("Repository has no branches or commits", "empty")
    head = ""
    try:
        head = run_git(["symbolic-ref", "--short", "HEAD"], repo, quiet=True)
    except GitError:
        pass
    default_branch = head if any(b["name"] == head for b in branches) else ""

    say("commits")
    commits = load_commits(repo)

    # ---- identities
    idents = {}
    for c in commits:
        for role, name, email in (("a", c["an"], c["ae"]), ("c", c["cn"], c["ce"])):
            key = (name, email)
            item = idents.setdefault(key, {"name": name, "email": email, "authored": 0, "committed": 0})
            item["authored" if role == "a" else "committed"] += 1
    identities = []
    for (name, email), item in idents.items():
        cat = P.classify_identity(name, email)
        item["category"] = "you" if is_you(name, email) else (cat or "human")
        item["noreply"] = P.is_noreply(email)
        identities.append(item)
    identities.sort(key=lambda i: -(i["authored"] + i["committed"]))

    ai_ident_commits = [c for c in commits if P.classify_identity(c["an"], c["ae"]) == "ai"
                        or P.classify_identity(c["cn"], c["ce"]) == "ai"]
    bot_ident_commits = [c for c in commits if c not in ai_ident_commits and (
        P.classify_identity(c["an"], c["ae"]) == "bot" or P.classify_identity(c["cn"], c["ce"]) == "bot")]
    co_commits, co_people = [], Counter()
    ai_text_commits = []
    for c in commits:
        found = P.CO_AUTHOR_LINE_RE.findall(c["msg"])
        if found:
            co_commits.append(c)
            co_people.update(x.strip() for x in found)
        if any(P.AI_LINE_RE.search(l) and not P.CO_AUTHOR_RE.match(l) for l in c["msg"].splitlines()):
            ai_text_commits.append(c)

    # ---- merges
    merges = []
    for c in commits:
        if len(c["parents"]) > 1:
            subject = c["msg"].split("\n", 1)[0]
            ref = P.merge_ref(subject)
            merges.append({"sha": c["sha"][:10], "subject": subject, "ref": ref, "ai_ref": P.is_ai_branch(ref)})
    ai_merges = [m for m in merges if m["ai_ref"]]

    # ---- branches: dates, counts, relation to the newest
    say("relations")
    candidates = [b for b in branches if not b["ai_name"]] or branches

    def newest_key(b):
        return (b["ts"], 1 if b["name"] == default_branch else 0)

    newest = max(candidates, key=newest_key)
    by_sha = {c["sha"]: c for c in commits}
    for b in branches:
        b["date"] = _iso(b["ts"])
        b["commits"] = _count(repo, [b["ref"]])
        b["unique"] = _count(repo, ["%s..%s" % (newest["ref"], b["ref"])])
        b["missing"] = _count(repo, ["%s..%s" % (b["ref"], newest["ref"])])
        b["newest"] = b is newest
        b["default"] = b["name"] == default_branch
        b["in_newest"] = b["unique"] == 0
        members = set(run_git(["rev-list", b["ref"]], repo, raw=True, quiet=True).split())
        b["ai_commits"] = sum(1 for s in members if s in by_sha and (
            P.classify_identity(by_sha[s]["an"], by_sha[s]["ae"]) == "ai"
            or P.classify_identity(by_sha[s]["cn"], by_sha[s]["ce"]) == "ai"))
    tags = [t for t in run_git(["tag", "--list"], repo, quiet=True).splitlines() if t.strip()]

    # ---- files
    tip_files, hist_files, bot_files = [], [], []
    matcher = P.PathMatcher(patterns if patterns is not None else P.DEFAULT_AI_FILES)
    if matcher:
        say("files")
        for b in branches:
            tree = run_git(["ls-tree", "-r", "-z", "--name-only", b["ref"]], repo, raw=True, quiet=True)
            for p in tree.split("\0"):
                if p and matcher.match(p) and p not in tip_files:
                    tip_files.append(p)
        try:
            out = run_git(["log", "--branches", "--remotes", "--tags", "--name-only", "--format=", "--"]
                          + matcher.pathspecs(), repo, raw=True, quiet=True)
            seen = set()
            for p in out.splitlines():
                if p and p not in seen and matcher.match(p):
                    seen.add(p)
                    hist_files.append(p)
        except GitError as exc:
            log.warning("File history scan skipped: %s", exc)
    bot_matcher = P.PathMatcher(P.BOT_CONFIG_FILES)
    for b in branches[:1] + [newest]:
        tree = run_git(["ls-tree", "-r", "-z", "--name-only", b["ref"]], repo, raw=True, quiet=True)
        for p in tree.split("\0"):
            if p and bot_matcher.match(p) and p not in bot_files:
                bot_files.append(p)

    # ---- findings
    others = [i for i in identities if i["category"] == "human"]
    private = [i for i in identities if i["category"] in ("you", "human") and i["email"] and not i["noreply"]]
    ai_branches = [b["name"] for b in branches if b["ai_name"]]
    findings = []

    def add(code, severity, count, samples=None, weight=0):
        findings.append({"code": code, "severity": severity, "count": count, "samples": (samples or [])[:8],
                         "weight": weight})

    if ai_ident_commits:
        names = Counter("%s <%s>" % (c["an"], c["ae"]) for c in ai_ident_commits)
        add("ai_identity", "high", len(ai_ident_commits), [k for k, _ in names.most_common(8)], 25)
    if bot_ident_commits:
        names = Counter("%s <%s>" % (c["an"], c["ae"]) for c in bot_ident_commits)
        add("bot_identity", "medium", len(bot_ident_commits), [k for k, _ in names.most_common(8)], 5)
    if co_commits:
        add("coauthors", "high", len(co_commits), [k for k, _ in co_people.most_common(8)], 15)
    if ai_merges:
        add("ai_merges", "high", len(ai_merges), [m["subject"] for m in ai_merges], 15)
    if ai_text_commits:
        add("ai_text", "medium", len(ai_text_commits), [c["msg"].split("\n", 1)[0] for c in ai_text_commits], 10)
    if ai_branches:
        add("ai_branches", "medium", len(ai_branches), ai_branches, 10)
    if tip_files or hist_files:
        add("ai_files", "medium", len(set(tip_files) | set(hist_files)), sorted(set(tip_files) | set(hist_files)), 15)
    if others:
        add("other_authors", "medium", len(others), ["%s <%s>" % (i["name"], i["email"]) for i in others], 10)
    if bot_files:
        add("bot_files", "info", len(bot_files), bot_files)
    if private:
        add("private_emails", "low", len(private), sorted({i["email"] for i in private}))
    if merges:
        add("merges", "info", len(merges), [m["subject"] for m in merges])
    if len([b for b in branches if b["kind"] == "local" or True]) > 8:
        add("many_branches", "low", len(branches))
    score = max(0, 100 - sum(f["weight"] for f in findings))

    return {
        "branches": sorted(branches, key=lambda b: -b["ts"]),
        "newest": newest["name"],
        "default_branch": default_branch,
        "identities": identities[:60],
        "findings": findings,
        "score": score,
        "stats": {
            "commits": len(commits), "branches": len(branches), "tags": len(tags), "merges": len(merges),
            "authors": len(identities), "first": _iso(min((c["at"] for c in commits), default=0)),
            "last": _iso(max((c["at"] for c in commits), default=0)),
        },
        "ai_files": sorted(set(tip_files) | set(hist_files)),
        "merges": merges[:60],
    }
# End developer signature: Yusuf Al-Hamzi (email not supplied)
