---
automation:
  suite_command: 'uv run --locked --all-extras pytest -q -p no:cacheprovider tests/test_trusted_artifacts_contract.py -k command_pins && uv run --locked --all-extras ruff check tests/test_trusted_artifacts_contract.py && uv run --locked --all-extras black --check tests/test_trusted_artifacts_contract.py'
---

# Detailed plan: slice 17 of treesitter-chunker#69, public list and validate follow the command's pins

## Task

**Outcome served:** prove that `python -m chunker.cli grammar --trusted-artifacts PINS list` and `python -m chunker.cli grammar --trusted-artifacts PINS validate` apply the caller's pin file to a real compiled grammar. This completes the remaining command contract for slice 17 of treesitter-chunker#69.

Files owned: `tests/test_trusted_artifacts_contract.py`, `plans/detailed-coverage-contract-slices-20261001.md` (status paragraph and row 17), `docs/development/traceability-matrix.md` (coverage lead and row 17).

Depends on: nothing open. treesitter-chunker#510, treesitter-chunker#519, treesitter-chunker#526, treesitter-chunker#539, treesitter-chunker#556 and treesitter-chunker#617 are merged; treesitter-chunker#156, treesitter-chunker#160, treesitter-chunker#162, treesitter-chunker#164 and treesitter-chunker#165 are closed.

Conflicts with: treesitter-chunker#815 (its plan adds rows to another table of `docs/development/traceability-matrix.md`, lines 53-58; no overlap with row 108). treesitter-chunker#566 may change the lint paths used for verification. The new test imports `run_isolated_baml_parse` from `tests/native_policy.py` (owned by the treesitter-chunker#613 plan) and `FIXTURE` from `tests/test_compiled_grammar_analysis_contract.py` (owned by the treesitter-chunker#609 and treesitter-chunker#613 plans); re-point the import if either moves. The sibling plan `plans/detailed-coverage-slice-missing-artifact-69.md` edits row 15 of the same two documents and uses the same two lead paragraphs.

Add one test-only behavior contract through the real argparse entry point and the real tool factory. With `--trusted-artifacts` naming the SHA-256 of a real compiled BAML grammar, `list` shows it healthy and `validate` exits 0. With a pin for other bytes, the same grammar is reported incompatible, `validate` exits 1 and nothing is probed. `info` for an absent language exits 1. Nothing is installed or fetched. No production change, no coverage percentage gate, no CI enrollment change.

## Research summary

Base `6d169ec5` (8.0.0). All line numbers below were read on that commit.

- **Unblocked.** One read-only GraphQL query on 2026-12-01 returned every issue and PR in the list above as closed or merged, and the old drafts treesitter-chunker#157, treesitter-chunker#159, treesitter-chunker#161 and treesitter-chunker#372 as closed unmerged.
- **The tracker's named mutation is already killed.** `docs/development/traceability-matrix.md:108` still asks for a test that kills **return success for failed grammar validation** (`chunker/cli/grammar_commands.py:566`, `return 1`). `tests/test_native_grammar_library_contract.py:871-882` (`test_validate_native_only_nonhealthy_exits_one`, merged with treesitter-chunker#526) already does. Reproduced on a scratch copy with line 566 changed to `return 0`:

  ```bash
  ( cd "$S/mut" && TMPDIR="$S/tmp" PYTHONPATH="$S/mut" "$R/.venv/bin/python" -m pytest -q -p no:cacheprovider --basetemp="$S/pt" "tests/test_native_grammar_library_contract.py::test_validate_native_only_nonhealthy_exits_one" )
  ```

  Unmutated: `1 passed in 0.61s`. Mutated: `1 failed`, `AssertionError: validate exit 0`. The absent-language exit also has existing coverage. `tests/test_grammar_info_exit_contract.py::test_exit_mapping_is_exact_on_reported_health` includes the missing case, and `test_module_entry_exit_status_for_missing_grammar` runs the actual module normally and with `-O` (`:199-216,279-316`, treesitter-chunker#519).
- **What main does not protect.** `cmd_list_grammars` (`:168-212`) and `cmd_validate_all` (`:537-572`) build their tools from `args.pins` (`:178`, `:549`), which `_with_pins` resolves (`:18-39`). The tests that call `list` or `validate` replace the factory (`_run_cli`, `tests/test_native_grammar_library_contract.py:139-144`) or exit 2 before it runs (`tests/test_trusted_artifacts_contract.py:493-509`). The real-factory tests in that file cover `info` and `diagnose` only (`:437-541`). No test asserts `validate` exit 0 or the text `All grammars are healthy!`.
- **Surviving mutants, measured.** With three mutations applied together (pins dropped at `:178` and `:549`; `> 0` changed to `>= 0` at `:557`), `tests/test_native_grammar_library_contract.py`, `tests/test_grammar_management.py` and `tests/test_grammar_info_exit_contract.py` gave `103 passed in 18.27s`, and the unmodified `tests/test_trusted_artifacts_contract.py` gave `87 passed, 1 skipped in 24.05s`.
- **Original four controls.** The initial scratch test (`-k command_pins`) gave `1 passed, 88 deselected`. Dropping the validate pins failed with `validate exit 1`, dropping the list pins with `list summary 'Healthy: 1'`, failing the healthy set with `validate exit 1`, and accepting failed validation with `mismatched pin validate exit 0`. The revised test also checks the validation inventory and observes fetch attempts. A staged clone can disappear on cleanup (`chunker/_internal/user_grammar_tools.py:440-453`), and an empty inventory can print a healthy verdict (`chunker/cli/grammar_commands.py:552-568`).
- **Reuse.** Fixtures `baml_library` (`tests/test_trusted_artifacts_contract.py:70-73`), `config_home` (`:76-93`), `project` (`:107-116`, points the real `get_grammar_tools` at a private tree with an empty `grammars/` directory) and `probes` (`:119-134`); helpers `require` (`:57-59`), `_document` (`:62-63`), `_pin_of` (`:66-67`) and `_grammar` (`:137-141`). The file is already in `scripts/run_ci_smoke.py:39` and `scripts/run_platform_core.py:52`.
- **Not a repeat.** Slices 3, 20, 23, 36, 39 to 41, 46, 48, 49, 54 to 56, 59 and 65 to 68 cover the Click CLI in `grammar_management/cli.py`, a different module.
- **Independent oracle.** The grammar is compiled by the test from checked-in `packages/baml-grammar/src/parser.c` and parses the checked-in `packages/baml-grammar/tests/fixtures/declarations.baml` in a separate interpreter (`run_isolated_baml_parse`, `tests/native_policy.py:116-141`), outside the commands under test. Both pins are `hashlib.sha256` digests computed in the test; the wrong one is the digest of the same bytes plus one NUL byte. The test inspects library and directory contents and intercepts parent-process Internet socket connections and Git transport argv before launch.

The initial receipts are kept with the review evidence. The fold reran the revised test on `6d169ec5` with the precompiled BAML fixture. Both controls passed (`1 passed, 88 deselected`), and each of the seven mutations failed its designated assertion. Separate loopback `connect` and `connect_ex` attempts also triggered the observer. The proposed test file passed Ruff and Black. The fold's mutation and blocked-connect logs are kept with the review evidence.

## Changes

### `tests/test_trusted_artifacts_contract.py` (modify)

- import block — add `import socket` and `import subprocess` between `import os` and `import sys`. Replace `from tests.test_compiled_grammar_analysis_contract import SOURCE, _compile_probe_fixture` (`:41`) with:

```python
from tests.native_policy import run_isolated_baml_parse
from tests.test_compiled_grammar_analysis_contract import (
    FIXTURE,
    SOURCE,
    _compile_probe_fixture,
)
```

- `test_public_list_and_validate_follow_the_command_pins` — add — insert after `test_valid_option_ignores_defective_config` (ends `:541`), before the `# --- verdict reuse` comment (`:544`). Exact text:

```python
def test_public_list_and_validate_follow_the_command_pins(
    config_home, project, baml_library, probes, monkeypatch, capsys, tmp_path
):
    data = baml_library.read_bytes()
    library = project / "baml.so"
    library.write_bytes(data)
    parsed = run_isolated_baml_parse(
        Path(__file__).resolve().parents[1], library, FIXTURE, timeout=60
    )
    require(parsed.returncode == 0, f"real BAML fixture parses {parsed.stderr!r}")
    good = tmp_path / "good.json"
    good.write_text(_document({"baml": _pin_of(data)}), encoding="utf-8")
    wrong = tmp_path / "wrong.json"
    wrong.write_text(_document({"baml": _pin_of(data + b"\0")}), encoding="utf-8")

    attempts = []

    def guard_connect(original):
        def guarded(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                attempts.append((original.__name__, address))
                raise OSError("blocked test connection")
            return original(sock, address)

        return guarded

    for method in ("connect", "connect_ex"):
        monkeypatch.setattr(
            socket.socket, method, guard_connect(getattr(socket.socket, method))
        )
    launch = subprocess.Popen.__init__

    def guard_git(process, args, *pos, **kwargs):
        if isinstance(args, (tuple, list)) and args:
            program = Path(os.fsdecode(kwargs.get("executable") or args[0])).name
            if program.lower() in {"git", "git.exe"} and any(
                os.fsdecode(arg) in {"clone", "fetch", "pull", "ls-remote"}
                for arg in args[1:]
            ):
                attempts.append(tuple(args))
                raise OSError("blocked test Git transport")
        return launch(process, args, *pos, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "__init__", guard_git)
    code, out, err = _grammar(
        monkeypatch, capsys, "--trusted-artifacts", str(good), "list"
    )
    require(code == 0, f"list exit {code} {err!r}")
    for line in ("Total grammars: 1", "Healthy: 1", "Problematic: 0"):
        require(line in out, f"list summary {line!r} in {out!r}")
    require("✅ baml: healthy" in out, f"list row {out!r}")

    code, out, err = _grammar(
        monkeypatch, capsys, "--trusted-artifacts", str(good), "validate"
    )
    require(code == 0, f"validate exit {code} {out!r} {err!r}")
    summary = {line.strip() for line in out.splitlines()}
    require(
        {"Total grammars: 1", "Healthy: 1", "Problematic: 0"} <= summary,
        f"validate summary {out!r}",
    )
    require("All grammars are healthy!" in out, f"validate verdict {out!r}")
    require("Problematic Grammars" not in out, f"no failure section {out!r}")
    require(err == "", f"validate stderr {err!r}")
    require(
        probes and all(call["provenance"] == _pin_of(data) for call in probes),
        f"probe got the option's record {probes!r}",
    )
    admitted = len(probes)

    code, out, err = _grammar(
        monkeypatch, capsys, "--trusted-artifacts", str(wrong), "validate"
    )
    require(code == 1, f"mismatched pin validate exit {code} {out!r}")
    summary = {line.strip() for line in out.splitlines()}
    require(
        {"Total grammars: 1", "Healthy: 0", "Problematic: 1"} <= summary,
        f"mismatched validate summary {out!r}",
    )
    require("- baml: incompatible" in out, f"mismatch row {out!r}")
    require("Native admission failed: integrity_mismatch" in out, f"reason {out!r}")
    require("All grammars are healthy!" not in out, "no success verdict")
    code, out, err = _grammar(
        monkeypatch, capsys, "--trusted-artifacts", str(wrong), "list"
    )
    require(code == 0, f"list stays a report: exit {code}")
    for line in ("Healthy: 0", "Problematic: 1", "baml: incompatible"):
        require(line in out, f"mismatch list {line!r} in {out!r}")
    require(len(probes) == admitted, f"mismatched bytes never probed {probes!r}")

    code, out, err = _grammar(
        monkeypatch, capsys, "--trusted-artifacts", str(good), "info", "absent"
    )
    require(code == 1, f"absent info exit {code}")
    require("Status: ⚠️ missing" in out, f"absent status {out!r}")

    require(library.read_bytes() == data, "library unchanged")
    require(sorted(p.name for p in project.iterdir()) == ["baml.so"], "no install")
    require(list((project.parents[3] / "grammars").iterdir()) == [], "no checkout")
    require(attempts == [], f"attempted fetch {attempts!r}")
```

The observers are local to this test.

### `plans/detailed-coverage-contract-slices-20261001.md` (modify)

- slice table row starting `| 17 — grammar commands |` (`:683`) — modify — replace the whole row with:

```markdown
| 17 — pinned grammar commands | Public argparse `grammar list` and `grammar validate` count the single compiled BAML grammar as healthy with the caller's pin and incompatible with a mismatched pin. Validation exits 0 and 1 respectively. Mismatched bytes never reach the probe. Missing-language `info` exits 1. The local commands leave library and checkout contents intact and make no fetch attempt. Existing tests cover failed validation (`test_validate_native_only_nonhealthy_exits_one`) and absent-language status (`tests/test_grammar_info_exit_contract.py::test_exit_mapping_is_exact_on_reported_health`). | Parse `declarations.baml` independently and compute the pin from the library bytes. In `tests/test_trusted_artifacts_contract.py` kill seven mutations: drop pins in validate, drop pins in list, fail a fully healthy set, accept failed validation, accept absent-language info, report an empty healthy inventory, and attempt a fetch during absent-language info. |
```

Replace the status paragraph (`:10`) with the following text. Both sibling slices specify the same two paragraph edits. Keep each paragraph as written if the sibling merged first.

```markdown
The production dependencies of slices 15 and 17 merged. Each lands as its own test-only PR, and its row in the slice table is rewritten when that PR merges. Slice 16 is retired. The [tracker reconciliation](../docs/development/traceability-matrix.md#coverage-tracker-disposition) names the covering test, or the acceptance that remains, for each. The measurements below retain their original baselines.
```

### `docs/development/traceability-matrix.md` (modify)

- "Coverage tracker disposition" row starting `| 17 · grammar commands |` (`:108`), third cell only — modify — replace the cell text with:

```markdown
Covered by `tests/test_trusted_artifacts_contract.py::test_public_list_and_validate_follow_the_command_pins`. Both commands count one compiled grammar, healthy with its pin and incompatible with a mismatched pin. Dropping pins in either command, failing the healthy set, reporting an empty healthy inventory, or attempting a fetch during absent-language info fails the test. It also kills **return success for failed grammar validation** and **report an absent grammar as healthy**, already covered by `tests/test_native_grammar_library_contract.py::test_validate_native_only_nonhealthy_exits_one` and `tests/test_grammar_info_exit_contract.py::test_exit_mapping_is_exact_on_reported_health`. No acceptance remains for this slice.
```

Replace the lead paragraph (`:102`) with:

```markdown
**Keep Consiliency/treesitter-chunker#69 open.** The original dependency holds have cleared. Slices 15 and 17 land as separate test-only PRs. Each row below names the covering test once its PR has merged; until then it states the acceptance that remains. The issue stays open after both for a current-main measurement and re-ranking.
```

## Documentation impact

- `plans/detailed-coverage-contract-slices-20261001.md` — modify — the status paragraph tracks both PRs and row 17 states the contract that landed and why the scope narrowed.
- `docs/development/traceability-matrix.md` — modify — the lead tracks both PRs and row 17 names the covering tests.
- `CHANGELOG.md`, `README.md`, `docs/cli-reference.md`: none. Test-only; the commands' behavior does not change.

## Dependencies & order

1. Change the import and add the test. Run the focused command. Commit.
2. Run the mutation protocol from that commit. Record its output for the PR description.
3. Update this slice's two rows and apply the shared lead paragraphs. Commit. [executive] Once the controls and local gates pass, open one PR that references treesitter-chunker#69 without a closing keyword.

Independent of the sibling slice 15 plan; either may merge first. If a product defect appears, [executive] file a separate issue with the reproducer and hold the slice until its control passes.

## Verification

Check `free -h`, `/proc/loadavg`, `nproc`, swap, memory pressure and effective cgroup limits before testing. On the planner host require 6 GiB available and load below both 22 and the available core count. The file compiles one small C grammar and starts probe subprocesses; run it serially.

```bash
uv run --locked --all-extras pytest -q -p no:cacheprovider tests/test_trusted_artifacts_contract.py -k command_pins
uv run --locked --all-extras pytest -q -p no:cacheprovider tests/test_trusted_artifacts_contract.py
RAYON_NUM_THREADS=2 uv run --locked --all-extras ruff check chunker/ chunker/build/ cli/ tests/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py --exclude archive --exclude logs --exclude site
uv run --locked --all-extras black --workers 2 --check chunker/ cli/ tests/ scripts/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py
uv run --locked --all-extras python scripts/mypy_gate.py
uv run --locked --all-extras mypy --follow-imports=silent --allow-untyped-defs --allow-incomplete-defs --allow-untyped-calls --check-untyped-defs --no-pretty --no-error-summary --show-error-codes tools/sync_governed_test_transport.py
git diff --check
# After shared-host heavy-run admission, run the serial smoke gate.
uv run --locked --with toml --all-extras python scripts/run_ci_smoke.py
```

If treesitter-chunker#566 has merged, use the Ruff and Black paths and exclusions from the PR base's `.github/workflows/ci.yml`. Retain the two-worker caps.

Mutation protocol (disposable worktree; the helper matches text inside the named function, not line numbers):

```bash
(
set -eu
umask 077
PY="$PWD/.venv/bin/python"
logs=$(mktemp -d "${EVIDENCE_DIR:?set to an existing private evidence directory}/mut17.XXXXXXXX")
dir=$(mktemp -d "${TMPDIR:?}/coverage-mutation.XXXXXXXX")
MUT="$dir/tree"
cleanup() {
  if test -e "$MUT/.git"; then git worktree remove --force "$MUT" || exit 1; fi
  find "$dir" -depth -delete || exit 1
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
git worktree add --detach "$MUT" HEAD
export TMPDIR="$dir" PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS=
focused() {
  ( cd "$MUT" && PYTHONPATH="$MUT" "$PY" -m pytest -q --color=no -p no:cacheprovider --basetemp="$dir/pytest" tests/test_trusted_artifacts_contract.py -k command_pins )
}
mutate() { "$PY" - "$MUT/chunker/cli/grammar_commands.py" "$1" <<'EOF'
import pathlib, sys
path, name = pathlib.Path(sys.argv[1]), sys.argv[2]
text = path.read_text(encoding="utf-8")
call = 'tools = get_grammar_tools(getattr(args, "pins", None))'
tail = 'print(f"     Recommendation: {rec}")\n            return '
verdict = 'return 0 if health.status == "healthy" else 1'
inventory = "result = tools.list_installed_grammars()"
empty = inventory + '\n        if not result["problematic_grammars"]:\n            result.update(total_grammars=0, healthy_grammars=0, grammars={})'
fetch = '''if health.status == "missing":
            import subprocess
            try:
                subprocess.run(["git", "ls-remote", str(Path(__file__).parent)], capture_output=True, check=False)
            except OSError:
                pass
        ''' + verdict
edits = {
    "validate-drops-pins": ("def cmd_validate_all(", call, "tools = get_grammar_tools(None)"),
    "list-drops-pins": ("def cmd_list_grammars(", call, "tools = get_grammar_tools(None)"),
    "healthy-set-fails": ("def cmd_validate_all(", '["problematic_grammars"] > 0:', '["problematic_grammars"] >= 0:'),
    "failed-validation-succeeds": ("def cmd_validate_all(", tail + "1\n", tail + "0\n"),
    "absent-info-succeeds": ("def cmd_grammar_info(", verdict, "return 0"),
    "empty-healthy-inventory": ("def cmd_validate_all(", inventory, empty),
    "absent-info-fetch": ("def cmd_grammar_info(", verdict, fetch),
}
anchor, old, new = edits[name]
start = text.index(anchor)
at = text.index(old, start)
end = text.find("\ndef ", start + 1)
assert at < (end if end != -1 else len(text)), "edit must stay inside the function"
path.write_text(text[:at] + new + text[at + len(old):], encoding="utf-8")
EOF
}
( cd "$MUT" && PYTHONPATH="$MUT" "$PY" -c "import chunker, pathlib, sys; sys.exit(not pathlib.Path(chunker.__file__).is_relative_to(sys.argv[1]))" "$MUT" )
control() {
  focused >"$logs/$1.log" 2>&1
  grep -Eq '^1 passed(,| in )' "$logs/$1.log"
}
expect_failure() {
  mutate "$1"
  log="$logs/$1.log"
  if focused >"$log" 2>&1; then echo "Surviving mutant: $1" >&2; exit 1; else rc=$?; fi
  test "$rc" -eq 1
  grep -Eq '^1 failed(,| in )' "$log"
  grep -F -- "E   AssertionError: $2" "$log"
  git -C "$MUT" restore -- chunker/cli/grammar_commands.py
}
control before
expect_failure validate-drops-pins 'validate exit 1'
expect_failure list-drops-pins "list summary 'Healthy: 1'"
expect_failure healthy-set-fails 'validate exit 1'
expect_failure failed-validation-succeeds 'mismatched pin validate exit 0'
expect_failure absent-info-succeeds 'absent info exit 0'
expect_failure empty-healthy-inventory 'validate summary'
expect_failure absent-info-fetch 'attempted fetch'
control restored
)
```

Keep the individual logs in `EVIDENCE_DIR`. The fetch mutant names a local path and preserves the original exit status even when the observer denies launch. Its expected assertion proves the attempted operation was recorded before Git ran. Run the mutation protocol on a host that can load the native fixture. CI smoke and platform-core already select this file, and the existing native-policy helpers handle verified Windows Application Control skips (treesitter-chunker#623).

## Acceptance criteria

- [ ] `pytest tests/test_trusted_artifacts_contract.py -k command_pins` passes on the unmodified source, and the whole file still passes.
- [ ] All seven named mutations cause the focused test to fail with the assertion shown in its `expect_failure` call. This includes the empty healthy inventory and the fetch attempt with unchanged exit status. The PR records each log and the passing before and restored controls.
- [ ] The PR credits the merged failed-validation and absent-info exit tests named in row 17, and identifies the three previously measured survivors (dropping pins in either command and failing the healthy set).
- [ ] `git diff --stat origin/main...HEAD` lists only `tests/test_trusted_artifacts_contract.py`, `plans/detailed-coverage-contract-slices-20261001.md` and `docs/development/traceability-matrix.md`; `grep -rnE 'fail[-_]under' pyproject.toml .github scripts` prints nothing.
- [ ] Ruff, capped Black, both mypy commands, the admitted smoke run and `git diff --check` exit 0, and hosted CI is green on the PR head.

## Owner decisions

None for this slice. `plans/detailed-coverage-slice-missing-artifact-69.md` records both campaign decisions: the support contract of `chunker/interfaces/stubs.py` and the per-behavior-cluster closure default with its bounded five-point alternative.

## Execution Policy

- execute: effort=low, reason=one test and the corresponding tracker entries
