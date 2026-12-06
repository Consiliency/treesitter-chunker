# Detailed plan: Appendix — per-finding classification table (treesitter-chunker#678, part f)

## Task

**Outcome served:** standalone: one reviewable table records, for each of the 123 TC001/TC002 findings measured on `6d169ec5`, whether the import moves or stays and the evidence for it.

Files owned: none. Depends on: nothing. Conflicts with: none.

This file is reference data for parts a to e (`plans/detailed-ruff-tc-imports-678-a.md` to `-e.md`). Part a generates its fixed ledger and named runtime witnesses from these rows. Preserve the path, rule, qualified import, decision, evidence and part columns when editing the table.

## Research summary

Produced by three read-only measurements on `git archive` copies of `6d169ec5`, described in part a:

1. `ruff check --select TC001,TC002 --ignore-noqa --output-format json .` gives the 123 rows: 115 in `chunker/`, 5 in `tests/`, 3 outside the CI ruff paths.
2. For each `chunker/` row, the imported name was removed from the module's globals in a process that had imported the 341 modules discovered by the original walker, and the annotations of every public-named callable defined in that module were re-evaluated. A `NameError` for that name gives the Evidence column; the Reach column is the widest way that callable is reachable. Part a now also imports `chunker.graph.cut`, `chunker.graph.xref` and `chunker.helpers.nearest_tests`. The two rows whose only evidence is a dataclass constructor (`NodeInfo`, `FileChunkResult`) were confirmed on the copy with every finding moved, where `inspect.signature` of the class raises.
3. For each `tests/` row, the four test files with a move were run with the move applied (they pass), and the fifth fails collection when moved.

Reach values:

| Reach | Meaning | Rows |
|---|---|---|
| `top` | needed by an object in `chunker.__all__` or `chunker.interfaces.__all__` | 16 |
| `exported` | needed by an object in another module's `__all__` (or inherited by one) | 64 |
| `public-name` | needed by a public-named callable that no `__all__` lists | 27 |
| `private` | used only by underscore-named callables or a local annotation | 8 |
| `pytest` / `test helper` | test file: pytest evaluates it / nothing evaluates it | 1 / 4 |
| `not linted` | outside the CI ruff paths (`.github/workflows/ci.yml:214`) | 3 |

Decision rule (part a): keep when Reach is `top`, `exported`, `public-name` or `pytest`; move when it is `private` or `test helper`. Totals: `chunker/` 107 keep and 8 move; `tests/` 1 keep and 4 move. Kept imports get `# noqa: TC00x  # public signature` (`# pytest signature` for the test row). No row is a re-export: none of the names is in the importing module's `__all__` or imported through that module by any tracked file or document.

Under owner alternative A, retain the registry binding alongside `top` and `exported` rows. Alternative B retains the 16 `top` rows plus at least `registry_contract.tree_sitter`, `language_plugin_contract.Node` and `language_plugin_stub.Node`. The phase-14 registry and phase-19 language-plugin tests read these signatures. Rerun those tests and remeasure the comparison before quoting adjusted counts.

## Changes

None — reference appendix.

## Documentation impact

None — internal reference, no doc footprint.

## Dependencies & order

Part a consumes the ledger and witness columns. Parts b to e take their rows from the Plan column. This appendix can land with the plan set.

## Verification

Regenerate the row list and compare counts (read-only):

```bash
RAYON_NUM_THREADS=2 .venv/bin/ruff check --no-cache --select TC001,TC002 --ignore-noqa --statistics .
# on 6d169ec5: 63 TC002, 60 TC001, Found 123 errors.
```

For a package keep, guard that binding alone and run `.venv/bin/python -B -m pytest -q -p no:cacheprovider tests/test_import_surface_oracle.py::test_public_signatures_resolve`. Require the Evidence callable (or dataclass constructor) in the failure. For the pytest keep, guard the `CodeChunk` import and run `.venv/bin/python -B -m pytest -q -p no:cacheprovider --collect-only tests/test_phase10_interface_compatibility.py`. Require a collection error resolving `sample_chunks`'s `CodeChunk` return annotation. The unmodified file collects five cases.

### Preflight and diff checks for parts c, d and e

Define this Bash function in the implementation shell. `before` prints only the owned filenames, one per line, after comparing the complete Ruff diagnostic multiset. `after` asserts that the branch changed exactly the owned tracked files and that every package file retained its AST. Start each part on a fresh branch from its required base. Run each check from the repository root.

```bash
tc_files() {
  RAYON_NUM_THREADS=2 .venv/bin/python -B - "$1" "$2" <<'PY'
import ast, json, re, subprocess, sys
from collections import Counter
from pathlib import Path

part, mode = sys.argv[1:]
counts = {"c": (32, 23), "d": (39, 31), "e": (32, 27)}
table = Path("plans/detailed-ruff-tc-imports-678-f.md").read_text(encoding="utf-8")
pattern = r"^\| `(chunker/[^`]+\.py):\d+` \| (TC00[12]) \| `([^`]+)` \|.* \| " + part + r" \|$"
expected = Counter(re.findall(pattern, table, re.M))
paths = sorted({path for path, _, _ in expected})
assert (expected.total(), len(paths)) == counts[part]
if mode == "before":
    cmd = [".venv/bin/ruff", "check", "--no-cache", "--select", "TC001,TC002",
           "--output-format", "json", *paths]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode == 1, (proc.returncode, proc.stderr)
    found = Counter(
        (Path(row["filename"]).relative_to(Path.cwd()).as_posix(),
         row["code"], row["message"].split("`")[1])
        for row in json.loads(proc.stdout)
    )
    assert found == expected, {"missing": expected - found, "unexpected": found - expected}
    print(*paths, sep="\n")
elif mode == "after":
    def git(*args):
        return subprocess.check_output(["git", *args])

    base = git("merge-base", "HEAD", "origin/main").decode().strip()
    changed = set(git("diff", "--name-only", "-z", base).decode().split("\0")) - {""}
    owned = set(paths)
    if part == "e":
        owned.update({"pyproject.toml", "tests/test_lint_path_policy.py"})
    assert changed == owned, {"missing": owned - changed, "extra": changed - owned}
    for name in paths:
        old = ast.dump(ast.parse(git("show", f"{base}:{name}")))
        assert old == ast.dump(ast.parse(Path(name).read_bytes())), name
    print(len(paths), "files: comments and layout only")
else:
    raise ValueError(mode)
PY
}
```

## Acceptance criteria

- [ ] The table has 123 rows: 115 under `chunker/`, 5 under `tests/`, 3 marked `not linted`.
- [ ] The rows with Plan `b`, `c`, `d` and `e` number 17, 32, 39 and 32.

## Owner decisions

None. See part a.

## Table

| File:line | Rule | Import | Reach | Decision | Evidence | Plan |
|---|---|---|---|---|---|---|
| `chunker/analysis/complexity.py:6` | TC002 | `tree_sitter.Node` | exported | keep | `ComplexityAnalyzer.calculate_complexity` | d |
| `chunker/analysis/coupling.py:5` | TC002 | `tree_sitter.Node` | exported | keep | `CouplingAnalyzer.analyze_coupling` | d |
| `chunker/analysis/semantics.py:5` | TC002 | `tree_sitter.Node` | exported | keep | `SemanticAnalyzer.analyze_semantics` | d |
| `chunker/context/extractor.py:9` | TC002 | `tree_sitter.Node` | exported | keep | `BaseContextExtractor.extract_dependencies` | d |
| `chunker/context/factory.py:6` | TC001 | `chunker.interfaces.context.ContextExtractor` | exported | keep | `ContextFactory.create_all` | d |
| `chunker/context/factory.py:7` | TC001 | `chunker.interfaces.context.ContextFilter` | exported | keep | `ContextFactory.create_all` | d |
| `chunker/context/factory.py:8` | TC001 | `chunker.interfaces.context.ScopeAnalyzer` | exported | keep | `ContextFactory.create_all` | d |
| `chunker/context/factory.py:9` | TC001 | `chunker.interfaces.context.SymbolResolver` | exported | keep | `ContextFactory.create_all` | d |
| `chunker/context/filter.py:6` | TC002 | `tree_sitter.Node` | exported | keep | `BaseContextFilter.is_relevant` | d |
| `chunker/context/languages/javascript.py:3` | TC002 | `tree_sitter.Node` | private | move | private helpers only | b |
| `chunker/context/languages/python.py:6` | TC002 | `tree_sitter.Node` | exported | keep | `PythonScopeAnalyzer.get_enclosing_scope` | d |
| `chunker/context/scope_analyzer.py:6` | TC002 | `tree_sitter.Node` | exported | keep | `BaseScopeAnalyzer.get_enclosing_scope` | d |
| `chunker/context/symbol_resolver.py:6` | TC002 | `tree_sitter.Node` | exported | keep | `BaseSymbolResolver.find_symbol_definition` | d |
| `chunker/contracts/language_plugin_contract.py:3` | TC002 | `tree_sitter.Node` | exported | keep | `ExtendedLanguagePluginContract.get_node_context` | c |
| `chunker/contracts/language_plugin_stub.py:1` | TC002 | `tree_sitter.Node` | exported | keep | `ExtendedLanguagePluginStub.get_node_context` | c |
| `chunker/contracts/registry_contract.py:6` | TC002 | `tree_sitter` | public-name | keep | `UniversalRegistryContract.get_parser` | c |
| `chunker/debug/interactive/chunk_debugger.py:11` | TC002 | `tree_sitter.Node` | private | move | private helpers only | b |
| `chunker/debug/interactive/chunk_debugger.py:15` | TC001 | `chunker.types.CodeChunk` | private | move | private helpers only | b |
| `chunker/debug/interactive/node_explorer.py:14` | TC002 | `tree_sitter.Node` | public-name | keep | `NodeInfo` (dataclass constructor) | b |
| `chunker/debug/interactive/node_explorer.py:14` | TC002 | `tree_sitter.Tree` | private | move | local annotation only | b |
| `chunker/debug/visualization/ast_visualizer.py:17` | TC002 | `tree_sitter.Node` | private | move | private helpers only | b |
| `chunker/debug/visualization/ast_visualizer.py:21` | TC001 | `chunker.types.CodeChunk` | exported | keep | `ASTVisualizer.visualize_file` | b |
| `chunker/debug/visualization/chunk_visualizer.py:14` | TC001 | `chunker.types.CodeChunk` | exported | keep | `highlight_chunk_boundaries` | e |
| `chunker/export/database_exporter_base.py:8` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `DatabaseExporterBase.add_chunks` | e |
| `chunker/export/formatters.py:6` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `FlatFormatter.format` | e |
| `chunker/export/graph_exporter_base.py:8` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `GraphExporterBase.add_chunks` | e |
| `chunker/export/json_export.py:8` | TC001 | `chunker.types.CodeChunk` | exported | keep | `JSONExporter.export` | e |
| `chunker/export/neo4j_exporter.py:9` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `Neo4jExporter.add_chunks` | e |
| `chunker/fallback/fallback_manager.py:6` | TC001 | `chunker.interfaces.fallback.FallbackReason` | public-name | keep | `FallbackManager.chunk_file` | e |
| `chunker/fallback/fallback_manager.py:7` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `FallbackManager.chunk_file` | e |
| `chunker/fallback/intelligent_fallback.py:21` | TC001 | `chunker.types.CodeChunk` | top | keep | `IntelligentFallbackChunker.chunk_text` | e |
| `chunker/fallback/sliding_window_fallback.py:17` | TC001 | `chunker.chunker_config.ChunkerConfig` | exported | keep | `SlidingWindowFallback.__init__` | e |
| `chunker/fallback/sliding_window_fallback.py:18` | TC001 | `chunker.interfaces.fallback.FallbackConfig` | exported | keep | `SlidingWindowFallback.__init__` | e |
| `chunker/hierarchy/builder.py:11` | TC001 | `chunker.types.CodeChunk` | exported | keep | `ChunkHierarchyBuilder.build_hierarchy` | e |
| `chunker/hierarchy/navigator.py:11` | TC001 | `chunker.types.CodeChunk` | exported | keep | `HierarchyNavigator.filter_by_depth` | e |
| `chunker/interfaces/base.py:10` | TC002 | `tree_sitter.Node` | top | keep | `ASTProcessor.process_node` | c |
| `chunker/interfaces/base.py:12` | TC001 | `chunker.types.CodeChunk` | top | keep | `ChunkingStrategy.chunk` | c |
| `chunker/interfaces/context.py:11` | TC002 | `tree_sitter.Node` | top | keep | `ContextExtractor.extract_dependencies` | c |
| `chunker/interfaces/debug.py:12` | TC002 | `tree_sitter.Node` | top | keep | `ASTVisualizer.highlight_nodes` | c |
| `chunker/interfaces/debug.py:14` | TC001 | `chunker.types.CodeChunk` | top | keep | `ASTVisualizer.visualize_with_chunks` | c |
| `chunker/interfaces/debug.py:16` | TC001 | `.query.Query` | top | keep | `QueryDebugger.debug_query` | c |
| `chunker/interfaces/debug.py:16` | TC001 | `.query.QueryMatch` | top | keep | `QueryDebugger.visualize_matches` | c |
| `chunker/interfaces/export.py:14` | TC001 | `chunker.types.CodeChunk` | top | keep | `RelationshipTracker.get_relationships` | c |
| `chunker/interfaces/fallback.py:14` | TC001 | `chunker.types.CodeChunk` | top | keep | `FallbackChunker.chunk_by_delimiter` | c |
| `chunker/interfaces/fallback_overlap.py:8` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `OverlappingFallbackChunker.chunk_with_asymmetric_overlap` | c |
| `chunker/interfaces/hierarchy.py:6` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `ChunkHierarchyBuilder.build_hierarchy` | c |
| `chunker/interfaces/incremental.py:9` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `ChangeDetector.classify_change` | c |
| `chunker/interfaces/metadata.py:7` | TC002 | `tree_sitter.Node` | exported | keep | `MetadataExtractor.extract_dependencies` | c |
| `chunker/interfaces/multi_language.py:8` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `MultiLanguageProcessor.cross_language_references` | c |
| `chunker/interfaces/optimization.py:7` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `ChunkBoundaryAnalyzer.suggest_merge_points` | c |
| `chunker/interfaces/performance.py:12` | TC002 | `tree_sitter.Node` | top | keep | `IncrementalParser.parse_incremental` | c |
| `chunker/interfaces/performance.py:14` | TC001 | `chunker.types.CodeChunk` | top | keep | `IncrementalParser.update_chunks` | c |
| `chunker/interfaces/query.py:10` | TC002 | `tree_sitter.Node` | top | keep | `QueryEngine.execute_query` | c |
| `chunker/interfaces/query.py:12` | TC001 | `chunker.types.CodeChunk` | top | keep | `QueryBasedChunker.merge_query_results` | c |
| `chunker/interfaces/query_advanced.py:8` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `ChunkQueryAdvanced.filter` | c |
| `chunker/interfaces/repo.py:9` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `FileChunkResult` (dataclass constructor) | c |
| `chunker/interfaces/rules.py:8` | TC002 | `tree_sitter.Node` | exported | keep | `CustomRule.extract_chunk` | c |
| `chunker/interfaces/rules.py:8` | TC002 | `tree_sitter.Tree` | public-name | keep | `RuleEngine.apply_rules` | c |
| `chunker/interfaces/rules.py:10` | TC001 | `chunker.types.CodeChunk` | exported | keep | `CustomRule.extract_chunk` | c |
| `chunker/interfaces/semantic.py:5` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `RelationshipAnalyzer.calculate_cohesion_score` | c |
| `chunker/interfaces/smart_context.py:7` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `ContextCache.get` | c |
| `chunker/interfaces/stubs.py:13` | TC002 | `tree_sitter.Node` | exported | keep | `ASTProcessorStub.process_node` | c |
| `chunker/interfaces/stubs.py:15` | TC001 | `chunker.types.CodeChunk` | exported | keep | `ASTVisualizerStub.visualize_with_chunks` | c |
| `chunker/interfaces/token.py:6` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `TokenAwareChunker.add_token_info` | c |
| `chunker/languages/go.py:3` | TC002 | `tree_sitter.Node` | public-name | keep | `GoChunker.extract_chunk_info` | d |
| `chunker/languages/go.py:5` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `GoChunker.merge_chunks` | d |
| `chunker/languages/go_plugin.py:3` | TC002 | `tree_sitter.Node` | exported | keep | `GoPlugin.extract_display_name` | d |
| `chunker/languages/java.py:3` | TC002 | `tree_sitter.Node` | public-name | keep | `JavaChunker.extract_chunk_info` | d |
| `chunker/languages/java.py:5` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `JavaChunker.merge_chunks` | d |
| `chunker/languages/java_plugin.py:3` | TC002 | `tree_sitter.Node` | exported | keep | `JavaPlugin.extract_display_name` | d |
| `chunker/languages/ruby.py:3` | TC002 | `tree_sitter.Node` | public-name | keep | `RubyChunker.extract_chunk_info` | d |
| `chunker/languages/ruby.py:5` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `RubyChunker.merge_chunks` | d |
| `chunker/languages/ruby_plugin.py:3` | TC002 | `tree_sitter.Node` | exported | keep | `RubyPlugin.extract_display_name` | d |
| `chunker/metadata/extractor.py:5` | TC002 | `tree_sitter.Node` | exported | keep | `BaseMetadataExtractor.extract_calls` | d |
| `chunker/metadata/factory.py:5` | TC001 | `chunker.interfaces.metadata.ComplexityAnalyzer` | exported | keep | `MetadataExtractorFactory.create_analyzer` | d |
| `chunker/metadata/factory.py:5` | TC001 | `chunker.interfaces.metadata.MetadataExtractor` | exported | keep | `MetadataExtractorFactory.create_both` | d |
| `chunker/metadata/languages/c.py:5` | TC002 | `tree_sitter.Node` | exported | keep | `CMetadataExtractor.extract_calls` | d |
| `chunker/metadata/languages/csharp.py:3` | TC002 | `tree_sitter.Node` | exported | keep | `CSharpMetadataExtractor.extract_signature` | d |
| `chunker/metadata/languages/go.py:5` | TC002 | `tree_sitter.Node` | exported | keep | `GoMetadataExtractor.extract_calls` | d |
| `chunker/metadata/languages/java.py:3` | TC002 | `tree_sitter.Node` | exported | keep | `JavaMetadataExtractor.extract_signature` | d |
| `chunker/metadata/languages/javascript.py:5` | TC002 | `tree_sitter.Node` | exported | keep | `JavaScriptMetadataExtractor.extract_calls` | d |
| `chunker/metadata/languages/kotlin.py:3` | TC002 | `tree_sitter.Node` | exported | keep | `KotlinMetadataExtractor.extract_signature` | d |
| `chunker/metadata/languages/php.py:3` | TC002 | `tree_sitter.Node` | exported | keep | `PhpMetadataExtractor.extract_signature` | d |
| `chunker/metadata/languages/python.py:5` | TC002 | `tree_sitter.Node` | exported | keep | `PythonMetadataExtractor.extract_calls` | d |
| `chunker/metadata/languages/ruby.py:3` | TC002 | `tree_sitter.Node` | exported | keep | `RubyMetadataExtractor.extract_signature` | d |
| `chunker/metadata/languages/rust.py:5` | TC002 | `tree_sitter.Node` | exported | keep | `RustMetadataExtractor.extract_calls` | d |
| `chunker/metadata/languages/signature_only.py:11` | TC002 | `tree_sitter.Node` | exported | keep | `SignatureOnlyMetadataExtractor.extract_calls` | d |
| `chunker/metadata/languages/swift.py:3` | TC002 | `tree_sitter.Node` | exported | keep | `SwiftMetadataExtractor.extract_signature` | d |
| `chunker/metadata/languages/typescript.py:6` | TC002 | `tree_sitter.Node` | exported | keep | `TypeScriptMetadataExtractor.extract_dependencies` | d |
| `chunker/metadata/languages/typescript.py:8` | TC001 | `chunker.interfaces.metadata.SignatureInfo` | exported | keep | `TypeScriptMetadataExtractor.extract_signature` | d |
| `chunker/metadata/metrics.py:5` | TC002 | `tree_sitter.Node` | exported | keep | `BaseComplexityAnalyzer.analyze_complexity` | d |
| `chunker/performance/enhanced_chunker.py:10` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `EnhancedChunker.chunk_file` | e |
| `chunker/performance/optimization/batch.py:14` | TC001 | `chunker.types.CodeChunk` | exported | keep | `BatchProcessor.process_batch` | e |
| `chunker/performance/optimization/incremental.py:6` | TC002 | `tree_sitter.Parser` | private | move | private helpers only | b |
| `chunker/performance/optimization/incremental.py:6` | TC002 | `tree_sitter.Tree` | exported | keep | `IncrementalParser.parse_incremental` | b |
| `chunker/query_advanced.py:17` | TC001 | `.types.CodeChunk` | top | keep | `AdvancedQueryIndex.add_chunk` | e |
| `chunker/repo/chunker_adapter.py:4` | TC001 | `chunker.types.CodeChunk` | public-name | keep | `Chunker.chunk` | e |
| `chunker/rules/builtin.py:3` | TC002 | `tree_sitter.Node` | exported | keep | `LanguageSpecificCommentRule.extract_chunk` | e |
| `chunker/rules/builtin.py:5` | TC001 | `chunker.types.CodeChunk` | exported | keep | `LanguageSpecificCommentRule.extract_chunk` | e |
| `chunker/rules/comment.py:5` | TC002 | `tree_sitter.Node` | exported | keep | `DocumentationBlockRule.extract_chunk` | e |
| `chunker/rules/custom.py:7` | TC002 | `tree_sitter.Node` | exported | keep | `BaseCommentBlockRule.extract_chunk` | e |
| `chunker/rules/engine.py:7` | TC002 | `tree_sitter.Node` | private | move | private helpers only | b |
| `chunker/rules/engine.py:7` | TC002 | `tree_sitter.Tree` | exported | keep | `DefaultRuleEngine.apply_rules` | b |
| `chunker/rules/engine.py:12` | TC001 | `.custom.BaseRegexRule` | private | move | private helpers only | b |
| `chunker/rules/regex.py:3` | TC002 | `tree_sitter.Node` | exported | keep | `RegionMarkerRule.extract_chunk` | e |
| `chunker/rules/regex.py:6` | TC001 | `chunker.types.CodeChunk` | exported | keep | `RegionMarkerRule.extract_chunk` | e |
| `chunker/semantic/analyzer.py:7` | TC001 | `chunker.types.CodeChunk` | exported | keep | `TreeSitterRelationshipAnalyzer.calculate_cohesion_score` | e |
| `chunker/sliding_window/error_safe_adapter.py:13` | TC001 | `chunker.types.CodeChunk` | exported | keep | `ErrorSafeSlidingWindowFallback.chunk_text` | e |
| `chunker/smart_context.py:18` | TC001 | `.types.CodeChunk` | top | keep | `InMemoryContextCache.get` | e |
| `chunker/strategies/adaptive.py:14` | TC002 | `tree_sitter.Node` | exported | keep | `AdaptiveChunker.chunk` | e |
| `chunker/strategies/composite.py:7` | TC002 | `tree_sitter.Node` | exported | keep | `CompositeChunker.chunk` | e |
| `chunker/strategies/composite.py:10` | TC001 | `chunker.types.CodeChunk` | exported | keep | `CompositeChunker.chunk` | e |
| `chunker/strategies/hierarchical.py:6` | TC002 | `tree_sitter.Node` | exported | keep | `HierarchicalChunker.chunk` | e |
| `chunker/strategies/semantic.py:5` | TC002 | `tree_sitter.Node` | exported | keep | `SemanticChunker.chunk` | e |
| `chunker/token/chunker.py:10` | TC002 | `tree_sitter` | exported | keep | `TreeSitterTokenAwareChunker.chunk` | e |
| `examples/custom_plugin_example.py:14` | TC002 | `tree_sitter.Node` | not linted | none | outside the CI ruff paths | none |
| `examples/test_config_processor_demo.py:12` | TC001 | `chunker.types.CodeChunk` | not linted | none | outside the CI ruff paths | none |
| `scripts/pytest_skip_report.py:9` | TC002 | `pytest` | not linted | none | outside the CI ruff paths | none |
| `tests/integration/phase9/base.py:14` | TC001 | `chunker.types.CodeChunk` | test helper | move | helper methods / nested function only | b |
| `tests/test_grammar_download.py:9` | TC001 | `chunker.contracts.download_contract.DownloadProgress` | test helper | move | helper methods / nested function only | b |
| `tests/test_phase10_interface_compatibility.py:30` | TC001 | `chunker.types.CodeChunk` | pytest | keep | fixture `sample_chunks` return annotation | b |
| `tests/test_phase15_base_extractor.py:6` | TC002 | `tree_sitter.Node` | test helper | move | helper methods / nested function only | b |
| `tests/test_phase15_languages.py:6` | TC002 | `tree_sitter.Node` | test helper | move | helper methods / nested function only | b |
