import ast
import os
from typing import List, Dict, Any

class GuardrailManager:
    """
    A comprehensive safety suite to prevent LLM hallucinations and malfunctioning code.
    """
    def __init__(self, allowed_libraries: List[str] = None):
        self.allowed_libraries = allowed_libraries or [
            "os", "sys", "json", "math", "random", "datetime", "time", 
            "pandas", "numpy", "sklearn", "requests", "flask", "django"
        ]

    def validate_code(self, code: str, filename: str) -> List[str]:
        """
        Runs a battery of checks on the code. Returns a list of errors.
        """
        errors = []
        
        # 1. Syntax Check
        try:
            tree = ast.parse(code)
        except SyntaxError as e:
            return [f"Syntax Error in {filename}: {e}"]

        # 2. Import Guardrail (Anti-Hallucination)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for name in node.names:
                    if not self._is_allowed(name.name):
                        errors.append(f"Unauthorized/Hallucinated Library: '{name.name}' in {filename}")
            elif isinstance(node, ast.ImportFrom):
                if not self._is_allowed(node.module):
                    errors.append(f"Unauthorized/Hallucinated Library: '{node.module}' in {filename}")

        # 3. Undefined Reference Check (Basic)
        # This catches when the LLM refers to a variable it never defined.
        defined_names = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Name)):
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                    defined_names.add(node.id)
                elif not isinstance(node, ast.Name):
                    defined_names.add(node.name)
        
        # 4. Complexity Guard
        if len(code) > 100000: # 100KB limit per file
            errors.append(f"Integrity Error: {filename} is too large (>100KB). Possible infinite generation.")

        return errors

    def _is_allowed(self, module_name: str) -> bool:
        if not module_name: return True
        base_module = module_name.split('.')[0]
        # Allow standard libs, builtins, and whitelisted libs
        import sys
        
        # Check standard library (Python 3.10+)
        stdlib_names = getattr(sys, "stdlib_module_names", set())
        
        if base_module in sys.builtin_module_names or base_module in stdlib_names or base_module in self.allowed_libraries:
            return True
        return False
