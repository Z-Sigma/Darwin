from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Union
from datetime import datetime
import uuid
import networkx as nx

@dataclass
class CodeSnapshot:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    files: Dict[str, str] = field(default_factory=dict)  # path -> content
    ast_index: Dict[str, Any] = field(default_factory=dict)  # path -> parsed AST (serializable)
    dep_graph_data: Dict[str, Any] = field(default_factory=dict)  # serializable form of nx.DiGraph
    metadata: Dict[str, Any] = field(default_factory=dict)

@dataclass
class ExecutionResult:
    snapshot_id: str
    success: bool
    stdout: str
    stderr: str
    artifacts: Dict[str, Any] = field(default_factory=dict)
    wall_time: float = 0.0
    peak_memory_mb: float = 0.0
    exit_code: int = 0

@dataclass
class FitnessVector:
    scores: Dict[str, float] = field(default_factory=dict)
    composite: float = 0.0
    pareto_rank: int = 0

@dataclass
class BehaviorDescriptor:
    dimensions: Dict[str, int] = field(default_factory=dict) # dim_name -> bucket_index

@dataclass
class ArchiveEntry:
    variant_id: str
    snapshot: CodeSnapshot
    fitness: FitnessVector
    behavior: BehaviorDescriptor
    lineage: List[str] = field(default_factory=list)
    operator_history: List[str] = field(default_factory=list)
    iteration: int = 0
    timestamp: datetime = field(default_factory=datetime.now)

@dataclass
class SearchBudget:
    max_iterations: int = 500
    max_wall_seconds: int = 3600 * 8
    max_sandbox_cpu_seconds: int = 3600 * 24
    target_fitness: Optional[float] = None

@dataclass
class DarwinConfig:
    domain: str  # "ml", "backend", "frontend", "custom"
    fitness_config: Dict[str, Any] = field(default_factory=dict)
    operators: List[str] = field(default_factory=list)
    behavior_dims: Dict[str, int] = field(default_factory=dict)
    budget: SearchBudget = field(default_factory=SearchBudget)
    meta_config: Dict[str, Any] = field(default_factory=dict)
    sandbox_config: Dict[str, Any] = field(default_factory=dict)
