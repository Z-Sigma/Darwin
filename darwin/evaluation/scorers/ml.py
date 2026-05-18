from .base import Scorer
from . . .schemas import ExecutionResult, CodeSnapshot

class ValidationMetricScorer(Scorer):
    def __init__(self, name: str, metric_key: str, weight: float = 1.0):
        super().__init__(name, weight)
        self.metric_key = metric_key

    def score(self, result: ExecutionResult, snapshot: CodeSnapshot) -> float:
        # Expects the metric to be in result.artifacts
        score = result.artifacts.get(self.metric_key, 0.0)
        # Assuming score is already normalized or needs clipping
        return max(0.0, min(1.0, float(score)))

class RuntimeScorer(Scorer):
    def __init__(self, name: str, budget_seconds: float, weight: float = 1.0):
        super().__init__(name, weight)
        self.budget_seconds = budget_seconds

    def score(self, result: ExecutionResult, snapshot: CodeSnapshot) -> float:
        if not result.success:
            return 0.0
        # Inverse score: 1.0 if 0s, 0.0 if >= budget
        score = 1.0 - (result.wall_time / self.budget_seconds)
        return max(0.0, min(1.0, score))

class TestPassRateScorer(Scorer):
    def __init__(self, name: str, weight: float = 1.0):
        super().__init__(name, weight)

    def score(self, result: ExecutionResult, snapshot: CodeSnapshot) -> float:
        # Expects "passed_tests" and "total_tests" in artifacts
        passed = result.artifacts.get("passed_tests", 0)
        total = result.artifacts.get("total_tests", 1)
        return passed / total if total > 0 else 0.0
