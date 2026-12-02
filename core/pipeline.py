# Developer: Yusuf Al-Hamzi (email not supplied)
"""End-to-end pipeline: source (local folder or remote URL) -> clean rewrite -> push -> verify."""
import csv
import json
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from . import github_api as gh
from . import patterns as P
from .gitutil import (CANCEL, GitError, auth_args, chunks, clean_url, git_identity, log, ls_remote, mask,
                      normalize_url, remote_default_branch, remove_entry, repo_name_from_url, rmtree, run_git)
from .rewriter import Options, rewrite
from .settings import APP_DIR

STEP_KEYS = ["preflight", "prepare", "select", "rewrite", "verify", "push", "verify_push", "local_copy",
             "retire", "report"]


class Pipeline:
    def __init__(self, params, emit, session_mirror=None):
        self.p = params
        self.emit = emit
        self.session_mirror = session_mirror  # (source_key, path) of an analysis clone to reuse
        self.ws = None
        self.work = None
        self.warnings = []
        self.result = {}
        self.backup = None
        self.clone_dir = None

    # ------------------------------------------------------------------ helpers
    def step(self, index, skipped=False):
        key = STEP_KEYS[index]
        log.info("Step %d/%d: %s%s", index + 1, len(STEP_KEYS), key, " (skipped)" if skipped else "")
        self.emit({"t": "step", "index": index, "key": key, "skipped": skipped,
                   "percent": int(index / len(STEP_KEYS) * 100)})

    def warn(self, text):
        self.warnings.append(text)
        log.warning(text)

    def sub(self, done, total):
        self.emit({"t": "sub", "done": done, "total": total})

    # ------------------------------------------------------------------ run
    def run(self):
        try:
            self.step(0)
            self.preflight()
            self.step(1)
            self.prepare()
            self.step(2)
            self.select()
            self.step(3)
            self.do_rewrite()
            self.step(4)
            self.verify_rewrite()
            if self.dry:
                self.step(5, True)
                self.step(6, True)
            else:
                self.step(5)
                self.push()
                self.step(6)
                self.verify_push()
            self.step(7)
            self.local_copy()
            if self.retire or self.wipe_local or self.recreate:
                self.step(8)
                if self.recreate:
                    self.finish_recreate()
                if self.retire:
                    self.retire_old()
                if self.wipe_local:
                    self.wipe_local_folder()
            else:
                self.step(8, True)
            self.step(9)
            self.write_report()
            self.result.update({
                "clone": str(self.clone_dir or ""), "backup": str(self.backup or ""),
                "warnings": self.warnings, "dry_run": self.dry,
            })
            return self.result
        finally:
            if self.ws and Path(self.ws).exists():
                try:
                    rmtree(self.ws)
                except OSError as exc:
                    log.warning("Could not remove temp workspace: %s", exc)

    # ------------------------------------------------------------------ 0 preflight
    def preflight(self):
        p = self.p
        self.is_local = p.get("source_type", "local") == "local"
        self.source = (p.get("source") or "").strip()
        self.token = (p.get("token") or "").strip()
        self.dry = bool(p.get("dry_run"))
        self.target = clean_url(p.get("target_url") or "")
        self.policy = p.get("target_policy", "empty")
        self.retire = bool(p.get("retire_old"))
        self.wipe_local = bool(p.get("wipe_local")) and self.is_local
        self.lang = p.get("lang", "ar")
        if not self.source:
            raise GitError("Source repository is required", "input")
        if not self.dry and not self.target:
            raise GitError("The new repository URL is required (or enable dry-run)", "input")
        if not (p.get("branches") or []):
            raise GitError("Select at least one branch", "input")
        self.repo = None
        self.src_branch = "main"
        if self.is_local:
            repo = Path(self.source)
            if not repo.is_dir():
                raise GitError("Folder does not exist: %s" % repo, "input")
            try:
                top = run_git(["rev-parse", "--show-toplevel"], repo)
            except GitError:
                raise GitError("This folder is not a Git repository: %s" % repo, "input")
            self.repo = Path(top)
            try:
                self.src_branch = run_git(["symbolic-ref", "--short", "HEAD"], self.repo, quiet=True)
            except GitError:
                self.src_branch = "main"
            dirty = run_git(["status", "--porcelain"], self.repo, quiet=True).splitlines()
            if dirty:
                if p.get("uncommitted", "ignore") == "abort":
                    raise GitError("Working tree has %d uncommitted change(s); commit or stash them first"
                                   % len(dirty), "dirty")
                self.warn("%d uncommitted change(s) in the working folder are NOT part of the migration "
                          "(only committed history is migrated)" % len(dirty))
        ident = git_identity(self.repo)
        self.name = (p.get("name") or ident["name"]).strip()
        self.email = (p.get("email") or ident["email"]).strip()
        if not self.name or not self.email:
            raise GitError("Name and e-mail are required (set them in the options)", "no_identity")
        if self.target:
            if normalize_url(self.target) == normalize_url(self.source) and self.policy not in ("replace", "recreate"):
                raise GitError("The new URL equals the source URL. Choose 'replace' or 'recreate' to overwrite it.",
                               "same_target")
        self.recreate = self.policy == "recreate" and not self.dry
        if self.recreate:
            self.gh_target = gh.parse_github_url(self.target)
            if not self.gh_target:
                raise GitError("Recreate needs a GitHub repository URL", "input")
            if not self.token:
                raise GitError("Recreate needs a GitHub token (repo scope)", "auth")
            self.recreate_old = p.get("recreate_old", "delete")
            me = gh.whoami(self.token)
            if self.recreate_old == "delete" and me["kind"] == "classic" and "delete_repo" not in me["scopes"]:
                raise GitError("The token lacks the delete_repo scope; choose 'keep the old repo' or add the scope",
                               "delete_scope")
            self.old_info = gh.get_repo(self.token, *self.gh_target)
            if not (self.old_info.get("permissions") or {}).get("admin"):
                raise GitError("The token owner is not an admin of this repository", "auth")
            forks = self.old_info.get("forks_count", 0)
            if forks:
                self.warn("The repository has %d fork(s); forks keep the old history and cannot be removed" % forks)
        if self.retire:
            old = clean_url(p.get("old_url") or (self.source if not self.is_local else ""))
            if not old:
                raise GitError("The old repository URL is required to retire it", "input")
            if self.target and normalize_url(old) == normalize_url(self.target):
                raise GitError("Old and new URLs are identical; refusing to retire", "same_target")
            self.old_url = old
        if self.is_local:
            self.out_dir = Path(p.get("output_dir") or self.repo.parent)
        else:
            self.out_dir = Path(p.get("output_dir") or (Path.home() / "RepoMigrator"))
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.need_backup = (bool(p.get("backup", True)) or self.retire or self.wipe_local
                            or self.policy in ("replace", "recreate"))
        log.info("Identity: %s <%s>", self.name, self.email)

    # ------------------------------------------------------------------ 1 prepare
    def prepare(self):
        self.ws = Path(tempfile.mkdtemp(prefix="repo_migrator_"))
        self.work = self.ws / "work.git"
        key = ("local" if self.is_local else "remote", self.source)
        if self.session_mirror and self.session_mirror[0] == key and Path(self.session_mirror[1]).is_dir():
            run_git(["clone", "--mirror", "--no-hardlinks", str(self.session_mirror[1]), str(self.work)], self.ws)
            log.info("Reused the analysis clone")
        elif self.is_local:
            run_git(["clone", "--mirror", "--no-hardlinks", str(self.repo), str(self.work)], self.ws)
        else:
            run_git(["clone", "--bare", clean_url(self.source), str(self.work)], self.ws,
                    auth=auth_args(self.source, self.token))
        try:
            run_git(["remote", "remove", "origin"], self.work, quiet=True)
        except GitError:
            pass
        if not run_git(["for-each-ref", "--count=1", "--format=%(refname)"], self.work, quiet=True):
            raise GitError("The repository has no commits", "empty")
        if self.need_backup:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            base = self.repo.name if self.is_local else repo_name_from_url(self.source)
            self.backup = self.out_dir / ("%s_backup_%s.bundle" % (base, stamp))
            run_git(["bundle", "create", str(self.backup), "--all"], self.work)
            log.info("Backup bundle written to %s", self.backup)

    # ------------------------------------------------------------------ 2 select
    def select(self):
        wanted = []
        for name in self.p["branches"]:
            if name and name not in wanted:
                wanted.append(name)
        primary = self.p.get("primary") or wanted[0]
        if primary in wanted:
            wanted.remove(primary)
        wanted.insert(0, primary)
        heads = {}
        for line in run_git(["for-each-ref", "--format=%(refname) %(objectname)", "refs/heads"], self.work,
                            quiet=True).splitlines():
            ref, sha = line.split(" ", 1)
            heads[ref[len("refs/heads/"):]] = sha
        remotes = {}
        for line in run_git(["for-each-ref", "--format=%(refname) %(objectname)", "refs/remotes"], self.work,
                            quiet=True).splitlines():
            ref, sha = line.split(" ", 1)
            parts = ref.split("/", 3)
            if len(parts) == 4 and parts[3] != "HEAD":
                remotes.setdefault(parts[3], sha)
        self.branches = {}
        for name in wanted:
            try:
                run_git(["check-ref-format", "--branch", name], self.work, quiet=True)
            except GitError:
                raise GitError("Invalid branch name: %s" % name, "input")
            sha = heads.get(name) or remotes.get(name)
            if sha:
                self.branches[name] = sha
            else:
                self.warn("Branch %s does not exist; skipped" % name)
        if not self.branches:
            raise GitError("None of the selected branches exist in the repository", "input")
        self.primary = next(iter(self.branches))
        rename = (self.p.get("rename_primary") or "").strip()
        self.names_out = {n: n for n in self.branches}
        if rename and rename != self.primary:
            try:
                run_git(["check-ref-format", "--branch", rename], self.work, quiet=True)
            except GitError:
                raise GitError("Invalid new branch name: %s" % rename, "input")
            if rename in self.names_out:
                raise GitError("Cannot rename %s to %s: that branch is also selected" % (self.primary, rename),
                               "input")
            self.names_out[self.primary] = rename
        # what is being replaced (for the report)
        tips = list(self.branches.values())
        raw = run_git(["log", "--format=%an%x09%ae%x09%cn%x09%ce"] + tips, self.work, quiet=True)
        counter = {}
        for line in raw.splitlines():
            for i in (0, 2):
                parts = line.split("\t")
                if len(parts) == 4:
                    key = (parts[i], parts[i + 1])
                    counter[key] = counter.get(key, 0) + 1
        self.old_identities = sorted(({"name": k[0], "email": k[1], "count": v} for k, v in counter.items()),
                                     key=lambda x: -x["count"])[:30]
        log.info("Branches: %s (primary: %s)", ", ".join(self.branches), self.primary)

    # ------------------------------------------------------------------ 3 rewrite
    def do_rewrite(self):
        p = self.p
        mode = p.get("history_mode", "linear")
        paths = [x.strip() for x in (p.get("strip_paths") or []) if x and x.strip()] \
            if p.get("strip_ai_files") else []
        opts = Options(
            name=self.name, email=self.email, history_mode=mode,
            merge_message=(p.get("merge_message") or "Integrate changes").strip(),
            squash_message=(p.get("squash_message") or "Initial commit").strip(),
            strip_coauthors=bool(p.get("strip_coauthors", True)),
            scrub_ai_text=bool(p.get("scrub_ai_text", True)),
            strip_paths=paths, drop_empty=bool(p.get("drop_empty", True)), keep_tags=bool(p.get("keep_tags", True)),
        )
        self.opts = opts
        self.orig_trees = {n: run_git(["rev-parse", s + "^{tree}"], self.work, quiet=True)
                           for n, s in self.branches.items()}
        res = rewrite(self.work, self.branches, opts, self.sub)
        self.rw = res
        st = res["stats"]
        log.info("Rewrite: %d commits in, %d out; %d merge(s) converted, %d dropped, %d kept; %d side commit(s) "
                 "removed; %d empty dropped; %d tag(s) kept", st["commits_in"], st["commits_out"],
                 st["merges_converted"], st["merges_dropped"], st["merges_kept"], st["side_commits_removed"],
                 st["empty_dropped"], st["tags_kept"])

    # ------------------------------------------------------------------ 4 verify
    def verify_rewrite(self):
        w = self.work
        out = run_git(["log", "--branches", "--tags", "--format=%an%x09%ae%x09%cn%x09%ce"], w, quiet=True)
        total = 0
        for line in out.splitlines():
            total += 1
            if line.split("\t") != [self.name, self.email, self.name, self.email]:
                raise GitError("Verification failed: a commit still has a different author/committer (%s)" % line)
        tags = run_git(["for-each-ref", "--format=%(objecttype)%09%(taggername)%09%(taggeremail)", "refs/tags"], w,
                       quiet=True)
        for line in tags.splitlines():
            parts = line.split("\t")
            if parts[0] == "tag" and parts[1:] != [self.name, "<%s>" % self.email]:
                raise GitError("Verification failed: an annotated tag has tagger %s" % line)
        bodies = run_git(["log", "--branches", "--tags", "--format=%B%x00"], w, raw=True, quiet=True)
        for body in bodies.split("\0"):
            if self.opts.strip_coauthors and P.CO_AUTHOR_LINE_RE.search(body):
                raise GitError("Verification failed: a Co-authored-by trailer is still present")
            if self.opts.scrub_ai_text and P.AI_LINE_RE.search(body):
                raise GitError("Verification failed: an AI footer is still present in a commit message")
        stripper = self.rw["stripper"]
        for name, old_tree in self.orig_trees.items():
            expect = stripper.strip(old_tree)
            now = run_git(["rev-parse", "refs/heads/%s^{tree}" % name], w, quiet=True)
            if now != expect:
                raise GitError("Verification failed: files on branch %s differ from the original" % name)
        left = run_git(["for-each-ref", "--format=%(refname)", "refs/remotes", "refs/pull", "refs/stash"], w,
                       quiet=True)
        if left:
            raise GitError("Verification failed: leftover refs exist")
        self.result["verified_commits"] = total
        log.info("Verified %d commits: identity OK, no co-author/AI traces, file contents identical%s", total,
                 " (except removed AI files)" if self.opts.strip_paths else "")

    # ------------------------------------------------------------------ 5 push
    def push(self):
        url = self.target
        auth = auth_args(url, self.token)
        refs = None
        if self.recreate:
            self.swap_repo()
            refs = {}
        try:
            if refs is None:
                refs = ls_remote(url, self.token, cwd=self.work)
        except GitError as exc:
            parsed = gh.parse_github_url(url)
            if exc.code in ("not_found", "auth") and self.p.get("create_missing") and self.token and parsed:
                gh.create_repo(self.token, parsed[0], parsed[1], bool(self.p.get("create_private", True)))
                refs = {}
            else:
                raise
        self.remote_before = refs
        replace = self.policy == "replace"
        if refs and not replace:
            raise GitError("The new repository is not empty (%d refs). Enable 'replace' to overwrite it."
                           % len(refs), "nonempty")
        run_git(["remote", "add", "origin", url], self.work, quiet=True)
        plus = "+" if replace else ""
        pushed = set()
        for old, new in self.names_out.items():
            run_git(["push", "origin", "%srefs/heads/%s:refs/heads/%s" % (plus, old, new)], self.work, auth=auth)
            pushed.add("refs/heads/" + new)
        tag_refs = run_git(["for-each-ref", "--format=%(refname)", "refs/tags"], self.work, quiet=True).splitlines()
        for group in chunks(tag_refs, 30):
            run_git(["push", "origin"] + ["%s%s:%s" % (plus, t, t) for t in group], self.work, auth=auth)
        pushed.update(tag_refs)
        self.pushed_refs = pushed
        if replace and refs:
            extras = [r for r in refs if r not in pushed]
            default = remote_default_branch(url, self.token, self.work)
            parsed = gh.parse_github_url(url)
            keep = set()
            if default and ("refs/heads/" + default) in extras:
                moved = bool(self.token and parsed and gh.set_default_branch(
                    self.token, parsed[0], parsed[1], self.names_out[self.primary]))
                if not moved:
                    keep.add("refs/heads/" + default)
                    self.warn("Could not change the default branch (%s). It is kept on the remote; change the "
                              "default branch manually and delete it." % default)
            doomed = [r for r in extras if r not in keep]
            for group in chunks(doomed, 30):
                run_git(["push", "origin", "--delete"] + group, self.work, auth=auth)
            log.info("Deleted %d extra ref(s) on the target", len(doomed))

    def swap_repo(self):
        """Hide + rename the old repo, then create a fresh one with the original name and metadata."""
        owner, name = self.gh_target
        old = self.old_info
        old_name = "%s-old-%s" % (name, datetime.now().strftime("%Y%m%d-%H%M%S"))
        was_private = bool(old.get("private"))
        gh.patch_repo(self.token, owner, name, {"private": True})
        gh.patch_repo(self.token, owner, name, {"name": old_name})
        self.old_renamed = (owner, old_name, was_private)
        log.info("Old repository renamed to %s and made private", old_name)
        vis = self.p.get("new_visibility", "private")
        private = was_private if vis == "same" else (vis != "public")
        try:
            gh.create_repo(self.token, owner, name, private, old.get("description") or "", old.get("homepage") or "",
                           {"has_issues": bool(old.get("has_issues")), "has_wiki": bool(old.get("has_wiki")),
                            "has_projects": bool(old.get("has_projects"))})
            gh.set_topics(self.token, owner, name, old.get("topics") or [])
        except GitError:
            gh.patch_repo(self.token, owner, old_name, {"name": name, "private": was_private})
            self.old_renamed = None
            log.warning("Creating the new repository failed; the old one was restored")
            raise

    def finish_recreate(self):
        if not getattr(self, "old_renamed", None):
            return
        owner, old_name, was_private = self.old_renamed
        if self.recreate_old == "delete":
            try:
                gh.delete_repo(self.token, owner, old_name)
                return
            except GitError as exc:
                self.warn("Could not delete the old repository (%s). It stays private as %s/%s."
                          % (exc, owner, old_name))
        try:
            gh.patch_repo(self.token, owner, old_name, {"private": True, "archived": True})
        except GitError as exc:
            self.warn("Could not archive the old repository: %s" % exc)
        log.info("Old repository kept as %s/%s (private, archived)", owner, old_name)

    # ------------------------------------------------------------------ 6 verify push
    def verify_push(self):
        remote = ls_remote(self.target, self.token, cwd=self.work)
        local = {}
        for line in run_git(["for-each-ref", "--format=%(objectname) %(refname)", "refs/heads", "refs/tags"],
                            self.work, quiet=True).splitlines():
            sha, ref = line.split(" ", 1)
            if ref.startswith("refs/heads/"):
                ref = "refs/heads/" + self.names_out.get(ref[len("refs/heads/"):], ref[len("refs/heads/"):])
            local[ref] = sha
        for ref, sha in local.items():
            if remote.get(ref) != sha:
                raise GitError("Verification failed for %s on the new remote" % ref)
        extra = [r for r in remote if r not in local]
        if extra:
            log.info("Ignoring %d extra ref(s) on the remote: %s", len(extra), ", ".join(extra[:5]))
        log.info("Verified %d refs on the new remote (SHAs identical)", len(local))

    # ------------------------------------------------------------------ 7 local copy
    def local_copy(self):
        base = repo_name_from_url(self.target) if self.target else (
            (self.repo.name if self.is_local else repo_name_from_url(self.source)) + "_clean")
        parent = self.repo.parent if self.is_local and not self.p.get("output_dir") else self.out_dir
        target = parent / base
        counter = 2
        while target.exists():
            target = parent / ("%s_%d" % (base, counter))
            counter += 1
        branch = self.names_out[self.primary]
        if self.dry:
            run_git(["clone", "--branch", self.primary, str(self.work), str(target)], parent)
            run_git(["remote", "remove", "origin"], target, quiet=True)
            if branch != self.primary:
                run_git(["branch", "-m", branch], target, quiet=True)
        else:
            run_git(["clone", "--branch", branch, self.target, str(target)], parent,
                    auth=auth_args(self.target, self.token))
            run_git(["remote", "set-url", "origin", self.target], target, quiet=True)
        run_git(["config", "user.name", self.name], target, quiet=True)
        run_git(["config", "user.email", self.email], target, quiet=True)
        self.clone_dir = target
        log.info("Clean local copy created at %s", target)

    # ------------------------------------------------------------------ 8 retire / wipe
    def retire_old(self):
        url = self.old_url
        auth = auth_args(url, self.token)
        tmp = self.ws / "retire"
        tmp.mkdir()
        default = remote_default_branch(url, self.token, tmp) or "main"
        run_git(["init", "-q", "-b", default], tmp, quiet=True)
        (tmp / "README.md").write_text("# %s\n\nThis project has moved to %s\n" % (
            repo_name_from_url(url), self.target or "a new location"), encoding="utf-8")
        run_git(["add", "-A"], tmp, quiet=True)
        run_git(["-c", "user.name=" + self.name, "-c", "user.email=" + self.email, "-c", "commit.gpgSign=false",
                 "commit", "-q", "-m", "Move repository"], tmp, quiet=True)
        run_git(["remote", "add", "old", url], tmp, quiet=True)
        run_git(["push", "old", "--force", "HEAD:refs/heads/" + default], tmp, auth=auth)
        leftovers = [r for r in ls_remote(url, self.token, cwd=tmp) if r != "refs/heads/" + default]
        for group in chunks(leftovers, 30):
            run_git(["push", "old", "--delete"] + group, tmp, auth=auth)
        log.info("Old remote retired: placeholder commit on %s, %d other refs deleted", default, len(leftovers))

    def wipe_local_folder(self):
        if not self.backup:
            raise GitError("Refusing to wipe the local folder without a backup bundle")
        repo = self.repo
        for entry in repo.iterdir():
            if entry.name != ".git":
                remove_entry(entry)
        run_git(["checkout", "--orphan", "migration_tmp"], repo)
        (repo / "README.md").write_text("# %s\n\nThis project has moved to %s\n" % (
            repo.name, self.target or "a new location"), encoding="utf-8")
        run_git(["add", "-A"], repo, quiet=True)
        run_git(["-c", "user.name=" + self.name, "-c", "user.email=" + self.email, "-c", "commit.gpgSign=false",
                 "commit", "-q", "-m", "Move repository"], repo, quiet=True)
        for ref in run_git(["for-each-ref", "--format=%(refname)"], repo, quiet=True).splitlines():
            if ref != "refs/heads/migration_tmp":
                run_git(["update-ref", "-d", ref], repo, quiet=True)
        run_git(["branch", "-m", self.src_branch], repo, quiet=True)
        run_git(["reflog", "expire", "--expire=now", "--all"], repo, quiet=True)
        run_git(["gc", "--prune=now", "--quiet"], repo, quiet=True)
        log.info("Local folder emptied; backup bundle: %s", self.backup)

    # ------------------------------------------------------------------ 9 report
    def write_report(self):
        reports = APP_DIR / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        name = repo_name_from_url(self.target or self.source)
        st = self.rw["stats"]
        data = {
            "date": datetime.now().isoformat(timespec="seconds"),
            "source": clean_url(self.source), "target": self.target, "dry_run": self.dry,
            "identity": {"name": self.name, "email": self.email},
            "branches": {self.names_out[n]: s for n, s in self.rw["tips"].items()},
            "history_mode": self.opts.history_mode, "stats": st, "replaced_identities": self.old_identities,
            "removed_paths": st.get("paths_removed", []), "warnings": self.warnings,
            "backup": str(self.backup or ""), "clone": str(self.clone_dir or ""),
        }
        jpath = reports / ("report_%s_%s.json" % (name, stamp))
        jpath.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        mpath = reports / ("report_%s_%s.csv" % (name, stamp))
        with open(mpath, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["old_sha", "new_sha"])
            for old, new in self.rw["map"].items():
                writer.writerow([old, new])
        self.result.update({"report": str(jpath), "sha_map": str(mpath), "stats": st,
                            "branches": data["branches"], "identities": self.old_identities})
        log.info("Report written to %s", jpath)
# End developer signature: Yusuf Al-Hamzi (email not supplied)
