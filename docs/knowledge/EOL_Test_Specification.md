# End-of-Line Test Specification: 1200 V Half-Bridge Power Modules

Knowledge source for the Copilot Studio agent. Generated from `src/pmtest/specs.py` by `scripts/make_knowledge.py`; do not edit by hand.

> Illustrative values in the range of public 1200 V / 300 A module datasheets. Not the specification of any real product.

## Products

| Code | Technology | Conduction parameter |
|---|---|---|
| SIC-HB-1200 | SiC MOSFET half-bridge, 1200 V | R_DS(on) in mOhm |
| IGBT-HB-1200 | Si IGBT half-bridge with diode, 1200 V | V_CE(sat) in V |

## Test conditions

- Case temperature during test: 20 to 30 degC. Results outside this window are quarantined, not judged.
- Switching energies E_on and E_off come from a double-pulse test at half the rated voltage and nominal current.

## Parameters and spec limits

### SIC-HB-1200

| Parameter | Meaning | Unit | LSL | USL |
|---|---|---|---|---|
| v_th_v | Gate threshold voltage V_GS(th) (SiC) or V_GE(th) (IGBT): gate voltage at which the switch starts to conduct. | V | 1.8 | 3.6 |
| r_ds_on_mohm | SiC on-state resistance R_DS(on): sets conduction losses (P = I^2 * R). | mOhm |  | 5.2 |
| leakage_ua | Blocking leakage current at rated voltage (I_DSS / I_CES): high values indicate a damaged die. | uA |  | 100.0 |
| e_on_mj | Turn-on switching energy from the double-pulse test: sets switching losses with frequency. | mJ |  | 10.5 |
| e_off_mj | Turn-off switching energy from the double-pulse test: sets switching losses with frequency. | mJ |  | 6.8 |
| r_th_jc_kw | Thermal resistance junction-to-case R_th(j-c): how well heat leaves the chip; rises with solder voids. | K/W |  | 0.125 |

### IGBT-HB-1200

| Parameter | Meaning | Unit | LSL | USL |
|---|---|---|---|---|
| v_th_v | Gate threshold voltage V_GS(th) (SiC) or V_GE(th) (IGBT): gate voltage at which the switch starts to conduct. | V | 5.0 | 6.6 |
| v_ce_sat_v | IGBT collector-emitter saturation voltage V_CE(sat): sets conduction losses (P = I * V). | V |  | 2.05 |
| leakage_ua | Blocking leakage current at rated voltage (I_DSS / I_CES): high values indicate a damaged die. | uA |  | 1000.0 |
| e_on_mj | Turn-on switching energy from the double-pulse test: sets switching losses with frequency. | mJ |  | 31.0 |
| e_off_mj | Turn-off switching energy from the double-pulse test: sets switching losses with frequency. | mJ |  | 37.0 |
| r_th_jc_kw | Thermal resistance junction-to-case R_th(j-c): how well heat leaves the chip; rises with solder voids. | K/W |  | 0.11 |

## How lots are rated

- **Part pass/fail:** a module fails if any parameter is outside its spec limits.
- **Cpk** (process capability) = min(USL - mean, mean - LSL) / (3 x standard deviation). Target >= 1.33. Leakage current is log-normal, so its Cpk is computed on log values.
- **Drift:** a lot's median compared with the typical median of all lots of the product, in units of normal within-lot spread (shift_sd). Drift when |shift_sd| >= 1.0. Drift can appear while all parts still pass: it is an early warning.
- **Status:** ALERT if yield < 95.0 %, any Cpk < 1.0, or any drift. WARNING if any Cpk < 1.33 or any failed module. Otherwise OK.

## Typical causes (hypotheses to check, not conclusions)

| Abnormal parameter | Typical causes |
|---|---|
| E_off up | higher gate turn-off resistance, die lot with higher output capacitance, slower gate driver |
| E_on up | higher gate turn-on resistance, diode reverse-recovery change |
| R_th(j-c) up | voids in die-attach solder, poor thermal interface, substrate warpage |
| R_DS(on) / V_CE(sat) up | die lot variation, bond-wire or contact resistance |
| V_th shifted | gate-oxide or threshold-implant variation |
| Leakage high | damaged or contaminated die, edge-termination defect |
