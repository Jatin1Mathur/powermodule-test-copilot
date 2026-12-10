import pandas as pd
import pytest

from pmtest.generator import COLUMNS, generate
from pmtest.store import Store


@pytest.fixture(scope="session")
def data():
    return generate(seed=7)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "test.sqlite")


def as_raw(frame: pd.DataFrame) -> pd.DataFrame:
    """What read_raw_csv would give: every column as text, empty -> NaN."""
    raw = frame.astype(object).where(frame.notna(), None)
    raw = raw.map(lambda v: None if v is None else str(v))
    return raw[COLUMNS]


@pytest.fixture
def make_row():
    """One valid SiC row as text; override fields with keyword arguments."""

    def _make(**overrides):
        row = {
            "serial_no": "S000001",
            "lot_id": "S01",
            "product": "SIC-HB-1200",
            "station": "EOL-1",
            "tested_at": "2026-10-07T06:00:00",
            "case_temp_c": "25.0",
            "v_th_v": "2.7",
            "r_ds_on_mohm": "4.2",
            "v_ce_sat_v": None,
            "leakage_ua": "8.0",
            "e_on_mj": "8.0",
            "e_off_mj": "5.0",
            "r_th_jc_kw": "0.1",
        }
        row.update(overrides)
        return row

    return _make
