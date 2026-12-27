# Build System Component

This component provides cross-platform build support for tree-sitter grammars and package distribution.

## Overview

The build system handles:
- Grammar compilation for the host system (Windows, macOS, Linux)
- Legacy platform-specific wheel building
- Legacy local conda builds from a caller-supplied recipe
- Build artifact verification
- Platform detection and build tool checks

## Architecture

### Core Classes

- **BuildSystem**: Main build orchestrator with core functionality
  - Compiles grammars for the system it runs on
  - Builds legacy platform wheels (see [Wheel Building](#wheel-building))
  - Runs a legacy local conda build when conda-build is installed and the
    caller supplies `conda/meta.yaml` at the root of a source checkout. The
    repository ships no recipe, and an installed wheel contains none, so the
    call otherwise reports failure
  - Verifies build artifacts
  
- **PlatformSupport**: Platform detection and setup
  - Detects OS, architecture, Python version
  - Manages compiler detection
  - Checks for platform-specific build tools with `install_build_dependencies()`.
    On macOS it starts `xcode-select --install` if they are missing. On Linux it
    can run `sudo apt-get` or `sudo yum` if `gcc` is there but fails. If `gcc` is
    missing, or on Windows, install the compiler yourself

- **BuildSystemImpl**: Contract-compliant wrapper implementing `BuildSystemContract`
  - Provides the exact interface required by the contract
  - Delegates to BuildSystem for actual implementation
  
- **PlatformSupportImpl**: Contract-compliant wrapper implementing `PlatformSupportContract`
  - Provides the exact interface required by the contract
  - Delegates to PlatformSupport for actual implementation

## Usage

### Using Contract Implementations (Recommended for Integration)

```python
from chunker.build import BuildSystemImpl, PlatformSupportImpl
from pathlib import Path

# Initialize implementations
platform_support = PlatformSupportImpl()
build_system = BuildSystemImpl()

# Detect current platform
platform_info = platform_support.detect_platform()
print(f"Platform: {platform_info['os']} {platform_info['arch']}")

# Compile grammars from the sources in grammars/tree-sitter-<language>
success, build_info = build_system.compile_grammars(
    languages=["python", "javascript", "rust"],
    platform=platform_info["os"],
    output_dir=Path("./build")
)

# Verify a wheel made with `python -m build --wheel`
wheel_path = next(Path("./dist").glob("treesitter_chunker-*-py3-none-any.whl"))
valid, report = build_system.verify_build(wheel_path, platform_info["os"])
```

Compilation needs a source checkout with the grammar sources. The repository does
not contain them: run `python scripts/fetch_grammars.py` first, which fetches these
three. `success` is also true when only some of the languages were compiled, so
check `build_info["errors"]` too.

### Using Core Classes Directly

```python
from pathlib import Path

from chunker.build import BuildSystem

# Initialize build system
build_sys = BuildSystem()

# Access platform support through build system
platform_info = build_sys.platform_support.detect_platform()

# Use build system methods directly
success, build_info = build_sys.compile_grammars(
    languages=["python"],
    platform=platform_info["os"],
    output_dir=Path("./build")
)
```

## Platform Support

### Supported Platforms
- **Linux**: x86_64, arm64
- **macOS**: x86_64, arm64 (Apple silicon)
- **Windows**: x86_64

`compile_grammars()` refuses any platform other than the one it runs on.

### Compiler Detection
- **Linux and macOS**: compiles with `gcc`, or with `cc` if there is no `gcc`.
  Grammars with a C++ scanner are refused
- **Windows**: compiles with `cl.exe` from the default folder of Visual Studio 2019
  or 2022 (Build Tools or Community). One of `gcc`, `clang`, `cl` or `cc` must also
  be on `PATH`

### Platform Tags
The system generates PEP-compliant platform tags:
- Linux: `linux_x86_64`, `linux_aarch64`
- macOS: `macosx_10_9_x86_64`, `macosx_11_0_arm64`
- Windows: `win_amd64`

## Build Process

### Grammar Compilation

1. **Source Collection**: Gathers C source files from grammar repositories
2. **Compiler Selection**: Uses platform-appropriate compiler
3. **Compilation**: Creates one shared library for all languages (`my-languages.so`,
   `.dylib` or `.dll`)
4. **Verification**: Checks the result of the compiler

### Wheel Building

Build release wheels with `python -m build` (see
[Local Packaging Commands](../../docs/packaging.md#local-packaging-commands)).
`build_wheel()` is a legacy helper. Its wheel has version 0.1.0, a top-level
`treesitter_chunker` package instead of `chunker`, and no dependencies or commands,
so `verify_build()` rejects it. It works in these steps:

1. **Package Assembly**: Copies the Python code of `chunker/`
2. **Grammar Integration**: Compiles and includes grammars
3. **Metadata Generation**: Creates minimal wheel metadata
4. **Tag Application**: Applies platform/Python tags

### Verification

For wheels, `verify_build()` accepts only the current `treesitter-chunker` source
profile. It checks:
- Package files against a fixed inventory
- Metadata, parser dependencies and commands
- Native grammar libraries: required in platform wheels, refused in universal wheels
- Platform tag matching

See [Public wheel structural verification](../../docs/packaging.md#public-wheel-structural-verification).

## Error Handling

The build system handles various failure scenarios:
- Missing compilers → `compile_grammars()` returns `False` and a message in
  `build_info["error"]` or `build_info["errors"]`
- Failed compilation → Compiler output in `build_info["errors"]`
- Missing conda-build → `create_conda_package()` reports failure

## Testing

Run tests with:
```bash
# Platform detection and build contracts
pytest tests/test_platform_support_contract.py tests/test_phase13_contracts.py -v

# Grammar compilation
pytest tests/test_remaining_builder_contract.py -v

# Wheel verification (builds wheels)
pytest tests/test_supported_wheel_verification.py -v
```

## Dependencies

- **Build tools**: Platform-specific compilers
- **Python packages**: packaging; `wheel` is optional, for the legacy `build_wheel()`
- **Optional**: conda-build plus a caller-supplied `conda/meta.yaml` at the
  root of a source checkout, for the legacy local conda builder
