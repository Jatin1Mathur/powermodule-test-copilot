"""Judge parts against spec limits, summarise lots and detect process drift.

Three different questions, three different tools:

* **Is this part good?**  -> compare each value with the spec limits (pass/fail).
* **Is this lot capable?** -> process capability Cpk per parameter.
  Cpk = min(USL - mean, mean - LSL) / (3 * sd). 1.33 is the usual minimum.
* **Has the process moved?** -> drift: how far a lot's median is from the
  typical lot median, in units of the normal within-lot spread. Medians and a
  MAD-based spread are used so one defective part cannot fake a drift.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .specs import SPEC_LIMITS, UNITS, parameters_for

CPK_TARGET = 1.33
CPK_ALERT = 1.00
YIELD_ALERT_PCT = 95.0
DRIFT_THRESHOLD_SD = 1.0  # lot median moved by >= 1 within-lot sd
MIN_PARTS_FOR_STATS = 10


def judge(clean: pd.DataFrame) -> pd.DataFrame:
    """Add ``passed`` and ``fail_reasons`` (e.g. ``leakage_ua>USL``) per part."""
    out = clean.copy()
    reasons = []
    for _, row in out.iterrows():
        fails = []
        for param, lim in SPEC_LIMITS[row["product"]].items():
            value = row[param]
            if lim.usl is not None and value > lim.usl:
                fails.append(f"{param}>USL")
            if lim.lsl is not None and value < lim.lsl:
                fails.append(f"{param}<LSL")
        reasons.append(";".join(fails))
    out["fail_reasons"] = reasons
    out["passed"] = out["fail_reasons"] == ""
    return out


def cpk(
    values: pd.Series, lsl: float | None, usl: float | None, distribution: str = "normal"
) -> float | None:
    """Process capability index; one-sided if only one limit exists.

    For log-normal parameters the values and limits are log-transformed first.
    """
    values = values.dropna()
    if distribution == "lognormal":
        values = np.log(values[values > 0])
        lsl = np.log(lsl) if lsl else None
        usl = np.log(usl) if usl else None
    if len(values) < MIN_PARTS_FOR_STATS:
        return None
    mean, sd = float(values.mean()), float(values.std(ddof=1))
    if sd == 0:
        return None
    sides = []
    if usl is not None:
        sides.append((usl - mean) / (3 * sd))
    if lsl is not None:
        sides.append((mean - lsl) / (3 * sd))
    return round(min(sides), 3)


def lot_parameter_stats(judged: pd.DataFrame) -> pd.DataFrame:
    """One row per (lot, parameter): mean, sd, median, Cpk, out-of-spec count."""
    rows = []
    for (lot_id, product), lot in judged.groupby(["lot_id", "product"]):
        for param in parameters_for(product):
            lim = SPEC_LIMITS[product][param]
            v = lot[param]
            rows.append(
                {
                    "lot_id": lot_id,
                    "product": product,
                    "parameter": param,
                    "unit": UNITS[param],
                    "n": int(v.notna().sum()),
                    "mean": round(float(v.mean()), 5),
                    "sd": round(float(v.std(ddof=1)), 5),
                    "median": round(float(v.median()), 5),
                    "lsl": lim.lsl,
                    "usl": lim.usl,
                    "cpk": cpk(v, lim.lsl, lim.usl, lim.distribution),
                    "out_of_spec": int(
                        lot["fail_reasons"].str.contains(f"{param}[<>]", regex=True).sum()
                    ),
                }
            )
    return pd.DataFrame(rows)


def detect_drift(judged: pd.DataFrame) -> pd.DataFrame:
    """Shift of each lot's median vs. the median of all lots of that product.

    ``shift_sd`` = (lot median - typical lot median) / within-lot robust sd.
    """
    rows = []
    for product, prod in judged.groupby("product"):
        for param in parameters_for(product):
            medians = prod.groupby("lot_id")[param].median()
            # robust within-lot spread: MAD of each lot, pooled by median
            mads = prod.groupby("lot_id")[param].apply(
                lambda s: float(np.median(np.abs(s - s.median())))
            )
            spread = 1.4826 * float(mads.median())
            centre = float(medians.median())
            if spread == 0 or len(medians) < 3:
                continue
            for lot_id, med in medians.items():
                n = int(prod.loc[prod["lot_id"] == lot_id, param].notna().sum())
                shift = (float(med) - centre) / spread
                rows.append(
                    {
                        "product": product,
                        "lot_id": lot_id,
                        "parameter": param,
                        "unit": UNITS[param],
                        "lot_median": round(float(med), 5),
                        "typical_median": round(centre, 5),
                        "shift_sd": round(shift, 2),
                        "n": n,
                        "drift": bool(abs(shift) >= DRIFT_THRESHOLD_SD and n >= MIN_PARTS_FOR_STATS),
                    }
                )
    cols = ["product", "lot_id", "parameter", "unit", "lot_median", "typical_median",
            "shift_sd", "n", "drift"]
    return pd.DataFrame(rows, columns=cols)


def lot_summary(judged: pd.DataFrame, stats: pd.DataFrame, drift: pd.DataFrame) -> pd.DataFrame:
    """One row per lot with yield, worst Cpk, drifted parameters and a status."""
    rows = []
    for (lot_id, product), lot in judged.groupby(["lot_id", "product"]):
        s = stats[stats["lot_id"] == lot_id].dropna(subset=["cpk"])
        worst = s.loc[s["cpk"].idxmin()] if len(s) else None
        drifted = drift[(drift["lot_id"] == lot_id) & drift["drift"]]["parameter"].tolist()
        yield_pct = round(100.0 * float(lot["passed"].mean()), 1)
        worst_cpk = float(worst["cpk"]) if worst is not None else None
        if yield_pct < YIELD_ALERT_PCT or drifted or (worst_cpk is not None and worst_cpk < CPK_ALERT):
            status = "ALERT"
        elif (worst_cpk is not None and worst_cpk < CPK_TARGET) or (~lot["passed"]).any():
            status = "WARNING"  # capability below target, or single defective parts
        else:
            status = "OK"
        rows.append(
            {
                "lot_id": lot_id,
                "product": product,
                "n": len(lot),
                "passed": int(lot["passed"].sum()),
                "failed": int((~lot["passed"]).sum()),
                "yield_pct": yield_pct,
                "worst_parameter": worst["parameter"] if worst is not None else None,
                "worst_cpk": worst_cpk,
                "drifted_parameters": ",".join(drifted),
                "first_test": lot["tested_at"].min().isoformat(),
                "last_test": lot["tested_at"].max().isoformat(),
                "status": status,
            }
        )
    return pd.DataFrame(rows)


def alerts_text(summary: pd.DataFrame, drift: pd.DataFrame) -> list[str]:
    """Short human-readable alert lines (used in the Teams message)."""
    lines = []
    for _, lot in summary[summary["status"] != "OK"].iterrows():
        parts = [f"Lot {lot['lot_id']} ({lot['product']}): {lot['status']}",
                 f"yield {lot['yield_pct']} %"]
        if lot["worst_cpk"] is not None:
            parts.append(f"worst Cpk {lot['worst_cpk']} ({lot['worst_parameter']})")
        for _, d in drift[(drift["lot_id"] == lot["lot_id"]) & drift["drift"]].iterrows():
            parts.append(
                f"{d['parameter']} drifted {d['shift_sd']:+.1f} sd "
                f"(median {d['lot_median']} vs {d['typical_median']} {d['unit']})"
            )
        lines.append(" | ".join(parts))
    return lines
