"""Data cleansing and validation for raw EOL test files.

Order of the steps matters, so it is fixed here and every step is logged:

1. normalise text (whitespace, product code aliases)
2. reject rows that cannot be identified (no serial, unknown product)
3. convert measurements to numbers; text such as ``ERR`` -> quarantine
4. repair *known* unit errors (R_DS(on) in Ohm, energies in uJ)
5. reject rows with a missing required measurement
6. reject rows tested outside the station's temperature window
7. drop exact duplicates; keep only the latest test of a retested serial
8. final schema check with pandera (types, physically possible ranges)

Rows are never silently dropped: every removed row ends up either in
``quarantine`` (with a reason) or is counted in ``actions`` (duplicates and
superseded retests, whose information is kept in the surviving row).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import pandera.pandas as pa

from .specs import CASE_TEMP_RANGE_C, PARAMETERS, PRODUCT_ALIASES, SIC, parameters_for

ID_COLUMNS = ["serial_no", "lot_id", "product", "station", "tested_at"]
REQUIRED_COLUMNS = [*ID_COLUMNS, "case_temp_c", *PARAMETERS]

# Below this, a SiC R_DS(on) "in mOhm" is really a value in Ohm (4.2 mOhm = 0.0042 Ohm).
OHM_THRESHOLD = 0.05
# Above this, a switching energy "in mJ" is really a value in uJ.
MICROJOULE_THRESHOLD = 1000.0


class SchemaError(ValueError):
    """The file does not have the expected columns."""


@dataclass
class CleanResult:
    clean: pd.DataFrame
    quarantine: pd.DataFrame  # raw values + ``reason``
    actions: Counter = field(default_factory=Counter)

    @property
    def rows_in(self) -> int:
        return int(self.actions["rows_in"])


# Physically possible values (not spec limits!). A value outside these is a
# data error, not a bad part.
CLEAN_SCHEMA = pa.DataFrameSchema(
    {
        "serial_no": pa.Column(str, pa.Check.str_matches(r"^[SI]\d{6}$")),
        "lot_id": pa.Column(str, pa.Check.str_matches(r"^[SI]\d{2}$")),
        "product": pa.Column(str, pa.Check.isin(list(PRODUCT_ALIASES.values()))),
        "station": pa.Column(str),
        "tested_at": pa.Column("datetime64[ns]"),
        "case_temp_c": pa.Column(float, pa.Check.in_range(*CASE_TEMP_RANGE_C)),
        "v_th_v": pa.Column(float, pa.Check.in_range(0.5, 10.0)),
        "r_ds_on_mohm": pa.Column(float, pa.Check.in_range(0.5, 50.0), nullable=True),
        "v_ce_sat_v": pa.Column(float, pa.Check.in_range(0.5, 5.0), nullable=True),
        "leakage_ua": pa.Column(float, pa.Check.in_range(0.0, 100_000.0)),
        "e_on_mj": pa.Column(float, pa.Check.in_range(0.1, 500.0)),
        "e_off_mj": pa.Column(float, pa.Check.in_range(0.1, 500.0)),
        "r_th_jc_kw": pa.Column(float, pa.Check.in_range(0.01, 1.0)),
    },
    strict=True,
    coerce=True,
)


def _normalise_product(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    key = value.strip().upper()
    return PRODUCT_ALIASES.get(key)


def clean(raw: pd.DataFrame) -> CleanResult:
    """Clean one raw test file (all columns read as text)."""
    missing = [c for c in REQUIRED_COLUMNS if c not in raw.columns]
    if missing:
        raise SchemaError(f"missing columns: {', '.join(missing)}")

    actions: Counter = Counter(rows_in=len(raw))
    df = raw[REQUIRED_COLUMNS].copy().astype("object")
    df["_row"] = np.arange(len(df))
    raw_view = df.copy()  # original text, for the quarantine table
    reasons: dict[int, str] = {}

    def reject(mask: pd.Series, reason) -> None:
        for idx in df.index[mask]:
            row = int(df.at[idx, "_row"])
            if row not in reasons:
                reasons[row] = reason(idx) if callable(reason) else reason

    # 1. text normalisation (compare with the raw text, so " SIC-HB-1200 " counts)
    original_product = df["product"].copy()
    for col in ID_COLUMNS:
        df[col] = df[col].map(lambda v: v.strip() if isinstance(v, str) else v)
    normalised = df["product"].map(_normalise_product)
    actions["product_code_normalised"] = int(
        (normalised.notna() & (normalised != original_product)).sum()
    )
    df["product"] = normalised

    # 2. identification
    reject(df["serial_no"].isna() | (df["serial_no"] == ""), "missing_serial")
    reject(df["product"].isna(), "unknown_product")
    df = df[~df["_row"].isin(reasons)]

    # 3. numbers
    numeric_cols = ["case_temp_c", *PARAMETERS]
    for col in numeric_cols:
        text = df[col]
        num = pd.to_numeric(text, errors="coerce")
        bad = num.isna() & text.notna() & (text.astype(str).str.strip() != "")
        reject(bad, f"non_numeric:{col}")
        df[col] = num
    df = df[~df["_row"].isin(reasons)]

    # 4. known unit errors
    sic = df["product"] == SIC
    ohm = sic & (df["r_ds_on_mohm"] < OHM_THRESHOLD)
    df.loc[ohm, "r_ds_on_mohm"] = df.loc[ohm, "r_ds_on_mohm"] * 1000
    actions["unit_fixed:r_ds_on_mohm(Ohm->mOhm)"] = int(ohm.sum())
    for col in ("e_on_mj", "e_off_mj"):
        uj = df[col] > MICROJOULE_THRESHOLD
        df.loc[uj, col] = df.loc[uj, col] / 1000
        actions[f"unit_fixed:{col}(uJ->mJ)"] = int(uj.sum())

    # 5. missing required measurements (depends on product)
    for idx, row in df.iterrows():
        for param in parameters_for(row["product"]):
            if pd.isna(row[param]):
                reject(df.index == idx, f"missing_value:{param}")
                break
    df = df[~df["_row"].isin(reasons)]

    # 6. temperature window
    lo, hi = CASE_TEMP_RANGE_C
    reject(~df["case_temp_c"].between(lo, hi), "temp_out_of_range")
    df = df[~df["_row"].isin(reasons)]

    # 7. duplicates and retests
    before = len(df)
    df = df.drop_duplicates(subset=[c for c in df.columns if c != "_row"])
    actions["duplicate_removed"] = before - len(df)
    df["tested_at"] = pd.to_datetime(df["tested_at"], errors="coerce")
    reject(df["tested_at"].isna(), "bad_timestamp")
    df = df[~df["_row"].isin(reasons)]
    before = len(df)
    df = df.sort_values("tested_at").drop_duplicates("serial_no", keep="last")
    actions["retest_superseded"] = before - len(df)

    # 8. schema check (lazy: collect every failure, then quarantine those rows)
    df = df.reset_index(drop=True)
    rows = df.pop("_row")
    try:
        df = CLEAN_SCHEMA.validate(df, lazy=True)
    except pa.errors.SchemaErrors as err:
        cases = err.failure_cases.dropna(subset=["index"])
        for idx, group in cases.groupby("index"):
            reasons[int(rows.iloc[int(idx)])] = "schema:" + ",".join(
                sorted(group["column"].astype(str).unique())
            )
        keep = ~rows.isin(reasons).to_numpy()
        df = CLEAN_SCHEMA.validate(df[keep].reset_index(drop=True))
        rows = rows[keep].reset_index(drop=True)

    quarantine = raw_view[raw_view["_row"].isin(reasons)].copy()
    quarantine["reason"] = quarantine["_row"].map(reasons)
    quarantine = quarantine.rename(columns={"_row": "source_row"})
    for reason, count in Counter(reasons.values()).items():
        actions[f"quarantined:{reason}"] = count
    actions["rows_clean"] = len(df)
    actions["rows_quarantined"] = len(quarantine)
    df = df.sort_values(["lot_id", "serial_no"]).reset_index(drop=True)
    return CleanResult(clean=df, quarantine=quarantine.reset_index(drop=True), actions=actions)


def read_raw_csv(source) -> pd.DataFrame:
    """Read a test-station CSV with every column as text (no silent conversion)."""
    return pd.read_csv(source, dtype=str, keep_default_na=False, na_values=[""])
