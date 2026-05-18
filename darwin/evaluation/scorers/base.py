from abc import ABC, abstractmethod
from . . .schemas import ExecutionResult, CodeSnapshot

class Scorer(ABC):
    def __init__(self, name: str, weight: float = 1.0):
        self.name = name
        self.weight = weight

    @abstractmethod
    def score(self, result: ExecutionResult, snapshot: CodeSnapshot) -> float:
        """Return a normalized score in [0, 1] (higher is better)."""
        pass
