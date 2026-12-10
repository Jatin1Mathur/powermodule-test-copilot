"""Engineer-friendly lot summary written by Azure OpenAI.

The numbers always come from the pipeline; the LLM only turns them into a short
explanation with likely causes and next checks. The prompt forbids inventing
numbers, and the facts are passed as JSON.

Without Azure OpenAI configured, a deterministic template is used, so the API
and the tests work offline. Configure with environment variables:

    AZURE_OPENAI_ENDPOINT     https://<resource>.openai.azure.com
    AZURE_OPENAI_API_KEY      key of the resource
    AZURE_OPENAI_DEPLOYMENT   name of your chat model deployment
    AZURE_OPENAI_API_VERSION  optional, default below
"""

from __future__ import annotations

import json
import os

DEFAULT_API_VERSION = "2024-10-21"

SYSTEM_PROMPT = """You are a test engineer for SiC MOSFET and IGBT power modules.
You get the facts of one production lot as JSON. Write at most 120 words for
other engineers:
1. one sentence on the lot status,
2. what is abnormal (use only numbers from the JSON, with units),
3. one or two physically plausible causes, marked as hypotheses,
4. one concrete next check.
Never invent numbers. If nothing is abnormal, say so in one sentence."""

LIKELY_CAUSES = {
    "e_off_mj": "gate-driver turn-off resistance or a die lot with higher output capacitance",
    "e_on_mj": "gate-driver turn-on resistance or diode reverse-recovery changes",
    "r_th_jc_kw": "voids in the die-attach solder or thermal interface",
    "r_ds_on_mohm": "die lot variation or bond-wire / contact resistance",
    "v_ce_sat_v": "die lot variation or bond-wire / contact resistance",
    "v_th_v": "gate-oxide or threshold-implant variation in the die lot",
    "leakage_ua": "damaged or contaminated dies (check edge termination)",
}


def facts(lot: dict, drift: list[dict]) -> dict:
    """The only information the model is allowed to use."""
    params = {
        p["parameter"]: {k: p[k] for k in ("unit", "median", "usl", "lsl", "cpk", "out_of_spec")}
        for p in lot.get("parameters", [])
    }
    return {
        "lot_id": lot["lot_id"],
        "product": lot["product"],
        "status": lot["status"],
        "modules": lot["n"],
        "yield_pct": lot["yield_pct"],
        "worst_cpk": lot["worst_cpk"],
        "worst_parameter": lot["worst_parameter"],
        "drift": [
            {k: d[k] for k in ("parameter", "unit", "lot_median", "typical_median", "shift_sd")}
            for d in drift
        ],
        "failed_parts": [f"{f['serial_no']}: {f['fail_reasons']}" for f in lot.get("failed_parts", [])],
        "parameters": params,
    }


def template_summary(f: dict) -> str:
    """Deterministic fallback with the same structure as the LLM answer."""
    lines = [f"Lot {f['lot_id']} ({f['product']}) is {f['status']}: yield {f['yield_pct']} % "
             f"over {f['modules']} modules, worst Cpk {f['worst_cpk']} ({f['worst_parameter']})."]
    for d in f["drift"]:
        lines.append(
            f"{d['parameter']} drifted {d['shift_sd']:+.1f} sd: median {d['lot_median']} "
            f"vs typical {d['typical_median']} {d['unit']}. Hypothesis: "
            f"{LIKELY_CAUSES.get(d['parameter'], 'process change')}."
        )
    if f["failed_parts"]:
        lines.append("Failed modules: " + "; ".join(f["failed_parts"]) + ".")
    if f["drift"]:
        lines.append(f"Next check: compare {f['drift'][0]['parameter']} of this lot with the "
                     "process records (material lot, equipment, recipe) of the same day.")
    elif f["status"] == "OK":
        lines.append("Nothing abnormal.")
    return " ".join(lines)


def configured() -> bool:
    return all(os.environ.get(k) for k in
               ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT"))


def summarize(f: dict, client=None) -> tuple[str, str]:
    """Return (summary, source) where source is 'azure-openai' or 'template'."""
    if client is None and not configured():
        return template_summary(f), "template"
    if client is None:
        from openai import AzureOpenAI  # optional dependency

        client = AzureOpenAI(
            azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
            api_key=os.environ["AZURE_OPENAI_API_KEY"],
            api_version=os.environ.get("AZURE_OPENAI_API_VERSION", DEFAULT_API_VERSION),
        )
    try:
        resp = client.chat.completions.create(
            model=os.environ.get("AZURE_OPENAI_DEPLOYMENT", "gpt-4o-mini"),
            temperature=0.1,
            max_tokens=300,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(f)},
            ],
        )
        text = (resp.choices[0].message.content or "").strip()
        if text:
            return text, "azure-openai"
    except Exception:  # noqa: BLE001 - any API failure falls back to the template
        pass
    return template_summary(f), "template"
