# Detailed plan: make streaming chunk kinds match regular chunking for Scala, Clojure and SQL (treesitter-chunker#815)

Files owned: `chunker/core.py`, `tests/test_streaming_languages.py`, `CHANGELOG.md`, `docs/chunk-identity.md`, `docs/development/traceability-matrix.md`, `docs/development/xfail-inventory.md`.
Depends on: none. Audited base: `6d169ec5` (8.0.0). Subsequent merges through `18d08bc0` add only other plans.
Conflicts with: treesitter-chunker#678 may move imports in `chunker/core.py`. Coordinate the shared changelog heading with treesitter-chunker#812, treesitter-chunker#543, treesitter-chunker#357, treesitter-chunker#643 and treesitter-chunker#679. treesitter-chunker#593 and treesitter-chunker#594 also edit the changelog and xfail inventory. treesitter-chunker#594 owns the mypy baseline. The two treesitter-chunker#69 coverage slices edit a different table in the traceability matrix (coverage rows 15 and 17).

## Task
**Outcome served:** `chunk_file_streaming`, VFS streaming and `ParallelChunker(use_streaming=True)` use regular classification rules for Scala, Clojure and SQL. On this plan's valid UTF-8 fixtures, compare kinds, routes, definition IDs, occurrence IDs and parent links with regular chunking at the same identity path with metadata disabled.

treesitter-chunker#815: streaming and regular chunking differ for Scala methods, Clojure forms and SQL statement labels. For each language, compare the public streaming and regular output on a real-parser fixture, independently assert source bytes and the expected declaration kind, and make the two agree. Reverting the fix must fail the fixture.

## Research summary
The issue reproduces on base `6d169ec5`. Both walkers already select nodes through `_select_declaration` (`chunker/core.py:517-562`, called at `chunker/core.py:683` and `chunker/streaming.py:153`), which treesitter-chunker#813 introduced for Dart, R and Elixir. The regular walker `_walk` relabels Scala (`chunker/core.py:698-716`), SQL (`chunker/core.py:750-773`) and Clojure (`chunker/core.py:774-797`) inline. Move those three branches into `_select_declaration`. On the three reproduction fixtures, default streaming and metadata-disabled regular records have matching spans and differ in kinds, routes and derived IDs. Invalid UTF-8 can give different spans because regular extraction replaces invalid bytes before parsing. Opt-in retrieval can populate `symbol_id` on regular Scala methods while streaming leaves it unset.

### Reproduction (public API, base `6d169ec5`)
Run from the repository root:

```sh
.venv/bin/python - <<'EOF'
from chunker.core import chunk_file
from chunker.streaming import chunk_file_streaming
for lang, name in (("scala", "sample.scala"), ("clojure", "sample.clj"), ("sql", "sample.sql")):
    p = f"tests/fixtures/language_smoke/samples/{name}"
    print(lang, "regular  ", [(c.node_type, c.byte_start, c.byte_end) for c in chunk_file(p, lang, extract_metadata=False)])
    print(lang, "streaming", [(c.node_type, c.byte_start, c.byte_end) for c in chunk_file_streaming(p, lang)])
EOF
```

Output:

```text
scala regular   [('object_definition', 0, 106), ('method_definition', 19, 65), ('method_definition', 68, 104)]
scala streaming [('object_definition', 0, 106), ('function_definition', 19, 65), ('function_definition', 68, 104)]
clojure regular   [('defn', 0, 38), ('list_lit', 21, 37), ('defn', 40, 66), ('list_lit', 58, 65)]
clojure streaming [('list_lit', 0, 38), ('list_lit', 21, 37), ('list_lit', 40, 66), ('list_lit', 58, 65)]
sql regular   [('statement', 0, 56), ('create_table_statement', 0, 56), ('statement', 59, 96), ('select_statement', 59, 70)]
sql streaming [('statement', 0, 56), ('create_table', 0, 56), ('statement', 59, 96), ('select', 59, 70)]
```

A relabelled chunk also differs in `parent_route`, `qualified_route`, `definition_id`, `node_id` and `chunk_id`. A chunk nested inside one (the Clojure `list_lit` at 21-37) keeps its kind but differs in routes, IDs and `parent_chunk_id`. Further cases found with literal sources:

| Source | Regular | Streaming on base |
| --- | --- | --- |
| Scala `case class P(x: Int)` | `case_class_definition` | `class_definition` |
| Clojure `(def answer 42)`, `(defn- hidden [x] (inc x))` | `def`, `defn-` | `list_lit` |
| SQL `INSERT`, `UPDATE`, `DELETE`, `CREATE VIEW` | `insert_statement`, `update_statement`, `delete_statement`, `create_view_statement` | `insert`, `update`, `delete`, `create_view` |
| SQL `CREATE PROCEDURE p AS SELECT 1 GO` (root `ERROR` node 0-33) | `create_procedure_statement` | `ERROR` |

### Which side is right
Regular is right for all three. Its kinds are the tested contract: `tests/test_scala_language.py:77-80`, `tests/test_clojure_language.py:43-77`, `tests/test_sql_language.py:26-270` and `tests/test_cr_only_source_lines.py:265`. The docstring of `resolve_chunk_predicates` (`chunker/core.py:565-575`) says streaming selects the same node set. `VFSChunker` uses the streaming walker for `streaming=True` and for files over 10 MiB (`chunker/vfs_chunker.py:81-85`), so today one file changes kinds and IDs when it grows past 10 MiB.

### Consumer-visible change (needs a changelog entry)
Relabelled streaming chunks get new `node_type` values. They and their descendants get updated `parent_route`, `qualified_route`, `definition_id` and occurrence IDs (`node_id`/`chunk_id`). Children of chunks whose IDs change get new `parent_chunk_id` values. For example, the inner Clojure form at 21–37 keeps its own `list_lit` kind. With `include_retrieval_metadata=True`, a changed normalized kind updates `metadata["kind"]` and the kind embedded in `metadata["semantic_text"]`. Spans, content, lines and regular output are preserved. On this base the parallel cache bypasses all three languages in both modes because they lack `grammar_source` (`chunker/_internal/cache.py:182-185`).

### Prototype evidence
The change and tests below were run on a scratch copy of the package (`git archive HEAD chunker`, `PYTHONPATH` overlay).

- `tests/test_streaming_languages.py` with the extended Scala, VFS and parallel assertions: 38 passed on the prototype. With base `core.py`: 19 failed, 19 passed.
- `tests/test_scala_language.py tests/test_clojure_language.py tests/test_sql_language.py`: 44 passed. `tests/test_cr_only_source_lines.py tests/test_spans_roundtrip.py tests/test_multilang_vfs.py`: 89 passed.
- 59 inputs (34 smoke samples and 25 files in 12 Boundary IR fixture repos) yield 58 parsed files and one expected COBOL error per mode. The regular records are byte-identical before and after in both metadata modes. Default streaming records change only for `sample.scala`, `sample.clj` and `sample.sql`.
- Ruff and Black passed on the proposed source and extended tests. The base and prototype mypy runs both exited 0 with 1,994 diagnostic lines, the same 1,313 signatures and the same 18 baseline signatures already cleared on main. Keep the baseline with treesitter-chunker#594.

### Out of scope, found during research
Other inline `_walk` adjustments still differ in streaming: Haskell, C++ and Julia kind labels, Go `parent_context`, the R assignment span, Julia comment merging, the MATLAB `script` chunk, Vue `component_definition`, Svelte reactive statements and the Dart `widget_class` chunk (evidence: `probe.out`). Clojure definitions also get line-anchored routes (`defn:anon@1`) in both modes. This plan changes none of them.

## Changes

### `chunker/core.py` (modify)
- `_SCALA_METHOD_OWNERS`, `_SQL_STATEMENT_KINDS`, `_CLOJURE_DEFINING_FORMS` — add — module constants after `_ELIXIR_DECLARATIONS` (ends at `chunker/core.py:514`); they hold the sets now written inline in `_walk`.
- `_select_declaration` — modify — add three `elif` branches after the Elixir branch, before `return kind, node` (`chunker/core.py:562`), so both walkers share the relabelling.
- `_walk` — modify — delete the Scala branch (`chunker/core.py:698-716`) and the SQL and Clojure branches (`chunker/core.py:750-797`). The chain becomes `if language == "haskell"` / `elif language == "cpp"` / `elif language == "julia"`, followed by the R span comment. Leave the Haskell, C++, Julia and R code untouched.

Constants (black will put one form per line in the last set):

```python
_SCALA_METHOD_OWNERS = frozenset(
    {"class_definition", "trait_definition", "object_definition", "template_body"}
)
_SQL_STATEMENT_KINDS = frozenset({"insert", "update", "delete", "select"})
_CLOJURE_DEFINING_FORMS = frozenset(
    {
        "defn", "defn-", "def", "defmacro", "defprotocol", "deftype",
        "defrecord", "defmulti", "defmethod", "defonce", "defstruct",
    }
)
```

New branches (same rules as the deleted code; `node.parent` and `node.named_children` replace the `getattr` forms because every caller passes real Tree-sitter nodes):

```python
    elif language == "scala":
        if kind == "class_definition":
            # A case class starts with the `case` keyword.
            if node.children and node.children[0].type == "case":
                kind = "case_class_definition"
        elif kind == "function_definition":
            # A function inside a class, trait or object is a method.
            parent = node.parent
            while parent is not None:
                if parent.type in _SCALA_METHOD_OWNERS:
                    kind = "method_definition"
                    break
                parent = parent.parent
    elif language == "sql":
        if kind in _SQL_STATEMENT_KINDS or kind.startswith("create_"):
            kind = f"{kind}_statement"
        elif kind == "ERROR":
            # The grammar rejects some CREATE PROCEDURE/FUNCTION dialects.
            content = (
                source[node.start_byte : node.end_byte]
                .decode("utf-8", errors="replace")
                .lower()
            )
            if "create procedure" in content:
                kind = "create_procedure_statement"
            elif "create function" in content:
                kind = "create_function_statement"
    elif language == "clojure" and kind == "list_lit":
        # A list form led by a defining symbol takes that symbol as its kind.
        children = node.named_children
        if children and children[0].type == "sym_lit":
            form_name = (
                source[children[0].start_byte : children[0].end_byte]
                .decode("utf-8", errors="replace")
                .strip()
            )
            if form_name in _CLOJURE_DEFINING_FORMS:
                kind = form_name
    return kind, node
```

`source` may be an `mmap`; slicing it returns `bytes`, as the R and Elixir branches already rely on. The SQL `ERROR` check copies the node text once more in streaming. That is accepted: the chunk content for the same span is decoded anyway.

### `tests/test_streaming_languages.py` (modify)
- imports — modify — add `Path` from `pathlib`, `ParallelChunker` from `chunker.parallel`, `LocalFileSystem` from `chunker.vfs` and `VFSChunker` from `chunker.vfs_chunker`.
- `_assert_declarations` (`tests/test_streaming_languages.py:143-160`) — modify — add keyword `has_error=False` and assert `get_parser(language).parse(source).root_node.has_error is has_error`. The default keeps every existing call as strict as before.
- Six tests — add — literal kinds and byte offsets are the independent oracle; the helper then compares complete `asdict` records from both public APIs.

1. `test_scala_streaming_method_and_case_class_kinds(tmp_path)`. Source: `b"case class P(x: Int)\ntrait T { def f(a: Int): Int = a }\ndef top(n: Int): Int = n\n"`. Expected: `("case_class_definition", 0, case)`, `("trait_definition", 21, trait)`, `("method_definition", 31, method)`, `("function_definition", 56, top)`. Also assert `chunks[2].parent_chunk_id == chunks[1].chunk_id` and `chunks[2].qualified_route == ["trait_definition:T", "method_definition:f"]`. The top-level `def` is the control.
   In the same test, call `_assert_declarations` on each of two separate files. For `b"val o = new Runnable { def run(): Unit = () }"` expect `("val_definition", 0, source)` and `("method_definition", 23, b"def run(): Unit = ()")`. For `b"class C(x: Int = { def f = 1; f })"` expect `("class_definition", 0, source)` and `("method_definition", 19, b"def f = 1")`. The first method has only a `template_body` owner, the second only a `class_definition` owner.
2. `test_clojure_streaming_defining_form_kinds(tmp_path)`. Source: `b"(ns demo.core)\n(def answer 42)\n(defn- hidden [x] (inc x))\n"`. Expected: `("list_lit", 0, namespace)`, `("def", 15, value)`, `("defn-", 31, private)`, `("list_lit", 49, b"(inc x)")`. Also assert `chunks[3].parent_chunk_id == chunks[2].chunk_id` and `chunks[3].parent_route == ["defn-", "list_lit"]`.
3. `test_clojure_streaming_each_defining_form(tmp_path, form)`, parametrized over the eleven forms as bytes plus `b"defx"`. Source: `b"(" + form + b" thing 1)"`. Expected: one chunk `(kind, 0, source)`, where `kind` is the form name, or `"list_lit"` for `defx`.
4. `test_sql_streaming_statement_kinds(tmp_path)`. Source: the statements `CREATE TABLE t (a INTEGER)`, `INSERT INTO t (a) VALUES (1)`, `UPDATE t SET a = 2`, `DELETE FROM t`, `CREATE VIEW v AS SELECT a FROM t`, `DROP TABLE t` joined with `b";\n"`, then `b";\n-- note\n"`. Expected, in order: `("statement", 0, table)`, `("create_table_statement", 0, table)`, `("statement", 28, insert)`, `("insert_statement", 28, insert)`, `("statement", 58, update)`, `("update_statement", 58, update)`, `("statement", 78, delete)`, `("delete_statement", 78, b"DELETE")`, `("statement", 93, view)`, `("create_view_statement", 93, view)`, `("select_statement", 110, b"SELECT a")`, `("statement", 127, drop)`, `("drop_table", 127, drop)`, `("comment", 141, b"-- note")`. Also assert `chunks[10].parent_chunk_id == chunks[9].chunk_id` and `chunks[10].parent_route == ["statement", "create_view_statement", "select_statement"]`. `statement`, `drop_table` and `comment` are the controls.
5. `test_sql_streaming_rejected_routine_kinds(tmp_path, source, kind)`, parametrized: `(b"CREATE PROCEDURE p AS SELECT 1 GO", "create_procedure_statement")`, `(b"create function", "create_function_statement")`, `(b"DELIMITER //", "ERROR")`. First assert the parser's only root child is `("ERROR", 0, len(source))`. Then call `_assert_declarations(..., [(kind, 0, source)], has_error=True)`.
6. `test_smoke_samples_stream_like_regular(language, name, kinds)`, parametrized over `tests/fixtures/language_smoke/samples`: `("scala", "sample.scala", ["object_definition", "method_definition", "method_definition"])`, `("clojure", "sample.clj", ["defn", "list_lit", "defn", "list_lit"])`, `("sql", "sample.sql", ["statement", "create_table_statement", "statement", "select_statement"])`. Assert the streamed kinds equal `kinds`, each streamed chunk's bytes equal `source[byte_start:byte_end]`, and `[asdict(c) for c in streamed] == [asdict(c) for c in regular]` with `chunk_file(path, language, extract_metadata=False)`.

   In each sample case also compare complete `asdict` records from `VFSChunker(LocalFileSystem(str(path.parent))).chunk_file(path.name, language, streaming=True)` to `chunk_file(path, language, extract_metadata=False, identity_path=path.name)`. Compare `ParallelChunker(language, num_workers=1, use_cache=False, use_streaming=True).chunk_files_parallel([path])[path]` to the physical-path regular records. This exercises all three entry points with matching identity paths.

## Documentation impact
- `CHANGELOG.md` — add a `### Fixed` entry to the target release's unreleased section (9.0 by default). Describe regular classification in `chunk_file_streaming`, VFS streaming (including files over 10 MiB) and `ParallelChunker(use_streaming=True)` for Scala methods and case classes, Clojure defining forms and SQL statement kinds, including rejected `CREATE PROCEDURE` and `CREATE FUNCTION` text. Cite Consiliency/treesitter-chunker#815 and use the migration note below.
- `docs/chunk-identity.md` — append `## Streaming kinds for Scala, Clojure and SQL` after the section at `docs/chunk-identity.md:121`. Give old streaming kinds (`function_definition`, `class_definition`, `list_lit`, `select`, `create_table`, routine `ERROR`) and the corresponding regular kinds. Include the same migration note.
- Migration note for both documents: “Relabelled chunks get new kinds. Their routes, definition IDs and occurrence IDs change, as do those of their descendants. Children of chunks whose IDs change get updated parent links. With retrieval metadata enabled, a changed normalized kind also updates `metadata["kind"]` and `metadata["semantic_text"]`. Rechunk affected streamed Scala, Clojure and SQL collections and refresh stored retrieval records. Spans, content, lines and regular output are preserved.”
- `docs/development/traceability-matrix.md` — append three rows after Svelte in “Confirmed streaming differences”. Use `tests/fixtures/language_smoke/samples/sample.scala`, `sample.clj` and `sample.sql` from that directory. Copy each named sample's exact kind/byte tuples from “Reproduction” into the regular and streaming-at-audit columns. Use “streaming matches the listed regular output” as each disposition. Immediately below the table, identify `6d169ec5` as the audit commit for these three rows (treesitter-chunker#815). The previous four rows retain their `d0afb3d` audit.
- `docs/development/xfail-inventory.md` — modify — in the paragraph at `docs/development/xfail-inventory.md:126-131`, add that treesitter-chunker#815 aligned Scala methods and case classes, Clojure defining forms and SQL statement kinds.

## Dependencies & order
1. Take the “before” corpus snapshot under Verification. Add the tests and helper parameter first. Confirm 19 failed, 19 passed on unchanged `core.py`.
2. Change `chunker/core.py`. Confirm 38 passed.
3. Update the four docs.
4. [executive] Merge the fix and migration note together when the target accepts 9.0 changes, or earlier if the owner selects the 8.x option. Use `Closes Consiliency/treesitter-chunker#815` in the PR.

Either release order works for treesitter-chunker#543 and treesitter-chunker#815. If treesitter-chunker#543 enables caching for these grammars first, refresh the parallel cache or use `use_cache=False` when comparing development builds with the same installed version. The cache identity includes the distribution version and extraction mode (`chunker/_internal/cache.py:197`, `docs/chunk-identity.md:73`).

- [executive] File a follow-up issue for the differences listed under "Out of scope". Trigger: this plan is accepted.
- [executive] Confirm treesitter-chunker#815 closed after the PR merges. Trigger: merge.

## Verification
Check host and cgroup headroom first (at least 6 GiB available on the host and load below 22). Use the locked Python 3.14 environment. Run the affected test files serially.

```sh
.venv/bin/python -m pytest -p no:cacheprovider -q tests/test_streaming_languages.py
# 38 passed
for test in test_scala_language test_clojure_language test_sql_language test_cr_only_source_lines test_spans_roundtrip test_multilang_vfs test_core_span_consistency; do
    .venv/bin/python -m pytest -p no:cacheprovider -q "tests/$test.py" || exit 1
done
.venv/bin/python -m pytest -p no:cacheprovider -q tests/test_release_hygiene_policy.py::test_internal_phase7_docs_keep_maintainer_notices
.venv/bin/ruff check chunker/core.py tests/test_streaming_languages.py
.venv/bin/black --workers 1 --check chunker/core.py tests/test_streaming_languages.py
.venv/bin/python scripts/mypy_gate.py
# Exit 0. Compare with the merge base (18 already cleared on 6d169ec5). Run without --update.
git diff --check
```

The fold reran the proposed source against the language (44 passed), CR-only, span and VFS (89 passed), and core-span tests (18 passed). The release-hygiene check passed on the current docs. Rerun it after the doc edit. Base and prototype mypy reports from review have identical signature sets.

From a dedicated shell at the repo root before editing `core.py`, take the first snapshot. Use the same checkout, fixture paths and shell for the second. The tracked files in the 12 Boundary IR repos on this base are all source files.

```sh
audit=$(mktemp -d "${TMPDIR:?}/parity-815.XXXXXXXX")
trap 'rm -rf -- "$audit"' EXIT
cat > "$audit/corpus.py" <<'PY'
import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from chunker.core import chunk_file
from chunker.exceptions import LanguageNotFoundError
from chunker.streaming import chunk_file_streaming
from language_smoke import GOLDEN_LANGUAGES, SAMPLE_LANGUAGES

samples = Path("tests/fixtures/language_smoke/samples")
repos = Path("tests/fixtures/boundary_ir/repos")
corpus = {samples / name: lang for lang, name in SAMPLE_LANGUAGES.items()}
tracked = subprocess.check_output(["git", "ls-files", "--", str(repos)], text=True)
boundary = {Path(p): Path(p).relative_to(repos).parts[0] for p in tracked.splitlines()}
assert len(corpus) == 34 and len(boundary) == 25
assert set(boundary.values()) == set(GOLDEN_LANGUAGES)
corpus.update(boundary)
out = Path(__file__).parent
phase, = sys.argv[1:]
for mode in ("regular_plain", "regular_meta", "streaming"):
    records = {}
    for path, lang in corpus.items():
        try:
            chunks = (chunk_file_streaming(path, lang) if mode == "streaming" else
                      chunk_file(path, lang, extract_metadata=(mode == "regular_meta")))
            rows = [asdict(c) for c in chunks]
        except LanguageNotFoundError:
            if (lang, path) != ("cobol", samples / "sample.cob"):
                raise
            continue
        assert path != samples / "sample.cob", "expected COBOL refusal"
        records[path.as_posix()] = rows
    assert len(records) == 58
    dest = out / f"{phase}.{mode}.json"
    dest.write_text(json.dumps(records, sort_keys=True), encoding="utf-8")
    if phase == "after" and mode == "streaming":
        old = json.loads((out / "before.streaming.json").read_text(encoding="utf-8"))
        new = json.loads(dest.read_text(encoding="utf-8"))
        assert old.keys() == new.keys()
        changed = {p for p in old if old[p] != new[p]}
        assert changed == {(samples / name).as_posix() for name in ("sample.scala", "sample.clj", "sample.sql")}, changed
    print(phase, mode, "58 parsed, one expected COBOL refusal")
PY
PYTHONPATH="$PWD:$PWD/tests" .venv/bin/python "$audit/corpus.py" before
```

After the source edit run the second snapshot and compare both regular modes byte for byte. The script checks the exact default-streaming change set.

```sh
PYTHONPATH="$PWD:$PWD/tests" .venv/bin/python "$audit/corpus.py" after &&
    cmp "$audit/before.regular_plain.json" "$audit/after.regular_plain.json" &&
    cmp "$audit/before.regular_meta.json" "$audit/after.regular_meta.json"
```

Mutations. In a disposable copy apply one mutation to the fixed `core.py` at a time, run `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_streaming_languages.py` using the locked environment, then restore the fixed scratch file. Each listed test must fail:

| Mutation in `_select_declaration` | Must fail |
| --- | --- |
| M0: substitute the merge-base `chunker/core.py` in the scratch copy | all six new tests except the `defx` and `DELIMITER //` cases (19 failed) |
| M1: delete the Scala `function_definition` branch | `test_scala_streaming_method_and_case_class_kinds`, `test_smoke_samples_stream_like_regular[scala-...]` |
| M2: delete the Scala `class_definition` branch | `test_scala_streaming_method_and_case_class_kinds` |
| M3: remove `"defonce"` from `_CLOJURE_DEFINING_FORMS` | only `test_clojure_streaming_each_defining_form[defonce]` |
| M4: delete the SQL `_statement` suffix branch | `test_sql_streaming_statement_kinds`, `test_smoke_samples_stream_like_regular[sql-...]` |
| M5: delete the SQL `ERROR` branch | the procedure and function cases of `test_sql_streaming_rejected_routine_kinds` |
| M6: replace `parent.type in _SCALA_METHOD_OWNERS` with `True` | `test_scala_streaming_method_and_case_class_kinds` (top-level `def`) |
| M7: delete the Clojure branch | `test_clojure_streaming_defining_form_kinds`, eleven `each_defining_form` cases, `test_smoke_samples_stream_like_regular[clojure-...]` |
| M8: remove `"template_body"` from `_SCALA_METHOD_OWNERS` | `test_scala_streaming_method_and_case_class_kinds` (anonymous class, bytes 23–43) |
| M9: keep only `"trait_definition"` and `"template_body"` in that set, or keep only `"template_body"` | the same Scala test (constructor default, bytes 19–28) |

M0 fails on the streaming side only. M1 to M9 break both APIs together, so the literal oracle is essential. The original prototype log covers M0 to M7. The fold reran M8 and both M9 variants against the extended test, as recorded in the Scala owner-mutation log. Preserve the Clojure `sym_lit` guard. The review found no real-parser input where removing that guard alone changes a public record.

## Acceptance criteria
- [ ] `pytest -q tests/test_streaming_languages.py` reports 38 passed, including the six new tests.
- [ ] The three smoke-sample cases compare file, VFS and single-worker parallel streaming at matching identity paths. With base `core.py` restored (M0), the file reports 19 failed. Each variant of M1 to M9 fails its named test.
- [ ] Both corpus snapshots require `LanguageNotFoundError` for `sample.cob` in every mode and fail on every other exception. Both regular `cmp` commands pass for the other 58 files. Default streaming changes exactly `sample.scala`, `sample.clj` and `sample.sql`. Boundary IR goldens, parser pins, fact versions and the mypy baseline stay intact.
- [ ] `ruff check`, `black --check`, `scripts/mypy_gate.py` and `git diff --check` pass.
- [ ] `CHANGELOG.md`, `docs/chunk-identity.md`, `docs/development/traceability-matrix.md` and `docs/development/xfail-inventory.md` carry the entries listed under "Documentation impact".

## Owner decisions
[owner] Choose the release treatment before scheduling the merge. treesitter-chunker#813 shipped in 8.0.0. The changelog records previous regeneration or rechunk migrations under 6.0.0, 7.0.0 and 8.0.0.

- **Hold for 9.0 (conservative default).** Keep existing streaming IDs throughout 8.x. Merge the classification change and migration note for 9.0. Consumers rechunk affected streamed collections and refresh stored retrieval records at the major upgrade.
- **Ship in 8.x.** Publish the same fix and migration note in the next 8.x release. This would be the project's first documented rechunk outside a major release. Affected streaming consumers must migrate on that update.
- **Pin the difference.** Preserve the 8.x streaming kinds and IDs indefinitely. Replace the proposed relabelling with tests and docs that pin both sets of results. VFS can still switch kinds and IDs when a file grows past 10 MiB.

## Execution Policy
- execute: effort=medium, reason=one shared helper, verified prototype, identity-sensitive output
