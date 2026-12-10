"""The hand-written Swagger 2.0 connector must stay in sync with the FastAPI app."""

from pathlib import Path

import yaml

from pmtest.api import app

SWAGGER = yaml.safe_load(Path("connector/apiDefinition.swagger.yaml").read_text())


def _swagger_ops():
    return {(path, method): op["operationId"]
            for path, methods in SWAGGER["paths"].items() for method, op in methods.items()}


def _fastapi_ops():
    spec = app.openapi()
    return {(path, method): op["operationId"]
            for path, methods in spec["paths"].items() for method, op in methods.items()}


def test_is_swagger_2_for_power_platform():
    assert SWAGGER["swagger"] == "2.0"
    assert SWAGGER["securityDefinitions"]["function_key"]["name"] == "x-functions-key"


def test_every_connector_operation_exists_in_api():
    api = _fastapi_ops()
    for key, op_id in _swagger_ops().items():
        assert api.get(key) == op_id, f"{key} {op_id} missing or renamed in FastAPI"


def test_every_operation_has_description_for_the_agent():
    for methods in SWAGGER["paths"].values():
        for op in methods.values():
            assert op.get("description") or op.get("summary")


def test_azure_function_app_wraps_fastapi():
    import function_app

    assert function_app.app is not None


def test_knowledge_document_is_up_to_date():
    import importlib.util

    spec = importlib.util.spec_from_file_location("mk", "scripts/make_knowledge.py")
    mk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mk)
    assert Path("docs/knowledge/EOL_Test_Specification.md").read_text() == mk.build(), \
        "run: python scripts/make_knowledge.py"
