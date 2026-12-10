"""SQLite storage for cleaned measurements, quarantine, lot results and runs.

SQLite keeps the project runnable with zero setup. In the Power Platform
architecture the *flow* also writes the results to Dataverse; this store is the
API's own memory, so the Copilot Studio agent can ask about any lot later.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

DEFAULT_DB = Path(os.environ.get("PMTEST_DB", "data/pmtest.sqlite"))

RUNS_DDL = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    file_name TEXT,
    started_at TEXT,
    duration_ms REAL,
    rows_in INTEGER,
    rows_clean INTEGER,
    rows_quarantined INTEGER,
    duplicates_removed INTEGER,
    retests_superseded INTEGER,
    unit_fixes INTEGER,
    lots TEXT,
    status TEXT,
    error TEXT
)
"""


class Store:
    def __init__(self, path: str | Path = DEFAULT_DB):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.execute(RUNS_DDL)

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path)
        try:
            yield con
            con.commit()
        finally:
            con.close()

    def _read(self, sql: str, params: tuple = ()) -> pd.DataFrame:
        with self.connect() as con:
            try:
                return pd.read_sql_query(sql, con, params=params)
            except (pd.errors.DatabaseError, sqlite3.OperationalError):
                return pd.DataFrame()

    # ---- measurements -------------------------------------------------
    def measurements(self) -> pd.DataFrame:
        df = self._read("SELECT * FROM measurements")
        if not df.empty:
            df["tested_at"] = pd.to_datetime(df["tested_at"])
            df["passed"] = df["passed"].astype(bool)
        return df

    def upsert_measurements(self, judged: pd.DataFrame) -> None:
        """Replace stored rows of the same serials (a re-sent file wins)."""
        old = self.measurements()
        if not old.empty:
            old = old[~old["serial_no"].isin(judged["serial_no"])]
        new = pd.concat([old, judged], ignore_index=True) if not old.empty else judged
        new = new.copy()
        new["tested_at"] = pd.to_datetime(new["tested_at"]).dt.strftime("%Y-%m-%dT%H:%M:%S")
        with self.connect() as con:
            new.to_sql("measurements", con, if_exists="replace", index=False)

    def append_quarantine(self, quarantine: pd.DataFrame, run_id: str, file_name: str) -> None:
        if quarantine.empty:
            return
        q = quarantine.astype(str).assign(run_id=run_id, file_name=file_name)
        with self.connect() as con:
            q.to_sql("quarantine", con, if_exists="append", index=False)

    def quarantine(self, lot_id: str | None = None) -> pd.DataFrame:
        if lot_id:
            return self._read("SELECT * FROM quarantine WHERE lot_id = ?", (lot_id,))
        return self._read("SELECT * FROM quarantine")

    # ---- derived tables (recomputed after every run) ------------------
    def replace_table(self, name: str, df: pd.DataFrame) -> None:
        with self.connect() as con:
            df.to_sql(name, con, if_exists="replace", index=False)

    def table(self, name: str) -> pd.DataFrame:
        return self._read(f"SELECT * FROM {name}")  # noqa: S608 (internal names only)

    # ---- monitoring ----------------------------------------------------
    def log_run(self, run: dict) -> None:
        cols = ", ".join(run)
        marks = ", ".join("?" for _ in run)
        with self.connect() as con:
            con.execute(f"INSERT OR REPLACE INTO runs ({cols}) VALUES ({marks})", tuple(run.values()))

    def runs(self, limit: int = 50) -> pd.DataFrame:
        return self._read("SELECT * FROM runs ORDER BY started_at DESC, rowid DESC LIMIT ?", (limit,))

    def reset(self) -> None:
        if self.path.exists():
            self.path.unlink()
        self.__init__(self.path)
