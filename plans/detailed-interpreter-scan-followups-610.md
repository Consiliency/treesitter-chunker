---
automation:
  suite_command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_release_hygiene_policy.py"
---

# Detailed plan: Close the workflow interpreter scan follow-ups (treesitter-chunker#610)

## Task

**Outcome served.** Report container and environment selectors, pin writes and ambiguous flow-style job attribution. The order check reports when a step names a Python command before a qualifying setup-python step. Moving release setup covers the two real early invocations. The owner selected YAML decoding followed by shell-word tokenization, redirection handling and an exact pin operand check.

Files owned: `tests/test_release_hygiene_policy.py` (standard-library imports and base lines 570–1195, including new tests before line 1196), `.github/workflows/release.yml` (`build-distributions`), `CONTRIBUTING.md` (base lines 96–129), `plans/phase-plan-v4-PY314.md` (current-policy pointer and two historical corrections at lines 174 and 177).

Depends on: None. Source base `6d169ec5` (8.0.0). The affected code, workflows and docs are identical on `origin/main` at `3d66d91c`.

Conflicts with: treesitter-chunker#536, treesitter-chunker#623 and treesitter-chunker#679 share the test module. treesitter-chunker#481, treesitter-chunker#566, treesitter-chunker#593, treesitter-chunker#594, treesitter-chunker#623, treesitter-chunker#643, treesitter-chunker#644, treesitter-chunker#654, treesitter-chunker#657, treesitter-chunker#666 and treesitter-chunker#678 edit other sections of `CONTRIBUTING.md`. treesitter-chunker#566 also edits `release-validation` in `release.yml`. Workflows edited by treesitter-chunker#536, treesitter-chunker#566, treesitter-chunker#570 part e, treesitter-chunker#644 and treesitter-chunker#666 must pass the scan. treesitter-chunker#670 shares no file.

## Research summary

All five items and the three comment nits in treesitter-chunker#610 reproduce on the source base. treesitter-chunker#599 removed the matrix floor exemption. Only the BAML `source` and `wheel` jobs are in `BELOW_FLOOR_ALLOWED` (`tests/test_release_hygiene_policy.py:491`).

```bash
.venv/bin/python -B - <<'PY'
import runpy
p = runpy.run_path("tests/test_release_hygiene_policy.py")
for line in ("docker run python:slim", "conda create -n x python=3.12", "py -m pytest",
             "sed -Ei 's|3.14|3.12|' .python-version", "cp .python-version backup"):
    print(line, p["_scan_text"](line))
flow = """name: flow
on: push
jobs: {other: {runs-on: ubuntu-latest, steps: [{run: echo hi}],
  env: {NOTE: python3.12}}, source: {runs-on: ubuntu-latest, steps: [{run: echo hi}]},
  wheel: {runs-on: ubuntu-latest, steps: [{run: echo hi}]}}
"""
print(p["_job_spans"](flow), p["_text_offenders"]({"baml-grammar-wheels.yml": flow}))
PY
```

On base the first four lines give `[]` and the copy gives `['write .python-version']`. The spans are `{'other': (2, 3), 'source': (3, 4), 'wheel': (4, 5)}` and the offenders are `[]`. The spans satisfy the existing disjointness test, yet `NOTE: python3.12` shares the exempt `source` key's line. The equivalent block mapping reports line 7 in `other`.

| Base probe | Result |
|---|---|
| Job with `container:` or `services:`, job without setup running `pip install -e .` and `python -m pytest` | No offender |
| `tox -e py312`, `nox -s tests-3.12`, `pyenv local/global 3.12`, `py.exe -m pytest`, `sed --in-place` on the pin | No offender |
| `mv .python-version pin.bak`, `ln -sf pin .python-version`, `dd if=pin of=.python-version` | Each reports a pin write. The last two lack a named mutation |
| Independent workflow survey below | `release.yml build-distributions 2` and `release.yml build-distributions 3`. These invoke Python at lines 118 and 144, before setup at line 166 |
| `M502-text-family-scope` (base line 942) | Rejected as unparseable YAML. The old anchor matches inside the six-space step at `ci.yml:109` before reaching the intended platform job |

Bash with a fresh `3.14` pin reproduced the final review's five wrong verdicts in the preceding plan (`39720a73fa645c774eaee4c770d87e2d83d8d79818aae8a7f7828cc7a16ada73`). The two commands targeting `.python-version)backup` changed only the sibling. The single-quoted YAML read left the pin intact. The fd-redirection sed and double-quoted YAML sed changed it to `3.12`. That prototype warned for all three unchanged pins and missed both writes. The independent replay below checks on-disk bytes and exact workflow diagnostics for those five cases, the earlier four writes and read-only sed, a longer name, a flow deduplication control and the BAML exemption. It also checks the assignment-prefixed sed, the carriage-return sibling and the flow copy with a matching YAML comment. The revised prototype passed all 16.

The following choices extend the existing plain-text policy in `tests/test_release_hygiene_policy.py:570`.

1. Check order for every job, including `uv run pytest` with literal `UV_PYTHON`. The diagnostic describes source text and order. A path such as `/usr/bin/python3` after setup can still choose a different interpreter.
2. Reject `container:` and `services:` outside the BAML exemptions, regardless of image name. Match container CLI names in text. The current workflows use micromamba for Graphviz (`ci.yml:298`), with no Python package spec.
3. Keep the conservative file-command source match. `cp .python-version backup` reads the pin, `mv .python-version pin.bak` removes it, and `cp -t` changes operand order. Document both source and destination and pin the harmless copy as its own mutation.
4. Require an unconditional setup that updates the environment and whose failure cannot be ignored. Resolve the shell at its most specific scope. The pinned action guards both PATH additions on its update flag. [Pinned action](https://github.com/actions/setup-python/blob/ece7cb06caefa5fff74198d8649806c4678c61a1/src/find-python.ts#L139-L161) · [GitHub shell defaults](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/set-default-values-for-jobs)

## Changes

### `tests/test_release_hygiene_policy.py`

Extend the base scan comment (lines 570–586) with the selector names, container keys, order rule and the two input sources described below. Keep all base ordinary selector entries. Rename `py -3.N` to `py launcher` and `PYENV_VERSION` to `pyenv`. Move the five existing pin-write entries verbatim into `_PHYSICAL_PIN_RULES` for non-run YAML text and comments. The resulting `_TEXT_RULES` has 13 entries, with these five new or revised entries.

```python
("py launcher", re.compile(r"(?i)(?<![\w.-])py(?:\.exe(?![\w.-])|[ \t]+\S)")),
("pyenv", re.compile(r"(?i)pyenv")),
("python= spec", re.compile(r"(?i)(?<![\w.-])python[ \t]*[=<>~!]=?[ \t]*\d")),
("tox/nox", re.compile(r"(?i)\b(?:tox|nox)")),
("docker/podman", re.compile(r"(?i)\b(?:docker|podman)\b")),
```

Keep `_scan_text` for ordinary selectors and named `_SHORT_P` exclusions. Match the launcher on both normalized text and text with just quotes removed to preserve Windows path separators. Keep normalization out of the shell lexer.

**Supported run commands.** Check `>` and `>>` output redirections, including numeric file descriptors and redirect-only commands, `tee` (including `-a`), direct `cp`, `mv`, `install` and `ln` with a separate source or destination word, `dd of=PATH`, and `sed` with an in-place option and a pin file operand. Accept bare command names, including concatenated quoted or escaped word fragments, in simple commands, pipelines, lists and parenthesized groups. Compare the final slash-delimited component of the decoded path word to `.python-version` by exact, case-sensitive equality. A trailing slash yields an empty component. In `dd` first remove the literal `of=` prefix. A source-only `cp` mention intentionally counts. Other command forms are outside the guarantee. Known limits include `eval`, nested shell strings, heredocs, shell line continuations, wrappers, non-POSIX shell syntax, variable indirection, globbing and command substitution building the path. The scanner performs no shell evaluation.

Use a single lexical scanner for all pin commands. Import the standard-library `shlex` module. The tested token grammar below distinguishes operator tokens from words that decode to identical strings. Match at the current cursor, retain the kind and starting decoded line, then advance by the full lexeme. In the `word` branch, decode the entire matched word with `lexer = shlex.shlex(raw, posix=True)`. Set `lexer.whitespace = ""`, `lexer.whitespace_split = True` and `lexer.commenters = ""`, then unpack exactly one token with `(word,) = lexer`. A bare `#` at a token boundary begins a shell comment. Count newlines in every lexeme. A malformed, unterminated word ends this lexical scan.

```python
_SHELL_TOKEN = re.compile(
    r"""(?P<space>[ \t]+)|(?P<comment>\#[^\n]*)"""
    r"""|(?P<redir>[0-9]*(?:>>|>&|<&|>|<))"""
    r"""|(?P<op>&&|\|\||[();|&\n])"""
    r"""|(?P<word>(?:[^ \t\n'"\\();|&<>]|\\[\s\S]|'[^']*'|"(?:\\[\s\S]|[^"\\])*")+)"""
)
```

- `_pin_lines(script)` receives the entire decoded scalar. Accumulate `(word, decoded_line)` pairs in the current command. Flush `_command_pin_lines(argv)` at an unquoted operator or the end of input. Reset the command at newlines, grouping parentheses, `;`, `&`, `&&`, `|` and `||`. Punctuation inside a quoted or escaped word remains data, including a standalone quoted `'>'`.
- A `redir` token, including its optional adjacent numeric descriptor, takes the next word as its target. Spaces may intervene. Test a `>`/`>>` target for the pin. Consume all four supported redirection families (input, output, append and descriptor duplication via `<&`/`>&`) before resuming the same argv. Neither the descriptor nor its target participates in command or option detection. While argv is empty, skip each remaining word whose raw spelling starts with an unquoted `[A-Za-z_][A-Za-z0-9_]*=`. Take the next word as the command name and retain later assignment-shaped words as arguments.
- For the five file commands, test separate argument words. For `dd` test only `of=` words. For `sed` implement `_sed_pin_lines(args)`. Recognize `-i[SUFFIX]`, including clusters with preceding no-argument flags drawn from `nErsuzb` (e.g. `-Ei`), and `--in-place[=SUFFIX]`. Treat `-e`/`-f`, including attached operands and short clusters, and `--expression`/`--file`, including `=VALUE`, as script options. Consume their argument. Stop option handling at `--`. Collect positionals while processing flags. If an explicit script was supplied, all positionals are files. Otherwise the first positional is the script. Return only pin file lines when in-place mode is active. This allows a flag after a quoted script or an intervening redirect. Read-only sed and literal flag text inside a script do not count.

Insert the following definitions between `_uv_interpreter_problems` and `_yaml_anchor_lines`.

```python
_PYTHON_COMMAND = re.compile(
    r"(?<![\w.-])(?:python3?|pip3?|pipx|pytest)(?:\.exe)?(?![\w.-])", re.I
)


def _python_step_problems(workflow: str, text: str) -> list[str]:
    """Report a run step that names a Python command before qualifying setup."""
    doc = yaml.safe_load(text) or {}
    workflow_shell = (doc.get("defaults") or {}).get("run", {}).get("shell", "")
    problems = []
    for name, job in (doc.get("jobs") or {}).items():
        job_shell = (job.get("defaults") or {}).get("run", {}).get("shell", workflow_shell)
        for number, step in enumerate(job.get("steps") or [], 1):
            if (
                str(step.get("uses", "")).startswith("actions/setup-python@")
                and "if" not in step
                and str(step.get("continue-on-error", False)).lower() == "false"
                and str((step.get("with") or {}).get("update-environment", True)).lower() == "true"
            ):
                break
            if "run" not in step:
                continue
            parts = (str(step["run"]), str(step.get("shell", job_shell)))
            if any(_PYTHON_COMMAND.search(s) for part in parts for s in (part, _normalize(part))):
                problems.append(
                    f"{workflow}: [{name}] step {number} names a Python command "
                    "before a qualifying setup-python step"
                )
    return problems
```

In the same block add `_container_problems(workflow, text)`. Iterate parsed jobs, skip exactly `(workflow, name, None) in BELOW_FLOOR_ALLOWED`, and emit `f"{workflow}: [{name}] {key}: runs a container image"` (an explanation may follow) for each present `container` or `services` key. Add `_flow_style_problems(workflow, text)`. Compose the YAML, return `[]` for a non-mapping root, inspect the root and its `jobs` mapping node, and emit `f"{workflow}: the workflow root and jobs: must be block-style mappings, one job key per line"` once if either is in flow style.

Retain the root from the existing `yaml.compose(text)` in `_text_offenders`. After the alias guard, `_run_parts(root, lines)` follows mapping keys `jobs → job → steps → step → run`, requiring a sequence of steps and a scalar value. Visit every scalar in both block and flow step mappings. Use its decoded `ScalarNode.value` once as shell input. Scan the decoded lines for ordinary selectors and merge pin hits from `_pin_lines(value)`. Attribute decoded hits to the parsed job. For literal block style (`|` with any chomping/indent indicator), decoded line `n` (zero-based) maps to `start_mark.line + 1 + n` (zero-based). For plain, single-quoted, double-quoted and folded scalars, use the marked source line where the scalar starts. Folding and escaped newlines can combine or introduce lines. Keep decoded labels keyed by (job, source line) and honor the whole-job BAML exemption.

Build per-line half-open column intervals from the scalar start and exclusive end marks. For `|`/`>` mask the body starting on the following line so a header comment is still scanned. An end mark at column zero leaves the next line intact. In the physical loop keep the existing canonical-value handling and job exemption. Scan only the complementary substrings after the accepted canonical prefix. Run `_scan_text` and the five base physical pin patterns on each such substring separately. Preserve same-line flow siblings, trailing YAML comments and text outside jobs. Never rescan the scalar's source spelling or join text across a masked interval. Merge the physical labels into the decoded labels by (job, source line) within each workflow. After both scans emit each distinct label once per key, in first-seen order, with the original source line.

In `_text_offenders` add the three results immediately after `_uv_interpreter_problems` (base line 772), before whole-job line exemptions. Replace `_TEXT_FIX` with guidance specific to each diagnostic. For order, require earlier qualifying setup. For flow, require block style. For uv, name effective `UV_PYTHON` or job setup. For container keys or text selectors, remove the offending key or spelling. For pin diagnostics, remove the named pin operation. Keep the comments/echo wording specific to ordinary text selectors. Keep BAML exemption guidance limited to a separate distribution testing its own minimum and the checks honoring that exemption.

In `TEXT_MUTATIONS["M502-text-family-scope"]` include `"    - name: Install dependencies\n      run: |\n"` in both the anchor and the end of the replacement. Comment that this selects the four-space `platform` step (`ci.yml:335`). Add the following 47 entries after `M502-text-sed-python-version`.

For a line mutation use `_insert_ci("          " + line + "\n")`. For a job mutation replace `"jobs:\n"` in `docs.yml` with the same header, then a job with `runs-on: ubuntu-latest`, `permissions.contents: read` and the listed job body. Windows jobs use `windows-latest`. The tables give the hand-authored substring oracle for `TEXT_MUTATION_CHECK`. Every mutation ID below takes the prefix `M502-text-`.

| Commit 1 oracle | Mutation IDs and edits |
|---|---|
| `] write .python-version:` | `sed-E-python-version`, `sed-in-place-python-version`, `sed-backup-python-version` run `sed FLAG 's\|3.14\|3.12\|' .python-version` with `-Ei`, `--in-place`, `--in-place=.bak` respectively |
| `] write .python-version:` | `grouped-pin-redirect` → `(echo 3.12 > .python-version)`, `grouped-pin-copy` → `(cp version .python-version)` |
| `docs.yml:20 [flow-pin] write .python-version:` | `flow-step-redirect` inserts job `flow-pin` using the job template below the `jobs:` header, with one step written exactly as `- {run: "echo 3.12 > .python-version"}` |
| `] write .python-version:` | `sed-script-before-in-place` → `sed -e 's\|3.14\|3.12\|' --in-place .python-version` |
| `] write .python-version:` | `sed-fd-before-flag` → `sed 2>/dev/null -i 's\|3.14\|3.12\|' .python-version` |
| `docs.yml:20 [quoted-pin] write .python-version:` | `yaml-double-quoted-sed` adds job `quoted-pin` with the one step `- run: "sed -e \"s\|3.14\|3.12\|\" --in-place .python-version"` |
| `] write .python-version:` | `ln-python-version` → `ln -sf pin .python-version`, `dd-python-version` → `dd if=pin of=.python-version`, `mv-python-version-away` → `mv .python-version pin.bak`, `cp-python-version-source` → `cp .python-version backup` |
| `] python= spec:` | `conda-python` → `conda create -n floor python=3.12`, `conda-python-spaced` → `conda install "python >= 3.12"` |
| `[platform] python= spec:` | `micromamba-create-args` inserts `"          python>=3.12\n"` after `"        create-args: >-\n"` in `ci.yml` |
| `] tox/nox:` | `tox-env` → `tox -e py312`, `toxenv` → `TOXENV=py312 make test`, `nox-session` → `nox -s tests-3.12` |
| `] pyenv:` | `pyenv-local` → `pyenv local 3.12`, `pyenv-global` → `pyenv global 3.12`, `pyenv-shell` → `pyenv shell 3.12` |
| `] py launcher:` | `py-bare` → `py -m pytest`, `py-exe-bare` → `py.exe -m pytest`, `py-script` → `py scripts/run_full_suite.py`, `py-exe-windows` → `C:\Tools\PY.EXE -V` |
| `] docker/podman:` | `docker-run` → `docker run python:3.12-slim python -V`, `podman-run` → `podman run ghcr.io/example/ci:1 pytest -q`, `docker-uses` adds job `image-step` with one `uses: docker://ghcr.io/example/ci:1` step |

For the order rows below the oracle is `docs.yml: [JOB] step N names`. Give each setup action `uses: actions/setup-python@v5` and `with.python-version: '3.14'`.

| Commit 2 order mutation | Job, step N | Steps or defaults |
|---|---|---|
| `python-without-setup` | `system-python`, 1 | Run `python -m pytest -q` |
| `python-before-setup` | `early-python`, 1 | Run `pip --version`, then setup |
| `shell-python` | `shell-python`, 1 | `shell: python` on `run: print(1)` |
| `default-shell-python` | `default-shell`, 1 | Job `defaults.run.shell: python`, then `run: print(1)` |
| `workflow-default-shell-python` | `workflow-shell`, 1 | Insert workflow `defaults.run.shell: python` before `jobs:`, then `run: print(1)` |
| `python3-after-checkout` | `system-python3`, 2 | `uses: actions/checkout@v4`, then `run: python3 -m unittest` |
| `pytest-without-setup` | `system-pytest`, 1 | Run `pytest -q` |
| `pipx-without-setup` | `system-pipx`, 1 | Run `pipx run build` |
| `pip3-without-setup` | `system-pip3`, 1 | Run `pip3 install build` |
| `conditional-setup` | `conditional-setup`, 2 | Setup with `if: ${{ false }}`, then `run: python -V` |
| `continued-setup` | `continued-setup`, 2 | Setup with `continue-on-error: true`, then `run: python -V` |
| `no-path-setup` | `no-path-setup`, 2 | Setup with `with.update-environment: false`, then `run: python -V` |
| `windows-python` | `windows-python`, 1 | Windows, run `C:\Tools\PYTHON.EXE -V` |
| `windows-pip` | `windows-pip`, 1 | Windows, run `PIP.EXE --version` |
| `split-python-command` | `split-python-command`, 1 | Run `py'th'on -V` |

Commit 2 also adds three structural mutations.

- `container-key` inserts job `boxed` with `container: ghcr.io/example/ci:1` and `run: echo hi`. Expect `docs.yml: [boxed] container:`.
- `services-key` inserts job `sidecar` with `services.worker.image: python:3.12` and `run: echo hi`. Expect `docs.yml: [sidecar] services:`.
- `flow-jobs` has tuple `("baml-grammar-wheels.yml", "jobs:\n", None)`. In `_apply` before the `M502-text-flow-include` branch replace the whole workflow with `_FLOW_JOBS`, the exact `flow` string in Research summary. Expect `baml-grammar-wheels.yml: the workflow root and jobs:`.

Add these 14 entries to `TEXT_NON_SELECTORS`, with the existing ten-space indent and final newline. Each must give an empty offender list.

| Case | Line | Case | Line |
|---|---|---|---|
| `script-option` | `uv run --locked python scripts/ci_gate.py --strict` | `mypy-option` | `uv run --locked mypy --version` |
| `pip-spec` | `python -m pip install 'tree-sitter>=0.26,<0.27'` | `python-variable` | `python="$(command -v python)"` |
| `read-python-version` | `cat .python-version` | `sed-other-file` | `sed -i s/a/b/ notes.txt` |
| `sed-read` | `sed -n '1p' .python-version` | `install-longer` | `install -m 644 new .python-versioned` |
| `mypy-exe` | `mypy.exe --version` | `ipython-package` | `python -m pip install ipython==9.0.0` |
| `opencv-python-package` | `python -m pip install opencv-python==4.11.0.86` | `sed-read-quoted-flag` | `sed -n '/ -i /p' .python-version` |
| `quoted-paren-basename` | `echo 3.12 > '.python-version)backup'` | `escaped-paren-basename` | `cp version .python-version\)backup` |

After `test_named_exclusions_do_not_hide_a_second_p`, add `TEXT_MUTATION_CHECK` with the 47 expected substrings above plus five existing IDs: `pyenv-version` → `] pyenv:`, `py-launcher` → `] py launcher:`, `family-scope` → `[platform] --python:`, `uv-job-without-interpreter` → `[lint] step 2 runs uv without`, `uv-step-without-interpreter` → `[audit-probe] step 3 runs uv without`. Parametrize `test_text_mutation_is_rejected_by_its_own_check(mutation)` over the sorted keys. Take `texts = _workflow_texts()`, `_apply(mutation, texts)`, then assert `any(TEXT_MUTATION_CHECK[mutation] in o for o in _text_offenders(texts))`. The existing rejection test also runs all 47 cases.

In group 1 add `test_run_pin_source_lines[case]` with the 20 source fixtures below. Make a six-line header: `name: policy`, `on: push`, `jobs:`, `  test:`, `    runs-on: ubuntu-latest`, `    steps:`. Indent each supplied source line by six more spaces and end the workflow with a newline. For `exempt-wheel` use job `wheel` in `baml-grammar-wheels.yml`. Use `policy.yml` for the others. Assert the **entire** offender list equals `[f"{workflow}:{n} [{job}] write .python-version: {source_lines[n-1].strip()}" for n in expected]`, including order and multiplicity.

| Fixture | Step source lines (Python literals, in order) | Expected one-based lines |
|---|---|---|
| `literal-assignment-direct-sed` | `["- run: LC_ALL=C sed -i 's\|3.14\|3.12\|' .python-version"]` | `[7]` |
| `yaml-escaped-carriage-return` | `[r'- run: "echo 3.12 > .python-version\rbackup"']` | `[]` |
| `same-line-yaml-comment` | `['- {run: "cp version .python-version"} # cp version .python-version']` | `[7]` |
| `single-quoted-read` | `["- run: 'sed -n ''/ -i /p'' .python-version'"]` | `[]` |
| `literal-body-line` | `['- run: \|-', '    echo ok', '    cp version .python-version']` | `[9]` |
| `folded-write` | `['- run: >-', '    cp version', '    .python-version']` | `[7]` |
| `multiline-plain` | `['- run: cp version', '    .python-version']` | `[7]` |
| `quoted-op-word` | `["- run: echo '>' .python-version"]` | `[]` |
| `escaped-op-word` | `['- run: echo \\> .python-version']` | `[]` |
| `command-boundaries` | `['- run: echo x && (cp version .python-version); echo ok']` | `[7]` |
| `argument-boundary` | `['- run: cp input output ; echo .python-version']` | `[]` |
| `fd-target-is-not-arg` | `['- run: cp version output 0<.python-version']` | `[]` |
| `sed-redirection-target` | `["- run: sed 2>'-i' -n '1p' .python-version"]` | `[]` |
| `sed-script-is-not-file` | `['- run: sed -i -e .python-version notes.txt']` | `[]` |
| `sed-positional-script` | `['- run: sed -i .python-version notes.txt']` | `[]` |
| `sed-after-double-dash` | `["- run: sed -n -e '1p' -- '-i' .python-version"]` | `[]` |
| `flow-once` | `['- {run: "(cp version .python-version)"}']` | `[7]` |
| `flow-sibling-comment` | `['- {run: "echo ok"} # cp version .python-version']` | `[7]` |
| `literal-header-comment` | `['- run: \| # cp version .python-version', '    echo ok']` | `[7]` |
| `exempt-wheel` | `['- {run: "echo x > .python-version"}']` | `[]` |

Add the following tests at the same insertion point. Each uses `_text_offenders`.

- `test_flow_style_jobs_fail_closed` checks that the structural diagnostic **is present** for `_FLOW_JOBS`. Define `_BLOCK_JOBS` with `name: flow`, `on: push` and the same three jobs in order. Use `other:` on line 4, `runs-on: ubuntu-latest` on line 5, `env:` on line 6 and `NOTE: python3.12` on line 7, then `steps:`. Assert `yaml.safe_load(_FLOW_JOBS) == yaml.safe_load(_BLOCK_JOBS)`. Substitute the block text in the BAML workflow and require exactly `["baml-grammar-wheels.yml:7 [other] python3.N: NOTE: python3.12"]`.
- `test_container_key_is_allowed_in_baml_companion_jobs` asserts the actual BAML workflow contains exactly one `"  wheel:\n"`, inserts `"    container: ghcr.io/example/ci:1\n"` just below it, and expects `[]`.
- `test_order_rule_ignores_longer_words` inserts `words` into the real `docs.yml` before any setup. Its only step is `run: echo pipeline pip-audit pytest-cov mypython .python`. Expect `[]`.
- `test_setup_python_step_qualifies[default|booleans|strings|later]` uses a one-job block workflow with unconditional setup then `run: python -V`. Omit both setup flags for `default`. Set `continue-on-error` false and `with.update-environment` true as YAML booleans and then as quoted strings in their respective cases. For `later` precede ordinary setup with a distinct conditional setup action. Expect `[]` in all four. If building YAML with `safe_dump`, construct independent mappings so it emits no aliases.
- `test_order_rule_honors_shell_overrides[job|step]` uses workflow `defaults.run.shell: python` and `run: echo ok`. Set job `defaults.run.shell: bash` for `job` and step `shell: bash` for `step`. Expect `[]` in each.

### `.github/workflows/release.yml`

Move the existing pinned `Set up Python` step (lines 166–169) immediately after checkout in `build-distributions`, before `Determine version`. Keep the version input and action pin. Add the comment `# Run the version and PyPI checks with the job's Python (treesitter-chunker#610).`

## Documentation impact

In `CONTRIBUTING.md` insert this paragraph after the fallback-to-`.python-version` sentence (line 101). Replace the entire selector list at lines 108–118 with the ten bullets below in this order.

```markdown
Every run step that names a Python command in its run text or effective shell
must follow a qualifying setup-python step in that job. Check `shell:` first,
then job and workflow `defaults.run.shell`. Command words are `python`,
`python3`, `pip`, `pip3`, `pipx` and `pytest`, including Windows `.exe`
spellings in any case. This includes `uv run python` and `uv run pytest`.
Setup must have no step condition, `continue-on-error` absent or literal false,
and `with.update-environment` absent or literal true. Boolean and quoted string
spellings count. This checks step order. Outside the BAML companion jobs,
`container:` and `services:` are prohibited. The workflow root and `jobs:`
must be block-style mappings so each job key starts its own line.

- `--python`
- a `-p` option (a single `-` not preceded by a letter, digit or `-`, then
  letters including `p`, as in `-p`, `-qp` and `${X}-p`)
- `python3.N`, `Python3NN` paths, and `python@N` or `pypy@`/`graalpy@`
  (`setup-python@` is excluded)
- `uv python pin|install|find`
- `UV_PYTHON` and `pyenv` in any case, including `PYENV_VERSION`
- a version spec on the package name `python`, including `python=3.N`,
  `python==3.N` and `python>=3.N`, with or without spaces
- the `py` launcher followed by an argument, or the executable name `py.exe`,
  in any case
- words starting with `tox` or `nox`, and the words `docker` and `podman`, in any case
- in decoded `run` text, `>`/`>>` redirects to the pin, `tee` (including `-a`),
  `cp`, `mv`, `install` or `ln` naming it as a separate argument, `dd of=PATH`,
  and `sed` with `-i[SUFFIX]`, a short cluster such as `-Ei`, or
  `--in-place[=SUFFIX]` and a pin file operand. The final slash-delimited
  component must equal `.python-version`. A source-only `cp` counts.
  A quoted sed script is one word. Redirections consume their targets before
  option scanning resumes. Read-only sed and longer filenames are allowed.
- `python-version` unless preceded by `.`, `-` or a word character.
  The parsed matrix checks cover `matrix.python-version` values.
```

Replace the paragraph beginning “Workflow text” before the list with the following wording, followed by the existing list introduction.

```markdown
The scan of `.yml` and `.yaml` workflows decodes every step's `run` scalar,
including plain, literal, folded, single-quoted and double-quoted values in block or flow mappings.
Ordinary selectors use quote and backslash normalization, including mentions
in comments and `echo` output. For example, `-"p"`, `--pyth''on` and `\-p`
count as their plain spellings. Shell pin checks use complete words in direct
simple commands, pipelines, lists and parenthesized groups. Other YAML text
and comments retain the physical text scan. Known limits of the shell pin
check include `eval`, heredocs, variable indirection, command substitution,
globbing, nested shell strings, shell wrappers, line continuations and
non-POSIX shell syntax.
```

At lines 120–122 change `over a literal matrix.` to `over a literal matrix whose values are all 3.14.` The all-floor test is at `tests/test_release_hygiene_policy.py:785`.

At lines 127–129 retain the YAML anchor and alias prohibition. Remove the general text-scan sentence now covered by the selector and pin paragraphs.

In `plans/phase-plan-v4-PY314.md`, append “This list records the scan shipped in PY314. The current rules are in `CONTRIBUTING.md` (treesitter-chunker#599 and treesitter-chunker#610).” after `(2026-11-01, successor PR).` At line 174 use “`py` or `py.exe` followed by `-N` or `-V:N`”. At line 177 use “`python-version` unless preceded by `.`, `-` or a word character”. Both reproduce the patterns in `469e3dd5:tests/test_release_hygiene_policy.py`, lines 515 and 519. Preserve the historical floor and matrix language in this completed phase record.

## Dependencies & order

1. Decoded run checks, physical-span handling and the family-scope repair. Add 29 mutation fixtures, 34 check-specific cases (29 new IDs plus five existing IDs), 14 non-selectors and 20 source-line fixtures. Group 1 has `213 passed` on the cited base.
2. The three parsed checks, release setup move, `_TEXT_FIX`, the other 18 mutations and their 18 check-specific cases, and the nine order/container/flow acceptance cases. Group 2 has `258 passed`.
3. Contributor docs, two historical corrections, the pointer and the explanatory scan comment.

The test edits for treesitter-chunker#623 are in `INTERNAL_DOCS` and before `test_public_boundary_docs_are_linked_from_docs_index` (base lines 30 and 148). treesitter-chunker#679 edits the template tests at lines 223–247. treesitter-chunker#536 adds BAML coverage near line 1219. Keep its workflow anchors intact. treesitter-chunker#670 owns only `tests/test_workflow_permissions_policy.py`, and its checkout targets are outside the moved step.

Prefer treesitter-chunker#679, then the workflow edits listed under Conflicts, then this plan. Later edits rebase and rerun the policy module. Coordinate the `platform` anchors at `ci.yml:305` and `ci.yml:335` with treesitter-chunker#644 and treesitter-chunker#666 if they change those lines. treesitter-chunker#566 changes CI/release validation commands. The docs-only overlaps for treesitter-chunker#643 and treesitter-chunker#654 do not affect the platform anchors.

[executive] Once each group passes, use the issue's one-PR-per-group split by default. The first two PRs say `Refs Consiliency/treesitter-chunker#610`. Only the docs PR says `Closes Consiliency/treesitter-chunker#610`, after the first two merge. If delivering the three groups as three commits in one PR, identify each group and use `Closes Consiliency/treesitter-chunker#610` there. Check the issue state after each merge. Explain the conservative source-copy rule and the distinction between historical wording and live policy in the body. [owner] The moved setup step first runs on GitHub when the next normal release is triggered.

## Verification

Check headroom with `free -h`, `cat /proc/loadavg /proc/pressure/memory` and `nproc`. Use the locked 3.14 environment, serial, one affected module at a time. Run the adjacent gates from the implementation checkout, where the lint-path tests can query tracked files.

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_release_hygiene_policy.py
for name in workflow_permissions_policy type_gate_policy lint_path_policy ci_scope_policy performance_worker_contract; do
  .venv/bin/python -m pytest -q -p no:cacheprovider "tests/test_${name}.py" || exit 1
done
.venv/bin/ruff check --no-cache tests/test_release_hygiene_policy.py
.venv/bin/black --check --workers 1 tests/test_release_hygiene_policy.py
git diff --check
```

The base has 116 cases. The structural prototype passed all 213 collected cases at group 1 and all 258 at group 2 (116 + 47 mutation fixtures + 52 check-specific assertions + 14 non-selectors + 20 source fixtures + 9 order/container/flow cases). The scratch module ran from the locked checkout with its project imports available. Ruff and Black passed on the structural module. With the release move and updated docs in the scratch tree, the workflow-permissions, type-gate and performance-worker modules passed 42, 12 and 35 cases respectively. Lint-path and CI-scope include Git-writing fixtures and remain gates for the implementation checkout. No product file under the mypy gate changes.

Cost on one process, user plus system CPU: the original review measured 45.7 s on the 116-case base and 77.7 s on its 176-case prototype (+70%). The preceding fold measured 32.2 s on base and 79.2 s for its 223 cases. The previous 232-case fold used 90.0 CPU-seconds. The structural 258-case module used 86.8 CPU-seconds. Many mutation cases reparse all eight workflows. The module runs in up to six PR jobs: policy, Linux smoke, three platform jobs and controlled-linux (`ci.yml:66`, `scripts/run_ci_smoke.py:106`, `ci.yml:483`, `ci.yml:554`). Keep the current timeouts.

Independent order survey. Pass the checkout to scan as the positional argument (`.` below). This uses word splitting and independent shell lookup. It skips action steps and continues past a setup step that fails a qualification.

```bash
.venv/bin/python -B - . <<'PY'
import pathlib, re, sys, yaml

commands = set("python python3 pip pip3 pytest pipx".split())
root = pathlib.Path(sys.argv[1]) / ".github/workflows"
for path in sorted([*root.glob("*.yml"), *root.glob("*.yaml")]):
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    for name, job in doc["jobs"].items():
        for number, step in enumerate(job.get("steps", []), 1):
            if "uses" in step:
                if (step["uses"].startswith("actions/setup-python@") and "if" not in step
                    and str(step.get("continue-on-error", False)).casefold() == "false"
                    and str(step.get("with", {}).get("update-environment", True)).casefold() == "true"):
                    break
                continue
            if "run" not in step:
                continue
            shell = step.get("shell")
            if shell is None:
                for scope in (job, doc):
                    shell = scope.get("defaults", {}).get("run", {}).get("shell")
                    if shell is not None:
                        break
            raw = (str(step["run"]) + "\n" + str(shell or "")).casefold()
            plain = raw.translate(str.maketrans("", "", "'\"\\"))
            words = re.split(r"[^\w.-]+", raw + "\n" + plain)
            if commands.intersection(word.removesuffix(".exe") for word in words):
                print(path.name, name, number)
PY
```

On base expect exactly `release.yml build-distributions 2` and `release.yml build-distributions 3`, in that order. With the move expect empty output. The survey also reports `run: print(1)` with an inherited Python shell, and skips it with either Bash override.

### Independent pin-write oracle

Run from the patched checkout on Linux with Bash and GNU sed, or set `PROTOTYPE_ROOT` to the scratch prototype. Every command is a fixed fixture. Each gets a new directory under the inherited `TMPDIR`. The expected pin state and exempt job are hand-authored. Require the printed result `16 Bash file-state and diagnostic checks passed`.

```bash
.venv/bin/python -B - "${PROTOTYPE_ROOT:-.}" <<'PY'
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

policy = runpy.run_path(str(Path(sys.argv[1]) / "tests/test_release_hygiene_policy.py"))
cases = [
    ("literal-assignment-direct-sed", "- run: LC_ALL=C sed -i 's|3.14|3.12|' .python-version", True),
    ("yaml-escaped-carriage-return", r'- run: "echo 3.12 > .python-version\rbackup"', False),
    ("same-line-yaml-comment", '- {run: "cp version .python-version"} # cp version .python-version', True),
    ("grouped-pin-redirect", "- run: (echo 3.12 > .python-version)", True),
    ("grouped-pin-copy", "- run: (cp version .python-version)", True),
    ("flow-step-redirect", '- {run: "echo 3.12 > .python-version"}', True),
    ("sed-script-before-in-place", "- run: sed -e 's|3.14|3.12|' --in-place .python-version", True),
    ("sed-read-quoted-flag", "- run: sed -n '/ -i /p' .python-version", False),
    ("single-quoted-read", "- run: 'sed -n ''/ -i /p'' .python-version'", False),
    ("yaml-double-quoted-sed", r'''- run: "sed -e \"s|3.14|3.12|\" --in-place .python-version"''', True),
    ("sed-fd-before-flag", "- run: sed 2>/dev/null -i 's|3.14|3.12|' .python-version", True),
    ("quoted-paren-basename", "- run: echo 3.12 > '.python-version)backup'", False),
    ("escaped-paren-basename", r"- run: cp version .python-version\)backup", False),
    ("install-longer", "- run: install version .python-versioned", False),
    ("flow-once", '- {run: "(cp version .python-version)"}', True),
    ("exempt-wheel", '- {run: "echo 3.12 > .python-version"}', True),
]
for case, step, changes_pin in cases:
    job = "wheel" if case == "exempt-wheel" else "test"
    workflow = "baml-grammar-wheels.yml" if job == "wheel" else "policy.yml"
    source = f"name: probe\non: push\njobs:\n  {job}:\n    runs-on: ubuntu-latest\n    steps:\n      {step}\n"
    command = yaml.safe_load(source)["jobs"][job]["steps"][0]["run"]
    with tempfile.TemporaryDirectory() as tmp:
        pin = Path(tmp) / ".python-version"
        pin.write_bytes(b"3.14\n")
        (Path(tmp) / "version").write_bytes(b"3.12\n")
        subprocess.run(["bash", "-c", command], cwd=tmp, check=True, capture_output=True, timeout=5)
        assert pin.read_bytes() == (b"3.12\n" if changes_pin else b"3.14\n"), case
        if case == "yaml-escaped-carriage-return":
            assert (Path(tmp) / ".python-version\rbackup").read_bytes() == b"3.12\n", case
        if case.endswith("paren-basename"):
            assert (Path(tmp) / ".python-version)backup").read_bytes() == b"3.12\n", case
    expected = [f"{workflow}:7 [{job}] write .python-version: {step}"] if changes_pin and job == "test" else []
    actual = policy["_text_offenders"]({workflow: source})
    assert actual == expected, (case, expected, actual)
print(f"{len(cases)} Bash file-state and diagnostic checks passed")
PY
```

### Discriminating mutations

All 63 isolated reverts below failed each designated assertion and passed again after restoration on the structural prototype. The rehearsal called the test functions with their actual parameters and checked both release step numbers on the release revert.

To reproduce, use the patched checkout, or set `PROTOTYPE_ROOT` to an absolute directory containing the revised module and workflows while running from the locked checkout. The example makes its disposable copy under the inherited `TMPDIR`. The following is the complete `pipx` example. For each other row, substitute the indicated edit and node, use the same failure/restore sequence, and restore the copied workflow for the release row. For a base rule, family-scope tuple or release step use `git show 6d169ec5:tests/test_release_hygiene_policy.py` or `git show 6d169ec5:.github/workflows/release.yml`. Require pytest exit 1 and an assertion failure at the named node. A collection or import failure does not count.

```bash
set -eu
checkout=$(git rev-parse --show-toplevel)
prototype=${PROTOTYPE_ROOT:-"$checkout"}
replay=$(mktemp -d)
trap 'rm -rf -- "$replay"' EXIT
module=tests/test_release_hygiene_policy.py
mkdir -p "$replay/tests" "$replay/.github"
cp "$prototype/$module" "$replay/$module"
cp -R "$prototype/.github/workflows" "$replay/.github/"
run_node() {
  "$checkout/.venv/bin/python" -B -m pytest -q --noconftest -p no:cacheprovider "$replay/$module::$1"
}
node='test_text_mutation_is_rejected_by_its_own_check[M502-text-pipx-without-setup]'
run_node "$node" || exit 1
"$checkout/.venv/bin/python" -B - "$replay/$module" <<'PY'
from pathlib import Path
import sys
p = Path(sys.argv[1])
source = p.read_text(encoding="utf-8")
target = "python3?|pip3?|pipx|pytest"
assert source.count(target) == 1
p.write_text(source.replace(target, target.replace("|pipx", "")), encoding="utf-8")
PY
status=0
run_node "$node" || status=$?
test "$status" = 1 || exit 1
cp "$prototype/$module" "$replay/$module"
run_node "$node"
```

A bare ID means `test_text_mutation_is_rejected_by_its_own_check[M502-text-ID]`. “allow” means `test_text_scan_ignores_named_exclusions[ID]`. For the release revert the baseline diagnostic must identify `build-distributions` steps 2 **and** 3.

| Single edit to the folded prototype | Named failing nodes, all passing after restore |
|---|---|
| Remove the `python= spec` rule | `conda-python`, `micromamba-create-args` |
| Remove the `tox/nox` rule | `tox-env`, `toxenv`, `nox-session` |
| Remove the `docker/podman` rule | `docker-run`, `podman-run`, `docker-uses` |
| Restore the base `PYENV_VERSION` rule | `pyenv-local`, `pyenv-global` |
| Restore the base numeric launcher rule | `py-bare`, `py-exe-bare` |
| Delete the launcher's left lookbehind | `test_workflow_text_mentions_no_interpreter_switch_outside_baml_jobs`, allow `mypy-exe` |
| Delete the spec's trailing `\d` | allow `python-variable` |
| Use the five base physical pin rules on decoded commands | `sed-E-python-version`, `sed-in-place-python-version` |
| Remove ln from the file commands | `ln-python-version` |
| Disable the dd branch | `dd-python-version` |
| Add cat to the file commands | allow `read-python-version` |
| Return `[]` from `_python_step_problems` | `python-without-setup`, `python-before-setup`, `shell-python`, `default-shell-python` |
| Remove `pip3?` from the command regex | `python-before-setup`, `pip3-without-setup` |
| Return `[]` from `_container_problems` | `container-key`, `services-key` |
| Remove `services` from the container-key loop | `services-key` |
| Return `[]` from `_flow_style_problems` | `flow-jobs`, `test_flow_style_jobs_fail_closed` |
| Return `[]` from `_uv_interpreter_problems` | `uv-job-without-interpreter`, `uv-step-without-interpreter` |
| Restore both base strings in the family-scope mutation | `family-scope` |
| Restore the release setup step to its base position | `test_workflow_text_mentions_no_interpreter_switch_outside_baml_jobs` |
| Remove `pytest` from the command regex | `pytest-without-setup` |
| Remove `pipx` from the command regex | `pipx-without-setup` |
| Narrow `python3?` to `python` | `python3-after-checkout` |
| Narrow `pip3?` to `pip` | `pip3-without-setup` |
| Count every `actions/` action as setup | `python3-after-checkout` |
| Set `workflow_shell` to the empty string | `workflow-default-shell-python` |
| Ignore the `if` guard on setup | `conditional-setup` |
| Ignore `continue-on-error` | `continued-setup` |
| Ignore `with.update-environment` | `no-path-setup` |
| Use the workflow default even when a job sets its own shell | `test_order_rule_honors_shell_overrides[job]` |
| Use the job default even when a step sets its own shell | `shell-python`, `test_order_rule_honors_shell_overrides[step]` |
| Make command matching case-sensitive | `windows-python`, `windows-pip` |
| Inspect only normalized command text | `windows-python` |
| Inspect only raw command text | `split-python-command` |
| Make launcher matching case-sensitive | `py-exe-windows` |
| Remove the spec's left lookbehind | allow `ipython-package`, allow `opencv-python-package` |
| Require an option after plain `py` | `py-script` |
| Restrict the pyenv regex to `PYENV_VERSION` or `pyenv local/global` | `pyenv-shell` |
| Remove both optional spaces from the package spec | `conda-python-spaced` |
| Remove the BAML exception from the container helper | `test_container_key_is_allowed_in_baml_companion_jobs` |
| Delete the command regex's left lookbehind | `test_order_rule_ignores_longer_words` |
| Delete the command regex's right lookahead | `test_order_rule_ignores_longer_words` |
| Truncate the raw command at its first pipe before tokenizing | `sed-E-python-version`, `sed-in-place-python-version` |
| Default sed to in-place | allow `sed-read`, allow `sed-read-quoted-flag` |
| Use basename prefix matching | allow `install-longer`, allow `quoted-paren-basename`, allow `escaped-paren-basename` |
| Ignore the first cp operand | `cp-python-version-source` |
| Recognize only the bare long in-place flag | `sed-backup-python-version` |
| Make unquoted closing parenthesis a word character | `grouped-pin-redirect`, `grouped-pin-copy` |
| Suppress decoded pin hits in flow-style steps | `flow-step-redirect` |
| Strip quotes and escapes before lexing | `sed-script-before-in-place`, allow `sed-read-quoted-flag`, allow `quoted-paren-basename`, allow `escaped-paren-basename`, `test_run_pin_source_lines[quoted-op-word]`, `test_run_pin_source_lines[escaped-op-word]` |
| Discard the sed argv when encountering a redirection | `sed-fd-before-flag` |
| Pass redirection targets back as command arguments | `test_run_pin_source_lines[fd-target-is-not-arg]`, `test_run_pin_source_lines[sed-redirection-target]` |
| Read scalar source spelling instead of the decoded value for pin checks | `yaml-double-quoted-sed`, `flow-step-redirect`, `test_run_pin_source_lines[folded-write]`, `test_run_pin_source_lines[multiline-plain]` |
| Scan scalar spans a second time as physical text | `test_run_pin_source_lines[single-quoted-read]` |
| Carry argv over a semicolon | `test_run_pin_source_lines[argument-boundary]` |
| Always use the scalar opening line | `test_run_pin_source_lines[literal-body-line]` |
| Remove the decoded job exemption | `test_run_pin_source_lines[exempt-wheel]` |
| Mask whole lines including header comments and flow siblings | `test_run_pin_source_lines[flow-sibling-comment]`, `test_run_pin_source_lines[literal-header-comment]` |
| Count the separate -e script as a file | `test_run_pin_source_lines[sed-script-is-not-file]` |
| Count the positional sed script as a file | `test_run_pin_source_lines[sed-positional-script]` |
| Continue sed option processing past double dash | `test_run_pin_source_lines[sed-after-double-dash]` |
| Take a leading assignment word as the command name | `test_run_pin_source_lines[literal-assignment-direct-sed]` |
| Restore `shlex.split(raw, comments=False, posix=True)[0]` for each matched word | `test_run_pin_source_lines[yaml-escaped-carriage-return]` |
| Emit physical labels separately from decoded labels | `test_run_pin_source_lines[same-line-yaml-comment]` |

## Acceptance criteria

- [ ] Group 1 passes all 213 collected cases and group 2 passes all 258 on the cited base. Preserve every existing test and mutation. If rebased onto a changed baseline, account for the same added cases.
- [ ] All 63 reverts fail their named assertions and pass after restoration. The 16 independent Bash probes agree on file contents and exact diagnostics. Both grouped writes, the flow redirect, the delayed sed flag, the intervening fd redirect, the double-quoted YAML write, the assignment-prefixed sed and the flow copy with its matching comment each report once. Both literal-parenthesis siblings, the quoted read-only scripts and the longer basename pass. The carriage-return fixture reports nothing, leaves the pin at `3.14` and writes `3.12\n` to the sibling.
- [ ] The 20 source fixtures cover all scalar styles, literal-block line attribution, folded or multiline scalar provenance, quoted punctuation, redirection targets, command boundaries, same-line YAML comments and the BAML job exemption. The moved release workflow gives an empty order survey.
- [ ] Run the adjacent gates in a Git checkout, including the two lint-path tests that require `git ls-files`. Ruff, Black and `git diff --check` pass. Hosted execution of `build-distributions` is deferred to the next normal release.
- [ ] Run this check after the docs edits. Success is exit zero with no output. It checks both the current contract and the two historical corrections.

```bash
.venv/bin/python -B - <<'PY'
from pathlib import Path

contrib = Path("CONTRIBUTING.md").read_text(encoding="utf-8")
section = contrib.split("No interpreter is", 1)[1].split("The type gate compares", 1)[0]
for needle in ("pyenv", "python==3.N", "podman", "tox", "pipx", "defaults.run.shell",
               "services:", "block-style", "qualifying setup-python", "all 3.14",
               "decoded `run` text", "Redirections consume their targets", "heredocs",
               "variable indirection", "command substitution", "single-quoted and double-quoted",
               "source-only `cp`"):
    assert needle in section, f"missing: {needle}"
for needle in ("`PYENV_VERSION`;", "`py -3.N`", "`sed -i`", "mention.", "literal matrix."):
    assert needle not in section, f"stale: {needle}"
phase = " ".join(Path("plans/phase-plan-v4-PY314.md").read_text(encoding="utf-8").split())
for needle in ("`py` or `py.exe` followed by `-N` or `-V:N`",
               "`python-version` unless preceded by `.`, `-` or a word character",
               "current rules are in `CONTRIBUTING.md`"):
    assert needle in phase, f"missing history: {needle}"
PY
```

## Owner decisions

None.

## 2026-12-16 addendum for Consiliency/treesitter-chunker#868

The order check covers direct steps and mapping members of a one-level
`parallel` sequence. A qualifying direct setup-python step establishes order
for every later direct step and parallel member in its job. A setup member
provides zero order credit to peers and later steps, including when it sets
a literal version. Direct step numbers include group wrappers, and members
are reported as `step N parallel member M` in source order. Both are one-based.
The independent order survey uses qualifying direct predecessors at strictly
earlier top-level positions. This is a source-order rule. Version inventory,
computed setup inputs and the job-wide `uv` check cover direct steps. That
inventory would miss a missing version in a group if a setup member could
satisfy the order rule after the group.

The source scan also decodes `run` scalars at the member path. Mapping and
sequence guards restrict this to the steps and their immediate members. The
composed walk visits duplicate scalar occurrences. Existing source intervals,
literal-line attribution, original line text and finding order apply. The BAML
companion exemptions cover selector and pin findings at the member path as
well. Order findings apply to every workflow and job.

Verify exact member locations and phase order, including multiple members on
one line, decoded escapes, masked scalar intervals, visible comments, malformed
groups, BAML filenames and edits to cached workflow text. Replay isolated
mutations for peer and later setup credit, preservation of earlier direct setup,
member count and decoded coverage. Hosted parallel behavior is a separate
verification concern.

2026-12-17 run-interval correction: compute half-open `run` mask bounds for
both direct steps and one-level `parallel` members from PyYAML mark source
indices relative to physical line starts (`_line_starts`), reusing the existing
`yaml.compose` tree without extra YAML passes. This prevents `U+FEFF` column
drift from masking sibling selectors or pins before a `run` or truncating a
`run` containing literal `U+FEFF`, while preserving block header comments,
following-line end marks, blank lines, duplicate `run` occurrences, cache reuse
and `_floor_matrix_keys` behavior. Keep `Consiliency/treesitter-chunker#863`
independent.

2026-12-17 R2 split-tag, order-coverage and trade-off clarification
(Consiliency/treesitter-chunker#868): collect `yaml.ScalarToken` start marks
during the existing `yaml.scan` anchor/alias pass (`_yaml_token_index`) without
adding a YAML pass, and match each `run` scalar node by exclusive end index
within the node span to obtain its actual scalar token origin for both direct
steps and one-level `parallel` members. Use that origin consistently for
half-open mask bounds (starting after the actual block header for `|`/`>`) and
decoded attribution (mapping literal decoded LF lines from the actual header
line and other styles to the token opening line; preserved `U+2028`/`U+2029`
separators stay within their decoded line without synthesizing shell newlines
or claiming exact intra-line physical provenance). Tag-only empty values lack a
scalar token and remain unmasked without borrowing the next token, distinct
from explicitly empty quoted scalars. Add order regressions for an early Python
member before a later direct setup and a leading null member before a Python
member, and document the accepted decoded-member pin narrowing (e.g., `sudo tee
.python-version`) alongside the restored order limits and one-level boundary.
Keep `Consiliency/treesitter-chunker#863` and `Consiliency/treesitter-chunker#857`
independent.

2026-12-17 R3 literal-block Unicode separator attribution
(Consiliency/treesitter-chunker#868): for literal (`|`) `run` scalars on both
direct steps and one-level `parallel` members, compute each decoded LF line's
physical start in a single linear pass over `node.value.split("\n")` starting
at `start.line + 1` (reset per scalar, clamped to `len(lines) - 1`), recording
each line's physical start before advancing by `1` plus its preserved `U+2028`
and `U+2029` count, and share that mapping across selector and `_pin_lines`
attribution without changing lexer input, LF splitting, masks, nonliteral
origins, cache behavior or YAML pass count. Preserve the same-decoded-line
limitation (a hit after `U+2028`/`U+2029` on the same decoded line can still
point to that line's start) and do not synthesize shell newlines at those
separators. Add committed regression fixtures covering direct and member
routes, `U+2028`/`U+2029`, untagged and split-tag literals, earlier hits,
later selector and pin hits, cumulative multi-separator offsets, following
siblings, zero-separator controls, own-line separators, per-scalar resets on a
later literal in the same job, and negative/positive shell-splitting controls;
broader multi-ending probes and fault replays remain in private executive
checks. Keep `Consiliency/treesitter-chunker#863` and
`Consiliency/treesitter-chunker#857` independent.

## 2026-12-16 addendum for Consiliency/treesitter-chunker#863

Use the effective shell for each individual run. An explicit step shell
overrides all defaults. At job scope, a decoded expression marker in
`defaults.run.shell` or in the value of the entire `defaults.run` makes the
shell unknown. This includes interpolation and literal expressions. A
computed whole run mapping takes precedence over the inherited workflow shell,
reversing the inheritance decision in Consiliency/treesitter-chunker#861.
A job run mapping with only a working directory inherits the workflow shell.
Other defaults shapes follow the existing lexical rules and fallback.

Before qualifying direct setup, use the Python command reason if the run
text or its concrete effective shell supplies command evidence. Otherwise
an unknown effective job shell yields one finding that the run may use a
computed Python shell. This uses decoded expression markers as evidence of
uncertainty. Workflow and step shells are read lexically. The same rule
applies to direct steps, parallel members and the BAML companion jobs.

Verify exact diagnostics for the four issue examples, shell precedence,
literal and escaped expression markers, and independent findings after setup.
The earlier computed job defaults fixture still reports once with the
uncertainty reason. Confirm in the independent survey that a setup member
gives zero order credit to later members and direct steps.
