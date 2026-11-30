"""Read-only repository inventory, history, tag and diff services."""
from pathlib import Path
import subprocess
from . import github_api as gh
from .gitutil import GitError, NO_WINDOW


def _git(args, cwd):
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if p.returncode:
        raise GitError(p.stderr.strip() or "Git command failed", "git")
    return p.stdout


def _local_repo(path):
    p = Path(path).expanduser().resolve()
    if not p.is_dir():
        raise GitError("Repository folder does not exist", "input")
    root = Path(_git(["rev-parse", "--show-toplevel"], p).strip())
    return root


def local_summary(path):
    root = _local_repo(path)
    branches = _git(["branch", "--format=%(refname:short)"], root).splitlines()
    tags = _git(["tag", "--list"], root).splitlines()
    count = int(_git(["rev-list", "--all", "--count"], root).strip() or 0)
    head = _git(["log", "-1", "--format=%H%x1f%s%x1f%cI"], root).strip().split("\x1f")
    return {"source":"local", "name":root.name, "path":str(root), "branches":len(branches),
            "branch_names":branches, "tags":tags, "tag_count":len(tags), "commit_count":count,
            "last_commit": {"sha":head[0],"message":head[1],"date":head[2]} if len(head)==3 else None,
            "recommendations": _recommend_local(root, branches, tags, count)}


def _recommend_local(root, branches, tags, count):
    out=[]
    if not (root/"README.md").exists(): out.append("Add a README.md explaining purpose, setup and usage.")
    if not any((root/x).exists() for x in ("LICENSE", "LICENSE.md", "LICENSE.txt")): out.append("Add a LICENSE file to clarify reuse permissions.")
    if not any((root/x).exists() for x in (".gitignore",)): out.append("Add a .gitignore for generated files, secrets and local environments.")
    if not tags: out.append("Create a semantic version tag (for example v1.0.0) after a stable release.")
    if count and count < 3: out.append("Add focused commits with descriptive messages as the project evolves.")
    if len(branches) > 8: out.append("Review stale branches and archive or delete only those no longer needed.")
    return out



def discover_local_repositories(root):
    """Discover Git repositories under a selected projects folder without traversing their contents."""
    base = Path(root).expanduser().resolve()
    if not base.is_dir():
        raise GitError("Projects folder does not exist", "input")
    found = []
    skip = {".venv", "venv", "node_modules", "__pycache__", ".cache", "vendor", "dist", "build"}
    for current, dirs, files in __import__("os").walk(base):
        dirs[:] = [d for d in dirs if d not in skip]
        if ".git" in dirs or ".git" in files:
            found.append(local_summary(current))
            dirs[:] = []
    return found


def list_github_repositories(token):
    if not token: raise GitError("GitHub token is required", "auth")
    user=gh.whoami(token)
    repos,status=gh.paged("/user/repos?sort=updated&direction=desc",token,limit=1000)
    if status != 200: raise GitError("Could not list GitHub repositories (HTTP %s)" % status,"api")
    out=[]
    for r in repos:
        tag_items, tag_status = gh.paged("/repos/%s/tags" % r.get("full_name"), token, limit=10)
        tag_names = [x.get("name") for x in tag_items] if tag_status == 200 else []
        out.append({"source":"github", "name":r.get("name"), "full_name":r.get("full_name"), "tags":tag_names, "tag_count":len(tag_names),
          "url":r.get("html_url"), "private":r.get("private"), "description":r.get("description") or "",
          "stars":r.get("stargazers_count",0), "forks":r.get("forks_count",0),
          "branches":r.get("default_branch") or "—", "updated_at":r.get("updated_at"),
          "language":r.get("language"), "recommendations": _recommend_github(r)})
    return {"login":user["login"],"repositories":out}


def _recommend_github(r):
    out=[]
    if not r.get("description"): out.append("Write a concise repository description.")
    if not r.get("homepage"): out.append("Add a project/demo homepage when one exists.")
    if not r.get("topics"): out.append("Add relevant GitHub topics to improve discoverability.")
    if not r.get("license"): out.append("Choose and add an appropriate open-source license if the project is public.")
    if not r.get("has_wiki"): out.append("Consider a documentation area or a detailed README for setup and usage.")
    return out


def github_details(owner, repo, token):
    base=f"/repos/{owner}/{repo}"
    info,status=gh.request("GET",base,token)
    if status != 200: raise GitError("Repository lookup failed (HTTP %s)"%status,"api")
    branches,bs=gh.paged(base+"/branches",token,limit=500)
    tags,ts=gh.paged(base+"/tags",token,limit=500)
    commits,cs=gh.paged(base+"/commits",token,limit=100)
    releases,rs=gh.paged(base+"/releases",token,limit=100)
    if bs != 200: branches=[]
    if ts != 200: tags=[]
    if cs != 200: commits=[]
    if rs != 200: releases=[]
    return {"repo":info,"branches":[{"name":b["name"],"protected":b.get("protected",False)} for b in branches],
      "tags":[{"name":t["name"],"sha":(t.get("commit") or {}).get("sha")} for t in tags],
      "commits":[{"sha":c.get("sha"),"message":(c.get("commit") or {}).get("message",""),
       "author":((c.get("commit") or {}).get("author") or {}).get("name"),
       "date":((c.get("commit") or {}).get("author") or {}).get("date")} for c in commits],
      "releases":[{"name":x.get("name") or x.get("tag_name"),"tag":x.get("tag_name"),"url":x.get("html_url")} for x in releases]}


def commit_history(path, limit=200):
    root=_local_repo(path)
    raw=_git(["log","--all",f"-n{min(max(int(limit),1),500)}","--date=iso-strict",
      "--format=%H%x1f%P%x1f%an%x1f%ae%x1f%aI%x1f%cI%x1f%s"],root)
    rows=[]
    for line in raw.splitlines():
        p=line.split("\x1f",6)
        if len(p)==7: rows.append(dict(sha=p[0],parents=p[1].split() if p[1] else [],author=p[2],email=p[3],author_date=p[4],commit_date=p[5],message=p[6]))
    return {"path":str(root),"commits":rows}


def commit_diff(path, sha, parent=None):
    root=_local_repo(path)
    if not sha or any(c not in "0123456789abcdefABCDEF" for c in sha): raise GitError("Invalid commit SHA","input")
    base=parent or (sha+"^" if _git(["rev-list","--parents","-n","1",sha],root).strip().count(" ") else "")
    args=["show","--format=","--find-renames","--no-ext-diff","--unified=4"]
    if base: args += [base,sha]
    else: args += ["--root",sha]
    return {"sha":sha,"diff":_git(args,root)}
