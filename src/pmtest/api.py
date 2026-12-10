"""REST API used by Power Automate (validate files) and Copilot Studio (ask).

Every endpoint has an ``operation_id`` and a description: Copilot Studio reads
these from the OpenAPI definition to decide which action answers a question,
so they are written for the agent, not only for humans.
"""

from __future__ import annotations

import base64
import binascii
import os
from typing import Literal

import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from . import __version__
from .pipeline import process
from .specs import PRODUCTS, SPEC_LIMITS, UNITS
from .store import Store
from .summary import facts, summarize

Status = Literal["OK", "WARNING", "ALERT", "FAILED"]

PARAMETER_HELP = {
    "v_th_v": "Gate threshold voltage V_GS(th) (SiC) or V_GE(th) (IGBT): gate voltage at which the switch starts to conduct.",
    "r_ds_on_mohm": "SiC on-state resistance R_DS(on): sets conduction losses (P = I^2 * R).",
    "v_ce_sat_v": "IGBT collector-emitter saturation voltage V_CE(sat): sets conduction losses (P = I * V).",
    "leakage_ua": "Blocking leakage current at rated voltage (I_DSS / I_CES): high values indicate a damaged die.",
    "e_on_mj": "Turn-on switching energy from the double-pulse test: sets switching losses with frequency.",
    "e_off_mj": "Turn-off switching energy from the double-pulse test: sets switching losses with frequency.",
    "r_th_jc_kw": "Thermal resistance junction-to-case R_th(j-c): how well heat leaves the chip; rises with solder voids.",
}


# ---------------------------------------------------------------- models
class LotSummary(BaseModel):
    lot_id: str = Field(description="Production lot, e.g. S07 (SiC) or I05 (IGBT)")
    product: str
    n: int = Field(description="Number of tested modules after cleansing")
    passed: int
    failed: int
    yield_pct: float = Field(description="Share of modules inside all spec limits, %")
    worst_parameter: str | None = Field(description="Parameter with the lowest Cpk")
    worst_cpk: float | None = Field(description="Lowest Cpk of the lot (target >= 1.33)")
    drifted_parameters: str = Field(description="Comma-separated parameters whose lot median drifted")
    first_test: str
    last_test: str
    status: Status


class ValidationReport(BaseModel):
    run_id: str
    file_name: str
    status: Status = Field(description="Worst status of the lots in the file; FAILED if unreadable")
    duration_ms: float
    rows_in: int
    rows_clean: int
    rows_quarantined: int
    duplicates_removed: int
    retests_superseded: int
    unit_fixes: int
    actions: dict[str, int] = Field(description="Every cleansing action with its count")
    lots: list[LotSummary]
    alerts: list[str] = Field(description="One line per lot that is not OK, ready for a Teams message")
    alert_text: str = Field(description="All alert lines joined with line breaks (empty if none)")
    error: str | None = None


class ParameterStat(BaseModel):
    parameter: str
    unit: str
    n: int
    mean: float
    sd: float
    median: float
    lsl: float | None
    usl: float | None
    cpk: float | None
    out_of_spec: int


class FailedPart(BaseModel):
    serial_no: str
    tested_at: str
    fail_reasons: str


class LotDetail(LotSummary):
    parameters: list[ParameterStat]
    failed_parts: list[FailedPart]


class DriftItem(BaseModel):
    product: str
    lot_id: str
    parameter: str
    unit: str
    lot_median: float
    typical_median: float
    shift_sd: float = Field(description="Shift of the lot median in units of normal within-lot spread")
    n: int
    drift: bool


class QuarantineRow(BaseModel):
    file_name: str
    serial_no: str | None
    lot_id: str | None
    reason: str = Field(description="Why the row was rejected, e.g. non_numeric:e_off_mj")


class RunLog(BaseModel):
    run_id: str
    file_name: str
    started_at: str
    duration_ms: float
    rows_in: int
    rows_clean: int
    rows_quarantined: int
    unit_fixes: int
    lots: str
    status: str
    error: str | None


class ParameterInfo(BaseModel):
    parameter: str
    unit: str
    meaning: str
    limits: dict[str, dict[str, float | None]] = Field(description="product -> {lsl, usl}")


class Base64File(BaseModel):
    file_name: str
    content_base64: str


# ---------------------------------------------------------------- app
app = FastAPI(
    title="Power-Module Test Data API",
    version=__version__,
    description=(
        "Cleans and validates end-of-line test files of SiC MOSFET and IGBT power "
        "modules, judges parts against spec limits, computes lot yield and Cpk, and "
        "detects process drift between lots."
    ),
)


def get_store() -> Store:
    return Store(os.environ.get("PMTEST_DB", "data/pmtest.sqlite"))


def check_key(x_api_key: str | None = Header(default=None)) -> None:
    expected = os.environ.get("PMTEST_API_KEY")
    if expected and x_api_key != expected:
        raise HTTPException(status_code=401, detail="invalid or missing x-api-key")


def _records(df: pd.DataFrame) -> list[dict]:
    return df.astype(object).where(df.notna(), None).to_dict(orient="records")


@app.get("/health", operation_id="Health", summary="Service and database check")
def health(store: Store = Depends(get_store)) -> dict:
    m = store.measurements()
    return {"status": "ok", "version": __version__, "modules_stored": len(m)}


@app.post(
    "/validate",
    operation_id="ValidateTestFile",
    summary="Clean, validate and evaluate one EOL test file",
    description=(
        "Send the CSV as the raw request body (text/csv or application/octet-stream), "
        "as multipart field 'file', or as JSON {file_name, content_base64}. Returns "
        "cleansing actions, lot yield, worst Cpk, drift and alert lines."
    ),
    response_model=ValidationReport,
    dependencies=[Depends(check_key)],
)
async def validate(
    request: Request,
    file_name: str = Query(default="upload.csv", description="Original file name"),
    store: Store = Depends(get_store),
) -> ValidationReport:
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None or isinstance(upload, str):
            raise HTTPException(422, "multipart field 'file' missing")
        content = await upload.read()
        file_name = upload.filename or file_name
    elif ctype.startswith("application/json"):
        try:
            body = Base64File.model_validate(await request.json())
            content = base64.b64decode(body.content_base64, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(422, f"invalid JSON body: {exc}") from exc
        file_name = body.file_name
    else:
        content = await request.body()
    if not content.strip():
        raise HTTPException(422, "empty file")

    rep = process(content, file_name, store)
    a = rep.actions
    return ValidationReport(
        run_id=rep.run_id,
        file_name=rep.file_name,
        status=rep.status,
        duration_ms=rep.duration_ms,
        rows_in=a.get("rows_in", 0),
        rows_clean=a.get("rows_clean", 0),
        rows_quarantined=a.get("rows_quarantined", 0),
        duplicates_removed=a.get("duplicate_removed", 0),
        retests_superseded=a.get("retest_superseded", 0),
        unit_fixes=sum(v for k, v in a.items() if k.startswith("unit_fixed")),
        actions=a,
        lots=[LotSummary(**r) for r in _records(rep.lots)],
        alerts=rep.alerts,
        alert_text="\n".join(rep.alerts),
        error=rep.error,
    )


@app.get(
    "/lots",
    operation_id="ListLots",
    summary="List all lots with yield, worst Cpk, drift and status",
    description="Use to answer: which lots have problems, what is the yield of lot X, which lot is worst.",
    response_model=list[LotSummary],
    dependencies=[Depends(check_key)],
)
def list_lots(
    product: str | None = Query(default=None, description="SIC-HB-1200 or IGBT-HB-1200"),
    status: Status | None = Query(default=None, description="Only lots with this status"),
    store: Store = Depends(get_store),
) -> list[LotSummary]:
    lots = store.table("lots")
    if lots.empty:
        return []
    if product:
        lots = lots[lots["product"] == product.upper()]
    if status:
        lots = lots[lots["status"] == status]
    return [LotSummary(**r) for r in _records(lots)]


@app.get(
    "/lots/{lot_id}",
    operation_id="GetLot",
    summary="Details of one lot: statistics and Cpk per parameter, failed parts",
    response_model=LotDetail,
    dependencies=[Depends(check_key)],
)
def get_lot(lot_id: str, store: Store = Depends(get_store)) -> LotDetail:
    lot_id = lot_id.strip().upper()
    lots = store.table("lots")
    row = lots[lots["lot_id"] == lot_id] if not lots.empty else lots
    if row.empty:
        raise HTTPException(404, f"lot {lot_id} not found")
    stats = store.table("lot_parameter_stats")
    stats = stats[stats["lot_id"] == lot_id]
    m = store.measurements()
    fails = m[(m["lot_id"] == lot_id) & ~m["passed"]].copy()
    fails["tested_at"] = fails["tested_at"].dt.strftime("%Y-%m-%dT%H:%M:%S")
    return LotDetail(
        **_records(row)[0],
        parameters=[ParameterStat(**r) for r in _records(stats.drop(columns=["lot_id", "product"]))],
        failed_parts=[FailedPart(**r) for r in _records(fails[["serial_no", "tested_at", "fail_reasons"]])],
    )


@app.get(
    "/drift",
    operation_id="GetDrift",
    summary="Process drift between lots, largest shift first",
    description=(
        "Use to answer: which lot drifted, has E_off / R_th / R_DS(on) shifted. "
        "shift_sd is the lot median's distance from the typical lot median in units "
        "of normal within-lot spread; drift=true when |shift_sd| >= 1."
    ),
    response_model=list[DriftItem],
    dependencies=[Depends(check_key)],
)
def get_drift(
    parameter: str | None = Query(default=None, description="e.g. e_off_mj, r_th_jc_kw"),
    product: str | None = Query(default=None),
    only_drifted: bool = Query(default=True),
    store: Store = Depends(get_store),
) -> list[DriftItem]:
    d = store.table("drift")
    if d.empty:
        return []
    d["drift"] = d["drift"].astype(bool)
    if parameter:
        d = d[d["parameter"] == parameter]
    if product:
        d = d[d["product"] == product.upper()]
    if only_drifted:
        d = d[d["drift"]]
    d = d.reindex(d["shift_sd"].abs().sort_values(ascending=False).index)
    return [DriftItem(**r) for r in _records(d)]


@app.get(
    "/quarantine",
    operation_id="ListQuarantine",
    summary="Rows rejected by data cleansing, with reason",
    response_model=list[QuarantineRow],
    dependencies=[Depends(check_key)],
)
def list_quarantine(
    lot_id: str | None = Query(default=None), store: Store = Depends(get_store)
) -> list[QuarantineRow]:
    q = store.quarantine(lot_id.upper() if lot_id else None)
    if q.empty:
        return []
    q = q.replace({"nan": None, "None": None, "": None})
    return [QuarantineRow(**r) for r in _records(q[["file_name", "serial_no", "lot_id", "reason"]])]


@app.get(
    "/runs",
    operation_id="ListRuns",
    summary="Monitoring: recent validation runs with duration and row counts",
    response_model=list[RunLog],
    dependencies=[Depends(check_key)],
)
def list_runs(limit: int = Query(default=50, le=500), store: Store = Depends(get_store)) -> list[RunLog]:
    return [RunLog(**r) for r in _records(store.runs(limit).drop(columns=["duplicates_removed", "retests_superseded"]))]


@app.get(
    "/parameters",
    operation_id="GetParameters",
    summary="Meaning, unit and spec limits of every test parameter",
    response_model=list[ParameterInfo],
)
def parameters() -> list[ParameterInfo]:
    out = []
    for param, meaning in PARAMETER_HELP.items():
        limits = {
            p: {"lsl": SPEC_LIMITS[p][param].lsl, "usl": SPEC_LIMITS[p][param].usl}
            for p in PRODUCTS
            if param in SPEC_LIMITS[p]
        }
        out.append(ParameterInfo(parameter=param, unit=UNITS[param], meaning=meaning, limits=limits))
    return out


class LotSummaryText(BaseModel):
    lot_id: str
    summary: str = Field(description="Short engineer-friendly explanation of the lot")
    source: Literal["azure-openai", "template"] = Field(
        description="azure-openai if written by the model, template if Azure OpenAI is not configured"
    )


@app.get(
    "/lots/{lot_id}/summary",
    operation_id="SummarizeLot",
    summary="Engineer-friendly summary of one lot (Azure OpenAI)",
    description=(
        "Explains a lot in plain language: status, what is abnormal with numbers, likely "
        "causes as hypotheses and a next check. Use when the user asks why a lot is flagged "
        "or what to do about it."
    ),
    response_model=LotSummaryText,
    dependencies=[Depends(check_key)],
)
def summarize_lot(lot_id: str, store: Store = Depends(get_store)) -> LotSummaryText:
    lot = get_lot(lot_id, store).model_dump()
    d = store.table("drift")
    drifted = []
    if not d.empty:
        d = d[(d["lot_id"] == lot["lot_id"]) & d["drift"].astype(bool)]
        drifted = _records(d)
    text, source = summarize(facts(lot, drifted))
    return LotSummaryText(lot_id=lot["lot_id"], summary=text, source=source)
