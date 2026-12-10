"""Synthetic end-of-line (EOL) test data for SiC and IGBT power modules.

One CSV file per production lot, the way a test station would drop files into a
shared folder. The generator injects three kinds of problems on purpose:

1. **Process drift** (the real engineering signal the agent should find)
   * SiC lot ``S07``: turn-off energy E_off shifted up (e.g. a new gate-driver
     resistor value or a die lot with higher output capacitance).
   * IGBT lot ``I05``: thermal resistance R_th(j-c) shifted up (e.g. solder
     voids in the die attach).
2. **Single defective parts** (e.g. a die with high leakage).
3. **Data-quality errors** that a cleansing step must catch: missing values,
   wrong units, duplicates, retests, product-code spelling variants, text in
   numeric columns, missing serial numbers and out-of-range test temperature.

The ground truth (which rows were corrupted and how) is returned separately, so
the tests can check that the cleansing step finds every injected error.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from .specs import IGBT, PARAMETERS, SIC, SPEC_LIMITS

COLUMNS = [
    "serial_no",
    "lot_id",
    "product",
    "station",
    "tested_at",
    "case_temp_c",
    *PARAMETERS,
]

# (product, lot_id) -> {parameter: shift in units of process sd}
DRIFTS: dict[tuple[str, str], dict[str, float]] = {
    (SIC, "S07"): {"e_off_mj": 2.0},
    (IGBT, "I05"): {"r_th_jc_kw": 2.5},
}


@dataclass
class GeneratedData:
    lots: dict[str, pd.DataFrame]  # lot_id -> raw rows as written to CSV
    injected: list[dict] = field(default_factory=list)  # ground truth of errors

    @property
    def combined(self) -> pd.DataFrame:
        return pd.concat(self.lots.values(), ignore_index=True)


def _lot_frame(
    rng: np.random.Generator,
    product: str,
    lot_id: str,
    n: int,
    start: datetime,
    serial_start: int,
) -> pd.DataFrame:
    limits = SPEC_LIMITS[product]
    drift = DRIFTS.get((product, lot_id), {})
    prefix = "S" if product == SIC else "I"
    rows: dict[str, object] = {
        "serial_no": [f"{prefix}{serial_start + i:06d}" for i in range(n)],
        "lot_id": lot_id,
        "product": product,
        "station": rng.choice(["EOL-1", "EOL-2"], size=n),
        "tested_at": [
            (start + timedelta(minutes=3 * i)).isoformat(timespec="seconds")
            for i in range(n)
        ],
        "case_temp_c": np.round(rng.normal(25.0, 1.0, size=n), 1),
    }
    for param in PARAMETERS:
        if param not in limits:
            rows[param] = np.nan
            continue
        lim = limits[param]
        mean = lim.nominal + drift.get(param, 0.0) * lim.sd
        if param == "leakage_ua":
            # leakage is right-skewed: log-normal with the given median/spread
            sigma = np.sqrt(np.log(1 + (lim.sd / lim.nominal) ** 2))
            values = rng.lognormal(np.log(mean), sigma, size=n)
        else:
            values = rng.normal(mean, lim.sd, size=n)
        rows[param] = values
    frame = pd.DataFrame(rows)
    for param in PARAMETERS:
        decimals = 4 if param == "r_th_jc_kw" else 3
        frame[param] = frame[param].round(decimals)
    return frame


def _inject_defects(rng: np.random.Generator, frame: pd.DataFrame, log: list[dict]) -> set[int]:
    """Single defective parts: a real hardware fault, not a data error.

    Returns the row indices used, so data errors are not put on the same rows
    (otherwise a defect could be quarantined for a data error and never judged).
    """
    rows: set[int] = set()
    product = frame["product"].iloc[0]
    for _ in range(rng.poisson(0.6)):
        i = int(rng.integers(len(frame)))
        param = str(rng.choice(["leakage_ua", "v_th_v", "e_on_mj"]))
        lim = SPEC_LIMITS[product][param]
        if param == "leakage_ua":
            value = lim.usl * rng.uniform(1.5, 4.0)
        elif param == "v_th_v":
            value = lim.lsl - rng.uniform(0.1, 0.4)
        else:
            value = lim.usl * rng.uniform(1.05, 1.2)
        frame.loc[i, param] = round(float(value), 3)
        rows.add(i)
        log.append(
            {"kind": "defect", "lot_id": frame.loc[i, "lot_id"],
             "serial_no": frame.loc[i, "serial_no"], "parameter": param}
        )
    return rows


def _inject_data_errors(
    rng: np.random.Generator, frame: pd.DataFrame, log: list[dict], avoid: set[int] = frozenset()
) -> pd.DataFrame:
    """Typical errors in exported test files. Returns the corrupted frame."""
    frame = frame.astype({p: "object" for p in PARAMETERS})
    frame["case_temp_c"] = frame["case_temp_c"].astype("object")
    product = frame["product"].iloc[0]
    lot = frame["lot_id"].iloc[0]
    conduction = "r_ds_on_mohm" if product == SIC else "v_ce_sat_v"
    n = len(frame)
    used: set[int] = set(avoid)

    def pick() -> int:
        while True:
            i = int(rng.integers(n))
            if i not in used:
                used.add(i)
                return i

    def note(kind: str, i: int, **extra) -> None:
        log.append({"kind": kind, "lot_id": lot, "serial_no": frame.loc[i, "serial_no"], **extra})

    # product code spelling variants (harmless once normalised)
    for _ in range(2):
        i = pick()
        frame.loc[i, "product"] = str(
            rng.choice([product.replace("-", "_"), product.lower(), f" {product} "])
        )
        note("product_alias", i)

    # missing value in a measured parameter -> row cannot be judged
    i = pick()
    frame.loc[i, conduction] = np.nan
    note("missing_value", i, parameter=conduction)

    # text in a numeric column (tester error code)
    i = pick()
    frame.loc[i, "e_off_mj"] = str(rng.choice(["ERR", "n/a", "---"]))
    note("non_numeric", i, parameter="e_off_mj")

    # wrong unit: SiC R_DS(on) exported in Ohm, or energy exported in uJ
    i = pick()
    if product == SIC:
        frame.loc[i, "r_ds_on_mohm"] = round(float(frame.loc[i, "r_ds_on_mohm"]) / 1000, 7)
        note("unit_ohm", i, parameter="r_ds_on_mohm")
    else:
        frame.loc[i, "e_on_mj"] = round(float(frame.loc[i, "e_on_mj"]) * 1000, 1)
        note("unit_uj", i, parameter="e_on_mj")

    # test temperature outside the station window
    i = pick()
    frame.loc[i, "case_temp_c"] = round(float(rng.choice([12.5, 41.0, 55.3])), 1)
    note("temp_out_of_range", i)

    # missing serial number
    i = pick()
    note("missing_serial", i)
    frame.loc[i, "serial_no"] = ""

    extra = []
    # exact duplicate row (exported twice)
    i = pick()
    extra.append(frame.loc[[i]].copy())
    note("duplicate", i)

    # retest: same serial, later timestamp, slightly different values
    i = pick()
    retest = frame.loc[[i]].copy()
    t = datetime.fromisoformat(str(frame.loc[i, "tested_at"])) + timedelta(hours=2)
    retest["tested_at"] = t.isoformat(timespec="seconds")
    for p in PARAMETERS:
        v = retest[p].iloc[0]
        if isinstance(v, float) and not np.isnan(v):
            retest[p] = round(v * float(rng.normal(1.0, 0.002)), 4)
    extra.append(retest)
    note("retest", i)

    return pd.concat([frame, *extra], ignore_index=True)


def generate(
    seed: int = 42,
    lots_per_product: int = 8,
    parts_per_lot: int = 60,
    with_errors: bool = True,
) -> GeneratedData:
    rng = np.random.default_rng(seed)
    start = datetime(2026, 10, 5, 6, 0, 0)
    out = GeneratedData(lots={})
    serial = 1
    for product, letter in ((SIC, "S"), (IGBT, "I")):
        for k in range(1, lots_per_product + 1):
            lot_id = f"{letter}{k:02d}"
            frame = _lot_frame(
                rng, product, lot_id, parts_per_lot,
                start + timedelta(days=2 * k), serial,
            )
            serial += parts_per_lot
            if with_errors:
                defect_rows = _inject_defects(rng, frame, out.injected)
                frame = _inject_data_errors(rng, frame, out.injected, avoid=defect_rows)
            out.lots[lot_id] = frame[COLUMNS]
    return out


def write_lots(data: GeneratedData, folder: str | Path) -> list[Path]:
    """Write one CSV per lot, named like a test-station export."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for lot_id, frame in data.lots.items():
        path = folder / f"EOL_{lot_id}.csv"
        frame.to_csv(path, index=False)
        paths.append(path)
    return paths
