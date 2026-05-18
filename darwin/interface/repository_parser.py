import os
from typing import Dict, List, Any
from ..schemas import CodeSnapshot
# Note: tree-sitter integration will be added in a later step

class RepositoryParser:
    def __init__(self, root_path: str):
        self.root_path = root_path

    def parse(self) -> CodeSnapshot:
        """
        Walks the repository and returns a CodeSnapshot.
        """
        files = {}
        for root, dirs, filenames in os.walk(self.root_path):
            # Prune ignored directories in-place so os.walk doesn't even enter them
            dirs[:] = [d for d in dirs if not self._should_ignore_dir(d)]
            
            for filename in filenames:
                if self._should_ignore_file(filename):
                    continue
                
                abs_path = os.path.join(root, filename)
                rel_path = os.path.relpath(abs_path, self.root_path)
                
                try:
                    with open(abs_path, 'r', encoding='utf-8') as f:
                        files[rel_path] = f.read()
                except Exception as e:
                    # Skip binary files or files with encoding issues
                    print(f"Skipping {rel_path}: {e}")
        
        return CodeSnapshot(files=files)

    def _should_ignore_dir(self, dirname: str) -> bool:
        ignore_dirs = {'.git', '__pycache__', 'node_modules', 'target', '.cargo', '.idea', '.vscode', 'venv', '.venv', 'env'}
        return dirname in ignore_dirs

    def _should_ignore_file(self, filename: str) -> bool:
        ignore_files = {'.DS_Store', 'darwin.db', 'package-lock.json', 'yarn.lock'}
        return filename in ignore_files or filename.endswith(('.pyc', '.pyo', '.pyd', '.pkl', '.db', '.png', '.jpg', '.jpeg', '.gif', '.zip', '.tar', '.gz'))

    def apply_diff(self, base: CodeSnapshot, mutated_files: Dict[str, str]) -> CodeSnapshot:
        """
        Creates a new snapshot by applying changes to a base snapshot.
        """
        new_files = base.files.copy()
        new_files.update(mutated_files)
        return CodeSnapshot(files=new_files)
