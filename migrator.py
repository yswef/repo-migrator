# Developer: Yusuf Al-Hamzi (email not supplied)
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("repo_migrator")

STEPS = [
    "Preflight checks",
    "Safety copy",
    "Select branches",
    "Rewrite history",
    "Push to new repo",
    "Verify push",
    "Create local copy",
    "Wipe old repo (optional)",
]

DEFAULT_BRANCHES = "main, master, dev"

FILTER_SCRIPT = (
    'export GIT_AUTHOR_NAME="$MIGRATE_NAME"; '
    'export GIT_AUTHOR_EMAIL="$MIGRATE_EMAIL"; '
    'export GIT_COMMITTER_NAME="$MIGRATE_NAME"; '
    'export GIT_COMMITTER_EMAIL="$MIGRATE_EMAIL";'
)


# Removes every "Co-authored-by:" trailer (GitHub lists those people as
# contributors), then trims the blank lines left behind.
MSG_FILTER = (
    "sed -e '/^[[:space:]]*[Cc][Oo]-[Aa][Uu][Tt][Hh][Oo][Rr][Ee][Dd]-[Bb][Yy]:/d'"
    " | git stripspace"
)

# Linear history. MIGRATE_CHAIN_FILE lists the commits on the first-parent line of
# every migrated branch ("own" commits); MIGRATE_KEEP_FILE lists branch tips and
# tagged commits.
#  - a merge keeps only the extra parents that are "own" commits, so merges between
#    the migrated branches (e.g. main <-> dev) survive and the branches stay related;
#  - parents that come from any other branch are dropped;
#  - a merge left with a single parent disappears (its first parent takes its place,
#    files untouched), unless it is a branch tip / tagged commit, which is kept as an
#    ordinary single-parent commit so the final content never changes.
# Arguments: $1 = tree, then "-p <already rewritten parent>" pairs.
COMMIT_FILTER = (
    'tree="$1"; shift; args=""; first=""; kept=0; n=0; '
    'for o in $(git rev-list --parents -n 1 "$GIT_COMMIT" | cut -s -d" " -f2-); do '
    'shift; new="$1"; shift; n=$((n+1)); '
    'if [ "$n" -eq 1 ]; then first="$new"; args="-p $new"; '
    'elif grep -qx -- "$o" "$MIGRATE_CHAIN_FILE"; then args="$args -p $new"; kept=$((kept+1)); fi; '
    'done; '
    'if [ "$n" -gt 1 ] && [ "$kept" -eq 0 ] && ! grep -qx -- "$GIT_COMMIT" "$MIGRATE_KEEP_FILE"; '
    'then echo "$first"; else git commit-tree "$tree" $args; fi'
)

CO_AUTHOR_RE = re.compile(r"^[ \t]*co-authored-by:", re.IGNORECASE | re.MULTILINE)
CO_AUTHOR_LINE_RE = re.compile(r"^[ \t]*co-authored-by:.*$", re.IGNORECASE | re.MULTILINE)


class GitError(Exception):
    pass


def parse_branches(text):
    names = []
    for item in re.split(r"[,\s;]+", text or ""):
        item = item.strip()
        if item and item not in names:
            names.append(item)
    return names


def chunks(items, size=40):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def mask(text):
    return re.sub(r"(https?://)[^/@\s]+@", r"\1***@", text)


def clean_url(url):
    return re.sub(r"(https?://)[^/@\s]+@", r"\1", url)


def normalize_url(url):
    value = clean_url(url.strip()).lower().rstrip("/")
    if value.endswith(".git"):
        value = value[:-4]
    return value


def run_git(args, cwd, extra_env=None):
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    if extra_env:
        env.update(extra_env)
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    log.info("git %s", mask(" ".join(a for a in args if len(a) < 120)))
    try:
        proc = subprocess.run(
            ["git"] + args,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
        )
    except FileNotFoundError:
        raise GitError("Git executable was not found in PATH")
    if proc.returncode != 0:
        detail = (proc.stderr.strip() or proc.stdout.strip() or "no output")
        raise GitError(mask("git %s failed: %s" % (args[0], detail)))
    return proc.stdout.strip()


def rmtree(path):
    def handler(func, target, _exc):
        os.chmod(target, stat.S_IWRITE)
        func(target)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=handler)
    else:
        shutil.rmtree(path, onerror=handler)


def remove_entry(entry):
    if entry.is_dir() and not entry.is_symlink():
        rmtree(entry)
    else:
        os.chmod(entry, stat.S_IWRITE)
        entry.unlink()


def heads_of(url_or_remote, cwd, kind):
    out = run_git(["ls-remote", "--" + kind, url_or_remote], cwd)
    refs = {}
    for line in out.splitlines():
        sha, ref = line.split("\t", 1)
        if ref.endswith("^{}"):
            continue
        refs[ref] = sha
    return refs


class Migrator:
    def __init__(self, repo, new_url, old_url, report, branches=DEFAULT_BRANCHES, flatten=True, wipe=False):
        self.repo = Path(repo)
        self.new_url = new_url.strip()
        self.old_url = old_url.strip()
        self.report = report
        self.wanted = parse_branches(branches)
        self.flatten = bool(flatten)
        self.wipe = bool(wipe)
        self.clone_dir = None
        self.selected = []
        self.workspace = None
        self.name = ""
        self.email = ""
        self.branch = ""
        self.backup = None

    def step(self, index, message):
        percent = int(index / len(STEPS) * 100)
        log.info("Step %d/%d: %s", index + 1, len(STEPS), message)
        self.report({"step": index, "percent": percent, "message": message})

    def run(self):
        try:
            self.step(0, STEPS[0])
            self.preflight()
            self.step(1, STEPS[1])
            work = self.safety_copy()
            self.step(2, STEPS[2])
            self.select_branches(work)
            self.step(3, STEPS[3])
            self.rewrite_history(work)
            self.step(4, STEPS[4])
            self.push_new(work)
            self.step(5, STEPS[5])
            self.verify_push(work)
            self.step(6, STEPS[6])
            self.clone_new()
            if self.wipe:
                self.step(7, STEPS[7])
                self.wipe_old()
            else:
                log.info("Wipe skipped: the old remote and the local folder are untouched")
            log.info("Migration finished successfully")
            self.report({
                "step": len(STEPS),
                "percent": 100,
                "message": "Migration completed",
                "done": True,
                "clone": str(self.clone_dir),
                "backup": str(self.backup) if self.backup else "",
            })
        except Exception as exc:
            log.error("Migration failed: %s", mask(str(exc)))
            self.report({"error": mask(str(exc))})
        finally:
            if self.workspace and self.workspace.exists():
                try:
                    rmtree(self.workspace)
                except OSError as exc:
                    log.warning("Could not remove temp workspace: %s", exc)

    def preflight(self):
        if not self.new_url:
            raise GitError("The new repository URL is required")
        if self.wipe and not self.old_url:
            raise GitError("The old repository URL is required when wiping the old repo")
        if self.old_url and normalize_url(self.new_url) == normalize_url(self.old_url):
            raise GitError("New and old URLs are identical; refusing to continue")
        if not self.wanted:
            raise GitError("Enter at least one branch to migrate (e.g. main, dev)")
        if not self.repo.is_dir():
            raise GitError("Repository path does not exist: %s" % self.repo)
        run_git(["rev-parse", "--is-inside-work-tree"], self.repo)
        if not (self.repo / ".git").exists():
            raise GitError("Select the repository root folder (the one containing .git)")
        if run_git(["status", "--porcelain"], self.repo):
            raise GitError("Working tree has uncommitted changes; commit or stash them first")
        try:
            run_git(["rev-parse", "--verify", "HEAD"], self.repo)
        except GitError:
            raise GitError("Repository has no commits")
        try:
            self.branch = run_git(["symbolic-ref", "--short", "HEAD"], self.repo)
        except GitError:
            raise GitError("HEAD is detached; check out a branch first")
        try:
            self.name = run_git(["config", "user.name"], self.repo)
            self.email = run_git(["config", "user.email"], self.repo)
        except GitError:
            raise GitError("git config user.name / user.email is not set")
        if not self.name or not self.email:
            raise GitError("git config user.name / user.email is empty")
        for name in self.wanted:
            try:
                run_git(["check-ref-format", "--branch", name], self.repo)
            except GitError:
                raise GitError("Invalid branch name: %s" % name)
        log.info("Using identity %s <%s>", self.name, self.email)
        log.info("Branches requested: %s", ", ".join(self.wanted))

    def safety_copy(self):
        self.workspace = Path(tempfile.mkdtemp(prefix="repo_migrator_"))
        work = self.workspace / "repo"
        shutil.copytree(self.repo, work, symlinks=True)
        log.info("Copied repository to %s", work)
        return work

    def select_branches(self, work):
        """Keep only the requested branches in the working copy.

        Everything else (other branches, tags that point only at dropped
        branches, remote-tracking refs, stashes, notes) is deleted so that
        none of it can reach the new repository.
        """
        local = []
        for ref in run_git(["for-each-ref", "--format=%(refname)", "refs/heads"], work).splitlines():
            local.append(ref.strip()[len("refs/heads/"):])
        tracking = run_git(["for-each-ref", "--format=%(refname)", "refs/remotes"], work).splitlines()

        selected = []
        for name in self.wanted:
            if name in local:
                selected.append(name)
                continue
            source = None
            for ref in tracking:
                parts = ref.strip().split("/", 3)
                if len(parts) == 4 and parts[3] == name:
                    source = ref.strip()
                    break
            if source:
                run_git(["branch", name, source], work)
                selected.append(name)
                log.info("Created local branch %s from %s", name, source)
            else:
                log.warning("Branch %s does not exist; skipped", name)
        if not selected:
            raise GitError(
                "None of the requested branches exist in the repository (%s)"
                % ", ".join(self.wanted)
            )
        self.selected = selected

        for remote in run_git(["remote"], work).splitlines():
            if remote.strip():
                run_git(["remote", "remove", remote.strip()], work)

        run_git(["checkout", "-q", "-f", selected[0]], work)

        local = [
            ref.strip()[len("refs/heads/"):]
            for ref in run_git(["for-each-ref", "--format=%(refname)", "refs/heads"], work).splitlines()
        ]
        dropped = [b for b in local if b not in selected]
        for group in chunks(dropped):
            run_git(["branch", "-D"] + group, work)

        keep_tags = set()
        for name in selected:
            keep_tags.update(t.strip() for t in run_git(["tag", "--merged", "refs/heads/" + name], work).splitlines())
        all_tags = [t.strip() for t in run_git(["tag", "--list"], work).splitlines() if t.strip()]
        drop_tags = [t for t in all_tags if t not in keep_tags]
        for group in chunks(drop_tags):
            run_git(["tag", "-d"] + group, work)

        for ref in run_git(["for-each-ref", "--format=%(refname)"], work).splitlines():
            ref = ref.strip()
            if ref and not ref.startswith("refs/heads/") and not ref.startswith("refs/tags/"):
                run_git(["update-ref", "-d", ref], work)

        log.info("Migrating branches: %s", ", ".join(selected))
        log.info("Dropped %d branches and %d tags", len(dropped), len(drop_tags))

    def tag_targets(self, work):
        out = run_git(["for-each-ref", "--format=%(refname)", "refs/tags"], work)
        return [run_git(["rev-parse", ref.strip() + "^{}"], work) for ref in out.splitlines() if ref.strip()]

    def own_commits(self, work):
        """Commits on the first-parent line of every migrated branch."""
        chain = set()
        for name in self.selected:
            out = run_git(["rev-list", "--first-parent", "refs/heads/" + name], work)
            chain.update(line.strip() for line in out.splitlines() if line.strip())
        return chain

    def prune_unreachable_tags(self, work):
        keep = set()
        for name in self.selected:
            keep.update(t.strip() for t in run_git(["tag", "--merged", "refs/heads/" + name], work).splitlines())
        all_tags = [t.strip() for t in run_git(["tag", "--list"], work).splitlines() if t.strip()]
        drop = [t for t in all_tags if t not in keep]
        for group in chunks(drop):
            run_git(["tag", "-d"] + group, work)
        if drop:
            log.info("Dropped %d tags that pointed into removed side branches", len(drop))

    def rewrite_history(self, work):
        env = {
            "FILTER_BRANCH_SQUELCH_WARNING": "1",
            "MIGRATE_NAME": self.name,
            "MIGRATE_EMAIL": self.email,
        }
        self.trees = {
            name: run_git(["rev-parse", "refs/heads/%s^{tree}" % name], work)
            for name in self.selected
        }
        args = ["filter-branch", "-f",
                "--env-filter", FILTER_SCRIPT,
                "--msg-filter", MSG_FILTER]
        if self.flatten:
            keep = [run_git(["rev-parse", "refs/heads/" + n], work) for n in self.selected]
            keep += self.tag_targets(work)
            keep_file = Path(work) / ".git" / "migrate_keep"
            keep_file.write_text("\n".join(sorted(set(keep))) + "\n", encoding="utf-8")
            env["MIGRATE_KEEP_FILE"] = keep_file.resolve().as_posix()
            chain = self.own_commits(work)
            chain_file = Path(work) / ".git" / "migrate_chain"
            chain_file.write_text("\n".join(sorted(chain)) + "\n", encoding="utf-8")
            env["MIGRATE_CHAIN_FILE"] = chain_file.resolve().as_posix()
            args += ["--commit-filter", COMMIT_FILTER]
        args += ["--tag-name-filter", "cat", "--", "--branches", "--tags"]
        run_git(args, work, env)
        if self.flatten:
            self.prune_unreachable_tags(work)
        self.rewrite_annotated_tags(work)
        backups = run_git(["for-each-ref", "--format=%(refname)", "refs/original/"], work)
        for ref in backups.splitlines():
            run_git(["update-ref", "-d", ref.strip()], work)
        run_git(["reflog", "expire", "--expire=now", "--all"], work)
        run_git(["gc", "--prune=now", "--quiet"], work)
        self.verify_rewrite(work)

    def rewrite_annotated_tags(self, work):
        """filter-branch leaves the tagger of annotated tags untouched; recreate them."""
        out = run_git(
            ["for-each-ref", "--format=%(objecttype) %(refname)", "refs/tags"], work
        )
        for line in out.splitlines():
            kind, ref = line.strip().split(" ", 1)
            if kind != "tag":
                continue
            name = ref[len("refs/tags/"):]
            target = run_git(["rev-parse", ref + "^{}"], work)
            date = run_git(["for-each-ref", "--format=%(taggerdate:raw)", ref], work)
            body = run_git(["for-each-ref", "--format=%(contents)", ref], work)
            body = CO_AUTHOR_LINE_RE.sub("", body).strip() or name
            run_git(
                ["tag", "-f", "-a", name, target, "-m", body],
                work,
                {
                    "GIT_COMMITTER_NAME": self.name,
                    "GIT_COMMITTER_EMAIL": self.email,
                    "GIT_COMMITTER_DATE": date,
                },
            )

    def verify_rewrite(self, work):
        out = run_git(
            ["log", "--branches", "--tags", "--format=%an%x09%ae%x09%cn%x09%ce"], work
        )
        total = 0
        for line in out.splitlines():
            total += 1
            parts = line.split("\t")
            if parts != [self.name, self.email, self.name, self.email]:
                raise GitError(
                    "Verification failed: a commit still has a different author/committer (%s)"
                    % line
                )
        tags = run_git(
            ["for-each-ref", "--format=%(objecttype)%09%(taggername)%09%(taggeremail)", "refs/tags"],
            work,
        )
        for line in tags.splitlines():
            parts = line.split("\t")
            if parts[0] == "tag" and parts[1:] != [self.name, "<%s>" % self.email]:
                raise GitError("Verification failed: an annotated tag has tagger %s" % line)
        messages = run_git(["log", "--branches", "--tags", "--format=%B%x00"], work)
        for body in messages.split("\x00"):
            if CO_AUTHOR_RE.search(body):
                raise GitError("Verification failed: a Co-authored-by trailer is still present")
        for name, tree in self.trees.items():
            now = run_git(["rev-parse", "refs/heads/%s^{tree}" % name], work)
            if now != tree:
                raise GitError("Verification failed: files on branch %s changed during rewrite" % name)
        if self.flatten:
            own = self.own_commits(work)
            everything = run_git(["rev-list", "--branches", "--tags"], work).split()
            stray = [c for c in everything if c not in own]
            if stray:
                raise GitError(
                    "Verification failed: %d commits from side branches are still present" % len(stray)
                )
            merges = run_git(["rev-list", "--merges", "--branches", "--tags"], work).split()
            log.info("Kept %d merge commits between the migrated branches", len(merges))
        log.info("Identity verified on %d commits; no co-author trailers remain", total)
        log.info("Branch contents are identical to the original%s",
                 "; only the migrated branches own commits remain" if self.flatten else "")

    def push_new(self, work):
        run_git(["remote", "add", "origin", self.new_url], work)
        # One push per branch, in the order given: the first one becomes the
        # default branch of an empty GitHub repository.
        for name in self.selected:
            run_git(["push", "origin", "refs/heads/%s:refs/heads/%s" % (name, name)], work)
        if run_git(["tag", "--list"], work):
            run_git(["push", "origin", "--tags"], work)

    def verify_push(self, work):
        for kind, prefix in (("heads", "refs/heads"), ("tags", "refs/tags")):
            local = {}
            out = run_git(["for-each-ref", "--format=%(objectname) %(refname)", prefix], work)
            for line in out.splitlines():
                sha, ref = line.split(" ", 1)
                local[ref] = sha
            remote = heads_of("origin", work, kind)
            for ref, sha in local.items():
                if remote.get(ref) != sha:
                    raise GitError("Verification failed for %s; aborting before wipe" % ref)
            extra = [r for r in remote if r not in local]
            if extra:
                # GitHub itself can add refs right after a push (e.g. dependabot/*
                # branches). They do not affect the migrated branches, so only note them.
                log.info("Ignoring %d extra %s on the new remote (not part of this migration): %s",
                         len(extra), kind, ", ".join(extra[:5]))
            log.info("Verified %d %s on the new remote", len(local), kind)

    def make_backup(self):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = self.repo.parent / ("%s_backup_%s.bundle" % (self.repo.name, stamp))
        run_git(["bundle", "create", str(target), "--all"], self.repo)
        self.backup = target
        log.info("Backup bundle written to %s", target)

    def new_repo_name(self):
        tail = re.split(r"[/\\:]", clean_url(self.new_url).rstrip("/\\"))[-1]
        if tail.endswith(".git"):
            tail = tail[:-4]
        tail = re.sub(r'[<>:"|?*]', "_", tail).strip(". ")
        return tail or "migrated-repo"

    def clone_new(self):
        """Clone the freshly pushed repo next to the original folder, named after it."""
        base = self.new_repo_name()
        parent = self.repo.parent
        target = parent / base
        counter = 2
        while target.exists():
            target = parent / ("%s_%d" % (base, counter))
            counter += 1
        run_git(["clone", "--branch", self.selected[0], self.new_url, str(target)], parent)
        run_git(["remote", "set-url", "origin", clean_url(self.new_url)], target)
        run_git(["config", "user.name", self.name], target)
        run_git(["config", "user.email", self.email], target)
        self.clone_dir = target
        log.info("Local copy of the new repo created at %s", target)

    def remote_default_branch(self, remote):
        try:
            out = run_git(["ls-remote", "--symref", remote, "HEAD"], self.repo)
        except GitError:
            return None
        for line in out.splitlines():
            match = re.match(r"ref:\s+refs/heads/(\S+)\s+HEAD", line)
            if match:
                return match.group(1)
        return None

    def wipe_old(self):
        self.make_backup()
        for entry in self.repo.iterdir():
            if entry.name == ".git":
                continue
            remove_entry(entry)
        run_git(["checkout", "--orphan", "migration_tmp"], self.repo)
        readme = (
            "# %s\n\nThis project has moved to %s\n" % (self.repo.name, clean_url(self.new_url))
        )
        (self.repo / "README.md").write_text(readme, encoding="utf-8")
        run_git(["add", "-A"], self.repo)
        run_git(
            ["-c", "user.name=" + self.name, "-c", "user.email=" + self.email,
             "commit", "-m", "Move repository"],
            self.repo,
        )
        run_git(["branch", "-D", self.branch], self.repo)
        run_git(["branch", "-m", self.branch], self.repo)
        for remote in run_git(["remote"], self.repo).splitlines():
            if remote.strip() == "migrator_legacy":
                run_git(["remote", "remove", "migrator_legacy"], self.repo)
        run_git(["remote", "add", "migrator_legacy", self.old_url], self.repo)
        # GitHub refuses to delete the default branch, so the placeholder commit
        # goes to the current branch and to the old remote's default branch.
        keep = [self.branch]
        default = self.remote_default_branch("migrator_legacy")
        if default and default not in keep:
            keep.append(default)
        for name in keep:
            run_git(["push", "migrator_legacy", "--force", "HEAD:refs/heads/" + name], self.repo)
        keep_refs = {"refs/heads/" + name for name in keep}
        leftovers = []
        for kind in ("heads", "tags"):
            for ref in heads_of("migrator_legacy", self.repo, kind):
                if ref not in keep_refs:
                    leftovers.append(ref)
        for group in chunks(leftovers):
            run_git(["push", "migrator_legacy", "--delete"] + group, self.repo)
        run_git(["remote", "remove", "migrator_legacy"], self.repo)
# End developer signature: Yusuf Al-Hamzi (email not supplied)
