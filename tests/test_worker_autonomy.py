import os

from darwin.tools import ToolContext
from darwin.tools.base import ToolResult
from darwin.tools.builtin import build_default_registry
from darwin.worker.agent import WorkerAgent


def test_worker_tooling_supports_intake_patch_and_checks(tmp_path):
    (tmp_path / "requirements.txt").write_text("pytest\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("print('old')\n", encoding="utf-8")

    registry = build_default_registry()
    ctx = ToolContext(workspace=str(tmp_path))

    status = registry.execute("project_status", {}, ctx)
    assert status.ok
    assert "requirements.txt" in status.output
    assert "python -m pytest -q" in status.output

    patch = registry.execute(
        "patch_file",
        {"path": "app.py", "target": "old", "replacement": "new"},
        ctx,
    )
    assert patch.ok
    assert "new" in (tmp_path / "app.py").read_text(encoding="utf-8")

    checks = registry.execute("run_checks", {"commands": ["python --version"]}, ctx)
    assert checks.ok


def test_worker_successful_finish_requires_verification():
    worker = WorkerAgent.__new__(WorkerAgent)
    worker._last_successful_check = None

    assert worker._finish_allowed({"success": False})
    assert not worker._finish_allowed({"success": True})

    worker._record_verification(
        "run_checks",
        {"commands": ["python -m pytest -q"]},
        ToolResult(True, "passed"),
    )

    assert worker._finish_allowed({"success": True})


def test_request_credentials_reloads_env_file(tmp_path, monkeypatch):
    env_path = tmp_path / ".env"
    env_path.write_text("EXTERNAL_TOKEN=secret\n", encoding="utf-8")
    monkeypatch.delenv("EXTERNAL_TOKEN", raising=False)
    monkeypatch.setattr("builtins.input", lambda _: "yes")

    registry = build_default_registry()
    ctx = ToolContext(workspace=str(tmp_path))

    result = registry.execute(
        "request_credentials",
        {"variables": ["EXTERNAL_TOKEN"], "reason": "Need an external token."},
        ctx,
    )

    assert result.ok
    assert os.getenv("EXTERNAL_TOKEN") == "secret"
    assert "secret" not in result.output


def test_shell_uses_workspace_venv_when_enabled(tmp_path):
    registry = build_default_registry()
    ctx = ToolContext(workspace=str(tmp_path), use_venv=True, venv_dir=".venv_test")

    result = registry.execute(
        "shell",
        {
            "command": (
                "python -c \"import os, sys; "
                "print(os.environ.get('VIRTUAL_ENV', '')); "
                "print(sys.prefix)\""
            )
        },
        ctx,
    )

    assert result.ok
    assert ".venv_test" in result.output


def test_venv_mode_blocks_nested_virtualenv_creation(tmp_path):
    registry = build_default_registry()
    ctx = ToolContext(workspace=str(tmp_path), use_venv=True, venv_dir=".venv_test")

    result = registry.execute("shell", {"command": "python -m venv venv"}, ctx)

    assert not result.ok
    assert "Blocked in --venv mode" in result.output
    assert not (tmp_path / "venv").exists()


def test_worker_repeated_failure_guidance_for_pytest_import_mismatch():
    worker = WorkerAgent.__new__(WorkerAgent)
    worker._failure_counts = {}
    result = ToolResult(False, "failed")
    args = {"command": "python -m pytest -q"}
    obs = "import file mismatch: imported module 'textkit'"

    assert "package/module name collision" in worker._failure_guidance("shell", args, result, obs)
    guidance = worker._failure_guidance("shell", args, result, obs)

    assert "failed repeatedly" in guidance
    assert "read_file" in guidance


def test_scaffold_project_generates_passing_python_cli(tmp_path):
    registry = build_default_registry()
    ctx = ToolContext(workspace=str(tmp_path))

    result = registry.execute(
        "scaffold_project",
        {
            "template": "python_cli",
            "package_name": "textkit",
            "commands": ["count", "top-words", "summarize"],
        },
        ctx,
    )

    assert result.ok
    assert (tmp_path / "pyproject.toml").exists()
    assert (tmp_path / "textkit" / "cli.py").exists()
    assert (tmp_path / "tests" / "test_cli.py").exists()

    checks = registry.execute(
        "run_checks",
        {"commands": ["python -m pytest -q tests"]},
        ctx,
    )

    assert checks.ok, checks.output


def test_scaffold_project_does_not_overwrite_by_default(tmp_path):
    (tmp_path / "README.md").write_text("custom", encoding="utf-8")
    registry = build_default_registry()
    ctx = ToolContext(workspace=str(tmp_path))

    result = registry.execute(
        "scaffold_project",
        {"template": "python_cli", "package_name": "demo"},
        ctx,
    )

    assert result.ok
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == "custom"
    assert "README.md" in result.data["skipped"]
