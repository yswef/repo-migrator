import tempfile
import unittest
import subprocess
from pathlib import Path
from core import repository_manager as rm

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

if __name__ == "__main__":
    unittest.main()
