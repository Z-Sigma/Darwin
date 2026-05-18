import math
import random
from typing import List, Dict
from .operators.base import MutationOperator

class OperatorBandit:
    def __init__(self, operators: List[MutationOperator], exploration_weight: float = 1.414):
        self.operators = {op.name: op for op in operators}
        self.exploration_weight = exploration_weight
        self.counts = {op.name: 0 for op in operators}
        self.rewards = {op.name: 0.0 for op in operators}
        self.total_pulls = 0

    def select(self) -> MutationOperator:
        # Check for unpulled operators
        unpulled = [name for name, count in self.counts.items() if count == 0]
        if unpulled:
            name = random.choice(unpulled)
        else:
            # UCB1 Selection
            best_score = -float('inf')
            name = None
            for op_name in self.operators:
                avg_reward = self.rewards[op_name] / self.counts[op_name]
                confidence = self.exploration_weight * math.sqrt(math.log(self.total_pulls) / self.counts[op_name])
                score = avg_reward + confidence
                if score > best_score:
                    best_score = score
                    name = op_name
        
        self.counts[name] += 1
        self.total_pulls += 1
        return self.operators[name]

    def update(self, operator_name: str, reward: float):
        # We track cumulative reward
        self.rewards[operator_name] += max(0.0, reward) # Only positive reinforcement
