"""One run = one test file: clean -> judge -> store -> re-evaluate all lots."""

from __future__ import annotations

import io
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from .cleaning import SchemaError, clean, read_raw_csv
from .evaluation import alerts_text, detect_drift, judge, lot_parameter_stats, lot_summary
from .store import Store


@dataclass
class RunReport:
    run_id: str
    file_name: str
    status: str  # OK / WARNING / ALERT / FAILED
    duration_ms: float
    actions: dict
    lots: pd.DataFrame  # summary rows of the lots contained in this file
    alerts: list[str]
    error: str | None = None


def _unit_fixes(actions: dict) -> int:
    return sum(v for k, v in actions.items() if k.startswith("unit_fixed"))


def process(source, file_name: str, store: Store) -> RunReport:
    """Process one CSV (path, bytes or text) and update the store."""
    run_id = uuid.uuid4().hex[:12]
    started = datetime.now(UTC)
    t0 = time.perf_counter()
    try:
        if isinstance(source, bytes):
            source = io.BytesIO(source)
        elif isinstance(source, str) and ("\n" in source or not Path(source).exists()):
            source = io.StringIO(source)  # CSV text, not a path
        raw = read_raw_csv(source)
        result = clean(raw)
        judged = judge(result.clean)
        store.upsert_measurements(judged)
        store.append_quarantine(result.quarantine, run_id, file_name)

        everything = store.measurements()
        stats = lot_parameter_stats(everything)
        drift = detect_drift(everything)
        summary = lot_summary(everything, stats, drift)
        store.replace_table("lot_parameter_stats", stats)
        store.replace_table("drift", drift)
        store.replace_table("lots", summary)

        file_lots = sorted(judged["lot_id"].unique())
        lots = summary[summary["lot_id"].isin(file_lots)].reset_index(drop=True)
        alerts = alerts_text(lots, drift)
        statuses = set(lots["status"])
        status = "ALERT" if "ALERT" in statuses else "WARNING" if "WARNING" in statuses else "OK"
        actions = {k: int(v) for k, v in result.actions.items() if v}
        error = None
    except (SchemaError, pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
        lots, alerts, actions, file_lots = pd.DataFrame(), [], {}, []
        status, error = "FAILED", f"{type(exc).__name__}: {exc}"

    duration = round((time.perf_counter() - t0) * 1000, 1)
    store.log_run(
        {
            "run_id": run_id,
            "file_name": file_name,
            "started_at": started.isoformat(timespec="seconds"),
            "duration_ms": duration,
            "rows_in": actions.get("rows_in", 0),
            "rows_clean": actions.get("rows_clean", 0),
            "rows_quarantined": actions.get("rows_quarantined", 0),
            "duplicates_removed": actions.get("duplicate_removed", 0),
            "retests_superseded": actions.get("retest_superseded", 0),
            "unit_fixes": _unit_fixes(actions),
            "lots": ",".join(file_lots),
            "status": status,
            "error": error,
        }
    )
    return RunReport(run_id, file_name, status, duration, actions, lots, alerts, error)


def process_folder(folder: str | Path, store: Store) -> list[RunReport]:
    """Process every CSV in a folder in name order (simulates files arriving)."""
    return [process(p, p.name, store) for p in sorted(Path(folder).glob("*.csv"))]
