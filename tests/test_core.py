# Developer: Yusuf Al-Hamzi (email not supplied)
import logging, os, subprocess, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["HOME"] = tempfile.mkdtemp()
import make_fixture as fx
from core import analyzer, patterns as P
from core.gitutil import run_git
from core.pipeline import Pipeline

logging.basicConfig(level=logging.WARNING)


class T(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.repo = fx.build(self.root)
        self.remote = Path(self.root, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", str(self.remote)], check=True)

    def params(self, **kw):
        p = dict(source_type="local", source=str(self.repo), name="Me", email="me@example.com",
                 branches=["main", "dev"], primary="main", history_mode="linear", strip_ai_files=True,
                 strip_paths=P.DEFAULT_AI_FILES, target_url=str(self.remote), output_dir=self.root + "/out")
        p.update(kw)
        return p

    def test_patterns(self):
        self.assertEqual(P.classify_identity("Claude", "noreply@anthropic.com"), "ai")
        self.assertEqual(P.classify_identity("Claude", "claude@mairie.fr"), None)
        self.assertEqual(P.classify_identity("dependabot[bot]", "x@y"), "bot")
        self.assertTrue(P.is_ai_branch("copilot/fix-1"))
        self.assertFalse(P.is_ai_branch("feature/main-menu"))
        self.assertTrue(P.PathMatcher(P.DEFAULT_AI_FILES).match("sub/.cursor/rules/a.mdc"))
        self.assertFalse(P.PathMatcher(P.DEFAULT_AI_FILES).match("src/claude_utils.py"))
        self.assertEqual(P.clean_message("Fix\n\n\U0001F916 Generated with Claude Code\n\nCo-authored-by: A <a@a>"), "Fix")

    def test_scan(self):
        mirror = Path(self.root, "m.git")
        run_git(["clone", "--mirror", str(self.repo), str(mirror)])
        r = analyzer.scan(mirror, {"name": "Me", "email": "me@example.com"})
        codes = {f["code"] for f in r["findings"]}
        for c in ("ai_identity", "coauthors", "ai_merges", "ai_files", "ai_branches", "ai_text"):
            self.assertIn(c, codes, c)
        self.assertEqual(r["newest"], "newer")
        self.assertLess(r["score"], 60)

    def test_full_run(self):
        ev = []
        res = Pipeline(self.params(), ev.append).run()
        st = res["stats"]
        self.assertEqual(st["merges_converted"], 1)
        self.assertGreaterEqual(st["merges_kept"], 1)
        self.assertEqual(st["side_commits_removed"], 2)
        self.assertIn("CLAUDE.md", st["paths_removed"])
        out = run_git(["log", "--all", "--format=%an|%ae|%cn|%B"], self.remote)
        self.assertNotIn("Claude", out); self.assertNotIn("Co-authored", out); self.assertNotIn("claude/", out)
        self.assertNotIn("anthropic", out.lower()); self.assertNotIn("copilot", out.lower())
        tags = run_git(["tag", "-l"], self.remote).split()
        self.assertEqual(sorted(tags), ["light", "v1"])
        self.assertTrue(Path(res["clone"], "d.txt").exists())
        self.assertFalse(Path(res["clone"], "CLAUDE.md").exists())
        self.assertTrue(Path(res["backup"]).exists())
        heads = run_git(["for-each-ref", "--format=%(refname)", "refs/heads"], self.remote).split()
        self.assertEqual(sorted(heads), ["refs/heads/dev", "refs/heads/main"])

    def test_dirty_ok_and_abort(self):
        Path(self.repo, "wip.txt").write_text("x")
        res = Pipeline(self.params(), lambda e: None).run()
        self.assertTrue(any("uncommitted" in w for w in res["warnings"]))
        with self.assertRaises(Exception) as cm:
            Pipeline(self.params(uncommitted="abort", target_url=str(self.root + "/r2.git")), lambda e: None).run()
        self.assertEqual(cm.exception.code, "dirty")

    def test_nonempty_and_replace_and_rename(self):
        Pipeline(self.params(), lambda e: None).run()
        with self.assertRaises(Exception) as cm:
            Pipeline(self.params(), lambda e: None).run()
        self.assertEqual(cm.exception.code, "nonempty")
        res = Pipeline(self.params(branches=["newer"], primary="newer", rename_primary="main",
                                   target_policy="replace"), lambda e: None).run()
        heads = run_git(["for-each-ref", "--format=%(refname)", "refs/heads"], self.remote).split()
        self.assertEqual(heads, ["refs/heads/main"])

    def test_modes(self):
        for mode in ("linear_drop", "full", "squash"):
            r = Path(self.root, mode + ".git"); subprocess.run(["git", "init", "-q", "--bare", str(r)], check=True)
            res = Pipeline(self.params(history_mode=mode, target_url=str(r)), lambda e: None).run()
            n = int(run_git(["rev-list", "--count", "main"], r))
            if mode == "squash": self.assertEqual(n, 1)
            out = run_git(["log", "--all", "--format=%an|%B"], r)
            self.assertNotIn("Claude", out, mode)
            if mode == "full": self.assertNotIn("claude/fix", out)

    def test_remote_source_replace_inplace(self):
        Pipeline(self.params(history_mode="full", branches=["main", "claude/fix-x", "newer"]), lambda e: None).run()
        res = Pipeline(self.params(source_type="remote", source=str(self.remote), target_url=str(self.remote),
                                   target_policy="replace", branches=["main"], primary="main"),
                       lambda e: None).run()
        heads = run_git(["for-each-ref", "--format=%(refname)", "refs/heads"], self.remote).split()
        self.assertEqual(heads, ["refs/heads/main"])


if __name__ == "__main__":
    unittest.main(verbosity=2)


class RecreateTest(unittest.TestCase):
    def test_recreate_flow(self):
        import shutil
        from core import github_api as gh
        root = tempfile.mkdtemp(); repo = fx.build(root)
        remote = Path(root, "KiraPass.git"); subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        Pipeline(dict(source_type="local", source=str(repo), name="Me", email="me@example.com", branches=["main"],
                      primary="main", target_url=str(remote), output_dir=root + "/o1"), lambda e: None).run()
        calls = []
        orig = {k: getattr(gh, k) for k in ("parse_github_url", "get_repo", "patch_repo", "create_repo", "delete_repo",
                                            "set_topics", "whoami")}
        gh.parse_github_url = lambda url: ("me", "KiraPass")
        gh.whoami = lambda t: {"login": "me", "kind": "classic", "scopes": ["repo", "workflow", "delete_repo"]}
        gh.get_repo = lambda t, o, n: {"private": False, "description": "desc", "homepage": "", "topics": ["a"],
                                       "permissions": {"admin": True}, "forks_count": 0, "has_issues": True}
        def patch(t, o, n, f):
            calls.append(("patch", n, f))
            if "name" in f:
                shutil.move(str(remote), str(remote) + "-old")
        gh.patch_repo = patch
        def create(t, o, n, private, d, h, flags):
            calls.append(("create", n, private, d)); subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        gh.create_repo = create
        gh.set_topics = lambda t, o, n, topics: calls.append(("topics", topics))
        gh.delete_repo = lambda t, o, n: calls.append(("delete", n))
        try:
            res = Pipeline(dict(source_type="local", source=str(repo), name="Me", email="me@example.com",
                                branches=["main"], primary="main", target_url=str(remote), target_policy="recreate",
                                token="x", new_visibility="private", recreate_old="delete", output_dir=root + "/o2"),
                           lambda e: None).run()
        finally:
            for k, v in orig.items():
                setattr(gh, k, v)
        kinds = [c[0] for c in calls]
        self.assertEqual(kinds, ["patch", "patch", "create", "topics", "delete"])
        self.assertTrue(calls[2][2] is True and calls[2][3] == "desc")
        self.assertTrue(calls[4][1].startswith("KiraPass-old-"))
        self.assertEqual(run_git(["for-each-ref", "--format=%(refname)", "refs/heads"], remote), "refs/heads/main")
# End developer signature: Yusuf Al-Hamzi (email not supplied)
