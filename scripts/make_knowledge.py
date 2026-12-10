"""Regenerate docs/knowledge/EOL_Test_Specification.md from the code.

Run after changing spec limits, so the agent's knowledge and the API agree:
    python scripts/make_knowledge.py
"""
from pathlib import Path

from pmtest.api import PARAMETER_HELP
from pmtest.evaluation import CPK_ALERT, CPK_TARGET, DRIFT_THRESHOLD_SD, YIELD_ALERT_PCT
from pmtest.specs import CASE_TEMP_RANGE_C, PRODUCTS, SPEC_LIMITS, UNITS

OUT = Path("docs/knowledge/EOL_Test_Specification.md")


def build() -> str:
    lines = [
        "# End-of-Line Test Specification: 1200 V Half-Bridge Power Modules", "",
        "Knowledge source for the Copilot Studio agent. Generated from `src/pmtest/specs.py` "
        "by `scripts/make_knowledge.py`; do not edit by hand.", "",
        "> Illustrative values in the range of public 1200 V / 300 A module datasheets. "
        "Not the specification of any real product.", "",
        "## Products", "",
        "| Code | Technology | Conduction parameter |", "|---|---|---|",
        "| SIC-HB-1200 | SiC MOSFET half-bridge, 1200 V | R_DS(on) in mOhm |",
        "| IGBT-HB-1200 | Si IGBT half-bridge with diode, 1200 V | V_CE(sat) in V |", "",
        "## Test conditions", "",
        f"- Case temperature during test: {CASE_TEMP_RANGE_C[0]:.0f} to {CASE_TEMP_RANGE_C[1]:.0f} degC. "
        "Results outside this window are quarantined, not judged.",
        "- Switching energies E_on and E_off come from a double-pulse test at half the rated "
        "voltage and nominal current.", "",
        "## Parameters and spec limits", "",
    ]
    for prod in PRODUCTS:
        lines += [f"### {prod}", "", "| Parameter | Meaning | Unit | LSL | USL |", "|---|---|---|---|---|"]
        for p, lim in SPEC_LIMITS[prod].items():
            lsl = "" if lim.lsl is None else lim.lsl
            usl = "" if lim.usl is None else lim.usl
            lines.append(f"| {p} | {PARAMETER_HELP[p]} | {UNITS[p]} | {lsl} | {usl} |")
        lines.append("")
    lines += [
        "## How lots are rated", "",
        "- **Part pass/fail:** a module fails if any parameter is outside its spec limits.",
        f"- **Cpk** (process capability) = min(USL - mean, mean - LSL) / (3 x standard deviation). "
        f"Target >= {CPK_TARGET}. Leakage current is log-normal, so its Cpk is computed on log values.",
        "- **Drift:** a lot's median compared with the typical median of all lots of the product, in "
        f"units of normal within-lot spread (shift_sd). Drift when |shift_sd| >= {DRIFT_THRESHOLD_SD}. "
        "Drift can appear while all parts still pass: it is an early warning.",
        f"- **Status:** ALERT if yield < {YIELD_ALERT_PCT} %, any Cpk < {CPK_ALERT}, or any drift. "
        f"WARNING if any Cpk < {CPK_TARGET} or any failed module. Otherwise OK.", "",
        "## Typical causes (hypotheses to check, not conclusions)", "",
        "| Abnormal parameter | Typical causes |", "|---|---|",
        "| E_off up | higher gate turn-off resistance, die lot with higher output capacitance, slower gate driver |",
        "| E_on up | higher gate turn-on resistance, diode reverse-recovery change |",
        "| R_th(j-c) up | voids in die-attach solder, poor thermal interface, substrate warpage |",
        "| R_DS(on) / V_CE(sat) up | die lot variation, bond-wire or contact resistance |",
        "| V_th shifted | gate-oxide or threshold-implant variation |",
        "| Leakage high | damaged or contaminated die, edge-termination defect |", "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    OUT.write_text(build())
    print(f"wrote {OUT}")
