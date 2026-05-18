import sys
import os
import random

# Add parent directory to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

from darwin.orchestrator import DarwinOrchestrator
from darwin.schemas import DarwinConfig, SearchBudget
from darwin.evaluation.scorers.ml import ValidationMetricScorer, RuntimeScorer
from darwin.mutation.operators.base import MutationOperator, MutationContext
from darwin.schemas import CodeSnapshot

from darwin.mutation.operators.structural import StructuralMutationOperator

PROMPT_TEMPLATE = """
You are an expert data scientist and software engineer.
Below is the current state of a machine learning repository.
Your goal is to IMPROVE the accuracy of the model in 'titanic_pipeline.py'.
You can change the model hyperparameters, add feature engineering, or try a different algorithm.

Current Code Context:
{{CODE_CONTEXT}}

Output ONLY a JSON object where keys are the filenames and values are the NEW FULL contents of those files.
For example: {"titanic_pipeline.py": "... new code ..."}
"""

def main():
    config = DarwinConfig(
        domain="ml",
        fitness_config={
            "scorers": [
                ValidationMetricScorer("accuracy", "accuracy", weight=1.0)
            ]
        },
        operators=[
            StructuralMutationOperator("mistral_refactor", PROMPT_TEMPLATE)
        ],
        behavior_dims={"accuracy": 10},
        budget=SearchBudget(max_iterations=3), # Small budget for test
        meta_config={},
        sandbox_config={}
    )
    
    repo_path = os.path.dirname(os.path.abspath(__file__))
    orchestrator = DarwinOrchestrator(config, repo_path)
    
    elites = orchestrator.run("python titanic_pipeline.py")
    
    if elites:
        print(f"\nBest Fitness Found: {elites[0].fitness.composite:.4f}")
        print(f"Top variant ID: {elites[0].variant_id}")
    else:
        print("No elites found.")

if __name__ == "__main__":
    main()
