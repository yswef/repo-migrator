# Developer: Yusuf Al-Hamzi (email not supplied)
"""Verify MAP file order and payload hashes; this does not install or activate the app."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path


def verify(root: Path, archive_path: Path | None = None):
    root = root.resolve()
    map_path = root / "MOTHER_PANEL_MAP.json"
    handoff = root / "MOTHER_PANEL_HANDOFF.md"
    if not map_path.is_file() or not handoff.is_file():
        raise RuntimeError("MAP or required Mother Panel handoff is missing")
    mapping = json.loads(map_path.read_text(encoding="utf-8"))
    entries = mapping.get("install_order")
    if not isinstance(entries, list) or not entries:
        raise RuntimeError("MAP install_order is missing or empty")
    seen = set()
    for position, item in enumerate(entries, 1):
        rel = item.get("path", "")
        if not rel or Path(rel).is_absolute() or ".." in Path(rel).parts or "\\" in rel:
            raise RuntimeError(f"Unsafe MAP path at position {position}: {rel!r}")
        if rel in seen:
            raise RuntimeError(f"Duplicate MAP path: {rel}")
        seen.add(rel)
        if item.get("order") != position:
            raise RuntimeError(f"Incorrect file ordering for {rel}; expected order {position}")
        file_path = root / rel
        if not file_path.is_file():
            raise RuntimeError(f"Missing install file at position {position}: {rel}")
        expected = item.get("sha256")
        if item.get("self_reference"):
            if rel != "MOTHER_PANEL_MAP.json" or expected is not None:
                raise RuntimeError("Invalid MAP self-reference entry")
            continue
        actual = hashlib.sha256(file_path.read_bytes()).hexdigest()
        if not expected or actual != expected:
            raise RuntimeError(f"SHA-256 mismatch: {rel}")
    archive_checked = False
    selected_archive = archive_path or (root / mapping.get("archive", ""))
    if selected_archive and Path(selected_archive).is_file():
        expected_order = [item["path"] for item in entries]
        with zipfile.ZipFile(selected_archive, "r") as archive:
            actual_order = archive.namelist()
        if actual_order != expected_order:
            raise RuntimeError("ZIP entry order/content does not match MAP install_order")
        archive_checked = True
    if not mapping.get("verify", {}).get("requires_handoff_review"):
        raise RuntimeError("MAP must block completion until Mother Panel handoff review")
    return {"verified_files": len(entries), "archive_order_verified": archive_checked, "installation_complete": False,
            "state": "package_verified_only_handoff_and_parent_installation_pending"}


if __name__ == "__main__":
    try:
        root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
        archive = Path(sys.argv[2]) if len(sys.argv) > 2 else None
        result = verify(root, archive)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception as exc:
        print(f"VERIFY FAILED: {exc}", file=sys.stderr)
        raise SystemExit(1)

# End developer signature: Yusuf Al-Hamzi (email not supplied)
