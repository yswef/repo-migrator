# Developer: Yusuf Al-Hamzi (email not supplied)
"""Deterministic repository-quality scoring shared by local and GitHub scans."""
from datetime import datetime, timezone
import re


_SEMVER = re.compile(
    r"^[vV]?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)


def is_semver_tag(name):
    """Return whether a Git tag follows the common MAJOR.MINOR.PATCH SemVer shape."""
    return bool(_SEMVER.fullmatch(str(name or "").strip()))


def _check(key, weight, status, detail=None):
    if status not in ("pass", "warning", "fail", "unknown", "info"):
        raise ValueError("Invalid quality check status: %s" % status)
    if status == "pass":
        points = weight
    elif status == "warning":
        points = weight // 2
    elif status in ("unknown", "info"):
        points = None
    else:
        points = 0
    return {"key": key, "weight": weight, "status": status, "points": points,
            "detail": "" if detail is None else str(detail)}


def _presence(key, weight, present, detail=""):
    if present is None:
        return _check(key, weight, "unknown", detail)
    return _check(key, weight, "pass" if present else "fail", detail)


def _tag_check(tags, weight):
    if tags is None:
        return _check("version_tags", weight, "unknown")
    tags = [str(tag.get("name", "")) if isinstance(tag, dict) else str(tag) for tag in tags]
    matching = [tag for tag in tags if is_semver_tag(tag)]
    detail = "%d/%d" % (len(matching), len(tags))
    if not tags:
        return _check("version_tags", weight, "fail", detail)
    if matching:
        return _check("version_tags", weight, "pass", detail)
    return _check("version_tags", weight, "warning", detail)


def _maintenance_check(pushed_at, archived, weight):
    if archived:
        return _check("maintenance", weight, "info", "archived")
    if not pushed_at:
        return _check("maintenance", weight, "unknown")
    try:
        value = datetime.fromisoformat(str(pushed_at).replace("Z", "+00:00"))
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        age_days = max(0, (datetime.now(timezone.utc) - value.astimezone(timezone.utc)).days)
    except (TypeError, ValueError, OverflowError):
        return _check("maintenance", weight, "unknown")
    status = "pass" if age_days <= 365 else "warning" if age_days <= 730 else "fail"
    return _check("maintenance", weight, status, "%d d" % age_days)


def _branch_check(branch_count, weight, warning_at, fail_at):
    if branch_count is None:
        return _check("branch_hygiene", weight, "unknown")
    try:
        count = max(0, int(branch_count))
    except (TypeError, ValueError):
        return _check("branch_hygiene", weight, "unknown")
    status = "pass" if count <= warning_at else "warning" if count <= fail_at else "fail"
    return _check("branch_hygiene", weight, status, count)


def _report(source, name, checks, url=""):
    available = sum(c["weight"] for c in checks if c["points"] is not None)
    earned = sum(c["points"] for c in checks if c["points"] is not None)
    score = round(100 * earned / available) if available else 0
    counts = {status: sum(1 for c in checks if c["status"] == status)
              for status in ("pass", "warning", "fail", "unknown", "info")}
    return {
        "source": source,
        "name": name,
        "url": url,
        "score": score,
        "coverage": available,
        "checks": checks,
        "summary": counts,
    }


def local_report(name, facts):
    """Score local repository facts. Weights total 100 when all checks are available."""
    checks = [
        _presence("readme", 18, facts.get("readme"), facts.get("readme_path", "")),
        _presence("license", 12, facts.get("license"), facts.get("license_path", "")),
        _presence("gitignore", 10, facts.get("gitignore"), ".gitignore" if facts.get("gitignore") else ""),
        _presence("tests", 12, facts.get("tests"), facts.get("tests_path", "")),
        _presence("ci", 10, facts.get("ci"), facts.get("ci_path", "")),
        _tag_check(facts.get("tags"), 18),
        _maintenance_check(facts.get("pushed_at"), False, 10),
        _branch_check(facts.get("branch_count"), 5, warning_at=12, fail_at=30),
        _presence("security", 5, facts.get("security"), facts.get("security_path", "")),
    ]
    return _report("local", name, checks)


def github_report(repo, facts):
    """Score GitHub repository metadata, versioning, documentation, and maintenance."""
    repo = repo or {}
    facts = facts or {}
    license_present = facts.get("license")
    if license_present is None and repo.get("license") is not None:
        license_present = True
    checks = [
        _presence("readme", 13, facts.get("readme"), facts.get("readme_path", "")),
        _presence("license", 10, license_present, facts.get("license_path", "")),
        _presence("gitignore", 7, facts.get("gitignore"), ".gitignore" if facts.get("gitignore") else ""),
        _presence("tests", 10, facts.get("tests"), facts.get("tests_path", "")),
        _presence("ci", 10, facts.get("ci"), facts.get("ci_path", "")),
        _tag_check(facts.get("tags"), 14),
        _presence("releases", 5, None if facts.get("releases") is None else bool(facts.get("releases")),
                  len(facts.get("releases") or []) if facts.get("releases") is not None else ""),
        _maintenance_check(repo.get("pushed_at"), bool(repo.get("archived")), 9),
        _presence("description", 5, bool(repo.get("description"))),
        _presence("topics", 5, bool(repo.get("topics"))),
        _presence("homepage", 3, bool(repo.get("homepage"))),
        _branch_check(facts.get("branch_count"), 4, warning_at=20, fail_at=50),
        _presence("security", 5, facts.get("security"), facts.get("security_path", "")),
    ]
    return _report("github", repo.get("full_name") or repo.get("name") or "Repository", checks,
                   repo.get("html_url") or "")
# End developer signature: Yusuf Al-Hamzi (email not supplied)
