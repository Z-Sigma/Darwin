"""
Sentry: auto-reboot DARWIN on engine crashes and worker failures.
Recommended entry for walk-away worker:

  python sentry.py --worker --task "Build and deploy my app end-to-end"
"""
import sys
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
if hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

import os
import subprocess
import time

from darwin.autonomous.self_healer import SelfHealer
from darwin.utils.env_checker import check_env


def load_env():
    env_vars = {}
    if os.path.exists(".env"):
        with open(".env", "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env_vars[k.strip()] = v.strip().strip('"').strip("'")
    return env_vars


def is_worker_mode(args: list) -> bool:
    return "--worker" in args


def worker_workspace(args: list) -> str:
    for i, a in enumerate(args):
        if a == "--workspace" and i + 1 < len(args):
            return os.path.abspath(args[i + 1])
    return os.path.abspath(os.path.join(os.getcwd(), "darwin_workspace"))


def main():
    check_env(autonomous=True)
    env = load_env()
    api_key = env.get("GROQ_API_KEY") or os.getenv("GROQ_API_KEY")
    model = env.get("ARCHITECT_MODEL", "llama-3.3-70b-versatile")
    healer = SelfHealer(api_key, model)

    args = sys.argv[1:]
    if not args:
        args = ["--worker", "--help"]
    # Prevent nested sentry loops
    args = [a for a in args if a != "--sentry"]
    worker = is_worker_mode(args)
    cmd = [sys.executable, "-m", "darwin.cli"] + args

    max_reboots = int(os.getenv("SENTRY_MAX_REBOOTS", "10" if worker else "8"))
    workspace = worker_workspace(args) if worker else os.getcwd()

    for reboot in range(max_reboots):
        mode = "WORKER" if worker else "DARWIN"
        print(f"\n{'=' * 55}\n[SENTRY] Booting {mode} ({reboot + 1}/{max_reboots})\n{'=' * 55}")

        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        if proc.stdout:
            print(proc.stdout, end="")
        if proc.stderr:
            sys.stderr.write(proc.stderr)

        if proc.returncode == 0:
            print(f"\n[SENTRY] {mode} completed successfully.")
            sys.exit(0)

        err = (proc.stderr or "") + (proc.stdout or "")

        if "GROQ_API_KEY" in err and "not" in err.lower():
            print("\n[SENTRY] Missing GROQ_API_KEY in .env.")
            sys.exit(1)

        healed = False
        if healer.heal_engine_traceback(err):
            print("[SENTRY] Engine self-heal applied.")
            healed = True

        if worker and not healed:
            # Try healing project/workspace code from failure output
            report = os.path.join(workspace, "WORKER_REPORT.md")
            goal_candidates = [
                os.path.join(workspace, "goal.md"),
                os.path.join(workspace, "evolved_project", "goal.md"),
            ]
            command = "python -m pytest -q"
            for g in goal_candidates:
                if os.path.isfile(g):
                    try:
                        from darwin.utils.config_parser import MarkdownConfigParser
                        with open(g, encoding="utf-8") as f:
                            _, _, command, _ = MarkdownConfigParser().parse(f.read())
                    except Exception:
                        pass
                    break
            if healer.heal_project_execution(workspace, command, proc.stderr or "", proc.stdout or ""):
                print("[SENTRY] Workspace self-heal applied.")
                healed = True

        if healed:
            print("[SENTRY] Rebooting in 3s...")
            time.sleep(3)
            continue

        if worker:
            print(f"[SENTRY] Worker failed (exit {proc.returncode}). Full reboot in 5s...")
            time.sleep(5)
            continue

        print(f"\n[SENTRY] Stopped (exit {proc.returncode}). No patch applied.")
        sys.exit(proc.returncode)

    print("\n[SENTRY] Maximum reboot budget reached.")
    sys.exit(1)


if __name__ == "__main__":
    main()
