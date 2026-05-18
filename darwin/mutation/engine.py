from typing import List
from .operators.base import MutationOperator, MutationContext
from .bandit import OperatorBandit
from ..schemas import CodeSnapshot

class MutationEngine:
    def __init__(self, operators: List[MutationOperator]):
        self.operators = operators
        self.bandit = OperatorBandit(operators)

    def generate_candidates(self, snapshot: CodeSnapshot, context: MutationContext) -> List[CodeSnapshot]:
        operator = self.bandit.select()
        candidates = operator.mutate(snapshot, context)
        # Tag each candidate with the operator that produced it
        for c in candidates:
            c.metadata['operator'] = operator.name
        return candidates

    def update_bandit(self, operator_name: str, reward: float):
        self.bandit.update(operator_name, reward)
