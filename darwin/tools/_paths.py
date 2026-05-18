import os
from typing import Optional


def resolve_workspace_path(workspace: str, rel_path: str) -> Optional[str]:
    workspace = os.path.abspath(workspace)
    rel_path = (rel_path or ".").replace("\\", "/").lstrip("/")
    if ".." in rel_path.split("/"):
        return None
    full = os.path.abspath(os.path.join(workspace, rel_path))
    if not full.startswith(workspace):
        return None
    return full
