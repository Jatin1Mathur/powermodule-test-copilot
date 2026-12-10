# Step 3: Copilot Studio agent ("Test Data Copilot")

Goal: engineers ask in plain language, for example *"Which lot drifted in E_off?"*
or *"Why is I05 flagged?"*, and the agent answers with live numbers from the API
plus explanations from the test specification.

Time: 2-3 hours. Copilot Studio offers a free trial (work or school account).
Menu names change often: look for the bold keywords.

## 1. Custom connector (the agent's tools)

make.powerautomate.com (same environment and solution as step 2) ->
**Custom connectors** -> New -> **Import an OpenAPI file**:

1. File: `connector/apiDefinition.swagger.yaml`.
   Before importing, replace `YOUR-FUNCTION-APP` with your Function App name.
2. Security: *API Key*, parameter `x-functions-key`, location *Header*
   (already in the file).
3. **Create connector**, then **Test**: create a connection with your function
   key and run `GetDrift`.

Why a hand-written Swagger 2.0 file? Custom connectors import OpenAPI 2.0, while
FastAPI generates 3.x. `tests/test_connector.py` fails if the file and the API
drift apart.

## 2. Create the agent

copilotstudio.microsoft.com -> **Create** -> new agent (skip the chat wizard and
configure it directly):

- Name: `Test Data Copilot`
- Description: *Answers questions about end-of-line test results of SiC and IGBT
  power modules: lot status, yield, Cpk, drift and quarantined data.*
- **Instructions** (paste):

```text
You help test and quality engineers with end-of-line test data of SiC MOSFET
and IGBT power modules.
- For any question about lots, yield, Cpk, drift, failed modules or quarantined
  rows, call a tool. Never guess numbers.
- Always give the lot ID, the parameter with its unit, and the numbers.
- "Drift" means the lot median moved by at least 1 within-lot standard deviation
  (shift_sd). Drift can appear while all modules still pass: call it an early
  warning.
- To explain why a lot is flagged, use SummarizeLot.
- Causes are hypotheses. Say so, and suggest a next check.
- For definitions and limits, use the knowledge document.
- If a tool returns nothing, say that no data is available. Do not invent lots.
```

- **Generative orchestration**: on (the agent picks tools by their descriptions).

## 3. Add knowledge

**Knowledge** -> add file -> `docs/knowledge/EOL_Test_Specification.md`
(export it to PDF first if Markdown upload is not offered). This answers
questions like *"What is the USL of R_th(j-c) for the IGBT?"* or *"What is Cpk?"*.

## 4. Add tools

**Tools** -> Add a tool -> **Custom connector** -> your connector. Add:

| Operation | Typical questions |
|---|---|
| `ListLots` | Which lots have an alert? What is the yield of S05? |
| `GetLot` | Show details of lot I05. Which modules failed in S03? |
| `GetDrift` | Which lot drifted in E_off? Has R_th shifted? |
| `SummarizeLot` | Why is S07 flagged? What should I check? |
| `ListQuarantine` | Which rows of S01 were rejected and why? |
| `ListRuns` | Did all files process today? How long did they take? |

The descriptions in the Swagger file are what the orchestrator reads to choose
a tool, so they are written as "use this to answer ...".

## 5. Test conversations

Use the **Test** pane. Each answer should use real tool output:

| Question | Expected |
|---|---|
| Which lot drifted in E_off? | S07, about +2.3 sd, median 5.65 vs 5.00 mJ |
| Is anything wrong with the IGBT lots? | I05 ALERT (R_th(j-c) drift), WARNINGs for single failed modules |
| Why is I05 flagged, and what should I check? | R_th up -> solder voids hypothesis, check die-attach / X-ray |
| What is the USL of E_off for the SiC module? | 6.8 mJ (from knowledge) |
| Why were rows of S01 quarantined? | non_numeric:e_off_mj, temp_out_of_range, missing_serial, missing value |
| What is the yield of lot S99? | no data, no invented numbers |

Save these as your **evaluation set**: rerun them after every change to
instructions or tools and note pass/fail in `docs/agent_eval.md`.

## 6. Publish to Teams

**Channels** -> **Microsoft Teams** -> turn on -> open the agent in Teams.
Take a screenshot of a real conversation for the README.

## 7. Monitor

- **Analytics** in Copilot Studio: sessions, resolution and escalation rates,
  tool usage.
- API side: `ListRuns` and the Dataverse Test Run table (step 4: Power BI).

## Checklist

- [ ] connector imported and tested
- [ ] agent answers the six test questions correctly
- [ ] knowledge answers definition and limit questions
- [ ] published to Teams, screenshot saved
- [ ] `docs/agent_eval.md` with question -> expected -> result
