# Developer: Yusuf Al-Hamzi (email not supplied)
"""Repo Migrator - desktop app (pywebview). Run:  python app.py"""
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
from pathlib import Path

import webview

from core import __version__
from core import analyzer, github_api as gh, patterns as P, repository_manager as rm, project_exchange as exchange, php_dashboard, mother_panel
from core.gitutil import (CANCEL, Cancelled, GitError, auth_args, clean_url, git_identity, git_version, log,
                          mask, rmtree, run_git)
from core.pipeline import STEP_KEYS, Pipeline
from core.settings import APP_DIR, list_reports, load_settings, save_settings
from core import credentials


def resource_path(rel):
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / rel


class _Collector(logging.Handler):
    def __init__(self, session):
        super().__init__(logging.INFO)
        self.session = session

    def emit(self, record):
        self.session.push({"t": "log", "level": record.levelname.lower(), "msg": mask(record.getMessage())})


class Session:
    """All mutable state lives here so pywebview does not try to expose it to JavaScript."""

    def __init__(self):
        self.window = None
        self.events = []
        self.lock = threading.Lock()
        self.state = "idle"       # idle | running | done | error | cancelled
        self.result = None
        self.mirror = None        # (key, path) of the analysis clone
        self.mirror_dir = None

    def push(self, event):
        with self.lock:
            self.events.append(event)

    def reset_job(self):
        with self.lock:
            self.events = []
            self.result = None
            self.state = "running"

    def drop_mirror(self):
        if self.mirror_dir and Path(self.mirror_dir).exists():
            try:
                rmtree(self.mirror_dir)
            except OSError:
                pass
        self.mirror = None
        self.mirror_dir = None


class Api:
    def __init__(self):
        self._s = Session()
        self._token = ""
        self._user = None
        log.addHandler(_Collector(self._s))
        log.setLevel(logging.INFO)

    # ------------------------------------------------------------------ basics
    def init(self):
        auth_error = ""
        try:
            saved = credentials.load_token()
            if saved:
                self._user = gh.whoami(saved)
                self._token = saved
        except Exception as exc:
            self._token, self._user = "", None
            auth_error = mask(str(exc))
        return {
            "version": __version__, "git": git_version(), "identity": git_identity(),
            "settings": load_settings(), "steps": STEP_KEYS, "ai_files": P.DEFAULT_AI_FILES,
            "reports": list_reports(), "app_dir": str(APP_DIR),
            "authenticated": bool(self._user), "auth_user": self._user, "auth_error": auth_error,
            "php_dashboard": php_dashboard.integration_status(),
            "mother_panel": mother_panel.integration_status(),
        }

    def mother_panel_status(self):
        """Report integration readiness without contacting an unconfigured parent service."""
        return mother_panel.integration_status()

    def login(self, token):
        """Validate the token first, then store it in the OS credential vault."""
        token = (token or "").strip()
        if not token:
            return {"ok": False, "error": "Enter a GitHub token."}
        try:
            user = gh.whoami(token)
            credentials.save_token(token)
            self._token, self._user = token, user
            log.info("GitHub account authenticated: %s", user.get("login", "unknown"))
            return {"ok": True, "user": user}
        except Exception as exc:
            self._token, self._user = "", None
            return {"ok": False, "error": mask(str(exc))}

    def logout(self):
        try:
            credentials.delete_token()
        except Exception as exc:
            return {"ok": False, "error": mask(str(exc))}
        self._token, self._user = "", None
        return {"ok": True}

    def browse(self):
        dialog = getattr(webview, "FileDialog", None)
        mode = dialog.FOLDER if dialog else webview.FOLDER_DIALOG
        result = self._s.window.create_file_dialog(mode)
        return result[0] if result else None

    def open_path(self, path):
        try:
            target = str(path)
            if os.name == "nt":
                os.startfile(target)  # noqa
            elif sys.platform == "darwin":
                subprocess.Popen(["open", target])
            else:
                subprocess.Popen(["xdg-open", target])
            return True
        except Exception:  # noqa
            return False

    def open_url(self, url):
        import webbrowser
        if str(url).startswith("https://"):
            webbrowser.open(url)

    def save_settings(self, data):
        save_settings(data)
        return True

    def identity_for(self, folder):
        try:
            return git_identity(folder or None)
        except Exception:  # noqa
            return {"name": "", "email": ""}

    def list_repositories(self, token, local_paths=None):
        """Inventory GitHub repositories and explicitly supplied local folders."""
        try:
            token = (token or self._token).strip()
            if not token:
                raise GitError("Sign in with GitHub before managing repositories.", "auth")
            remote = rm.list_github_repositories(token)
            local, errors = [], []
            for path in (local_paths or []):
                try:
                    local.extend(rm.discover_local_repositories(path))
                except Exception as exc:
                    errors.append({"path": str(path), "error": mask(str(exc))})
            return {"ok": True, "login": remote["login"], "github": remote["repositories"],
                    "local": local, "errors": errors}
        except GitError as exc:
            return {"ok": False, "error": mask(str(exc)), "code": exc.code}

    def repository_details(self, source, token="", owner="", repo="", path=""):
        try:
            token = (token or self._token).strip()
            if source == "github" and not token:
                raise GitError("Sign in with GitHub first.", "auth")
            if source == "github":
                return {"ok": True, **rm.github_details(owner, repo, token)}
            return {"ok": True, **rm.local_summary(path), **rm.commit_history(path)}
        except GitError as exc:
            return {"ok": False, "error": mask(str(exc)), "code": exc.code}

    def repository_quality(self, source, token="", owner="", repo="", path=""):
        """Run the repository quality checklist for one selected local or GitHub repository."""
        try:
            token = (token or self._token).strip()
            return {"ok": True, **rm.quality_scan(source, token, owner, repo, path)}
        except GitError as exc:
            return {"ok": False, "error": mask(str(exc)), "code": exc.code}
        except Exception as exc:  # noqa
            return {"ok": False, "error": mask(str(exc)), "code": "unexpected"}

    def add_repository_tags(self, source, tags_text, token="", owner="", repo="", path=""):
        """Create tags from pasted text or imported text-file contents."""
        try:
            token = (token or self._token).strip()
            result = rm.add_repository_tags(source, tags_text, token, owner, repo, path)
            if result.get("failed"):
                return {"ok": False, "error": "Some tags could not be added.", **result}
            return {"ok": True, **result}
        except GitError as exc:
            return {"ok": False, "error": mask(str(exc)), "code": exc.code}
        except Exception as exc:  # noqa
            return {"ok": False, "error": mask(str(exc)), "code": "unexpected"}

    def add_repository_topics(self, source, topics_text, token="", owner="", repo=""):
        """Append validated GitHub repository topics from pasted text or an imported text file."""
        try:
            token = (token or self._token).strip()
            return {"ok": True, **rm.add_repository_topics(source, topics_text, token, owner, repo)}
        except GitError as exc:
            return {"ok": False, "error": mask(str(exc)), "code": exc.code}
        except Exception as exc:  # noqa
            return {"ok": False, "error": mask(str(exc)), "code": "unexpected"}

    def preview_local_merge(self, paths, destination, name="", email="", skip_generated=True):
        try:
            return {"ok": True, **rm.preview_local_merge(paths, destination, name, email, skip_generated)}
        except GitError as exc:
            return {"ok": False, "error": mask(str(exc)), "code": exc.code}
        except Exception as exc:  # noqa
            return {"ok": False, "error": mask(str(exc)), "code": "unexpected"}

    def merge_local_repositories(self, paths, destination, name="", email="", skip_generated=True,
                                 reviewed=False):
        try:
            if reviewed is not True:
                raise GitError("Review the merge preview and confirm it before building", "confirmation")
            return {"ok": True, **rm.merge_local_repositories(paths, destination, name, email, skip_generated)}
        except GitError as exc:
            return {"ok": False, "error": mask(str(exc)), "code": exc.code}
        except Exception as exc:  # noqa
            return {"ok": False, "error": mask(str(exc)), "code": "unexpected"}

    def preview_repository_cleanup(self, full_names, action, token=""):
        try:
            token = (token or self._token).strip()
            return {"ok": True, **rm.preview_github_cleanup(token, full_names, action)}
        except GitError as exc:
            return {"ok": False, "error": mask(str(exc)), "code": exc.code}
        except Exception as exc:  # noqa
            return {"ok": False, "error": mask(str(exc)), "code": "unexpected"}

    def apply_repository_cleanup(self, full_names, action, reviewed=False, confirmation="", token=""):
        try:
            token = (token or self._token).strip()
            return {"ok": True, **rm.apply_github_cleanup(token, full_names, action, reviewed, confirmation)}
        except GitError as exc:
            return {"ok": False, "error": mask(str(exc)), "code": exc.code}
        except Exception as exc:  # noqa
            return {"ok": False, "error": mask(str(exc)), "code": "unexpected"}

    def create_project_package(self, repo_path, with_images=False):
        try:
            dialog = getattr(webview, "FileDialog", None)
            mode = dialog.SAVE if dialog else webview.SAVE_DIALOG
            default = Path(repo_path).name + ("-images" if with_images else "") + ".rmpatch"
            result = self._s.window.create_file_dialog(mode, save_filename=default,
                                                      file_types=("Repo Migrator package (*.rmpatch)", "All files (*.*)"))
            if not result:
                return {"ok": False, "cancelled": True}
            output = result if isinstance(result, str) else result[0]
            if not str(output).lower().endswith(".rmpatch"):
                output = str(output) + ".rmpatch"
            result = exchange.create_package(repo_path, output, with_images=bool(with_images))
            return {"ok": True, "path": result["path"], "excluded": result["excluded"],
                    "size_before": result["size_before"], "size_after": result["size_after"],
                    "savings_percent": result["savings_percent"]}
        except Exception as exc:
            return {"ok": False, "error": mask(str(exc))}

    def inspect_project_package(self, package_path, repo_path):
        try:
            return {"ok": True, **exchange.preview_import(package_path, repo_path)}
        except Exception as exc:
            return {"ok": False, "error": mask(str(exc))}

    def choose_and_inspect_package(self, repo_path):
        try:
            dialog = getattr(webview, "FileDialog", None)
            mode = dialog.OPEN if dialog else webview.OPEN_DIALOG
            result = self._s.window.create_file_dialog(mode, allow_multiple=False,
                    file_types=("Repo Migrator package (*.rmpatch)", "ZIP archive (*.zip)"))
            if not result:
                return {"ok": False, "cancelled": True}
            package_path = result if isinstance(result, str) else result[0]
            preview = exchange.preview_import(package_path, repo_path)
            manifest = preview["manifest"]
            return {"ok": True, "package_path": str(package_path), "changes": preview["changes"],
                    "summary": preview["summary"],
                    "manifest": {"format_version": manifest.get("format_version"), "project": manifest.get("project"),
                                 "package": manifest.get("package")}}
        except Exception as exc:
            return {"ok": False, "error": mask(str(exc))}

    def apply_project_package(self, package_path, repo_path, include_images=False, approved_deletes=None,
                               approved_conflicts=None):
        try:
            result = exchange.apply_import(package_path, repo_path, include_images=bool(include_images),
                                           approved_deletes=approved_deletes or [],
                                           approved_conflicts=approved_conflicts or [])
            return {"ok": True, **result}
        except Exception as exc:
            return {"ok": False, "error": mask(str(exc))}

    def rollback_project_package(self, backup_path, repo_path):
        try:
            return {"ok": True, **exchange.rollback(backup_path, repo_path)}
        except Exception as exc:
            return {"ok": False, "error": mask(str(exc))}

    def local_commit_diff(self, path, sha, parent=None):
        try:
            return {"ok": True, **rm.commit_diff(path, sha, parent)}
        except GitError as exc:
            return {"ok": False, "error": mask(str(exc)), "code": exc.code}

    def github_user(self, token=""):
        try:
            return {"ok": True, "user": gh.whoami((token or self._token).strip())}
        except GitError as exc:
            return {"ok": False, "error": mask(str(exc)), "code": exc.code}

    # ------------------------------------------------------------------ jobs
    def start(self, kind, params):
        s = self._s
        if s.state == "running":
            return {"ok": False, "error": "busy"}
        if not self._user:
            return {"ok": False, "error": "Sign in with GitHub before using the application."}
        s.reset_job()
        CANCEL.reset()
        params = dict(params or {})
        if not (params.get("token") or "").strip():
            params["token"] = self._token
        threading.Thread(target=self._run, args=(kind, params), daemon=True).start()
        return {"ok": True}

    def cancel(self):
        CANCEL.request()
        return True

    def poll(self, since=0):
        s = self._s
        with s.lock:
            events = s.events[since:]
            return {"events": events, "next": since + len(events), "state": s.state, "result": s.result}

    def _run(self, kind, params):
        s = self._s
        proxy = (params.get("proxy") or "").strip()
        if proxy:
            for key in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
                os.environ[key] = proxy
            log.info("Using proxy %s", mask(proxy))
        try:
            if kind == "analyze":
                result = self._analyze(params)
            elif kind == "migrate":
                result = Pipeline(params, s.push, s.mirror).run()
            elif kind == "evaluate":
                result = gh.evaluate(params["url"], params.get("token", ""))
            elif kind == "diagnose":
                result = {"checks": gh.diagnose(params.get("token", ""))}
            elif kind == "lockdown":
                result = {"results": gh.lockdown(params["url"], params.get("token", ""), params.get("options", {}))}
            else:
                raise GitError("Unknown job: %s" % kind)
            with s.lock:
                s.result = result
                s.state = "done"
        except Cancelled:
            log.warning("Cancelled by the user")
            with s.lock:
                s.state = "cancelled"
        except GitError as exc:
            log.error(mask(str(exc)))
            with s.lock:
                s.result = {"error": mask(str(exc)), "code": exc.code}
                s.state = "error"
        except Exception as exc:  # noqa
            log.error("Unexpected error: %s\n%s", exc, mask(traceback.format_exc()))
            with s.lock:
                s.result = {"error": mask(str(exc)), "code": "unexpected"}
                s.state = "error"

    def _analyze(self, p):
        s = self._s
        is_local = p.get("source_type", "local") == "local"
        source = (p.get("source") or "").strip()
        token = (p.get("token") or "").strip()
        if not source:
            raise GitError("Source repository is required", "input")
        s.drop_mirror()
        s.mirror_dir = tempfile.mkdtemp(prefix="repo_migrator_scan_")
        mirror = Path(s.mirror_dir) / "mirror.git"
        extra = {}
        repo_path = None
        if is_local:
            if not Path(source).is_dir():
                raise GitError("Folder does not exist: %s" % source, "input")
            try:
                repo_path = Path(run_git(["rev-parse", "--show-toplevel"], source))
            except GitError:
                raise GitError("This folder is not a Git repository: %s" % source, "input")
            dirty = run_git(["status", "--porcelain"], repo_path, quiet=True).splitlines()
            extra["dirty"] = {"count": len(dirty), "files": [d[3:] for d in dirty[:15]]}
            log.info("Cloning a read-only copy of the local repository for analysis...")
            run_git(["clone", "--mirror", "--no-hardlinks", str(repo_path), str(mirror)], s.mirror_dir)
        else:
            log.info("Cloning the remote repository for analysis...")
            run_git(["clone", "--bare", clean_url(source), str(mirror)], s.mirror_dir,
                    auth=auth_args(source, token))
        s.mirror = (("local" if is_local else "remote", source), str(mirror))
        ident = git_identity(repo_path)
        user = {"name": p.get("name") or ident["name"], "email": p.get("email") or ident["email"]}
        patterns = p.get("patterns") or P.DEFAULT_AI_FILES
        result = analyzer.scan(mirror, user, patterns, lambda m: log.info("Analyzing: %s", m))
        result["identity"] = ident
        result.update(extra)
        if not is_local and gh.parse_github_url(source):
            try:
                result["github"] = gh.evaluate(source, token)
            except GitError as exc:
                log.info("GitHub evaluation skipped: %s", mask(str(exc)))
        return result


def main():
    api = Api()
    index = resource_path("ui/index.html")
    window = webview.create_window("Repo Migrator", url=str(index), js_api=api, width=1240, height=880,
                                   min_size=(980, 680), background_color="#0b1020")
    api._s.window = window
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", stream=sys.stdout)
    log.info("Starting Repo Migrator %s", __version__)
    try:
        webview.start()
    finally:
        api._s.drop_mirror()


if __name__ == "__main__":
    main()

# End developer signature: Yusuf Al-Hamzi (email not supplied)
