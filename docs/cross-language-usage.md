# Cross-Language Usage Guide

Tree-sitter Chunker can be used from any programming language through multiple integration methods.

## Integration Methods

### 1. Python Package (Native)

The package and its CLI need Python 3.14 or newer. For Python projects, use the
package directly:

```bash
python -m pip install treesitter-chunker
```

```python
from chunker import chunk_file, chunk_text, chunk_directory

# Chunk a file
chunks = chunk_file("example.py", language="python")

# Chunk text directly
chunks = chunk_text("function hello() { return 1; }", language="javascript")

# Chunk entire directory
if __name__ == "__main__":
    results = chunk_directory("src/", language="python", num_workers=2, use_cache=False)
```

### 2. Command-Line Interface (Any Language)

The CLI can be called from any language via subprocess/exec:

```bash
# Output as JSON for easy parsing
treesitter-chunker chunk file.py --lang python --output-format json

# Read from stdin
echo "def hello(): pass" | treesitter-chunker chunk --stdin --lang python --json

# Batch process with quiet mode
treesitter-chunker batch src/ --include "*.js" --output-format jsonl --quiet

# Minimal output format for easy parsing
treesitter-chunker chunk file.py --output-format minimal
# Output: file.py:1-3:function_definition
```

For symbols and relationships instead of chunks,
`treesitter-chunker boundary PATH` prints Boundary IR as JSON. See the
[Boundary IR commands](cli-reference.md#boundary-ir).

**CLI Output Formats:**
- `json` - Pretty-printed JSON
- `jsonl` - JSON Lines (one object per line)
- `minimal` - Simple format: `file:start-end:type`
- `csv` - CSV with headers (`batch` only)
- `table` - Rich table (`chunk` default); `batch` defaults to `summary`

**Example from Node.js:**
```javascript
const { execFile } = require('child_process');
const util = require('util');
const execPromise = util.promisify(execFile);

async function chunkFile(filePath, language) {
    const { stdout } = await execPromise(
        'treesitter-chunker', ['chunk', filePath, '--lang', language, '--quiet', '--json'],
        { maxBuffer: 256 * 1024 * 1024 } // Node's default is 1 MiB
    );
    return JSON.parse(stdout);
}
```

**Example from Go:**
```go
import (
    "os/exec"
    "encoding/json"
)

func chunkFile(filePath, language string) ([]Chunk, error) {
    cmd := exec.Command("treesitter-chunker", "chunk", filePath, 
                       "--lang", language, "--json")
    output, err := cmd.Output()
    if err != nil {
        return nil, err
    }
    
    var chunks []Chunk
    err = json.Unmarshal(output, &chunks)
    return chunks, err
}
```

### 3. REST API (HTTP)

The REST server lives in the source checkout; the main PyPI wheel includes
`chunker` and `cli`, but not the `api` package. The `api` extra supplies server
dependencies. Run from a checkout:
```bash
git clone https://github.com/Consiliency/treesitter-chunker.git
cd treesitter-chunker
uv sync --locked --all-extras

# Set a secret token before using filesystem-backed endpoints
# Supply TREE_SITTER_CHUNKER_API_TOKEN through your secret mechanism
export TREE_SITTER_CHUNKER_API_ROOT="$(pwd)"
uv run --locked uvicorn api.server:app --host 127.0.0.1 --port 8000
```

The API provides these endpoints:
- `GET /health` - Health check
- `GET /languages` - List accepted language names
- `POST /chunk/text` - Chunk source code text
- `POST /chunk/file` - Chunk a file (token required)
- `POST /graph/xref` - Build a cross-reference graph for files (token required)
- `POST /graph/cut` - Select part of a graph around seed nodes
- `POST /nearest-tests` - Find tests for symbols (token required)
- `POST /export/postgres` - Export a repository to PostgreSQL (token required)

Request bodies over 1 MiB get status 413. The running server describes all
request fields at `/docs`.

**Example requests:**

```bash
# Chunk text
curl -X POST http://localhost:8000/chunk/text \
  -H "Content-Type: application/json" \
  -d '{
    "content": "def hello():\n    print(\"Hello!\")",
    "language": "python"
  }'

# Chunk a file relative to TREE_SITTER_CHUNKER_API_ROOT; token required
curl -X POST http://localhost:8000/chunk/file \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TREE_SITTER_CHUNKER_API_TOKEN" \
  -d '{
    "file_path": "examples/example.py",
    "language": "python"
  }'
```

The source `api/examples/` clients need changes before their `/chunk/file`
calls work; see [Examples Repository](#examples-repository).

### 4. Docker Container

Build a CLI image for your deployment using the recipe in the
[deployment guide](development/DEPLOYMENT.md#containers). There is no current
container publication workflow, and the main wheel does not include the REST
server. Do not assume a GHCR `latest` tag provides either.

### 5. Language-Specific Bindings (Future)

There are no native bindings today, and none are scheduled. Possible forms:
- **JavaScript/TypeScript**: npm package using N-API
- **Go**: Module using CGO or exec wrapper
- **Rust**: Crate using PyO3 or native tree-sitter
- **Java**: JAR using JNI or ProcessBuilder

## API Response Format

The REST server returns this wrapper. CLI `chunk --json` returns an array of
chunk objects; Python functions return `CodeChunk` objects (directory helpers
return a mapping). Do not assume these interfaces share a response shape:

```json
{
  "chunks": [
    {
      "node_type": "function_definition",
      "start_line": 2,
      "end_line": 6,
      "content": "def hello(self, name):\n        ...",
      "parent_context": "class_definition",
      "size": 5
    }
  ],
  "total_chunks": 1,
  "language": "python"
}
```

`parent_context` is the node type of the enclosing chunk, not its name. It is an
empty string at top level.

## Filtering Options

`POST /chunk/text` and `POST /chunk/file` accept these fields:
- `min_chunk_size` - Minimum lines per chunk
- `max_chunk_size` - Maximum lines per chunk
- `chunk_types` - List of node types to include

CLI equivalents are `--min-size`, `--max-size` and `--types`. Core Python
functions do not accept those filter keywords; filter returned chunks yourself.

## Performance Considerations

1. **CLI**: Has startup overhead, best for batch operations
2. **API**: Keep server running for multiple requests
3. **Docker**: Additional container overhead, but good isolation
4. **Python package**: Runs in your process, without process startup or HTTP overhead

## Error Handling

Check exit status, stderr **and the decoded payload**. `chunk` and `batch` print
processing errors on stderr, also with `--quiet`, and exit with a nonzero
status. JSON output is then still valid: `[]`, or for `batch` the chunks of the
files that worked. Usage errors, such as a missing file for `chunk`, print no
JSON. With JSON output, a file with an unknown extension and no `--lang` only
gives a warning on stderr and exit status 0, so check for an empty result too.
REST clients should check HTTP status and the response schema.

## Examples Repository

The source `api/examples/` clients are illustrative. None of them sends the
Bearer header shown above, so add it before you call `/chunk/file`.
`curl_examples.sh` also sends an absolute path, which the server rejects with
status 400: put the file under `TREE_SITTER_CHUNKER_API_ROOT` and send its
relative path.

- `client.py` - Python API client
- `client.js` - Node.js API client
- `client.go` - Go API client
- `curl_examples.sh` - Shell/curl examples

## Supported Languages

Run `treesitter-chunker languages` or `GET /languages` to list the accepted
language names, for example `cpp` and `csharp`. The list has about 370 names. It
shows which parsers are available, not which languages give chunks: some return
an empty result without an error. See [Language coverage](language-coverage.md),
and test your language with a real file.

Common languages that give chunks include:
- Python, JavaScript, TypeScript, Go, Rust
- Java, C, C++, C#, Ruby, PHP
- Swift, Kotlin, Scala, Haskell

## Configuration

`chunk` and `batch` read TOML `.chunkerrc` files. Python plugin configuration
uses `ChunkerConfig`; REST filters come from the request. See
[Configuration](configuration.md) for the separate consumers.

```toml
# .chunkerrc: consumed by CLI chunk/batch
min_chunk_size = 1
max_chunk_size = 100
chunk_types = ["function_definition", "class_definition"]
```

## Dockerfile line endings

Dockerfile instructions continued with a backslash can use LF or CRLF line
endings. This applies to `chunk_file`, `chunk_text`, `chunk_file_streaming`,
standard and streaming `VFSChunker`, `DockerfilePlugin.chunk_file`, and
`EnhancedChunker`. For example, a three-line `RUN` remains one instruction.
Its content and byte span include the original line endings between its lines.

`chunk_file_streaming` parses LF Dockerfiles directly from the mapped file;
streaming `VFSChunker` reads the whole file into memory first. For a Dockerfile
containing CRLF, parsing needs a temporary LF copy to recognize continuations.
When either version of a changed Dockerfile contains CRLF,
`EnhancedChunker.chunk_file_incremental` reparses the whole file.
