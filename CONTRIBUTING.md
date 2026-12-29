# Contributing to Tree-sitter Chunker

## Setup

Python 3.14 is the supported minimum and the only development, CI and release
interpreter; Python 3.12 and 3.13 are no longer supported
(treesitter-chunker#599). `.python-version` pins 3.14, so a plain sync uses it.
On macOS, Windows x86_64 and Linux x86_64 with glibc 2.34 or newer, the locked
environment installs from wheels; it needs no compiler, libffi or Rust
toolchain. Other platforms, such as Linux aarch64, older glibc, musl Linux and
Windows arm64, build some packages from source.

```bash
git clone https://github.com/Consiliency/treesitter-chunker.git
cd treesitter-chunker
uv sync --locked --all-extras
```

This also installs the PL/pgSQL grammar of the extra `postgres`. Without it, pytest skips
the tests that need it, and in CI a test fails.

An older checkout may still have a 3.12 `.venv`; `uv sync` recreates it for
3.14.

The lock pairs Tree-sitter 0.26.1 with language-pack 1.20, the official
`tree-sitter-python==0.25.0` and `tree-sitter-javascript==0.25.0` wheels, and
our own `treesitter-chunker-typescript-grammar==0.2.0`. Those wheels are the
only default providers for Python, JavaScript, TypeScript and TSX. The `baml`
extra installs `treesitter-chunker-baml-grammar==0.2.0`, and the pack provides
the other languages. Prefetch other
languages needed by your work while online; the default parser path does not
require local grammar compilation.

```bash
uv run --locked python -c "import tree_sitter_language_pack as p; p.prefetch(['go'])"
```

Source grammar development needs a C compiler. See
[grammar management](docs/grammar_management.md) and the companion packages for
[BAML](packages/baml-grammar/README.md),
[TypeScript](packages/typescript-grammar/README.md) and
[PL/pgSQL](packages/plpgsql-grammar/README.md). Extraction plugins use an
existing parser; see [plugin development](docs/plugin-development.md).

## Worktrees

Use an isolated branch and worktree for each change. Probe
`/etc/consiliency/team-host` first, then `/mnt/workspace`:

- On a team host, use `$WORKTREE_ROOT/<project>-<branch>`; if unset, use
  `$HOME/workspace/worktrees/<project>-<branch>`. Keep worktrees and writable
  build outputs private to the user.
- On other hosts with `/mnt/workspace`, use
  `/mnt/workspace/worktrees/<project>-<branch>`.
- Otherwise, use the usual Git worktree conventions.

Use a task branch from current protected main for independent work. For a
genuinely coupled handoff, a coordinator may assemble a short-lived integration
branch. Name the consumers, base commit, shared-file owners and promotion time.
Each consumer pins the reviewed handoff SHA. Include its tree SHA, review
disposition, locked test commands, platform and evidence location.

Open one protected promotion PR within two hours of the first ready handoff,
or split the batch. The coordinator syncs main, resolves overlaps, tests the
coupled changes and records the PR test-merge SHA, tree, workflow revision and
successful CI gate. Revalidate any changed candidate and verify the landed
main tree equals the tested tree. Retire the branch when consumers have
repinned to reachable main commits. This workflow has no standing development
branch. Releases come from guarded version tags on tested main commits.

## Make a focused change

Follow existing patterns and keep each PR limited to one behavior or repair.
Test observable behavior with real parsers and fixtures where applicable.
Record separately discovered defects in their own issues. Qualify every issue
and PR reference with its repository, such as `treesitter-chunker#69`.

Update the user-facing docs for changed contracts and add a changelog entry
for changes that affect consumers. Release history belongs in
[CHANGELOG.md](CHANGELOG.md); execution plans and review evidence belong in
their existing plan or issue records.

## Validate locally before pushing

Run the narrow affected tests first, then the local CI checks:

```bash
uv run --locked --all-extras ruff check chunker/ chunker/build/ cli/ tests/ scripts/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py --exclude archive --exclude logs --exclude site
uv run --locked --all-extras black --check chunker/ chunker/build/__init__.py chunker/build/builder.py chunker/build/platform.py chunker/build/system.py cli/ tests/ scripts/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py
uv run --locked --all-extras python scripts/mypy_gate.py
uv run --locked --all-extras mypy --follow-imports=silent --allow-untyped-defs --allow-incomplete-defs --allow-untyped-calls --check-untyped-defs --no-pretty --no-error-summary --show-error-codes tools/sync_governed_test_transport.py
uv run --locked --all-extras python scripts/run_ci_smoke.py
```

The Ruff command names `chunker/build/` explicitly because Ruff's recursive
discovery honors the `build/` ignore and exclude entries meant for generated
output, which also match that tracked source package, while a directory named on
the command line bypasses those exclusions. Black applies `.gitignore`,
`[tool.black] extend-exclude`, and its built-in default exclude even to a named
directory, so the Black command lists each tracked `chunker/build/` source as a
literal file operand instead (keeping `force-exclude` active on
`chunker/boundary/_canon.py` and leaving untracked files ignored). Adding a new
tracked module or `.pyi` stub under `chunker/build/` requires listing it in the
Black command everywhere it is mirrored (`ci.yml`, `release.yml`, this block,
and `docs/development/RELEASE_CHECKLIST.md`) and in `BLACK_PATHS` in
`tests/test_lint_path_policy.py`, which enforces both command parity and full
source discovery.

The mypy gate blocks new errors against the committed baseline; it does not
require clearing all existing type debt. Pull-request CI runs the fast smoke
lane, and the CI platform matrix confirms platform-core behavior on Linux,
macOS, and Windows. Fresh scheduled CI runs and release validation exercise the full
`tests/` and `spec_tests/` suite.

The explicitly listed governed tools use a separate zero-error body-type check
without annotation requirements; excluded paths and strict-annotation debt are
tracked separately, never in the baseline. Ruff and Black cover all three listed
governed tools. The body-type check covers only
`tools/sync_governed_test_transport.py`; `tools/governed_group.py` and
`tools/governed_scope.py` are excluded because of existing body-type findings
(treesitter-chunker#514).

CI runs lint, the type gate and the smoke tier once, on Linux 3.14. The
platform-core jobs (Linux, macOS and Windows), the scheduled full tier, release
full validation and the release installed-wheel check also run on 3.14, the
supported minimum. No main-package job uses an older interpreter
(treesitter-chunker#599). Only the separate BAML companion workflow's `source`
and `wheel` jobs run on 3.12, the companion's own minimum. No interpreter is
chosen by event. Each direct run step with `uv` or `uvx` directly followed by
`run`, `sync`, `pip`, `export`, `build`, `tool`, `venv` or `lock` must
have an effective nonblank `UV_PYTHON` in the workflow, job or that step's
`env:`, or follow an earlier qualifying direct setup-python step in that job
(Consiliency/treesitter-chunker#969). Other forms, such as `uvx ruff`, `uv add`
or `uv --quiet sync`, are not checked. Setup must have readable inputs and no
`if:`. Omit `continue-on-error` or set it to literal false. Omit
`with.update-environment` or set every spelling of it to literal true.
Boolean and quoted forms count. Neither a parallel setup nor
`astral-sh/setup-uv` qualifies. A job whose setup-python version differs
from the floor must also set `UV_PYTHON` for its direct uv steps. These
checks guard against falling back to the `.python-version` pin.

For a non-floor setup, identical setup-python and effective `UV_PYTHON` input
strings satisfy the pin comparison. Setup versions are checked independently.
For differing inputs, both must resolve to the same single valid `X.Y`
version, regardless of repetition count. Matrix references must prove
nonempty coverage under the matrix rules and limits below
(Consiliency/treesitter-chunker#981). Missing, blank, unresolved or mixed
values prevent a match (Consiliency/treesitter-chunker#971).

The `astral-sh/setup-uv` action itself accepts readable direct setup-python
anywhere in the job, even after the action. It also accepts the presence of
the `UV_PYTHON` key in any workflow, job or action-step `env:` mapping.
A blank value counts here. An unreadable nearer environment cannot cancel
a broader key. A pin on a sibling step counts for neither rule.

For both the direct `uv` order check and the non-floor pin check, the nearest
declaration of `UV_PYTHON` applies, in step, job and workflow order. A missing
`env:` or one without the key defers to the broader scope. A null or blank value
still decides, so it cannot establish or inherit a pin. An `env:` that is not a
mapping, such as an expression, `null` or a list, cannot be read; it cannot
establish a pin for direct `uv` commands and the non-floor check reports it as
unreadable, with its scope, unless a nearer scope declares the key. That
narrower override settles those checks only. The event and below-floor inventory
checks inspect every job and direct step, including non-uv and floor jobs, and
list every declared value including overridden ones. They report the first
unreadable `env:` with its scope even when a nearer declaration settles the uv
pin. They still collect readable declarations across the remaining scopes, jobs
and workflows, so independent event offenders and unexpected below-floor uses
appear alongside it. In the full repository below-floor check, independently
missing allowed tuples also appear when their workflow or job is absent or fully
readable. A present job with an unreadable workflow, job or step `env:` stays
uncertain and is not reported missing (Consiliency/treesitter-chunker#970).

The interpreter checks and fixtures are in `tests/test_release_hygiene_policy.py`.
The follow-up issues are listed in
[treesitter-chunker#866](https://github.com/Consiliency/treesitter-chunker/pull/866).
The workflow text scan reports each line containing a YAML anchor or alias
token (`&` or `*`) once and skips its remaining checks on that file when it
finds one.

Every run step that names a Python command in its run text or effective shell
must follow a qualifying setup-python step declared directly in that job. Put
setup before a `parallel:` group when a member needs Python. All members and subsequent
steps rely on direct setup, even when the group contains a setup action. The
order scan checks direct steps and one level of `parallel:` members, reporting
members as `step N parallel member M` (both numbers start at one; deeper nested
`parallel:` groups are not traversed by the order check and stay in the physical
text scan only). Other direct steps keep their original
numbers (Consiliency/treesitter-chunker#868). Check `shell:` first, then job
and workflow `defaults.run.shell`. Command words are `python`,
`python3`, `pip`, `pip3`, `pipx` and `pytest`, including Windows `.exe`
spellings in any case. This includes `uv run python` and `uv run pytest`.
Setup must have no step condition, `continue-on-error` absent or literal false,
and `with.update-environment` absent or literal true. Boolean and quoted string
spellings count. This checks source step order as written, not runtime
execution. Outside the BAML companion jobs,
`container:` and `services:` are prohibited. The workflow root and `jobs:`
must be block-style mappings so each job key starts its own line.

A job's `defaults.run.shell` or whole `defaults.run` containing a decoded
`${{` is a computed shell. This job setting takes precedence over the workflow
default. Even a literal expression such as `${{ 'bash' }}` is treated as
computed. The scan reports that a run may use a computed Python shell if it
precedes qualifying direct setup. If the run text itself names a Python command,
the scan reports that command reason once. A step's own shell overrides the
default for that run, including within a parallel group. Put qualifying direct
setup before affected steps or their parallel group, or give a run a concrete
shell. The scan reads workflow and step shells by their literal text, including
`${{ 'python' }}` at those scopes. An expression used only in a working directory
has no effect on shell selection (Consiliency/treesitter-chunker#863).

A `continue-on-error` or `update-environment` given as an expression
disqualifies that setup step. The order check reads `update-environment` in
any letter case and treats bare `yes` and `on` as true. When a setup step
spells it more than once, every spelling must be true. This conservative local
rule makes no claim about which spelling the runner reads. Job IDs that load
as non-strings (`yes`, `on`, `true`, `null`) produce a job-name mismatch, also
next to an ID of another type such as `build`. Quote or rename such an ID.
Other findings in such a workflow may be missing or labelled with the loaded
value, such as `[True]`, instead of the ID as written.

Declare one top-level `jobs:` mapping and give each job within it a unique
string ID. At both levels the duplicate check compares the exact decoded text
of direct scalar keys tagged as YAML strings or values. Quoted, escaped,
`!!str` and value-tagged spellings (including bare `=` and `!!value`) can
therefore name the same key. The scan reports each repeated top-level `jobs`
key and each repeated ID within a single `jobs:` mapping. Each notice cites
the first declaration, even in BAML workflows (Consiliency/treesitter-chunker#964).
The check skips inline merge operators (`<<:`) but counts quoted `"<<"` as a
literal string ID.
A mapping used as a key can hide a job or raise an error even when tagged
`!!str` (Consiliency/treesitter-chunker#985).

Parsed step checks see only the last loaded `jobs:` mapping and last loaded
definition for a repeated ID. When the scan detects repeated top-level
`jobs` keys, no job can supply matrix evidence. Within a single mapping,
a repeated ID cannot supply matrix evidence, but a unique sibling still can.
In the BAML companion, decoded `run` values keep their written-name exemption,
while physical-scan ownership follows retained job line spans: unmasked keys,
values and comments outside a retained exempt span can report as `[<workflow>]`.

Outside the exempt BAML jobs, the container check tests for the presence of
`container:` and `services:` regardless of their values. The order check reads
steps as written; it does not follow composite actions, an action's own steps
or reusable workflows, or check which interpreter a command resolves to or a
command reached through a variable or another program. Version inventory,
computed setup inputs and `uv` checks inspect only direct steps. A direct
setup-python step whose `with:` is an expression is reported in every job,
including the BAML companion jobs. It supplies neither order nor `uv` credit.

A direct setup-python step must write its version input once, as lowercase
`python-version`. The text scan reports other ASCII letter cases such as
`Python-Version` in every job, including the BAML companion jobs. The floor
check reports these spellings only after version checks pass across all jobs
and workflows. Both checks read the loaded input mapping, so repeated keys
that decode to the same string can collapse into one. The checks make no
assumption about which input the runner uses (Consiliency/treesitter-chunker#967).

The scan of `.yml` and `.yaml` workflows decodes `run` scalars on direct entries
in a job's `steps` list and on the first level of `parallel:` members; deeper
nested `parallel:` groups stay in the physical text scan only. It reads
plain, literal, folded, single-quoted and double-quoted values in block or flow
mappings. Scalar masking and decoded line attribution start at the actual
scalar token, so a split explicit YAML tag (such as `!!str` on an earlier line)
leaves tag-line and intervening comments in the physical scan and does not
shift decoded line numbers; a tag-only empty value lacks a scalar token and
stays unmasked, while an explicitly empty quoted scalar masks only its quotes.
Literal block findings point to the physical start of each decoded LF line
from the scalar's actual header line. Preserved `U+2028` and `U+2029`
separators count toward later source locations without starting shell commands;
a hit after one of these separators on the same decoded line can still point to
that line's start. Other styles report the scalar token's opening line.
Findings show the original source line.
Ordinary selectors use quote and backslash normalization, including mentions
in comments and `echo` output. For example, `-"p"`, `--pyth''on` and `\-p`
count as their plain spellings. The `Python3NN path` and `py launcher`
selectors also read each line with only its quotes removed, so a Windows
backslash still ends a directory name. Shell pin checks use complete words in
direct simple commands, pipelines, lists and parenthesized groups. Other
YAML text and comments retain the physical text scan. Because `parallel:`
members now use this decoded shell pin check instead of physical pin patterns
inside their `run` scalars, decoding members can remove earlier physical pin
warnings for unsupported shell forms such as `sudo tee .python-version`, nested
`bash -c` strings, path-qualified `tee`, or `tee` after `then` on the same
line.
Known limits of the shell pin check include `eval`, heredocs,
variable indirection, command substitution, globbing, nested shell strings,
shell wrappers and commands given by path, a command after `then`, `do`, `else`
or `{` on the same line, `>|` and `>&FILE` redirections, line continuations and
non-POSIX shell syntax such as `$'…'` quoting. It also does not model `sed`
under `POSIXLY_CORRECT` or abbreviated long options such as `--exp=`, a command
after `if`, `elif`, `while` or `until` on the same line, `+=` prefixes or
`<(…)`; a per-candidate floor for these forms is proposed in
treesitter-chunker#857.
Outside the BAML companion jobs, these fail:

- `--python`
- a `-p` option (a single `-` not preceded by an ASCII letter, an ASCII digit
  or `-`, then ASCII letters including `p`, as in `-p`, `-qp` and `${X}-p`)
- `python3.N`, paths such as `C:/Python312/python.exe` and
  `C:\Python312\python.exe` (longer directory names such as `Python3120`
  and `Python312env` pass), and versioned names such as `python@3`, `pypy@3`
  or `graalpy@3` (`setup-python@` is excluded)
- `python pin|install|find`, with or without `uv`
- `UV_PYTHON` and `pyenv` in any case, including `PYENV_VERSION`
- `python` followed by `=`, `==`, `>=`, `<=`, `>`, `<`, `~=` or `!=` and a digit,
  in any case, such as `python=3.N` or `python<4`, with or without spaces around
  the operator
- launcher spellings such as `py script.py`, `py -m pytest` or `py.exe`,
  in any case
- words starting with `tox` or `nox`, and the words `docker` and `podman`, in any case
- in decoded `run` text, `>`/`>>` redirects to the pin, `tee` (including `-a`),
  `cp`, `mv`, `install` or `ln` naming it as a separate argument, `dd of=PATH`,
  and `sed` with `-i[SUFFIX]`, a short cluster such as `-Ei`, or
  `--in-place[=SUFFIX]` and a pin file operand. The final slash-delimited
  component must equal `.python-version`. A source-only `cp` counts.
  A quoted sed script is one word. Redirections consume their targets before
  option scanning resumes. For example, `sed -n '1p' .python-version` passes
  the pin check.
- `python-version` unless preceded by `.`, `-` or a word character.
  The parsed matrix checks cover `matrix.python-version` values.

At the start of a line, the scan accepts `python-version:` or `UV_PYTHON:`
followed by the literal `3.14` or an inline singleton such as `["3.14"]`.
A `${{ matrix.python-version }}` reference there requires a literal matrix with
one or more Python versions that are all 3.14 in a job whose written and loaded
IDs are both unique within a sole block `jobs:` mapping; workflow-level or
colliding references receive no matrix credit. In an include-only matrix (no
ordinary non-control axis with a nonempty literal list; `exclude` is a control
and supplies no evidence), every `include` row is a standalone leg and must
supply the referenced version key (Consiliency/treesitter-chunker#963). When
valid ordinary axes exist, the referenced key must cover every surviving
original combination and every added `include` leg
(Consiliency/treesitter-chunker#981). For ordinary matrices, `exclude` runs
before `include` against nonempty subsets of original axes. An empty list
`exclude: []` removes nothing. Coverage fails for a malformed `exclude`, an
empty row in `exclude: [{}]`, or any exclusion with a key outside the original
axes, including a key supplied only by `include`. A valid exclusion on a
declared axis with an unmatched value removes nothing. Matched metadata
`include` rows may omit the key. Any `include` row matching no surviving
original combination creates an independent
standalone leg and must supply the key itself without inheriting from top axes
or other `include` rows. Empty final coverage fails. Declared top values and
explicit overrides are still checked, and malformed or empty axes receive no
credit. The ordinary proof requires exact non-computed string names and
rejects distinct names that collide under casefold across axes, controls,
rows, and the referenced key. Without `include` or `exclude` rows, coverage
uses direct axis membership. With controls, the local proof caps the original
axis product at 256, combined `exclude` and `include` rows at 256, product
times control rows at 16,384, and matched dimensions at 32. Matches compare
PyYAML-loaded values by exact type and value, with case-sensitive strings.
Each matched dimension must use uniform non-expression strings or strict
integers across its axis and the constraints that match on it. Unmatched axes
may hold values such as booleans or objects. Quote spelling-sensitive labels
consistently because PyYAML can load different unquoted spellings as the same
integer. Version values are checked separately. Budget excess or ambiguous
matches fail coverage. A list directly under a job's
`strategy.matrix.python-version` (using ordinary YAML mappings and string keys)
is accepted when the `python-version` key fits on one source line, the list is
a nonempty YAML sequence that may span multiple lines, and every item is a
literal `3.14` string or float. The scan still checks comments and other text
on those lines and after canonical settings.

Named exclusions include `pytest -p no:`, `mkdir -p`, `tar -cpf`, the platform
cache key `}}-py${{ matrix.python-version }}`, and `setup-python@`. The
`pytest -p no:` exclusion needs an earlier `pytest` in the same command;
decoded lines are scanned independently. The scan finds command starts after
`&&`, `||`, `;`, `|`, `&`, `(` and `)` on the line as written, before it
removes quotes and backslashes. A quoted or escaped operator and a redirection
such as `2>&1`, `>|` (with an optional numeric descriptor such as `1>|`), `&>`
or `&>>` start no command. This `>|` handling applies only to the `pytest`
command scope; the shell pin check above is unchanged. Treating adjacent `&>`
and `&>>` as combined redirections assumes Bash rather than shells where `&`
backgrounds the command and could hide a separate command; spaced `& >` still
starts a new command. An unterminated quote stops scope tracking for the rest
of that line, so later options on the same line keep their finding; a trailing
backslash leaves no later character on that line and does not carry scope to
the next line. This is a bounded textual heuristic: unquoted operators or
parentheses inside expressions or substitutions—such as
`pytest ${{ inputs.x || 'tests' }} -p no:one` or
`pytest $(cat args) -p no:one`—start a new span and report `-p` (move the
`-p no:…` plugin flag immediately after `pytest` instead). It cannot establish
arbitrary shell command identity or the semantics of nested expansions, and
`echo pytest -p no:x` also counts as excluded.

YAML anchors and aliases are not allowed in workflows.
`tests/test_release_hygiene_policy.py` checks this layout
(treesitter-chunker#502, treesitter-chunker#599).

The type gate compares complete messages and error codes, normalizing only
leading file locations. Literal values, numeric colons and backslashes inside
messages remain significant. For a diagnostic-format migration, measure and
reconcile the baseline from unchanged accepted code before candidate edits. A new
candidate's errors must be fixed or tracked separately. The baseline holds one
line per accepted error instance. The gate fails when mypy reports more instances
of a signature than the baseline holds lines for it (treesitter-chunker#594).
`--update` only removes lines and fails, leaving the file unchanged, when any
signature exceeds its count (treesitter-chunker#587). Run `--update` on Linux in
the locked environment that CI checks.

`[tool.mypy] python_version` follows the 3.14 floor, so the gate checks the
same target whichever interpreter runs it. Moving it from 3.12 to 3.14 added no
gate errors (treesitter-chunker#599). Release validation runs the same lint, format
and type commands as CI; `tests/test_type_gate_policy.py` checks the type
commands in `ci.yml`, `release.yml`, this file and the release checklist.

For broad behavior changes, run the platform-core and full tiers locally:

```bash
uv run --locked --all-extras python scripts/run_platform_core.py --platform linux
uv run --locked --all-extras python scripts/run_full_suite.py
```

The full and platform-core runners print pytest skip reasons. CI and release
validation also upload skip reports as artifacts. To write the same JSON report
locally, set `CHUNKER_PYTEST_SKIP_REPORT` to an output filename; missing
directories are created. Each row contains the pytest `nodeid` and `reason`.
On Linux, platform-core also prints the CPU model and usable logical CPU count
where available, and each pytest phase that takes at least one second.

Use representative full-suite coverage to find behavior gaps; do not use
unsupported coverage claims or a blanket 95% requirement. Coverage slices
under treesitter-chunker#69 are accepted by their stated behavior contracts
and named mutations.

### Verification scratch

Put verification and review scratch, such as disposable checkouts, virtual
environments and generated outputs, under the inherited disk `TMPDIR`. Create
it with `tempfile.TemporaryDirectory`, `tempfile.mkdtemp` or `mktemp -d`, never
a literal `/tmp` path, and remove disposable trees in `finally` or an `EXIT`
trap. pytest's `tmp_path` already follows `TMPDIR`. On shared hosts the system
temporary directory can be RAM-backed, and scratch left there exhausts memory.
Fallbacks such as `${TMPDIR:-/tmp}` count as a literal `/tmp` path.

`tests/test_scratch_root_policy.py` rejects literal `/tmp` and `/dev/shm`
roots in tracked Python, shell, PowerShell and JavaScript/TypeScript scripts,
tools and tests. It matches literal spellings only. It does not scan
`archive/`, which keeps historical helpers unchanged as evidence, generated
`site/` output, `tests/fixtures/`, or the product package `chunker/`.

### Platform checks

The POSIX SIGINT contract observes the actual CLI's return of parsed regular-file
fixture chunks, then signals it during a bounded Python pause installed by the
test harness. It drains both output pipes and reaps the child on success or
failure. This does not establish
interruption during arbitrary native parsing or blocked input reads.
Its readiness and shutdown bounds safeguard cleanup; they are not throughput
requirements. Windows deliberately skips this POSIX-only contract.

Reproduce a matrix failure with the narrow affected test before retrying CI.
Use explicit UTF-8 file I/O, portable paths, and robust process readiness
checks. Avoid assertions that depend on tight wall-clock limits.
The Python Unicode extraction fixture writes explicit UTF-8. The streaming
chmod-denial test exercises
actual POSIX read denial and cleanup; Windows deliberately skips it because
chmod does not provide a Windows ACL-denial contract.
Cached parallel checks verify persisted fixture chunks and actual warm cache
payload reuse. Performance observations belong in a controlled benchmark run.
File-hash checks compare actual fixture bytes with an independent SHA-256 oracle
across read sizes and input changes, without individual timing-ratio gates.
Concurrent configuration checks assert actual fixture results for every worker
using a preloaded configuration. They do not impose throughput or lock-wait
budgets, or claim concurrent configuration writes are supported.

Before pushing changes to configuration, paths, temporary files, extraction,
fallback logic, or export formatting, run the standing Windows preflight on the
candidate commit. In your worktree, write the unpushed commits to a file and
copy it to a Windows host:

```bash
git bundle create ../candidate.bundle origin/main..HEAD
```

In a clone on that host, check the commit out in its own worktree and run the
preflight there. Replace `PATH` and `SHA`. `git rev-parse HEAD` must print the SHA
of your candidate:

```powershell
git fetch origin
git fetch PATH\candidate.bundle HEAD
git worktree add --detach ..\preflight-SHA FETCH_HEAD
cd ..\preflight-SHA
git rev-parse HEAD
uv run --locked --all-extras python scripts/run_windows_preflight.py
```

Use the fleet's Linux and macOS preflights for broad regression confirmation
when those hosts are available. Hosted CI confirms the matrix; local checks
should discover ordinary regressions first.

## Boundary IR changes

The determinism gates cover all `SUPPORTED_BOUNDARY_LANGUAGES` with golden
snapshots, nonempty extraction checks, and a grammar/runtime pin assertion: the
minor-version ranges of Tree-sitter and language-pack, and the exact versions of
the required Python, JavaScript and TypeScript grammar wheels. For an intentional
IR change, regenerate on the locked stack:

```bash
uv run --locked --all-extras python scripts/regenerate_boundary_goldens.py
uv run --locked --all-extras pytest tests/test_boundary_ir_golden_snapshots.py tests/test_boundary_ir_determinism.py -q
```

Review the generated golden diff in the PR. Regeneration is idempotent:
running it a second time must produce no additional diff. Never hand-edit
goldens or change parser pins to make a failing gate pass. Explain consumer
impact using the [Boundary IR specification](docs/interface-boundary-spec.md).

## Documentation and releases

The CI `docs` check and the published
[documentation site](https://consiliency.github.io/treesitter-chunker/) build the
Sphinx sources in `docs/sphinx`:

```bash
uv run --locked --all-extras sphinx-build -b html docs/sphinx "$(mktemp -d)"
```

CI does not build the MkDocs site from the Markdown files in `docs/`, so check it
locally. Build into a temporary directory so tracked `site/` output stays clean:

```bash
uv run --locked --all-extras --with mkdocs --with mkdocs-material --with mkdocstrings-python mkdocs build --strict --site-dir "$(mktemp -d)"
```

Start user documentation in [README.md](README.md) and
[docs/index.md](docs/index.md).
For publication, follow [packaging](docs/packaging.md) and the
[release checklist](docs/development/RELEASE_CHECKLIST.md). Only the guarded
release workflow publishes the main package to PyPI.


CI routing (Consiliency/treesitter-chunker#647): the CI workflow owns the
`test`, three platform checks, `controlled-linux`, `policy`, `docs`, and
`CI gate` checks. Branch protection requires only `CI gate`. PRs that change only
lightweight prose skip the test, platform and `controlled-linux` lanes; every
other PR runs them all. Lightweight prose is root Markdown, `mkdocs.yml`, prose,
images and CSS under `docs/`, and Markdown under `plans/` and `specs/`; a PR with
only the last two also skips `docs`. `CHANGELOG.md`, `docs/sphinx/`,
`docs/interface-boundary-spec.md`, `docs/language-coverage.*` and
`docs/development/mypy-baseline.txt` run all lanes.
Stacked code PRs run the full 3-OS matrix, even when only prose differs from
their parent. Unknown paths, executable documentation and deleted build inputs
run all lanes. A valid Git pathname containing non-UTF-8 bytes runs all PR lanes,
even when its suffix looks like prose. The gate rejects failed, cancelled or unexpectedly skipped jobs.
`[skip ci]` leaves the gate pending, which blocks merge.

If the head fork was deleted, `changes` cannot classify the PR and `CI gate`
blocks the merge. When the event reports a missing head repository, the changes
log says the PR head repository no longer exists. If an older run still names
the fork, its rerun can fail fetching the head commit. Push the commits to a
live branch and open a new PR from that branch.

The daily schedule starts with a fresh Linux, macOS and Windows full suite on
each main SHA. Every third scheduled tick on that SHA also runs full. On other
ticks CI may reuse a completed, successful scheduled full run from this
repository on the exact commit, tree and workflow revision. Its completion
must precede the tick start by strictly less than 48 hours. A reused tick
always cites the original full and never refreshes its age.

The decision checks every required job, its runner label, the suite steps,
three full reports, three platform-core reports, documentation and recorded
tool inputs. The lockfile, project metadata, upstream grammar SHAs, hosted
image deployments, Python patch, Graphviz packages, Codecov CLI and platform
compiler/SDK observations must agree. GitHub refreshes its rollout record about
twice daily. A visible rollout or a record older than 10 hours requires full
coverage. At 03:17 UTC the record is typically about nine hours old. A rollout
that starts after the last refresh can reach a runner during a reused tick.
An intervening failure, cancellation, missing tick or evidence, unknown input,
API error during eligibility checks or drift selects full coverage. A failed or timed-out
decision also runs all tiers. Their results determine the gate. The gate
records the source and freshness. The changes job logs actual decision-job
runner-minutes, or null and the lookup error if timing is unavailable.

Moving hosted images and externally resolved tools can change between samples.
Reuse cannot establish today's environment. Fresh coverage at least every
third tick bounds that sampling interval. Manual CI dispatch always runs
`tests/` and `spec_tests/` on all three OSes with Python 3.14. Release owners
must still obtain release-specific full evidence for the exact candidate.
Interpreters stay fixed across events. Main publication builds its docs artifact
once for deployment; it does not run another test suite. Publication may coalesce
pending revisions while an active deploy finishes. A targeted three-OS cache
warmer and nightly maintain language-pack caches; eviction and a cold new key
can still require working upstream downloads.

**Coverage reporting** (Consiliency/treesitter-chunker#666): on Linux,
platform-core measures its selected tests against `chunker` and writes
`coverage.xml`. The Linux `platform` job uploads that file to Codecov as its
only coverage report. The upload also carries commit and CI metadata and the
list of tracked file names. The report covers the platform-core selection, not the full suite. On a PR the
job measures GitHub's synthetic merge checkout (the PR head merged into the
target tip), and the uploader attributes that report to the PR head SHA.

Uploads are tokenless: the workflow holds no Codecov credential, and the
repository has no `CODECOV_TOKEN` secret. Anyone can submit coverage for the
organization's public repositories, so treat the published numbers as
informational. The uploader's telemetry is disabled. An uploader that fails
its signature or checksum check stops without uploading. A failed, rejected or
timed-out upload marks only that step; the job continues and `CI gate` is
unaffected. Two exceptions remain. If GitHub cannot fetch the pinned action at
all, job set-up fails, as for every pinned action in the job. And the
five-minute step limit holds only while the job has time left: if the
`platform` job's own timeout expires during the upload, the runner cancels the
job instead of failing and continuing the step, and `CI gate` fails. `CI gate`
remains the sole required check.

What has been observed: on 2026-12-01 every sampled upload was rejected with
`Token required - not valid tokenless upload` while the upload step reported
success ([treesitter-chunker#813](https://github.com/Consiliency/treesitter-chunker/pull/813) ·
[Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/46561827976/job/142351216942)).
The scheduled uploads of 2026-12-04, 2026-12-05 and 2026-12-06 were rejected
the same way
([Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/47602962997/job/145935252123)).
On 2026-12-06, after the Codecov app was installed for this repository,
tokenless PR-head uploads were accepted
([Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/47684882086/job/146194115691)).
Codecov currently comments and posts a `codecov/patch` check on PRs whose
upload is processed; neither is required and neither affects merge. Also on
2026-12-06, a token-based upload was tried in treesitter-chunker#843 and
withdrawn after review found that the uploader's telemetry carried the token.

Codecov has accepted tokenless uploads from `main` since the scheduled run of
2026-12-07
([Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/47742307017/job/146376216532)).
This depends on the organization's Codecov setting that makes token
authentication not required for public repositories.

When to expect data: a PR that runs the platform job attempts one upload for
its head; a prose-only PR skips that job and uploads nothing. A scheduled run
that executes the suite, or a manual dispatch on main, can publish a main
snapshot; a scheduled tick that reuses an earlier full run uploads nothing.
A merge that lands between two snapshots can lack a measured base. When
Codecov reports a substitute base, the comparison is approximate. When nothing
shows which base was used, the delta is unavailable. Name the base whenever
you quote a delta whose base differs from the Git merge base or is not
disclosed. A missing result carries no numerical value and does not block
merge.

To check a comparison: open the `Upload coverage` step of the Linux platform
job and look for `Your upload is now queued for processing`. The line
`Upload queued for processing complete` proves nothing, because a rejected upload
prints it too. Look up the PR head SHA and the Git merge base in Codecov; then
open the PR comparison and check the SHAs it displays against those two. Codecov's
[comparison rules](https://docs.codecov.com/docs/comparing-commits) say when it
substitutes a base. Do not expect every nightly to publish, every PR to get a
comment, or a delta to be exact.

A failed nightly opens or updates a
`ci-nightly-failure` issue, but it cannot report a run that never started (for
example after a workflow edit GitHub rejects). GitHub also disables scheduled
workflows after 60 days without repository activity. After editing workflows,
or after a quiet period, check that the scheduled CI run still appears under
Actions, and run a manual full dispatch when in doubt.
