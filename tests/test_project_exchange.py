# Developer: Yusuf Al-Hamzi (email not supplied)
import json
import stat
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from core import project_exchange as exchange


class ProjectExchangeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "مشروع تجريبي"
        self.root.mkdir()
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Package Tester")
        self.git("config", "user.email", "tester@example.invalid")
        (self.root / "README.md").write_text("base\n", encoding="utf-8")
        (self.root / "assets").mkdir()
        (self.root / "assets" / "logo.png").write_bytes(b"old-image")
        (self.root / "assets" / "repo-migrator.ico").write_bytes(b"icon-binary")
        (self.root / "ui").mkdir()
        (self.root / "ui" / "icon.svg").write_text("<svg>app</svg>", encoding="utf-8")
        (self.root / ".gitignore").write_text("generated.txt\n", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-m", "initial")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True).stdout

    def make_changes(self):
        (self.root / "README.md").write_text("changed docs\n", encoding="utf-8")
        (self.root / "assets" / "logo.png").write_bytes(b"new-image")
        (self.root / "new.txt").write_text("new file\n", encoding="utf-8")
        (self.root / "secret.env").write_text("password=not-for-package", encoding="utf-8")
        (self.root / "config.txt").write_text('{"token": "verysecretvalue"}', encoding="utf-8")
        (self.root / "generated.txt").write_text("generated", encoding="utf-8")
        (self.root / "movie.mp4").write_bytes(b"video")

    def test_light_package_uses_safe_image_placeholder_and_filters(self):
        self.make_changes()
        target = Path(self.tmp.name) / "lite.rmpatch"
        result = exchange.create_package(self.root, target)
        contents = exchange.inspect_package(target)
        names = contents["payload"]
        self.assertIn("files/README.md", names)
        self.assertIn("files/assets/logo.png.placeholder.txt", names)
        self.assertNotIn("files/assets/logo.png", names)
        self.assertNotIn("images/assets/logo.png", names)
        self.assertEqual(names["files/assets/repo-migrator.ico"], b"icon-binary")
        self.assertEqual(names["files/ui/icon.svg"], b"<svg>app</svg>")
        self.assertNotIn("files/secret.env", names)
        self.assertNotIn("files/config.txt", names)
        self.assertNotIn("files/generated.txt", names)
        self.assertNotIn("files/movie.mp4", names)
        image_record = next(row for row in contents["manifest"]["files"] if row["path"] == "assets/logo.png")
        self.assertEqual(image_record["action"], "placeholder")
        self.assertEqual(image_record["image_sha256"], exchange.sha256(b"new-image"))
        self.assertIn("ignored by Git", " ".join(row["reason"] for row in result["excluded"]))
        self.assertGreaterEqual(result["size_after"], 0)
        self.assertIn("format_version", contents["manifest"])

    def test_import_keeps_images_and_reports_conflicts_then_rolls_back(self):
        self.make_changes()
        package = Path(self.tmp.name) / "changes.rmpatch"
        exchange.create_package(self.root, package)
        # The local file changed after package creation, so it is a conflict.
        (self.root / "README.md").write_text("local newer\n", encoding="utf-8")
        preview = exchange.preview_import(package, self.root)
        statuses = {row["path"]: row["status"] for row in preview["changes"] if "status" in row}
        self.assertEqual(statuses["README.md"], "conflict")
        self.assertTrue(any(row["action"] == "placeholder" for row in preview["changes"]))
        result = exchange.apply_import(package, self.root)
        self.assertNotIn("README.md", result["applied"])
        self.assertIn("README.md", result["skipped_conflicts"])
        self.assertEqual((self.root / "README.md").read_text(), "local newer\n")
        self.assertEqual((self.root / "assets" / "logo.png").read_bytes(), b"new-image")
        self.assertTrue(Path(result["backup"]).is_file())
        exchange.rollback(result["backup"], self.root)
        self.assertEqual((self.root / "README.md").read_text(), "local newer\n")

    def test_with_images_requires_explicit_import_opt_in(self):
        self.make_changes()
        package = Path(self.tmp.name) / "images.rmpatch"
        exchange.create_package(self.root, package, with_images=True)
        self.assertIn("images/assets/logo.png", exchange.inspect_package(package)["payload"])
        result = exchange.apply_import(package, self.root, include_images=False)
        self.assertNotIn("assets/logo.png", result["applied"])
        (self.root / "assets" / "logo.png").write_bytes(b"local-image")
        result2 = exchange.apply_import(package, self.root, include_images=True, approved_conflicts=["assets/logo.png"])
        self.assertEqual((self.root / "assets" / "logo.png").read_bytes(), b"new-image")
        self.assertIn("assets/logo.png", result2["applied"])

    def test_deletion_requires_explicit_approval(self):
        (self.root / "obsolete.txt").write_text("remove only with confirmation", encoding="utf-8")
        self.git("add", "obsolete.txt")
        self.git("commit", "-m", "add obsolete file")
        target = Path(self.tmp.name) / "delete-target"
        subprocess.run(["git", "clone", "-q", str(self.root), str(target)], check=True, capture_output=True)
        (self.root / "obsolete.txt").unlink()
        package = Path(self.tmp.name) / "deletion.rmpatch"
        exchange.create_package(self.root, package)
        preview = exchange.preview_import(package, target)
        self.assertEqual(next(row["status"] for row in preview["changes"] if row["path"] == "obsolete.txt"), "delete")
        exchange.apply_import(package, target)
        self.assertTrue((target / "obsolete.txt").exists())
        exchange.apply_import(package, target, approved_deletes=["obsolete.txt"])
        self.assertFalse((target / "obsolete.txt").exists())

    def test_import_rechecks_after_preview_and_preserves_concurrent_edits(self):
        target = Path(self.tmp.name) / "race-target"
        subprocess.run(["git", "clone", "-q", str(self.root), str(target)], check=True, capture_output=True)
        self.make_changes()
        package = Path(self.tmp.name) / "race.rmpatch"
        exchange.create_package(self.root, package)
        original_preview = exchange.preview_import

        def race_after_review(package_path, repo_path):
            result = original_preview(package_path, repo_path)
            (target / "README.md").write_text("concurrent edit\n", encoding="utf-8")
            return result

        with mock.patch.object(exchange, "preview_import", side_effect=race_after_review):
            with self.assertRaisesRegex(ValueError, "changed after review"):
                exchange.apply_import(package, target)
        self.assertEqual((target / "README.md").read_text(), "concurrent edit\n")

    def test_rollback_refuses_to_overwrite_edits_made_after_import(self):
        target = Path(self.tmp.name) / "target"
        subprocess.run(["git", "clone", "-q", str(self.root), str(target)], check=True, capture_output=True)
        self.make_changes()
        package = Path(self.tmp.name) / "rollback-conflict.rmpatch"
        exchange.create_package(self.root, package)
        result = exchange.apply_import(package, target)
        (target / "README.md").write_text("edited after import\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Rollback conflict"):
            exchange.rollback(result["backup"], target)
        self.assertEqual((target / "README.md").read_text(), "edited after import\n")

    def test_checksum_tampering_and_zip_slip_are_rejected(self):
        self.make_changes()
        package = Path(self.tmp.name) / "valid.rmpatch"
        exchange.create_package(self.root, package)
        changed = Path(self.tmp.name) / "tampered.rmpatch"
        with zipfile.ZipFile(package) as src, zipfile.ZipFile(changed, "w") as dst:
            for info in src.infolist():
                data = src.read(info.filename)
                if info.filename == "files/README.md":
                    data += b"tamper"
                dst.writestr(info, data)
        with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
            exchange.inspect_package(changed)
        slip = Path(self.tmp.name) / "slip.rmpatch"
        manifest = {"format": "Repo Migrator Project Exchange Package", "format_version": 1, "files": []}
        with zipfile.ZipFile(slip, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
            archive.writestr("checksums.sha256", "")
            archive.writestr("../outside.txt", "bad")
        with self.assertRaisesRegex(ValueError, "Unsafe package path"):
            exchange.inspect_package(slip)
        symlink = Path(self.tmp.name) / "symlink.rmpatch"
        link = zipfile.ZipInfo("files/escape.txt")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        with zipfile.ZipFile(symlink, "w") as archive:
            archive.writestr(link, "../../outside.txt")
        with self.assertRaisesRegex(ValueError, "Symbolic link"):
            exchange.inspect_package(symlink)


if __name__ == "__main__":
    unittest.main()
# End developer signature: Yusuf Al-Hamzi (email not supplied)
