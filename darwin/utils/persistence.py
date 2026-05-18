import os
from typing import Iterable, Optional, Set
from ..schemas import CodeSnapshot

DEFAULT_SKIP_DIRS = {
    ".git", "__pycache__", "node_modules", "target", ".cargo",
    ".idea", ".vscode", "venv", ".venv", "env", ".darwin_autonomous",
}
DEFAULT_SKIP_FILES = {
    ".DS_Store", "darwin.db", "package-lock.json", "yarn.lock",
    "goal.md",
}


def persist_snapshot(
    snapshot: CodeSnapshot,
    repo_path: str,
    *,
    skip_paths: Optional[Iterable[str]] = None,
    only_paths: Optional[Iterable[str]] = None,
) -> int:
    """
    Write snapshot files back to the repository on disk.
    Returns the number of files written.
    """
    repo_path = os.path.abspath(repo_path)
    skip: Set[str] = set(skip_paths or [])
    only: Optional[Set[str]] = set(only_paths) if only_paths else None
    written = 0

    for rel_path, content in snapshot.files.items():
        rel_path = rel_path.replace("\\", "/").lstrip("/")
        if not rel_path or ".." in rel_path.split("/"):
            continue
        if rel_path in skip:
            continue
        if only is not None and rel_path not in only:
            continue
        parts = rel_path.split("/")
        if any(p in DEFAULT_SKIP_DIRS for p in parts):
            continue
        if os.path.basename(rel_path) in DEFAULT_SKIP_FILES:
            continue

        full_path = os.path.join(repo_path, rel_path)
        os.makedirs(os.path.dirname(full_path) or repo_path, exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(content)
        written += 1

    return written
