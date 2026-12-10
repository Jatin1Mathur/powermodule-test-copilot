import base64

import pytest
from fastapi.testclient import TestClient

from pmtest.api import app, get_store
from pmtest.generator import write_lots


@pytest.fixture
def client(store, data, tmp_path):
    app.dependency_overrides[get_store] = lambda: store
    c = TestClient(app)
    for path in write_lots(data, tmp_path / "raw"):
        r = c.post("/validate", params={"file_name": path.name}, content=path.read_bytes(),
                   headers={"content-type": "text/csv"})
        assert r.status_code == 200
    c.raw = tmp_path / "raw"
    yield c
    app.dependency_overrides.clear()


def test_health(client):
    assert client.get("/health").json()["modules_stored"] > 0


def test_validate_with_base64_json_like_power_automate(client):
    content = (client.raw / "EOL_S07.csv").read_bytes()
    r = client.post("/validate", json={"file_name": "EOL_S07.csv",
                                       "content_base64": base64.b64encode(content).decode()})
    body = r.json()
    assert r.status_code == 200 and body["status"] == "ALERT"
    assert "e_off_mj drifted" in body["alert_text"]
    assert body["rows_in"] == body["rows_clean"] + body["rows_quarantined"] + \
        body["duplicates_removed"] + body["retests_superseded"]


def test_validate_with_multipart(client):
    content = (client.raw / "EOL_I02.csv").read_bytes()
    r = client.post("/validate", files={"file": ("EOL_I02.csv", content, "text/csv")})
    assert r.status_code == 200 and r.json()["file_name"] == "EOL_I02.csv"


def test_validate_rejects_empty_and_bad_base64(client):
    assert client.post("/validate", content=b"  ", headers={"content-type": "text/csv"}).status_code == 422
    r = client.post("/validate", json={"file_name": "x.csv", "content_base64": "%%%"})
    assert r.status_code == 422


def test_drift_answers_which_lot_drifted(client):
    items = client.get("/drift", params={"parameter": "e_off_mj"}).json()
    assert [(i["lot_id"], i["drift"]) for i in items] == [("S07", True)]


def test_lots_filter_and_detail(client):
    alerts = {lot["lot_id"] for lot in client.get("/lots", params={"status": "ALERT"}).json()}
    assert {"S07", "I05"} <= alerts
    detail = client.get("/lots/s07").json()  # case-insensitive
    assert {p["parameter"] for p in detail["parameters"]} >= {"e_off_mj", "r_ds_on_mohm"}
    assert client.get("/lots/X99").status_code == 404


def test_quarantine_and_runs(client):
    q = client.get("/quarantine", params={"lot_id": "S01"}).json()
    assert q and all(row["reason"] for row in q)
    runs = client.get("/runs").json()
    assert len(runs) == 16 and all(r["status"] != "FAILED" for r in runs)


def test_api_key_is_enforced_when_set(client, monkeypatch):
    monkeypatch.setenv("PMTEST_API_KEY", "secret")
    assert client.get("/lots").status_code == 401
    assert client.get("/lots", headers={"x-api-key": "secret"}).status_code == 200


def test_parameters_explain_units_and_limits(client):
    p = {x["parameter"]: x for x in client.get("/parameters").json()}
    assert p["r_th_jc_kw"]["unit"] == "K/W"
    assert p["r_ds_on_mohm"]["limits"] == {"SIC-HB-1200": {"lsl": None, "usl": 5.2}}


class _FakeAzureOpenAI:
    """Stands in for openai.AzureOpenAI; records the prompt it received."""

    def __init__(self, reply="Lot S07 is ALERT ..."):
        self.reply, self.messages = reply, None
        self.chat = self
        self.completions = self

    def create(self, **kwargs):
        self.messages = kwargs["messages"]
        msg = type("M", (), {"content": self.reply})
        return type("R", (), {"choices": [type("C", (), {"message": msg})]})


def test_summary_uses_template_without_azure(client, monkeypatch):
    monkeypatch.delenv("AZURE_OPENAI_ENDPOINT", raising=False)
    body = client.get("/lots/S07/summary").json()
    assert body["source"] == "template"
    assert "e_off_mj drifted" in body["summary"] and "Hypothesis" in body["summary"]


def test_summary_passes_only_pipeline_facts_to_the_model(client):
    from pmtest.summary import facts, summarize

    lot = client.get("/lots/S07").json()
    drift = client.get("/drift", params={"parameter": "e_off_mj"}).json()
    fake = _FakeAzureOpenAI()
    text, source = summarize(facts(lot, drift), client=fake)
    assert (text, source) == ("Lot S07 is ALERT ...", "azure-openai")
    assert "Never invent numbers" in fake.messages[0]["content"]
    assert '"lot_id": "S07"' in fake.messages[1]["content"]


def test_summary_falls_back_when_model_fails(client):
    from pmtest.summary import facts, summarize

    class Broken(_FakeAzureOpenAI):
        def create(self, **kwargs):
            raise TimeoutError("service unavailable")

    lot = client.get("/lots/I05").json()
    text, source = summarize(facts(lot, []), client=Broken())
    assert source == "template" and text.startswith("Lot I05")
