from typing import List, Dict
from ..schemas import ExecutionResult, CodeSnapshot, FitnessVector, BehaviorDescriptor
from .scorers.base import Scorer

class EvaluationEngine:
    def __init__(self, scorers: List[Scorer], behavior_dims: List[str] = None):
        self.scorers = scorers
        self.behavior_dims = behavior_dims or []

    def evaluate(self, result: ExecutionResult, snapshot: CodeSnapshot) -> FitnessVector:
        if not result.success:
            return FitnessVector(composite=0.0)
            
        scores = {}
        composite = 0.0
        total_weight = sum(s.weight for s in self.scorers)
        
        for scorer in self.scorers:
            score = scorer.score(result, snapshot)
            scores[scorer.name] = score
            composite += score * scorer.weight
            
        if total_weight > 0:
            composite /= total_weight
            
        return FitnessVector(scores=scores, composite=composite)

    def describe(self, result: ExecutionResult, snapshot: CodeSnapshot) -> BehaviorDescriptor:
        """
        Extracts behavioral dimensions for MAP-Elites.
        This is highly domain-specific. For now, we use placeholders.
        """
        dimensions = {}
        for dim in self.behavior_dims:
            # Look in artifacts or result metadata
            val = result.artifacts.get(dim, 0.5)
            # Bucket into 10 bins
            dimensions[dim] = int(val * 10)
        return BehaviorDescriptor(dimensions=dimensions)
