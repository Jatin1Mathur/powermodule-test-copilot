# Step 2: Power Automate flow (file arrives -> validate -> Dataverse -> Teams)

Goal: when a test station drops a CSV into SharePoint, the flow validates it,
stores the result in Dataverse and alerts the engineers in Teams if a lot is not OK.

Time: 2-3 hours the first time. Microsoft renames buttons often: if a name below
differs, search for the action by the bold keyword.

## Accounts and licences

- Power Automate, Dataverse and Copilot Studio need a **work or school account**
  (Microsoft Entra ID). Try your **university account** first. A personal
  outlook.com account does not work.
- The **HTTP** action and **Dataverse** are premium. Use the free **Power Automate
  trial** (90 days) or a **developer environment**.
- Microsoft is changing developer environments (unmanaged ones are scheduled for
  suspension from mid-December 2026). Check the current state on
  learn.microsoft.com before you start, and export your solution regularly.

## 1. Create a solution

make.powerapps.com -> **Solutions** -> New solution `PowerModuleTestCopilot`.
Create everything below *inside* the solution, so you can export it to GitHub
(`powerplatform/` folder) as proof of your work.

## 2. Dataverse tables

**Test Run** (one row per file):

| Column | Type |
|---|---|
| Run ID | Text (primary name) |
| File Name | Text |
| Status | Choice: OK, WARNING, ALERT, FAILED |
| Rows In / Rows Clean / Rows Quarantined / Unit Fixes | Whole number |
| Duration ms | Decimal |
| Alert Text | Multiline text |
| Error | Text |

**Lot Result** (one row per lot per run):

| Column | Type |
|---|---|
| Lot ID | Text (primary name) |
| Product | Text |
| Yield % / Worst Cpk | Decimal |
| Worst Parameter / Drifted Parameters | Text |
| Status | Choice: OK, WARNING, ALERT |
| Test Run | Lookup -> Test Run |

## 3. SharePoint folder

Create a document library or folder, e.g. `EOL Test Files`. This is where the
test station "drops" files. You will upload files from `data/raw/` by hand.

## 4. The flow

Automated cloud flow, inside the solution:

1. **Trigger: SharePoint - When a file is created in a folder**
   Site: your site. Folder: `/EOL Test Files`.

2. **SharePoint - Get file content**
   File identifier: `x-ms-file-id` from the trigger.

3. **HTTP** (premium)
   - Method: `POST`
   - URI: `https://pmtest-<yourname>.azurewebsites.net/validate`
   - Headers: `x-functions-key` = your function key, `Content-Type` = `application/json`
   - Body:
     ```json
     {
       "file_name": "@{triggerOutputs()?['headers']?['x-ms-file-name']}",
       "content_base64": "@{body('Get_file_content')?['$content']}"
     }
     ```
   SharePoint returns file content as `{ "$content-type": ..., "$content": <base64> }`.
   That is why the API accepts base64 JSON.
   Better: store the key in an **environment variable** of the solution instead of
   typing it into the action.

4. **Parse JSON**
   Content: `body('HTTP')`. Schema: click *Use sample payload* and paste a
   response from `/validate` (run one in the Swagger UI and copy it).

5. **Dataverse - Add a new row** -> table **Test Run**, map the fields from Parse JSON.

6. **Apply to each** `lots` -> **Dataverse - Add a new row** -> table **Lot Result**,
   with *Test Run* lookup = `/testruns(<id of the row from step 5>)`.

7. **Condition**: `status` is not equal to `OK`
   - **Yes:** **Microsoft Teams - Post card in a chat or channel**
     (adaptive card below), poster: *Flow bot*.
   - **No:** nothing.

8. **Error handling:** add a parallel branch after the HTTP action with
   *Configure run after -> has failed / has timed out*. It writes a Test Run row with
   Status = FAILED and posts a short Teams message. A monitored solution also
   reports its own failures.

### Adaptive card

```json
{
  "type": "AdaptiveCard",
  "version": "1.4",
  "body": [
    { "type": "TextBlock", "size": "Medium", "weight": "Bolder",
      "text": "EOL test: @{body('Parse_JSON')?['status']} in @{body('Parse_JSON')?['file_name']}" },
    { "type": "FactSet", "facts": [
      { "title": "Rows in", "value": "@{body('Parse_JSON')?['rows_in']}" },
      { "title": "Quarantined", "value": "@{body('Parse_JSON')?['rows_quarantined']}" },
      { "title": "Unit fixes", "value": "@{body('Parse_JSON')?['unit_fixes']}" }
    ]},
    { "type": "TextBlock", "wrap": true, "text": "@{body('Parse_JSON')?['alert_text']}" }
  ]
}
```

## 5. Test it

Upload in this order: `EOL_S01.csv` ... `EOL_S08.csv`. Drift needs at least three
lots of a product as reference, so the alert appears for `EOL_S07.csv`:

> Lot S07 (SIC-HB-1200): ALERT | ... | e_off_mj drifted +2.4 sd (median 5.65 vs 5.00 mJ)

Then upload a broken file (delete a column) and check that the FAILED branch runs.

## 6. Export as proof

Solutions -> `PowerModuleTestCopilot` -> **Export** (unmanaged) -> put the zip in
`powerplatform/` in the repo. Add screenshots of the flow run history and the
Teams card to `docs/screenshots/`.

## Checklist

- [ ] flow runs on file upload
- [ ] Test Run and Lot Result rows appear in Dataverse
- [ ] Teams card for S07 and I05
- [ ] FAILED branch tested with a broken file
- [ ] solution exported, screenshots saved
