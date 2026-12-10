# Learning guide: Power-Module Test Data Copilot

Read this before an interview. Every section ends with what you should be able
to explain in your own words. Interview questions with model answers are at the
end.

---

## 1. Why this project exists

A team that develops **power semiconductor modules** gets thousands of test
results per week from end-of-line (EOL) test stations. The engineers want three
things:

1. **Clean data**: test files contain errors (wrong units, duplicates, tester
   error codes). Bad data must not reach statistics or AI.
2. **Early warning**: know when a lot starts to move, *before* parts fail.
3. **Easy access**: ask "which lot drifted?" in Teams instead of writing SQL.

The project does all three with Python for the data logic and the Microsoft
Power Platform (Power Automate, Copilot Studio, Dataverse, Power BI) plus Azure
for the automation and the agent.

**Explain it:** the problem, the users, and why both Python and low-code are used
(Python where control and testing matter; low-code where speed, integration with
Microsoft 365, and maintainability by non-developers matter).

---

## 2. Power modules in 10 minutes

### What a power module is

A **power module** packages several power semiconductor chips (dies) with
substrate, bond wires and a baseplate. It switches high currents in inverters for
electric vehicles, drives, solar and wind. A **half-bridge** has two switches
(high side and low side) and is the basic building block of an inverter leg.

### SiC MOSFET vs Si IGBT

| | Si IGBT | SiC MOSFET |
|---|---|---|
| Conduction | voltage drop **V_CE(sat)** (about 1.5-2 V), loss = I * V | resistor **R_DS(on)** (a few mOhm), loss = I^2 * R |
| Switching | slower, tail current at turn-off -> higher E_off | very fast, lower switching losses |
| Frequency | typically up to about 20 kHz | much higher frequencies possible |
| Temperature | Si limits | SiC tolerates higher temperature |
| Cost | lower | higher |

Rule of thumb: SiC wins where switching losses dominate (high frequency, EV
inverters); IGBT stays strong where cost matters and frequency is low.

### The parameters in this project

| Parameter | What it is | Why it matters |
|---|---|---|
| **V_th** | gate voltage where the switch starts conducting | too low -> unwanted turn-on (noise); too high -> drive problems |
| **R_DS(on) / V_CE(sat)** | on-state resistance / voltage | conduction losses, heat |
| **Leakage (I_DSS / I_CES)** | current while blocking rated voltage | high values = damaged die |
| **E_on / E_off** | energy lost in one switching event | switching losses = E * f |
| **R_th(j-c)** | thermal resistance junction -> case, K/W | junction temperature = losses * R_th; voids in solder raise it |

### The double-pulse test

The standard way to measure switching energies:

1. Pulse 1 charges an inductor up to the test current.
2. The switch turns **off** -> measure voltage and current -> integrate V * I = **E_off**.
3. Short pause, pulse 2 turns **on** at that current -> **E_on** (including the
   diode's reverse recovery).

E_off rises if the gate turns off more slowly (higher gate resistance) or if the
die has more capacitance. That is why the S07 drift hypothesis is "gate-driver
turn-off resistance or a die lot with higher output capacitance".

### Thermal resistance

Heat path: chip -> solder -> substrate -> baseplate. **Voids** (gas bubbles) in
the die-attach solder reduce contact area, so R_th(j-c) rises. A higher R_th
means a hotter chip for the same losses and a shorter life. That is the I05
story; the next check would be X-ray or scanning acoustic microscopy of the
die attach.

**Explain it:** SiC vs IGBT, what each parameter means, how E_off is measured,
why R_th drift matters for reliability.

---

## 3. Data cleansing: fix, quarantine, never lose

Order is fixed in `src/pmtest/cleaning.py`:

| Problem | Action | Why |
|---|---|---|
| product code `sic_hb_1200` | **normalise** | harmless, meaning is clear |
| R_DS(on) = 0.0042 (Ohm instead of mOhm) | **fix** x1000 | a *known* error pattern; physically 0.0042 mOhm is impossible |
| E_on = 8000 (uJ instead of mJ) | **fix** /1000 | same |
| `ERR`, `n/a` in a measurement | **quarantine** | we cannot know the value |
| missing measurement | **quarantine** | the part cannot be judged |
| test temperature 41 degC | **quarantine** | results are not comparable |
| exact duplicate | **drop** (counted) | same information twice |
| retest of a serial | **keep latest** (counted) | the latest test is the valid one |
| impossible value (R_th = 5 K/W) | **quarantine** via pandera schema | data error, not a bad part |

Key rule: **every input row is accounted for**:
`rows_in = clean + quarantined + duplicates + superseded retests`
(tested in `test_no_row_is_lost`).

Fix vs quarantine: only fix what is unambiguous. If you guess, you hide problems.

**pandera vs Pydantic:**
- **pandera** validates a whole **DataFrame** (column types, ranges, regex) and
  can report all failures at once (`lazy=True`).
- **Pydantic** validates **objects**: API requests and responses. FastAPI uses
  it to generate the OpenAPI schema the connector and agent rely on.

Physical plausibility ranges (schema) are **not** spec limits. A value outside
the spec is a bad part; a value outside physics is bad data.

---

## 4. Statistics: pass/fail vs Cpk vs drift

Three questions, three tools:

**Is this part good?** Compare with spec limits (LSL, USL) -> pass/fail.

**Is the process capable?** Cpk:

    Cpk = min(USL - mean, mean - LSL) / (3 * sd)

Worked example, lot S07, E_off: mean 5.636 mJ, sd 0.281 mJ, USL 6.8 mJ (no LSL)

    Cpk = (6.8 - 5.636) / (3 * 0.281) = 1.164 / 0.843 = 1.38

Cpk 1.33 means the nearest limit is 4 sd away (about 32 ppm out of spec for a
normal distribution). Cpk 1.0 means 3 sd (about 1,350 ppm one-sided).

**Has the process moved?** Drift: compare each lot's **median** with the typical
median of all lots, in units of the normal **within-lot spread**:

    shift_sd = (lot median - median of lot medians) / (1.4826 * pooled MAD)

- Median and MAD (median absolute deviation) are **robust**: one broken part with
  10x leakage does not move them. A mean and standard deviation would raise a
  false drift alarm (`test_drift_ignores_single_defect`).
- 1.4826 * MAD estimates the standard deviation for normal data.

**The key insight:** S07 has **100 % yield** and **Cpk 1.38** (above target),
yet E_off drifted by +2.3 sd. Pass/fail and Cpk say "fine"; drift says "something
changed". That is the early warning, before scrap.

**Log-normal leakage:** leakage is right-skewed. A normal Cpk with one defective
die gave Cpk < 1 (false alarm). Computing Cpk on log(values) against log(USL)
fixes this (`test_lognormal_cpk_is_robust_to_one_outlier`).

**Explain it:** the three questions, the Cpk formula with an example, why medians,
why drift can come before yield loss.

---

## 5. Architecture

```
Test station -> SharePoint -> Power Automate -> Azure Functions (FastAPI, Python)
                                 |                    | clean, judge, Cpk, drift
                                 v                    v
                           Dataverse <-----------  JSON report
                                 |
                  Teams alert    |    Power BI (solution + process monitoring)
                                 v
            Engineer <-> Copilot Studio agent -> custom connector -> same API
                               knowledge: test spec    -> SummarizeLot -> Azure OpenAI
```

| Part | Why this choice |
|---|---|
| **FastAPI** | typed endpoints, automatic OpenAPI, Pydantic validation, easy to test |
| **Azure Functions (ASGI)** | serverless, pay per use, the same FastAPI app runs locally and in Azure (`AsgiFunctionApp`) |
| **Function key** | simple API authentication for the connector (`x-functions-key`) |
| **Swagger 2.0 connector** | Power Platform custom connectors import OpenAPI 2.0; FastAPI makes 3.x, so the file is hand-written and checked by a test |
| **Base64 JSON body** | SharePoint "Get file content" returns base64 `$content`; easiest to forward |
| **Dataverse** | permanent, secure store inside Power Platform; Power BI and the agent can use it |
| **Power Automate** | event-driven integration without servers (SharePoint trigger, HTTP, Teams) |
| **Copilot Studio** | agent in Teams; generative orchestration chooses tools from their descriptions; knowledge for definitions |
| **Azure OpenAI** | turns facts into an explanation; numbers are passed as JSON and the prompt forbids inventing numbers; template fallback when unavailable |

**Grounding:** the agent gets numbers only from tools (API) and definitions only
from the knowledge document. The LLM writes words, not data.

---

## 6. Testing and monitoring

- **53 pytest tests**: cleansing rules, Cpk formula, drift, API endpoints,
  connector/API consistency, knowledge doc up to date, Azure OpenAI client
  mocked (prompt content, fallback on failure).
- **Benchmark against ground truth**: the generator records every injected error.
  `pmtest demo` scores the pipeline: data-error recall, defects caught, false
  failures, drift precision and recall, latency.
- **Quality gate** (`thresholds.json`) fails CI on any regression. It caught two
  real problems during development: a counting bug for product codes with only
  whitespace, and generator rows where a defect and a data error overlapped.
- **Monitoring**: every run is logged (duration, rows, status, error) -> `/runs`,
  Dataverse Test Run table, Power BI "Solution health" page.

---

## 7. Results (seed 42)

| Check | Result |
|---|---|
| Lots / rows in | 16 lots, 992 rows |
| Data errors found | 144 / 144 (10 kinds) |
| Defective modules caught | 6 / 6, 0 false failures |
| Drift | 2 / 2 found (S07 E_off +2.3 sd, I05 R_th +2.5 sd), 0 false alarms |
| Robustness | 20 random seeds: 2,880 / 2,880 errors, 40 / 40 drifts, 0 false alarms |
| Run latency | p50 about 100 ms, p95 about 160 ms per file (local) |

---

## 8. Honest limits

- Data and spec limits are **synthetic and illustrative**, not real Danfoss data.
  The benchmark proves the pipeline finds the problems it was designed for, not
  how it performs on real lines.
- Drift uses a simple robust shift per lot. Production would add control charts
  over time (EWMA/CUSUM), station effects and multivariate methods.
- The SQLite store in Azure Functions is temporary; Dataverse is the permanent record.
- Unit fixes cover two known patterns only; new patterns must be added explicitly.

Saying this in an interview is a strength: it shows you know the difference
between a demo and production.

---

## 9. Interview questions

**1. Walk me through the project.**
Test files land in SharePoint; Power Automate sends each one to a Python API on
Azure Functions that cleans it, judges parts against spec limits, computes Cpk
and drift, and returns a report. The flow stores it in Dataverse and posts a
Teams alert if a lot is not OK. Engineers ask a Copilot Studio agent, which calls
the same API through a custom connector and uses the test spec as knowledge.

**2. Why not do everything in Power Automate?**
Statistics, unit repair and validation need tested code. Flows are good for
integration but hard to unit-test. Python gives 53 tests and a quality gate;
Power Automate gives triggers, connectors and Teams in minutes.

**3. Why not do everything in Python?**
The users live in Microsoft 365. Power Platform gives Teams, SharePoint,
Dataverse security and a maintainable flow that non-developers can change.

**4. How do you know the cleansing works?**
Synthetic data with recorded ground truth: 144 of 144 injected errors found,
on 20 seeds 2,880 of 2,880, and CI fails if recall drops.

**5. Difference between Cpk and drift?**
Cpk measures capability against limits within a lot; drift measures movement
between lots. S07 had Cpk 1.38 and 100 % yield but drifted +2.3 sd.

**6. Why median and MAD?**
Robust to single defective parts. A mean-based check would flag a lot because of
one broken die.

**7. Why is leakage treated differently?**
It is log-normal (right-skewed). Cpk on log values avoids false alarms.

**8. How does the agent avoid hallucinating numbers?**
Instructions say "never guess numbers, call a tool"; numbers come only from
tools; the Azure OpenAI summary receives facts as JSON with "never invent
numbers"; template fallback; an evaluation set of test questions.

**9. How does Copilot Studio choose a tool?**
Generative orchestration reads the tool names and descriptions from the
connector's OpenAPI definition, so descriptions are written as "use this to
answer ...".

**10. Why Swagger 2.0?**
Power Platform custom connectors import OpenAPI 2.0. FastAPI generates 3.x. A
test checks the two stay in sync.

**11. How do you monitor the solution?**
Every run is logged with duration, row counts, status and error; the flow has a
failure branch; Power BI shows success rate, latency, quarantine rate; Copilot
Studio analytics shows agent usage.

**12. What does E_off depend on? What would you check for S07?**
Gate resistance and driver, die capacitance, temperature, current and voltage.
Check gate-driver settings and die lot records for that day, then re-measure a
sample on the double-pulse tester.

**13. What would you change for production?**
Permanent store (Azure SQL or Dataverse), control charts over time, per-station
analysis, managed identity and Key Vault instead of keys, ALM with solutions
across dev/test/prod, real spec limits and review by domain experts.

**14. Something that went wrong?**
The quality gate failed at 93.75 % recall. Two causes: product codes with only
spaces were fixed but not counted, and the generator sometimes put a data error
on a defective part. Fixed both and added tests.

**15. What did you learn about power modules?**
Answer from section 2: SiC vs IGBT, losses, double-pulse test, thermal resistance.

---

## 10. Build checklist

| Step | Guide | Done |
|---|---|---|
| Python pipeline, API, tests, CI | this repo | yes |
| Deploy API to Azure Functions | `docs/1_AZURE_DEPLOY.md` | |
| Power Automate flow + Dataverse + Teams | `docs/2_POWER_AUTOMATE_FLOW.md` | |
| Copilot Studio agent + connector + knowledge | `docs/3_COPILOT_STUDIO_AGENT.md` | |
| Power BI report | `docs/4_POWER_BI_MONITORING.md` | |
| Screenshots + exported solution in repo | `docs/screenshots/`, `powerplatform/` | |

Only describe a step on your CV once it is done.
