# Repository-Level Processing

This module finds, reads and chunks the source files of a whole repository.

- `RepoProcessorImpl` walks a directory and chunks every supported file.
- `GitAwareProcessorImpl` adds Git ignore rules, incremental runs and Git history. `tsc repo process` uses it.

## Key Features

### 1. **Scalable Processing**
- Parallel processing with a configurable number of threads
- Iterator-based processing for large repositories
- Optional progress bar (`show_progress`)

### 2. **Git Integration** (`GitAwareProcessorImpl`)
- Incremental processing (only changed files)
- Leaves out files that Git ignores (see [Gitignore Support](#gitignore-support))
- Tracks file history and changes
- Saves the last processed commit as the checkpoint for the next run

### 3. **Smart File Detection**
- Automatic language detection from extensions: `.py`, `.js`, `.jsx`, `.ts`, `.tsx`, `.c`, `.h`, `.cpp`, `.cc`, `.cxx`, `.hpp`, `.hxx`, `.rs`, `.go`, `.java`, `.rb`, and `.baml` if the BAML grammar package is installed. Other files are left out without a message
- Configurable file patterns (glob support)
- Exclude patterns for fine-grained control
- By default, leaves out common tool and output directories such as `node_modules`, `venv`, `env`, `dist` and `build`

## Quick Start

```python
from chunker.repo import RepoProcessorImpl

# Basic usage
processor = RepoProcessorImpl()
result = processor.process_repository("/path/to/repo")

print(f"Processed {result.total_files} files")
print(f"Extracted {result.total_chunks} chunks")
```

## Advanced Usage

### Incremental Processing

Process only files that changed in commits since the last successful incremental run:

```python
from chunker.repo import GitAwareProcessorImpl

processor = GitAwareProcessorImpl()
result = processor.process_repository(
    repo_path,
    incremental=True  # Default: only process changed files
)
```

The first run processes all files. Later runs process the files that differ
between the checkpoint and `HEAD`, and read them from the working tree, so
uncommitted edits in these files are included. Uncommitted edits and untracked
files alone do not select a file; use `incremental=False` to include them.
`RepoProcessorImpl` has no checkpoint and always processes all files.

The checkpoint is stored in `.chunker_state.json` in the repository root. Add
that file to your `.gitignore`.

When a file fails, the next incremental run retries changes from the previous
checkpoint. With `tsc repo process --output result.json`, the checkpoint advances
after the JSON file is written successfully. In Python, pass a function as
`on_result` to store the result: if it raises, the checkpoint does not advance.
Version 8.0.0 has no `on_result` and advances the checkpoint even if files fail.

### Memory-Efficient Processing

For very large repositories, process one file at a time instead of keeping all
results in memory:

```python
processor = RepoProcessorImpl()

for file_result in processor.process_files_iterator(repo_path):
    if file_result.error:
        print(f"{file_result.file_path}: {file_result.error}")
        continue
    # Process chunks immediately
    for chunk in file_result.chunks:
        save_to_database(chunk)
```

The iterator uses one thread and always covers all files, not only changed ones.
Parse errors are reported in `file_result.error`; an unreadable file raises
`PermissionError` and ends the iteration.

### Custom File Selection

```python
result = processor.process_repository(
    repo_path,
    file_pattern="*.py",  # Only Python files, at any depth
    exclude_patterns=["**/test_*.py", "**/migrations/**"]
)
```

`exclude_patterns` use gitignore syntax. `file_pattern` uses `Path.match`, where
`**` stands for exactly one directory: `src/**/*.py` matches `src/api/app.py`
but neither `src/app.py` nor `src/api/v1/app.py`. To process only `src/`, pass
that directory to `RepoProcessorImpl` as the path.

### Git-Aware Features

```python
from chunker.repo import GitAwareProcessorImpl

git_processor = GitAwareProcessorImpl()

# Get files changed in commits (raises git.BadName or ValueError if the commit
# doesn't exist)
changed = git_processor.get_changed_files(
    repo_path,
    since_commit="HEAD~10"  # Last 10 commits
)

# Check that Git does not ignore the file.
# file_path must start with repo_path, such as Path(repo_path) / "src/app.py"
if git_processor.should_process_file(file_path, repo_path):
    print(f"Process {file_path}")
```

`get_file_history()` returns the commits of one file. `watch_repository()` polls
for new commits. After every poll it calls your callback with a dictionary that
describes the chunks of the changed files as nodes, edges and spans, without their
text. `nodes_removed` always stays empty (treesitter-chunker#1042). It uses the same
checkpoint as incremental runs and advances it even if the callback raises.

On the command line, `tsc repo changed` lists changed files, and
`tsc repo estimate` counts the files and gives a rough time from their number
and size.

## Performance Optimization

### Parallel Processing

```python
# Use up to 8 threads
processor = RepoProcessorImpl(max_workers=8)

# Or set the number for one run
result = processor.process_repository(repo_path, max_workers=2)
```

## Gitignore Support

`RepoProcessorImpl` does not read `.gitignore`. When `GitAwareProcessorImpl` scans a
repository, it leaves out the files that Git ignores, also through nested
`.gitignore` files. In addition, it applies its own filter: the patterns of the root
`.gitignore`, followed by those of the file in Git's `core.excludesFile` setting. This
filter also leaves out tracked files, and a pattern such as `!keep.py` in a nested
`.gitignore` does not bring a file back. `watch_repository()` does not use the filter
for new commits. Two conditions apply to scans:

- The path must be the root of the Git repository. In a subdirectory, no ignore
  rules and no checkpoint are used.
- The root `.gitignore` or the `core.excludesFile` file must have at least one
  pattern. Otherwise nested `.gitignore` files have no effect.

`load_gitignore_patterns()` returns a separate matcher that works without Git.
It combines chunker defaults (such as `*.pyc`) with `.gitignore` rules. Each
file applies below its own directory. Later lines override earlier ones, and a
deeper file can override its ancestors. An excluded directory hides its
descendants, including its own `.gitignore`.

With `/generated.py` in `pkg/.gitignore`:

```python
from pathlib import Path
from chunker.repo import load_gitignore_patterns

matcher = load_gitignore_patterns(Path("repository"))
assert matcher.should_ignore("pkg/generated.py")
assert not matcher.should_ignore("generated.py")
assert not matcher.should_ignore("pkg/deep/generated.py")
assert not matcher.should_ignore("pkg2/generated.py")
```

## Architecture

### Components

1. **RepoProcessor** (also `RepoProcessorImpl`): Main class for repository processing
2. **GitAwareRepoProcessor** (also `GitAwareProcessorImpl`): Git integration and incremental processing
3. **GitignoreMatcher**: Gitignore pattern matching without Git
4. **RepoChunkResult** (in `chunker.interfaces.repo`): Results per file, totals, errors and processing time

### Design Principles

- **Scalability**: Files are processed in parallel
- **Memory Safety**: The iterator holds the chunks of one file at a time
- **Fault Tolerance**: Graceful error handling
- **Extensibility**: Easy to add new features

## Configuration

Both processors take the same options. These are the defaults:

```python
processor = RepoProcessorImpl(
    chunker=None,                      # Object with chunk(content, language); None: built-in
    max_workers=4,                     # Number of threads
    show_progress=True,                # Show a progress bar
    traversal_strategy="depth-first"   # Or "breadth-first"
)
```

## Error Handling

The processor handles errors gracefully:

```python
result = processor.process_repository(repo_path)

# Check for errors
if result.errors:
    for error in result.errors:
        print(f"{error['file']}: {error['type']}: {error['error']}")
```

The CLI includes these error records in the JSON `errors` array and exits with
status 1 after writing partial results.

## Best Practices

1. **Use incremental processing** for repositories under active development
2. **Use the iterator** for large repositories, or when you process results immediately
3. **Set `max_workers`** to suit your system
4. **Keep the progress bar on** for long-running processes

## Performance

Factors affecting performance:
- File size and complexity
- Number of chunks per file
- Available CPU cores
- Disk I/O speed
- Memory available
