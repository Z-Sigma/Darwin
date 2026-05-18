import os
import subprocess
from typing import Any, Dict

from .base import Tool, ToolContext, ToolResult
from ._paths import resolve_workspace_path


def _trunc(text: str, limit: int = 16000) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 80] + "\n...[truncated]..."


class DockerShellTool(Tool):
    name = "docker_shell"
    description = (
        "Run a command inside an isolated Docker container with the workspace mounted at /workspace. "
        "Args: command (str), image (optional, default from DARWIN_DOCKER_IMAGE env), timeout (default 600)."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        command = args.get("command", "")
        if not command:
            return ToolResult(False, "Missing command")
        image = args.get("image") or ctx.docker_image or os.getenv(
            "DARWIN_DOCKER_IMAGE", "python:3.12-slim"
        )
        timeout = int(args.get("timeout", 600))
        workspace = os.path.abspath(ctx.workspace)

        if not _docker_available():
            return ToolResult(
                False,
                "Docker not available. Install Docker Desktop and ensure 'docker' is on PATH.",
            )

        docker_cmd = [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{workspace}:/workspace",
            "-w",
            "/workspace",
            image,
            "bash",
            "-lc",
            command,
        ]
        try:
            proc = subprocess.run(
                docker_cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
            )
            out = _trunc((proc.stdout or "") + (proc.stderr or ""))
            return ToolResult(
                proc.returncode == 0,
                out or f"(exit {proc.returncode})",
                {"exit_code": proc.returncode, "image": image},
            )
        except subprocess.TimeoutExpired:
            return ToolResult(False, f"Docker command timed out after {timeout}s")
        except Exception as e:
            return ToolResult(False, str(e))


def _docker_available() -> bool:
    try:
        proc = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            timeout=15,
        )
        return proc.returncode == 0
    except Exception:
        return False
