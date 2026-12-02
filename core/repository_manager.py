# Developer: Yusuf Al-Hamzi (email not supplied)
"""Repository inventory, history, quality checks, tags and diff services."""
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import quote, urlencode

from . import github_api as gh
from . import repository_quality as quality
from .gitutil import GitError, NO_WINDOW, mask, run_git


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
        # Keep the dashboard responsive and within GitHub's API rate limit. Tags are
        # fetched on demand when a repository's details are opened.
        out.append({"source":"github", "name":r.get("name"), "full_name":r.get("full_name"), "owner":(r.get("owner") or {}).get("login"),
          "permissions_admin":(r.get("permissions") or {}).get("admin"), "tags":[], "tag_count":None,
          "topics":r.get("topics") or [], "url":r.get("html_url"), "private":r.get("private"), "archived":r.get("archived", False),
          "description":r.get("description") or "", "stars":r.get("stargazers_count",0), "forks":r.get("forks_count",0),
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

# --------------------------------------------------------------------------- quality scan
_SKIP_QUALITY_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "env", "node_modules", "vendor",
    "dist", "build", "out", "target", "coverage", ".next", ".cache", "__pycache__",
}
_CI_FILES = {
    ".travis.yml", ".gitlab-ci.yml", "azure-pipelines.yml", "jenkinsfile",
    "bitbucket-pipelines.yml", ".circleci/config.yml", ".circleci/config.yaml",
    ".buildkite/pipeline.yml", ".buildkite/pipeline.yaml",
}


def _local_file_inventory(root, limit=60000):
    """List project files without descending into generated/dependency directories."""
    files, complete = [], True
    root = Path(root)
    for current, dirs, names in os.walk(str(root)):
        dirs[:] = [d for d in dirs if d.lower() not in _SKIP_QUALITY_DIRS]
        rel_dir = Path(current).relative_to(root)
        for name in names:
            rel = (rel_dir / name).as_posix() if str(rel_dir) != "." else name
            files.append(rel)
            if len(files) >= limit:
                complete = False
                break
        if not complete:
            break
    return files, complete


def _find_readme(root):
    for item in root.iterdir():
        name = item.name.lower()
        if item.is_file() and (name == "readme" or name.startswith("readme.")):
            return item.name
    return ""


def _find_license(root):
    for item in root.iterdir():
        name = item.name.lower()
        if item.is_file() and (name in ("license", "copying") or name.startswith(("license.", "copying."))):
            return item.name
    return ""


def _test_path(paths):
    for path in paths:
        value = path.replace("\\", "/")
        low = value.lower()
        parts = low.split("/")
        name = parts[-1]
        if any(part in ("test", "tests", "spec", "specs") for part in parts[:-1]):
            return value
        if (name.startswith("test_") or name in ("test.py", "test.js", "test.ts") or
                re.search(r"(?:^|[._-])(test|spec)(?:[._-]|$)", name) or
                name.endswith(("_test.go", "_test.rs", "_spec.rb"))):
            return value
    return ""


def _ci_path(paths):
    for path in paths:
        low = path.replace("\\", "/").lower()
        if low.startswith(".github/workflows/") and low.endswith((".yml", ".yaml")):
            return path
        if low in _CI_FILES:
            return path
    return ""


def _security_path(paths):
    for path in paths:
        if path.replace("\\", "/").lower() in ("security.md", ".github/security.md"):
            return path
    return ""


def local_quality_scan(path):
    """Inspect repository documentation, tests, CI, security policy, tags and activity."""
    root = _local_repo(path)
    files, complete = _local_file_inventory(root)
    readme = _find_readme(root)
    license_file = _find_license(root)
    ignore_file = next((item.name for item in root.iterdir()
                        if item.is_file() and item.name.lower() == ".gitignore"), "")
    tests = _test_path(files)
    ci = _ci_path(files)
    security = _security_path(files)
    tags = _git(["tag", "--list"], root).splitlines()
    branches = _git(["for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes"], root).splitlines()
    try:
        pushed_at = _git(["log", "-1", "--format=%cI"], root).strip()
    except GitError:
        pushed_at = None
    facts = {
        "readme": bool(readme), "readme_path": readme,
        "license": bool(license_file), "license_path": license_file,
        "gitignore": bool(ignore_file),
        "tests": bool(tests) if tests or complete else None, "tests_path": tests,
        "ci": bool(ci) if ci or complete else None, "ci_path": ci,
        "security": bool(security) if security or complete else None, "security_path": security,
        "tags": tags, "pushed_at": pushed_at, "branch_count": len(branches),
    }
    report = quality.local_report(root.name, facts)
    report["path"] = str(root)
    return report


def _github_segment(value, label):
    value = str(value or "").strip()
    if not value or "/" in value or "\\" in value or value in (".", ".."):
        raise GitError("Invalid GitHub %s" % label, "input")
    return quote(value, safe="")


def _github_file(base, path, token):
    endpoint = base + "/" + path if path in ("readme", "license") else base + "/contents/" + path
    status, data = gh.request("GET", endpoint, token)
    if status == 200:
        return True, data
    if status in (404, 410):
        return False, data
    return None, data


def _github_tree_paths(base, default_branch, token):
    """Return (paths, complete); None paths means GitHub could not expose the tree."""
    if not default_branch:
        return None, False
    query = urlencode({"sha": default_branch, "per_page": 1})
    status, commits = gh.request("GET", base + "/commits?" + query, token)
    if status != 200 or not isinstance(commits, list) or not commits:
        return None, False
    sha = (commits[0] or {}).get("sha")
    if not sha:
        return None, False
    status, tree = gh.request("GET", base + "/git/trees/" + quote(sha, safe="") + "?recursive=1", token)
    if status != 200 or not isinstance(tree, dict) or not isinstance(tree.get("tree"), list):
        return None, False
    paths = [item.get("path", "") for item in tree["tree"] if item.get("path")]
    return paths, not bool(tree.get("truncated"))


def github_quality_scan(owner, repo, token=""):
    """Inspect GitHub metadata and repository tree without cloning the repository."""
    owner_path = _github_segment(owner, "owner")
    repo_path = _github_segment(repo, "repository name")
    base = "/repos/%s/%s" % (owner_path, repo_path)
    info = gh.get_repo(token, owner_path, repo_path)

    readme_present, readme_data = _github_file(base, "readme", token)
    license_present, license_data = _github_file(base, "license", token)
    ignore_present, _ = _github_file(base, ".gitignore", token)
    paths, tree_complete = _github_tree_paths(base, info.get("default_branch"), token)
    tests_path = _test_path(paths or []) if paths is not None else ""
    ci_path = _ci_path(paths or []) if paths is not None else ""
    security_path = _security_path(paths or []) if paths is not None else ""

    tags, tag_status = gh.paged(base + "/tags", token, limit=1000)
    releases, release_status = gh.paged(base + "/releases", token, limit=500)
    branches, branch_status = gh.paged(base + "/branches", token, limit=1000)

    readme_name = (readme_data or {}).get("name", "README") if readme_present else ""
    license_name = (license_data or {}).get("name", "LICENSE") if license_present else ""
    tree_values = {}
    for key, found in (("tests", tests_path), ("ci", ci_path), ("security", security_path)):
        tree_values[key] = bool(found) if found or (paths is not None and tree_complete) else None

    facts = {
        "readme": readme_present, "readme_path": readme_name,
        "license": license_present, "license_path": license_name,
        "gitignore": ignore_present,
        "tests": tree_values["tests"], "tests_path": tests_path,
        "ci": tree_values["ci"], "ci_path": ci_path,
        "security": tree_values["security"], "security_path": security_path,
        "tags": tags if tag_status == 200 else None,
        "releases": releases if release_status == 200 else None,
        "branch_count": len(branches) if branch_status == 200 else None,
    }
    if license_present is None and info.get("license"):
        facts["license"] = True
        facts["license_path"] = "LICENSE"
    report = quality.github_report(info, facts)
    report["default_branch"] = info.get("default_branch", "")
    report["truncated_tree"] = paths is not None and not tree_complete
    return report


def quality_scan(source, token="", owner="", repo="", path=""):
    """Scan either a selected local repository or a GitHub repository."""
    if source == "local":
        if not path:
            raise GitError("Choose a local repository first", "input")
        return local_quality_scan(path)
    if source == "github":
        if not owner or not repo:
            raise GitError("Choose a GitHub repository first", "input")
        return github_quality_scan(owner, repo, token)
    raise GitError("Unknown repository source", "input")


# --------------------------------------------------------------------------- tag import and creation

def parse_tag_names(text, limit=100):
    """Parse one Git tag per line (also accepts comma/semicolon-separated entries and comments)."""
    names = []
    for line in str(text or "").lstrip("\ufeff").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "//")):
            continue
        for value in re.split(r"[,;]", line):
            value = value.strip()
            if not value:
                continue
            if value.startswith("refs/tags/"):
                value = value[len("refs/tags/"):]
            if any(ch.isspace() for ch in value):
                raise GitError("Tag names cannot contain spaces: %s" % value, "input")
            if value not in names:
                names.append(value)
    if not names:
        raise GitError("Enter one or more tag names", "input")
    if len(names) > limit:
        raise GitError("A single import can contain at most %d tags" % limit, "input")
    for name in names:
        try:
            proc = subprocess.run(["git", "check-ref-format", "refs/tags/" + name],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  creationflags=NO_WINDOW)
        except FileNotFoundError:
            raise GitError("Git executable was not found in PATH", "git_missing")
        if proc.returncode:
            raise GitError("Invalid Git tag name: %s" % name, "input")
    return names


def _add_local_tags(path, names):
    root = _local_repo(path)
    existing = set(_git(["tag", "--list"], root).splitlines())
    already = [name for name in names if name in existing]
    pending = [name for name in names if name not in existing]
    if not pending:
        return {"created": [], "existing": already, "failed": [], "target": "HEAD"}
    try:
        _git(["rev-parse", "--verify", "HEAD"], root)
    except GitError:
        raise GitError("Cannot add tags: the local repository has no commit yet", "empty_repo")
    created = []
    try:
        for name in pending:
            _git(["tag", "--", name, "HEAD"], root)
            created.append(name)
    except GitError as exc:
        for name in reversed(created):
            try:
                _git(["tag", "--delete", name], root)
            except GitError:
                pass
        raise GitError("Could not create Git tags; any tags from this import were rolled back: %s" % exc,
                      exc.code)
    return {"created": created, "existing": already, "failed": [], "target": "HEAD"}


def _add_github_tags(owner, repo, token, names):
    if not token:
        raise GitError("A GitHub token is required to add remote tags", "auth")
    owner_path = _github_segment(owner, "owner")
    repo_path = _github_segment(repo, "repository name")
    base = "/repos/%s/%s" % (owner_path, repo_path)
    info = gh.get_repo(token, owner_path, repo_path)
    tags, status = gh.paged(base + "/tags", token, limit=1000)
    if status != 200:
        raise GitError("Could not list existing tags (HTTP %s)" % status, "api")
    existing_names = {str(item.get("name")) for item in tags if item.get("name")}
    already = [name for name in names if name in existing_names]
    pending = [name for name in names if name not in existing_names]
    if not pending:
        return {"created": [], "existing": already, "failed": [], "target": info.get("default_branch") or ""}

    branch = info.get("default_branch")
    if not branch:
        raise GitError("The GitHub repository has no default branch to tag", "empty_repo")
    query = urlencode({"sha": branch, "per_page": 1})
    status, commits = gh.request("GET", base + "/commits?" + query, token)
    sha = commits[0].get("sha") if status == 200 and isinstance(commits, list) and commits else ""
    if not sha:
        raise GitError("Could not find a commit on the repository's default branch", "empty_repo")

    created, failed = [], []
    for index, name in enumerate(pending):
        try:
            status, data = gh.request("POST", base + "/git/refs", token,
                                      {"ref": "refs/tags/" + name, "sha": sha})
        except GitError as exc:
            failed.append({"name": name, "error": mask(str(exc))})
            failed.extend({"name": rest, "error": "Not attempted after an API error"}
                          for rest in pending[index + 1:])
            break
        if status == 201:
            created.append(name)
        else:
            detail = data.get("message", "HTTP %s" % status) if isinstance(data, dict) else "HTTP %s" % status
            failed.append({"name": name, "error": mask(str(detail))})
    return {"created": created, "existing": already, "failed": failed, "target": branch, "sha": sha}


def add_repository_tags(source, tags_text, token="", owner="", repo="", path=""):
    """Add validated tags to local HEAD or the current GitHub default-branch commit."""
    names = parse_tag_names(tags_text)
    if source == "local":
        if not path:
            raise GitError("Choose a local repository first", "input")
        return _add_local_tags(path, names)
    if source == "github":
        if not owner or not repo:
            raise GitError("Choose a GitHub repository first", "input")
        return _add_github_tags(owner, repo, token, names)
    raise GitError("Unknown repository source", "input")


def parse_topic_names(text, limit=50):
    """Parse and normalize GitHub topic names from text, ignoring blank/comment lines."""
    names = []
    for line in str(text or "").lstrip("\ufeff").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "//")):
            continue
        for value in re.split(r"[,;]", line):
            value = value.strip().lower()
            if not value:
                continue
            if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,48}[a-z0-9])?", value):
                raise GitError("Invalid GitHub topic name: %s" % value, "input")
            if value not in names:
                names.append(value)
    if not names:
        raise GitError("Enter one or more GitHub topics", "input")
    if len(names) > limit:
        raise GitError("A single import can contain at most %d topics" % limit, "input")
    return names


def add_repository_topics(source, topics_text, token="", owner="", repo=""):
    """Add GitHub topics from text without removing topics already on the repository."""
    if source != "github":
        raise GitError("GitHub topics can only be added to a GitHub repository", "input")
    if not token:
        raise GitError("A GitHub token is required to update repository topics", "auth")
    if not owner or not repo:
        raise GitError("Choose a GitHub repository first", "input")
    names = parse_topic_names(topics_text)
    owner_path = _github_segment(owner, "owner")
    repo_path = _github_segment(repo, "repository name")
    base = "/repos/%s/%s" % (owner_path, repo_path)
    info = gh.get_repo(token, owner_path, repo_path)
    current = list(dict.fromkeys(str(topic).lower() for topic in (info.get("topics") or [])))
    current_set = set(current)
    existing = [name for name in names if name in current_set]
    added = [name for name in names if name not in current_set]
    merged = list(dict.fromkeys(current + added))
    if len(merged) > 50:
        raise GitError("GitHub repositories can have at most 50 topics", "input")
    if added:
        status, data = gh.request("PUT", base + "/topics", token, {"names": merged})
        if status != 200:
            detail = data.get("message", "HTTP %s" % status) if isinstance(data, dict) else "HTTP %s" % status
            raise GitError("Could not update repository topics (%s): %s" % (status, mask(str(detail))), "api")
    return {"added": added, "existing": existing, "topics": merged, "target": "GitHub topics"}


# --------------------------------------------------------------------------- local workspace merge
_MERGE_SKIP_DIRS = {
    "node_modules", ".venv", "venv", "env", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", ".next", "dist", "build", "coverage", "target", ".cache",
}


def _safe_workspace_folder(name):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name or "repository")).strip(" .")
    if not value:
        value = "repository"
    if value.upper() in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(?:COM|LPT)[1-9]", value.upper()):
        value = "repo-" + value
    return value[:100]


def _merge_preflight(paths, destination, name="", email="", skip_generated=True):
    supplied = list(dict.fromkeys(str(path or "").strip() for path in (paths or []) if str(path or "").strip()))
    if len(supplied) < 2:
        raise GitError("Select at least two local repositories to combine", "input")
    if not str(destination or "").strip():
        raise GitError("Choose a new destination folder", "input")
    identity = {"name": (name or "").strip(), "email": (email or "").strip()}
    if not identity["name"] or not identity["email"]:
        raise GitError("Git author name and email are required for the combined repository", "input")

    roots = [_local_repo(path) for path in supplied]
    resolved = [str(root.resolve()) for root in roots]
    if len(set(resolved)) != len(resolved):
        raise GitError("The same local repository was selected more than once", "input")
    target = Path(destination).expanduser().resolve()
    for root in roots:
        if target == root or root in target.parents:
            raise GitError("The combined workspace must not be inside a source repository", "input")
    if target.exists():
        if not target.is_dir():
            raise GitError("The destination path is not a folder", "input")
        if any(target.iterdir()):
            raise GitError("Choose an empty destination folder; existing files will not be overwritten", "exists")

    used_names, imports = set(), []
    for root in roots:
        base = _safe_workspace_folder(root.name)
        folder = base
        suffix = 2
        while folder.lower() in used_names:
            folder = _safe_workspace_folder("%s-%d" % (base, suffix))
            suffix += 1
        used_names.add(folder.lower())
        file_count, byte_count = 0, 0
        for current, dirs, files in os.walk(str(root), followlinks=False):
            dirs[:] = [item for item in dirs if item.lower() != ".git" and
                       (not skip_generated or item.lower() not in _MERGE_SKIP_DIRS)]
            for filename in files:
                if filename.lower() == ".git":
                    continue
                file_count += 1
                try:
                    byte_count += (Path(current) / filename).lstat().st_size
                except OSError:
                    pass
        commits = int(_git(["rev-list", "--all", "--count"], root).strip() or 0)
        imports.append({"name": root.name, "path": str(root), "folder": folder,
                        "file_count": file_count, "size_bytes": byte_count, "commit_count": commits})
    return {"roots": roots, "target": target, "identity": identity,
            "skip_generated": bool(skip_generated), "imports": imports}


def preview_local_merge(paths, destination, name="", email="", skip_generated=True):
    """Validate a proposed combined workspace without creating or modifying files."""
    plan = _merge_preflight(paths, destination, name, email, skip_generated)
    return {"destination": str(plan["target"]), "imports": plan["imports"],
            "skip_generated": plan["skip_generated"],
            "history_note": "Each current working tree, including uncommitted files, will become a new snapshot commit. Original histories and source repositories are not changed."}


def merge_local_repositories(paths, destination, name="", email="", skip_generated=True):
    """Build a new workspace of current working trees; source histories are not modified/copied."""
    plan = _merge_preflight(paths, destination, name, email, skip_generated)
    target, roots = plan["target"], plan["roots"]
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.mkdir(parents=False, exist_ok=False)
    run_git(["init", "--quiet"], target)
    run_git(["symbolic-ref", "HEAD", "refs/heads/main"], target)
    run_git(["config", "user.name", plan["identity"]["name"]], target, quiet=True)
    run_git(["config", "user.email", plan["identity"]["email"]], target, quiet=True)

    skip_generated = plan["skip_generated"]

    def ignored(_directory, entries):
        blocked = {entry for entry in entries if entry.lower() == ".git"}
        if skip_generated:
            blocked.update(entry for entry in entries if entry.lower() in _MERGE_SKIP_DIRS)
        return blocked

    imported = []
    for root, item in zip(roots, plan["imports"]):
        destination_repo = target / item["folder"]
        try:
            shutil.copytree(root, destination_repo, ignore=ignored, symlinks=True)
        except OSError as exc:
            raise GitError("Could not copy %s into the workspace: %s" % (root, exc), "copy")
        run_git(["add", "--", item["folder"]], target)
        run_git(["commit", "--allow-empty", "-m", "Import %s snapshot" % root.name], target)
        imported.append(item)

    return {"destination": str(target), "branch": "main", "imports": imported,
            "commits_created": len(imported),
            "history_note": "Source commit history was not copied; each current working tree is a new snapshot commit."}


# --------------------------------------------------------------------------- safe GitHub cleanup
_CLEANUP_ACTIONS = {"archive", "make_private", "disable_features", "delete"}


def _github_cleanup_plan(token, full_names, action):
    if not token:
        raise GitError("Sign in with GitHub before cleaning repositories", "auth")
    if action not in _CLEANUP_ACTIONS:
        raise GitError("Choose a supported cleanup action", "input")
    names = list(dict.fromkeys(str(value or "").strip() for value in (full_names or []) if str(value or "").strip()))
    if not names:
        raise GitError("Select at least one GitHub repository", "input")
    if len(names) > 25:
        raise GitError("Review and clean no more than 25 repositories at a time", "input")
    if action == "delete" and len(names) != 1:
        raise GitError("Permanent deletion is limited to one repository per review", "input")

    user = gh.whoami(token)
    login = str(user.get("login") or "")
    if not login:
        raise GitError("GitHub did not return the signed-in account", "auth")
    items = []
    for value in names:
        if value.count("/") != 1:
            raise GitError("Invalid repository name: %s" % value, "input")
        owner, repo = value.split("/", 1)
        _github_segment(owner, "owner")
        _github_segment(repo, "repository name")
        if owner.lower() != login.lower():
            raise GitError("Cleanup is restricted to repositories owned by @%s: %s" % (login, value), "permission")
        info = gh.get_repo(token, owner, repo)
        actual_owner = str((info.get("owner") or {}).get("login") or owner)
        if actual_owner.lower() != login.lower():
            raise GitError("This repository is not owned by the signed-in account: %s" % value, "permission")
        permissions = info.get("permissions") or {}
        if permissions.get("admin") is not True:
            raise GitError("Administrator access is required to clean %s" % value, "permission")

        if action == "archive":
            changes = {} if info.get("archived") else {"archived": True}
        elif action == "make_private":
            changes = {} if info.get("private") else {"private": True}
        elif action == "disable_features":
            changes = {key: False for key in ("has_issues", "has_wiki", "has_projects") if info.get(key)}
        else:
            changes = {"delete": True}
        full_name = str(info.get("full_name") or (owner + "/" + repo))
        confirmation_phrase = "DELETE " + full_name if action == "delete" else ""
        items.append({
            "full_name": full_name,
            "name": info.get("name") or repo,
            "url": info.get("html_url") or "https://github.com/%s/%s" % (owner, repo),
            "description": info.get("description") or "",
            "private": bool(info.get("private")),
            "archived": bool(info.get("archived")),
            "fork": bool(info.get("fork")),
            "stars": info.get("stargazers_count", 0),
            "forks": info.get("forks_count", 0),
            "open_issues": info.get("open_issues_count", 0),
            "changes": changes,
            "confirmation_phrase": confirmation_phrase,
        })
    return {"action": action, "login": login, "items": items,
            "requires_review": True, "requires_typed_confirmation": action == "delete"}


def preview_github_cleanup(token, full_names, action):
    """Return an owner-checked plan. This function performs no writes to GitHub."""
    return _github_cleanup_plan(token, full_names, action)


def apply_github_cleanup(token, full_names, action, reviewed=False, confirmation=""):
    """Apply a previously reviewed plan, requiring an exact typed phrase for deletion."""
    if reviewed is not True:
        raise GitError("Review the cleanup preview and confirm it before applying changes", "confirmation")
    plan = _github_cleanup_plan(token, full_names, action)
    if action == "delete":
        expected = plan["items"][0]["confirmation_phrase"]
        if str(confirmation or "").strip() != expected:
            raise GitError("Type %s exactly to confirm permanent deletion" % expected, "confirmation")

    results = []
    for item in plan["items"]:
        full_name = item["full_name"]
        owner, repo = full_name.split("/", 1)
        changes = item["changes"]
        if not changes:
            results.append({"full_name": full_name, "ok": True, "unchanged": True, "message": "No change needed"})
            continue
        try:
            if action == "delete":
                gh.delete_repo(token, owner, repo)
                results.append({"full_name": full_name, "ok": True, "deleted": True})
            else:
                gh.patch_repo(token, owner, repo, changes)
                results.append({"full_name": full_name, "ok": True, "changes": changes})
        except GitError as exc:
            results.append({"full_name": full_name, "ok": False, "error": mask(str(exc)), "code": exc.code})
    return {"action": action, "results": results,
            "success_count": sum(1 for item in results if item["ok"]),
            "failure_count": sum(1 for item in results if not item["ok"])}
# End developer signature: Yusuf Al-Hamzi (email not supplied)
