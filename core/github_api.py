# Developer: Yusuf Al-Hamzi (email not supplied)
"""Minimal GitHub REST client (urllib only). The token is only ever sent to api.github.com."""
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import urllib.error
import urllib.request

from . import patterns as P
from .gitutil import NO_WINDOW, GitError, log, mask, run_git

API = "https://api.github.com"


def parse_github_url(url):
    """Return (owner, repo) for https/ssh GitHub URLs, else None."""
    m = re.match(r"^(?:https?://(?:[^/@]+@)?(?:www\.)?github\.com/|git@github\.com:|ssh://git@github\.com/)"
                 r"([^/\s]+)/([^/\s#?]+?)(?:\.git)?/?$", (url or "").strip(), re.I)
    return (m.group(1), m.group(2)) if m else None


def _curl(method, url, headers, body, timeout):
    """Fallback transport: curl.exe ships with Windows 10+ and is often allowed by firewalls when Python is not."""
    exe = shutil.which("curl")
    if not exe:
        raise OSError("curl is not available")
    hdr = tempfile.NamedTemporaryFile("w", delete=False, suffix=".hdr", encoding="utf-8")
    dump = tempfile.NamedTemporaryFile("w", delete=False, suffix=".out")
    try:
        hdr.write("".join("%s: %s\n" % kv for kv in headers.items()))
        hdr.close()
        dump.close()
        cmd = [exe, "-sS", "-m", str(timeout), "-X", method, "-H", "@" + hdr.name, "-D", dump.name,
               "-w", "\n%{http_code}"]
        if body is not None:
            cmd += ["--data-binary", "@-"]
        cmd.append(url)
        proc = subprocess.run(cmd, input=body, capture_output=True, creationflags=NO_WINDOW, timeout=timeout + 5)
        if proc.returncode != 0:
            raise OSError(proc.stderr.decode("utf-8", "replace").strip() or "curl failed")
        text, _, status = proc.stdout.decode("utf-8", "replace").rpartition("\n")
        out = {}
        with open(dump.name, encoding="utf-8", errors="replace") as fh:
            block = {}
            for line in fh:
                line = line.strip()
                if line.upper().startswith("HTTP/"):
                    block = {}
                elif ":" in line:
                    k, v = line.split(":", 1)
                    block[k.strip().lower()] = v.strip()
            out = block
        return int(status or 0), out, text
    finally:
        for f in (hdr.name, dump.name):
            try:
                os.unlink(f)
            except OSError:
                pass


def _http(method, url, headers, body, timeout):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    first = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return (resp.status, {k.lower(): v for k, v in resp.headers.items()},
                    resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        return (exc.code, {k.lower(): v for k, v in (exc.headers or {}).items()},
                exc.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, OSError) as exc:
        first = exc
    try:
        log.info("Python could not reach GitHub (%s); using curl instead", first)
        return _curl(method, url, headers, body, timeout)
    except Exception:  # noqa
        msg = str(first)
        code = "firewall" if any(x in msg for x in ("10013", "forbidden by its access", "10061")) else "network"
        raise GitError("Cannot reach api.github.com: %s" % msg, code)


def request_full(method, path, token="", data=None, timeout=25):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "repo-migrator",
               "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    status, hdrs, text = _http(method, API + path, headers, body, timeout)
    try:
        payload = json.loads(text) if text.strip() else {}
    except ValueError:
        payload = {"message": text[:200]}
    return status, payload, hdrs


def request(method, path, token="", data=None, timeout=25):
    status, payload, _ = request_full(method, path, token, data, timeout)
    return status, payload


def paged(path, token="", limit=300):
    items, page = [], 1
    sep = "&" if "?" in path else "?"
    while len(items) < limit:
        status, data = request("GET", "%s%sper_page=100&page=%d" % (path, sep, page), token)
        if status != 200 or not isinstance(data, list):
            return items, status
        items += data
        if len(data) < 100:
            break
        page += 1
    return items, 200


def whoami(token):
    status, data, headers = request_full("GET", "/user", token)
    if status != 200:
        raise GitError("GitHub rejected the token (%s): %s" % (status, data.get("message", "")), "auth")
    uid, login = data.get("id"), data.get("login")
    scopes = [x.strip() for x in headers.get("x-oauth-scopes", "").split(",") if x.strip()]
    return {"login": login, "id": uid, "name": data.get("name") or login,
            "noreply": "%s+%s@users.noreply.github.com" % (uid, login),
            "kind": "classic" if "x-oauth-scopes" in headers else "fine-grained", "scopes": scopes}


def create_repo(token, owner, name, private=True, description="", homepage="", flags=None):
    me = whoami(token)
    path = "/user/repos" if owner.lower() == me["login"].lower() else "/orgs/%s/repos" % owner
    body = {"name": name, "private": bool(private), "auto_init": False, "has_issues": False,
            "has_wiki": False, "has_projects": False}
    if description:
        body["description"] = description
    if homepage:
        body["homepage"] = homepage
    body.update(flags or {})
    status, data = request("POST", path, token, body)
    if status not in (200, 201):
        raise GitError("Could not create the repository (%s): %s" % (status, data.get("message", "")), "auth")
    log.info("Created GitHub repository %s/%s (%s)", owner, name, "private" if private else "public")
    return data


def get_repo(token, owner, name):
    status, data = request("GET", "/repos/%s/%s" % (owner, name), token)
    if status == 404:
        raise GitError("Repository %s/%s not found (or the token cannot see it)" % (owner, name), "not_found")
    if status != 200:
        raise GitError("GitHub error %s: %s" % (status, data.get("message", "")), "auth")
    return data


def patch_repo(token, owner, name, fields):
    status, data = request("PATCH", "/repos/%s/%s" % (owner, name), token, fields)
    if status != 200:
        raise GitError("Could not update %s/%s (%s): %s" % (owner, name, status, data.get("message", "")), "auth")
    return data


def delete_repo(token, owner, name):
    status, data = request("DELETE", "/repos/%s/%s" % (owner, name), token)
    if status != 204:
        raise GitError("Could not delete %s/%s (%s): %s. The token needs the delete_repo scope."
                       % (owner, name, status, data.get("message", "")), "delete_scope")
    log.info("Deleted GitHub repository %s/%s", owner, name)


def set_topics(token, owner, name, topics):
    if topics:
        request("PUT", "/repos/%s/%s/topics" % (owner, name), token, {"names": list(topics)})


def set_default_branch(token, owner, name, branch):
    status, data = request("PATCH", "/repos/%s/%s" % (owner, name), token, {"default_branch": branch})
    return status == 200


def evaluate(url, token=""):
    """Evaluate a remote GitHub repository: metadata, contributors, branches, PRs, collaborators."""
    parsed = parse_github_url(url)
    if not parsed:
        raise GitError("Not a GitHub repository URL", "input")
    owner, name = parsed
    base = "/repos/%s/%s" % (owner, name)
    status, repo = request("GET", base, token)
    if status == 404:
        raise GitError("Repository not found (or private: add a token)", "not_found")
    if status != 200:
        raise GitError("GitHub error %s: %s" % (status, repo.get("message", "")), "network")

    contributors, _ = paged(base + "/contributors?anon=1", token, 100)
    branches, _ = paged(base + "/branches", token, 300)
    pulls, _ = paged(base + "/pulls?state=all", token, 200)
    collaborators, cstatus = ([], 0)
    if token:
        collaborators, cstatus = paged(base + "/collaborators", token, 100)

    def kind(login, utype=""):
        if utype == "Bot" or "[bot]" in (login or "").lower():
            return P.classify_identity(login, "") or "bot"
        return P.classify_identity(login, "") or "human"

    contrib_rows = [{"login": c.get("login") or c.get("name") or c.get("email"),
                     "contributions": c.get("contributions", 0), "type": kind(c.get("login") or c.get("name"),
                                                                              c.get("type", ""))}
                    for c in contributors]
    pr_authors = {}
    for pr in pulls:
        user = pr.get("user") or {}
        login = user.get("login", "?")
        row = pr_authors.setdefault(login, {"login": login, "count": 0, "type": kind(login, user.get("type", ""))})
        row["count"] += 1
    ai_branch_names = [b["name"] for b in branches if P.is_ai_branch(b["name"])]
    collab_rows = [{"login": c.get("login"), "admin": (c.get("permissions") or {}).get("admin", False)}
                   for c in collaborators]

    findings = []

    def add(code, severity, count=0, samples=None, weight=0):
        findings.append({"code": code, "severity": severity, "count": count, "samples": (samples or [])[:8],
                         "weight": weight})

    foreign = [c for c in contrib_rows if c["login"] and c["login"].lower() != owner.lower()]
    ai_contrib = [c["login"] for c in foreign if c["type"] == "ai"]
    other_contrib = [c["login"] for c in foreign if c["type"] == "human"]
    bots = [c["login"] for c in foreign if c["type"] == "bot"]
    if ai_contrib:
        add("gh_ai_contributors", "high", len(ai_contrib), ai_contrib, 30)
    if other_contrib:
        add("gh_contributors", "medium", len(other_contrib), other_contrib, 15)
    if bots:
        add("gh_bots", "medium", len(bots), bots, 5)
    ai_prs = [a["login"] for a in pr_authors.values() if a["type"] == "ai"]
    if ai_prs:
        add("gh_ai_prs", "high", sum(a["count"] for a in pr_authors.values() if a["type"] == "ai"), ai_prs, 15)
    other_prs = [a["login"] for a in pr_authors.values() if a["login"].lower() != owner.lower()
                 and a["type"] == "human"]
    if other_prs:
        add("gh_foreign_prs", "medium", len(other_prs), other_prs, 5)
    if ai_branch_names:
        add("gh_ai_branches", "medium", len(ai_branch_names), ai_branch_names, 10)
    if repo.get("forks_count"):
        add("gh_forks", "low", repo["forks_count"], [], 5)
    others = [c["login"] for c in collab_rows if c["login"] and c["login"].lower() != owner.lower()]
    if others:
        add("gh_collaborators", "medium", len(others), others, 10)
    if repo.get("has_issues"):
        add("gh_issues_open", "low", repo.get("open_issues_count", 0), [], 0)
    if not repo.get("private"):
        add("gh_public", "info", 0, [], 0)
    if cstatus in (403, 404) and token:
        add("gh_no_collab_access", "info", 0, [], 0)
    score = max(0, 100 - sum(f["weight"] for f in findings))
    return {
        "owner": owner, "name": name, "score": score, "findings": findings,
        "repo": {
            "full_name": repo.get("full_name"), "private": repo.get("private"), "archived": repo.get("archived"),
            "default_branch": repo.get("default_branch"), "stars": repo.get("stargazers_count"),
            "forks": repo.get("forks_count"), "open_issues": repo.get("open_issues_count"),
            "size_kb": repo.get("size"), "created": repo.get("created_at"), "pushed": repo.get("pushed_at"),
            "license": (repo.get("license") or {}).get("spdx_id"), "description": repo.get("description"),
            "has_issues": repo.get("has_issues"), "has_wiki": repo.get("has_wiki"),
            "has_projects": repo.get("has_projects"), "fork": repo.get("fork"),
        },
        "contributors": contrib_rows[:50], "branches": [b["name"] for b in branches][:100],
        "pulls": {"total": len(pulls), "authors": sorted(pr_authors.values(), key=lambda a: -a["count"])[:20]},
        "collaborators": collab_rows,
    }


def lockdown(url, token, options):
    """Apply protective settings. `options` keys: private, disable_issues, disable_wiki, disable_projects,
    interaction_limit, disable_dependabot, remove_collaborators. Returns a list of {op, ok, message}."""
    parsed = parse_github_url(url)
    if not parsed:
        raise GitError("Not a GitHub repository URL", "input")
    if not token:
        raise GitError("A GitHub token is required for this action", "auth")
    owner, name = parsed
    base = "/repos/%s/%s" % (owner, name)
    results = []

    def res(op, ok, message=""):
        results.append({"op": op, "ok": bool(ok), "message": mask(message)})

    patch = {}
    if options.get("private"):
        patch["private"] = True
    if options.get("disable_issues"):
        patch["has_issues"] = False
    if options.get("disable_wiki"):
        patch["has_wiki"] = False
    if options.get("disable_projects"):
        patch["has_projects"] = False
    if patch:
        status, data = request("PATCH", base, token, patch)
        for key in patch:
            res(key, status == 200, data.get("message", "") if status != 200 else "")
    if options.get("interaction_limit"):
        status, data = request("PUT", base + "/interaction-limits", token,
                               {"limit": "collaborators_only", "expiry": "six_months"})
        res("interaction_limit", status == 200, data.get("message", "") if status != 200 else "")
    if options.get("disable_dependabot"):
        s1, d1 = request("DELETE", base + "/automated-security-fixes", token)
        s2, d2 = request("DELETE", base + "/vulnerability-alerts", token)
        res("disable_dependabot", s1 in (200, 204, 404) and s2 in (200, 204, 404),
            "%s %s" % (d1.get("message", "") if isinstance(d1, dict) else "", d2.get("message", "") if isinstance(d2, dict) else ""))
    if options.get("remove_collaborators"):
        rows, status = paged(base + "/collaborators", token, 100)
        if status != 200:
            res("remove_collaborators", False, "HTTP %s" % status)
        else:
            me = whoami(token)["login"].lower()
            for c in rows:
                login = (c.get("login") or "")
                if login.lower() in (owner.lower(), me):
                    continue
                s, d = request("DELETE", "%s/collaborators/%s" % (base, login), token)
                res("remove:" + login, s in (200, 204), d.get("message", "") if isinstance(d, dict) else "")
    return results


def diagnose(token=""):
    """Connectivity checks to find out why GitHub cannot be reached. Returns [{key, ok, detail}]."""
    checks = []

    def add(key, ok, detail=""):
        checks.append({"key": key, "ok": bool(ok), "detail": mask(str(detail))[:300]})

    try:
        info = socket.getaddrinfo("github.com", 443)
        add("dns", True, info[0][4][0])
    except OSError as exc:
        add("dns", False, exc)
    headers = {"User-Agent": "repo-migrator"}
    try:
        with urllib.request.urlopen(urllib.request.Request("https://api.github.com/zen", headers=headers),
                                    timeout=10) as resp:
            add("py", resp.status == 200, "HTTP %s" % resp.status)
    except Exception as exc:  # noqa
        add("py", False, exc)
    try:
        status, _, _ = _curl("GET", "https://api.github.com/zen", headers, None, 10)
        add("curl", status == 200, "HTTP %s" % status)
    except Exception as exc:  # noqa
        add("curl", False, exc)
    try:
        run_git(["ls-remote", "https://github.com/octocat/Hello-World.git", "HEAD"], quiet=True)
        add("git", True)
    except GitError as exc:
        add("git", False, exc)
    if token:
        try:
            me = whoami(token)
            add("token", True, "%s (%s)" % (me["login"], me["kind"]))
            if me["kind"] == "classic":
                missing = [x for x in ("repo", "workflow") if x not in me["scopes"]]
                add("scopes", not missing, ("missing: " + ", ".join(missing)) if missing
                    else ", ".join(me["scopes"]))
        except GitError as exc:
            add("token", False, exc)
    return checks
# End developer signature: Yusuf Al-Hamzi (email not supplied)
