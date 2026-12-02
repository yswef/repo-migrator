# Developer: Yusuf Al-Hamzi (email not supplied)
"""Builds a messy repository: AI authors, co-authors, AI merge branches, AI files, dev branch."""
import os, subprocess, sys, tempfile
from pathlib import Path


def sh(cwd, *args, env=None, inp=None):
    e = os.environ.copy()
    e.update(env or {})
    return subprocess.run(["git", *args], cwd=cwd, env=e, input=inp, text=True, capture_output=True, check=True).stdout.strip()


def commit(repo, msg, files, author=("Me", "me@example.com"), date="2024-01-01T10:00:00 +0000"):
    for name, content in files.items():
        p = Path(repo, name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    sh(repo, "add", "-A")
    env = {"GIT_AUTHOR_NAME": author[0], "GIT_AUTHOR_EMAIL": author[1], "GIT_COMMITTER_NAME": author[0],
           "GIT_COMMITTER_EMAIL": author[1], "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    sh(repo, "commit", "-q", "-m", msg, env=env)


def D(d):
    return {"GIT_AUTHOR_DATE": d, "GIT_COMMITTER_DATE": d}


def build(root):
    repo = Path(root, "messy")
    repo.mkdir()
    sh(repo, "init", "-q", "-b", "main")
    sh(repo, "config", "user.name", "Me")
    sh(repo, "config", "user.email", "me@example.com")
    commit(repo, "Initial commit", {"a.txt": "1\n", "CLAUDE.md": "rules\n"}, date="2024-01-01T10:00:00 +0000")
    commit(repo, "Add b\n\nCo-authored-by: Claude <noreply@anthropic.com>", {"b.txt": "b\n"}, date="2024-01-02T10:00:00 +0000")
    sh(repo, "checkout", "-q", "-b", "claude/fix-x")
    commit(repo, "Fix x\n\n\U0001F916 Generated with Claude Code", {"x.txt": "x\n"}, author=("Claude", "noreply@anthropic.com"), date="2024-01-03T10:00:00 +0000")
    commit(repo, "More x", {"x.txt": "xx\n", ".cursor/rules": "r\n"}, author=("Copilot", "copilot@github.com"), date="2024-01-04T10:00:00 +0000")
    sh(repo, "checkout", "-q", "main")
    commit(repo, "Main work", {"c.txt": "c\n"}, date="2024-01-05T10:00:00 +0000")
    sh(repo, "merge", "--no-ff", "-q", "-m", "Merge pull request #1 from user/claude/fix-x", "claude/fix-x", env=D("2024-01-05T12:00:00 +0000"))
    sh(repo, "checkout", "-q", "-b", "dev")
    commit(repo, "Dev work", {"d.txt": "d\n"}, date="2024-01-06T10:00:00 +0000")
    sh(repo, "checkout", "-q", "main")
    sh(repo, "merge", "--no-ff", "-q", "-m", "Merge branch 'dev' into main", "dev", env=D("2024-01-07T10:00:00 +0000"))
    sh(repo, "tag", "-a", "v1", "-m", "release\n\nCo-authored-by: X <x@x.com>")
    sh(repo, "tag", "light")
    sh(repo, "checkout", "-q", "-b", "newer")
    commit(repo, "Newer", {"n.txt": "n\n"}, date="2024-02-01T10:00:00 +0000")
    sh(repo, "checkout", "-q", "main")
    return repo


if __name__ == "__main__":
    print(build(sys.argv[1]))
# End developer signature: Yusuf Al-Hamzi (email not supplied)
