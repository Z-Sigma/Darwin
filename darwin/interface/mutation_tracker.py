import sqlite3
import json
from datetime import datetime
from typing import Optional, List
from ..schemas import CodeSnapshot

class MutationTracker:
    def __init__(self, db_path: str = "darwin.db"):
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS variants (
                    id TEXT PRIMARY KEY,
                    parent_id TEXT,
                    operator TEXT,
                    timestamp TEXT,
                    fitness REAL,
                    metadata TEXT
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS snapshots (
                    id TEXT PRIMARY KEY,
                    data TEXT
                )
            """)

    def register(self, variant_id: str, parent_id: Optional[str], operator: str, fitness: float = 0.0, metadata: dict = None, snapshot: CodeSnapshot = None):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO variants (id, parent_id, operator, timestamp, fitness, metadata) VALUES (?, ?, ?, ?, ?, ?)",
                (variant_id, parent_id, operator, datetime.now().isoformat(), fitness, json.dumps(metadata or {}))
            )
            if snapshot:
                import dataclasses
                snap_data = json.dumps(dataclasses.asdict(snapshot))
                conn.execute("INSERT OR REPLACE INTO snapshots (id, data) VALUES (?, ?)", (variant_id, snap_data))

    def get_lineage(self, variant_id: str) -> List[str]:
        lineage = []
        current_id = variant_id
        while current_id:
            lineage.append(current_id)
            with sqlite3.connect(self.db_path) as conn:
                row = conn.execute("SELECT parent_id FROM variants WHERE id = ?", (current_id,)).fetchone()
                current_id = row[0] if row else None
        return lineage

    def clear(self):
        """Wipes the entire mutation database."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("DROP TABLE IF EXISTS variants")
        self._init_db()
        print(f"Database {self.db_path} has been cleared.")
