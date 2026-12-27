# Environment Variables Configuration

The Tree-sitter Chunker supports environment variables for configuration in two ways:

1. **Variable expansion in config files** - Use `${VAR}` syntax in configuration files
2. **Override configuration values** - Use `CHUNKER_*` environment variables

These expansion and override features belong to `ChunkerConfig` when it loads
a file, and to applications that pass the resulting settings to plugin APIs. They do not configure the
`chunk`/`batch` CLI TOML loader or direct `chunk_file()` calls. See
[Configuration](configuration.md).

## CLI and Grammar Discovery

`CHUNKER_QUIET` suppresses CLI configuration-load warning messages; it is not
a guarantee of error-free stdout.

`CHUNKER_GRAMMAR_BUILD_DIR` adds a native grammar discovery directory for
development/testing. It is also the default build directory of
`treesitter-chunker setup grammars`, `status` and `clean`, which then use the
sibling directory `grammars` for sources, and of the two scripts below. `clean`
deletes the whole build directory, `clean --sources` the whole `grammars` directory
and `clean --all` both, so do not keep other files there. The variable does
not bypass compatibility checks or change the pinned installed parser stack.
Like every scan directory it confers no trust: a library found there is used
only under an [approved pin](grammar_management.md#approved-pins)
(treesitter-chunker#362), and a pin file inside it is rejected. `XDG_CONFIG_HOME`
(Linux) and `APPDATA` (Windows) set the location of the user-config pin file.

`TREE_SITTER_LANGUAGE_PACK_CACHE_DIR`, `TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL`
and `TREE_SITTER_LANGUAGE_PACK_TLS_ROOTS` set the cache directory, download
mirror and TLS roots for language-pack parsers. See
[Packaging](packaging.md#prewarm-a-slow-or-offline-installation).

`CHUNKER_WHEEL_LANGS` selects comma-separated languages, without spaces, for the
auxiliary `scripts/fetch_grammars.py` and `scripts/build_lib.py` workflows. They
support only `python`, `javascript` and `rust`; the default is all three. Both
scripts exit non-zero for unknown languages or failed fetches. The build script
also exits non-zero if a build fails or produces no library. The installed CLI
uses the release's parser pairing independently of this variable.

`BuildSystem.build_wheel()` in `chunker.build.builder` also reads
`CHUNKER_WHEEL_LANGS`, but skips unavailable languages. If
`CHUNKER_BUILD_VERBOSE` is not empty, it prints the selected languages and
compile errors. `CHUNKER_BUILD_TIMEOUT` limits that class's compiler run on
Linux and macOS, in whole seconds (default: no limit).

## Variable Expansion in Config Files

You can use environment variables directly in your configuration files using the `${VAR}` or `${VAR:default}` syntax. If a variable is unset and has no default, a warning is logged and the text `${VAR}` stays in the value.

### Basic Syntax

```toml
[chunker]
plugin_dirs = ["${HOME}/.chunker/plugins", "${CUSTOM_PLUGIN_DIR}"]
```

### With Default Values

```toml
[chunker.default_plugin_config]
example_label = "${EXAMPLE_LABEL:custom}"  # Custom option string; plugin must consume it
```

### Examples

```yaml
# YAML example
chunker:
  plugin_dirs:
    - ${HOME}/.chunker/plugins
    - ${CHUNKER_PLUGINS:/opt/chunker/plugins}
  
languages:
  python:
    max_chunk_size: 500
```

```json
{
  "chunker": {
    "plugin_dirs": ["${HOME}/.chunker/plugins", "${WORK_DIR}/plugins"]
  }
}
```

## Configuration Overrides

Environment variables with the `CHUNKER_` prefix override configuration values when `ChunkerConfig` loads a file. A later change takes effect at the next `load()`; `ChunkerConfig()` without a file ignores them. Write comma-separated languages and chunk types without spaces.

### Global Settings

| Environment Variable | Description | Example |
|---------------------|-------------|---------|
| `CHUNKER_ENABLED_LANGUAGES` | Comma-separated list of enabled languages | `python,rust,javascript` |
| `CHUNKER_PLUGIN_DIRS` | Comma-separated list of plugin directories. Use absolute paths: `~` is not expanded, and relative paths are not resolved against the config file | `/path/one,/path/two` |

### REST API Security

The optional FastAPI server is safe-by-default but must be configured before
filesystem-backed endpoints can serve requests.

| Environment Variable | Description | Example |
|---------------------|-------------|---------|
| `TREE_SITTER_CHUNKER_API_TOKEN` | Required Bearer token for `/chunk/file`, `/graph/xref`, `/export/postgres`, and `/nearest-tests` | `change-me` |
| `TREE_SITTER_CHUNKER_API_ROOT` | Canonical root for relative filesystem paths; defaults to the process working directory | `/srv/source` |
| `TREE_SITTER_CHUNKER_API_CORS_ORIGINS` | Comma-separated allowed browser origins, read when the server starts; `*` is ignored | `https://app.example.com` |
| `TREE_SITTER_CHUNKER_POSTGRES_HOSTS` | Exact comma-separated host allowlist for direct Postgres exports; replaces the default `localhost,127.0.0.1,::1` | `db.internal,localhost` |

The API rejects absolute paths, `..` traversal, and symlink escapes.
`/graph/xref` detects each file's language by extension using the same rules
as `/chunk/file`. An existing file with an unknown extension makes the entire
xref request return HTTP 400 before any file is parsed. If a detected language
has no available parser, xref returns HTTP 400 naming the file and language.
Paths that do not exist or are not regular files are skipped without an error.

`/graph/cut` accepts the graph's `nodes` and `edges` directly and returns a
bounded subgraph around the supplied seed IDs. Omitted or null `params.radius`
and `params.budget` default to 2 hops and 200 nodes, respectively. Radius 0
limits candidates to the seeds. Budget 0 returns an empty graph. Negative
bounds produce HTTP 422.

### Default Plugin Configuration

| Environment Variable | Description | Example |
|---------------------|-------------|---------|
| `CHUNKER_DEFAULT_PLUGIN_CONFIG_MIN_CHUNK_SIZE` | Default minimum chunk size | `5` |
| `CHUNKER_DEFAULT_PLUGIN_CONFIG_MAX_CHUNK_SIZE` | Default maximum chunk size | `1000` |

### Language-Specific Settings

For a language whose name has no underscore, you can set the variables below. Configure other languages, such as `c_sharp`, in the file: `CHUNKER_LANGUAGES_C_SHARP_...` is read as language `c`.

| Environment Variable Pattern | Description | Example |
|----------------------------|-------------|---------|
| `CHUNKER_LANGUAGES_<LANG>_ENABLED` | `true` (any case) enables the language, any other value (also `1`) disables it. `PluginManager` does not enforce this; your application must check it | `CHUNKER_LANGUAGES_PYTHON_ENABLED=true` |
| `CHUNKER_LANGUAGES_<LANG>_MIN_CHUNK_SIZE` | Minimum chunk size | `CHUNKER_LANGUAGES_RUST_MIN_CHUNK_SIZE=10` |
| `CHUNKER_LANGUAGES_<LANG>_MAX_CHUNK_SIZE` | Maximum chunk size | `CHUNKER_LANGUAGES_RUST_MAX_CHUNK_SIZE=500` |
| `CHUNKER_LANGUAGES_<LANG>_CHUNK_TYPES` | Comma-separated chunk types | `CHUNKER_LANGUAGES_PYTHON_CHUNK_TYPES=function_definition,class_definition` |

A language with any setting of its own, from the file or from these variables, does not use the default plugin configuration. Repeat every value that it needs.

### Custom Language Options

Custom language overrides are stored as strings in `custom_options`; a plugin
must consume them to affect behavior:

```bash
# custom_options["example_label"] becomes "from-env"
export CHUNKER_LANGUAGES_PYTHON_EXAMPLE_LABEL=from-env
```

The string `"false"` counts as true in a plain Python truth test. Set boolean options, such as `include_tests` of the Rust plugin, in the configuration file.

## Usage Examples

### Example 1: Development vs Production

```bash
# Development environment
export CHUNKER_ENABLED_LANGUAGES=python,rust,javascript,c,cpp
export CHUNKER_DEFAULT_PLUGIN_CONFIG_MIN_CHUNK_SIZE=1

# Production environment
export CHUNKER_ENABLED_LANGUAGES=python,rust
export CHUNKER_DEFAULT_PLUGIN_CONFIG_MIN_CHUNK_SIZE=5
# Python has its own settings, so the default minimum does not apply to it
export CHUNKER_LANGUAGES_PYTHON_MIN_CHUNK_SIZE=5
export CHUNKER_LANGUAGES_PYTHON_MAX_CHUNK_SIZE=1000
```

### Example 2: CI/CD Pipeline

```yaml
# GitHub Actions example
env:
  CHUNKER_ENABLED_LANGUAGES: python,javascript
  CHUNKER_PLUGIN_DIRS: ${{ github.workspace }}/plugins
  CHUNKER_LANGUAGES_PYTHON_MIN_CHUNK_SIZE: 10
```

### Example 3: Docker

```dockerfile
# Dockerfile
ENV CHUNKER_ENABLED_LANGUAGES=python,rust
ENV CHUNKER_DEFAULT_PLUGIN_CONFIG_MAX_CHUNK_SIZE=2000

# Or in docker-compose.yml
services:
  chunker:
    environment:
      - CHUNKER_ENABLED_LANGUAGES=python,rust,javascript
      - CHUNKER_PLUGIN_DIRS=/app/plugins,/opt/plugins
```

### Example 4: Shell Script

```bash
#!/bin/bash

# Configure chunker for large files
export CHUNKER_DEFAULT_PLUGIN_CONFIG_MAX_CHUNK_SIZE=5000
export CHUNKER_LANGUAGES_PYTHON_MAX_CHUNK_SIZE=3000

# Available as ${CUSTOM_PLUGINS} in the configuration file
export CUSTOM_PLUGINS=/opt/custom-chunker-plugins

# These variables affect a PluginManager configured from a loaded file.
# The installed chunk/batch commands do not consume them.
```

## Precedence Order

When multiple configuration sources are present, they are applied in this order:

1. Default values in code
2. Configuration file values
3. Environment variable expansion in config files (`${VAR}`)
4. Environment variable overrides (`CHUNKER_*`)

This means environment variable overrides have the highest precedence.

## Disabling Environment Variables

If you need to disable environment variable support (e.g., for security reasons), you can do so programmatically:

```python
from pathlib import Path
from chunker.chunker_config import ChunkerConfig

# Load config without environment variable support
config = ChunkerConfig(Path("chunker.config.toml"), use_env_vars=False)
```

## Debugging

To list the supported override variables:

```python
from chunker.chunker_config import ChunkerConfig

# Get information about supported environment variables
env_info = ChunkerConfig.get_env_var_info()
for var, description in env_info.items():
    print(f"{var}: {description}")
```

The list does not show which variables are set. The `chunker.chunker_config` logger reports each applied override at INFO level.

## Best Practices

1. **Use descriptive variable names**: When using custom environment variables in config files, use clear names like `${CHUNKER_WORKSPACE}` instead of `${DIR}`

2. **Provide defaults**: Always provide sensible defaults using the `${VAR:default}` syntax

3. **Document your variables**: If you're using custom environment variables, document them in your project

4. **Validate values**: Supported numeric override fields are converted to integers, and any other value makes loading fail with `ValueError`; `${VAR}` expansion itself remains a string

5. **Security**: Be cautious about accepting environment variables from untrusted sources, especially in production environments
