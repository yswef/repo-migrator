# Developer: Yusuf Al-Hamzi (email not supplied)
"""Build the source-only Mother Panel handoff ZIP and ordered SHA-256 install map."""
import hashlib
import json
import re
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZIP_PATH = ROOT / "mother_panel_delivery.zip"
EXTRA = [
    "CHANGELOG.md", "MOTHER_PANEL_HANDOFF.md", "MOTHER_PANEL_MAP.json",
    "mother_panel/APP_METADATA.json", "core/mother_panel.py", "core/php_dashboard.py", "core/project_exchange.py",
    "tests/test_project_exchange.py", "tests/test_mother_panel.py", "tools/verify_mother_panel_package.py",
    "tools/build_mother_panel_delivery.py",
]


def _install_key(rel):
    if rel == "MOTHER_PANEL_MAP.json": return (0, rel)
    if rel == "mother_panel/APP_METADATA.json": return (1, rel)
    if rel in {"README.md", "CHANGELOG.md", "MOTHER_PANEL_HANDOFF.md"}: return (2, rel)
    if rel == "requirements.txt": return (3, rel)
    if rel.startswith("assets/"): return (4, rel)
    if rel.startswith("ui/"): return (5, rel)
    if rel.startswith("core/"): return (6, rel)
    if rel in {"migrator.py", "app.py"}: return (7, "0" if rel == "migrator.py" else "1")
    if rel.startswith("tests/"): return (8, rel)
    if rel.startswith("tools/"): return (9, rel)
    if rel.startswith(".github/"): return (10, rel)
    if rel in {"build.bat", "run.bat", "diagnose_build_env.bat", "installer.iss"}: return (11, rel)
    if rel.startswith("artifacts/"): return (12, rel)
    return (13, rel)


def files_for_delivery():
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).split(b"\0")
    paths = {p.decode("utf-8", "surrogateescape") for p in tracked if p}
    paths.update(EXTRA)
    excluded_names = {".git", ".venv", "venv", "node_modules", "dist", "build", "__pycache__", "artifacts"}
    output = []
    for rel in sorted(paths, key=_install_key):
        path = ROOT / rel
        # The generated archive is tracked for delivery, but must never be packed into itself.
        if rel == ZIP_PATH.name:
            continue
        if not path.is_file() or any(part in excluded_names for part in Path(rel).parts):
            continue
        lower_name = path.name.lower()
        if (lower_name == ".env" or lower_name.startswith(".env.") or lower_name.startswith("id_") or
                lower_name in {"credentials.json", "token.json", "authorized_keys", "known_hosts"} or
                path.suffix.lower() in {".pem", ".key", ".p12", ".pfx"} or
                any(part.lower() in {".ssh", ".aws", ".gnupg"} for part in Path(rel).parts)):
            raise RuntimeError("Refusing to package a credential-like filename: " + rel)
        output.append((rel.replace("\\", "/"), path))
    return output


def build():
    version_text = (ROOT / "core/__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', version_text, re.M)
    if not match:
        raise RuntimeError("Unable to read application version")
    version = match.group(1)
    metadata = json.loads((ROOT / "mother_panel/APP_METADATA.json").read_text(encoding="utf-8"))
    if metadata.get("version") != version:
        raise RuntimeError("APP_METADATA.json version does not match the application source")
    payload = files_for_delivery()
    order = [{"order": 1, "path": "MOTHER_PANEL_MAP.json", "target": "MOTHER_PANEL_MAP.json",
              "sha256": None, "self_reference": True}]
    for rel, path in payload:
        if rel == "MOTHER_PANEL_MAP.json":
            continue
        order.append({"order": len(order) + 1, "path": rel, "target": rel,
                      "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    mapping = {
        "map_version": 1,
        "application": {"name": "Repo Migrator", "app_id": 14, "type": "desktop", "version": version},
        "archive": "mother_panel_delivery.zip",
        "layout": "ZIP entries are relative to the installation root; extract paths without flattening or reordering.",
        "install_mode": "source handoff; no Mother Panel database row, PHP project, token, or installer is created by this archive",
        "install_order": order,
        "verify": {"command": "python tools/verify_mother_panel_package.py . mother_panel_delivery.zip",
                   "must_pass": True, "requires_handoff_review": True,
                   "completion_allowed": False,
                   "note": "File/hash/order verification is not Mother Panel installation or API verification."},
        "secrets_policy": "No raw credentials are included. The parent must supply a reviewed token-provider contract.",
        "map_hash_note": "MOTHER_PANEL_MAP.json is intentionally excluded from its own hash list to avoid a recursive checksum; verify the map structurally and preserve it as a required handoff file."
    }
    map_path = ROOT / "MOTHER_PANEL_MAP.json"
    map_path.write_text(json.dumps(mapping, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # Refresh MAP's hash inventory if file changes occurred after initial collection.
    payload = files_for_delivery()
    order = [{"order": 1, "path": "MOTHER_PANEL_MAP.json", "target": "MOTHER_PANEL_MAP.json",
              "sha256": None, "self_reference": True}]
    for rel, path in payload:
        if rel == "MOTHER_PANEL_MAP.json":
            continue
        order.append({"order": len(order) + 1, "path": rel, "target": rel,
                      "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    mapping["install_order"] = order
    map_path.write_text(json.dumps(mapping, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    payload = files_for_delivery()
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for rel, path in payload:
            archive.write(path, rel)
    return len(payload), ZIP_PATH


if __name__ == "__main__":
    count, output = build()
    print(f"Built source handoff ZIP: {output} ({count} files)")

# End developer signature: Yusuf Al-Hamzi (email not supplied)
