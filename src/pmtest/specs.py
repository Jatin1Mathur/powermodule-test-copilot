"""Products, test parameters and spec limits.

The two products are 1200 V half-bridge power modules, one with SiC MOSFETs
and one with IGBTs. All numbers are illustrative values in the range of public
1200 V / 300 A module datasheets. They are NOT taken from any Danfoss product.

Every parameter is measured at the end-of-line (EOL) test station:

* ``v_th_v``        gate threshold voltage (SiC: V_GS(th), IGBT: V_GE(th)), V
* ``r_ds_on_mohm``  SiC on-state resistance R_DS(on) at 25 degC, mOhm
* ``v_ce_sat_v``    IGBT collector-emitter saturation voltage V_CE(sat), V
* ``leakage_ua``    blocking leakage at rated voltage (I_DSS / I_CES), uA
* ``e_on_mj``       turn-on switching energy from the double-pulse test, mJ
* ``e_off_mj``      turn-off switching energy from the double-pulse test, mJ
* ``r_th_jc_kw``    thermal resistance junction-to-case R_th(j-c), K/W
"""

from __future__ import annotations

from dataclasses import dataclass

SIC = "SIC-HB-1200"
IGBT = "IGBT-HB-1200"
PRODUCTS = (SIC, IGBT)

# Accepted spellings found in real test files -> canonical product code.
PRODUCT_ALIASES = {
    "SIC-HB-1200": SIC,
    "SIC_HB_1200": SIC,
    "SICHB1200": SIC,
    "SIC-HB1200": SIC,
    "IGBT-HB-1200": IGBT,
    "IGBT_HB_1200": IGBT,
    "IGBTHB1200": IGBT,
    "IGBT-HB1200": IGBT,
}

PARAMETERS = (
    "v_th_v",
    "r_ds_on_mohm",
    "v_ce_sat_v",
    "leakage_ua",
    "e_on_mj",
    "e_off_mj",
    "r_th_jc_kw",
)

UNITS = {
    "v_th_v": "V",
    "r_ds_on_mohm": "mOhm",
    "v_ce_sat_v": "V",
    "leakage_ua": "uA",
    "e_on_mj": "mJ",
    "e_off_mj": "mJ",
    "r_th_jc_kw": "K/W",
}

# Ambient window of the EOL station. Results outside it are not comparable.
CASE_TEMP_RANGE_C = (20.0, 30.0)


@dataclass(frozen=True)
class Limit:
    """Spec limit for one parameter. ``lsl``/``usl`` may be None (one-sided)."""

    nominal: float  # typical value the process is centred on
    sd: float  # process standard deviation used by the generator
    lsl: float | None
    usl: float | None
    # "lognormal" for right-skewed parameters (leakage): Cpk is computed on
    # log(values) against log(limits), the usual fix for non-normal data.
    distribution: str = "normal"


# Limits are set so a healthy process has Cpk around 1.6-2.0.
SPEC_LIMITS: dict[str, dict[str, Limit]] = {
    SIC: {
        "v_th_v": Limit(nominal=2.70, sd=0.12, lsl=1.80, usl=3.60),
        "r_ds_on_mohm": Limit(nominal=4.20, sd=0.15, lsl=None, usl=5.20),
        "leakage_ua": Limit(nominal=8.0, sd=4.0, lsl=None, usl=100.0, distribution="lognormal"),
        "e_on_mj": Limit(nominal=8.0, sd=0.40, lsl=None, usl=10.5),
        "e_off_mj": Limit(nominal=5.0, sd=0.30, lsl=None, usl=6.8),
        "r_th_jc_kw": Limit(nominal=0.100, sd=0.004, lsl=None, usl=0.125),
    },
    IGBT: {
        "v_th_v": Limit(nominal=5.80, sd=0.15, lsl=5.00, usl=6.60),
        "v_ce_sat_v": Limit(nominal=1.75, sd=0.05, lsl=None, usl=2.05),
        "leakage_ua": Limit(nominal=40.0, sd=15.0, lsl=None, usl=1000.0, distribution="lognormal"),
        "e_on_mj": Limit(nominal=25.0, sd=1.0, lsl=None, usl=31.0),
        "e_off_mj": Limit(nominal=30.0, sd=1.2, lsl=None, usl=37.0),
        "r_th_jc_kw": Limit(nominal=0.090, sd=0.003, lsl=None, usl=0.110),
    },
}


def parameters_for(product: str) -> list[str]:
    """Parameters that apply to a product (SiC has R_DS(on), IGBT has V_CE(sat))."""
    return list(SPEC_LIMITS[product])
