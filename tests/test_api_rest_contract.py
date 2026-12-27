"""Public REST behavior captured on the original FastAPI/Starlette lock."""

import asyncio
import base64
import json
import runpy
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette import datastructures

from api import server
from chunker import __version__


def test_openapi_operations_and_security():
    document = server.app.openapi()
    assert document["openapi"].startswith("3.1")
    assert document["components"]["securitySchemes"] == {
        "HTTPBearer": {"type": "http", "scheme": "bearer"}
    }
    operations = {
        f"{method.upper()} {path}": (
            sorted(operation["responses"]),
            bool(operation.get("security")),
        )
        for path, methods in document["paths"].items()
        for method, operation in methods.items()
    }
    assert operations == {
        "GET /": (["200"], False),
        "GET /health": (["200"], False),
        "GET /languages": (["200"], False),
        "POST /chunk/text": (["200", "422"], False),
        "POST /graph/cut": (["200", "422"], False),
        "POST /chunk/file": (["200", "422"], True),
        "POST /export/postgres": (["200", "422"], True),
        "POST /graph/xref": (["200", "422"], True),
        "POST /nearest-tests": (["200", "422"], True),
    }


def test_openapi_app_model_fields():
    schemas = server.app.openapi()["components"]["schemas"]
    fields = {
        name: (sorted(schema["properties"]), sorted(schema.get("required", [])))
        for name, schema in schemas.items()
        if name not in {"HTTPValidationError", "ValidationError"}
    }
    assert fields == {
        "ChunkFileRequest": (
            [
                "chunk_types",
                "file_path",
                "language",
                "max_chunk_size",
                "min_chunk_size",
            ],
            ["file_path"],
        ),
        "ChunkRequest": (
            ["chunk_types", "content", "language", "max_chunk_size", "min_chunk_size"],
            ["content", "language"],
        ),
        "ChunkResponse": (
            [
                "content",
                "end_line",
                "node_type",
                "parent_context",
                "size",
                "start_line",
            ],
            ["content", "end_line", "node_type", "size", "start_line"],
        ),
        "ChunkResult": (
            ["chunks", "language", "total_chunks"],
            ["chunks", "language", "total_chunks"],
        ),
        "ExportPostgresRequest": (["config", "repo_root"], ["repo_root"]),
        "ExportPostgresResponse": (["rows_written"], ["rows_written"]),
        "GraphCutParams": (["budget", "radius", "weights"], []),
        "GraphCutRequest": (
            ["edges", "nodes", "params", "seeds"],
            ["edges", "nodes", "seeds"],
        ),
        "GraphCutResponse": (["edges", "nodes"], ["edges", "nodes"]),
        "GraphResponse": (["edges", "nodes"], ["edges", "nodes"]),
        "GraphXrefRequest": (["paths"], ["paths"]),
        "NearestTestsRequest": (["symbols"], ["symbols"]),
        "NearestTestsResponse": (["tests"], ["tests"]),
    }
    assert {"loc", "msg", "type"} <= schemas["ValidationError"]["properties"].keys()


_SOURCE = "def f():\n    return 1\n"
_TEXT = {"content": _SOURCE, "language": "python"}
_FILE = {"file_path": "ok.py"}
_CHUNKS = {
    "chunks": [
        {
            "node_type": "function_definition",
            "start_line": 1,
            "end_line": 2,
            "content": "def f():\n    return 1",
            "parent_context": "",
            "size": 2,
        }
    ],
    "total_chunks": 1,
    "language": "python",
}
_ROOT = {
    "name": "Tree-sitter Chunker API",
    "version": __version__,
    "docs": "/docs",
    "endpoints": {
        "chunk_text": "/chunk/text",
        "chunk_file": "/chunk/file",
        "languages": "/languages",
        "health": "/health",
        "export_postgres": "/export/postgres",
        "graph_xref": "/graph/xref",
        "graph_cut": "/graph/cut",
        "nearest_tests": "/nearest-tests",
    },
}
_HEALTH = {"status": "healthy", "version": __version__}
_TOKEN = {"Authorization": "Bearer contract-token"}
_AUTH_ERROR = {"detail": "Authentication required"}
_CHALLENGE = {"www-authenticate": "Bearer"}
_TOO_LARGE = {"detail": "Request body exceeds the configured limit"}
_ORIGIN = {"Origin": "https://untrusted.example"}
_NO_CORS = {"access-control-allow-origin": None}


@dataclass
class Case:
    method: str
    path: str
    status: int
    expected: dict | list | str | None = None
    json: dict | None = None
    headers: dict = field(default_factory=dict)
    response_headers: dict = field(default_factory=dict)
    validation_error: tuple | None = None


def _auth_failure(path, payload, headers=None):
    return Case("POST", path, 401, _AUTH_ERROR, payload, headers or {}, _CHALLENGE)


_CASES = {
    "root": Case("GET", "/", 200, _ROOT),
    "health": Case("GET", "/health", 200, _HEALTH),
    "languages": Case("GET", "/languages", 200, ["python"]),
    "chunk_text_ok": Case("POST", "/chunk/text", 200, _CHUNKS, _TEXT),
    "chunk_text_filtered": Case(
        "POST",
        "/chunk/text",
        200,
        {"chunks": [], "total_chunks": 0, "language": "python"},
        {**_TEXT, "chunk_types": ["class_definition"]},
    ),
    "chunk_text_missing_field": Case(
        "POST",
        "/chunk/text",
        422,
        json={"content": "x"},
        validation_error=("missing", ["body", "language"]),
    ),
    "chunk_text_bad_json": Case(
        "POST",
        "/chunk/text",
        422,
        headers={"Content-Type": "application/json"},
        validation_error=("json_invalid", ["body", 1]),
    ),
    "chunk_text_error": Case("POST", "/chunk/text", 400, {"detail": "boom"}, _TEXT),
    "trailing_slash": Case("POST", "/chunk/text/", 307),
    "method_not_allowed": Case(
        "GET",
        "/chunk/text",
        405,
        {"detail": "Method Not Allowed"},
        response_headers={"allow": "POST"},
    ),
    "unknown_route": Case("GET", "/no-such-route", 404, {"detail": "Not Found"}),
    "no_token_chunk_file": _auth_failure("/chunk/file", _FILE),
    "no_token_graph_xref": _auth_failure("/graph/xref", {"paths": ["ok.py"]}),
    "no_token_export_postgres": _auth_failure("/export/postgres", {"repo_root": "."}),
    "no_token_nearest_tests": _auth_failure("/nearest-tests", {"symbols": ["f"]}),
    "wrong_token": _auth_failure(
        "/chunk/file", _FILE, {"Authorization": "Bearer nope"}
    ),
    "basic_scheme": _auth_failure(
        "/chunk/file",
        _FILE,
        {"Authorization": "Basic " + base64.b64encode(b"probe:token").decode("ascii")},
    ),
    "chunk_file_ok": Case("POST", "/chunk/file", 200, _CHUNKS, _FILE, _TOKEN),
    "chunk_file_missing": Case(
        "POST",
        "/chunk/file",
        404,
        {"detail": "File not found: gone.py"},
        {"file_path": "gone.py"},
        _TOKEN,
    ),
    "chunk_file_absolute": Case(
        "POST",
        "/chunk/file",
        400,
        {"detail": "Absolute paths are not allowed"},
        headers=_TOKEN,
    ),
    "chunk_file_escape": Case(
        "POST",
        "/chunk/file",
        400,
        {"detail": "Path is outside the API root"},
        {"file_path": "../x.py"},
        _TOKEN,
    ),
    "chunk_file_unknown_ext": Case(
        "POST",
        "/chunk/file",
        400,
        {
            "detail": "Cannot auto-detect language for .unknown. Please specify --language"
        },
        {"file_path": "note.unknown"},
        _TOKEN,
    ),
    "graph_cut_ok": Case(
        "POST",
        "/graph/cut",
        200,
        {"nodes": ["A", "B"], "edges": [{"src": "A", "dst": "B"}]},
        {
            "seeds": ["A"],
            "nodes": [{"id": "A"}, {"id": "B"}],
            "edges": [{"src": "A", "dst": "B"}],
        },
    ),
    "graph_cut_negative": Case(
        "POST",
        "/graph/cut",
        422,
        json={
            "seeds": ["A"],
            "nodes": [{"id": "A"}],
            "edges": [],
            "params": {"radius": -1},
        },
        validation_error=("greater_than_equal", ["body", "params", "radius"]),
    ),
    "body_too_large": Case("POST", "/chunk/text", 413, _TOO_LARGE),
    "cors_preflight_untrusted": Case(
        "OPTIONS",
        "/chunk/file",
        400,
        "Disallowed CORS origin",
        headers={**_ORIGIN, "Access-Control-Request-Method": "POST"},
        response_headers=_NO_CORS,
    ),
    "cors_simple_untrusted": Case(
        "GET", "/health", 200, _HEALTH, headers=_ORIGIN, response_headers=_NO_CORS
    ),
}


@pytest.fixture
def api_root(tmp_path, monkeypatch):
    monkeypatch.setenv("TREE_SITTER_CHUNKER_API_ROOT", str(tmp_path))
    monkeypatch.setenv("TREE_SITTER_CHUNKER_API_TOKEN", "contract-token")
    (tmp_path / "ok.py").write_bytes(_SOURCE.encode("utf-8"))
    (tmp_path / "note.unknown").write_bytes(b"")
    return tmp_path


def _chunk_error(content, language):
    raise ValueError("boom")


def _oversized_payload():
    return {"content": "x" * (server.MAX_REQUEST_BODY_BYTES + 1), "language": "python"}


@pytest.mark.parametrize("case_id", _CASES.keys())
def test_rest_contract_responses(case_id, api_root, monkeypatch):
    case = _CASES[case_id]
    app = server.app
    if case_id.startswith("cors_"):
        monkeypatch.delenv("TREE_SITTER_CHUNKER_API_CORS_ORIGINS", raising=False)
        app = runpy.run_path(server.__file__)["app"]
    if case_id == "languages":
        monkeypatch.setattr(server, "list_languages", lambda: ["python"])
    elif case_id == "chunk_text_error":
        monkeypatch.setattr(server, "chunk_text", _chunk_error)

    body = {"json": case.json}
    if case_id == "chunk_text_bad_json":
        body = {"content": b"{not json"}
    elif case_id == "chunk_file_absolute":
        body = {"json": {"file_path": str(api_root / "ok.py")}}
    elif case_id == "body_too_large":
        body = {"json": _oversized_payload()}

    with TestClient(app) as client:
        response = client.request(
            case.method, case.path, headers=case.headers, follow_redirects=False, **body
        )
    assert response.status_code == case.status
    for name, value in case.response_headers.items():
        assert response.headers.get(name) == value
    if case.validation_error:
        error = response.json()["detail"][0]
        assert (error["type"], error["loc"]) == case.validation_error
    elif case_id == "trailing_slash":
        assert response.headers["location"].endswith("/chunk/text")
    elif isinstance(case.expected, str):
        assert response.text == case.expected
    else:
        assert response.json() == case.expected


def test_oversized_chunked_body_is_rejected():
    def chunks():
        yield json.dumps(_oversized_payload()).encode("utf-8")

    with TestClient(server.app) as client:
        response = client.post(
            "/chunk/text",
            content=chunks(),
            headers={"Content-Type": "application/json"},
        )
    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert response.json() == _TOO_LARGE


async def _call_asgi(method, path, headers, body=b""):
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "scheme": "http",
        "method": method,
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": headers,
        "server": ("127.0.0.1", 8000),
        "client": ("127.0.0.1", 12345),
    }
    messages = []
    response_done = asyncio.Event()
    received = False

    async def receive():
        nonlocal received
        if received:
            await response_done.wait()
            return {"type": "http.disconnect"}
        received = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        messages.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body"):
            response_done.set()

    await server.app(scope, receive, send)
    start, *parts = messages
    assert start["type"] == "http.response.start"
    return (
        start["status"],
        dict(start["headers"]),
        b"".join(part["body"] for part in parts),
    )


def test_invalid_content_length_is_rejected():
    status, _, body = asyncio.run(
        _call_asgi("POST", "/chunk/text", [(b"content-length", b"abc")])
    )
    assert status == 400
    assert json.loads(body) == {"detail": "Invalid Content-Length header"}


@pytest.mark.parametrize(
    ("path", "media_type"),
    [
        ("/docs", "text/html"),
        ("/redoc", "text/html"),
        ("/openapi.json", "application/json"),
    ],
)
def test_documentation_endpoints_are_served(path, media_type):
    with TestClient(server.app) as client:
        response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].split(";")[0] == media_type


def test_slash_redirect_uses_scope_after_host_rejection(monkeypatch):
    """Exercise the redirect fallback with an ordinary host the stub rejects."""
    monkeypatch.setattr(
        datastructures,
        "_HOST_RE",
        SimpleNamespace(fullmatch=lambda value: None),
        raising=False,
    )
    status, headers, _ = asyncio.run(
        _call_asgi("POST", "/chunk/text/", [(b"host", b"localhost")])
    )
    assert status == 307
    assert headers[b"location"] == b"http://127.0.0.1:8000/chunk/text"


def test_validation_error_body_is_documented():
    with TestClient(server.app) as client:
        document = client.get("/openapi.json").json()
        schema = document["components"]["schemas"]["ValidationError"]
        properties = set(schema["properties"])
        for case_id in ("chunk_text_missing_field", "graph_cut_negative"):
            case = _CASES[case_id]
            response = client.request(case.method, case.path, json=case.json)
            assert response.status_code == 422
            assert set(response.json()["detail"][0]) <= properties
    assert {"input", "ctx"} <= properties
    assert set(schema["required"]) == {"loc", "msg", "type"}


def test_default_cors_vary(monkeypatch):
    monkeypatch.delenv("TREE_SITTER_CHUNKER_API_CORS_ORIGINS", raising=False)
    app = runpy.run_path(server.__file__)["app"]
    case = _CASES["cors_preflight_untrusted"]
    with TestClient(app) as client:
        health = client.get("/health")
        preflight = client.request(case.method, case.path, headers=case.headers)
    assert health.status_code == 200
    assert "vary" not in health.headers
    assert preflight.status_code == case.status
    assert preflight.headers["vary"] == "Origin"
