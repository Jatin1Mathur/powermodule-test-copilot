# Step 4: Power BI monitoring report

Goal: one report that shows whether the **solution** works (flow success, latency,
quarantine rate) and whether the **process** works (yield, Cpk, drift).

Time: 1-2 hours. Power BI Desktop is free (Windows).

## Data sources

Pick one:

- **Dataverse** (after step 2): Get data -> Dataverse -> tables *Test Run* and
  *Lot Result*. This is the live version.
- **CSV** (works without the cloud): run `pmtest demo`, then load from
  `reports/`: `runs.csv`, `lots.csv`, `drift.csv`, `lot_parameter_stats.csv`,
  `quarantine.csv`.

## Measures

The DAX is in `powerbi/measures.dax`. They are written for the CSV table names;
rename columns if you use Dataverse.

## Pages

**1. Solution health**
- Cards: *Run Success Rate*, *Median Run Duration (ms)*, *Quarantine Rate*, *Files Processed*
- Column chart: runs per day by status
- Table: last failed runs with error

**2. Lot quality**
- Table: lot, product, yield %, worst Cpk, drifted parameters, status
  (conditional formatting: red ALERT, amber WARNING)
- Bar chart: worst Cpk per lot with a constant line at 1.33
- Slicer: product

**3. Drift**
- Line or column chart: `shift_sd` per lot for a selected parameter, constant
  lines at +1 and -1
- Filter: drift = true -> the two flagged lots

**4. Data quality**
- Bar chart: quarantine reasons (count)
- Table: file, serial, reason

## Export

Save as `powerbi/PowerModuleTestCopilot.pbix` and export a screenshot of each
page to `docs/screenshots/`.
