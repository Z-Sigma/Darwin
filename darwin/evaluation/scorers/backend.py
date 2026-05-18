from .base import Scorer
from . . .schemas import ExecutionResult, CodeSnapshot

class CoverageScorer(Scorer):
    """Scores based on line/branch coverage percentage."""
    def __init__(self, name: str, weight: float = 1.0):
        super().__init__(name, weight)

    def score(self, result: ExecutionResult, snapshot: CodeSnapshot) -> float:
        # Expects "coverage" (0-100) in artifacts
        coverage = result.artifacts.get("coverage", 0.0)
        return max(0.0, min(1.0, coverage / 100.0))

class LatencyScorer(Scorer):
    """Scores based on response latency (e.g., p99). Higher is better (inverse of latency)."""
    def __init__(self, name: str, target_ms: float, weight: float = 1.0):
        super().__init__(name, weight)
        self.target_ms = target_ms

    def score(self, result: ExecutionResult, snapshot: CodeSnapshot) -> float:
        # Expects "latency_ms" in artifacts
        latency = result.artifacts.get("latency_ms", self.target_ms * 2)
        if latency <= 0: return 0.0
        # Score = 1.0 if latency <= target_ms, drops to 0 as it increases
        score = self.target_ms / latency
        return max(0.0, min(1.0, score))

class MemoryEfficiencyScorer(Scorer):
    """Scores based on peak memory usage relative to a budget."""
    def __init__(self, name: str, budget_mb: float, weight: float = 1.0):
        super().__init__(name, weight)
        self.budget_mb = budget_mb

    def score(self, result: ExecutionResult, snapshot: CodeSnapshot) -> float:
        peak_mem = result.peak_memory_mb
        if peak_mem <= 0: return 0.0
        score = 1.0 - (peak_mem / self.budget_mb)
        return max(0.0, min(1.0, score))
