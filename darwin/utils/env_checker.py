import os
from dotenv import load_dotenv


def _load_env_files() -> None:
    """Load .env from cwd, package root, or parent directories."""
    seen = set()
    candidates = [os.getcwd()]
    pkg_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    candidates.append(pkg_root)
    cur = os.getcwd()
    for _ in range(8):
        candidates.append(cur)
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    for base in candidates:
        base = os.path.abspath(base)
        if base in seen:
            continue
        seen.add(base)
        env_path = os.path.join(base, ".env")
        if os.path.isfile(env_path):
            load_dotenv(env_path, override=True)


def check_env(autonomous: bool = False):
    """
    Checks if the .env file and required variables exist.
    In autonomous mode, exits immediately instead of prompting.
    """
    _load_env_files()
    
    required_keys = ["GROQ_API_KEY", "ARCHITECT_MODEL", "MUTATION_MODEL"]
    missing_keys = [key for key in required_keys if not os.getenv(key)]
    
    env_found = any(
        os.path.isfile(os.path.join(p, ".env"))
        for p in {os.getcwd(), os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))}
    )
    if missing_keys:
        if autonomous:
            print("\n[AUTONOMOUS] Environment not configured. Create .env with:")
            print("  GROQ_API_KEY, ARCHITECT_MODEL, MUTATION_MODEL")
            print("\nOptional worker integrations:")
            print("  WORKER_MODEL, SLACK_WEBHOOK_URL, JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN,")
            print("  JIRA_PROJECT_KEY, AWS_DEPLOY_COMMAND, GH_TOKEN (via gh auth login)")
            raise RuntimeError("Missing required environment variables for autonomous mode.")
        print("\n" + "!" * 50)
        print("ENVIRONMENT CHECK FAILED")
        if not env_found:
            print("Missing File: .env (searched cwd and parent folders)")
        if missing_keys:
            print(f"Missing Keys: {', '.join(missing_keys)}")
        print("!" * 50)
        
        print("\nPlease ensure your .env file is created with the following variables:")
        print("\n" + "=" * 50)
        print("EXAMPLE .env FILE TEMPLATE:")
        print("=" * 50)
        print("LLM_PROVIDER=groq")
        print("ARCHITECT_MODEL=llama-3.3-70b-versatile")
        print("MUTATION_MODEL=llama-3.1-8b-instant")
        print("GROQ_API_KEY=your_actual_groq_api_key_here")
        print("=" * 50 + "\n")
        
        while True:
            response = input("\nHave you created/fixed your .env file? (yes/no): ").lower().strip()
            if response == 'yes':
                # Reload to check if it's actually fixed
                load_dotenv(override=True)
                still_missing = [key for key in required_keys if not os.getenv(key)]
                if not still_missing:
                    print("Environment verified. Continuing...")
                    break
                else:
                    print(f"Still missing: {', '.join(still_missing)}. Please fix and type 'yes' again.")
            elif response == 'no':
                print("Exiting. Please set up your environment and try again.")
                exit(1)
            else:
                print("Please answer 'yes' or 'no'.")
