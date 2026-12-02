# Developer: Yusuf Al-Hamzi (email not supplied)
"""History rewriting engine.

Rebuilds the selected branches commit by commit with `git commit-tree` (no filter-branch, no
shell/sed dependency, works the same on Windows/macOS/Linux):

* every author/committer becomes the configured identity (dates are kept)
* Co-authored-by trailers and AI footers are removed from messages
* AI config files (CLAUDE.md, .cursor/, ...) can be stripped from every commit's tree
* merge commits that pulled in other (not selected) branches are converted into ordinary
  commits (the files stay identical) or dropped; the side-branch commits disappear
* merges *between* the selected branches are kept so those branches stay related
"""
import os
import re
import tempfile
from dataclasses import dataclass, field

from . import patterns as P
from .gitutil import CANCEL, CatFile, GitError, log, run_git

HISTORY_MODES = ("linear", "linear_drop", "full", "squash")
IDENT_RE = re.compile(rb"^(.*) <([^>]*)> (\d+) ([+-]\d{4})$")


@dataclass
class Options:
    name: str
    email: str
    history_mode: str = "linear"
    merge_message: str = "Integrate changes"
    squash_message: str = "Initial commit"
    strip_coauthors: bool = True
    scrub_ai_text: bool = True
    strip_paths: list = field(default_factory=list)
    drop_empty: bool = True
    keep_tags: bool = True


def parse_commit(raw):
    head, _, body = raw.partition(b"\n\n")
    info = {"parents": [], "tree": "", "author_date": "0 +0000", "committer_date": "0 +0000", "body": body}
    for line in head.split(b"\n"):
        if line.startswith(b" "):
            continue
        key, _, val = line.partition(b" ")
        if key == b"tree":
            info["tree"] = val.decode()
        elif key == b"parent":
            info["parents"].append(val.decode())
        elif key in (b"author", b"committer"):
            m = IDENT_RE.match(val)
            if m:
                info[key.decode() + "_date"] = "%s %s" % (m.group(3).decode(), m.group(4).decode())
    return info


class TreeStripper:
    """Removes unwanted paths from a tree object (cached per tree)."""

    def __init__(self, work, patterns):
        self.work = work
        self.matcher = P.PathMatcher(patterns)
        self.cache = {}
        self.removed_paths = set()
        self._index = None

    def strip(self, tree):
        if not self.matcher:
            return tree
        if tree in self.cache:
            return self.cache[tree]
        raw = run_git(["ls-tree", "-r", "-z", "--name-only", tree], self.work, raw=True, quiet=True)
        paths = [p for p in raw.split("\0") if p]
        hits = [p for p in paths if self.matcher.match(p)]
        if not hits:
            self.cache[tree] = tree
            return tree
        self.removed_paths.update(hits)
        if self._index is None:
            fd, self._index = tempfile.mkstemp(prefix="migrator_index_")
            os.close(fd)
            os.unlink(self._index)
        env = {"GIT_INDEX_FILE": self._index}
        run_git(["read-tree", tree], self.work, env=env, quiet=True)
        zero = "0" * len(tree)
        info = "".join("0 %s\t%s\0" % (zero, p) for p in hits)
        run_git(["update-index", "-z", "--index-info"], self.work, env=env, input=info, quiet=True)
        new_tree = run_git(["write-tree"], self.work, env=env, quiet=True)
        self.cache[tree] = new_tree
        return new_tree

    def close(self):
        if self._index and os.path.exists(self._index):
            try:
                os.unlink(self._index)
            except OSError:
                pass


def read_tags(work):
    fmt = "%(refname)%09%(objecttype)%09%(objectname)%09%(*objectname)%09%(*objecttype)%09%(taggerdate:raw)"
    out = run_git(["for-each-ref", "--format=" + fmt, "refs/tags"], work, quiet=True)
    tags = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 6:
            continue
        ref, kind, obj, peeled, peeled_kind, tdate = parts[:6]
        name = ref[len("refs/tags/"):]
        if kind == "tag":
            if peeled_kind != "commit":
                continue
            body = run_git(["for-each-ref", "--format=%(contents)", ref], work, raw=True, quiet=True)
            body = re.sub(r"-----BEGIN (?:PGP|SSH) SIGNATURE-----.*", "", body, flags=re.S)
            tags.append({"name": name, "annotated": True, "target": peeled, "date": tdate or "0 +0000", "body": body})
        elif kind == "commit":
            tags.append({"name": name, "annotated": False, "target": obj, "date": "", "body": ""})
    return tags


def make_commit(work, tree, parents, message, adate, cdate, base_env):
    args = ["-c", "commit.gpgSign=false", "commit-tree", tree]
    for parent in parents:
        args += ["-p", parent]
    args += ["-F", "-"]
    env = dict(base_env)
    env["GIT_AUTHOR_DATE"] = adate
    env["GIT_COMMITTER_DATE"] = cdate
    return run_git(args, work, env=env, input=(message + "\n").encode("utf-8"), quiet=True)


def rewrite(work, branches, opts, progress=None):
    """Rewrite `branches` ({name: old_sha}, primary first). Returns result dict."""
    if opts.history_mode not in HISTORY_MODES:
        raise GitError("Unknown history mode: %s" % opts.history_mode)
    cat = CatFile(work)
    stripper = TreeStripper(work, opts.strip_paths)
    base_env = {
        "GIT_AUTHOR_NAME": opts.name, "GIT_AUTHOR_EMAIL": opts.email,
        "GIT_COMMITTER_NAME": opts.name, "GIT_COMMITTER_EMAIL": opts.email,
    }
    stats = {
        "commits_in": 0, "commits_out": 0, "side_commits_removed": 0, "merges_converted": 0,
        "merges_dropped": 0, "merges_kept": 0, "merges_renamed": 0, "empty_dropped": 0,
        "tags_kept": 0, "tags_dropped": 0, "paths_removed": [],
    }
    cmap = {}
    try:
        tips = list(branches.values())
        tag_info = read_tags(work) if (opts.keep_tags and opts.history_mode != "squash") else []
        if opts.history_mode == "squash":
            new_tips = {}
            for name, sha in branches.items():
                c = parse_commit(cat.read(sha)[1])
                tree = stripper.strip(c["tree"])
                new_tips[name] = make_commit(work, tree, [], opts.squash_message, c["author_date"],
                                             c["committer_date"], base_env)
                cmap[sha] = new_tips[name]
            stats["commits_out"] = len(new_tips)
            stats["commits_in"] = int(run_git(["rev-list", "--count"] + tips, work, quiet=True) or 0)
            tag_info = []
            stats["tags_dropped"] = len(read_tags(work))
        else:
            linear = opts.history_mode in ("linear", "linear_drop")
            order = []
            for line in run_git(["rev-list", "--topo-order", "--reverse", "--parents"] + tips, work,
                                raw=True, quiet=True).splitlines():
                parts = line.split()
                if parts:
                    order.append((parts[0], parts[1:]))
            stats["commits_in"] = len(order)
            chain = set()
            if linear:
                for sha in tips:
                    chain.update(run_git(["rev-list", "--first-parent", sha], work, raw=True,
                                         quiet=True).split())
            keep = set(tips) | {t["target"] for t in tag_info}
            new_tree_of = {}
            orig_tree_of = {}
            total = len(order)
            done = 0
            for sha, parents in order:
                done += 1
                if done % 25 == 0:
                    CANCEL.check()
                    if progress:
                        progress(done, total)
                if linear and sha not in chain:
                    stats["side_commits_removed"] += 1
                    continue
                c = parse_commit(cat.read(sha)[1])
                orig_tree_of[sha] = c["tree"]
                is_merge = len(parents) > 1
                new_parents = []
                for i, parent in enumerate(parents):
                    if parent not in cmap:
                        continue
                    if i == 0 or not linear or parent in chain:
                        np_ = cmap[parent]
                        if np_ not in new_parents:
                            new_parents.append(np_)
                text = c["body"].decode("utf-8", "replace")
                subject = text.split("\n", 1)[0]
                converted = is_merge and len(new_parents) == 1
                ai_ref = is_merge and P.is_ai_branch(P.merge_ref(subject))
                if converted and opts.history_mode == "linear_drop" and sha not in keep:
                    cmap[sha] = new_parents[0]
                    stats["merges_dropped"] += 1
                    continue
                tree = stripper.strip(c["tree"])
                if (opts.drop_empty and sha not in keep and len(new_parents) == 1
                        and tree == new_tree_of.get(new_parents[0])
                        and (is_merge or c["tree"] != orig_tree_of.get(parents[0] if parents else "", ""))):
                    cmap[sha] = new_parents[0]
                    stats["empty_dropped"] += 1
                    continue
                if converted or ai_ref:
                    message = opts.merge_message
                    stats["merges_converted" if converted else "merges_renamed"] += 1
                else:
                    message = P.clean_message(text, opts.strip_coauthors, opts.scrub_ai_text) or "Update"
                    if len(new_parents) > 1:
                        stats["merges_kept"] += 1
                new = make_commit(work, tree, new_parents, message, c["author_date"], c["committer_date"],
                                  base_env)
                cmap[sha] = new
                new_tree_of[new] = tree
            new_tips = {name: cmap[sha] for name, sha in branches.items()}
            stats["commits_out"] = len(set(cmap[s] for s, _ in order if s in cmap))
        if progress:
            progress(1, 1)

        # ---- replace every ref with the rewritten ones
        old_refs = run_git(["for-each-ref", "--format=%(refname)"], work, quiet=True).splitlines()
        if old_refs:
            run_git(["update-ref", "--stdin"], work, input="".join("delete %s\n" % r for r in old_refs), quiet=True)
        run_git(["update-ref", "--stdin"], work, quiet=True,
                input="".join("create refs/heads/%s %s\n" % (n, s) for n, s in new_tips.items()))
        run_git(["symbolic-ref", "HEAD", "refs/heads/" + next(iter(new_tips))], work, quiet=True)

        tag_env = dict(base_env)
        for tag in tag_info:
            target = cmap.get(tag["target"])
            if not target:
                stats["tags_dropped"] += 1
                continue
            if tag["annotated"]:
                message = P.clean_message(tag["body"], opts.strip_coauthors, opts.scrub_ai_text) or tag["name"]
                env = dict(tag_env)
                env["GIT_COMMITTER_DATE"] = tag["date"]
                run_git(["-c", "tag.gpgSign=false", "tag", "-a", "-F", "-", tag["name"], target], work,
                        env=env, input=message + "\n", quiet=True)
            else:
                run_git(["update-ref", "refs/tags/" + tag["name"], target], work, quiet=True)
            stats["tags_kept"] += 1
        stats["paths_removed"] = sorted(stripper.removed_paths)[:200]
        stats["paths_removed_total"] = len(stripper.removed_paths)
        return {"tips": new_tips, "stats": stats, "map": cmap, "stripper": stripper}
    finally:
        cat.close()
        stripper.close()
# End developer signature: Yusuf Al-Hamzi (email not supplied)
