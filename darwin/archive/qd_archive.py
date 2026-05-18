import random
from typing import Dict, List, Tuple, Optional, Any
from ..schemas import CodeSnapshot, FitnessVector, BehaviorDescriptor, ArchiveEntry

class QDArchive:
    """
    MAP-Elites archive grid.
    """
    def __init__(self, behavior_dims: Dict[str, int]):
        self.behavior_dims = behavior_dims
        self.grid: Dict[Tuple[int, ...], ArchiveEntry] = {}

    def _get_index(self, bd: BehaviorDescriptor) -> Tuple[int, ...]:
        index = []
        for dim in sorted(self.behavior_dims.keys()):
            index.append(bd.dimensions.get(dim, 0))
        return tuple(index)

    def add(self, snapshot: CodeSnapshot, fitness: FitnessVector, bd: BehaviorDescriptor, lineage: List[str] = None):
        index = self._get_index(bd)
        new_entry = ArchiveEntry(
            variant_id=snapshot.id,
            snapshot=snapshot,
            fitness=fitness,
            behavior=bd,
            lineage=lineage or [],
            operator_history=snapshot.metadata.get('operator_history', [])
        )
        
        if index not in self.grid or fitness.composite > self.grid[index].fitness.composite:
            self.grid[index] = new_entry
            return True # Improved archive
        return False

    def load_from_db(self, tracker: Any):
        """
        Reconstructs the archive from the MutationTracker database.
        This is used for crash recovery.
        """
        # Logic to query top variants from DB and re-insert them
        # (This would require storing snapshots in DB, which we can do)
        pass

    def sample(self) -> Optional[ArchiveEntry]:
        if not self.grid:
            return None
        return random.choice(list(self.grid.values()))

    def get_best(self) -> Optional[ArchiveEntry]:
        if not self.grid:
            return None
        return max(self.grid.values(), key=lambda x: x.fitness.composite)

    def elites(self) -> List[ArchiveEntry]:
        return sorted(self.grid.values(), key=lambda x: x.fitness.composite, reverse=True)
