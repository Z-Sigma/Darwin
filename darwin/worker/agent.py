import json
import os
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

from openai import OpenAI

from ..tools import ToolContext, build_default_registry
from ..utils.env_checker import check_env


SYSTEM_PROMPT = """You are DARWIN Worker — a fully autonomous senior software engineer.

You receive a high-level task and must deliver it END-TO-END without asking the user questions.
You own: research, planning, implementation, testing, git, PRs, deployment hooks, and status updates.

## Process
1. Understand the task and define success criteria (tests, URLs, metrics, deliverables).
2. Research using web_search, web_fetch, browser_fetch (logged-in sites), mcp_call (external tools).
3. Implement using write_file, shell / docker_shell, darwin_build, darwin_evolve.
4. Verify with shell or docker_shell (prefer docker_shell when isolation is enabled). Fix failures yourself.
5. Communicate progress: slack (status), jira (ticket updates) when configured.
6. Ship: git commit, github_pr, aws_deploy when the task requires it.
7. Call action "finish" only when the task is truly done.

## Response format (JSON only, no markdown fences)
{
  "thought": "brief reasoning",
  "action": "<tool_name | finish>",
  "args": { ... }
}

For completion:
{
  "thought": "why done",
  "action": "finish",
  "summary": "what was built and how to use it",
  "deliverables": ["paths or URLs"],
  "success": true
}

## Rules
- Prefer small iterative steps; run shell to verify after major changes.
- Never give up after one error — diagnose, patch, retry.
- Use darwin_build for greenfield apps; darwin_evolve to improve existing code.
- For product tradeoffs, document assumptions in a WORKLOG.md via write_file.
- Do not request user input. Make reasonable assumptions and note them in WORKLOG.md.
- Use mcp_list / mcp_call for MCP servers defined in .darwin/mcp.json.
- Use browser_fetch for authenticated docs (GitHub, Jira web) when a session exists.
- Use docker_shell for risky or dependency-heavy commands when Docker mode is on.
- If venv mode is enabled, shell and run_checks use the workspace virtualenv automatically; install Python dependencies there instead of globally.
- If a required credential is missing during the run, call request_credentials with only variable names and a reason. Never ask the user to paste secret values into the prompt.
- For greenfield Python CLI/package tasks, call scaffold_project first instead of manually creating folders and files.
"""

SYSTEM_PROMPT += """

## Walk-away autonomy addendum
- Start with project_status unless the task is obviously greenfield in an empty workspace.
- Create or update WORKLOG.md with assumptions, plan, verification commands, and progress.
- Use patch_file for small edits, write_file for complete files, and append_file for logs.
- Verify with run_checks or shell/docker_shell after meaningful changes. Fix failures and rerun checks.
- Before finish, you must have a recent successful run_checks or shell/docker_shell verification relevant to the task.
- If verification cannot run because of missing credentials or external services, document exactly why in WORKLOG.md and finish with success=false unless the task only required local code changes.
- If you create an app, include a README with run/test instructions and at least one deterministic verification path.
- For Python CLI projects, prefer scaffold_project with template="python_cli", then adapt the generated code with patch_file/write_file only after reading relevant files.
- For integrations, map missing credentials to variable names and use request_credentials mid-run. Examples: Slack needs SLACK_WEBHOOK_URL; Jira needs JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN, optionally JIRA_PROJECT_KEY; AWS deploy needs AWS_DEPLOY_COMMAND plus normal AWS environment/profile; GitHub PR needs gh auth or GH_TOKEN.
"""


class WorkerAgent:
    def __init__(
        self,
        workspace: str,
        *,
        model: Optional[str] = None,
        max_steps: int = 80,
        allow_git_push: bool = False,
        allow_git_commit: bool = True,
        use_docker: bool = False,
        docker_image: Optional[str] = None,
        use_venv: bool = False,
        venv_dir: str = ".darwin_venv",
        mcp_config_path: Optional[str] = None,
        browser_profile_dir: Optional[str] = None,
    ):
        check_env(autonomous=True)
        self.workspace = os.path.abspath(workspace)
        os.makedirs(self.workspace, exist_ok=True)
        self.max_steps = max_steps
        self.model = model or os.getenv("WORKER_MODEL") or os.getenv("ARCHITECT_MODEL", "llama-3.3-70b-versatile")
        api_key = os.getenv("GROQ_API_KEY", "")
        base_url = "https://api.groq.com/openai/v1" if os.getenv("LLM_PROVIDER") == "groq" else None
        self.client = OpenAI(api_key=api_key, base_url=base_url)
        self.registry = build_default_registry()
        self._ensure_mcp_config(mcp_config_path)
        profile = browser_profile_dir or os.path.join(self.workspace, ".darwin_worker", "browser_profile")
        self.ctx = ToolContext(
            workspace=self.workspace,
            allow_git_push=allow_git_push,
            allow_git_commit=allow_git_commit,
            use_docker=use_docker,
            docker_image=docker_image or os.getenv("DARWIN_DOCKER_IMAGE", "python:3.12-slim"),
            use_venv=use_venv,
            venv_dir=venv_dir,
            mcp_config_path=mcp_config_path or os.path.join(self.workspace, ".darwin", "mcp.json"),
            browser_profile_dir=profile,
        )
        self.log_path = os.path.join(self.workspace, ".darwin_worker", "session.jsonl")
        self._last_successful_check: Optional[Dict[str, Any]] = None
        self._failure_counts: Dict[str, int] = {}
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        if use_docker:
            print("[WORKER] Docker isolation ON - shell routes to docker_shell unless force_host=true")
        elif use_venv:
            print(f"[WORKER] Python venv ON - shell uses {venv_dir} unless force_host=true")

    def run(self, task: str) -> Dict[str, Any]:
        print(f"\n[WORKER] Workspace: {self.workspace}")
        print(f"[WORKER] Model: {self.model} | Max steps: {self.max_steps}")
        print(f"[WORKER] Task: {task[:200]}{'...' if len(task) > 200 else ''}\n")

        tools_doc = self.registry.describe_all()
        messages: List[Dict[str, str]] = [
            {"role": "system", "content": SYSTEM_PROMPT + "\n\n## Available tools\n" + tools_doc},
            {
                "role": "user",
                "content": (
                    f"TASK:\n{task}\n\n"
                    f"Workspace root: {self.workspace}\n"
                    "Operate autonomously. Start with project_status, then write WORKLOG.md "
                    "with success criteria and a short plan before making implementation changes."
                ),
            },
        ]

        final: Dict[str, Any] = {"success": False, "summary": "", "steps": 0}

        try:
            final = self._run_loop(task, messages, final)
        finally:
            mgr = self.ctx._mcp_manager
            if mgr is not None:
                try:
                    mgr.close_all()
                except Exception:
                    pass

        self._write_report(task, final)
        return final

    def _run_loop(self, task: str, messages: List[Dict[str, str]], final: Dict[str, Any]) -> Dict[str, Any]:
        for step in range(1, self.max_steps + 1):
            print(f"\n--- Worker step {step}/{self.max_steps} ---")
            try:
                action = self._next_action(messages)
            except RuntimeError as e:
                final["summary"] = str(e)
                print(f"\n[WORKER] Stopping: {e}")
                break
            if not action:
                messages.append(
                    {
                        "role": "user",
                        "content": "Invalid JSON. Reply with valid JSON only.",
                    }
                )
                continue

            thought = action.get("thought", "")
            if thought:
                print(f"Thought: {thought[:300]}")

            act = action.get("action", "")
            if act == "finish":
                if not self._finish_allowed(action):
                    obs = (
                        "finish rejected: no recent successful verification was recorded. "
                        "Run run_checks or a relevant shell/docker_shell verification first. "
                        "If verification is impossible, update WORKLOG.md and finish with success=false."
                    )
                    print(f"[WORKER] {obs}")
                    self._log(step, action, obs)
                    messages.append({"role": "assistant", "content": json.dumps(action)})
                    messages.append({"role": "user", "content": obs + "\nContinue with the next JSON action."})
                    messages = self._trim_messages(messages)
                    continue
                final = {
                    "success": bool(action.get("success", True)),
                    "summary": action.get("summary", ""),
                    "deliverables": action.get("deliverables", []),
                    "steps": step,
                    "verification": self._last_successful_check,
                }
                self._log(step, action, None)
                print(f"\n[WORKER] Finished: {final['summary'][:500]}")
                break

            args = action.get("args") or {}
            if act not in self.registry.names():
                obs = f"Unknown tool '{act}'. Available: {', '.join(self.registry.names())}"
                result_ok = False
            else:
                print(f"Tool: {act}({json.dumps(args)[:200]})")
                tool_result = self.registry.execute(act, args, self.ctx)
                result_ok = tool_result.ok
                obs = f"ok={tool_result.ok}\n{tool_result.output}"
                if tool_result.data:
                    obs += f"\ndata={json.dumps(tool_result.data)}"
                self._record_verification(act, args, tool_result)
                guidance = self._failure_guidance(act, args, tool_result, obs)
                if guidance:
                    obs += "\n\n" + guidance

            self._log(step, action, obs)
            preview = obs[:600] + ("..." if len(obs) > 600 else "")
            print(f"Result: {preview}")

            messages.append({"role": "assistant", "content": json.dumps(action)})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Tool result for {act}:\n{obs[:4000]}\n\n"
                        "Continue toward the task. If implementation changed, verify it. Next JSON action."
                    ),
                }
            )
            messages = self._trim_messages(messages)

            if step == self.max_steps:
                final["summary"] = "Step budget exhausted."
                final["steps"] = step
        else:
            final["steps"] = self.max_steps
        return final

    def _trim_messages(self, messages: List[Dict[str, str]], keep: int = 14) -> List[Dict[str, str]]:
        """Keep system prompt + first user task + recent turns to avoid TPM overflow."""
        if len(messages) <= keep + 2:
            return messages
        head = messages[:2]
        tail = messages[-(keep):]
        return head + tail

    def _ensure_mcp_config(self, mcp_config_path: Optional[str]) -> None:
        path = mcp_config_path or os.path.join(self.workspace, ".darwin", "mcp.json")
        if os.path.isfile(path):
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        template = {
            "servers": {
                "filesystem": {
                    "command": "npx",
                    "args": ["-y", "@modelcontextprotocol/server-filesystem", self.workspace],
                }
            }
        }
        import json as _json
        with open(path, "w", encoding="utf-8") as f:
            _json.dump(template, f, indent=2)
        print(f"[WORKER] Created MCP config template: {path}")

    def _next_action(self, messages: List[Dict[str, str]]) -> Optional[Dict[str, Any]]:
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                response_format={"type": "json_object"},
                temperature=0.2,
            )
            raw = response.choices[0].message.content or ""
        except Exception as e:
            err = str(e)
            print(f"[WORKER] LLM error: {err}")
            if "rate_limit" in err.lower() or "429" in err:
                raise RuntimeError(
                    "Groq rate limit hit. Wait for quota reset, upgrade tier, or set "
                    "WORKER_MODEL=llama-3.1-8b-instant in .env"
                ) from e
            return None
        return self._parse_json(raw)

    def _record_verification(self, act: str, args: Dict[str, Any], result: Any) -> None:
        if not result.ok:
            return
        if act == "run_checks":
            self._last_successful_check = {
                "tool": act,
                "commands": args.get("commands"),
                "cwd": args.get("cwd", "."),
            }
            return
        if act in {"shell", "docker_shell"}:
            command = str(args.get("command", ""))
            if self._looks_like_verification(command):
                self._last_successful_check = {
                    "tool": act,
                    "command": command,
                    "cwd": args.get("cwd", "."),
                }

    def _looks_like_verification(self, command: str) -> bool:
        markers = [
            "test",
            "pytest",
            "unittest",
            "vitest",
            "jest",
            "playwright",
            "cargo test",
            "go test",
            "mvn test",
            "gradle test",
            "npm run build",
            "python verify",
            "node verify",
        ]
        lowered = command.lower()
        return any(marker in lowered for marker in markers)

    def _failure_guidance(self, act: str, args: Dict[str, Any], result: Any, obs: str) -> str:
        if result.ok:
            self._failure_counts.clear()
            return ""
        if act not in {"shell", "docker_shell", "run_checks"}:
            return ""

        key = self._failure_key(act, args)
        self._failure_counts[key] = self._failure_counts.get(key, 0) + 1
        count = self._failure_counts[key]
        lowered = obs.lower()
        advice = []

        if count >= 2:
            advice.append(
                "DARWIN recovery instruction: this verification has failed repeatedly. "
                "Before editing again, inspect the imported module and the failing tests with "
                "read_file/list_dir/search_code. Do not keep patching from memory."
            )
        if "import file mismatch" in lowered or "imported module" in lowered:
            advice.append(
                "DARWIN recovery instruction: resolve the package/module name collision. "
                "Remove or rename the conflicting module, then run tests through run_checks."
            )
        if "collected 0 items" in lowered or "no tests ran" in lowered:
            advice.append(
                "DARWIN recovery instruction: create tests under a tests/ directory with names "
                "like test_*.py, then run `python -m pytest -q tests`."
            )
        if "filenotfounderror" in lowered and "test" in lowered:
            advice.append(
                "DARWIN recovery instruction: use pytest tmp_path fixtures or create test input "
                "inside the test before calling code. Do not rely on ambient files in the workspace."
            )

        return "\n".join(_dedupe(advice))

    def _failure_key(self, act: str, args: Dict[str, Any]) -> str:
        if act == "run_checks":
            commands = args.get("commands")
            if isinstance(commands, list):
                return act + ":" + "|".join(str(c) for c in commands)
            return act + ":" + str(commands)
        return act + ":" + str(args.get("command", ""))

    def _finish_allowed(self, action: Dict[str, Any]) -> bool:
        if not bool(action.get("success", True)):
            return True
        return self._last_successful_check is not None

    def _parse_json(self, raw: str) -> Optional[Dict[str, Any]]:
        raw = raw.strip()
        if "```" in raw:
            m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, re.S)
            if m:
                raw = m.group(1)
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            start = raw.find("{")
            end = raw.rfind("}")
            if start >= 0 and end > start:
                try:
                    return json.loads(raw[start : end + 1])
                except json.JSONDecodeError:
                    return None
        return None

    def _log(self, step: int, action: dict, observation: Optional[str]) -> None:
        entry = {
            "ts": datetime.utcnow().isoformat() + "Z",
            "step": step,
            "action": action,
            "observation": (observation or "")[:8000],
        }
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    def _write_report(self, task: str, final: Dict[str, Any]) -> None:
        report_path = os.path.join(self.workspace, "WORKER_REPORT.md")
        lines = [
            "# DARWIN Worker Report",
            f"\n**Task:** {task}\n",
            f"**Success:** {final.get('success')}\n",
            f"**Steps:** {final.get('steps')}\n",
            f"\n## Summary\n{final.get('summary', '')}\n",
        ]
        deliverables = final.get("deliverables") or []
        if deliverables:
            lines.append("\n## Deliverables\n")
            for d in deliverables:
                lines.append(f"- {d}\n")
        verification = final.get("verification")
        if verification:
            lines.append("\n## Verification\n")
            lines.append(f"```json\n{json.dumps(verification, indent=2)}\n```\n")
        lines.append(f"\n_Log: {self.log_path}_\n")
        with open(report_path, "w", encoding="utf-8") as f:
            f.write("".join(lines))
        print(f"[WORKER] Report written to {report_path}")


def _dedupe(items: List[str]) -> List[str]:
    seen = set()
    out = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out
