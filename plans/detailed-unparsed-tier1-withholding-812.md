# Detailed plan: Withhold Python lexical call proofs when source parsing is uncertain

## Task

**Outcome served:** A consumer of either scoped mode can distinguish a Python binding the analyzer proved from a same-name candidate in a file it could have misread.

Files owned: `chunker/call_resolution/py_scope.py`, `chunker/call_resolution/facts.py`, `tests/test_call_resolution_tier2_py.py`, `tests/test_call_resolution_engine.py`, `tests/fixtures/call_resolution/scope_facts_digests.json`, `docs/call-resolution.md`, `docs/interface-boundary-spec.md`, `docs/cli-reference.md`, `chunker/symbol_graph.py` (docstring), `chunker/boundary/adapter.py` (docstring), `CHANGELOG.md`.

Depends on: treesitter-chunker#808, shipped on base `6d169ec5ce56a3046f0639d43a51808ccaf74204`. The eight frozen Python roots are available under the evidence directory named below.

Conflicts with: no identified wave-6 resolver change. Coordinate the unreleased changelog section with treesitter-chunker#815 and other consumer-facing changes. Check for overlapping import-line edits from treesitter-chunker#678 when integrating.

For treesitter-chunker#812, withhold every Tier 1 local proof *originating in* a Python file that meets the existing `parse_hazard` predicate. Apply the rule in `structural` and `imports`, including function-local lookups. Measure lost proofs before implementing. The cost is the change to the same call site relative to the same mode on base.

## Research summary

The untainted UTF-7 case in the round-2 review of treesitter-chunker#808 ran on CPython 3.14.10: the program called `other.t` and returned `2`, while the imports graph selected `svc.py:3` by `t1.lexical`. The checked-in tainted case also pins the CPython result and the old structural resolution at `tests/test_call_resolution_tier2_py.py:775`. On the current checkout a fresh benign UTF-7 control reproduced the missing veto in both modes. It separately confirmed that an incoming import proof was already withheld. No new execution of the hidden rebinding was needed for the control.

```bash
: "${E:?private evidence root; the executive supplies it}"
D="$E/wave6-plans/scratch/812"
rg '^utf7-untainted ' "$E/wave5-closeout/X1-code-L1-r2/results.log"
PYTHONDONTWRITEBYTECODE=1 TMPDIR="$D" PYTHONPATH="$PWD" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 .venv/bin/python -B "$D/check_control.py"
```

The first command reads the archived original observation. The second writes a temporary `svc.py` in each encoding with a function returning the string `café`, a second same-name definition, and a separate importing caller. Both files' calls start ambiguous. Exact output of the second command:

```text
cpython 3.14.10
utf-7 CPython=café
name - svc.py ambiguous - -
name - use.py ambiguous - -
structural absent svc.py resolved svc.py t1.lexical
structural absent use.py ambiguous - -
imports True svc.py resolved svc.py t1.lexical
imports True use.py ambiguous - -
utf-8 CPython=café
name - svc.py ambiguous - -
name - use.py ambiguous - -
structural absent svc.py resolved svc.py t1.lexical
structural absent use.py ambiguous - -
imports False svc.py resolved svc.py t1.lexical
imports False use.py resolved svc.py t2.import
```

On the same base, `PLAN=0 PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B "$E/wave6-plans/scratch/812-fold/more3.py"` reported CPython `2` for all three package writes. A visible write withheld the `imports` proof. A write hidden in a flagged file and a write through an evaluator elsewhere both yielded `pkg/__init__.py:t@1` by `t1.lexical`. The second owner decision covers this limit.

| Code at the base revision | Consequence for this fix |
| --- | --- |
| `py_modules.py:377`, `:403–454`, `:560–569` | On an analyzed file, imports records `unparsed = parse_hazard(...) is not None`. The cookie detector checks the first two physical lines. It lowercases the name and maps `_` to `-`. It accepts `utf8`, `utf-8`, `utf-8-*`, `ascii` and `us-ascii` after normalization. Other matched names, including UTF-7, Latin-1, CP1252 and unknown names, are hazards even if every byte is ASCII. A leading UTF-8 BOM plus any matched cookie is a hazard. BOM alone or an absent cookie contributes no encoding hazard. This is the project's byte classifier, not a codec-registry equivalence test. |
| `facts.py:492–498`, `:513–534` and `py_scope.py:5843–5851` | Tree errors, rejected names or indentation, and analyzer failures can produce outer `supported=False` with empty tables. Separately, supported files can have `unparsed=True` for lone CR, control bytes (NUL, VT, Ctrl-Z), mixed tab/space indentation or an irregular continuation. Cover this whole recorded condition. |
| `py_scope.py:5866–5900` | Both modes record per-call lookups. Structural returns before `module_facts`. Imports already removes `nested_name` on file-wide uncertainty, but the underlying `local` outcome still proves an ordinary call. |
| `engine.py:346–370` and `py_modules.py:3314–3327` | Imports rechecks exported names for taint. Without a named taint a local proof passes. Structural directly joins the local proof. The section 6.3 invariant in `plans/detailed-scoped-call-resolution-682.md:397–415` requires a binding proof before a filter can resolve a singleton. |
| `py_modules.py:2575–2589`, `:2890–2893`, `:3171–3174`, `:3297–3303` | An unparsed target already has `PyFile.supported=False`. The applicable caller-scoped `unparsed-file` cause shuts off Tier 2, and export lookup independently rejects the target. Structural never follows the import. A different, clean file can still prove its **own** local calls. |

## Changes

### `chunker/call_resolution/py_scope.py` (modify)

- `analyze` — modify the two existing return paths. After lookups, drop entries whose outcome is `local` when the file is unparsed. Use one small helper to filter the bindings map. Missing spans already mean `none(no-binding-fact)` at `engine.py:346–347`. Preserve `import` and existing `none` entries, group/chain tables, exports, symbol spans and outer support. Update the docstring's “one outcome per call” description to account for omitted spans.
- Structural calls `py_modules.parse_hazard(source, root)` once on the supplied source and tree. It can skip the scan when there are no local proofs to discard. Structural must still return empty module tables and avoid the Tier 2 analyzer. Imports reads the existing `module_bindings["unparsed"]` result. Scan at most once per file per mode.
- In the existing imports `file_wide_proof_hazard` branch, drop locals for `unparsed`, otherwise keep the existing evaluator-only removal of `nested_name`. This keeps the shared hazard predicate and its mutation anchors active. Omitting the complete local entry also removes its nested marker. Never apply the local veto across all files on a run-wide cause.
- Leave the engine's generic narrowing active. With empty proof `P` the filters can still leave two or more candidates. An already-resolved singleton from `name` can therefore survive in a flagged file or point into one. Its provenance carries no new binding rule. Do not downgrade every incoming or already-resolved edge.

### `chunker/call_resolution/facts.py` (modify)

- `CALL_RESOLUTION_FACT_VERSIONS` — bump Python `46 → 47` for the changed serialized per-call bindings in both scoped modes. JS stays `33`. Cache keys include the family version and `valid_scope_facts` rejects the prior version (`facts.py:891`). Schema, rule IDs and reason vocabulary stay fixed. The existing protocol entries include `"no-binding-fact"` (`facts.py:356`) and `"run-tainted:unparsed-file"` (`:374`).
- In the module docstring, update the Python version at `facts.py:8` and the bindings description at `:27–51`. Both an unmatched callee span and a Python local withheld for `parse_hazard` have no entry.

### `tests/test_call_resolution_tier2_py.py` (modify)

- `test_unparsed_caller_withholds_local_proofs` — replace `test_file_wide_hazard_preserves_preexisting_untainted_proof`. Use a two-definition fixture with no writer, assert the exact off edge, candidate files and site ID, then both modes' equality to it. Assert `supported`, the actual per-mode module tables, an absent local span and empty `Decision.proven`. Cover a second-line cookie, benign Latin-1 and mixed tab- and space-indented separate function bodies. For the function-local case, nest `def helper()` inside an outer function in each of two files. Call `helper()` from a sibling inner function in the flagged file. Both nested declarations are name candidates and base selects the caller's helper by `t1.lexical`. Check that its callee span disappears from `scope_facts["bindings"]` and that both candidates survive. For clean UTF-8 assert the precise local declaration and `["t1.lexical"]`. Compare serialized default and explicit `name` graphs and Boundary IR for the flagged fixture. The CPython oracle runs the benign file via `runpy.run_path`, outside the extracted caller graph.
- In the same test, give a flagged file `from other import imported`, a local `def t()`, and `def run(callback): return t(), imported(), callback()`. Compute each callee span from the bytes of the return statement. In each mode require the `t` key to be absent, the `imported` record to equal `{"outcome":"import","binding":{"form":"from","module":"other","name":"imported"}}`, and the `callback` record to equal `{"outcome":"none","reason":"parameter"}`. Update the module docstring at `tests/test_call_resolution_tier2_py.py:15–16` to describe unconditional withholding in a flagged caller.
- `test_source_encoding_controls_local_taint_recovery` — update the existing UTF-7 assertions to the stronger rule in both modes, including the internal missing-proof reason. Retain its checked-in independent CPython result, tainted fixture, supported/flag assertions and UTF-8 positive. Add `test_evaluator_only_caller_keeps_local_proofs`. `svc.py` nests, inside `outer()`, `def helper()`, `def eval(value): return value`, `def annotated(x: eval('1')): return x` and `def inner(): return helper()`. `other.py` nests a second `helper` inside `outer2()`. Assert `module_bindings["unparsed"] is False` and `shutoff == ["evaluator"]`, then that `helper()` in `inner` resolves to the `svc.py` declaration with `["t1.lexical"]` in both modes. The `exec` fixture in `test_evaluator_exception_belongs_to_the_caller` cannot serve: its lookups are `none(dynamic-scope)`, so it proves no local call with or without a writer. Preserve existing package checks.
- `test_python_coding_cookie_hazard_matrix` — parameterize benign byte strings with the same ASCII identifiers. Assert the exact classifier value and the imports flag: `utf-7`, `latin-1`, `cp1252` and an unknown cookie → `coding`; BOM + UTF-8 → `bom-and-coding`; `UTF_8`, `utf8`, `us_ascii`, `ascii`, no cookie, and UTF-8 BOM alone → `None`. Observe the production normalizer's `utf-8-*` handling directly. Use executable controls only for valid CPython sources.
- `test_unparsed_target_withholds_import_proofs` — separate `use.py` and `svc.py` with `OTHER` providing the second `t`; exercise named and namespace imports. Assert the flagged target's `PyFile.supported` is false, the incoming call equals its off edge, and imports reports `none(run-tainted:unparsed-file)` in this single-cause root. With clean UTF-8 require the exact target in `svc.py` and respectively `t2.import` or `t2.namespace`. Structural preserves the incoming off edge for both encodings. Use a test-only copy of the module run with the two shutoff maps empty to exercise the separate `export-not-found` target guard via `resolve_import`.
- `test_unparsed_caller_preserves_other_lexical_proofs_and_filters` — check a clean competing file's own ambiguous call still resolves to its own declaration in both modes. On a mixed-language root, require `t1.family` to discard a JS candidate and retain both same-family candidates in the flagged caller. Assert complete edge equality to off for a name-only singleton into the flagged target. Pin the package limit with a clean `pkg/__init__.py` defining `t` and `run(): return t()`, plus a second definition in `other.py`. A visible `pkg.t = other.t` in `evil.py` withholds the `imports` proof. When UTF-7 decoding exposes the same write inside a byte-level comment in flagged `evil.py`, require the exact package declaration and `["t1.lexical"]`. Record that CPython imports the writer and then `pkg.run()` calls `other.t`.

### `tests/test_call_resolution_engine.py` and `tests/fixtures/call_resolution/scope_facts_digests.json` (modify)

- `test_rule_and_reason_vocabularies` — update the Python version pin. Regenerate the scope-fact digests with the harness command below. Verify the JS object is identical. These are versioned fact digests. Boundary IR goldens and parser pins are outside this change.

### `docs/call-resolution.md`, `docs/interface-boundary-spec.md`, `docs/cli-reference.md`, `chunker/symbol_graph.py`, `chunker/boundary/adapter.py` and `CHANGELOG.md` (modify)

- Update the Python proof contract in the guide, spec, CLI reference and the `extract_symbol_graph` / `extract_boundary_ir` docstrings. Describe both modes, incoming calls, clean callers, and evaluator-only behavior. Supersede the unparsed-caller clause of R5-X1-4. Document that a write hidden in a flagged file escapes the package write check. At `docs/call-resolution.md:157` and `docs/interface-boundary-spec.md:416`, retain the history of version 46's package-path flag and describe version 47's omitted local spans.
- Add an unreleased fix entry for treesitter-chunker#812. Tell consumers which stored graphs to refresh and that Python scoped caches refill once. Keep the shipped 8.0.0 entry and historical measurement intact. Publish new per-root cost with its base and candidate revisions.

## Documentation impact

Scoped Python graphs can lose an asserted target or regain ambiguous candidates. The user-facing guide should distinguish the loss of a newly asserted lexical proof from an off-mode name match. Compare records by `call_site_id`. This correction needs no new API option, public schema field or release action.

## Dependencies & order

1. **Measure base first.** Use the eight frozen Python projections in `wave4-consiliency/measure-685/roots.py`: `spec`, `spec-src`, `Code-Index-MCP`, `cim-mcp2`, `pmcp`, `pmcp-src`, `chunker-only` and `chunker`. The last two are the package-only and repository-without-fixtures snapshots. Retain their original extraction roots and explicit Python filter. Do not add overlapping rows as if they represented distinct files.
2. The old 85-file count combines evaluator and unparsed non-package file observations. Its zero *forgone gains* measures treesitter-chunker#808, not the cost of removing existing proofs. Build the base inventory below, including already-resolved `t1.lexical` rows and ambiguous rows previously narrowed by that rule. Inspect any such site before changing code.
3. Implement the local producer rule, adjust the focused tests and bump the Python pin together. Regenerate digests, measure candidate on the same input hashes, then write the consumer notes using the actual losses. A missing root or unverified delta is an incomplete measurement.
4. [executive] Run the corpus jobs when project-wide admission and headroom are available on the measurement host or CI with the frozen roots mounted. One process and one root/mode at a time. Record owner, host, command, revision, PID/job, exit status and log. Apply the shared-compute admission and interruption rules. The root comparison was deferred in this planning session.

## Verification

**Reference measurement.** From the repository root, set `E` and `D` as in Research summary. Save the following listing as `$D/cost.py`, outside the checkout. Run the same listing with `base` before editing and `candidate` afterwards. It instruments the real graph entry point to capture the published per-file facts and compares complete call rows. Historical manifests verify the input bytes only.

```python
import collections, gzip, hashlib, json, os, resource, runpy, sys, time
from pathlib import Path
from unittest.mock import patch
from chunker import symbol_graph as sg

phase, label, mode = sys.argv[1:]
assert phase in ("base", "candidate") and mode in ("imports", "structural")
assert Path(sg.__file__).resolve().is_relative_to(Path.cwd().resolve())
out, evidence = Path(os.environ["D"]), Path(os.environ["E"])
runs = runpy.run_path(str(evidence / "wave4-consiliency/measure-685/roots.py"))["runs"]
root, = [p for lang, name, p in runs if lang == "python" and name == label]
files = sg.collect_source_files(root, "python")
h = hashlib.sha256()
for p in sorted(files):
    h.update(p.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
meta = evidence / "wave5-closeout/X1-r4/measure" / f"python-{label}.main.json"
assert files and h.hexdigest() == json.loads(meta.read_text())["snapshot"]
def call_rows(graph):
    assert not graph["errors"]
    edges = [r for r in graph["relationships"] if r["type"] == "calls"]
    rows = {r["call_site_id"]: r for r in edges}
    assert len(rows) == len(edges)
    return rows

name_archive = out / f"base-{label}-name.json.gz"
if phase == "base" and mode == "imports":
    name = sg.extract_symbol_graph(root, "python", call_resolution="name", fail_fast=True)
    classes = {k: [v["language"], v["kind"]] for k, v in name["symbol_lookup"].items()}
    with gzip.open(name_archive, "wt", compresslevel=1) as stream:
        json.dump([call_rows(name), classes], stream)
    del name, classes

def census(tag, paths):
    path = out / f"{phase}-{label}-{tag}.json"
    path.write_text(json.dumps(sorted(paths)))
    if phase == "candidate":
        assert path.read_bytes() == (out / f"base-{label}-{tag}.json").read_bytes(), tag

def load_census(tag):
    return set(json.loads((out / f"{phase}-{label}-{tag}.json").read_text()))

flagged = load_census("imports-flagged") if mode == "structural" else set()
imports_unsupported = load_census("imports-unsupported") if mode == "structural" else set()
unsupported = set()
extract = sg.extract_symbol_facts_for_file
def observe(file_path, *args, **kwargs):
    item = extract(file_path, *args, **kwargs)
    scope = item["scope_facts"]
    path = item["path"]
    if not scope["supported"]:
        unsupported.add(path)
    elif scope["module_bindings"].get("unparsed") is True:
        flagged.add(path)
    elif path in imports_unsupported:
        # Tier 2 failed, but structural has facts. Use the same source and parse copy as facts.py.
        from chunker.call_resolution.py_modules import parse_hazard
        from chunker.core import _lone_cr_parse_copy
        from chunker.parser import get_parser
        source = file_path.read_bytes().decode("utf-8", errors="replace").encode("utf-8")
        copy = _lone_cr_parse_copy(source, "python")
        tree = get_parser("python").parse(source if copy is None else copy)
        if parse_hazard(source, tree.root_node) is not None:
            flagged.add(path)
    return item

start = time.monotonic()
with patch.object(sg, "extract_symbol_facts_for_file", observe):
    graph = sg.extract_symbol_graph(root, "python", call_resolution=mode, fail_fast=True)
elapsed = time.monotonic() - start
flagged -= unsupported
census(f"{mode}-unsupported", unsupported)
census(f"{mode}-flagged", flagged)
rows = call_rows(graph)
del graph
def lexical(r):
    return "t1.lexical" in r["provenance"].get("call_rules", [])
at_risk = [r for r in rows.values() if r["file"] in flagged and lexical(r)]
print(label, mode, "files/flagged/unsupported/sites", len(files), len(flagged), len(unsupported), len(rows),
      "flagged lexical by resolution", dict(collections.Counter(r["resolution"] for r in at_risk)),
      "seconds/peak-KiB", round(elapsed, 2), resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
archive = out / f"base-{label}-{mode}.json.gz"
if phase == "base":
    with gzip.open(archive, "wt", compresslevel=1) as stream:
        json.dump(rows, stream)
else:
    with gzip.open(archive, "rt") as stream:
        old = json.load(stream)
    with gzip.open(name_archive, "rt") as stream:
        names, classes = json.load(stream)
    assert names.keys() == old.keys() == rows.keys() and not at_risk
    def without_local(row):
        candidates = row["candidates"]
        assert row["resolution"] == "ambiguous" and len(candidates) >= 2
        if any(k not in classes for k in candidates):
            return row
        family = [k for k in candidates if classes[k][0] == "python"]
        noncallable = {"interface", "type", "enum", "module", "struct", "trait"}
        kept = [k for k in family if classes[k][1] not in noncallable]
        if len(kept) < 2 or kept == candidates:
            return row
        rules = []
        if family != candidates:
            rules.append("t1.family")
        if kept != family:
            rules.append("t1.kind")
        return {**row, "candidates": kept, "to": row["reference"], "is_internal": False,
                "provenance": {**row["provenance"], "call_resolution": mode, "call_rules": rules}}

    changes = []
    for site, before in old.items():
        after = rows[site]
        expected = without_local(names[site]) if before["file"] in flagged and lexical(before) else before
        assert after == expected, (site, expected, after)
        if before != after:
            changes.append([site, before, after])
    (out / f"delta-{label}-{mode}.json").write_text(json.dumps(changes))
    print("changed rows by prior resolution", dict(collections.Counter(b["resolution"] for _, b, _ in changes)))
```

Use these commands **inside the admitted job**, from the checkout for the named revision. Run `measure base` first and `measure candidate` after the fix. Base imports also saves the name rows and symbol classifications once per root. Elapsed time covers scoped extraction, and peak RSS covers the process. Retain each mode's unsupported and flagged paths, counts by prior resolution, and complete changed rows, including ambiguous rows that only lose lexical provenance.

```bash
: "${E:?private evidence root with the eight frozen reference roots; the executive supplies it}"
export E D="${D:-$(mktemp -d)}" TMPDIR="${TMPDIR:?}"  # reuse the printed $D for base and candidate; echo "$D"
export PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
awk '/^```python$/{copy=1;next} /^```$/{copy=0} copy' plans/detailed-unparsed-tier1-withholding-812.md > "$D/cost.py"
measure() {
  for label in spec spec-src Code-Index-MCP cim-mcp2 pmcp pmcp-src chunker-only chunker; do
    for mode in imports structural; do
      .venv/bin/python -B "$D/cost.py" "$1" "$label" "$mode" > "$D/$1-$label-$mode.log" 2>&1 || return 1
    done
  done
}
```

**Implementation checks.** Run serially in the locked Python 3.14 environment after checking headroom. Regenerate only the scope-fact digests. For Black set `BLACK_NUM_WORKERS=1`. The following shell function is the effective `automation.suite_command` (invoke `verify_812`).

```bash
.venv/bin/python -B -m tests.call_resolution_harness --write-scope-fact-digests
locked_py="$PWD/.venv/bin/python"
pcheck() {
  ( cd "$1" && shift && PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 "$locked_py" -B -m pytest -n 0 -p no:cacheprovider -q "$@" )
}
verify_812() (
  set -eu
  export PYTHONDONTWRITEBYTECODE=1 BLACK_NUM_WORKERS=1
  for suite in tier2_py tier1_py nested failure_modes surface; do
    pcheck "$PWD" "tests/test_call_resolution_${suite}.py"
  done
  pcheck "$PWD" tests/test_call_resolution_engine.py -k 'rule_and_reason_vocabularies or scope_fact_digests_are_pinned_per_family'
  pcheck "$PWD" tests/test_call_resolution_cache.py -k 'off_mode_payload_and_key or on_mode_payload_names or malformed_on_mode'
  "$locked_py" -B - <<'PY'
import json, subprocess
from pathlib import Path
from chunker.call_resolution.facts import unsupported_scope_facts, valid_scope_facts
p = "tests/fixtures/call_resolution/scope_facts_digests.json"
base = json.loads(subprocess.check_output(["git", "show", "6d169ec5:" + p]))
assert json.loads(Path(p).read_text())["js"] == base["js"]
record = unsupported_scope_facts("python")
assert record["version"] == "47" and valid_scope_facts(record, "python")
assert not valid_scope_facts({**record, "version": "46"}, "python")
PY
  .venv/bin/ruff check chunker/call_resolution/{facts,py_scope}.py chunker/{symbol_graph,boundary/adapter}.py tests/test_call_resolution_{engine,tier2_py}.py
  .venv/bin/black --check chunker/call_resolution/{facts,py_scope}.py chunker/{symbol_graph,boundary/adapter}.py tests/test_call_resolution_{engine,tier2_py}.py
  "$locked_py" -B scripts/mypy_gate.py
)
```

**Discriminating mutations.** Set `mutation_root` to the absolute path of a scratch copy of the candidate package, tests, fixtures and required project files. Define `locked_py` and `pcheck` above from the locked checkout. After a green baseline in the copy, make each edit separately and run `pcheck "$mutation_root" "tests/test_call_resolution_tier2_py.py::<test name>"` for the named test (use the engine file for the version mutation and the nested command below for the evaluator mutation). Require the named assertion to fail, then restore the scratch copy.

| Mutation | Named assertion that must fail |
| --- | --- |
| Skip filtering in the structural return or in the imports unparsed branch, one mode at a time. | `test_unparsed_caller_withholds_local_proofs` observes a retained local span and the wrong proven set for that mode. |
| Filter only module-level definitions, or only UTF-7 cookies. | The function-local or non-encoding case of `test_unparsed_caller_withholds_local_proofs` still has a proof. The benign Latin-1 case still resolves with an encoding-specific shortcut. |
| Clear the entire bindings map for a flagged caller. | `test_unparsed_caller_withholds_local_proofs` loses the required import and parameter records in the three-call fixture. |
| Apply the local veto to all files when Tier 2 reports an unparsed module, or skip filtering candidates whenever proof is empty. | `test_unparsed_caller_preserves_other_lexical_proofs_and_filters` loses the clean local target or keeps the JS candidate. |
| Admit an unparsed target in `_attribute` despite `PyFile.supported=False`. Independently remove its `unparsed-file` cause from the run builder. | `test_unparsed_target_withholds_import_proofs` catches target resolution in the isolated guard check or the wrong reason on the normal public path. |
| Treat evaluator-only as unparsed, or discard every cookie including UTF-8. | `test_evaluator_only_caller_keeps_local_proofs` (its `imports` edge) or the clean positive in `test_unparsed_caller_withholds_local_proofs` fails. |
| Remove only the evaluator-only cleanup of `nested_name`. | `pcheck "$mutation_root" tests/test_call_resolution_nested.py::test_withhold -k annotated` fails the shadowed-`eval` fixture's imports/name edge-equality assertion. |
| Restore Python version 46 without changing the fix. | `test_rule_and_reason_vocabularies` and `test_scope_fact_digests_are_pinned_per_family` fail. |

Exercise the measurement listing on the small three-call fixture above with a second `t` in `other.py` and its own frozen manifest. From a valid candidate comparison, append an unknown candidate to the changed row immediately before the equality assertion, then separately replace its `to` value. Both must fail at that site in each mode. Separately change only the flagged file's outer structural support to false. Its structural unsupported census must fail while imports still passes.

## Acceptance criteria

- [ ] `verify_812` proves withholding for untainted and tainted callers in both scoped modes, clean same-file positives, and CPython 3.14 runtime expectations.
- [ ] `verify_812` proves cookie classification, independent target rejection, retained import and parameter facts, permitted filter-only narrowing and the documented clean-package limit. The nested evaluator control passes. Each deliberate mutation and measurement corruption fails its named check.
- [ ] `verify_812` passes cache, vocabulary, digest, off-mode identity, formatting, lint and type checks. Only Python scoped facts advance. No Boundary IR golden regeneration is needed.
- [ ] `measure base` and `measure candidate` exit zero on all eight checksum-matched roots. Attach the 16 scoped comparisons with both revisions. Each mode preserves its supported/unsupported census. For every prior lexical row in a caller flagged for that mode, the candidate matches the complete independently filtered base name row. Every other row equals its base scoped row. Record observed loss, including zero, and explain every changed site before publishing counts.

## Owner decisions

Adopt unconditional withholding for a flagged caller in the two experimental scoped modes. This supersedes the unparsed-caller portion of R5-X1-4 and can remove valid edges in benign files such as a Latin-1 module. The alternative retains the old conditional taint check, preserving those resolutions and the demonstrated incorrect target. The default for this plan is unconditional withholding. The eight-root comparison quantifies its cost.

For a flagged file hiding a write to a clean package initializer or a clean caller that mentions `__path__`, the default is **leave and document, pinned by a test**. This follows R5-X1-4's treatment of an evaluator elsewhere. The clean package can still resolve `t()` to its own declaration even when CPython calls `other.t`. The alternative is for `py_modules.tier1_reason` to return `run-tainted:unparsed-file` for a `keep_local_taints` caller whenever that cause applies to it. A flagged production file would then withhold package-local `imports` proofs across the root, including valid ones. Structural would still resolve the clean caller. Choosing the alternative would require measuring those clean-caller losses separately on all eight roots.
