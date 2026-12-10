import json
from pathlib import Path

import pytest

from pmtest.benchmark import score
from pmtest.cli import gate
from pmtest.generator import generate, write_lots
from pmtest.pipeline import process, process_folder


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_end_to_end_finds_every_injected_problem(tmp_path, store, seed):
    data = generate(seed=seed)
    write_lots(data, tmp_path / "raw")
    reports = process_folder(tmp_path / "raw", store)
    m = score(data, reports, store)
    assert m["data_error_recall"] == 1.0, m["per_kind"]
    assert m["defects_caught"] == m["defects_injected"]
    assert m["false_part_fails"] == 0
    assert (m["drift_recall"], m["drift_false_positive"]) == (1.0, 0)


def test_quality_gate_thresholds_hold(tmp_path, store):
    data = generate(seed=42)
    write_lots(data, tmp_path / "raw")
    m = score(data, process_folder(tmp_path / "raw", store), store)
    thresholds = json.loads(Path("thresholds.json").read_text())
    assert gate(m, thresholds) == []


def test_gate_reports_failures():
    assert gate({"x": 0.5}, {"x": {"min": 1.0}}) == ["x=0.5 < 1.0"]


def test_resending_a_file_does_not_double_count(tmp_path, store, data):
    write_lots(data, tmp_path)
    path = tmp_path / "EOL_S01.csv"
    process(path, path.name, store)
    n = len(store.measurements())
    process(path, path.name, store)
    assert len(store.measurements()) == n


def test_unreadable_file_is_logged_as_failed(store):
    rep = process(b"not,a,test,file\n1,2,3,4\n", "junk.csv", store)
    assert rep.status == "FAILED" and "missing columns" in rep.error
    assert store.runs().iloc[0]["status"] == "FAILED"
