import numpy as np
import pandas as pd
import pytest

from pmtest.evaluation import cpk, detect_drift, judge, lot_parameter_stats, lot_summary
from pmtest.generator import generate
from pmtest.specs import IGBT, SIC, SPEC_LIMITS


def test_cpk_matches_formula():
    rng = np.random.default_rng(0)
    v = pd.Series(rng.normal(10, 1, 500))
    mean, sd = v.mean(), v.std(ddof=1)
    expected = min((16 - mean) / (3 * sd), (mean - 7) / (3 * sd))
    assert cpk(v, 7, 16) == pytest.approx(expected, abs=1e-3)


def test_cpk_one_sided():
    v = pd.Series(np.linspace(1, 3, 50))
    assert cpk(v, None, 5) == pytest.approx((5 - v.mean()) / (3 * v.std(ddof=1)), abs=1e-3)


def test_cpk_needs_enough_parts():
    assert cpk(pd.Series([1.0, 2.0, 3.0]), 0, 5) is None


def test_lognormal_cpk_is_robust_to_one_outlier():
    rng = np.random.default_rng(1)
    v = pd.Series(rng.lognormal(np.log(40), 0.36, 60))
    v.iloc[0] = 2500  # one defective die
    assert cpk(v, None, 1000, "normal") < 1.0  # normal Cpk would raise a false alarm
    assert cpk(v, None, 1000, "lognormal") > 1.33


def _clean_frame(product, lot_shifts=None, n_lots=6, n=60, seed=3):
    rng = np.random.default_rng(seed)
    rows = []
    for k in range(n_lots):
        lot = f"{'S' if product == SIC else 'I'}{k + 1:02d}"
        for i in range(n):
            row = {"lot_id": lot, "product": product, "serial_no": f"X{k}{i}",
                   "tested_at": pd.Timestamp("2026-10-01") + pd.Timedelta(minutes=k * 1000 + i)}
            for p, lim in SPEC_LIMITS[product].items():
                shift = (lot_shifts or {}).get((lot, p), 0.0)
                row[p] = rng.normal(lim.nominal + shift * lim.sd, lim.sd)
            rows.append(row)
    return pd.DataFrame(rows)


def test_judge_flags_out_of_spec_part():
    df = _clean_frame(IGBT, n_lots=1)
    df.loc[0, "v_ce_sat_v"] = 2.5
    df.loc[1, "v_th_v"] = 4.0
    j = judge(df)
    assert not j.loc[0, "passed"] and j.loc[0, "fail_reasons"] == "v_ce_sat_v>USL"
    assert j.loc[1, "fail_reasons"] == "v_th_v<LSL"


def test_drift_detects_shifted_lot_only():
    df = judge(_clean_frame(SIC, {("S04", "e_off_mj"): 2.0}))
    d = detect_drift(df)
    flagged = d[d["drift"]]
    assert list(zip(flagged["lot_id"], flagged["parameter"], strict=True)) == [("S04", "e_off_mj")]
    assert 1.5 < flagged["shift_sd"].iloc[0] < 3.0  # true shift 2.0 sd + estimation noise


def test_drift_ignores_single_defect():
    df = _clean_frame(SIC)
    df.loc[5, "e_off_mj"] = 50.0  # one broken part must not look like a lot drift
    assert not detect_drift(judge(df))["drift"].any()


def test_lot_status_rules():
    df = judge(_clean_frame(SIC, {("S02", "r_th_jc_kw"): 2.5}))
    stats, drift = lot_parameter_stats(df), detect_drift(df)
    s = lot_summary(df, stats, drift).set_index("lot_id")
    assert s.loc["S02", "status"] == "ALERT" and s.loc["S02", "drifted_parameters"] == "r_th_jc_kw"
    assert s.loc["S01", "status"] == "OK"


def test_generator_is_reproducible():
    a, b = generate(seed=11).combined, generate(seed=11).combined
    pd.testing.assert_frame_equal(a, b)
