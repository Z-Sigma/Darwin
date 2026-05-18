import os
import subprocess
import sys
import time
import traceback
from typing import Optional, Tuple

from ..architect import DarwinArchitect
from ..interface.repository_parser import RepositoryParser
from ..interface.sandbox_executor import SandboxExecutor
from ..mutation.operators.structural import StructuralMutationOperator
from ..orchestrator import DarwinOrchestrator
from ..schemas import DarwinConfig, SearchBudget
from ..utils.config_parser import MarkdownConfigParser
from ..utils.env_checker import check_env
from ..utils.persistence import persist_snapshot
from .self_healer import SelfHealer


class AutonomousRunner:
    """
    Walk-away mode: assign a task, leave, and let DARWIN build, evolve,
    self-heal engine/project failures, and persist improvements to disk.
    """

    def __init__(
        self,
        *,
        max_engine_reboots: int = 8,
        max_project_heals: int = 25,
        max_verify_attempts: int = 15,
    ):
        check_env(autonomous=True)
        self.api_key = os.getenv("GROQ_API_KEY", "")
        self.model = os.getenv("ARCHITECT_MODEL", "llama-3.3-70b-versatile")
        base_url = "https://api.groq.com/openai/v1" if os.getenv("LLM_PROVIDER") == "groq" else None
        self.healer = SelfHealer(self.api_key, self.model, base_url or "https://api.groq.com/openai/v1")
        self.architect = DarwinArchitect(self.api_key, self.model, base_url)
        self.max_engine_reboots = max_engine_reboots
        self.max_project_heals = max_project_heals
        self.max_verify_attempts = max_verify_attempts
        self._project_heals = 0
        self._engine_reboots = 0
        self._last_elites = None

    def run_task(self, task: str, iterations: int = 10) -> Tuple[str, bool]:
        print("\n[AUTONOMOUS] Task mode — no human input required.")
        for attempt in range(1, self.max_engine_reboots + 1):
            try:
                project_path, ok = self._run_task_inner(task, iterations)
                if ok:
                    return project_path, True
                if self._project_heals >= self.max_project_heals:
                    print("[AUTONOMOUS] Project heal budget exhausted.")
                    return project_path, False
            except Exception:
                if not self._try_heal_engine():
                    raise
                self._engine_reboots += 1
                print(f"[AUTONOMOUS] Engine reboot {self._engine_reboots}/{self.max_engine_reboots}")
                time.sleep(2)
        return "", False

    def run_spec(self, path: str, spec: str, iterations: int = 10) -> bool:
        print("\n[AUTONOMOUS] Spec mode — evolving existing project.")
        path = os.path.abspath(path)
        for attempt in range(1, self.max_engine_reboots + 1):
            try:
                return self._run_spec_inner(path, spec, iterations)
            except Exception:
                if not self._try_heal_engine():
                    raise
                self._engine_reboots += 1
                time.sleep(2)
        return False

    def run_self(self, spec_path: str, iterations: int = 20) -> bool:
        """
        Recursive self-improvement: evolve the DARWIN engine's own source tree.
        """
        root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        spec_path = os.path.abspath(spec_path)
        if not os.path.exists(spec_path):
            goal = os.path.join(root, "goal_self.md")
            self._write_default_self_goal(goal)
            spec_path = goal
            print(f"[AUTONOMOUS] Created default self-improvement spec: {goal}")

        print(f"\n[AUTONOMOUS] Self-evolution mode — target: {root}")
        return self.run_spec(root, spec_path, iterations)

    def _run_task_inner(self, task: str, iterations: int) -> Tuple[str, bool]:
        project_path, elites = self.architect.build_and_evolve(
            task,
            iterations,
            persist_improvements=True,
            autonomous_heal=True,
            healer=self.healer,
            heal_budget=self.max_project_heals,
            on_heal=lambda: setattr(self, "_project_heals", self._project_heals + 1),
        )
        if elites:
            persist_snapshot(elites[0].snapshot, project_path)

        with open(os.path.join(project_path, "goal.md"), "r", encoding="utf-8") as f:
            spec = f.read()
        parser = MarkdownConfigParser()
        _, _, command, setup_command = parser.parse(spec)

        ok = self._heal_until_pass(project_path, command, setup_command)
        return project_path, ok

    def _run_spec_inner(self, path: str, spec: str, iterations: int) -> bool:
        spec_file = spec
        if not os.path.isabs(spec_file):
            candidate = os.path.join(path, spec)
            if os.path.exists(candidate):
                spec_file = candidate
            else:
                candidate_goal = os.path.join(path, "goal.md")
                if os.path.exists(candidate_goal):
                    spec_file = candidate_goal
                else:
                    raise FileNotFoundError(f"Spec file '{spec}' not found in project '{path}'.")

        with open(spec_file, "r", encoding="utf-8") as f:
            md_content = f.read()

        parser = MarkdownConfigParser()
        prompt, fitness_config, command, setup_command = parser.parse(md_content)

        if setup_command:
            self._run_setup(path, setup_command)

        config = DarwinConfig(
            domain="custom",
            fitness_config=fitness_config,
            operators=[StructuralMutationOperator("autonomous_mutator", prompt)],
            behavior_dims={s.name: 10 for s in fitness_config["scorers"]},
            budget=SearchBudget(max_iterations=iterations),
            meta_config={},
            sandbox_config={},
        )

        orchestrator = DarwinOrchestrator(
            config,
            path,
            persist_improvements=True,
            autonomous_heal=True,
            healer=self.healer,
            heal_budget=self.max_project_heals - self._project_heals,
            on_heal=lambda: setattr(self, "_project_heals", self._project_heals + 1),
        )
        self._last_elites = orchestrator.run(command)
        if self._last_elites:
            persist_snapshot(self._last_elites[0].snapshot, path)

        return self._heal_until_pass(path, command, setup_command)

    def _heal_until_pass(self, repo_path: str, command: str, setup_command: Optional[str]) -> bool:
        if not command:
            return True

        for attempt in range(1, self.max_verify_attempts + 1):
            if setup_command:
                self._run_setup(repo_path, setup_command)

            result = SandboxExecutor().run(
                RepositoryParser(repo_path).parse(),
                command,
                repo_path,
            )
            if result.success:
                print(f"[AUTONOMOUS] Verification passed on attempt {attempt}.")
                return True

            err = (result.stderr or result.stdout or "").strip()
            print(f"[AUTONOMOUS] Verification failed ({attempt}/{self.max_verify_attempts}).")
            if err:
                print("\n".join(err.split("\n")[-8:]))

            if self._project_heals >= self.max_project_heals:
                return False

            healed = self.healer.heal_project_execution(
                repo_path, command, result.stderr or "", result.stdout or ""
            )
            self._project_heals += 1
            if not healed:
                if self.healer.heal_engine_traceback(err):
                    continue
                print("[AUTONOMOUS] Could not auto-heal this failure.")
                time.sleep(1)
            else:
                persist_snapshot(RepositoryParser(repo_path).parse(), repo_path)

        return False

    def _run_setup(self, path: str, setup_command: str) -> None:
        print(f"[AUTONOMOUS] Setup: {setup_command}")
        proc = subprocess.run(
            setup_command,
            shell=True,
            cwd=path,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            print("[AUTONOMOUS] Setup failed — attempting heal...")
            self.healer.heal_project_execution(
                path, setup_command, proc.stderr or "", proc.stdout or ""
            )
            self._project_heals += 1

    def _try_heal_engine(self) -> bool:
        tb = traceback.format_exc()
        sys.stderr.write(tb)
        if not self.api_key:
            print("[AUTONOMOUS] Cannot heal engine: GROQ_API_KEY missing.")
            return False
        if self._engine_reboots >= self.max_engine_reboots:
            return False
        return self.healer.heal_engine_traceback(tb)

    def _write_default_self_goal(self, path: str) -> None:
        content = """# Background
DARWIN is an autonomous evolutionary code-improvement engine. Improve reliability, clarity, and robustness of the `darwin/` package.

# Success Criteria
- `python -m darwin.cli --help` exits 0
- Core modules import without error
- Autonomous and orchestrator paths remain functional

# Strategy
- Prefer small, targeted fixes over large rewrites
- Keep public CLI behavior stable
- Fix real bugs exposed by execution failures

# Fitness
- test: 1.0

# Setup
`pip install -e . 2>nul || pip install -e .`

# Command
`python -c "import darwin; from darwin.orchestrator import DarwinOrchestrator; from darwin.autonomous import AutonomousRunner; print('ok')"`
"""
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
