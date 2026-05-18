import time
from typing import Callable, List, Optional
from .schemas import DarwinConfig, CodeSnapshot, ArchiveEntry
from .utils.persistence import persist_snapshot
from .mutation.operators.base import MutationContext
from .interface.repository_parser import RepositoryParser
from .interface.sandbox_executor import SandboxExecutor
from .interface.mutation_tracker import MutationTracker
from .evaluation.engine import EvaluationEngine
from .mutation.engine import MutationEngine
from .archive.qd_archive import QDArchive
from .meta.meta_optimizer import MetaOptimizer

class DarwinOrchestrator:
    def __init__(
        self,
        config: DarwinConfig,
        repo_path: str,
        *,
        persist_improvements: bool = False,
        autonomous_heal: bool = False,
        healer=None,
        heal_budget: int = 0,
        on_heal: Optional[Callable[[], None]] = None,
    ):
        self.config = config
        self.repo_path = repo_path
        self.persist_improvements = persist_improvements
        self.autonomous_heal = autonomous_heal
        self.healer = healer
        self.heal_budget = heal_budget
        self.on_heal = on_heal
        self._heals_used = 0
        
        self.interface = RepositoryParser(repo_path)
        self.executor = SandboxExecutor() # Defaults to subprocess
        self.tracker = MutationTracker()
        
        self.evaluation_engine = EvaluationEngine(
            config.fitness_config.get('scorers', []),
            behavior_dims=list(config.behavior_dims.keys())
        )
        
        self.mutation_engine = MutationEngine(config.operators)
        self.archive = QDArchive(config.behavior_dims)
        self.meta_optimizer = MetaOptimizer(config.meta_config)

    def run(self, entry_command: str):
        print("Initializing DARWIN search...")
        
        # 1. Bootstrap: Parse and evaluate seed
        seed_snapshot = self.interface.parse()
        print(f"Seed snapshot parsed. {len(seed_snapshot.files)} files found.")
        
        seed_result = self.executor.run(seed_snapshot, entry_command, self.repo_path)
        if not seed_result.success:
            print(f"\n[WARNING] Initial baseline execution failed. Entering SELF-HEALING mode...")
            print(f"Error output:\n{seed_result.stderr or seed_result.stdout}")
            seed_snapshot, seed_result = self._attempt_seed_repair(
                seed_snapshot, entry_command, seed_result
            )
            seed_fitness = self.evaluation_engine.evaluate(seed_result, seed_snapshot)
            if not seed_result.success:
                seed_fitness.composite = 0.0
        else:
            seed_fitness = self.evaluation_engine.evaluate(seed_result, seed_snapshot)
            print(f"Baseline Fitness: {seed_fitness.composite:.4f}")
            
        seed_bd = self.evaluation_engine.describe(seed_result, seed_snapshot)
        
        self.archive.add(seed_snapshot, seed_fitness, seed_bd)
        self.tracker.register(seed_snapshot.id, None, "SEED", seed_fitness.composite)
        if self.persist_improvements and seed_result.success:
            persist_snapshot(seed_snapshot, self.repo_path)

        # 2. Main Search Loop
        successful_runs = 0
        total_attempts = 0
        max_attempts = self.config.budget.max_iterations * 3
        
        while successful_runs < self.config.budget.max_iterations and total_attempts < max_attempts:
            total_attempts += 1
            
            # Select parent from archive
            parent_entry = self.archive.sample()
            if not parent_entry:
                print("No parent available in archive. Stopping.")
                break
                
            # Generate mutation candidates
            context = MutationContext(successful_runs, self.tracker.get_lineage(parent_entry.variant_id))
            print(f"\nGenerating mutations from variant {parent_entry.variant_id[:8]}...")
            candidates = self.mutation_engine.generate_candidates(parent_entry.snapshot, context)
            
            if not candidates:
                # Mutation failed guardrails or parsing - don't count towards successful budget
                continue
                
            # We have valid candidate(s) to run in the sandbox!
            print(f"--- Run {successful_runs + 1}/{self.config.budget.max_iterations} ---")
            
            for i, candidate in enumerate(candidates):
                operator_name = candidate.metadata.get('operator', 'UNKNOWN')
                print(f"  [{i+1}/{len(candidates)}] Evaluating candidate mutated by {operator_name}...")
                
                # Execute and evaluate
                result = self.executor.run(candidate, entry_command, self.repo_path)
                fitness = self.evaluation_engine.evaluate(result, candidate)
                bd = self.evaluation_engine.describe(result, candidate)
                
                # Print real-time execution feedback
                if not result.success:
                    print(f"    [FAIL] Execution failed (Code: {result.exit_code})")
                    # Show a snippet of the error to the user
                    err_msg = (result.stderr or result.stdout or "").strip()
                    if err_msg:
                        snippet = "\n".join(err_msg.split("\n")[-3:]) # Last 3 lines
                        print(f"      Errors:\n{snippet}")
                else:
                    print(f"    [SUCCESS] Execution succeeded (Fitness: {fitness.composite:.4f})")
                
                # Update archive
                improved = self.archive.add(candidate, fitness, bd, lineage=context.history)
                
                # Update tracker
                self.tracker.register(candidate.id, parent_entry.variant_id, operator_name, fitness.composite)
                
                # Update bandit
                reward = fitness.composite - parent_entry.fitness.composite
                self.mutation_engine.update_bandit(operator_name, reward)
                
                if improved:
                    print(f"    [NEW ELITE] Fitness increased to {fitness.composite:.4f}")
                    if self.persist_improvements:
                        n = persist_snapshot(candidate, self.repo_path)
                        print(f"    [PERSIST] Wrote {n} file(s) to {self.repo_path}")

                if self.autonomous_heal and not result.success:
                    self._attempt_candidate_heal(candidate, entry_command, result)
                    
                successful_runs += 1

            # 3. Meta-Optimization
            if self.meta_optimizer.should_trigger(successful_runs, len(self.archive.grid)):
                self.config = self.meta_optimizer.optimize(self.config, self.archive)

        if total_attempts >= max_attempts:
            print("\n[WARNING] Reached maximum mutation attempt threshold. Stopping search loop.")
            
        print("Search complete.")
        elites = self.archive.elites()
        if self.persist_improvements and elites:
            persist_snapshot(elites[0].snapshot, self.repo_path)
        return elites

    def _attempt_seed_repair(self, snapshot, entry_command, result):
        if not self.autonomous_heal or not self.healer:
            return snapshot, result
        if self._heals_used >= self.heal_budget:
            return snapshot, result

        healed = self.healer.heal_project_execution(
            self.repo_path,
            entry_command,
            result.stderr or "",
            result.stdout or "",
        )
        self._heals_used += 1
        if self.on_heal:
            self.on_heal()
        if not healed:
            return snapshot, result

        snapshot = self.interface.parse()
        persist_snapshot(snapshot, self.repo_path)
        result = self.executor.run(snapshot, entry_command, self.repo_path)
        if result.success:
            print("[SELF-HEAL] Seed baseline repaired successfully.")
        return snapshot, result

    def _attempt_candidate_heal(self, candidate, entry_command, result):
        if not self.healer or self._heals_used >= self.heal_budget:
            return
        healed = self.healer.heal_project_execution(
            self.repo_path,
            entry_command,
            result.stderr or "",
            result.stdout or "",
        )
        self._heals_used += 1
        if self.on_heal:
            self.on_heal()
        if healed:
            persist_snapshot(self.interface.parse(), self.repo_path)
