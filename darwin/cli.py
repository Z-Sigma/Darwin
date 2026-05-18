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

import argparse
import os
from .orchestrator import DarwinOrchestrator
from .utils.config_parser import MarkdownConfigParser
from .utils.env_checker import check_env
from .schemas import DarwinConfig, SearchBudget
from .mutation.operators.structural import StructuralMutationOperator

def main():
    # 0. Check Environment
    check_env()
    
    parser = argparse.ArgumentParser(description="DARWIN Universal CLI")
    parser.add_argument("--path", help="Path to the repository/folder")
    parser.add_argument("--spec", help="Path to the Markdown spec file (goal.md)")
    parser.add_argument("--task", help="Task description for Architect to build from scratch")
    parser.add_argument("--iterations", type=int, default=10, help="Number of search iterations")
    parser.add_argument(
        "--autonomous",
        action="store_true",
        help="Walk-away mode: self-heal failures and persist improvements without prompts",
    )
    parser.add_argument(
        "--self",
        action="store_true",
        help="Recursively evolve the DARWIN engine source (use with --autonomous and optional --spec)",
    )
    parser.add_argument("--max-heals", type=int, default=25, help="Max autonomous repair attempts")
    parser.add_argument(
        "--worker",
        action="store_true",
        help="Full autonomous worker: web, shell, git, PR, AWS, Jira, Slack, end-to-end delivery",
    )
    parser.add_argument(
        "--workspace",
        help="Worker workspace directory (default: ./darwin_workspace)",
    )
    parser.add_argument("--max-steps", type=int, default=80, help="Max worker agent steps")
    parser.add_argument("--allow-push", action="store_true", help="Allow worker to git push")
    parser.add_argument("--no-commit", action="store_true", help="Disable worker git commits")
    parser.add_argument(
        "--docker",
        action="store_true",
        help="Run shell commands in Docker containers (isolated)",
    )
    parser.add_argument("--docker-image", default=None, help="Docker image for --docker (default python:3.12-slim)")
    parser.add_argument(
        "--venv",
        action="store_true",
        help="Run worker shell/check commands through a workspace-local Python virtualenv",
    )
    parser.add_argument("--venv-dir", default=".darwin_venv", help="Virtualenv directory for --venv")
    parser.add_argument("--mcp-config", help="Path to MCP servers JSON config")
    parser.add_argument(
        "--browser-login",
        metavar="URL",
        help="Open browser to log in and save session (run once before worker)",
    )
    parser.add_argument(
        "--browser-wait",
        type=int,
        default=120,
        help="Seconds to wait during --browser-login (default 120)",
    )
    parser.add_argument(
        "--sentry",
        action="store_true",
        help="Wrap run with auto-reboot on crashes (use with --worker)",
    )
    
    args = parser.parse_args()
 
    if args.browser_login:
        from .tools.browser_tool import save_browser_session
        workspace = os.path.abspath(args.workspace or os.path.join(os.getcwd(), "darwin_workspace"))
        profile = os.path.join(workspace, ".darwin_worker", "browser_profile")
        os.makedirs(profile, exist_ok=True)
        print(f"Saving browser session to {profile}")
        try:
            path = save_browser_session(
                args.browser_login,
                profile,
                headed=True,
                wait_seconds=args.browser_wait,
            )
            print(f"Session saved: {path}")
            raise SystemExit(0)
        except Exception as e:
            print(f"Browser login failed: {e}")
            print("Install: pip install playwright && playwright install chromium")
            raise SystemExit(1)

    if args.worker and args.sentry:
        import subprocess
        import sys
        cmd = [sys.executable, "sentry.py"] + sys.argv[1:]
        # avoid recursive sentry
        filtered = [a for a in cmd if a != "--sentry"]
        raise SystemExit(subprocess.call(filtered))

    if args.worker:
        if not args.task:
            print("Error: --worker requires --task \"your end-to-end task description\"")
            raise SystemExit(1)
        from .worker import WorkerAgent
        workspace = os.path.abspath(args.workspace or os.path.join(os.getcwd(), "darwin_workspace"))
        agent = WorkerAgent(
            workspace,
            max_steps=args.max_steps,
            allow_git_push=args.allow_push,
            allow_git_commit=not args.no_commit,
            use_docker=args.docker,
            docker_image=args.docker_image,
            use_venv=args.venv,
            venv_dir=args.venv_dir,
            mcp_config_path=args.mcp_config,
        )
        result = agent.run(args.task)
        raise SystemExit(0 if result.get("success") else 1)

    if args.autonomous or args.self:
        from .autonomous import AutonomousRunner
        runner = AutonomousRunner(max_project_heals=args.max_heals)
        if args.self:
            spec = args.spec or os.path.join(os.getcwd(), "goal_self.md")
            ok = runner.run_self(spec, args.iterations)
            raise SystemExit(0 if ok else 1)
        if args.task:
            _, ok = runner.run_task(args.task, args.iterations)
            raise SystemExit(0 if ok else 1)
        if args.path and args.spec:
            ok = runner.run_spec(args.path, args.spec, args.iterations)
            raise SystemExit(0 if ok else 1)
        print("Error: --autonomous requires --task, or --path + --spec, or --self.")
        raise SystemExit(1)

    # 1. ARCHITECT MODE (Planning from scratch)
    if args.task:
        from .architect import DarwinArchitect
        api_key = os.getenv("GROQ_API_KEY")
        model = os.getenv("ARCHITECT_MODEL", "llama-3.3-70b-versatile")
        base_url = "https://api.groq.com/openai/v1" if os.getenv("LLM_PROVIDER") == "groq" else None
        
        architect = DarwinArchitect(api_key, model, base_url)
        project_path, elites = architect.build_and_evolve(args.task, args.iterations)
        print(f"\nPRODUCTION READY: Project & DevOps Stack Initialized at {project_path}")
        
        # 6. Universal Live Verification
        print("\nLIVE VERIFICATION: Running final smoke tests...")
        import subprocess
        
        # Python
        v_py = os.path.join(project_path, "verify.py")
        if os.path.exists(v_py):
            subprocess.run(["python", v_py], cwd=project_path)
            
        # Node.js
        v_js = os.path.join(project_path, "verify.js")
        if os.path.exists(v_js):
            subprocess.run(["node", v_js], cwd=project_path, shell=True)
            
        # Go
        v_go = os.path.join(project_path, "verify.go")
        if os.path.exists(v_go):
            subprocess.run(["go", "run", v_go], cwd=project_path)
            
        return

    # 2. SPEC MODE (Improving existing code)
    if not args.path or not args.spec:
        print("Error: For Spec mode, both --path and --spec are required. Or use --task.")
        return

    # 1. Parse the Markdown Spec
    with open(args.spec, 'r') as f:
        md_content = f.read()
    
    parser_tool = MarkdownConfigParser()
    prompt, fitness_config, command, setup_command = parser_tool.parse(md_content)

    if setup_command:
        import subprocess
        print(f"SETUP: Running stack-specific preparation: {setup_command}")
        try:
            subprocess.run(setup_command, shell=True, check=True, cwd=args.path)
        except Exception as e:
            print(f"WARNING: Setup failed: {e}")

    # 2. Build Config
    # We create a generic StructuralMutationOperator using the prompt from MD
    config = DarwinConfig(
        domain="custom",
        fitness_config=fitness_config,
        operators=[
            StructuralMutationOperator("universal_mutator", prompt)
        ],
        behavior_dims={s.name: 10 for s in fitness_config['scorers']},
        budget=SearchBudget(max_iterations=args.iterations),
        meta_config={},
        sandbox_config={}
    )

    # 3. Launch Orchestrator
    orchestrator = DarwinOrchestrator(config, args.path)
    print(f"--- DARWIN UNIVERSAL MODE ---")
    print(f"Target Path: {args.path}")
    print(f"Command: {command}")
    print(f"Goal: {prompt[:100]}...")
    print(f"-----------------------------")
    
    elites = orchestrator.run(command)
    
    if elites:
        print(f"\nSUCCESS: Best variant found with fitness {elites[0].fitness.composite:.4f}")
        print("Run 'python darwin/utils/report.py' for the full summary.")
    else:
        print("\nSearch complete. No improvements found.")

if __name__ == "__main__":
    main()
