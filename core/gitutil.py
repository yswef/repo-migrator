# Developer: Yusuf Al-Hamzi (email not supplied)
"""Low-level git helpers: process runner, cancellation, secret masking, cat-file reader."""
import base64
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from urllib.parse import urlparse

log = logging.getLogger("repo_migrator")

NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class GitError(Exception):
    """Operation failed. `code` lets the UI show a localized hint."""

    def __init__(self, message, code="git"):
        super().__init__(message)
        self.code = code


class Cancelled(Exception):
    pass


class _Cancel:
    def __init__(self):
        self.event = threading.Event()
        self.proc = None

    def reset(self):
        self.event.clear()
        self.proc = None

    def request(self):
        self.event.set()
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    def check(self):
        if self.event.is_set():
            raise Cancelled()


CANCEL = _Cancel()


# --------------------------------------------------------------------------- masking
def mask(text):
    text = re.sub(r"(https?://)[^/@\s]+@", r"\1***@", text or "")
    text = re.sub(r"(Basic\s+)[A-Za-z0-9+/=]{8,}", r"\1***", text)
    text = re.sub(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b", "***", text)
    return text


def clean_url(url):
    return re.sub(r"(https?://)[^/@\s]+@", r"\1", (url or "").strip())


def normalize_url(url):
    value = clean_url(url).lower().rstrip("/\\")
    if value.endswith(".git"):
        value = value[:-4]
    value = re.sub(r"^git@github\.com:", "https://github.com/", value)
    return value


def repo_name_from_url(url):
    tail = re.split(r"[/\\:]", clean_url(url).rstrip("/\\"))[-1]
    if tail.endswith(".git"):
        tail = tail[:-4]
    tail = re.sub(r'[<>:"|?*]', "_", tail).strip(". ")
    return tail or "migrated-repo"


def auth_args(url, token):
    """`-c http.extraheader=...` for github.com HTTPS URLs only (token never goes in the URL)."""
    if not token or not url:
        return []
    host = (urlparse(url).hostname or "").lower()
    if host not in ("github.com", "www.github.com"):
        return []
    raw = base64.b64encode(("x-access-token:%s" % token).encode()).decode()
    return ["-c", "http.extraheader=Authorization: Basic " + raw]


def _classify(err):
    low = err.lower()
    if any(x in low for x in ("could not resolve host", "timed out", "connection reset", "connection refused",
                              "failed to connect", "network is unreachable", "ssl", "early eof",
                              "the remote end hung up")):
        return "network"
    if "workflow" in low and "scope" in low:
        return "workflow"
    if "repository not found" in low or "does not appear to be a git repository" in low or "not found" in low:
        return "not_found"
    if any(s in low for s in ("authentication failed", "could not read username", "permission denied",
                              "403", "terminal prompts disabled", "invalid username or password")):
        return "auth"
    if any(s in low for s in ("could not resolve host", "unable to access", "timed out", "connection")):
        return "network"
    if "protected branch" in low or "gh006" in low:
        return "protected"
    if "non-fast-forward" in low or "fetch first" in low or "rejected" in low:
        return "rejected"
    return "git"


# --------------------------------------------------------------------------- runner
NET_CMDS = {"clone", "push", "ls-remote", "fetch"}


def run_git(args, cwd=None, env=None, input=None, auth=None, raw=False, check=True, quiet=False):
    """Run git; network commands are retried twice on transient network errors."""
    attempts = 3 if (args and args[0] in NET_CMDS) else 1
    for attempt in range(1, attempts + 1):
        try:
            return _run_git_once(args, cwd, env, input, auth, raw, check, quiet)
        except GitError as exc:
            if exc.code != "network" or attempt == attempts:
                raise
            log.warning("Network error, retrying (%d/%d)...", attempt, attempts - 1)
            for _ in range(attempt * 6):
                CANCEL.check()
                time.sleep(0.5)


def _run_git_once(args, cwd=None, env=None, input=None, auth=None, raw=False, check=True, quiet=False):
    """Run git. Returns stripped text (or untouched text if raw=True)."""
    CANCEL.check()
    full_env = os.environ.copy()
    full_env["GIT_TERMINAL_PROMPT"] = "0"
    if env:
        full_env.update(env)
    cmd = ["git"] + list(auth or []) + list(args)
    if not quiet:
        shown = " ".join(a if len(a) < 120 else a[:40] + "..." for a in args)
        log.info("git %s", mask(shown))
    if isinstance(input, str):
        input = input.encode("utf-8")
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=full_env,
            stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=NO_WINDOW,
        )
    except FileNotFoundError:
        raise GitError("Git executable was not found in PATH", "git_missing")
    CANCEL.proc = proc
    out, err = proc.communicate(input)
    CANCEL.proc = None
    if CANCEL.event.is_set():
        raise Cancelled()
    out_text = out.decode("utf-8", "replace")
    err_text = err.decode("utf-8", "replace")
    if proc.returncode != 0 and check:
        detail = (err_text.strip() or out_text.strip() or "no output")
        raise GitError(mask("git %s failed: %s" % (args[0] if args else "", detail)), _classify(detail))
    return out_text if raw else out_text.strip()


def git_version():
    try:
        return run_git(["--version"], quiet=True)
    except GitError:
        return ""


def git_identity(cwd=None):
    result = {}
    for key in ("name", "email"):
        try:
            result[key] = run_git(["config", "--get", "user." + key], cwd=cwd, quiet=True)
        except GitError:
            result[key] = ""
    return result


def ls_remote(url, token="", symref=False, cwd=None):
    """Return {ref: sha} for heads and tags of a remote (peeled entries skipped)."""
    refs = {}
    out = run_git(["ls-remote", "--heads", "--tags", url], cwd=cwd, auth=auth_args(url, token))
    for line in out.splitlines():
        if "\t" not in line:
            continue
        sha, ref = line.split("\t", 1)
        if not ref.endswith("^{}"):
            refs[ref] = sha
    return refs


def remote_default_branch(url, token="", cwd=None):
    try:
        out = run_git(["ls-remote", "--symref", url, "HEAD"], cwd=cwd, auth=auth_args(url, token), quiet=True)
    except GitError:
        return None
    for line in out.splitlines():
        match = re.match(r"ref:\s+refs/heads/(\S+)\s+HEAD", line)
        if match:
            return match.group(1)
    return None


# --------------------------------------------------------------------------- filesystem
def rmtree(path):
    def handler(func, target, _exc):
        try:
            os.chmod(target, stat.S_IWRITE)
            func(target)
        except OSError:
            pass

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=handler)
    else:
        shutil.rmtree(path, onerror=handler)


def remove_entry(entry):
    if entry.is_dir() and not entry.is_symlink():
        rmtree(entry)
    else:
        os.chmod(entry, stat.S_IWRITE)
        entry.unlink()


def chunks(items, size=40):
    for i in range(0, len(items), size):
        yield items[i:i + size]


# --------------------------------------------------------------------------- cat-file
class CatFile:
    """Persistent `git cat-file --batch` for fast object reads."""

    def __init__(self, cwd):
        self.p = subprocess.Popen(
            ["git", "cat-file", "--batch"],
            cwd=str(cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        )

    def read(self, sha):
        self.p.stdin.write(sha.encode() + b"\n")
        self.p.stdin.flush()
        header = self.p.stdout.readline().split()
        if len(header) < 3:
            raise GitError("Object %s could not be read" % sha)
        size = int(header[2])
        data = self.p.stdout.read(size)
        self.p.stdout.read(1)
        return header[1].decode(), data

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=5)
            self.p.stdout.close()
        except Exception:
            try:
                self.p.kill()
            except Exception:
                pass
# End developer signature: Yusuf Al-Hamzi (email not supplied)
