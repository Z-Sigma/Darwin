import json
import os
import re
from typing import List, Optional
from dotenv import load_dotenv
from openai import OpenAI
from .base import MutationOperator, MutationContext
from ...schemas import CodeSnapshot
from ...utils.guardrails import GuardrailManager

# Load environment variables from .env
load_dotenv()

class StructuralMutationOperator(MutationOperator):
    """
    LLM-powered structural mutation using Groq/OpenAI.
    """
    def __init__(self, name: str, prompt_template: str, cost_estimate: float = 5.0):
        super().__init__(name, cost_estimate)
        self.prompt_template = prompt_template
        self.guardrails = GuardrailManager()
        
        # Initialize Client
        api_key = os.getenv("GROQ_API_KEY")
        base_url = "https://api.groq.com/openai/v1" if os.getenv("LLM_PROVIDER") == "groq" else None
        
        self.client = OpenAI(api_key=api_key, base_url=base_url)
        self.model = os.getenv("MUTATION_MODEL", "mixtral-8x7b-32768")

    def mutate(self, snapshot: CodeSnapshot, context: MutationContext) -> List[CodeSnapshot]:
        # 1. Build the context string
        files_context = ""
        for path, content in snapshot.files.items():
            files_context += f"--- File: {path} ---\n{content}\n\n"
        
        # 2. Build the full prompt
        full_prompt = self.prompt_template.replace("{{CODE_CONTEXT}}", files_context)
        
        # 3. Call LLM
        try:
            print(f"Calling LLM ({self.model}) for mutation...")
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": "You are DARWIN, an evolutionary search operator. You must output ONLY a flat JSON object where keys are file paths and values are their complete new FULL contents as strings. The values MUST be raw string code blocks, NOT nested JSON objects or lists! Example: {\"train.py\": \"import os\\nprint('hello')\"}"},
                    {"role": "user", "content": full_prompt}
                ],
                response_format={"type": "json_object"}
            )
            
            output = response.choices[0].message.content
            mutant = self._parse_llm_output(output, snapshot)
            return [mutant] if mutant else []
        except Exception as e:
            raise RuntimeError(f"LLM Mutation Failed: {e}")

    def _parse_llm_output(self, output: str, base: CodeSnapshot) -> Optional[CodeSnapshot]:
        try:
            # Clean up markdown
            if "```json" in output:
                output = output.split("```json")[1].split("```")[0]
            elif "```" in output:
                output = output.split("```")[1].split("```")[0]
            
            changes = json.loads(output)
            
            # SANITIZE PATHS (Prevent absolute path hallucinations)
            sanitized_changes = {}
            for path, content in changes.items():
                # Remove drive letters, leading slashes, etc.
                clean_path = re.sub(r'^([a-zA-Z]:|[\\/]+)', '', path)
                clean_path = clean_path.replace('..', '').strip() # No directory traversal
                if clean_path:
                    sanitized_changes[clean_path] = content
            changes = sanitized_changes
            
            # COMPREHENSIVE GUARDRAILS
            all_errors = []
            for path, content in changes.items():
                if path.endswith(".py") and isinstance(content, str):
                    file_errors = self.guardrails.validate_code(content, path)
                    all_errors.extend(file_errors)
            
            if all_errors:
                print(f"GUARDRAIL REJECTION: Mutation failed safety checks:")
                for err in all_errors:
                    print(f"  - {err}")
                return None

            new_files = base.files.copy()
            for path, content in changes.items():
                if isinstance(content, str):
                    new_files[path] = content
                else:
                    # If LLM returned a dict (e.g. {"code": "..."}), try to extract code
                    if isinstance(content, dict) and "code" in content:
                        new_files[path] = str(content["code"])
                    else:
                        new_files[path] = json.dumps(content)
            
            import uuid
            new_snapshot = CodeSnapshot(id=str(uuid.uuid4()), files=new_files)
            new_snapshot.metadata['operator'] = self.name
            return new_snapshot
        except Exception as e:
            raise ValueError(f"Failed to parse LLM output: {e}")

    def _is_valid_python(self, code: str) -> bool:
        """Checks if the code is syntactically valid Python."""
        try:
            compile(code, "<string>", "exec")
            return True
        except Exception:
            return False
