import os
import json
from openai import OpenAI
from .orchestrator import DarwinOrchestrator
from .schemas import DarwinConfig, SearchBudget, CodeSnapshot
from .mutation.operators.structural import StructuralMutationOperator
from .utils.config_parser import MarkdownConfigParser

class DarwinArchitect:
    """
    The Planner Agent that builds projects from scratch and refines them.
    """
    def __init__(self, api_key: str, model: str, base_url: str = None):
        self.client = OpenAI(api_key=api_key, base_url=base_url)
        self.model = model

    def build_and_evolve(
        self,
        task_description: str,
        iterations: int = 10,
        *,
        persist_improvements: bool = False,
        autonomous_heal: bool = False,
        healer=None,
        heal_budget: int = 0,
        on_heal=None,
    ):
        print(f"PLANNING: Designing project for task: {task_description[:50]}...")
        
        # 1. Generate Initial Plan, Code, and Goal.md
        initial_payload = self._generate_initial_project(task_description)
        
        # 2. Setup Project Directory
        project_name = initial_payload.get("project_name", "evolved_project")
        project_path = os.path.abspath(project_name)
        os.makedirs(project_path, exist_ok=True)
        
        # 3. Write Initial Files
        for path, content in initial_payload["files"].items():
            full_path = os.path.join(project_path, path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(content)
        
        spec_content = initial_payload.get("goal_md") or initial_payload.get("files", {}).get("goal.md")
        if not spec_content:
            spec_content = "# Setup\n# Command\n"
            
        spec_path = os.path.join(project_path, "goal.md")
        with open(spec_path, "w", encoding="utf-8") as f:
            f.write(spec_content)
            
        print(f"BOOTSTRAP: Initial version built at {project_path}")


        # 4. Universal Stack Setup
        parser = MarkdownConfigParser()
        prompt, fitness_config, command, setup_command = parser.parse(spec_content)

        if setup_command:
            import subprocess
            print(f"SETUP: Running stack-specific preparation: {setup_command}")
            try:
                # Use shell=True to allow for chained commands (e.g. npm install && npm run build)
                subprocess.run(setup_command, shell=True, check=True, cwd=project_path)
            except Exception as e:
                print(f"WARNING: Setup failed: {e}")

        # 5. Hand off to DARWIN for Recursive Refinement

        config = DarwinConfig(
            domain="custom",
            fitness_config=fitness_config,
            operators=[StructuralMutationOperator("architect_refinement", prompt)],
            behavior_dims={s.name: 10 for s in fitness_config['scorers']},
            budget=SearchBudget(max_iterations=iterations),
            meta_config={},
            sandbox_config={}
        )

        orchestrator = DarwinOrchestrator(
            config,
            project_path,
            persist_improvements=persist_improvements,
            autonomous_heal=autonomous_heal,
            healer=healer,
            heal_budget=heal_budget,
            on_heal=on_heal,
        )
        print("EVOLUTION: Starting recursive refinement loop...")
        elites = orchestrator.run(command)
        
        return project_path, elites

    def _generate_initial_project(self, task: str):
        """Uses LLM to create the first files and goal.md."""
        prompt = f"""
        You are a World-Class Software Architect and Polyglot Developer. 
        TASK: {task}
        
        Your job is to:
        1. Choose the absolute BEST programming language and stack for this task (e.g., Python for ML, Node.js for Web).
        2. Create a production-ready project structure including DevOps artifacts (e.g., Dockerfile, .github/workflows, docker-compose.yml).
        3. Write a 'goal.md' Engineering Spec (Background, Success Criteria, Constraints, Strategy, Fitness, Setup, Command).
           - CRITICAL: The '# Setup' section MUST contain ONLY the raw commands to prepare the environment. This includes installing dependencies (e.g. 'npm install') AND running any necessary build, compilation, database migration, or ML model training steps (e.g., 'python train.py', 'cargo build', 'npm run build') so that all files (like binary builds, databases, or serialized model weights) are fully generated and ready before testing.
           - CRITICAL: The '# Command' section MUST contain ONLY the raw command to execute the verification suite (e.g., 'node verify.js', 'python verify.py').
        4. Write a verification suite ('verify.py', 'verify.js', etc.) that boots the app, tests it, and safely terminates.
           - CRITICAL: The verification suite MUST be COMPLETELY DEPENDENCY-FREE. 
           - CRITICAL: Use only native HTTP libraries (like the 'http' module in Node.js, or 'urllib.request' in Python) to make requests. DO NOT import or use third-party HTTP clients (like 'axios', 'superagent', or 'requests') in the verification suite.
           - CRITICAL: Use only native assertions (like 'require(\"assert\")' in Node.js, or standard 'assert' in Python). DO NOT use Jest, Mocha, Pytest, etc.
           - CRITICAL: Make sure all used native modules (like 'fs', 'child_process') are explicitly imported at the top of the verification file.
           - BLUEPRINT FOR SERVERS: Spawning the server subprocess, waiting 1 second, running HTTP requests, validating responses, and killing the subprocess on exit.
        5. Write the appropriate dependency file (requirements.txt, package.json, etc.).
           - CRITICAL: Do NOT import any relative local helper modules (e.g. 'require(\"./logger\")' or 'import ./utils') unless you explicitly create those files and include them in the 'files' object. Keep the core logic clean and contained in the main files to prevent missing file crashes.
        
        Output ONLY a JSON object:
        {{
            "project_name": "name",
            "files": {{
                "index.js": "...", 
                "package.json": "...", 
                "Dockerfile": "...", 
                "verify.js": "...", 
                "docker-compose.yml": "..."
            }},
            "goal_md": "# Background... # Success Criteria... # Strategy... # Fitness... # Setup... # Command..."
        }}
        
        The keys in the "files" object MUST be the actual, correct filenames for the chosen stack (e.g. 'package.json' instead of 'dependency_file', 'index.js' instead of 'main.py/js/rs/go').
        """
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"}
        )
        payload = json.loads(response.choices[0].message.content)
        
        # Ensure LLM followed instructions
        if "goal_md" not in payload:
            print("ERROR: LLM failed to include 'goal_md' in payload. Retrying with explicit structure...")
            # Fallback mock or retry could go here, but let's raise a helpful error or log it.
            print(f"Payload received: {payload}")
            
        return payload
