import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from html import unescape
from typing import Any, Dict, List, Tuple

from dotenv import load_dotenv

from .base import Tool, ToolContext, ToolResult
from ._paths import resolve_workspace_path


def _trunc(text: str, limit: int = 16000) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 80] + "\n...[truncated]..."


class ShellTool(Tool):
    name = "shell"
    description = "Run a shell command in the workspace. Args: command (str), cwd (optional relative path), timeout (seconds, default 300)."

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        command = args.get("command", "")
        if not command:
            return ToolResult(False, "Missing 'command'")
        if ctx.use_docker and not args.get("force_host"):
            from .docker_tool import DockerShellTool
            return DockerShellTool().run(args, ctx)
        cwd = ctx.workspace
        if args.get("cwd"):
            resolved = resolve_workspace_path(ctx.workspace, args["cwd"])
            if not resolved:
                return ToolResult(False, "Invalid cwd")
            cwd = resolved
        timeout = int(args.get("timeout", 300))
        env = os.environ.copy()
        if ctx.use_venv and not args.get("force_host"):
            blocked = _blocked_venv_command(command)
            if blocked:
                return ToolResult(False, blocked)
            command = _normalize_venv_command(command)
            venv = _ensure_venv(ctx)
            if not venv:
                return ToolResult(False, "Failed to create or locate virtual environment")
            env = _venv_env(env, venv, cwd, ctx.workspace)
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=cwd,
                env=env,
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
                {"exit_code": proc.returncode},
            )
        except subprocess.TimeoutExpired:
            return ToolResult(False, f"Command timed out after {timeout}s")
        except Exception as e:
            return ToolResult(False, str(e))


class ReadFileTool(Tool):
    name = "read_file"
    description = "Read a text file. Args: path (relative to workspace), max_lines (optional, default 500)."

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = resolve_workspace_path(ctx.workspace, args.get("path", ""))
        if not path or not os.path.isfile(path):
            return ToolResult(False, "File not found")
        max_lines = int(args.get("max_lines", 500))
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            if len(lines) > max_lines:
                content = "".join(lines[:max_lines]) + f"\n... ({len(lines) - max_lines} more lines)"
            else:
                content = "".join(lines)
            return ToolResult(True, content, {"path": path, "lines": len(lines)})
        except Exception as e:
            return ToolResult(False, str(e))


class WriteFileTool(Tool):
    name = "write_file"
    description = "Write or overwrite a file. Args: path, content."

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = resolve_workspace_path(ctx.workspace, args.get("path", ""))
        if not path:
            return ToolResult(False, "Invalid path")
        content = args.get("content", "")
        if content is None:
            return ToolResult(False, "Missing content")
        try:
            os.makedirs(os.path.dirname(path) or ctx.workspace, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            return ToolResult(True, f"Wrote {len(content)} bytes to {args.get('path')}")
        except Exception as e:
            return ToolResult(False, str(e))


class AppendFileTool(Tool):
    name = "append_file"
    description = "Append text to a file, creating it if needed. Args: path, content."

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = resolve_workspace_path(ctx.workspace, args.get("path", ""))
        if not path:
            return ToolResult(False, "Invalid path")
        content = args.get("content", "")
        if content is None:
            return ToolResult(False, "Missing content")
        try:
            os.makedirs(os.path.dirname(path) or ctx.workspace, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(content)
            return ToolResult(True, f"Appended {len(content)} bytes to {args.get('path')}")
        except Exception as e:
            return ToolResult(False, str(e))


class PatchFileTool(Tool):
    name = "patch_file"
    description = (
        "Replace exact text in a file. Args: path, target, replacement, count optional default 1. "
        "Fails if target is not found."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = resolve_workspace_path(ctx.workspace, args.get("path", ""))
        if not path or not os.path.isfile(path):
            return ToolResult(False, "File not found")
        target = args.get("target")
        replacement = args.get("replacement")
        if not isinstance(target, str) or not target:
            return ToolResult(False, "Missing target")
        if not isinstance(replacement, str):
            return ToolResult(False, "Missing replacement")
        count = int(args.get("count", 1))
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            occurrences = content.count(target)
            if occurrences == 0:
                return ToolResult(False, "Target text not found")
            new_content = content.replace(target, replacement, count)
            with open(path, "w", encoding="utf-8") as f:
                f.write(new_content)
            return ToolResult(
                True,
                f"Patched {min(count, occurrences)} occurrence(s) in {args.get('path')}",
                {"occurrences": occurrences},
            )
        except Exception as e:
            return ToolResult(False, str(e))


class ProjectStatusTool(Tool):
    name = "project_status"
    description = (
        "Inspect workspace shape and likely commands. Args: path optional default '.', max_files optional default 120."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        root = resolve_workspace_path(ctx.workspace, args.get("path", "."))
        if not root or not os.path.isdir(root):
            return ToolResult(False, "Directory not found")
        max_files = int(args.get("max_files", 120))
        files: List[str] = []
        dirs_seen = {".git", "node_modules", "__pycache__", "venv", ".venv", ".darwin_worker"}
        for dirpath, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if d not in dirs_seen]
            for name in names:
                rel = os.path.relpath(os.path.join(dirpath, name), root).replace("\\", "/")
                files.append(rel)
                if len(files) >= max_files:
                    break
            if len(files) >= max_files:
                break

        manifests = [f for f in files if os.path.basename(f) in {
            "pyproject.toml",
            "requirements.txt",
            "package.json",
            "Cargo.toml",
            "go.mod",
            "pom.xml",
            "build.gradle",
            "Makefile",
            "Dockerfile",
        }]
        commands = self._suggest_commands(root, files)
        summary = [
            f"Workspace: {root}",
            f"Files scanned: {len(files)}",
            "Manifests: " + (", ".join(manifests) if manifests else "(none found)"),
            "Likely verify commands: " + (", ".join(commands) if commands else "(unknown)"),
            "",
            "Files:",
            *files[:max_files],
        ]
        return ToolResult(True, "\n".join(summary), {"files": files, "commands": commands, "manifests": manifests})

    def _suggest_commands(self, root: str, files: List[str]) -> List[str]:
        commands: List[str] = []
        file_set = set(files)
        if "package.json" in file_set:
            package_path = os.path.join(root, "package.json")
            try:
                with open(package_path, "r", encoding="utf-8") as f:
                    package = json.load(f)
                scripts = package.get("scripts") or {}
                for name in ["test", "lint", "build", "start"]:
                    if name in scripts:
                        commands.append(f"npm run {name}" if name != "start" else "npm start")
            except Exception:
                commands.append("npm test")
        if "pyproject.toml" in file_set or "requirements.txt" in file_set or any(f.startswith("tests/") for f in files):
            commands.append("python -m pytest -q")
        if "go.mod" in file_set:
            commands.append("go test ./...")
        if "Cargo.toml" in file_set:
            commands.append("cargo test")
        if "Makefile" in file_set:
            commands.append("make test")
        return _dedupe(commands)


class ListDirTool(Tool):
    name = "list_dir"
    description = "List directory entries. Args: path (default '.'), recursive (bool, default false)."

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = resolve_workspace_path(ctx.workspace, args.get("path", "."))
        if not path or not os.path.isdir(path):
            return ToolResult(False, "Directory not found")
        recursive = bool(args.get("recursive", False))
        entries: List[str] = []
        if recursive:
            for root, dirs, files in os.walk(path):
                dirs[:] = [d for d in dirs if d not in {".git", "node_modules", "__pycache__", ".venv", "venv"}]
                rel_root = os.path.relpath(root, ctx.workspace)
                for name in dirs + files:
                    entries.append(os.path.join(rel_root, name).replace("\\", "/"))
                if len(entries) > 400:
                    break
        else:
            for name in sorted(os.listdir(path)):
                entries.append(name)
        return ToolResult(True, "\n".join(entries[:400]), {"count": len(entries)})


class SearchFilesTool(Tool):
    name = "search_code"
    description = "Search for regex in workspace text files. Args: pattern, path (default '.'), max_matches (default 50)."

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        pattern = args.get("pattern", "")
        if not pattern:
            return ToolResult(False, "Missing pattern")
        try:
            regex = re.compile(pattern, re.I)
        except re.error as e:
            return ToolResult(False, f"Invalid regex: {e}")
        root = resolve_workspace_path(ctx.workspace, args.get("path", "."))
        if not root:
            return ToolResult(False, "Invalid path")
        max_matches = int(args.get("max_matches", 50))
        hits = []
        skip_ext = {".png", ".jpg", ".gif", ".zip", ".pkl", ".db", ".woff", ".ico"}
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in {".git", "node_modules", "__pycache__", "venv", ".venv"}]
            for fname in files:
                if os.path.splitext(fname)[1].lower() in skip_ext:
                    continue
                fpath = os.path.join(dirpath, fname)
                try:
                    with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                        for i, line in enumerate(f, 1):
                            if regex.search(line):
                                rel = os.path.relpath(fpath, ctx.workspace).replace("\\", "/")
                                hits.append(f"{rel}:{i}: {line.strip()[:200]}")
                                if len(hits) >= max_matches:
                                    break
                except OSError:
                    continue
                if len(hits) >= max_matches:
                    break
            if len(hits) >= max_matches:
                break
        return ToolResult(True, "\n".join(hits) or "(no matches)")


class RunChecksTool(Tool):
    name = "run_checks"
    description = (
        "Run one or more verification commands in order. Args: commands (list[str]), cwd optional, timeout optional default 600."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        commands = args.get("commands") or []
        if isinstance(commands, str):
            commands = [commands]
        if not commands:
            return ToolResult(False, "Missing commands")
        cwd = ctx.workspace
        if args.get("cwd"):
            resolved = resolve_workspace_path(ctx.workspace, args["cwd"])
            if not resolved:
                return ToolResult(False, "Invalid cwd")
            cwd = resolved
        timeout = int(args.get("timeout", 600))
        env = os.environ.copy()
        if ctx.use_venv and not args.get("force_host"):
            venv = _ensure_venv(ctx)
            if not venv:
                return ToolResult(False, "Failed to create or locate virtual environment")
            env = _venv_env(env, venv, cwd, ctx.workspace)
        results: List[Tuple[str, bool, str]] = []
        for command in commands:
            if ctx.use_docker and not args.get("force_host"):
                result = ShellTool().run({"command": command, "cwd": args.get("cwd"), "timeout": timeout}, ctx)
                results.append((command, result.ok, result.output))
                if not result.ok:
                    break
                continue
            if ctx.use_venv and not args.get("force_host"):
                blocked = _blocked_venv_command(command)
                if blocked:
                    results.append((command, False, blocked))
                    break
                command = _normalize_venv_command(command)
            try:
                proc = subprocess.run(
                    command,
                    shell=True,
                    cwd=cwd,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    encoding="utf-8",
                    errors="replace",
                )
                output = _trunc((proc.stdout or "") + (proc.stderr or ""))
                ok = proc.returncode == 0
                results.append((command, ok, output or f"(exit {proc.returncode})"))
                if not ok:
                    break
            except subprocess.TimeoutExpired:
                results.append((command, False, f"Command timed out after {timeout}s"))
                break
            except Exception as e:
                results.append((command, False, str(e)))
                break

        lines = []
        all_ok = True
        for command, ok, output in results:
            all_ok = all_ok and ok
            lines.append(f"$ {command}\nok={ok}\n{output}")
        return ToolResult(all_ok, "\n\n".join(lines), {"results": [{"command": c, "ok": ok} for c, ok, _ in results]})


class CredentialRequestTool(Tool):
    name = "request_credentials"
    description = (
        "Pause the worker and ask the human to add missing credentials to .env. "
        "Args: variables (list[str]), reason optional, env_path optional relative path default '.env'. "
        "Never ask for secret values in tool args."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        variables = args.get("variables") or []
        if isinstance(variables, str):
            variables = [variables]
        variables = [str(v).strip() for v in variables if str(v).strip()]
        if not variables:
            return ToolResult(False, "Missing variables")

        env_path = resolve_workspace_path(ctx.workspace, args.get("env_path", ".env"))
        if not env_path:
            return ToolResult(False, "Invalid env_path")
        reason = str(args.get("reason") or "The current task needs external credentials.")

        print("\n" + "=" * 70)
        print("[DARWIN] Credentials required")
        print(reason)
        print(f"\nAdd these variables to: {env_path}")
        for name in variables:
            print(f"  {name}=...")
        print("\nDo not paste secret values into the DARWIN chat/task prompt.")
        print("Edit the .env file directly, save it, then type 'yes' here.")
        print("=" * 70)

        while True:
            answer = input("Have you updated .env with those variables? (yes/no): ").strip().lower()
            if answer in {"no", "n"}:
                return ToolResult(False, f"Credential request declined. Missing: {', '.join(variables)}")
            if answer not in {"yes", "y"}:
                print("Please answer yes or no.")
                continue

            load_dotenv(env_path, override=True)
            missing = [name for name in variables if not os.getenv(name)]
            if not missing:
                return ToolResult(
                    True,
                    f"Credentials loaded for: {', '.join(variables)}",
                    {"loaded": variables, "env_path": env_path},
                )
            print(f"Still missing: {', '.join(missing)}")


class WebFetchTool(Tool):
    name = "web_fetch"
    description = "Fetch a public URL and return text content (no login). Args: url, max_chars (default 12000)."

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        url = args.get("url", "")
        if not url or not url.startswith(("http://", "https://")):
            return ToolResult(False, "Invalid url")
        max_chars = int(args.get("max_chars", 12000))
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "DARWIN-Worker/1.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                raw = res.read().decode("utf-8", errors="replace")
            text = re.sub(r"<script[^>]*>.*?</script>", "", raw, flags=re.I | re.S)
            text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.I | re.S)
            text = re.sub(r"<[^>]+>", " ", text)
            text = unescape(re.sub(r"\s+", " ", text)).strip()
            return ToolResult(True, _trunc(text, max_chars), {"url": url})
        except Exception as e:
            return ToolResult(False, str(e))


class WebSearchTool(Tool):
    name = "web_search"
    description = "Search the public web (DuckDuckGo). Args: query, max_results (default 8)."

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        query = args.get("query", "")
        if not query:
            return ToolResult(False, "Missing query")
        max_results = int(args.get("max_results", 8))
        url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
        req = urllib.request.Request(url, headers={"User-Agent": "DARWIN-Worker/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=25) as res:
                html = res.read().decode("utf-8", errors="replace")
            results = []
            for block in re.findall(
                r'<a rel="nofollow" class="result__a" href="([^"]+)"[^>]*>(.*?)</a>',
                html,
                re.S,
            ):
                link, title = block[0], unescape(re.sub(r"<[^>]+>", "", block[1]))
                if link.startswith("//"):
                    link = "https:" + link
                results.append(f"- {title.strip()}\n  {link}")
                if len(results) >= max_results:
                    break
            return ToolResult(True, "\n".join(results) or "No results found.")
        except Exception as e:
            return ToolResult(False, str(e))


class GitTool(Tool):
    name = "git"
    description = (
        "Git operations in workspace. Args: subcommand (status|diff|add|commit|push|branch|log), "
        "paths (list, for add), message (for commit), branch (optional)."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        sub = (args.get("subcommand") or "status").lower()
        allowed = {"status", "diff", "add", "commit", "push", "branch", "log", "checkout"}
        if sub not in allowed:
            return ToolResult(False, f"Unsupported subcommand. Use one of: {sorted(allowed)}")
        if sub == "push" and not ctx.allow_git_push:
            return ToolResult(False, "git push disabled. Pass --allow-push to enable.")
        if sub == "commit" and not ctx.allow_git_commit:
            return ToolResult(False, "git commit disabled.")

        cmd = ["git", sub]
        if sub == "add":
            paths = args.get("paths") or ["."]
            cmd.extend(paths)
        elif sub == "commit":
            msg = args.get("message") or "DARWIN worker automated commit"
            cmd.extend(["-m", msg])
        elif sub == "checkout" and args.get("branch"):
            cmd.extend(["-b", args["branch"]])
        elif sub == "branch" and args.get("branch"):
            cmd = ["git", "checkout", "-b", args["branch"]]

        try:
            proc = subprocess.run(
                cmd,
                cwd=ctx.workspace,
                capture_output=True,
                text=True,
                timeout=120,
                encoding="utf-8",
                errors="replace",
            )
            out = _trunc((proc.stdout or "") + (proc.stderr or ""))
            return ToolResult(proc.returncode == 0, out, {"exit_code": proc.returncode})
        except Exception as e:
            return ToolResult(False, str(e))


class GhPrTool(Tool):
    name = "github_pr"
    description = (
        "Create a GitHub pull request via gh CLI. Requires gh auth. "
        "Args: title, body (optional), base (default main), head (optional branch)."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        title = args.get("title", "")
        if not title:
            return ToolResult(False, "Missing title")
        body = args.get("body", "Automated PR by DARWIN worker.")
        base = args.get("base", "main")
        cmd = ["gh", "pr", "create", "--title", title, "--body", body, "--base", base]
        if args.get("head"):
            cmd.extend(["--head", args["head"]])
        try:
            proc = subprocess.run(
                cmd,
                cwd=ctx.workspace,
                capture_output=True,
                text=True,
                timeout=120,
            )
            out = _trunc((proc.stdout or "") + (proc.stderr or ""))
            return ToolResult(proc.returncode == 0, out)
        except FileNotFoundError:
            return ToolResult(False, "gh CLI not found. Install GitHub CLI and run gh auth login.")
        except Exception as e:
            return ToolResult(False, str(e))


class AwsDeployTool(Tool):
    name = "aws_deploy"
    description = (
        "Run AWS deployment. Uses args.command, or env AWS_DEPLOY_COMMAND. "
        "Example: 'cdk deploy --require-approval never' or 'sam deploy --no-confirm-changeset'."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        command = args.get("command") or os.getenv("AWS_DEPLOY_COMMAND", "")
        if not command:
            return ToolResult(
                False,
                "No deploy command. Set AWS_DEPLOY_COMMAND in .env or pass command in args.",
            )
        return ShellTool().run({"command": command, "timeout": args.get("timeout", 900)}, ctx)


class JiraTool(Tool):
    name = "jira"
    description = (
        "Create or comment on Jira issues. Requires JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN in .env. "
        "Args: action (create|comment), summary, description, issue_key (for comment)."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        base = os.getenv("JIRA_BASE_URL", "").rstrip("/")
        email = os.getenv("JIRA_EMAIL", "")
        token = os.getenv("JIRA_API_TOKEN", "")
        project = os.getenv("JIRA_PROJECT_KEY", "")
        if not all([base, email, token]):
            return ToolResult(False, "Configure JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN in .env")

        action = args.get("action", "create")
        import base64

        auth = base64.b64encode(f"{email}:{token}".encode()).decode()
        headers = {
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        try:
            if action == "create":
                if not project:
                    return ToolResult(False, "Set JIRA_PROJECT_KEY in .env")
                payload = {
                    "fields": {
                        "project": {"key": project},
                        "summary": args.get("summary", "DARWIN worker task"),
                        "description": {
                            "type": "doc",
                            "version": 1,
                            "content": [
                                {
                                    "type": "paragraph",
                                    "content": [
                                        {
                                            "type": "text",
                                            "text": args.get("description", ""),
                                        }
                                    ],
                                }
                            ],
                        },
                        "issuetype": {"name": args.get("issue_type", "Task")},
                    }
                }
                url = f"{base}/rest/api/3/issue"
                data = json.dumps(payload).encode()
            elif action == "comment":
                key = args.get("issue_key", "")
                if not key:
                    return ToolResult(False, "issue_key required for comment")
                payload = {
                    "body": {
                        "type": "doc",
                        "version": 1,
                        "content": [
                            {
                                "type": "paragraph",
                                "content": [{"type": "text", "text": args.get("body", "")}],
                            }
                        ],
                    }
                }
                url = f"{base}/rest/api/3/issue/{key}/comment"
                data = json.dumps(payload).encode()
            else:
                return ToolResult(False, "action must be create or comment")

            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=30) as res:
                body = res.read().decode()
            return ToolResult(True, _trunc(body))
        except Exception as e:
            return ToolResult(False, str(e))


class SlackTool(Tool):
    name = "slack"
    description = "Post a message to Slack via incoming webhook. Requires SLACK_WEBHOOK_URL in .env. Args: text."

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        webhook = os.getenv("SLACK_WEBHOOK_URL", "")
        if not webhook:
            return ToolResult(False, "Set SLACK_WEBHOOK_URL in .env")
        text = args.get("text", "")
        if not text:
            return ToolResult(False, "Missing text")
        payload = json.dumps({"text": text}).encode()
        req = urllib.request.Request(
            webhook,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as res:
                return ToolResult(True, res.read().decode() or "ok")
        except Exception as e:
            return ToolResult(False, str(e))


class ScaffoldProjectTool(Tool):
    name = "scaffold_project"
    description = (
        "Create a deterministic starter project instead of inventing structure from scratch. "
        "Args: template ('python_cli'), package_name, commands optional list, overwrite optional bool."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        template = (args.get("template") or "python_cli").strip().lower()
        if template != "python_cli":
            return ToolResult(False, "Unsupported template. Use template='python_cli'.")

        package = _safe_package_name(args.get("package_name") or args.get("name") or "app")
        if not package:
            return ToolResult(False, "Invalid package_name")
        commands = args.get("commands") or ["count"]
        if isinstance(commands, str):
            commands = [commands]
        commands = [_safe_command_name(c) for c in commands]
        commands = [c for c in commands if c]
        if not commands:
            commands = ["count"]

        overwrite = bool(args.get("overwrite", False))
        files = _python_cli_scaffold_files(package, commands)
        written = []
        skipped = []
        for rel_path, content in files.items():
            path = resolve_workspace_path(ctx.workspace, rel_path)
            if not path:
                return ToolResult(False, f"Invalid generated path: {rel_path}")
            if os.path.exists(path) and not overwrite:
                skipped.append(rel_path)
                continue
            os.makedirs(os.path.dirname(path) or ctx.workspace, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            written.append(rel_path)

        output = [
            f"Scaffolded python_cli package '{package}'.",
            f"Commands: {', '.join(commands)}",
            f"Written: {len(written)}",
        ]
        if skipped:
            output.append(f"Skipped existing files: {', '.join(skipped)}")
        output.append("Next: run `python -m pip install -e .` then `python -m pytest -q tests`.")
        return ToolResult(True, "\n".join(output), {"package": package, "commands": commands, "written": written, "skipped": skipped})


class DarwinBuildTool(Tool):
    name = "darwin_build"
    description = (
        "Scaffold + evolve a new project from a task description (DARWIN architect + evolution). "
        "Args: task (str), iterations (default 15)."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        task = args.get("task", "")
        if not task:
            return ToolResult(False, "Missing task")
        iterations = int(args.get("iterations", 15))
        try:
            from ..autonomous.runner import AutonomousRunner

            orig = os.getcwd()
            os.chdir(ctx.workspace)
            try:
                runner = AutonomousRunner()
                project_path, ok = runner.run_task(task, iterations)
            finally:
                os.chdir(orig)
            return ToolResult(
                ok,
                f"Project at {project_path}, success={ok}",
                {"project_path": project_path},
            )
        except (Exception, SystemExit) as e:
            return ToolResult(False, str(e) or "darwin_build failed")


class DarwinEvolveTool(Tool):
    name = "darwin_evolve"
    description = (
        "Evolve an existing folder using goal.md. Args: path (relative), spec (default goal.md), iterations."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        rel = args.get("path", ".")
        path = resolve_workspace_path(ctx.workspace, rel)
        if not path:
            return ToolResult(False, "Invalid path")
        spec = args.get("spec", "goal.md")
        spec_path = resolve_workspace_path(path, spec)
        if not spec_path:
            return ToolResult(False, "Spec not found")
        iterations = int(args.get("iterations", 15))
        try:
            from ..autonomous.runner import AutonomousRunner

            runner = AutonomousRunner()
            ok = runner.run_spec(path, spec_path, iterations)
            return ToolResult(ok, f"Evolution complete success={ok}", {"path": path})
        except Exception as e:
            return ToolResult(False, str(e))


def build_default_registry() -> "ToolRegistry":
    from .registry import ToolRegistry
    from .docker_tool import DockerShellTool
    from .mcp_tool import McpListTool, McpCallTool
    from .browser_tool import BrowserFetchTool, BrowserActionTool, BrowserSessionInfoTool

    reg = ToolRegistry()
    for tool in [
        ShellTool(),
        DockerShellTool(),
        ProjectStatusTool(),
        ReadFileTool(),
        WriteFileTool(),
        AppendFileTool(),
        PatchFileTool(),
        ListDirTool(),
        SearchFilesTool(),
        RunChecksTool(),
        CredentialRequestTool(),
        WebFetchTool(),
        WebSearchTool(),
        BrowserFetchTool(),
        BrowserActionTool(),
        BrowserSessionInfoTool(),
        McpListTool(),
        McpCallTool(),
        GitTool(),
        GhPrTool(),
        AwsDeployTool(),
        JiraTool(),
        SlackTool(),
        ScaffoldProjectTool(),
        DarwinBuildTool(),
        DarwinEvolveTool(),
    ]:
        reg.register(tool)
    return reg


def _dedupe(items: List[str]) -> List[str]:
    seen = set()
    out = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _safe_package_name(name: str) -> str:
    name = re.sub(r"\W+", "_", str(name).strip().lower()).strip("_")
    if not name or not re.match(r"^[a-z_][a-z0-9_]*$", name):
        return ""
    return name


def _safe_command_name(name: str) -> str:
    name = str(name).strip().lower().replace("_", "-")
    name = re.sub(r"[^a-z0-9-]+", "-", name).strip("-")
    return name


def _python_cli_scaffold_files(package: str, commands: List[str]) -> Dict[str, str]:
    command_set = set(commands)
    supports_textkit = bool(command_set & {"count", "top-words", "summarize"})
    if supports_textkit:
        core = _textkit_core_py()
        cli = _textkit_cli_py(package)
        tests = _textkit_tests_py(package)
        readme_commands = """
```bash
python -m {package} count sample.txt
python -m {package} top-words sample.txt --limit 5
python -m {package} summarize sample.txt --sentences 2
```
""".format(package=package)
    else:
        core = _generic_core_py()
        cli = _generic_cli_py(package, commands)
        tests = _generic_tests_py(package)
        readme_commands = "\n".join(f"- `{cmd}`" for cmd in commands)

    return {
        "pyproject.toml": _pyproject_toml(package),
        f"{package}/__init__.py": f'"""Command line utilities for {package}."""\n\n__version__ = "0.1.0"\n',
        f"{package}/__main__.py": f"from .cli import main\n\n\nif __name__ == \"__main__\":\n    raise SystemExit(main())\n",
        f"{package}/cli.py": cli,
        f"{package}/core.py": core,
        "tests/test_cli.py": tests,
        "README.md": _readme_md(package, readme_commands),
        "WORKLOG.md": _worklog_md(package),
    }


def _pyproject_toml(package: str) -> str:
    return f"""[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "{package}"
version = "0.1.0"
description = "A small Python CLI project scaffolded by DARWIN."
readme = "README.md"
requires-python = ">=3.10"
dependencies = []

[project.optional-dependencies]
dev = ["pytest"]

[project.scripts]
{package} = "{package}.cli:main"

[tool.pytest.ini_options]
testpaths = ["tests"]
"""


def _textkit_core_py() -> str:
    return '''from __future__ import annotations

import re
from collections import Counter
from pathlib import Path


WORD_RE = re.compile(r"[A-Za-z0-9']+")
SENTENCE_RE = re.compile(r"(?<=[.!?])\\s+")


def read_text(path: str | Path) -> str:
    return Path(path).read_text(encoding="utf-8")


def word_counts(text: str) -> Counter[str]:
    return Counter(token.lower() for token in WORD_RE.findall(text))


def count_text(text: str) -> dict[str, int]:
    lines = text.splitlines()
    words = WORD_RE.findall(text)
    chars = len(text)
    return {"lines": len(lines), "words": len(words), "chars": chars}


def top_words_text(text: str, limit: int = 10) -> list[tuple[str, int]]:
    if limit < 1:
        raise ValueError("limit must be >= 1")
    return word_counts(text).most_common(limit)


def summarize_text(text: str, sentences: int = 2) -> str:
    if sentences < 1:
        raise ValueError("sentences must be >= 1")
    parts = [part.strip() for part in SENTENCE_RE.split(text.strip()) if part.strip()]
    return " ".join(parts[:sentences])


def count_file(path: str | Path) -> dict[str, int]:
    return count_text(read_text(path))


def top_words_file(path: str | Path, limit: int = 10) -> list[tuple[str, int]]:
    return top_words_text(read_text(path), limit)


def summarize_file(path: str | Path, sentences: int = 2) -> str:
    return summarize_text(read_text(path), sentences)
'''


def _textkit_cli_py(package: str) -> str:
    return f'''from __future__ import annotations

import argparse
import json
from typing import Sequence

from .core import count_file, summarize_file, top_words_file


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="{package}", description="Text file analysis utilities.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    count = subparsers.add_parser("count", help="Count lines, words, and characters.")
    count.add_argument("path")
    count.add_argument("--json", action="store_true", help="Emit JSON output.")

    top = subparsers.add_parser("top-words", help="Show most common words.")
    top.add_argument("path")
    top.add_argument("--limit", type=int, default=10)
    top.add_argument("--json", action="store_true", help="Emit JSON output.")

    summary = subparsers.add_parser("summarize", help="Return the first N sentences.")
    summary.add_argument("path")
    summary.add_argument("--sentences", type=int, default=2)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "count":
        result = count_file(args.path)
        if args.json:
            print(json.dumps(result, sort_keys=True))
        else:
            print(f"lines={{result['lines']}} words={{result['words']}} chars={{result['chars']}}")
        return 0

    if args.command == "top-words":
        result = top_words_file(args.path, args.limit)
        if args.json:
            print(json.dumps(result))
        else:
            for word, count in result:
                print(f"{{word}}\\t{{count}}")
        return 0

    if args.command == "summarize":
        print(summarize_file(args.path, args.sentences))
        return 0

    parser.error(f"unknown command: {{args.command}}")
    return 2
'''


def _textkit_tests_py(package: str) -> str:
    return f'''import json

from {package}.cli import main
from {package}.core import count_text, summarize_text, top_words_text


def test_count_text():
    assert count_text("One two\\nthree") == {{"lines": 2, "words": 3, "chars": 13}}


def test_top_words_text():
    assert top_words_text("red blue red green blue red", limit=2) == [("red", 3), ("blue", 2)]


def test_summarize_text():
    text = "First sentence. Second sentence! Third sentence?"
    assert summarize_text(text, sentences=2) == "First sentence. Second sentence!"


def test_cli_count_json(tmp_path, capsys):
    sample = tmp_path / "sample.txt"
    sample.write_text("One two\\nthree", encoding="utf-8")

    assert main(["count", str(sample), "--json"]) == 0

    assert json.loads(capsys.readouterr().out) == {{"lines": 2, "words": 3, "chars": 13}}


def test_cli_top_words(tmp_path, capsys):
    sample = tmp_path / "sample.txt"
    sample.write_text("red blue red", encoding="utf-8")

    assert main(["top-words", str(sample), "--limit", "1"]) == 0

    assert capsys.readouterr().out.strip() == "red\\t2"
'''


def _generic_core_py() -> str:
    return '''def run(value: str = "ok") -> str:
    return value
'''


def _generic_cli_py(package: str, commands: List[str]) -> str:
    command_literals = ", ".join(repr(c) for c in commands)
    return f'''from __future__ import annotations

import argparse
from typing import Sequence

from .core import run


COMMANDS = [{command_literals}]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="{package}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in COMMANDS:
        subparsers.add_parser(command)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command in COMMANDS:
        print(run(args.command))
        return 0
    return 2
'''


def _generic_tests_py(package: str) -> str:
    return f'''from {package}.cli import main
from {package}.core import run


def test_run():
    assert run("ok") == "ok"


def test_cli(capsys):
    assert main(["count"]) == 0
    assert capsys.readouterr().out.strip() == "count"
'''


def _readme_md(package: str, commands: str) -> str:
    return f"""# {package}

Deterministic Python CLI scaffold generated by DARWIN.

## Setup

```bash
python -m pip install -e .[dev]
```

## Test

```bash
python -m pytest -q tests
```

## Usage

{commands}
"""


def _worklog_md(package: str) -> str:
    return f"""# WORKLOG

## Goal
Build and verify the `{package}` Python CLI with deterministic project structure.

## Verification
- `python -m pip install -e .[dev]`
- `python -m pytest -q tests`
"""


def _ensure_venv(ctx: ToolContext) -> str:
    venv_path = resolve_workspace_path(ctx.workspace, ctx.venv_dir or ".darwin_venv")
    if not venv_path:
        return ""
    python_name = "python.exe" if os.name == "nt" else "python"
    python_path = os.path.join(venv_path, "Scripts" if os.name == "nt" else "bin", python_name)
    if os.path.isfile(python_path):
        return venv_path
    proc = subprocess.run(
        ["python", "-m", "venv", venv_path],
        cwd=ctx.workspace,
        capture_output=True,
        text=True,
        timeout=300,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        return ""
    return venv_path if os.path.isfile(python_path) else ""


def _blocked_venv_command(command: str) -> str:
    lowered = command.lower()
    blocked_patterns = [
        "python -m venv",
        "py -m venv",
        "virtualenv",
        "scripts\\activate",
        "scripts/activate",
        "activate.bat",
        "activate.ps1",
        "source .venv",
        "source venv",
    ]
    if any(pattern in lowered for pattern in blocked_patterns):
        return (
            "Blocked in --venv mode: do not create or activate another virtualenv. "
            "DARWIN already routes commands through the workspace venv. Use "
            "'python -m pip install ...' and 'python -m pytest ...' instead."
        )
    if re.search(r"\bpip\s+install\b.*\s--user\b", lowered):
        return "Blocked in --venv mode: do not install packages with --user."
    return ""


def _normalize_venv_command(command: str) -> str:
    stripped = command.strip()
    lowered = stripped.lower()
    if lowered.startswith("pip "):
        return "python -m " + stripped
    if lowered == "pytest" or lowered.startswith("pytest "):
        return "python -m " + stripped
    return command


def _venv_env(env: Dict[str, str], venv_path: str, cwd: str, workspace: str) -> Dict[str, str]:
    bin_dir = os.path.join(venv_path, "Scripts" if os.name == "nt" else "bin")
    env["VIRTUAL_ENV"] = venv_path
    env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    pythonpath = os.pathsep.join([cwd, workspace])
    if env.get("PYTHONPATH"):
        pythonpath += os.pathsep + env["PYTHONPATH"]
    env["PYTHONPATH"] = pythonpath
    env.pop("PYTHONHOME", None)
    return env
