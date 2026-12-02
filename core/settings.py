# Developer: Yusuf Al-Hamzi (email not supplied)
"""Persistent, non-sensitive settings and run history (the GitHub token is never saved)."""
import json
from pathlib import Path

APP_DIR = Path.home() / ".repo-migrator"
SETTINGS_FILE = APP_DIR / "settings.json"
SENSITIVE = {"token"}


def load_settings():
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(data):
    APP_DIR.mkdir(parents=True, exist_ok=True)
    clean = {k: v for k, v in (data or {}).items() if k not in SENSITIVE}
    SETTINGS_FILE.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")


def list_reports(limit=20):
    folder = APP_DIR / "reports"
    if not folder.is_dir():
        return []
    files = sorted(folder.glob("report_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    rows = []
    for f in files:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            rows.append({"file": str(f), "date": d.get("date"), "source": d.get("source"),
                         "target": d.get("target"), "dry_run": d.get("dry_run")})
        except (OSError, ValueError):
            continue
    return rows
# End developer signature: Yusuf Al-Hamzi (email not supplied)
