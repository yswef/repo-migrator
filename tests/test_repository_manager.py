# Developer: Yusuf Al-Hamzi (email not supplied)
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from core import repository_manager as rm
from core.gitutil import GitError


class RepositoryManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "sample"
        self.repo.mkdir()

        def git(*args):
            subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True)

        git("init", "-b", "main")
        git("config", "user.name", "Test User")
        git("config", "user.email", "test@example.com")
        (self.repo / "README.md").write_text("hello\n", encoding="utf-8")
        git("add", ".")
        git("commit", "-m", "Initial commit")
        git("tag", "v1.0.0")
        (self.repo / "README.md").write_text("hello\nworld\n", encoding="utf-8")
        git("add", ".")
        git("commit", "-m", "Update readme")

    def tearDown(self):
        self.tmp.cleanup()

    def test_github_inventory_defers_per_repository_tag_requests(self):
        repositories = [{"name": "project", "full_name": "me/project", "owner": {"login": "me"},
                        "permissions": {"admin": True}, "html_url": "https://github.com/me/project",
                        "topics": ["python"], "private": True, "archived": False,
                        "stargazers_count": 2, "forks_count": 1}]
        with mock.patch.object(rm.gh, "whoami", return_value={"login": "me"}), \
             mock.patch.object(rm.gh, "paged", return_value=(repositories, 200)) as paged:
            result = rm.list_github_repositories("token")
        paged.assert_called_once_with("/user/repos?sort=updated&direction=desc", "token", limit=1000)
        item = result["repositories"][0]
        self.assertIsNone(item["tag_count"])
        self.assertEqual(item["owner"], "me")
        self.assertTrue(item["permissions_admin"])
        self.assertEqual(item["topics"], ["python"])

    def test_local_summary_and_history(self):
        summary = rm.local_summary(self.repo)
        history = rm.commit_history(self.repo)
        self.assertEqual(summary["commit_count"], 2)
        self.assertEqual(summary["tag_count"], 1)
        self.assertEqual(summary["tags"], ["v1.0.0"])
        self.assertEqual(len(history["commits"]), 2)

    def test_discover_local_repositories(self):
        found = rm.discover_local_repositories(self.repo.parent)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["name"], "sample")

    def test_commit_diff(self):
        history = rm.commit_history(self.repo)
        result = rm.commit_diff(self.repo, history["commits"][0]["sha"])
        self.assertIn("+world", result["diff"])

    def test_local_quality_scan_checks_docs_ci_tests_and_semver(self):
        (self.repo / "LICENSE").write_text("MIT\n", encoding="utf-8")
        (self.repo / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
        (self.repo / "SECURITY.md").write_text("Report security issues privately.\n", encoding="utf-8")
        (self.repo / "tests").mkdir()
        (self.repo / "tests" / "test_sample.py").write_text("def test_example(): pass\n", encoding="utf-8")
        workflows = self.repo / ".github" / "workflows"
        workflows.mkdir(parents=True)
        (workflows / "ci.yml").write_text("name: CI\n", encoding="utf-8")
        result = rm.quality_scan("local", path=str(self.repo))
        self.assertEqual(result["source"], "local")
        self.assertEqual(result["coverage"], 100)
        checks = {item["key"]: item for item in result["checks"]}
        self.assertEqual(checks["readme"]["status"], "pass")
        self.assertEqual(checks["version_tags"]["status"], "pass")
        self.assertEqual(checks["tests"]["status"], "pass")
        self.assertEqual(checks["ci"]["status"], "pass")
        self.assertEqual(checks["security"]["status"], "pass")

    def test_import_tags_and_avoid_existing_or_invalid_tags(self):
        result = rm.add_repository_tags(
            "local", "# release list\nv2.0.0\nv2.1.0, v2.1.1\n", path=str(self.repo))
        self.assertEqual(result["created"], ["v2.0.0", "v2.1.0", "v2.1.1"])
        second = rm.add_repository_tags("local", "v2.0.0\nv3.0.0", path=str(self.repo))
        self.assertEqual(second["created"], ["v3.0.0"])
        self.assertEqual(second["existing"], ["v2.0.0"])
        before = rm._git(["tag", "--list"], self.repo).splitlines()
        with self.assertRaises(GitError):
            rm.add_repository_tags("local", "v4.0.0\nnot a valid tag", path=str(self.repo))
        self.assertEqual(rm._git(["tag", "--list"], self.repo).splitlines(), before)

    def test_add_github_tags_to_default_branch(self):
        calls = []

        def request(method, path, token, data=None):
            calls.append((method, path, token, data))
            if method == "GET" and "/commits?" in path:
                return 200, [{"sha": "abc123"}]
            if method == "POST" and path.endswith("/git/refs"):
                return 201, {"ref": data["ref"]}
            self.fail("Unexpected GitHub API request: %s %s" % (method, path))

        with (
            mock.patch.object(rm.gh, "get_repo", return_value={"default_branch": "main"}),
            mock.patch.object(rm.gh, "paged", return_value=([{"name": "v1.0.0"}], 200)),
            mock.patch.object(rm.gh, "request", side_effect=request),
        ):
            result = rm.add_repository_tags("github", "v1.0.0\nv2.0.0", "token", "owner", "repo")
        self.assertEqual(result["existing"], ["v1.0.0"])
        self.assertEqual(result["created"], ["v2.0.0"])
        self.assertEqual(result["target"], "main")
        self.assertEqual(calls[-1][3], {"ref": "refs/tags/v2.0.0", "sha": "abc123"})

    def test_merge_local_repositories_into_new_workspace(self):
        other = Path(self.tmp.name) / "second"
        other.mkdir()
        def git_other(*args):
            subprocess.run(["git", *args], cwd=other, check=True, capture_output=True)
        git_other("init", "-b", "main")
        git_other("config", "user.name", "Other User")
        git_other("config", "user.email", "other@example.com")
        (other / "second.txt").write_text("from second\n", encoding="utf-8")
        git_other("add", ".")
        git_other("commit", "-m", "Second repo")
        (self.repo / "work-in-progress.txt").write_text("working tree included\n", encoding="utf-8")
        (self.repo / "node_modules").mkdir()
        (self.repo / "node_modules" / "ignored.txt").write_text("generated\n", encoding="utf-8")
        output = Path(self.tmp.name) / "combined"
        result = rm.merge_local_repositories([str(self.repo), str(other)], str(output),
                                             "Merge Author", "merge@example.com")
        self.assertEqual(result["commits_created"], 2)
        self.assertTrue((output / "sample" / "work-in-progress.txt").is_file())
        self.assertTrue((output / "second" / "second.txt").is_file())
        self.assertFalse((output / "sample" / "node_modules").exists())
        self.assertEqual(rm._git(["branch", "--show-current"], output).strip(), "main")
        self.assertEqual(rm._git(["rev-list", "--count", "HEAD"], output).strip(), "2")
        self.assertTrue((self.repo / ".git").is_dir())
        with self.assertRaises(GitError):
            rm.merge_local_repositories([str(self.repo), str(other)], str(self.tmp.name),
                                        "Merge Author", "merge@example.com")

    def test_local_merge_preview_is_read_only_and_reports_snapshots(self):
        destination = Path(self.tmp.name) / "preview-only"
        other = Path(self.tmp.name) / "preview-second"
        other.mkdir()
        subprocess.run(["git", "init", "-b", "main"], cwd=other, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Other"], cwd=other, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "other@example.com"], cwd=other, check=True, capture_output=True)
        (other / "data.txt").write_text("hello\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=other, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "Initial"], cwd=other, check=True, capture_output=True)
        preview = rm.preview_local_merge([str(self.repo), str(other)], str(destination),
                                         "Merge Author", "merge@example.com")
        self.assertFalse(destination.exists())
        self.assertEqual(len(preview["imports"]), 2)
        self.assertGreater(preview["imports"][0]["file_count"], 0)
        self.assertIn("not changed", preview["history_note"])
        with self.assertRaises(GitError):
            rm.merge_local_repositories([str(self.repo), str(other)], str(destination), "", "")
        self.assertFalse(destination.exists())

    def test_github_cleanup_preview_is_read_only_and_apply_needs_review(self):
        info = {"full_name": "me/project", "name": "project", "owner": {"login": "me"},
                "permissions": {"admin": True}, "private": False, "archived": False,
                "has_issues": True, "has_wiki": True, "has_projects": False,
                "stargazers_count": 3, "forks_count": 1, "open_issues_count": 2}
        with (
            mock.patch.object(rm.gh, "whoami", return_value={"login": "me"}),
            mock.patch.object(rm.gh, "get_repo", return_value=info),
            mock.patch.object(rm.gh, "patch_repo") as patch_repo,
        ):
            preview = rm.preview_github_cleanup("token", ["me/project"], "disable_features")
            self.assertEqual(preview["items"][0]["changes"], {"has_issues": False, "has_wiki": False})
            patch_repo.assert_not_called()
            with self.assertRaises(GitError):
                rm.apply_github_cleanup("token", ["me/project"], "disable_features", reviewed=False)
            result = rm.apply_github_cleanup("token", ["me/project"], "disable_features", reviewed=True)
        self.assertEqual(result["success_count"], 1)
        patch_repo.assert_called_once_with("token", "me", "project", {"has_issues": False, "has_wiki": False})

    def test_github_cleanup_restricts_owner_and_requires_typed_delete_phrase(self):
        info = {"full_name": "me/project", "name": "project", "owner": {"login": "me"},
                "permissions": {"admin": True}, "private": False, "archived": False}
        with mock.patch.object(rm.gh, "whoami", return_value={"login": "me"}), \
             mock.patch.object(rm.gh, "get_repo", return_value=info), \
             mock.patch.object(rm.gh, "delete_repo") as delete_repo:
            with self.assertRaises(GitError):
                rm.preview_github_cleanup("token", ["some-org/project"], "archive")
            preview = rm.preview_github_cleanup("token", ["me/project"], "delete")
            self.assertEqual(preview["items"][0]["confirmation_phrase"], "DELETE me/project")
            with self.assertRaises(GitError):
                rm.apply_github_cleanup("token", ["me/project"], "delete", reviewed=True,
                                        confirmation="project")
            delete_repo.assert_not_called()
            result = rm.apply_github_cleanup("token", ["me/project"], "delete", reviewed=True,
                                             confirmation="DELETE me/project")
        self.assertEqual(result["success_count"], 1)
        delete_repo.assert_called_once_with("token", "me", "project")

    def test_add_github_topics_merges_existing_topics(self):
        calls = []

        def request(method, path, token, data=None):
            calls.append((method, path, token, data))
            return 200, {"names": data["names"]}

        with (
            mock.patch.object(rm.gh, "get_repo", return_value={"topics": ["python", "testing"]}),
            mock.patch.object(rm.gh, "request", side_effect=request),
        ):
            result = rm.add_repository_topics("github", "Python\nrepo-migrator\n", "token", "owner", "repo")
        self.assertEqual(result["existing"], ["python"])
        self.assertEqual(result["added"], ["repo-migrator"])
        self.assertEqual(result["topics"], ["python", "testing", "repo-migrator"])
        self.assertEqual(calls[0][3]["names"], result["topics"])

    def test_github_quality_scan_reports_semver_and_tree_checks(self):
        now = datetime.now(timezone.utc).isoformat()
        info = {
            "full_name": "owner/repo", "name": "repo", "description": "A project",
            "homepage": "https://example.com", "topics": ["example"],
            "license": {"spdx_id": "MIT"}, "archived": False, "pushed_at": now,
            "html_url": "https://github.com/owner/repo", "default_branch": "main",
        }

        def request(method, path, token, data=None):
            if path.endswith("/readme"):
                return 200, {"name": "README.md"}
            if path.endswith("/license"):
                return 200, {"name": "LICENSE"}
            if path.endswith("/contents/.gitignore"):
                return 200, {"name": ".gitignore"}
            if "/commits?" in path:
                return 200, [{"sha": "abc123"}]
            if "/git/trees/abc123?" in path:
                return 200, {
                    "truncated": False,
                    "tree": [
                        {"path": "README.md"}, {"path": "LICENSE"}, {"path": ".gitignore"},
                        {"path": "tests/test_app.py"}, {"path": ".github/workflows/ci.yml"},
                        {"path": "SECURITY.md"},
                    ],
                }
            self.fail("Unexpected GitHub API request: %s" % path)

        def paged(path, token, limit):
            if path.endswith("/tags"):
                return ([{"name": "v1.0.0"}], 200)
            if path.endswith("/releases"):
                return ([{"tag_name": "v1.0.0"}], 200)
            if path.endswith("/branches"):
                return ([{"name": "main"}], 200)
            self.fail("Unexpected paged GitHub API request: %s" % path)

        with (
            mock.patch.object(rm.gh, "get_repo", return_value=info),
            mock.patch.object(rm.gh, "request", side_effect=request),
            mock.patch.object(rm.gh, "paged", side_effect=paged),
        ):
            result = rm.quality_scan("github", "token", "owner", "repo")
        self.assertEqual(result["score"], 100)
        checks = {item["key"]: item for item in result["checks"]}
        self.assertEqual(checks["version_tags"]["status"], "pass")
        self.assertEqual(checks["ci"]["status"], "pass")
        self.assertEqual(checks["releases"]["status"], "pass")


if __name__ == "__main__":
    unittest.main()
# End developer signature: Yusuf Al-Hamzi (email not supplied)
