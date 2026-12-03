---
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_api_rest_contract.py tests/test_lock_advisory_floors.py
    tests/test_api_security.py tests/test_api_endpoints_extended.py
    tests/test_api_tsx_autodetect.py tests/test_python314_lock_wheels.py
---

# Detailed plan: Pin the REST contract and take the small FastAPI/Starlette step (treesitter-chunker#570, part a)

## Task

**Outcome served:** The locked API stack no longer carries GHSA-7f5h-v6xp-fcq8, and two new tests (a REST contract test and a lock floor test) gate this and every later lock upgrade on pull-request CI.

Files owned: `uv.lock`, `tests/test_api_rest_contract.py` (new), `tests/test_lock_advisory_floors.py` (new), `scripts/run_ci_smoke.py`.

Depends on: nothing. Source baseline is `6d169ec5` (8.0.0). At review, `origin/main` `18d08bc0` has the same source, workflows and locks.

Conflicts with: parts b to f of this issue (all edit `uv.lock` and the floor test; land one at a time and re-resolve the lock on rebase). treesitter-chunker#536 and treesitter-chunker#654 mention `uv.lock`. treesitter-chunker#69, treesitter-chunker#590, treesitter-chunker#670 and treesitter-chunker#679 mention `scripts/run_ci_smoke.py` (this plan adds two list entries only).

Plan set for treesitter-chunker#570, one file per independently landable upgrade:

| Part | Upgrade | File |
| --- | --- | --- |
| a | REST contract test, lock floor test, fastapi 0.120.1 + starlette 0.49.1 | this file |
| b | starlette 1.3.1 + fastapi 0.133.0 | `plans/detailed-dependency-advisories-570-b.md` |
| c | pyarrow 23.0.1 | `plans/detailed-dependency-advisories-570-c.md` |
| d | filelock 4.2.1 + virtualenv 21.14.13 | `plans/detailed-dependency-advisories-570-d.md` |
| e | pytest 9.0.3 | `plans/detailed-dependency-advisories-570-e.md` |
| f | cryptography 50.0.0, setuptools 84.1.0, wheel 0.46.2 | `plans/detailed-dependency-advisories-570-f.md` |
| g | VS Code extension devDependencies | `plans/detailed-dependency-advisories-570-g.md` |

Part a must land first (b to f extend its floor test). Part b needs a. Parts c to g are independent of each other. Black stays deferred (see part f).

Every part’s PR uses `Refs treesitter-chunker#570` without a closing keyword. [executive] Close treesitter-chunker#570 only after all seven parts have merged or been explicitly declined and the owner’s consumer-floor decision is recorded on the issue.

Each changed `uv.lock` gives the language-pack cache a new key. CI can restore an OS/architecture fallback, then completes prefetch before saving the new key. An exact hit gets offline verification. The existing main-branch warmer runs when a merged change touches the lock (`.github/workflows/ci.yml:147` and `:367`, `.github/workflows/language-pack-cache.yml:7`).

## Research summary

**Issue-wide re-scan, 2026-12-01.** Every PyPI package in `uv.lock` on `6d169ec5` (132, the project itself excluded) and every package in `ide/vscode/treesitter-chunker/package-lock.json` (121) was sent by name and version to the public OSV API (`api.osv.dev/v1/querybatch`), then each hit was read from `/v1/vulns/<id>`. Nine Python packages and one npm package match. They are the same packages the issue lists, at the same locked versions, so nothing was fixed after treesitter-chunker#573. The packages treesitter-chunker#573 moved (gitpython 3.2.1, urllib3 2.8.0, requests 2.33.0, idna 3.15, certifi, pygments 2.20.0, anyio, python-dotenv, jaraco-context) have no match. No new package matches, and no remaining match is fixable without a major or framework bump.

| Package (lock) | Advisories now | Against the issue | Smallest clean version | Part |
| --- | --- | --- | --- | --- |
| starlette 0.47.2 | 6 | same six | 0.49.1 clears one; 1.3.1 clears all | a, b |
| pyarrow 22.0.0 | 1 (GHSA-rgxp-2hwp-jwgg) | same | 23.0.1 | c |
| filelock 3.20.3 | 2 | same two, but filelock became a **base runtime** dependency in `354d763b` (2026-11-24); the issue calls it dev | 4.2.1 | d |
| virtualenv 20.36.1 | 20 (19 GHSA + CVE-2026-113713) | issue says 15; it lists no ids, so the five extra cannot be named | 21.14.13 | d |
| pytest 8.4.1 | 1 (GHSA-6w46-j5rx-g56g) | same | 9.0.3 | e |
| cryptography 45.0.5 | 7 | same count | 50.0.0 | f |
| setuptools 80.9.0 | 2 (GHSA-h35f-9h28-mq5c, GHSA-xmj3-9gf7-h52w) | issue gives no count | 84.1.0 | f |
| wheel 0.45.1 | 1 (GHSA-8rrh-rw8j-w5fx) | same | 0.46.2 | f |
| black 25.12.0 | 3 (GHSA-3936-cmfr-pm3m, GHSA-cg8m-r9f2-5wm2, CVE-2026-31900) | same finding: inapplicable as used | 26.10.1 | deferred, see f |
| npm serialize-javascript 6.0.2 | 3 (GHSA-5c6j-r48x-rmvq, GHSA-qj8w-gfj5-8c6v, GHSA-m5mm-p8h7-m29v) | issue names one "high" | 7.1.3 | g |
| npm minimatch 5.1.8 | 0 | **no longer matches**: GHSA-g3hv-75wg-m249 was narrowed on 2026-11-04 to `>=7.0.0, <11.0.1` | n/a | closed by the advisory edit |

The dated evidence includes the OSV responses, PyPI metadata, lock diffs and REST probe outputs.

**This part.** `fastapi` 0.116.1 requires `starlette<0.48.0,>=0.40.0`; 0.120.1 is the first release that allows `<0.50.0` and it adds `annotated-doc>=0.0.2` (PyPI metadata). GHSA-7f5h-v6xp-fcq8 (quadratic `Range` parsing in `FileResponse`) is fixed in starlette 0.49.1. `api/server.py` imports no `FileResponse` or `StaticFiles` (`api/server.py:20-24`), so the advisory is not reached; the upgrade is hygiene for the documented deployment, which runs the server from the lock (`docs/development/DEPLOYMENT.md:50-56`: the PyPI `api` extra does not package `api/`).

Trial, on a scratch copy of `pyproject.toml` and `uv.lock` with uv 0.13.9:

```console
$ uv lock --upgrade-package fastapi==0.120.1 --upgrade-package starlette==0.49.1
Resolved 134 packages in 271ms
Added annotated-doc v0.0.7
Updated fastapi v0.116.1 -> v0.120.1
Updated starlette v0.47.2 -> v0.49.1
```

The lock diff is 22 lines and the header is unchanged. `tests/test_python314_lock_wheels.py` passes against the trial lock (4 passed).

REST contract trial. The three wheels were unpacked to scratch (sha256 checked against PyPI) and put first on `PYTHONPATH`:

```console
$ .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_api_security.py tests/test_api_endpoints_extended.py tests/test_api_tsx_autodetect.py
24 passed, 9 warnings in 3.20s          # locked 0.116.1 / 0.47.2
24 passed in 1.23s                      # 0.120.1 / 0.49.1
```

A 33-request probe (OpenAPI document, status, body and selected response headers) shows no difference between the locked pair and 0.120.1/0.49.1, or 0.120.4/0.49.3, except `/graph/xref` node ids, which hash the temporary directory. The nine warnings on the locked pair are `asyncio.iscoroutinefunction` deprecations from `fastapi/routing.py:234`; they are gone on 0.120.1.

Target choice follows `70f2ade7` and `bba24bf5` (smallest version that fixes the advisory): 0.120.1 and 0.49.1, not 0.120.4 and 0.49.3.

Pull-request CI runs `scripts/run_ci_smoke.py`, which lists no API test; the three API test files run only in the nightly full tier (`.github/workflows/ci.yml:241-245`). The new tests therefore join the smoke list, next to `tests/test_python314_lock_wheels.py` (`scripts/run_ci_smoke.py:104`).

## Changes

### `tests/test_api_rest_contract.py` (create)

Plain imports as in `tests/test_api_security.py:1-3` (no `importorskip`, so a missing extra fails instead of skipping). Build one client per test, bound to the fresh app for the CORS cases and to `server.app` for the other HTTP cases. A fixture sets `TREE_SITTER_CHUNKER_API_ROOT` to `tmp_path` (write `ok.py` with `write_bytes(b"def f():\n    return 1\n")`, and create `note.unknown`). The file endpoint preserves CRLF bytes. For both CORS cases, clear `TREE_SITTER_CHUNKER_API_CORS_ORIGINS` with `monkeypatch.delenv(..., raising=False)` before constructing a fresh app, e.g. load `api/server.py` with `runpy.run_path` and use its returned `app`. Keep the shared module and its middleware intact. Set `TREE_SITTER_CHUNKER_API_TOKEN=contract-token` with `monkeypatch`. Expected values are literals in the test module.

- `test_openapi_operations_and_security` — add — `{f"{method.upper()} {path}": (sorted(responses), bool(security))}` from `server.app.openapi()` equals: `GET /`, `GET /health`, `GET /languages` → `(["200"], False)`; `POST /chunk/text`, `POST /graph/cut` → `(["200", "422"], False)`; `POST /chunk/file`, `POST /export/postgres`, `POST /graph/xref`, `POST /nearest-tests` → `(["200", "422"], True)`. Also `components.securitySchemes == {"HTTPBearer": {"type": "http", "scheme": "bearer"}}` and `openapi` starts with `"3.1"`.
- `test_openapi_app_model_fields` — add — for each application model, `(sorted(properties), sorted(required))` equals the recorded value: `ChunkFileRequest` (`chunk_types, file_path, language, max_chunk_size, min_chunk_size` / `file_path`); `ChunkRequest` (`chunk_types, content, language, max_chunk_size, min_chunk_size` / `content, language`); `ChunkResponse` (`content, end_line, node_type, parent_context, size, start_line` / all but `parent_context`); `ChunkResult` (`chunks, language, total_chunks` / all); `ExportPostgresRequest` (`config, repo_root` / `repo_root`); `ExportPostgresResponse` (`rows_written` / same); `GraphCutParams` (`budget, radius, weights` / none); `GraphCutRequest` (`edges, nodes, params, seeds` / `edges, nodes, seeds`); `GraphCutResponse`, `GraphResponse` (`edges, nodes` / same); `GraphXrefRequest` (`paths` / same); `NearestTestsRequest` (`symbols` / same); `NearestTestsResponse` (`tests` / same). For the framework-owned `ValidationError`, assert only that `{"loc", "msg", "type"}` is a subset of its properties.
- `test_rest_contract_responses` — add — parametrized by case id; assert status, then body or the named header:

| Case id | Request | Status | Assertion |
| --- | --- | --- | --- |
| `root` | `GET /` | 200 | body has `name == "Tree-sitter Chunker API"`, `version == chunker.__version__`, `docs == "/docs"`, and `endpoints` equal to the eight entries at `api/server.py:283-292` |
| `health` | `GET /health` | 200 | `{"status": "healthy", "version": __version__}` |
| `languages` | `GET /languages` with `server.list_languages` patched to return `["python"]` | 200 | `["python"]` |
| `chunk_text_ok` | `POST /chunk/text` `{"content": "def f():\n    return 1\n", "language": "python"}` | 200 | `{"chunks": [{"node_type": "function_definition", "start_line": 1, "end_line": 2, "content": "def f():\n    return 1", "parent_context": "", "size": 2}], "total_chunks": 1, "language": "python"}` |
| `chunk_text_filtered` | same plus `"chunk_types": ["class_definition"]` | 200 | `{"chunks": [], "total_chunks": 0, "language": "python"}` |
| `chunk_text_missing_field` | `POST /chunk/text` `{"content": "x"}` | 422 | `detail[0]["type"] == "missing"` and `detail[0]["loc"] == ["body", "language"]` |
| `chunk_text_bad_json` | body `b"{not json"`, `Content-Type: application/json` | 422 | `detail[0]["type"] == "json_invalid"` and `detail[0]["loc"] == ["body", 1]` |
| `chunk_text_error` | valid body, `server.chunk_text` patched to raise `ValueError("boom")` | 400 | `{"detail": "boom"}` |
| `trailing_slash` | `POST /chunk/text/`, `follow_redirects=False` | 307 | `location` ends with `/chunk/text` |
| `method_not_allowed` | `GET /chunk/text` | 405 | `{"detail": "Method Not Allowed"}`, `allow == "POST"` |
| `unknown_route` | `GET /no-such-route` | 404 | `{"detail": "Not Found"}` |
| `no_token_chunk_file`, `no_token_graph_xref`, `no_token_export_postgres`, `no_token_nearest_tests` | the protected path with a valid body and no header | 401 | `{"detail": "Authentication required"}`, `www-authenticate == "Bearer"` |
| `wrong_token` | `POST /chunk/file`, `Authorization: Bearer nope` | 401 | same |
| `basic_scheme` | `POST /chunk/file`, `Authorization: Basic <b64>` where the test builds `<b64>` at runtime as `base64.b64encode(b"probe:token").decode()` (never a literal, so secret scanning stays quiet) | 401 | same |
| `chunk_file_ok` | `{"file_path": "ok.py"}` with the token | 200 | same body as `chunk_text_ok` |
| `chunk_file_missing` | `{"file_path": "gone.py"}` | 404 | `{"detail": "File not found: gone.py"}` |
| `chunk_file_absolute` | `{"file_path": str(tmp_path / "ok.py")}` | 400 | `{"detail": "Absolute paths are not allowed"}` |
| `chunk_file_escape` | `{"file_path": "../x.py"}` | 400 | `{"detail": "Path is outside the API root"}` |
| `chunk_file_unknown_ext` | `{"file_path": "note.unknown"}` | 400 | `{"detail": "Cannot auto-detect language for .unknown. Please specify --language"}` |
| `graph_cut_ok` | `{"seeds": ["A"], "nodes": [{"id": "A"}, {"id": "B"}], "edges": [{"src": "A", "dst": "B"}]}` | 200 | `{"nodes": ["A", "B"], "edges": [{"src": "A", "dst": "B"}]}` |
| `graph_cut_negative` | `{"seeds": ["A"], "nodes": [{"id": "A"}], "edges": [], "params": {"radius": -1}}` | 422 | `detail[0]["type"] == "greater_than_equal"`, `detail[0]["loc"] == ["body", "params", "radius"]` |
| `body_too_large` | `content` of `MAX_REQUEST_BODY_BYTES + 1` characters | 413 | `{"detail": "Request body exceeds the configured limit"}` |
| `cors_preflight_untrusted` | `OPTIONS /chunk/file`, `Origin: https://untrusted.example`, `Access-Control-Request-Method: POST` | 400 | text `Disallowed CORS origin`; no `access-control-allow-origin` header |
| `cors_simple_untrusted` | `GET /health` with that `Origin` | 200 | no `access-control-allow-origin` header |

  The 422 cases pin `type` and `loc` only; message text belongs to pydantic. Do not pin the `Vary` header (it changes in starlette 1.7.0, see part b).
- `test_oversized_chunked_body_is_rejected` — add — send the oversized JSON as a generator through `content=` (no `Content-Length`); expect 413 and the same detail.
- `test_invalid_content_length_is_rejected` — add — call `server.app(scope, receive, send)` directly through `asyncio.run` through the module helper `_call_asgi(method, path, headers, body=b"")`, which supplies `"server": ("127.0.0.1", 8000)` and returns `(status, headers, body)`. Supply `POST /chunk/text`, `content-length: abc` and an empty body; expect status 400 and `{"detail": "Invalid Content-Length header"}`. A client library would rewrite the header, so this test uses no client.
- `test_documentation_endpoints_are_served` — add — `GET /docs` and `GET /redoc` return 200 `text/html`; `GET /openapi.json` returns 200 `application/json`.

### `tests/test_lock_advisory_floors.py` (create)

- `ADVISORY_FLOORS` — add — `dict[str, tuple[str, str]]`, package → (smallest fixed version, advisory ids). First row: `"starlette": ("0.49.1", "GHSA-7f5h-v6xp-fcq8")`.
- `test_locked_versions_meet_advisory_floors` — add — parametrized by package; read `uv.lock` with `tomllib`, compare with `packaging.version.Version`; fail if the package is missing from the lock or below its floor. The oracle is the public advisory's fixed version, not the resolver.

### `scripts/run_ci_smoke.py` (modify)

- `CI_SMOKE_TESTS` — modify — add `"tests/test_lock_advisory_floors.py"` and `"tests/test_api_rest_contract.py"` after `"tests/test_python314_lock_wheels.py"`, so pull-request CI runs both.

### `uv.lock` (modify)

- `fastapi` 0.116.1 → 0.120.1, `starlette` 0.47.2 → 0.49.1, add `annotated-doc` (0.0.7 on 2026-12-01) — regenerate, never hand-edit. No `pyproject.toml` change: the `api` extra stays `fastapi>=0.100.0` (`pyproject.toml:92`).

## Documentation impact

The lock-only upgrade preserves the sampled REST contract. Follow the changelog precedent in treesitter-chunker#573.

## Dependencies & order

Before commit 1, audit the unchanged Python lock and the extension lock using Verification. Repeat the Python export and audit on the actual base and candidate of every later Python part, including after a rebase.

1. Commit 1: the contract test and its smoke-list entry, on the unchanged lock. It must pass there; that is what makes it a record of main rather than of the upgrade.
2. Commit 2 includes the lock, the floor test and its smoke-list entry. Generate with `uvx uv@0.13.9 lock --upgrade-package fastapi==0.120.1 --upgrade-package starlette==0.49.1`. Review the three package changes and retained `revision = 5`. CI’s uv 0.12.11 writes revision 3 when upgrading. Use it for `uvx uv@0.12.11 lock --check`, then `uvx uv@0.12.11 sync --locked --all-extras` in the implementation worktree.
3. [executive] When the PR smoke job is green, dispatch `gh workflow run ci.yml --ref <branch>`. The full tier exercises the REST contract on Windows and macOS.

## Verification

Use one Bash session across the baseline and candidate. For later Python parts, use the same `audit_lock` and `check_row` helpers on that part’s own two locks. Retain the scan summaries in the PR before scratch cleanup. The exporter and auditor are separate commands so a failed export cannot masquerade as a clean scan. The JSON carries aliases and the package rows, including clean packages. [pip-audit CLI](https://github.com/pypa/pip-audit#usage)

```bash
set -e
audit_dir=$(mktemp -d "${TMPDIR:?}/advisory-audit.XXXXXXXX")
trap 'rm -rf -- "$audit_dir"' EXIT
audit_lock() {
    local stage=$1 rc=0
    uv export --locked --all-extras --all-groups --no-emit-project --no-hashes \
        --format requirements-txt > "$audit_dir/$stage.txt" || return 1
    rm -f -- "$audit_dir/$stage.json" || return 1
    uvx pip-audit -r "$audit_dir/$stage.txt" --no-deps --disable-pip \
        --format json --aliases on -o "$audit_dir/$stage.json" || rc=$?
    .venv/bin/python -I - "$audit_dir/$stage.json" "$rc" "$audit_dir/$stage.txt" <<'PY'
import json, sys
from pathlib import Path
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version
rows = json.loads(Path(sys.argv[1]).read_bytes())["dependencies"]
assert rows and all("vulns" in row and "skip_reason" not in row for row in rows)
assert int(sys.argv[2]) == int(any(row["vulns"] for row in rows))
expected = []
for line in Path(sys.argv[3]).read_text().splitlines():
    line = line.split("#", 1)[0].strip()
    if not line or line.startswith("-"):
        continue
    req = Requirement(line)
    if req.marker is None or req.marker.evaluate():
        (spec,) = req.specifier
        assert spec.operator == "==", line
        expected.append((canonicalize_name(req.name), Version(spec.version)))
audited = [(canonicalize_name(row["name"]), Version(row["version"])) for row in rows]
assert len(audited) == len(set(audited)), "duplicate audit rows"
assert set(audited) == set(expected), (set(expected) - set(audited), set(audited) - set(expected))
PY
}
check_row() {
    .venv/bin/python -I - "$audit_dir/$1.json" "${@:2}" <<'PY'
import json, sys
from pathlib import Path
report, name, version, mode, *expected = sys.argv[1:]
row, = (r for r in json.loads(Path(report).read_bytes())["dependencies"] if r["name"] == name)
assert row["version"] == version and "skip_reason" not in row, row
ids = {i for hit in row["vulns"] for i in [hit["id"], *hit.get("aliases", [])]}
if mode == "clean":
    assert not row["vulns"], ids
elif mode == "present-any":
    assert expected and not ids.isdisjoint(expected), ids
elif mode == "present":
    assert expected and set(expected) <= ids, ids
else:
    assert mode == "absent" and expected and ids.isdisjoint(expected), ids
PY
}
audit_lock base
check_row base starlette 0.47.2 present-any GHSA-7f5h-v6xp-fcq8 PYSEC-2026-1942 CVE-2025-62727
npm_rc=0
( cd ide/vscode/treesitter-chunker && npm audit --package-lock-only --include=dev --offline=false --audit-level=info --json ) \
    > "$audit_dir/npm.json" || npm_rc=$?
.venv/bin/python -I - "$audit_dir/npm.json" "$npm_rc" <<'PY'
import json, sys
from pathlib import Path
report = json.loads(Path(sys.argv[1]).read_bytes())
assert "error" not in report and isinstance(report["vulnerabilities"], dict)
assert int(sys.argv[2]) == int(report["metadata"]["vulnerabilities"]["total"] > 0)
PY
```

On 2026-12-01 the npm baseline reported `mocha` and `serialize-javascript`. Python reported two `PYSEC-2026-1942` rows on Starlette 0.47.2, aliases `GHSA-7f5h-v6xp-fcq8` and `CVE-2025-62727`. The 0.49.1 scan retained ten rows for five other advisory IDs. Compare IDs and versions independently of duplicate counts. The completeness check evaluates environment markers with the checkout's 3.14 interpreter; a report holding only the Starlette row must fail it. Every inline check runs with `-I` so an inherited `PYTHONOPTIMIZE` cannot strip its assertions. Control: with `PYTHONOPTIMIZE=1` exported, run the `audit_lock` validator on a copy of the base report reduced to the Starlette row; it must exit nonzero.

```bash
# after commit 1 (old lock): must pass
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_api_rest_contract.py
# after commit 2
uvx uv@0.12.11 lock --check
git diff 6d169ec5 -- uv.lock | grep -E '^[+-](name|version) '   # only annotated-doc, fastapi, starlette
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_api_rest_contract.py tests/test_lock_advisory_floors.py tests/test_api_security.py tests/test_api_endpoints_extended.py tests/test_api_tsx_autodetect.py tests/test_python314_lock_wheels.py
.venv/bin/python -m ruff check tests/test_api_rest_contract.py tests/test_lock_advisory_floors.py scripts/run_ci_smoke.py
.venv/bin/python -m black --check tests/test_api_rest_contract.py tests/test_lock_advisory_floors.py scripts/run_ci_smoke.py
.venv/bin/python scripts/mypy_gate.py
audit_lock candidate
check_row candidate starlette 0.49.1 absent GHSA-7f5h-v6xp-fcq8 PYSEC-2026-1942 CVE-2025-62727
```

Named mutations. Apply each alone, confirm the named test fails, then revert:

| Mutation | Test that must fail |
| --- | --- |
| `api/server.py` `require_api_token`: `status_code=401` → `403` | `test_rest_contract_responses[no_token_chunk_file]` |
| same function: delete `headers={"WWW-Authenticate": "Bearer"}` | same case |
| `graph_xref_endpoint`: delete `_: None = Depends(require_api_token)` | `test_openapi_operations_and_security` |
| `reject_oversized_requests`: replace the second `len(body) > MAX_REQUEST_BODY_BYTES` with `False` | `test_oversized_chunked_body_is_rejected` |
| `reject_oversized_requests`: return 413 instead of 400 for the `ValueError` branch | `test_invalid_content_length_is_rejected` |
| `ChunkFileRequest.language`: make it required (`Field(...)`) | `test_openapi_app_model_fields` |
| `git checkout 6d169ec5 -- uv.lock` | `test_locked_versions_meet_advisory_floors[starlette]` |

## Acceptance criteria

- [ ] `tests/test_api_rest_contract.py` passes on the unchanged lock (commit 1) and on the new lock (commit 2) without edits between them.
- [ ] `uv.lock` differs from `6d169ec5` only in `fastapi` 0.120.1, `starlette` 0.49.1 and the new `annotated-doc`; `uvx uv@0.12.11 lock --check` exits 0.
- [ ] Each of the seven mutations fails its named test.
- [ ] The 24 existing API tests pass, and `tests/test_python314_lock_wheels.py` passes.
- [ ] Both pre-action audits yielded complete reports: the Python report has exactly one row for each exact pin in the export that applies to the auditing interpreter (129 of 129 on the Linux baseline), and npm ran online with the extension's development dependencies included. The Starlette baseline row contains the target advisory under its ID or alias. The audited 0.49.1 row clears all three identifiers. Report unrelated findings separately.
- [ ] The full-tier run on this PR’s candidate is green on Linux, macOS and Windows before merge. The PR records the run URL.

## Owner decisions

1. **Consumer floors.** [owner] At release planning, record the decision on treesitter-chunker#570. Default to raising no consumer floors in this series. This fixes the contributor and deployment locks. A wheel install can retain an already-installed satisfying version, including filelock 3.20.3, without an explicit user pin. After parts c and d CI also stops running the published floors of PyArrow 22.0.0 and packaging 25.0.

   The alternative is a release with protective floors. Inventory the affected versions by install surface: base (`filelock`, `pyarrow`, `certifi`, `GitPython`, `Pygments`), the API extra, transitives such as `requests`, `urllib3` and `idna`, and development or build dependencies. Protect the relevant base entries with floors such as `filelock>=4.2.1`, `pyarrow>=23.0.1`, `gitpython>=3.2.1` and `pygments>=2.20.0`, and the API extra with **both** `fastapi>=0.133.0` and `starlette>=1.3.1`. FastAPI 0.133.0 alone allows Starlette 0.49.1. For each protection claimed, inspect the candidate wheel’s `Requires-Dist`/extra markers (and source distribution build requirements where applicable) and require resolution with the affected version pinned to fail for that dependency. Verify resolution with the fixed version succeeds. Formerly compatible installed versions or pins may require an upgrade or fail to resolve. Document each compatibility change in the release notes. Keep the consumer item open until the owner records a choice.
