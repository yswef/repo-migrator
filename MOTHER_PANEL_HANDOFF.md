# Mother Panel handoff — Repo Migrator

**Audience:** the Mother Panel implementation model / developer.

**Application:** Repo Migrator · desktop · `app_id = boards.id = 14` · source release `2.4.0`.

**Developer:** يوسف الحمزي (Yusuf Al-Hamzi). **Developer email was not supplied.**
**Handoff state: BLOCKED / NOT INSTALLED.** Do not register this app in the Mother Panel, enable production login, or announce installation completion from this package alone.

## 1. Changes in this delivery, file by file

- `core/mother_panel.py` — new isolated JSON-only API v1 transport boundary. It pins `app_id=14`, allows only the route names provided in the request, adds a unique `X-Request-ID`, requires HTTPS, refuses redirects and HTML responses, performs no database access, stores no token, requires an admin session for control calls, and requires a parent-supplied token-provider callback. It refuses the `github_token` control operation so a central GitHub token cannot be returned to the desktop client. No network request is made by the current app through this boundary.
- `mother_panel/APP_METADATA.json` — app catalogue metadata, desktop type, existing icon paths, tags/search terms, version, proposed (not created) tag, and explicit missing integration values. No sample users, statistics, releases, app registration, or credentials are included.
- `MOTHER_PANEL_MAP.json` — ordered package file map, hashes, verification entry point and an explicit completion gate.
- `tools/verify_mother_panel_package.py` — verifies map path safety, order, file presence and SHA-256. It reports **package verified only**; it cannot install, reach the Mother Panel or confirm server-side configuration.
- `MOTHER_PANEL_HANDOFF.md` — this integration contract, gaps, requested requirements and verification record.
- `README.md` — documents the application, Mother Panel block/handoff state, and tag-driven release assets.
- `.github/workflows/windows-installer.yml` — on an exact matching `v<source-version>` tag, builds the source handoff ZIP, verifies the MAP, builds the Windows installer and combined release ZIP, uploads artifacts, then publishes a GitHub Release with `gh`. Manual runs build artifacts without publishing a Release. No tag is created automatically.
- `build.bat` and `installer.iss` — accept the validated `APP_VERSION` to build a version-named Setup.exe while retaining the 2.4.0 local default.
- `CHANGELOG.md` — records implemented and deferred work.
- `app.py`, `ui/index.html`, `ui/app.js`, `ui/i18n.js`, `ui/style.css` — expose Mother Panel readiness and an Arabic/English app-scoped Admin Status tab without sample counts, alongside the `.rmpatch` package UI. Current GitHub-dependent workflows remain unchanged until a reviewed server proxy is available.
- `core/project_exchange.py` — previous delivery's isolated `.rmpatch` implementation; not a Mother Panel API or database client.
- `core/php_dashboard.py` — reports the missing PHP Mother Panel URL/schema/token-provider contract without attempting a connection.
- `tests/test_project_exchange.py` — previous delivery's package/import safety tests.
- `tests/test_mother_panel.py` — mocked transport tests for app scoping, JSON-only responses, request IDs, route allowlisting, HTTPS, and absent token-provider behavior; no service credentials/network are used.
- `artifacts/RepoMigrator-2.4.0-project-exchange.rmpatch` — a separate Project Exchange artifact, not the Mother Panel delivery ZIP and not an installable desktop executable.

**No files were deleted.** Developer-name comments were also added at the beginning/end of existing source files (email intentionally omitted because it was not supplied): `diagnose_build_env.bat`, `migrator.py`, `run.bat`, `core/__init__.py`, `core/analyzer.py`, `core/credentials.py`, `core/github_api.py`, `core/gitutil.py`, `core/patterns.py`, `core/pipeline.py`, `core/repository_manager.py`, `core/repository_quality.py`, `core/rewriter.py`, `core/settings.py`, `tests/make_fixture.py`, `tests/test_core.py`, `tests/test_credentials.py`, `tests/test_repository_manager.py`, `tests/ui_smoke.py`, and `ui/icon.svg`. Other modified source files have their functional edits and signatures. Requirements and binary ICO were not altered. The existing GitHub PAT login and direct GitHub actions are still present and remain a known policy mismatch; they are not compliant with central-token requirements.

## 2. API paths and fields

The developer supplied the route names below, but did **not** supply the production base URL, exact methods, request/response JSON schemas, error formats, pagination rules, token bootstrap, sync merge semantics, or audit schema. Therefore this package does not issue speculative requests. `core/mother_panel.py` declares the route allowlist and app scope; actual requests remain disabled until the parent contract is supplied and tested.

| Capability | Declared route | Required app scope / headers | Contract state |
|---|---|---|---|
| App status, settings, updates, siblings | `/api/v1/status` | `app_id=14`, `X-App-Token`, `X-Request-ID` | Route supplied; JSON fields pending |
| Register / login / session / logout | `/api/v1/auth/register`, `/api/v1/auth/login`, `/api/v1/auth/session`, `/api/v1/auth/logout` | `app_id=14`; app and session token headers as contract requires | Exact methods, input fields, password policy and session response pending |
| Sync push/pull, version/conflict detection | `/api/v1/sync` | `app_id=14`, session and app auth as contract requires | Sync envelope/version/merge/conflict rules pending |
| Full/sub updates and minimum version | `/api/v1/releases/check` | `app_id=14` | Platform/package format, `min_version`, `permissions_changed`, download authorization pending |
| Content packs | `/api/v1/content` | `app_id=14` | Query, payload and version contract pending |
| License verify / activate | `/api/v1/licenses/verify`, `/api/v1/licenses/activate` | `app_id=14` | License lifecycle and paid-product policy pending |
| Telemetry / download / rating / metrics | `/api/v1/telemetry` | `app_id=14` | Consent, event names, retention and payload fields pending |
| Admin control | `/api/v1/control?op=overview|users|devices|releases|settings|requirements|github_token` | `app_id=14`, `X-App-Token`, and `X-Session-Token` for an authorized app admin | Operation names supplied; response fields/permissions pending |

The client sends `app_id=14` in every request query and in JSON bodies when present, rejects caller-supplied mismatched `app_id`, and attaches a UUID `X-Request-ID`. The parent must confirm this request-ID header name and persist it to both `audit_log` and `sync_log`; the client cannot itself guarantee server-side audit insertion. Responses must be JSON (`application/json` or `+json`); HTML is rejected.

`control?op=github_token` must be implemented and authorized **only by the Mother Panel** after checking an unexpired `X-Session-Token` whose `app_users.is_admin=1`, plus the app token and app scope. The raw GitHub token must never be returned to this desktop application. GitHub actions must be proxied and executed server-side. The current local GitHub/GitHub API code does not satisfy that requirement yet.

## 3. Database and app scope

- This delivery opens **no database connection** and creates or migrates **no tables**.
- No table is added by this package.
- Mother Panel operations must use only shared tables already owned by the parent, always scoped by `app_id=14`: `apps`, `app_users` (`UNIQUE(app_id,email)` and `is_admin`), `app_sessions`, `devices` (`UNIQUE(app_id,device_uid)`), `releases`, `content_packs`, `app_settings_kv`, `asset_sources`, `app_requirements`, `sync_log`, and existing `audit_log` as appropriate.
- Do not create a per-app `users` table or duplicate any shared table. App reviews must use the unified app-review/comments facility chosen by the Mother Panel; do not create a Repo Migrator review table.
- The parent must define which existing table stores each of downloads, licenses, ratings, app settings, sibling-app relationships and board-card statistics. No schema was inferred here.

## 4. Permissions and token policy

- **No permission/schema changes are made by this package.** No raw app token, GitHub token, session token, password, or hosting credential is included in source, ZIP, settings or logs.
- Mother Panel `X-App-Token` provider: **missing**. It must be injected from a reviewed parent-owned mechanism; do not put a token in code, `settings.json`, an installer, environment file committed to Git, or this handoff.
- GitHub central token: only developer-owned in the Mother Panel. Keep it server-side and proxy all GitHub operations. The parent should scope permissions to required repository operations; repo/content write, workflow (only if workflow operations are enabled), and administration/topic permissions (only if those APIs are enabled) must be reviewed. `delete_repo` is high impact and should not be enabled by default.
- Normal app users must never receive the GitHub token or admin control session. User accounts are isolated by `app_id`; same email may register separately per app.
- The existing 2.4.0 application still has its legacy GitHub PAT sign-in and direct GitHub calls. This is **not compliant** with the requested central-token model. Do not enable central-admin GitHub actions until the server-side proxy and authorization checks are implemented and verified.

## 5. Missing requirements — record these in the Mother Panel Requirements tab

The icon resources already present in the repository are `assets/repo-migrator.ico` and `ui/icon.svg`. No audio or video is required for this desktop application. Do not invent a developer email, production URL, API token, account, usage statistic, license, rating or sibling-app record.

```json
{
  "requirements": [
    {
      "category": "api",
      "title": "Mother Panel production HTTPS base URL and API v1 contract",
      "source": "Application developer / Mother Panel owner",
      "source_url": "",
      "priority": "critical",
      "status": "missing",
      "notes": "Supply exact methods, request/response JSON schemas, errors, pagination, CORS/network policy if applicable, status and control response fields, sync conflict/version semantics, releases full/sub and min_version semantics, telemetry consent/schema, and req_id audit behavior. No request was guessed."
    },
    {
      "category": "api",
      "title": "Secure app-token and session-token delivery contract",
      "source": "Mother Panel owner / hosting administrator",
      "source_url": "",
      "priority": "critical",
      "status": "missing",
      "notes": "Define a parent-owned mechanism for X-App-Token that does not embed or persist a raw token in the desktop app, and define session expiry/renewal/revocation and X-Session-Token handling. Never provide GitHub token material to the client."
    },
    {
      "category": "info",
      "title": "Developer contact email",
      "source": "يوسف الحمزي",
      "source_url": "",
      "priority": "high",
      "status": "missing",
      "notes": "The prompt contains a placeholder for the email but no address. Supply the correct public contact email; it was not inferred."
    },
    {
      "category": "api",
      "title": "Central GitHub server-side proxy and app-admin policy",
      "source": "Mother Panel owner / application developer",
      "source_url": "",
      "priority": "critical",
      "status": "missing",
      "notes": "Specify supported GitHub operations and implement server-side execution. Require app_id=14, app token, valid admin session and app_users.is_admin=1 for admin-only control. Normal users must never obtain the central GitHub token."
    },
    {
      "category": "data",
      "title": "Shared-table ownership map and app statistics/reviews/sibling-app schemas",
      "source": "Mother Panel database owner",
      "source_url": "",
      "priority": "high",
      "status": "missing",
      "notes": "Identify existing tables/fields for downloads, licenses, ratings, unified app reviews, app-scoped stats, settings, requirements, sibling-app cards and app_files. Confirm app_id constraints and audit/sync log fields. No table is created by this delivery."
    },
    {
      "category": "api",
      "title": "License and release authorization contract",
      "source": "Mother Panel owner / product owner",
      "source_url": "",
      "priority": "high",
      "status": "missing",
      "notes": "Define license activation/verification, paid/free behavior, release signatures/checksums, full desktop update delivery, sub-update payload format, permissions_changed handling and min_version enforcement."
    },
    {
      "category": "data",
      "title": "Sibling applications and production statistics feed for app_id 14",
      "source": "Mother Panel owner",
      "source_url": "",
      "priority": "medium",
      "status": "missing",
      "notes": "Provide actual sibling-app records and authorized counts for users, downloads, licenses and ratings. The current UI must show unavailable, not fabricated zero/sample values, until these are returned by the API."
    }
  ],
  "settings": {
    "app_id": 14,
    "app_type": "desktop",
    "online_login_required": true,
    "cross_device_sync_required": true,
    "mother_panel_api_base_url": null,
    "mother_panel_api_prefix": "/api/v1/",
    "mother_panel_enabled": false,
    "github_integration_enabled": false,
    "github_token_source": "Mother Panel server only",
    "local_offline_mode": false,
    "min_version": null,
    "sibling_apps": [],
    "statistics": null
  }
}
```

Audio/video requirements: not needed for this desktop app. Icon: provided (paths above). Fonts: system/UI defaults currently used; no custom font requested. Additional screenshots/marketing artwork: missing but non-blocking unless required by the Mother Panel card design. Hosting credentials, app token, GitHub token and any passwords are intentionally not requested in chat or included in the package; configure them only through the developer-owned Mother Panel mechanism.

## 6. Installation map and Verify gate

The source handoff archive is `mother_panel_delivery.zip`; it contains this handoff, app metadata, the ordered `MOTHER_PANEL_MAP.json`, verifier, existing app sources/assets/tests, and no `.git` directory or raw credentials.

1. Unpack the delivery ZIP into a clean staging directory; preserve the paths and `install_order` from `MOTHER_PANEL_MAP.json`.
2. Run `python tools/verify_mother_panel_package.py <staging-directory> <mother_panel_delivery.zip>` before copying/installing anything. It checks every ordered file, SHA-256, ZIP entry order/content and the handoff gate. Expected result is `installation_complete: false` because parent API setup is pending.
3. Review this handoff, map, requirements JSON and `mother_panel/APP_METADATA.json`; record the review result in the Mother Panel.
4. Create/enable the `apps`/board record only through the Mother Panel's normal ZIP intake workflow. This package does not seed/register an app or database row.
5. Configure API URL, schemas, credentials and app-scoped settings in the parent. Verify all routes and authorization/audit behavior in a test environment first.
6. Build and test the Windows executable/installer using the Windows workflow; verify install, launch, icon, shortcuts and uninstall on Windows. This was not possible in this Linux environment. A manual Actions run builds artifacts only; pushing an exact matching version tag currently `v2.4.0` is configured to publish the GitHub Release assets. No tag was pushed and no Release was created in this task.
7. Only after the parent-side tests and the app's online login/sync/server-side GitHub proxy are implemented and verified may the Mother Panel mark installation complete.

## 7. Verification performed for this delivery

- `python -m unittest discover -s tests -v`: **35 tests passed** for the repository suite (including five mocked Mother Panel transport tests and the Project Exchange safety suite).
- `python -m py_compile app.py core/*.py tests/*.py`: passed for the delivery sources.
- `node --check ui/app.js` and `node --check ui/i18n.js`: passed.
- `git diff --check`: passed.
- `python tools/verify_mother_panel_package.py . mother_panel_delivery.zip`: **46 ordered files and SHA-256 values verified; ZIP entry order verified; `installation_complete=false`**.
- The same verifier also passed against an extracted temporary staging copy while checking the ZIP archive order. This proves package integrity/order only, not Mother Panel installation or API integration.
- Playwright UI smoke: not run because the Playwright Python package is unavailable in the environment.
- Mother Panel network/API tests, database schema checks, online login/sync, admin authorization, central GitHub operations, Windows build/install/uninstall, license/update distribution: **not run**; no production URL, token provider, schema, Mother Panel service or Windows host was supplied.

**Completion decision:** package preparation only. Mother Panel installation, online account flow, synchronized cross-device access, production statistics, app reviews/licensing, central GitHub operations and release delivery remain unverified and must not be reported as complete.
