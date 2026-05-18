from abc import ABC, abstractmethod
from typing import List, Dict, Any
from . . .schemas import CodeSnapshot

class MutationContext:
    def __init__(self, iteration: int, history: List[Any]):
        self.iteration = iteration
        self.history = history

class MutationOperator(ABC):
    def __init__(self, name: str, cost_estimate: float = 1.0):
        self.name = name
        self.cost_estimate = cost_estimate

    @abstractmethod
    def mutate(self, snapshot: CodeSnapshot, context: MutationContext) -> List[CodeSnapshot]:
        pass
