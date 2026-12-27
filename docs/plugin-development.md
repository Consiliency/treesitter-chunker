# Plugin Development

Plugins are an explicit extraction path through `PluginManager.chunk_file()`.
Registering one does not redirect top-level `chunk_file()`/`chunk_text()` or
the installed CLI, which use core extraction and `language_config_registry`.
A plugin also needs a parser for its language; registration alone does not
install a grammar.

## Create a Plugin

Save as `example_plugin.py`. This example customizes Python extraction using
the existing real parser, rather than inventing a new grammar identifier:

```python
from chunker.languages.plugin_base import LanguagePlugin

class ExamplePythonPlugin(LanguagePlugin):
    @property
    def language_name(self):
        return "python"

    @property
    def supported_extensions(self):
        return {".py"}

    @property
    def default_chunk_types(self):
        return {"function_definition", "class_definition"}

    @staticmethod
    def get_node_name(node, source):
        name = node.child_by_field_name("name")
        # `source` can be the whole file or one chunk, so don't slice it.
        return name.text.decode("utf-8") if name else None

    def process_node(self, node, source, file_path, parent_context=None):
        chunk = super().process_node(node, source, file_path, parent_context)
        if chunk is not None:
            chunk.metadata["example_label"] = self.config.custom_options.get(
                "example_label", "custom"
            )
        return chunk
```

The base implementation selects node types, creates `CodeChunk`, and applies
size filtering. `PluginConfig.max_chunk_size` defaults to `None`; call the
base `should_include_chunk()` before adding filters, rather than comparing a
line count to `None`. Override `create_chunk()` to customize chunk construction.
By default, a nested chunk's `parent_context` is the node type of the enclosing
chunk, such as `class_definition`, not the result of `get_node_name()`. Override
`get_context_for_children(node, chunk)` to return a name instead.

## Register and Use

Run this beside `example_plugin.py`, with a real `example.py` fixture:

```python
from pathlib import Path
from chunker import PluginManager, PluginConfig
from example_plugin import ExamplePythonPlugin

manager = PluginManager()
manager.registry.register(ExamplePythonPlugin)
chunks = manager.chunk_file(
    Path("example.py"), "python",
    config=PluginConfig(custom_options={"example_label": "checked"})
)
assert chunks and all(c.metadata["example_label"] == "checked" for c in chunks)
```

Loading a custom plugin directory imports and executes its Python modules;
use trusted plugin code.

Load built-ins with `manager.load_builtin_plugins()` and custom directories
with `manager.load_plugins_from_directory(Path(...))`, which returns the number
of classes it registered. It reads the `*.py` files directly in that directory,
except `base.py` and names that start with `_`, in no fixed order. Every concrete
plugin class visible in a file is registered, including imported ones, in
alphabetical order of the names they have in that file, and the last one for a
language wins. To subclass a built-in there, import its module
(`from chunker.languages import python as builtin_python`), not the class.

A file that fails to import is logged and skipped. Known limit
(treesitter-chunker#1048): if the directory has an `__init__.py`, some import errors,
such as a missing module or a syntax error, in a file named `<language>_plugin.py`
register an unusable plugin for that language, or raise `KeyError` if the language
already has one. Leave out the `__init__.py` to avoid this.

Register a replacement after built-ins when overriding a language. Successful
registration evicts that language's cached instance, so subsequent manager calls
use the replacement. Previously returned instances and calls already in progress
are not migrated.

Inspect registered languages with `manager.registry.list_languages()`. The
built-ins include no plugin for Go, Java, Ruby or TSX; use top-level
`chunk_file()` for these. Pass `"typescript"` explicitly for `.ts` files: both the
JavaScript and the TypeScript plugin claim them, and without a language the one
registered last gets them. With `load_builtin_plugins()` that can be either
(treesitter-chunker#1048). Without a language, `.tsx` files always go to the
JavaScript plugin.

## Configuration

```toml
# chunker.config.toml
[languages.python]
enabled = true
chunk_types = ["function_definition"]
min_chunk_size = 1
max_chunk_size = 200
example_label = "from-file"
```

Additional language keys become `custom_options`. There is no automatic
`[plugins.python]` schema or nested `custom_options` interpretation. Load the
file and pass the settings to the manager:

```python
from pathlib import Path
from chunker import ChunkerConfig

config = ChunkerConfig(Path("chunker.config.toml"))
chunks = manager.chunk_file(
    Path("example.py"), "python", config=config.get_plugin_config("python")
)
assert all(c.metadata["example_label"] == "from-file" for c in chunks)
```

Supported overrides include `CHUNKER_LANGUAGES_PYTHON_MIN_CHUNK_SIZE` and
`CHUNKER_LANGUAGES_PYTHON_EXAMPLE_LABEL`. They are applied while loading a file;
custom values remain strings. The application must explicitly apply plugin
directories and enabled-language selection. The manager does not enforce
`enabled` either: check `config.get_plugin_config("python").enabled` before you
call `chunk_file()`. See [configuration](configuration.md) and
[environment variables](environment_variables.md).

In the JavaScript and TypeScript plugins, an export with an immediate child
selected by `chunk_types` emits that child once, subject to the usual size
filters. The child's ID and span are preserved. Its `parent_context` comes from
the enclosing chunk, as determined by the tree walk. With the default chunk
types, top-level exports have an empty `parent_context`, and
`export const f = () => 42` still produces three distinct chunks for the export
statement, the variable declarator, and the arrow function.

## Test with Real Parsing

Save as `test_example_plugin.py` beside the plugin. Run using the locked
project environment
(`uv run --locked --all-extras pytest test_example_plugin.py`).

```python
from chunker import PluginManager
from example_plugin import ExamplePythonPlugin

def test_custom_plugin(tmp_path):
    source = tmp_path / "example.py"
    source.write_text("def hello():\n    return 1\n", encoding="utf-8")
    manager = PluginManager()
    manager.registry.register(ExamplePythonPlugin)
    chunks = manager.chunk_file(source, "python")
    assert len(chunks) == 1
    assert chunks[0].node_type == "function_definition"
    assert chunks[0].content == "def hello():\n    return 1"
    assert chunks[0].metadata["example_label"] == "custom"
```

The metadata assertion proves the custom hook ran. Testing top-level
`chunk_file()` here would exercise the core path and miss a broken plugin.

## Distribution and Language Support

A Python distribution can expose a plugin class, but current discovery scans
explicit directories; it does not automatically load setuptools entry points.
Import the installed class and register it, or load its directory explicitly.

For a new language, verify parser availability and node types with real
fixtures before selecting chunk types. See [language coverage](language-coverage.md)
for the difference between parser availability and verified extraction. Core
language changes belong in existing `LanguageConfig` registrations and their
tests; follow [CONTRIBUTING.md](https://github.com/Consiliency/treesitter-chunker/blob/main/CONTRIBUTING.md).

`ChunkRule` accepts `node_types`, `include_children`, `priority` and `metadata`;
it has no regex `pattern` or metadata-extractor callback. Implement application
classification in a hook or after extraction.

A plugin can offer optional Boundary IR semantic resolvers by overriding
`semantic_resolvers()` to return a tuple of `chunker.boundary.SemanticResolver`
objects. Registering the plugin does not apply them: pass
`manager.registry.get_semantic_resolvers("python")` to
`extract_boundary_ir(..., semantic_resolvers=...)`. The output then has schema
`3.1`, even if the tuple is empty. Resolvers must preserve syntax-only operation
without new mandatory services; see [Boundary IR](interface-boundary-spec.md).
