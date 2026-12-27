# Developer Tooling Component

## Overview

The Developer Tooling component provides code formatting, linting, and type checking for Python files. It implements the `DeveloperToolingContract` interface and runs Black, Ruff, and mypy.

## Implementation Details

### DeveloperToolingImpl

The main implementation class that provides:

1. **Pre-commit checks** - Runs the three checks below in one call
2. **Code formatting** - Uses Black for consistent code style
3. **Linting** - Uses Ruff for fast and comprehensive linting
4. **Type checking** - Uses mypy for static type analysis

### Methods

#### `run_pre_commit_checks(files: List[Path]) -> Tuple[bool, Dict[str, Any]]`

Runs all quality checks on the specified files:
- Formatting check (Black)
- Linting (Ruff)
- Type checking (mypy)

Returns a tuple of (success, results). `results` holds counts for `formatting`, `linting` and `type_checking`, a list `errors`, and a dict `tests` whose counts are always zero because no tests are run. Call the methods below to get the issues themselves.

- `success` is `False` for formatter failures (including a missing Black), lint issues with severity `error`, any mypy message that it can read (a note counts as an error too), and when no existing Python file is given
- `success` stays `True` when files only need reformatting (counted in `formatting["formatted"]`), when Ruff finds only issues with severity `warning`, and when Ruff or mypy is not installed

#### `format_code(files: List[Path], fix: bool = False) -> Dict[str, Any]`

Formats Python files according to project standards using Black.
- Returns a dict with `formatted`, `errors` and `diff`
- If `fix=False`, returns diffs of what would change
- If `fix=True`, modifies files in-place

#### `run_linting(files: List[Path], fix: bool = False) -> Dict[str, List[Dict[str, Any]]]`

Runs Ruff linter on Python files.
- Returns a dict mapping file paths to lists of issues
- Each issue contains line, column, code, message, and severity (`warning` if Ruff offers a fix, otherwise `error`)
- If `fix=True`, applies the automatic fixes in-place and returns the remaining issues

#### `run_type_checking(files: List[Path]) -> Dict[str, List[Dict[str, Any]]]`

Runs mypy type checker on Python files.
- Returns a dict mapping file paths to lists of mypy messages
- Each one contains line, column, message, and severity (`error`, `warning` or `note`)
- Finds messages only if the mypy configuration sets `show_column_numbers = true`, as this repository does. With `pretty = true`, which is also set here, long messages are cut off or empty

## Configuration

The tools run in the nearest folder, from the current directory upwards, that has a `pyproject.toml`, and use its configuration for Black, Ruff, and mypy. Pass absolute file paths: with `fix=False`, relative paths are missing from `formatted`, and the tools do not find them from a subfolder.

The component does not read `.pre-commit-config.yaml`. The Git hooks defined there are separate and run Black, isort, and Ruff.

## Error Handling

Tool failures do not raise exceptions:
- `format_code` returns them in `errors`, including a missing Black
- `run_linting` and `run_type_checking` return an empty dict, the same result as for files without issues
- Missing files and non-Python files are skipped

## Integration

The component runs these tools, which the `dev` extra installs (`pip install "treesitter-chunker[dev]"`):
- **Black** - Code formatter (v25.12.0)
- **Ruff** - Fast Python linter (v0.3.4+)
- **mypy** - Static type checker (v1.9.0+)

## Usage Example

```python
from pathlib import Path
from chunker.tooling.developer import DeveloperToolingImpl

# Create instance
tooling = DeveloperToolingImpl()

# Check files before commit
files = [Path("chunker/parser.py").resolve(), Path("tests/test_parser.py").resolve()]
success, results = tooling.run_pre_commit_checks(files)

if not success:
    print("Pre-commit checks failed!")
    print(f"Linting errors: {results['linting']['errors']}")
    print(f"Type errors: {results['type_checking']['errors']}")
    print(f"Other errors: {results['errors']}")
```

## Testing

The component includes unit tests in `tests/test_developer_tooling.py`, and contract checks in `tests/test_tooling_contract_compliance.py`. The unit tests verify:
- Empty file handling
- Non-existent file handling
- Error handling
- Integration with actual tools
- Correct return value structures