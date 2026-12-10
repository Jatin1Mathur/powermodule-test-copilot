"""Score the pipeline against the generator's ground truth.

Because the data is synthetic, every injected error and drift is known. This
turns "the cleansing seems to work" into numbers: how many injected problems
were found (recall) and how many alarms were false (precision).
"""

from __future__ import annotations

from collections import Counter

import pandas as pd

from .generator import DRIFTS, GeneratedData
from .pipeline import RunReport
from .store import Store

QUARANTINE_KINDS = {
    "missing_value": "missing_value",
    "non_numeric": "non_numeric",
    "temp_out_of_range": "temp_out_of_range",
}
COUNT_KINDS = {  # injected kind -> cleansing action counter
    "product_alias": "product_code_normalised",
    "duplicate": "duplicate_removed",
    "retest": "retest_superseded",
    "unit_ohm": "unit_fixed:r_ds_on_mohm(Ohm->mOhm)",
    "unit_uj": "unit_fixed:e_on_mj(uJ->mJ)",
    "missing_serial": "quarantined:missing_serial",
}


def score(data: GeneratedData, reports: list[RunReport], store: Store) -> dict:
    injected = Counter(e["kind"] for e in data.injected)
    actions: Counter = Counter()
    for r in reports:
        actions.update(r.actions)

    found: dict[str, int] = {}
    q = store.quarantine()
    for kind, prefix in QUARANTINE_KINDS.items():
        serials = {e["serial_no"] for e in data.injected if e["kind"] == kind}
        hit = q[q["reason"].str.startswith(prefix) & q["serial_no"].isin(serials)]
        found[kind] = hit["serial_no"].nunique()
    for kind, action in COUNT_KINDS.items():
        found[kind] = min(int(actions.get(action, 0)), injected.get(kind, 0))

    m = store.measurements()
    defects = {e["serial_no"] for e in data.injected if e["kind"] == "defect"}
    failed = set(m.loc[~m["passed"], "serial_no"])
    found["defect"] = len(defects & failed)
    false_fails = len(failed - defects)

    data_error_kinds = [k for k in injected if k != "defect"]
    n_err = sum(injected[k] for k in data_error_kinds)
    n_found = sum(found[k] for k in data_error_kinds)

    drift = store.table("drift")
    flagged = set(
        map(tuple, drift.loc[drift["drift"].astype(bool), ["product", "lot_id"]].to_numpy())
    )
    truth = set(DRIFTS)
    tp = len(flagged & truth)

    runs = store.runs(10_000)
    ok_runs = runs[runs["status"] != "FAILED"]
    return {
        "lots": len(data.lots),
        "rows_in": int(actions["rows_in"]),
        "rows_clean": int(actions["rows_clean"]),
        "rows_quarantined": int(actions["rows_quarantined"]),
        "data_errors_injected": n_err,
        "data_errors_found": n_found,
        "data_error_recall": round(n_found / n_err, 4) if n_err else 1.0,
        "per_kind": {k: f"{found[k]}/{injected[k] if k != 'defect' else len(defects)}"
                     for k in sorted(injected)},
        "defects_injected": len(defects),  # unique parts (two defects can hit one part)
        "defects_caught": found["defect"],
        "false_part_fails": false_fails,
        "drift_true_positive": tp,
        "drift_false_positive": len(flagged - truth),
        "drift_missed": len(truth - flagged),
        "drift_precision": round(tp / len(flagged), 4) if flagged else 0.0,
        "drift_recall": round(tp / len(truth), 4) if truth else 1.0,
        "run_success_rate": round(len(ok_runs) / len(runs), 4) if len(runs) else 0.0,
        "latency_ms_p50": float(pd.Series(runs["duration_ms"]).quantile(0.5).round(1)),
        "latency_ms_p95": float(pd.Series(runs["duration_ms"]).quantile(0.95).round(1)),
    }
