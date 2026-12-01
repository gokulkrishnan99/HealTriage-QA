"""JSON + SQLite persistence store for reproducible benchmark runs."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from benchmarks.schemas import BaselineSummary


class BenchmarkStore:
    """Persists benchmark summaries to JSON files and a local SQLite database."""

    def __init__(self, results_dir: Path, db_path: Path) -> None:
        self.results_dir = results_dir
        self.db_path = db_path
        self.results_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS benchmark_runs (
                    run_id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    baseline_name TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    total_cases INTEGER NOT NULL,
                    valid_sanity_cases INTEGER NOT NULL,
                    heal_success_rate REAL,
                    false_heal_rate REAL,
                    abstention_rate REAL,
                    triage_accuracy REAL,
                    triage_heldout_macro_f1 REAL,
                    llm_routing_rate REAL,
                    avg_latency_ms REAL NOT NULL,
                    avg_cost_usd REAL NOT NULL,
                    summary_json TEXT NOT NULL
                )
                """
            )
            # Ensure older Phase 2 DBs migrate cleanly (nullable metric cols + triage cols)
            col_info = conn.execute("PRAGMA table_info(benchmark_runs)").fetchall()
            notnull_flags = {str(row[1]): int(row[3]) for row in col_info}
            needs_rebuild = any(
                notnull_flags.get(col, 0) == 1
                for col in ("heal_success_rate", "false_heal_rate", "abstention_rate")
            )
            if needs_rebuild:
                conn.execute("ALTER TABLE benchmark_runs RENAME TO benchmark_runs_old")
                conn.execute(
                    """
                    CREATE TABLE benchmark_runs (
                        run_id TEXT PRIMARY KEY,
                        timestamp TEXT NOT NULL,
                        baseline_name TEXT NOT NULL,
                        provider TEXT NOT NULL,
                        total_cases INTEGER NOT NULL,
                        valid_sanity_cases INTEGER NOT NULL,
                        heal_success_rate REAL,
                        false_heal_rate REAL,
                        abstention_rate REAL,
                        triage_accuracy REAL,
                        triage_heldout_macro_f1 REAL,
                        llm_routing_rate REAL,
                        avg_latency_ms REAL NOT NULL,
                        avg_cost_usd REAL NOT NULL,
                        summary_json TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    INSERT INTO benchmark_runs (
                        run_id, timestamp, baseline_name, provider, total_cases,
                        valid_sanity_cases, heal_success_rate, false_heal_rate,
                        abstention_rate, avg_latency_ms, avg_cost_usd, summary_json
                    )
                    SELECT
                        run_id, timestamp, baseline_name, provider, total_cases,
                        valid_sanity_cases, heal_success_rate, false_heal_rate,
                        abstention_rate, avg_latency_ms, avg_cost_usd, summary_json
                    FROM benchmark_runs_old
                    """
                )
                conn.execute("DROP TABLE benchmark_runs_old")
            else:
                for col_name, col_type in (
                    ("triage_accuracy", "REAL"),
                    ("triage_heldout_macro_f1", "REAL"),
                    ("llm_routing_rate", "REAL"),
                ):
                    if col_name not in notnull_flags:
                        conn.execute(f"ALTER TABLE benchmark_runs ADD COLUMN {col_name} {col_type}")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS healing_outcomes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    case_id TEXT NOT NULL,
                    mutation_type TEXT NOT NULL,
                    sanity_valid INTEGER NOT NULL,
                    healed INTEGER NOT NULL,
                    false_heal INTEGER NOT NULL,
                    abstained INTEGER NOT NULL,
                    confidence REAL NOT NULL,
                    latency_ms REAL NOT NULL,
                    cost_usd REAL NOT NULL,
                    FOREIGN KEY (run_id) REFERENCES benchmark_runs(run_id)
                )
                """
            )
            conn.commit()

    def save(self, summary: BaselineSummary) -> Path:
        """Persist a BaselineSummary to both JSON and SQLite."""
        json_name = f"{summary.baseline_name}_{summary.provider}_latest.json"
        json_path = self.results_dir / json_name
        json_path.write_text(summary.model_dump_json(indent=2), encoding="utf-8")

        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO benchmark_runs (
                    run_id, timestamp, baseline_name, provider, total_cases,
                    valid_sanity_cases, heal_success_rate, false_heal_rate,
                    abstention_rate, triage_accuracy, triage_heldout_macro_f1,
                    llm_routing_rate, avg_latency_ms, avg_cost_usd, summary_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    summary.run_id,
                    summary.timestamp.isoformat(),
                    summary.baseline_name,
                    summary.provider,
                    summary.total_cases,
                    summary.valid_sanity_cases,
                    summary.heal_success_rate,
                    summary.false_heal_rate,
                    summary.abstention_rate,
                    summary.triage_accuracy,
                    summary.triage_heldout_macro_f1,
                    summary.llm_routing_rate,
                    summary.avg_latency_ms,
                    summary.avg_cost_usd,
                    summary.model_dump_json(),
                ),
            )
            conn.execute("DELETE FROM healing_outcomes WHERE run_id = ?", (summary.run_id,))
            conn.executemany(
                """
                INSERT INTO healing_outcomes (
                    run_id, case_id, mutation_type, sanity_valid, healed,
                    false_heal, abstained, confidence, latency_ms, cost_usd
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        summary.run_id,
                        o.case_id,
                        o.mutation_type.value,
                        int(o.sanity_valid),
                        int(o.healed),
                        int(o.false_heal),
                        int(o.abstained),
                        o.confidence,
                        o.latency_ms,
                        o.cost_usd,
                    )
                    for o in summary.outcomes
                ],
            )
            conn.commit()
        return json_path

    def load_latest(self) -> dict[str, BaselineSummary]:
        """Load all ``*_latest.json`` summaries keyed by ``<baseline_name>:<provider>``."""
        summaries: dict[str, BaselineSummary] = {}
        for json_file in sorted(self.results_dir.glob("*_latest.json")):
            data = json.loads(json_file.read_text(encoding="utf-8"))
            summary = BaselineSummary.model_validate(data)
            summaries[f"{summary.baseline_name}:{summary.provider}"] = summary
        return summaries
