from __future__ import annotations

import subprocess
from pathlib import Path


class GitHubSyncError(RuntimeError):
    pass


def run_git(args: list[str], *, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        raise GitHubSyncError(result.stderr.strip() or result.stdout.strip())
    return result.stdout.strip()


def sync_to_git(root: Path, *, message: str, push: bool = False) -> dict[str, str | bool]:
    """Commit export changes, optionally push.

    The push is deliberately opt-in. Publishing server data is an external action;
    requiring --push is the mechanical version of asking permission before it leaves
    the machine.
    """
    root = root.resolve()
    if not (root / ".git").exists():
        run_git(["init"], cwd=root)
    run_git(["add", "README.md", "CONSENT.md", "EXPORT_SCOPE.md", "schemas", "data"], cwd=root)
    status = run_git(["status", "--short"], cwd=root)
    if not status:
        return {"committed": False, "pushed": False, "status": "clean"}
    run_git(["commit", "-m", message], cwd=root)
    revision = run_git(["rev-parse", "--short", "HEAD"], cwd=root)
    pushed = False
    if push:
        run_git(["push"], cwd=root)
        pushed = True
    return {"committed": True, "pushed": pushed, "revision": revision}
