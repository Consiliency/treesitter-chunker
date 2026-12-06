---
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_api_rest_contract.py tests/test_lock_advisory_floors.py
    tests/test_api_security.py tests/test_api_endpoints_extended.py
    tests/test_api_tsx_autodetect.py tests/test_python314_lock_wheels.py
---

# Detailed plan: Move the locked API stack to Starlette 1.x (treesitter-chunker#570, part b)

## Task

**Outcome served:** The lock that the documented API deployment runs from carries none of the six Starlette advisories, with the REST contract test from part a still passing unchanged.

Files owned: `uv.lock`, `tests/test_api_rest_contract.py`, `tests/test_lock_advisory_floors.py`, `CHANGELOG.md`.

Depends on: part a (`plans/detailed-dependency-advisories-570-a.md`) merged. It supplies the two test files and the smoke-list entries.

Conflicts with: parts c to f of this issue (`uv.lock`, the floor test). treesitter-chunker#536 and treesitter-chunker#654 mention `uv.lock`. Every wave-6 plan that adds a changelog entry creates or extends `## [Unreleased]` (treesitter-chunker#815, treesitter-chunker#812, treesitter-chunker#543, treesitter-chunker#357 among them); keep one section.

Upgrade `starlette` 0.49.1 → 1.3.1 and `fastapi` 0.120.1 → 0.133.0 in `uv.lock`. No `pyproject.toml` change and no change to `api/server.py`.

## Research summary

Re-scanned on 2026-12-01 against the public OSV API. After part a, starlette 0.49.1 still matches five advisories; the smallest version with no match is 1.3.1 (1.0.1, 1.1.0 and 1.3.0 each still match some):

| Advisory | Fixed in | Reached by `api/server.py`? |
| --- | --- | --- |
| GHSA-86qp-5c8j-p5mr (malformed `Host` poisons `request.url`) | 1.0.1 | **Yes, in one place.** No handler reads `request.url`, but the framework's trailing-slash redirect builds `Location` from it. The recorded redirect shows this effect. |
| GHSA-wqp7-x3pw-xc5r (`StaticFiles` UNC paths on Windows) | 1.1.0 | No. `StaticFiles` is not used (`api/server.py:20-24`). |
| GHSA-x746-7m8f-x49c (`HTTPEndpoint` method dispatch) | 1.1.0 | No. All routes are function routes (`api/server.py:276-508`). |
| GHSA-jp82-jpqv-5vv3 (path without `/` poisons `request.url.hostname`) | 1.3.0 | No. Nothing reads `request.url.hostname`; such a path returns 404. |
| GHSA-82w8-qh3p-5jfq (`request.form()` limits ignored) | 1.3.1 | No. No handler parses a form; bodies are JSON models. |

`fastapi` releases up to 0.132.1 cap `starlette<1.0.0`. 0.133.0 (2026-02-24) is the first with no upper bound. Later releases change more: 0.142.0 adds a required `opentelemetry-api` dependency, and 0.164.0 requires `starlette>=1.6.0` (PyPI metadata). Following `70f2ade7` and `bba24bf5`, the target is the smallest pair: fastapi 0.133.0 and starlette 1.3.1.

Lock trial on a scratch copy (uv 0.13.9), from the part a state and from `6d169ec5`:

```console
$ uv lock --upgrade-package fastapi==0.133.0 --upgrade-package starlette==1.3.1
Resolved 134 packages in 296ms
Updated fastapi v0.120.1 -> v0.133.0
Updated starlette v0.49.1 -> v1.3.1
```

No other package moves (pydantic 2.12.0, typing-inspection 0.4.2, anyio 4.14.2 and typing-extensions 4.14.1 already satisfy the new requirements). `tests/test_python314_lock_wheels.py` passes on the trial lock.

REST contract trial with the candidate wheels first on `PYTHONPATH` (same method as part a):

- The 24 existing API tests pass on 0.133.0/1.3.1 and on 0.141.1/1.3.1 (`24 passed, 1 warning`).
- The ordinary 33-request sample retained its response statuses and application payloads. The framework and a separate redirect check showed these differences:
  1. `/openapi.json`: `components.schemas.ValidationError` gains optional `input` and `ctx` properties. The 422 bodies already carry both fields on the locked pair, so the document now describes what the server sends.
  2. `/docs` HTML grows from 947 to 1022 bytes.
  3. `starlette.testclient` warns once per process: ``StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead``. It subclasses `UserWarning`, the fallback to `httpx` 0.28.1 works, and no test turns it into an error.
- Bisecting starlette with fastapi 0.141.1: 1.3.1 to 1.6.0 match the probe exactly; 1.7.0 and the later versions sampled add `Vary: Origin` to ordinary responses passing through CORS and expand preflight variation. The outer body-limit middleware returns its 413 responses before CORS. 1.3.1 avoids that change.
- In the recorded ASGI comparison the part-a stack used an untrusted authority in a slash redirect. With the same scope the candidate returned 307 and exactly `http://127.0.0.1:8000/chunk/text`. This is the wire-visible security fix. Exercise the fallback with a controlled refused-authority result in the test below.

`api/server.py` needs no change: `FastAPI(docs_url=, redoc_url=)`, `CORSMiddleware`, `@app.middleware("http")` reading `request.body()` before `call_next`, `HTTPBearer(auto_error=False)`, `Security`, `Depends`, `JSONResponse` and `HTTPException(headers=)` (`api/server.py:20-24`, `36-37`, `103-145`) all behave the same in the trial.

## Changes

### `uv.lock` (modify)

- `fastapi` 0.120.1 → 0.133.0, `starlette` 0.49.1 → 1.3.1 — regenerate with `uv lock`, never hand-edit. No other package may change.

### `tests/test_lock_advisory_floors.py` (modify)

- `ADVISORY_FLOORS["starlette"]` — modify — floor `"0.49.1"` → `"1.3.1"`; ids become `GHSA-7f5h-v6xp-fcq8, GHSA-86qp-5c8j-p5mr, GHSA-wqp7-x3pw-xc5r, GHSA-x746-7m8f-x49c, GHSA-jp82-jpqv-5vv3, GHSA-82w8-qh3p-5jfq`.

### `tests/test_api_rest_contract.py` (modify)

- `test_slash_redirect_uses_scope_after_host_rejection` — add — use part a’s `_call_asgi(method, path, headers, body=b"")`. Model an already-rejected authority by monkeypatching `starlette.datastructures._HOST_RE` to `SimpleNamespace(fullmatch=lambda value: None)` with `raising=False`. Send an ordinary `POST /chunk/text/` with `Host: localhost` through that helper. For its HTTP scope (`server=("127.0.0.1", 8000)`), require 307 and exact `Location` equality to `http://127.0.0.1:8000/chunk/text`. On the part-a stack the old URL builder ignores the stub and selects `localhost`. The package-floor and audit checks cover which validator ships.
- `test_validation_error_body_is_documented` — add — for the `chunk_text_missing_field` and `graph_cut_negative` requests, assert `set(response.json()["detail"][0]) <= set(openapi["components"]["schemas"]["ValidationError"]["properties"])`. Also require `{"input", "ctx"} <= set(schema["properties"])` and `set(schema["required"]) == {"loc", "msg", "type"}`. The part-a schema lacks both optional properties. A candidate that makes either required must fail.
- `test_default_cors_vary` — add — use the fresh default-CORS app from part a. On `GET /health` without `Origin` assert `Vary` is absent. For the same untrusted preflight as part a require exactly `Vary: Origin`.
- No existing case changes. If any part a case needs editing to pass, stop: that is a REST contract change this plan did not predict.

## Documentation impact

- `CHANGELOG.md` — modify — under `## [Unreleased]` (create it above `## [8.0.0]` if absent), `### Security`: "The locked API server stack moves to FastAPI 0.133.0 and Starlette 1.3.1, which clears six Starlette advisories. A trailing-slash redirect falls back to the ASGI server address when the host is rejected. `/openapi.json` now lists the `input` and `ctx` fields that validation errors already returned. Applies to source-checkout deployments run with `uv run --locked`."
- `docs/development/DEPLOYMENT.md`, `docs/cross-language-usage.md` — no change; neither names a framework version (`DEPLOYMENT.md:50-65`).

## Dependencies & order

1. After part a merges, run `audit_lock base` from part a’s Verification on the actual starting lock. The PR uses `Refs treesitter-chunker#570` without a closing keyword.
2. Commit the lock, floor row, three new tests and changelog together. Generate with `uvx uv@0.13.9 lock --upgrade-package fastapi==0.133.0 --upgrade-package starlette==1.3.1`. Require revision 5 and only those two package changes. Validate with `uvx uv@0.12.11 lock --check` and sync the implementation worktree with `uvx uv@0.12.11 sync --locked --all-extras`.
3. `[executive]` After the PR's smoke tier is green, dispatch the full tier once on the branch (`gh workflow run ci.yml --ref <branch>`), because the three older API test files run only there. Trigger: PR open and smoke green.

## Verification

```bash
uvx uv@0.12.11 lock --check
git diff origin/main -- uv.lock | grep -E '^[+-](name|version) '   # only fastapi and starlette versions
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_api_rest_contract.py tests/test_lock_advisory_floors.py tests/test_api_security.py tests/test_api_endpoints_extended.py tests/test_api_tsx_autodetect.py tests/test_python314_lock_wheels.py
.venv/bin/python -m ruff check tests/test_api_rest_contract.py tests/test_lock_advisory_floors.py
.venv/bin/python -m black --check tests/test_api_rest_contract.py tests/test_lock_advisory_floors.py
.venv/bin/python scripts/mypy_gate.py
git diff --check
audit_lock candidate
check_row base starlette 0.49.1 present GHSA-86qp-5c8j-p5mr GHSA-wqp7-x3pw-xc5r GHSA-x746-7m8f-x49c GHSA-jp82-jpqv-5vv3 GHSA-82w8-qh3p-5jfq
check_row candidate starlette 1.3.1 clean
check_row candidate fastapi 0.133.0 clean
```

The direct ASGI test gates the exact redirect. For the optional POSIX real-server check, bind a socket to `("127.0.0.1", 0)` and pass the open descriptor to a single candidate `sys.executable -m uvicorn api.server:app --fd <fd>` child with `pass_fds=(fd,)`. Use its assigned port for `GET /health`. Poll with a ten-second deadline, a one-second HTTP timeout and a child-exit check. Require 200 and `{"status": "healthy", "version": chunker.__version__}`. Send a normal slash redirect with that loopback authority and require 307 to the same authority and `/chunk/text`. In `finally` close the socket, terminate that child, wait up to five seconds, and kill and reap it if needed.

Named mutations. Apply each alone, confirm the failure, then revert:

| Mutation | Test that must fail |
| --- | --- |
| `git checkout origin/main -- uv.lock` and re-sync (starlette back to 0.49.1) | `test_slash_redirect_uses_scope_after_host_rejection`, `test_validation_error_body_is_documented`, `test_locked_versions_meet_advisory_floors[starlette]` |
| `api/server.py`: construct the app with `redirect_slashes=False` | `test_rest_contract_responses[trailing_slash]` (part a) |
| In a scratch copy of the emitted schema, add `ctx` to `ValidationError.required` before the assertions | `test_validation_error_body_is_documented` on the candidate |
| Exercise the header test with the recorded Starlette 1.7.0 CORS behavior (append `Origin` to ordinary health `Vary`) | `test_default_cors_vary` |

## Acceptance criteria

- [ ] `uv.lock` differs from the part a state only in `fastapi` 0.133.0 and `starlette` 1.3.1; `uvx uv@0.12.11 lock --check` exits 0.
- [ ] Every part a contract case passes without edits, and the 24 older API tests pass.
- [ ] `test_slash_redirect_uses_scope_after_host_rejection` and `test_validation_error_body_is_documented` pass on the new lock and fail when the lock is reverted.
- [ ] Both candidate packages have audited rows at the expected versions with empty vulnerability lists. The base row identifies the five outstanding advisories by ID or alias.
- [ ] The header and required-field mutations fail their named tests. Before merge the PR links the green full-tier run on Linux, macOS and Windows.
- [ ] `CHANGELOG.md` has the `### Security` entry under `## [Unreleased]`.

## Owner decisions

1. **Accept the `/openapi.json` change.** Default: accept. The `ValidationError` schema gains two optional properties that describe fields already sent. Ordinary sampled application responses retain their behavior. The redirect target, docs HTML and validation schema changes are recorded above. Alternative: stay on starlette 0.49.1 and keep five open advisories, one of which (the `Host`-driven redirect target) is observable. Consequence of the default: generated clients see two new optional fields. Consequence of the alternative: the deployment lock keeps a known redirect-poisoning path.
2. **How far to go on 1.x.** Default: 1.3.1 with fastapi 0.133.0 (smallest fix, no new package or additional CORS variation). Alternative: the newest pair (fastapi 0.165.0, starlette 1.10.0), which also adds `opentelemetry-api` to the `api` environment and changes `Vary` on responses passing through CORS, including health and preflights. Consequence of the default: a later bump past starlette 1.6.0 or fastapi 0.141.1 needs its own contract review. Consequence of the alternative: a wire-visible header change and a new runtime package now.
3. **Test client transport.** Default: keep `httpx` in the dev extra and live with one deprecation warning. Alternative: add `httpx2` to the dev extra. Consequence of the default: a future Starlette release that drops the `httpx` fallback will need `httpx2` then. Consequence of the alternative: a new dev dependency now (`httpx2` 2.17.0 has no advisory match; it was not trialled against the tests).
