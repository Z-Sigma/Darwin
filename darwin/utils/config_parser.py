import re
import yaml
from typing import Dict, Any, Tuple
from ..schemas import DarwinConfig, SearchBudget
from ..evaluation.scorers.ml import ValidationMetricScorer, RuntimeScorer, TestPassRateScorer
from ..evaluation.scorers.backend import CoverageScorer, LatencyScorer, MemoryEfficiencyScorer

class MarkdownConfigParser:
    def parse(self, md_content: str) -> Tuple[str, Dict[str, Any], str, str]:
        """
        Parses the markdown spec and returns (rich_prompt, fitness_config, command, setup_command).
        """
        # 1. Extract Sections
        bg = re.search(r'# Background\n(.*?)(?=\n#|$)', md_content, re.DOTALL)
        criteria = re.search(r'# Success Criteria\n(.*?)(?=\n#|$)', md_content, re.DOTALL)
        strategy = re.search(r'# Strategy\n(.*?)(?=\n#|$)', md_content, re.DOTALL)

        bg_text = bg.group(1).strip() if bg else ""
        criteria_text = criteria.group(1).strip() if criteria else ""
        strategy_text = strategy.group(1).strip() if strategy else ""

        # Build a rich, highly descriptive prompt for the mutator
        prompt = f"""
        BACKGROUND:
        {bg_text}

        SUCCESS CRITERIA & CONSTRAINTS:
        {criteria_text}

        STRATEGIC RECOMMENDATIONS FOR MUTATION:
        {strategy_text}

        Current Code Context:
        {{{{CODE_CONTEXT}}}}
        """

        # 2. Extract Fitness
        fitness_match = re.search(r'# Fitness\n(.*?)(?=\n#|$)', md_content, re.DOTALL)
        fitness_raw = fitness_match.group(1).strip() if fitness_match else ""
        
        scorers = []
        # Parse simple list format: "- name: weight" or "- name"
        for line in fitness_raw.split('\n'):
            line = line.strip().lstrip('-').strip()
            if not line: continue
            
            if ':' in line:
                name, weight_str = line.split(':', 1)
                try:
                    # Try to extract a float from the start of the string
                    weight_match = re.search(r'([0-9]*\.?[0-9]+)', weight_str)
                    weight = float(weight_match.group(1)) if weight_match else 1.0
                except:
                    weight = 1.0
            else:
                name, weight = line, 1.0
            
            # Map name to actual Scorer classes
            scorer = self._map_scorer(name.strip().lower(), weight)
            if scorer:
                scorers.append(scorer)

        # 3. Extract Commands
        def clean_command(text: str) -> str:
            # Try to extract the first backtick block if present
            backticks = re.search(r'`([^`]+)`', text)
            if backticks:
                return backticks.group(1).strip()
            # Otherwise return the first non-empty line
            lines = [line.strip() for line in text.split('\n') if line.strip()]
            return lines[0] if lines else ""

        command_match = re.search(r'# Command\n(.*?)(?=\n#|$)', md_content, re.DOTALL)
        command = clean_command(command_match.group(1)) if command_match else "python main.py"

        setup_match = re.search(r'# Setup\n(.*?)(?=\n#|$)', md_content, re.DOTALL)
        setup_command = clean_command(setup_match.group(1)) if setup_match else ""

        return prompt, {"scorers": scorers}, command, setup_command

    def _map_scorer(self, name: str, weight: float):
        # Basic mapping logic
        if "accuracy" in name or "auc" in name or "f1" in name:
            return ValidationMetricScorer(name, name, weight=weight)
        if "latency" in name or "speed" in name:
            return LatencyScorer(name, target_ms=100, weight=weight)
        if "runtime" in name or "time" in name:
            return RuntimeScorer(name, budget_seconds=60, weight=weight)
        if "test" in name or "correctness" in name:
            return TestPassRateScorer(name, weight=weight)
        if "coverage" in name:
            return CoverageScorer(name, weight=weight)
        if "memory" in name or "ram" in name:
            return MemoryEfficiencyScorer(name, budget_mb=2048, weight=weight)
        
        # CATCH-ALL: Treat any unknown keyword as a custom key in darwin_results.json
        print(f"DEBUG: Using custom metric '{name}' from JSON.")
        return ValidationMetricScorer(name, name, weight=weight)
