# Developer: Yusuf Al-Hamzi (email not supplied)
"""Safe, reviewable Repo Migrator Project Exchange Package (.rmpatch) support.

Format v1 is a ZIP containing manifest.json, files/, checksums.sha256 and optional
images/. Packages contain the tracked working tree and eligible untracked files, not .git.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from core.gitutil import GitError, run_git

FORMAT_VERSION = 1
MAX_ENTRY_BYTES = 250 * 1024 * 1024
MAX_PACKAGE_BYTES = 1024 * 1024 * 1024
PLACEHOLDER_TEXT = "مستبدل مؤقتاً — لا تقم بإرجاع هذا الملف كصورة"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".svg", ".tif", ".tiff", ".avif"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".mpeg", ".mpg", ".wmv", ".flv", ".m4v"}
DEFAULT_EXCLUDES = (".venv", "venv", "env", "node_modules", "dist", "build", "__pycache__", ".pytest_cache",
                    ".mypy_cache", ".ruff_cache", ".tox", ".next", ".nuxt", "coverage", "target")
SECRET_NAMES = {".env", ".env.local", ".env.production", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
                "credentials", "secrets.json", "token.json", ".npmrc", ".pypirc", "netrc"}
SECRET_EXTENSIONS = {".pem", ".key", ".p12", ".pfx", ".mobileprovision"}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_path(value: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError("Invalid package path")
    p = PurePosixPath(value)
    windows_reserved = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
    if (p.is_absolute() or any(part in ("", ".", "..") or ":" in part or part.rstrip(" .") != part or
            part.split(".", 1)[0].lower() in windows_reserved for part in value.split("/")) or
            re.match(r"^[A-Za-z]:", value)):
        raise ValueError("Unsafe package path: " + value)
    return p.as_posix()


def _secret_reason(rel: str):
    parts = [p.lower() for p in PurePosixPath(rel).parts]
    name = parts[-1]
    if name in SECRET_NAMES or name.endswith(".env") or name.startswith(".env."):
        return "sensitive credential/configuration filename"
    if any(part in {".ssh", ".aws", ".gnupg", ".azure"} for part in parts[:-1]):
        return "private credential directory"
    if name in {"known_hosts", "authorized_keys", "known_hosts.old"} or name.startswith("id_"):
        return "SSH credentials or host trust data"
    if Path(name).suffix.lower() in SECRET_EXTENSIONS:
        return "private key or certificate file"
    return None


def _ignored_paths(root: Path, paths):
    values = list(paths)
    if not values:
        return set()
    try:
        import subprocess
        payload = b"".join(os.fsencode(path) + b"\0" for path in values)
        proc = subprocess.run(["git", "check-ignore", "-z", "--stdin"], cwd=str(root), input=payload,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        return {os.fsdecode(path) for path in proc.stdout.split(b"\0") if path}
    except OSError:
        return set()


def _base_bytes(root: Path, rel: str):
    try:
        return __import__("subprocess").check_output(["git", "show", "HEAD:" + rel], cwd=str(root), stderr=__import__("subprocess").DEVNULL)
    except Exception:
        return None


def _git_changed(root: Path):
    out = __import__("subprocess").check_output(["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"], cwd=str(root))
    tokens = out.decode("utf-8", "surrogateescape").split("\0")
    results = {}
    i = 0
    while i < len(tokens):
        item = tokens[i]
        i += 1
        if len(item) < 4:
            continue
        status, rel = item[:2], item[3:]
        # Rename/copy records carry a second path in porcelain -z format.
        if "R" in status or "C" in status:
            if i < len(tokens):
                i += 1
        results[rel] = status
    return results


def _base_date(root: Path, rel: str):
    try:
        import subprocess
        value = subprocess.check_output(["git", "log", "-1", "--format=%cI", "HEAD", "--", rel], cwd=str(root),
                                       stderr=subprocess.DEVNULL).decode("ascii", "replace").strip()
        return value or None
    except (OSError, subprocess.CalledProcessError):
        return None


def _assert_no_symlink_path(root: Path, rel: str):
    current = root
    for part in PurePosixPath(rel).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Refusing package access through symbolic link: " + rel)


def _file_kind(path: str):
    ext = Path(path).suffix.lower()
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    return "file"


def _required_image_resource(path: str) -> bool:
    # Preserve vector UI icons and Windows icons as real runtime/installer resources.
    return Path(path).suffix.lower() in {".svg", ".ico"}


def create_package(repo_path, output_path, *, with_images=False, excludes=None, tests=None,
                   project_name=None, source_version="", target_version="", tag="", release_notes=""):
    root = Path(repo_path).expanduser().resolve()
    if not root.is_dir() or not (root / ".git").exists():
        raise ValueError("Select a Git repository directory")
    changes = _git_changed(root)
    tracked = __import__("subprocess").check_output(["git", "ls-files", "-z"], cwd=str(root)).split(b"\0")
    for raw_path in tracked:
        if raw_path:
            rel = os.fsdecode(raw_path)
            changes.setdefault(rel, "  ")
    excludes = tuple(DEFAULT_EXCLUDES) + tuple(excludes or ())
    ignored_paths = _ignored_paths(root, changes.keys())
    files, images, excluded, records = {}, {}, [], []
    total_source_bytes = 0
    for rel, status in changes.items():
        try:
            rel = _safe_path(rel)
        except ValueError:
            excluded.append({"path": rel, "reason": "unsafe repository path"})
            continue
        parts = PurePosixPath(rel).parts
        reason = _secret_reason(rel)
        if not reason and any(part.lower() in {x.lower() for x in excludes} for part in parts):
            reason = "excluded build/dependency directory"
        if not reason and rel in ignored_paths:
            reason = "ignored by Git"
        if not reason and _file_kind(rel) == "video":
            reason = "video files are excluded by default"
        base = _base_bytes(root, rel)
        path = root.joinpath(*PurePosixPath(rel).parts)
        is_deleted = not path.exists() and base is not None
        current = None
        if not is_deleted:
            try:
                if path.is_symlink():
                    reason = "symbolic links are not packaged"
                elif not path.is_file():
                    reason = reason or "not a regular file"
                elif path.stat().st_size > MAX_ENTRY_BYTES:
                    raise ValueError("File exceeds the safe 250 MiB per-file package limit: " + rel)
                else:
                    current = path.read_bytes()
                    total_source_bytes += len(current)
                    if total_source_bytes > MAX_PACKAGE_BYTES:
                        raise ValueError("Project exceeds the safe 1 GiB package content limit")
            except OSError:
                reason = reason or "file could not be read"
        if current is not None and not reason:
            text = current[:2_000_000].decode("utf-8", "ignore")
            if (re.search(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----", text) or
                    re.search(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16})\b", text) or
                    re.search(r"(?im)^\s*(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret)\s*[:=]\s*['\"]?[^\s'\"]{8,}", text) or
                    re.search(r"(?im)['\"]?(?:api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|password|secret|token)['\"]?\s*[:=]\s*['\"]?[^\s'\",}]{8,}", text)):
                reason = "file content resembles a credential or private key"
        if reason:
            excluded.append({"path": rel, "reason": reason, "size": len(current or b"")})
            if current is not None and _file_kind(rel) == "image":
                before = sha256(base) if base is not None else None
                records.append({"path": rel, "action": "placeholder", "sha256_before": before,
                                "sha256_after": None, "size": len(current), "date": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
                                "type": "image", "suggested_commit": "Update " + Path(rel).name,
                                "image_sha256": sha256(current), "reason": reason})
                if not with_images:
                    placeholder_path = "files/" + rel + ".placeholder.txt"
                    files[placeholder_path] = PLACEHOLDER_TEXT.encode("utf-8")
            continue
        after_hash = sha256(current) if current is not None else None
        before_hash = sha256(base) if base is not None else None
        action = "delete" if is_deleted else ("add" if base is None else "update")
        kind = _file_kind(rel)
        payload_folder = "files"
        required_resource = kind == "image" and _required_image_resource(rel)
        if current is not None:
            if kind == "image" and with_images:
                images["images/" + rel] = current
                payload_folder = "images"
            elif kind == "image" and not required_resource:
                files["files/" + rel + ".placeholder.txt"] = PLACEHOLDER_TEXT.encode("utf-8")
                excluded.append({"path": rel, "reason": "actual image omitted in lightweight package; placeholder only", "size": len(current)})
                action = "placeholder"
            else:
                files["files/" + rel] = current
        record = {"path": rel, "action": action, "sha256_before": before_hash, "sha256_after": after_hash,
                  "size": len(current or b""), "date": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat() if path.exists() else _base_date(root, rel),
                  "type": kind, "suggested_commit": ("Delete " if is_deleted else "Update ") + Path(rel).name}
        if kind == "image":
            record["payload_folder"] = payload_folder
            if required_resource:
                record["required_runtime_resource"] = True
            elif not with_images:
                record["image_sha256"] = after_hash
                record["reason"] = "actual image omitted in lightweight package; placeholder only"
        records.append(record)
    # Git excludes ignored paths from status, but make their exclusion visible in the review report.
    reported = {item.get("path") for item in excluded}
    skip_dirs = {".git", *(str(item).lower() for item in excludes)}
    ignored_candidates = []
    for current_dir, dirs, names in os.walk(root, followlinks=False):
        kept_dirs = []
        for name in dirs:
            candidate_dir = Path(current_dir) / name
            rel_dir = candidate_dir.relative_to(root).as_posix()
            if name.lower() == ".git" or candidate_dir.is_symlink():
                continue
            if name.lower() in skip_dirs:
                if rel_dir not in reported:
                    excluded.append({"path": rel_dir, "reason": "excluded build/dependency directory", "size": None})
                    reported.add(rel_dir)
                continue
            kept_dirs.append(name)
        dirs[:] = kept_dirs
        for name in names:
            candidate = Path(current_dir) / name
            if candidate.is_symlink() or not candidate.is_file():
                continue
            rel = candidate.relative_to(root).as_posix()
            if rel not in reported:
                ignored_candidates.append((rel, candidate.stat().st_size))
    if ignored_candidates:
        ignored = _ignored_paths(root, (rel for rel, _ in ignored_candidates))
        for rel, size in ignored_candidates:
            if rel in ignored:
                excluded.append({"path": rel, "reason": "ignored by Git", "size": size})
    if not source_version:
        try:
            source_version = __import__("subprocess").check_output(["git", "describe", "--tags", "--abbrev=0"],
                        cwd=str(root), stderr=__import__("subprocess").DEVNULL).decode("utf-8", "replace").strip()
        except Exception:
            source_version = ""
    manifest = {
        "format": "Repo Migrator Project Exchange Package", "format_version": FORMAT_VERSION,
        "project": {"name": project_name or root.name, "source_version": source_version or "unversioned",
                    "target_version": target_version or "unspecified", "source_path_name": root.name},
        "package": {"type": "with_images" if with_images else "lightweight", "created_at": datetime.now(timezone.utc).isoformat(),
                    "tag_suggestion": tag or None, "release_notes": release_notes},
        "tests": tests or {"status": "not_recorded", "results": []}, "files": records, "excluded": excluded,
        "report": {"changed_files": len(records), "excluded_files": len(excluded), "bytes_before_compression": total_source_bytes}
    }
    output = Path(output_path).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    content = {**files, **images}
    checksums = "".join(f"{sha256(data)}  {name}\n" for name, data in sorted(content.items()))
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", manifest_bytes)
        for name, data in content.items():
            zf.writestr(name, data)
        zf.writestr("checksums.sha256", checksums.encode("ascii"))
    final = output.stat().st_size
    return {"path": str(output), "manifest": manifest, "excluded": excluded, "size_before": total_source_bytes,
            "size_after": final, "savings_percent": round(max(0, (1 - final / total_source_bytes) * 100), 1) if total_source_bytes else 0}


def inspect_package(package_path):
    path = Path(package_path).expanduser().resolve()
    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Package contains duplicate ZIP entries")
        if len(names) > 20000 or sum(info.file_size for info in zf.infolist()) > MAX_PACKAGE_BYTES:
            raise ValueError("Package exceeds safe size or entry-count limits")
        for info in zf.infolist():
            name = _safe_path(info.filename)
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise ValueError("Symbolic link entry is not allowed: " + name)
            if info.file_size > MAX_ENTRY_BYTES:
                raise ValueError("Package contains an oversized entry")
        if "manifest.json" not in names or "checksums.sha256" not in names:
            raise ValueError("Package is missing its manifest or checksums")
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        if manifest.get("format") != "Repo Migrator Project Exchange Package" or manifest.get("format_version") != FORMAT_VERSION:
            raise ValueError("Unsupported package format/version")
        if not isinstance(manifest.get("package"), dict) or manifest["package"].get("type") not in {"lightweight", "with_images"}:
            raise ValueError("Invalid package type in manifest")
        checks = {}
        for line in zf.read("checksums.sha256").decode("ascii").splitlines():
            match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
            if not match:
                raise ValueError("Malformed checksum record")
            name = _safe_path(match.group(2))
            if name in checks:
                raise ValueError("Duplicate checksum entry")
            checks[name] = match.group(1)
        entries = set(names) - {"manifest.json", "checksums.sha256"}
        if entries != set(checks):
            raise ValueError("Package contents do not match checksums list")
        payload = {}
        for name, expected in checks.items():
            data = zf.read(name)
            if sha256(data) != expected:
                raise ValueError("Checksum mismatch: " + name)
            payload[name] = data
    # Bind each manifest record to its exact, checksummed payload entry.
    if not isinstance(manifest.get("files"), list):
        raise ValueError("Manifest files must be a list")
    seen_paths, referenced = set(), set()
    for record in manifest["files"]:
        rel = _safe_path(record.get("path"))
        if rel in seen_paths:
            raise ValueError("Manifest contains duplicate file records")
        seen_paths.add(rel)
        action = record.get("action")
        if action not in {"add", "update", "delete", "placeholder"}:
            raise ValueError("Unsupported file action")
        if action in {"add", "update"}:
            folder = record.get("payload_folder") or ("images" if record.get("type") == "image" else "files")
            if folder not in {"files", "images"}:
                raise ValueError("Invalid payload location in manifest")
            source = folder + "/" + rel
            if source not in payload or sha256(payload[source]) != record.get("sha256_after"):
                raise ValueError("Manifest does not match file payload: " + rel)
            referenced.add(source)
        elif action == "delete" and record.get("sha256_after") is not None:
            raise ValueError("Deletion record must not contain an after-checksum")
        elif action == "placeholder":
            marker = f"files/{rel}.placeholder.txt"
            if marker in payload:
                if payload[marker].decode("utf-8") != PLACEHOLDER_TEXT:
                    raise ValueError("Invalid placeholder content")
                referenced.add(marker)
            elif record.get("type") == "image" and manifest.get("package", {}).get("type") == "lightweight":
                raise ValueError("Lightweight image placeholder is missing: " + rel)
    if referenced != set(payload):
        raise ValueError("Package contains unreferenced payload files")
    return {"path": str(path), "manifest": manifest, "payload": payload}


def preview_import(package_path, repo_path):
    package = inspect_package(package_path)
    root = Path(repo_path).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("Target directory does not exist")
    rows = []
    for record in package["manifest"].get("files", []):
        rel, action = _safe_path(record["path"]), record["action"]
        if action == "placeholder":
            rows.append({"path": rel, "action": "placeholder", "decision": "ignored; local images are preserved"})
            continue
        _assert_no_symlink_path(root, rel)
        target = root.joinpath(*PurePosixPath(rel).parts)
        local = sha256(target.read_bytes()) if target.is_file() else None
        base = record.get("sha256_before")
        packaged = record.get("sha256_after")
        if action == "delete":
            status = "unchanged" if local is None else ("delete" if local == base else "conflict")
            rows.append({"path": rel, "action": "delete", "status": status, "local_sha256": local, "base_sha256": base,
                         "explicit_confirmation_required": True})
            continue
        if record.get("type") == "image" and package["manifest"].get("package", {}).get("type") != "with_images":
            rows.append({"path": rel, "action": action, "status": "unavailable", "decision": "image import requires With Images package and explicit approval", "image": True})
            continue
        source = record.get("payload_folder", "images" if record.get("type") == "image" else "files") + "/" + rel
        if source not in package["payload"]:
            rows.append({"path": rel, "action": "invalid", "status": "missing payload"})
            continue
        if local == packaged:
            status = "unchanged"
        elif local == base or (local is None and base is None):
            status = action
        else:
            status = "conflict"
        rows.append({"path": rel, "action": action, "status": status, "local_sha256": local, "base_sha256": base,
                     "package_sha256": packaged, "image": record.get("type") == "image"})
    return {"manifest": package["manifest"], "changes": rows, "summary": {k: sum(r.get("status") == k for r in rows)
            for k in ("add", "update", "delete", "conflict", "placeholder", "unavailable", "unchanged")}}


def apply_import(package_path, repo_path, *, include_images=False, approved_deletes=(), approved_conflicts=()):
    package = inspect_package(package_path)
    root = Path(repo_path).expanduser().resolve()
    preview = preview_import(package_path, root)
    # Re-check immediately before writing. Conflicts are never overwritten unless explicitly approved.
    conflict_ok = set(approved_conflicts)
    delete_ok = set(approved_deletes)
    writes, deletes, delete_expected = [], [], {}
    for row in preview["changes"]:
        status, rel, action = row.get("status"), row["path"], row.get("action")
        if action == "delete":
            if status == "delete" and rel in delete_ok:
                deletes.append(rel)
                delete_expected[rel] = row.get("local_sha256")
            elif status == "conflict" and rel in delete_ok and rel in conflict_ok:
                deletes.append(rel)
                delete_expected[rel] = row.get("local_sha256")
        elif status in ("add", "update"):
            writes.append((rel, row))
        elif status == "conflict" and rel in conflict_ok:
            writes.append((rel, row))
    skipped = [row["path"] for row in preview["changes"] if row.get("status") == "conflict" and row["path"] not in conflict_ok]
    payload = package["payload"]
    changes = []
    for rel, row in writes:
        if row.get("image") and not include_images:
            continue
        source = ("images/" if row.get("image") else "files/") + rel
        data = payload[source]
        _assert_no_symlink_path(root, rel)
        destination = root.joinpath(*PurePosixPath(rel).parts)
        changes.append((rel, destination, data, row.get("local_sha256")))
    for rel in deletes:
        _assert_no_symlink_path(root, rel)
        destination = root.joinpath(*PurePosixPath(rel).parts)
    # All target paths validated before mutation. Write a recovery ZIP first.
    changed_paths = [dest for _, dest, _, _ in changes] + [root.joinpath(*PurePosixPath(p).parts) for p in deletes]
    post_state = {rel: sha256(data) for rel, _dest, data, _expected in changes}
    post_state.update({rel: None for rel in deletes})
    backup_fd, backup_name = tempfile.mkstemp(prefix=root.name + ".rmpatch-rollback-", suffix=".zip", dir=str(root.parent))
    os.close(backup_fd)
    backup = Path(backup_name)
    with zipfile.ZipFile(backup, "w", zipfile.ZIP_DEFLATED) as zf:
        for dest in changed_paths:
            if dest.is_file() and not dest.is_symlink():
                zf.writestr("files/" + dest.relative_to(root).as_posix(), dest.read_bytes())
            else:
                zf.writestr("absent/" + dest.relative_to(root).as_posix(), b"")
        zf.writestr("rollback.json", json.dumps(post_state, ensure_ascii=False, indent=2).encode("utf-8"))
    applied = []
    try:
        for rel, dest, data, expected_local in changes:
            current_hash = sha256(dest.read_bytes()) if dest.is_file() else None
            if current_hash != expected_local:
                raise ValueError("Local file changed after review; refusing to overwrite: " + rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(prefix=".rmpatch-", suffix=".tmp", dir=str(dest.parent))
            os.close(fd)
            temp = Path(temp_name)
            try:
                temp.write_bytes(data)
                os.replace(temp, dest)
            finally:
                try:
                    temp.unlink()
                except FileNotFoundError:
                    pass
            applied.append(rel)
        for rel in deletes:
            target = root.joinpath(*PurePosixPath(rel).parts)
            current_hash = sha256(target.read_bytes()) if target.is_file() else None
            if current_hash != delete_expected[rel]:
                raise ValueError("Local file changed after review; refusing to delete: " + rel)
            if target.is_file():
                target.unlink()
                applied.append(rel)
    except Exception:
        _restore_backup(backup, root, validate=False, only_paths=set(applied))
        raise
    diff = ""
    try:
        diff = run_git(["status", "--short"], cwd=root, quiet=True)
    except GitError:
        pass
    return {"applied": applied, "skipped_conflicts": skipped, "backup": str(backup), "git_status": diff,
            "note": "No commit, push, tag, or release was created."}


def _restore_backup(backup_path, root, *, validate=True, only_paths=None):
    with zipfile.ZipFile(backup_path, "r") as zf:
        names = zf.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Recovery archive contains duplicate entries")
        if "rollback.json" not in names:
            if validate:
                raise ValueError("Recovery archive has no post-apply state for safe rollback")
            expected = {}
        else:
            expected = json.loads(zf.read("rollback.json").decode("utf-8"))
        originals = {}
        for name in names:
            if name == "rollback.json":
                continue
            if not (name.startswith("files/") or name.startswith("absent/")):
                raise ValueError("Unexpected recovery archive entry")
            rel = _safe_path(name.split("/", 1)[1])
            _assert_no_symlink_path(root, rel)
            target = root.joinpath(*PurePosixPath(rel).parts)
            originals[rel] = (name.startswith("files/"), zf.read(name) if name.startswith("files/") else b"")
        if validate:
            if set(expected) != set(originals):
                raise ValueError("Recovery archive state is incomplete")
            for rel, expected_hash in expected.items():
                _safe_path(rel)
                target = root.joinpath(*PurePosixPath(rel).parts)
                current_hash = sha256(target.read_bytes()) if target.is_file() else None
                if current_hash != expected_hash:
                    raise ValueError("Rollback conflict: local file changed after import: " + rel)
        for rel, (was_present, data) in originals.items():
            if only_paths is not None and rel not in only_paths:
                continue
            target = root.joinpath(*PurePosixPath(rel).parts)
            _assert_no_symlink_path(root, rel)
            if was_present:
                target.parent.mkdir(parents=True, exist_ok=True)
                fd, temp_name = tempfile.mkstemp(prefix=".rmpatch-rollback-", dir=str(target.parent))
                os.close(fd)
                temp = Path(temp_name)
                try:
                    temp.write_bytes(data)
                    os.replace(temp, target)
                finally:
                    try:
                        temp.unlink()
                    except FileNotFoundError:
                        pass
            elif target.is_file():
                target.unlink()
    return {"ok": True, "restored": str(root)}


def rollback(backup_path, repo_path):
    root, backup = Path(repo_path).expanduser().resolve(), Path(backup_path).expanduser().resolve()
    return _restore_backup(backup, root, validate=True)


# End developer signature: Yusuf Al-Hamzi (email not supplied)
