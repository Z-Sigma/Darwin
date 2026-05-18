import json
import os
import re
from typing import List, Optional, Tuple

import urllib.request


class SelfHealer:
    """
    LLM-driven repair for engine crashes and target-project execution failures.
    """

    def __init__(self, api_key: str, model: str, base_url: str = "https://api.groq.com/openai/v1"):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")

    def heal_engine_traceback(self, stderr: str) -> bool:
        crashing_file, line_num, error_msg = self._parse_traceback(stderr, scope="darwin")
        if not crashing_file or not line_num:
            return False
        return self._apply_line_patch(crashing_file, line_num, error_msg, mode="engine")

    def heal_project_execution(
        self,
        repo_path: str,
        command: str,
        stderr: str,
        stdout: str,
        *,
        max_files: int = 8,
    ) -> bool:
        """
        Attempt to fix a failing project command by patching relevant source files.
        """
        repo_path = os.path.abspath(repo_path)
        err_text = (stderr or "") + "\n" + (stdout or "")
        err_text = err_text.strip()
        if not err_text:
            return False

        candidates = self._candidate_files_from_error(err_text, repo_path)
        if not candidates:
            candidates = self._list_source_files(repo_path, limit=max_files)

        file_bundle = {}
        for rel in candidates[:max_files]:
            abs_path = os.path.join(repo_path, rel)
            if os.path.isfile(abs_path):
                try:
                    with open(abs_path, "r", encoding="utf-8") as f:
                        file_bundle[rel] = f.read()
                except OSError:
                    continue

        if not file_bundle:
            return False

        prompt = f"""
A project command failed during autonomous DARWIN execution.

Repository root: {repo_path}
Command: {command}

Execution output (stderr/stdout):
```
{err_text[-12000:]}
```

Relevant files:
{json.dumps(list(file_bundle.keys()))}

Fix the bug so the command succeeds. Output ONLY a JSON object:
{{
  "files": {{
    "relative/path.py": "full corrected file contents as a single string"
  }},
  "summary": "one line describing the fix"
}}

Rules:
- Only include files you changed.
- Provide COMPLETE file contents for each changed file.
- Do not add markdown fences.
- Prefer minimal, correct fixes over rewrites.
"""
        raw = self._chat(prompt, system_role="You are an autonomous debugging agent.")
        if not raw:
            return False

        try:
            payload = json.loads(raw)
            changes = payload.get("files", payload)
            if not isinstance(changes, dict) or not changes:
                return False
        except json.JSONDecodeError:
            return False

        applied = 0
        for rel_path, content in changes.items():
            rel_path = rel_path.replace("\\", "/").lstrip("/")
            if ".." in rel_path.split("/"):
                continue
            if not isinstance(content, str):
                continue
            full_path = os.path.join(repo_path, rel_path)
            if not full_path.startswith(repo_path):
                continue
            os.makedirs(os.path.dirname(full_path) or repo_path, exist_ok=True)
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(content)
            applied += 1

        if applied:
            summary = payload.get("summary", "")
            print(f"[SELF-HEAL] Patched {applied} project file(s). {summary}")
        return applied > 0

    def _apply_line_patch(
        self,
        crashing_file: str,
        line_num: int,
        error_msg: str,
        mode: str,
    ) -> bool:
        if not os.path.exists(crashing_file):
            print(f"[SELF-HEAL] Missing file: {crashing_file}")
            return False

        with open(crashing_file, "r", encoding="utf-8") as f:
            file_lines = f.readlines()

        start_idx = max(0, line_num - 16)
        end_idx = min(len(file_lines), line_num + 15)
        context_lines = [
            f"{idx + 1}: {line}"
            for idx, line in enumerate(file_lines[start_idx:end_idx], start=start_idx)
        ]
        context_str = "".join(context_lines)

        prompt = f"""
A crash occurred in {'the DARWIN engine' if mode == 'engine' else 'the project'}.

File: {crashing_file}
Line: {line_num}
Error: {error_msg}

Context:
```
{context_str}
```

Return JSON with:
- "target_content": exact text to replace (match whitespace)
- "replacement_content": corrected replacement
"""
        raw = self._chat(prompt, system_role="You fix production Python bugs. Output JSON only.")
        if not raw:
            return False

        try:
            patch = json.loads(raw)
            target = patch["target_content"]
            replacement = patch["replacement_content"]
        except (json.JSONDecodeError, KeyError):
            return False

        with open(crashing_file, "r", encoding="utf-8") as f:
            full_content = f.read()

        if target not in full_content:
            target_line = file_lines[line_num - 1] if 0 < line_num <= len(file_lines) else ""
            if target_line and target_line in full_content:
                full_content = full_content.replace(target_line, replacement if replacement.endswith("\n") else replacement + "\n", 1)
            else:
                return False
        else:
            full_content = full_content.replace(target, replacement, 1)

        with open(crashing_file, "w", encoding="utf-8") as f:
            f.write(full_content)

        print(f"[SELF-HEAL] Patched engine file {os.path.basename(crashing_file)}")
        return True

    def _parse_traceback(self, stderr: str, scope: str = "any") -> Tuple[Optional[str], Optional[int], str]:
        lines = stderr.split("\n")
        crashing_file = None
        line_num = None
        error_msg = ""
        frame_regex = re.compile(r'File "([^"]+)", line (\d+), in')

        for line in lines:
            match = frame_regex.search(line)
            if match:
                file_path = os.path.normpath(match.group(1))
                if scope == "darwin" and "darwin" not in file_path.lower():
                    continue
                if scope == "project" and "darwin" in file_path.lower():
                    continue
                crashing_file = file_path
                line_num = int(match.group(2))
            if line.strip() and not line.startswith("  ") and not line.startswith("Traceback"):
                error_msg = line.strip()

        return crashing_file, line_num, error_msg

    def _candidate_files_from_error(self, err_text: str, repo_path: str) -> List[str]:
        found: List[str] = []
        patterns = [
            re.compile(r'File "([^"]+)", line \d+'),
            re.compile(r'([\w./\\-]+\.(?:py|js|ts|go|rs|java))(?:[:\s]|$)', re.I),
            re.compile(r'(?:Error in|Cannot find module|Module not found)[^\n]*[\'"]([^\'"]+)[\'"]', re.I),
        ]
        for pat in patterns:
            for match in pat.finditer(err_text):
                raw = match.group(1).replace("\\", "/")
                if os.path.isabs(raw):
                    try:
                        raw = os.path.relpath(raw, repo_path)
                    except ValueError:
                        continue
                raw = raw.lstrip("./")
                if raw and ".." not in raw and os.path.isfile(os.path.join(repo_path, raw)):
                    if raw not in found:
                        found.append(raw)
        return found

    def _list_source_files(self, repo_path: str, limit: int = 8) -> List[str]:
        exts = {".py", ".js", ".ts", ".go", ".rs", ".java"}
        skip_dirs = {".git", "node_modules", "__pycache__", "venv", ".venv"}
        results: List[str] = []
        for root, dirs, files in os.walk(repo_path):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for name in files:
                if os.path.splitext(name)[1].lower() in exts and name != "verify.py":
                    rel = os.path.relpath(os.path.join(root, name), repo_path)
                    results.append(rel.replace("\\", "/"))
                    if len(results) >= limit:
                        return results
        return results

    def _chat(self, prompt: str, system_role: str) -> str:
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "OpenAI/v1",
        }
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_role},
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as res:
                data = json.loads(res.read().decode("utf-8"))
                return data["choices"][0]["message"]["content"]
        except Exception as e:
            print(f"[SELF-HEAL] LLM request failed: {e}")
            return ""
