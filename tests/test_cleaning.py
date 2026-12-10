import pandas as pd
import pytest

from pmtest.cleaning import SchemaError, clean


def frame(*rows):
    return pd.DataFrame(list(rows))


def test_valid_row_passes_unchanged(make_row):
    res = clean(frame(make_row()))
    assert len(res.clean) == 1 and res.quarantine.empty
    assert res.clean.loc[0, "r_ds_on_mohm"] == pytest.approx(4.2)


@pytest.mark.parametrize("code", [" SIC-HB-1200 ", "sic-hb-1200", "SIC_HB_1200"])
def test_product_aliases_are_normalised(make_row, code):
    res = clean(frame(make_row(product=code)))
    assert res.clean.loc[0, "product"] == "SIC-HB-1200"
    assert res.actions["product_code_normalised"] == 1


def test_unknown_product_is_quarantined(make_row):
    res = clean(frame(make_row(product="GAN-HB-650")))
    assert res.clean.empty and res.quarantine.loc[0, "reason"] == "unknown_product"


def test_rds_on_in_ohm_is_converted_to_mohm(make_row):
    res = clean(frame(make_row(r_ds_on_mohm="0.0042")))
    assert res.clean.loc[0, "r_ds_on_mohm"] == pytest.approx(4.2)
    assert res.actions["unit_fixed:r_ds_on_mohm(Ohm->mOhm)"] == 1


def test_energy_in_microjoule_is_converted(make_row):
    res = clean(frame(make_row(e_on_mj="8000")))
    assert res.clean.loc[0, "e_on_mj"] == pytest.approx(8.0)


@pytest.mark.parametrize("text", ["ERR", "n/a", "---"])
def test_text_in_numeric_column_is_quarantined(make_row, text):
    res = clean(frame(make_row(e_off_mj=text)))
    assert res.clean.empty
    assert res.quarantine.loc[0, "reason"] == "non_numeric:e_off_mj"


def test_missing_required_value_is_quarantined(make_row):
    res = clean(frame(make_row(r_ds_on_mohm=None)))
    assert res.quarantine.loc[0, "reason"] == "missing_value:r_ds_on_mohm"


def test_igbt_does_not_need_rds_on(make_row):
    row = make_row(serial_no="I000001", lot_id="I01", product="IGBT-HB-1200",
                   r_ds_on_mohm=None, v_ce_sat_v="1.75", v_th_v="5.8")
    assert len(clean(frame(row)).clean) == 1


@pytest.mark.parametrize("temp", ["12.5", "41.0"])
def test_temperature_outside_window_is_quarantined(make_row, temp):
    res = clean(frame(make_row(case_temp_c=temp)))
    assert res.quarantine.loc[0, "reason"] == "temp_out_of_range"


def test_missing_serial_is_quarantined(make_row):
    assert clean(frame(make_row(serial_no=""))).quarantine.loc[0, "reason"] == "missing_serial"


def test_exact_duplicate_is_removed(make_row):
    res = clean(frame(make_row(), make_row()))
    assert len(res.clean) == 1 and res.actions["duplicate_removed"] == 1


def test_retest_keeps_latest_result(make_row):
    first = make_row(r_ds_on_mohm="4.9")
    retest = make_row(r_ds_on_mohm="4.3", tested_at="2026-10-07T08:00:00")
    res = clean(frame(retest, first))  # order in file must not matter
    assert len(res.clean) == 1
    assert res.clean.loc[0, "r_ds_on_mohm"] == pytest.approx(4.3)
    assert res.actions["retest_superseded"] == 1


def test_physically_impossible_value_fails_schema(make_row):
    res = clean(frame(make_row(r_th_jc_kw="5.0"), make_row(serial_no="S000002")))
    assert len(res.clean) == 1
    assert res.quarantine.loc[0, "reason"].startswith("schema:")
    assert "r_th_jc_kw" in res.quarantine.loc[0, "reason"]


def test_missing_column_raises(make_row):
    with pytest.raises(SchemaError, match="r_th_jc_kw"):
        clean(frame(make_row()).drop(columns=["r_th_jc_kw"]))


def test_no_row_is_lost(data):
    """Every input row is clean, quarantined, a removed duplicate or a superseded retest."""
    from tests.conftest import as_raw

    raw = as_raw(data.lots["S03"])
    res = clean(raw)
    a = res.actions
    assert a["rows_in"] == a["rows_clean"] + a["rows_quarantined"] + a["duplicate_removed"] + a["retest_superseded"]
