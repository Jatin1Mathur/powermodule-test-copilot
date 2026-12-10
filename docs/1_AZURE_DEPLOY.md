# Step 1: Deploy the API to Azure Functions

Goal: the FastAPI app runs in Azure, reachable over HTTPS, so Power Automate and
Copilot Studio can call it.

Time: about 1 hour. Cost: free tier / student credit.

## What you need

- An Azure subscription. As a student, try **Azure for Students** first (sign in
  with your university account, no credit card).
- Python 3.11 or 3.12 locally.
- [Azure Functions Core Tools v4](https://learn.microsoft.com/azure/azure-functions/functions-run-local)
  and the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli).

## 1. Run it locally first

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev,serve]"
pmtest demo                                           # generates data, runs, checks the quality gate
uvicorn pmtest.api:app --reload                       # open http://127.0.0.1:8000/docs
```

Try `GET /drift`, `GET /lots/S07` and `GET /lots/S07/summary` in the Swagger UI.

Then run it the way Azure will, through the Functions host:

```bash
cp local.settings.json.example local.settings.json
pip install -r requirements.txt
func start                                            # http://localhost:7071/health
```

## 2. Create the Function App

In the Azure portal (or with `az functionapp create`):

| Setting | Value |
|---|---|
| Hosting plan | Flex Consumption (or Consumption) |
| Runtime | Python 3.11 or 3.12 |
| OS | Linux |
| Name | e.g. `pmtest-<yourname>`: this becomes `https://pmtest-<yourname>.azurewebsites.net` |

## 3. App settings

Function App -> Settings -> Environment variables:

| Name | Value | Why |
|---|---|---|
| `PMTEST_DB` | `/tmp/pmtest.sqlite` | writable path in the Functions sandbox |
| `AZURE_OPENAI_ENDPOINT` | `https://<resource>.openai.azure.com` | optional, for `/lots/{id}/summary` |
| `AZURE_OPENAI_API_KEY` | key of the resource | optional |
| `AZURE_OPENAI_DEPLOYMENT` | name of your chat deployment, e.g. `gpt-4o-mini` | optional |

Leave `PMTEST_API_KEY` empty in Azure: the **function key** protects the API,
and the custom connector sends it as `x-functions-key`.

> `/tmp` is not permanent: when the instance restarts, the API's SQLite store is
> empty until new files arrive. That is acceptable here because the flow also
> writes every result to **Dataverse** (step 2), which is the permanent record.
> For production you would move the store to Azure SQL or Dataverse.

## 4. Deploy

```bash
az login
func azure functionapp publish pmtest-<yourname>
```

## 5. Get the function key and test

Portal -> Function App -> **App keys** -> copy the `default` host key.

```bash
curl -H "x-functions-key: <key>" https://pmtest-<yourname>.azurewebsites.net/health
# send one lot file the way the flow will (base64 JSON):
python - <<'PY'
import base64, json, pathlib
c = base64.b64encode(pathlib.Path("data/raw/EOL_S01.csv").read_bytes()).decode()
pathlib.Path("body.json").write_text(json.dumps({"file_name": "EOL_S01.csv", "content_base64": c}))
PY
curl -H "x-functions-key: <key>" -H "content-type: application/json" \
     --data @body.json https://pmtest-<yourname>.azurewebsites.net/validate
```

## 6. (Optional) Azure OpenAI

1. Create an **Azure OpenAI** resource (or a model deployment in **Azure AI Foundry**).
2. Deploy a small chat model (e.g. `gpt-4o-mini`).
3. Put endpoint, key and deployment name into the app settings above.
4. `GET /lots/S07/summary` now returns `"source": "azure-openai"`.

If your subscription cannot create Azure OpenAI, the endpoint still works with
`"source": "template"`. Be honest about which one you used.

## Checklist

- [ ] `/health` answers in Azure
- [ ] `/validate` with a lot file returns a report
- [ ] function key copied (needed for the connector in step 3)
- [ ] screenshot of the Function App overview for your README
