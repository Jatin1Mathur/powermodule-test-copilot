"""Azure Functions entry point (Python v2 programming model).

The whole FastAPI app runs inside one HTTP-triggered function via the ASGI
adapter, so the same code runs locally (uvicorn) and in Azure.
Auth: function key (?code=... or x-functions-key header) plus the optional
x-api-key checked by the app itself.
"""

import sys
from pathlib import Path

import azure.functions as func

sys.path.insert(0, str(Path(__file__).parent / "src"))  # package lives in src/

from pmtest.api import app as fastapi_app  # noqa: E402

app = func.AsgiFunctionApp(app=fastapi_app, http_auth_level=func.AuthLevel.FUNCTION)
