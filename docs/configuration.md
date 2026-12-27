# Configuration Reference

Chunker has two configuration interfaces. Their discovery, schemas and
consumers differ; loading a configuration object does not configure every API.

## CLI Configuration

`treesitter-chunker chunk` and `batch` load **TOML** through `cli.main.load_config`.
`--config PATH` selects one file explicitly. Otherwise discovery walks upward
from the input path (first path for batch), then checks `~/.chunkerrc`.
Batch stdin checks only the working directory and home, without walking
parents. A missing explicit config path is currently ignored.
It uses the first successfully loaded file; it does not merge a stack of files.
The conventional filename is `.chunkerrc`.

```toml
# .chunkerrc
chunk_types = ["function_definition", "class_definition"]
min_chunk_size = 1
max_chunk_size = 200
include_patterns = ["*.py"]
exclude_patterns = ["*/vendor/*"]
parallel_workers = 2
```

| Key | Consumer | Behavior |
| --- | --- | --- |
| `chunk_types` | `chunk`, `batch` | Filter extracted chunks by node type |
| `min_chunk_size` | `chunk`, `batch` | Minimum lines in returned chunks |
| `max_chunk_size` | `chunk`, `batch` | Maximum lines in returned chunks; filters rather than splits |
| `include_patterns` | `batch` | Include paths matching shell patterns |
| `exclude_patterns` | `batch` | Exclude paths matching shell patterns |
| `parallel_workers` | `batch` | Thread-pool size; defaults to CPU count |

Patterns are compared with the whole path as given or found, not relative to
the input folder. `batch src/` finds `src/vendor/a.py`, which `*/vendor/*`
excludes. `batch .` finds `vendor/a.py`, which needs the pattern `vendor/*`.

```bash
treesitter-chunker chunk example.py --lang python --config .chunkerrc --json
treesitter-chunker batch src/ --lang python --config .chunkerrc --parallel 2 --quiet --output-format jsonl
```

Explicit flags override the corresponding file values. These commands do not
interpret `[languages]` plugin settings, `${VAR}` expansion, or the
`ChunkerConfig` environment overrides. YAML/JSON files passed to these commands
are not supported. `cache_size`, `cache_enabled`, `log_level`, export settings
and memory limits are not consumed by this CLI loader.

### SQL dialect

A file name does not tell the dialect of SQL. Without a setting, `.sql` files have the
language `sql`, which is a generic grammar. If yours are PostgreSQL, say so in a
`.chunkerrc` in the root of the repository:

```toml
# .chunkerrc
[sql]
dialect = "postgres"   # "postgres" or "generic" (the default)
# Optional: other dialects for some files. The last match wins.
overrides = [{ path = "sqlite/**", dialect = "generic" }]
```

`.sql` files then have the language `postgres`, as with `--lang postgres`. See
[PostgreSQL](language-coverage.md#postgresql) for what that gives. To read PL/pgSQL
bodies, Boundary IR also needs `pip install 'treesitter-chunker[postgres]'`. Without
it, the output lacks the tables and functions that they use, and has a
`boundary.sql_unread` diagnostic for each of them.

This table is not only for `chunk` and `batch`. Everything that finds the language of a
local `.sql` file reads it: `boundary`, `extract_boundary_ir()`, the symbol graph,
`SemanticQuery`, `ZeroConfigAPI`, `VFSChunker`, the multi-language processor and the REST
API. A language that you name, as with `--lang sql`, always wins. `process_mixed_file()`
honors a primary language that is not empty for `.sql` files, also without a table.
`generic` gives the same result as no table at all: the multi-language processor, for
example, then guesses from the content if no language is named. Two cases differ:

- `PluginManager` has no plugin for PostgreSQL. It raises an error for these files.
- Files in a zip archive, in memory, behind a URL or in a `CompositeFileSystem` have no
  `.chunkerrc`, and stay `sql`.

**Which file decides.** For each `.sql` file, the nearest `.chunkerrc` with a `[sql]`
table, from the folder of the file upwards. That file decides alone: tables are not
merged. For a `.sql` file that is a symbolic link, the folder of the link counts. The
search ends at the first folder with `.git`, or at the top of the file system if there is
none. `--config` does not select this table. `~/.chunkerrc` counts only when the search
reaches the home folder. It is not a fallback for other files, as it is for the settings
above.

A `.chunkerrc` that is itself a symbolic link counts as if it had no `[sql]` table. A
warning names the link, its target is not opened, and the search goes on. Otherwise a
repository from someone else could make this reader open any file. `chunk` and `batch`
still follow the link for the settings above.

Boundary IR and the symbol graph never look above the path that you give them, or above
its folder if it is a file. So the result does not depend on where a copy of the
repository lies. `SemanticQuery`, `VFSChunker` with a folder as root and the REST API
never look above their root. Because of this, `chunk` and `boundary` can differ about a
file in one case: the `.chunkerrc` that decides is above the path that `boundary` gets.
For example, with the file above in the root of a repository, `chunk db/a.sql` reads
PostgreSQL, but `boundary db/` reads generic SQL. Run `boundary` on the root of the
repository instead.

**Patterns.** `path` is relative to the folder of its `.chunkerrc`, with `/` on all
systems. Upper and lower case differ. `*`, `?` and `[...]` match within one name, and
`**` matches any number of folders. Write `[[]` for the character `[` itself. A pattern
must match the whole path: `sqlite/**` matches all files in that folder, but `sqlite`
matches none. A pattern can have up to 4,096 characters.

**Errors.** An unknown key, a wrong value, a pattern that is too long, or one with a
backslash, `.`, `..`, an empty name, a `**` that is only a part of a name or a `[`
without a `]` in the same name raises `ConfigurationError`, which names the file.
`boundary` exits with status 1. A `.chunkerrc` that is not valid TOML is an error only if
it has a line with `[sql]`. One that cannot be read is an error too, because it could
have the table. All this is only checked if there is a `.sql` file without a named
language.

`boundary` reads only the `[sql]` table of a `.chunkerrc`. `repo`, `setup`, `debug` and
the auxiliary `python -m chunker.cli` commands do not read `.chunkerrc`. All these
commands have their own options; consult their `--help`.

## Plugin Configuration

`ChunkerConfig` supports TOML, YAML and JSON and provides `PluginConfig` objects that you pass to `PluginManager.chunk_file()`.
Calling `ChunkerConfig.find_config()` returns a path, or `None` if there is no
file; pass the path to the constructor to load it. Construction without a path
does not discover or load files or apply environment overrides. Calling
`config.load(path)` again replaces the plugin settings with those from the new
file and reapplies current environment overrides when enabled. If the load
fails, the previous path and settings remain active.

Discovery searches for `chunker.config.toml`, `.yaml`, `.yml` or `.json` in the
starting directory and its parents except the filesystem root, then
`~/.chunker/config.*`. It does not search `.chunkerrc` or `/etc/chunker`. Keep
only one of these files per directory: with several, the choice can change
between runs.

```toml
# chunker.config.toml
[chunker]
plugin_dirs = ["./plugins"]
enabled_languages = ["python"]

[chunker.default_plugin_config]
min_chunk_size = 1

[languages.python]
enabled = true
chunk_types = ["function_definition", "class_definition"]
min_chunk_size = 1
max_chunk_size = 200
```

```python
from pathlib import Path
from chunker import ChunkerConfig, PluginManager

config = ChunkerConfig(Path("chunker.config.toml"))
manager = PluginManager()
manager.load_builtin_plugins()
chunks = manager.chunk_file(
    Path("example.py"), "python", config=config.get_plugin_config("python")
)
print(len(chunks))
```

Plugin defaults are `enabled=True`, `chunk_types=None`, `min_chunk_size=1` and
`max_chunk_size=None`. `[chunker.default_plugin_config]` replaces them for
languages without settings of their own. It is not merged into a
`[languages.<name>]` table: keys missing there get the plugin defaults. For a
language missing from a non-empty `enabled_languages`, `get_plugin_config()`
returns `enabled=False`. Additional language keys become `custom_options`; they
only affect behavior when a plugin actually reads them. Unknown options are
not automatic implementations of progress, logging, memory or export controls.
Core `chunk_file()` and `chunk_text()` do not take a `ChunkerConfig` argument.
`PluginManager` also does not accept that object in its constructor; your
application must apply `plugin_dirs` and `enabled_languages` explicitly.
`PluginConfig.enabled` is not enforced by the manager; callers must check it
before invoking extraction.

## Environment Variables

When a file is loaded with `use_env_vars=True`, `ChunkerConfig` expands `${VAR}`
and `${VAR:default}`, parses plugin settings, then applies supported overrides.
See [Environment Variables](environment_variables.md) for the exact names.
Expansion produces strings; use numeric literals for numeric plugin settings,
or use the supported numeric environment overrides.

```python
from pathlib import Path
from chunker import ChunkerConfig

config = ChunkerConfig(Path("chunker.config.toml"), use_env_vars=False)
print(config.get_plugin_config("python"))
```

There is no general `config.validate()` method. File decoding and supported
constructor/method contracts provide validation; test the consuming plugin
with representative fixtures. TOML writing with `config.save()` uses the
included `tomli-w` dependency.

## See Also

- [CLI Reference](cli-reference.md)
- [Plugin Development](plugin-development.md)
- [API Reference](api-reference.md)
