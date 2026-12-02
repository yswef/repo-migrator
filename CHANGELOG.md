# Changelog

## Unreleased (based on 2.4.0)

### Added
- Updated the Windows GitHub Actions workflow so a matching pushed version tag builds the Setup.exe and Mother Panel ZIP, verifies the MAP, bundles both into a combined release ZIP, and publishes the assets as a GitHub Release; manual runs only publish workflow artifacts.
- Made Inno Setup versioning and `build.bat` output names follow the validated application version.
- Added an app-scoped Mother Panel Admin status tab and app metadata for Repo Migrator (`app_id=14`), without fabricated sibling-app cards or usage counts.
- Added an HTTPS/JSON-only Mother Panel API transport boundary with a route allowlist, strict app scope, request IDs, parent-injected transient token provider, admin-session requirement for control calls, and no database/token persistence. Production requests remain disabled until the contract is supplied.
- Added `MOTHER_PANEL_MAP.json`, a source-only delivery ZIP builder, SHA-256/order verifier, and `MOTHER_PANEL_HANDOFF.md` with missing requirements and parent-side verification gates.
- Added developer-name signatures to source files; the developer email remains explicitly missing rather than inferred.
- Added Repo Migrator Project Exchange Package (`.rmpatch`) format v1 with a documented ZIP layout, JSON manifest, SHA-256 inventory, image/no-image modes, suggested per-file commit messages, and excluded-file reporting.
- Added packaging for the complete tracked working tree plus untracked non-ignored files; common build/dependency directories, Git-ignored files, video, likely credentials and SSH/private-key files are excluded by default.
- Added lightweight image placeholders under `files/<original-path>.placeholder.txt` and actual-image storage under `images/` for With Images packages.
- Added package validation/import preview with archive path and symlink checks, checksum verification, manifest-to-payload binding, content-hash conflict detection, opt-in image import, explicit deletion approval, pre-apply rollback ZIP, post-import Git status, and rollback API.
- Added visible Compress, Compress with Images and Import actions on local repository cards, plus a right-click repository action prompt.
- Added an isolated inactive PHP dashboard integration boundary that waits for the project owner's contract instead of inventing an API.
- Added automated Project Exchange tests covering Unicode paths, lightweight and image packages, secret/ignored/video exclusions, conflict handling, rollback, checksum tampering and Zip Slip.

### Retained
- Existing analysis, cleanup, rewrite, backups, dry run, migration, GitHub audit/lockdown, dashboard, search/filter/sort, quality, tags/topics, local commit history/diff, Arabic/English UI, keyring token storage and Windows installer sources.

### Deferred / not claimed in this increment
- Full Changes Manager, branch/history rewriting and conflict-resolution UI, remote Smart Sync, GitHub Issues/PR/Actions and administrative managers, security/vulnerability scanner, analytics, templates, multi-account/SSH/LFS/submodule/worktree/hooks/aliases, and PHP synchronization pending its required API/authentication specification.
- Native Windows EXE/Setup build and install/uninstall test: not run in this Linux environment. GitHub Actions remains the configured Windows build path.
- Browser UI smoke test: not run because the Python Playwright package is not installed in the environment. JavaScript syntax checks passed.
