# Grammar Management Guide

This guide covers the smart grammar management system for tree-sitter-chunker, which provides intelligent error handling, user guidance, and tools for managing tree-sitter grammar libraries.

## Overview

The grammar management system consists of several components:

- **Smart Grammar Manager**: Core management with intelligent error handling
- **User Grammar Tools**: User-friendly tools for grammar operations
- **CLI Commands**: Command-line interface for grammar management
- **Enhanced Error Handling**: Comprehensive user guidance and troubleshooting

## Features

Public grammar cleanup can run when core cannot import or its manager fails to
initialize. The degraded package exports `ComprehensiveGrammarCLI`,
`grammar_cli`, `ProgressIndicator` and `GrammarStatus`; core types are absent
when core cannot import. Normal imports retain the existing core exports. In this
fallback mode, a directory is removed only when it and all its descendants are
older than the requested cutoff; a fresh descendant preserves the whole entry.
Linked entries and Windows reparse points are preserved and reported as errors.
Fallback removal counts describe successfully removed top-level entries, and
bytes are their regular files' logical sizes, counted only after successful
removal. These sizes do not measure physical disk reclamation for hard links or
sparse files. Namespace roots remain in place.
This static check does not coordinate simultaneous writers. Core-mode cleanup
does: it re-checks every entry under the cache lock (see
[Programmatic Access](#programmatic-access)).

Grammar analysis reports `unknown` when it cannot extract a version from the
artifact. File modification times are not grammar versions or release dates;
without release metadata, `GrammarVersion.release_date` is `None`. Copying the
same compiled grammar to a different timestamp does not create a new release.
An unknown version does not satisfy numeric compatibility constraints; explicit
wildcard rules retain their meaning.

Legacy `GrammarCompatibility.compilation_date` is `None` without authentic
compilation metadata. File modification time cannot supply that date or earn
a compilation-date bonus in the compatibility score. Explicit dates supplied
when constructing a `GrammarCompatibility` record remain supported.

### Local native admission

`GrammarAnalyzer`, the legacy `SmartGrammarManager` and `UserGrammarTools`
accept a keyword-only `trusted_artifacts` mapping. Keys are requested language
names; each value has a `sha256` pin from an independently approved build or
application configuration. Constructors copy the records. Unpinned discovered
libraries are unsupported; hashing an unknown download does not approve it.

```python
from pathlib import Path
from chunker._internal.grammar_management import SmartGrammarManager

# approved_pins is application-owned configuration from independently reviewed builds.
manager = SmartGrammarManager(Path("build"), Path("grammars"),
                              trusted_artifacts=approved_pins)
health = manager.diagnose_grammar_issues("baml")
print(health.status, health.validation_reason, health.artifact_sha256)
```

Admission verifies a private snapshot, gates native loading until the controller
retains the actual worker identity, and requires successful load/parse completion
and actual worker exit. Metadata inspection uses that snapshot; source replacement
and cached language names cannot bypass content/provenance revalidation. Unknown
versions and absent release/compilation dates retain their existing meanings.
psutil is a runtime dependency; its locked version remains 7.0.0.

Startup uncertainty or unconfirmed shutdown returns `child_failed` without an
accepted digest and logs the retained private root and known process identities.
The root has no automatic reclamation. An unknown startup worker may still live;
retention is an operational containment failure, never proof of worker death.
Unavailable actual-worker exit status also rejects support. Normal confirmed
termination permits cleanup, including after native timeout or output overflow.
These bounded process controls are not a security sandbox for explicitly trusted
hostile native code or arbitrary process escape.

Analyzer failures return `None`; capabilities and exports carry
`validation_reason`, and exports put rejected discoveries in
`validation_failures`. Legacy health maps missing to `missing`, load/parse/empty
failures to `corrupted`, other admission failures to `incompatible`, and only
successful admission to `healthy`. An unchanged revision on update returns
`warning` with the cause when the installed library is rejected.
`grammar info` and `grammar diagnose` exit 1 unless the requested grammar is
admitted as healthy. The grammar commands take their pins from
`--trusted-artifacts PATH` or the user-config pin file (see
[Approved pins](#approved-pins)). A language without a pin is `untrusted`
(status `incompatible`) and is never opened or probed; a grammar that was never
installed still reports `missing`. Only the one-field record
`{"sha256": ...}` for the requested language reaches the probe.

#### Staged publication in the legacy tools

`UserGrammarTools.install_grammar` and `update_grammar` publish a generated
library with `publish_native_grammar` (in `chunker._internal.user_grammar_tools`,
treesitter-chunker#162):

1. The library is copied into a new temporary file in the build directory,
   named `.<language>.so-<random>.staged`.
2. The temporary file is admitted with the caller's pin for the language.
3. Only an admitted file is moved over `<language>.so` with `os.replace`.

The installed file is never opened for writing or truncated, and a symbolic
link at the destination is replaced rather than followed. A process that has
the old library loaded keeps running on it. Loading the same path again in that
process still returns the old library; a new process loads the new one. If
admission fails, the temporary file is removed, the installed library is left
unchanged, and install/update return `error` with the rejection reason.

The temporary name never ends in `.so`, `.dylib` or `.dll`, so grammar
listing and registry discovery never see it. If a crash or power loss leaves a
`.*.staged` file in the build directory, it is safe to delete.

Windows refuses to replace a library that a running process has loaded, so
there the update returns `error` and the installed library is left unchanged.
Close the processes using the library, then run the update again with an
approved pin for the new library. An unfinished update is remembered, so the
next one builds and publishes even though the new revision is already checked
out. These tools do not roll back the source checkout.

**Pins are required to publish.** Without a pin, a generated library is never
published, and the error names the ways to supply one: the user-config pin
file, `--trusted-artifacts PATH` on the grammar command, or `trusted_artifacts`
for embedding callers (see [Approved pins](#approved-pins)).

- `grammar install` and `grammar update` (and unpinned `UserGrammarTools`
  callers) fail with `error` and exit 1 for a new or changed library.
- On Linux, an unpinned install no longer makes the grammar discoverable for
  chunking. Before, the copied `<language>.so` in the build directory was loaded
  by registry discovery. On macOS and Windows, discovery looks for
  `.dylib`/`.dll`, so the copied `.so` was not used there before either.

Official and package-supplied grammars are unaffected. They are loaded without
going through this publication path and need no pin: the official
`tree-sitter-python`/`tree-sitter-javascript` wheels, our own
`treesitter-chunker-typescript-grammar`, language-pack grammars and the BAML
companion.

Registry discovery, the central validator and the central installer use the same
admission and pins. Dependency inspection and the legacy validator are retired
(treesitter-chunker#362). See [Approved pins](#approved-pins).

#### Native library selection in the legacy tools

`SmartGrammarManager` and `UserGrammarTools` look for the requested language's
platform library: `<language>.dylib` on macOS, `<language>.dll` on Windows and
`<language>.so` elsewhere. The legacy `<language>.so` remains a fallback on
every platform, used only when no native entry with that name exists. Selection
is by directory entry, not health: an existing native entry is selected even if
it is empty, corrupt, a directory or a dangling symbolic link, and a failing
native library is never replaced by the legacy result. When both exist,
diagnosis notes that the legacy file is ignored. Selection confers no trust;
admission still requires the caller's pin for the language, and identical
approved bytes admit under either name. Files whose name is not the requested
language plus one of these suffixes are never selected, removed or adopted for
it; a lone `helper.dll` or `parser.so` is not guessed to be the grammar.

Language names use a single-component check: nonempty, not `.` or `..`, and
free of NUL, `/`, `\` and `:`. Manager lookups that construct grammar paths
raise `ValueError` for invalid names. Install, update and remove return an
error result before grammar-specific filesystem operations. Their CLI commands
exit 1 for these errors; declining removal confirmation exits 0 without running
removal. Library entries whose derived name fails this check are omitted from `grammar list`,
`grammar validate` and `validate_all_grammars()` without being probed, counted
or changed.

`list_installed_grammars()["total_grammars"]` counts languages, not files, so
`baml.dll` plus `baml.so` is one grammar. A listed file without an approved pin
has status `incompatible` with the reason `untrusted`, and `grammar validate`
then exits 1. Recovery plans name the selected or expected `<language><suffix>`
path.

`remove_grammar()` unlinks only `<language><native>` and then `<language>.so`,
each if the entry exists (including a dangling symbolic link), and then removes
the source directory. Each successful unlink is recorded as it happens. Removal
is not transactional: if a later unlink fails, the result is `error`, already
removed files stay removed, the source directory is kept and the remaining
legacy `.so` may become the selected library.

Before compiling, install and update refuse with an `error` result when an
existing native entry would take priority over the new `<language>.so`. Source
preparation already done (clone, checkout, npm, generate) is not rolled back. A
later update tries again and refuses until the native entry is removed. These
tools publish only the `.so` name; they do not install native suffixes.

### 🧠 Smart Error Handling
- **Automatic diagnosis** of grammar issues
- **Context-aware recommendations** based on error type
- **Recovery plans** with step-by-step solutions
- **Compatibility checking** for system requirements

### 🛠️ User Grammar Management
- **Install** grammars from Git repositories
- **Update** existing grammars to latest versions
- **Remove** grammars and clean up sources
- **Validate** grammar health and integrity

### 📊 Health Monitoring
- **Real-time status** of all installed grammars
- **Compatibility scoring** for system requirements
- **Issue tracking** with actionable recommendations
- **System health reports** for troubleshooting

### Boundary IR Semantic Hooks

Grammar availability still controls the syntax-first extraction baseline.
Optional Boundary IR semantic resolvers can be exposed by language plugins, but
they should not make grammar installation, chunking, or syntax-only Boundary IR
depend on LSP or type-checker packages. Keep those dependencies optional and
lazy so `extract_boundary_ir(..., semantic_resolvers=None)` remains deterministic
and usable with only Tree-sitter grammar support.

## Quick Start

These commands manage locally compiled grammars. Most users need none: parsing
uses the installed grammar packages and the language pack. So `grammar list` can
be empty and `grammar info python` can report `missing` while parsing Python
works.

### Check Current Grammar Status

```bash
# List all installed grammars
python -m chunker.cli grammar list

# Get detailed info about a specific grammar
python -m chunker.cli grammar info python

# Check system health
python -m chunker.cli grammar health
```

### Install a New Grammar

Install and update publish a library only under an approved pin for the
language. Put the pin in your user-config pin file or name a file with
`--trusted-artifacts` (see [Approved pins](#approved-pins)). The build directory
must exist (see [Directory Structure](#directory-structure)).

```bash
# Install from the default branch, `main`
python -m chunker.cli grammar --trusted-artifacts pins.json install kotlin https://github.com/fwcd/tree-sitter-kotlin.git

# Name the branch when the repository has no `main`
python -m chunker.cli grammar --trusted-artifacts pins.json install json https://github.com/tree-sitter/tree-sitter-json.git --branch master
```

### Manage Existing Grammars

```bash
# Update a grammar to the latest commit of `main`
python -m chunker.cli grammar --trusted-artifacts pins.json update kotlin

# Remove a grammar
python -m chunker.cli grammar remove kotlin

# Diagnose issues with a grammar
python -m chunker.cli grammar --trusted-artifacts pins.json diagnose kotlin
```

### Source trust

Grammar repositories must use an allowlisted HTTPS host (currently exact
`github.com`; look-alike subdomains and Git transport helpers are rejected).

The archive downloader (`chunker.grammar.download.GrammarDownloadManager`)
fetches only from its built-in list of GitHub repositories. Pin a downloaded
archive to an immutable commit, by its full hash, and add its SHA-256 to the
repository-owned artifact manifest (`ARTIFACT_MANIFEST`, key
`<language>@<version>`) before compiling it.

The downloader does not enforce this. It rejects only a missing version and
`master`, and checks the SHA-256 only when the manifest has an entry; today the
manifest is empty. It also reuses a source folder that is already in its cache
without a check. So review the source before you compile it.

## CLI Commands Reference

### Approved pins

Local compiled grammars are used only under an approved SHA-256 pin
(treesitter-chunker#362). Pins come from exactly one source, chosen in this
order and **never merged**:

1. `trusted_artifacts=` passed to a constructor (embedding code);
2. `--trusted-artifacts PATH`, given to the `grammar` group before the
   subcommand: `python -m chunker.cli grammar --trusted-artifacts pins.json info python`;
3. the user-config pin file `trusted-artifacts.json`;
4. no pins.

| Platform | User-config pin file |
|---|---|
| Windows | `%APPDATA%\treesitter-chunker\trusted-artifacts.json` (none if `APPDATA` is unset or relative) |
| macOS | `~/Library/Application Support/treesitter-chunker/trusted-artifacts.json` |
| Linux and others | `$XDG_CONFIG_HOME/treesitter-chunker/trusted-artifacts.json` when `XDG_CONFIG_HOME` is absolute, otherwise `~/.config/treesitter-chunker/trusted-artifacts.json` |

Both sources use the same file, at most 1 MiB of UTF-8 JSON with no duplicate
keys:

```json
{"schema": "chunker.trusted_artifacts.v1",
 "artifacts": {"python": {"sha256": "<64 hex digits>"}}}
```

Keys are requested language names (`[A-Za-z0-9][A-Za-z0-9_-]*`). Each value
has exactly `sha256`. An empty `artifacts` object is valid and supplies no
pins, so an option file with `{}` artifacts shuts off every local grammar for
that command. Take digests from an independently reviewed build or release
record, never from hashing a file the tool discovered. The tool never writes
the pin file, and a pin file inside the cache directory, the package grammar
directory, `CHUNKER_GRAMMAR_BUILD_DIR` or the combined library's directory is
rejected. `chunker.config.*` and `~/.chunker/config.*` files are never pin
sources.

Compute the pin from your own build with the installer's recipe: see
[Producing a pin for `GrammarInstaller`](#producing-a-pin-for-grammarinstaller).
It names the output `lib<language>.so`. `python -m chunker.cli grammar install`
and `update` use the same recipe with the output name `<language>.so`.

**One trust rule for package-supplied grammars** (maintainer decision,
2026-11-01). The grammar commands use the same RECORD check as parsing: a
grammar shipped in our wheel's `chunker/data/grammars/build/` whose bytes match
the installed `RECORD` reports `healthy` with no pin; a file there whose bytes
differ from `RECORD` reports `integrity_mismatch`, and no pin overrides it; a
file there with no `RECORD` entry needs a pin like any other local grammar.
Install and update refuse to replace a file that `RECORD` lists.

**Retired dependency inspection.**
`GrammarMetadataExtractor.extract_from_dependencies` returns
`{"dependencies": [], "dependencies_status": "retired"}` without running any
tool: `ldd` can execute an unapproved library's code through the dynamic loader.
`GrammarAnalyzer` reads symbols and versions only from the admitted snapshot.

For admitted grammars, `get_grammar_capabilities` includes a `symbol_analysis`
object. Its `status` is `complete`, `deadline_expired`, `unavailable` (Windows
or missing `nm`), or `failed`. The object also includes `deadline_seconds`
(the deadline for each `nm` run, five seconds by default) and a human-readable
`detail`. Check the status before interpreting a zero `symbols_count` or empty
`features`. The report prints the status below the count, and JSON exports
include the object at `grammars.<language>.capabilities.symbol_analysis`.
Capabilities omit this field when the grammar fails admission.

**Retired legacy loaders.** `chunker.grammar.TreeSitterGrammarValidator`
(treesitter-chunker#400) raises `ValidationError` naming its replacement,
`chunker.grammar_management.core.GrammarValidator(cache_dir,
trusted_artifacts=...)`. Its static `check_abi_compatibility` returns
`(False, <retirement message>)` without loading anything.
`GrammarDownloadManager.validate_grammar` does the same for an existing `.so`
file; for any other path the message says what is wrong with it. The legacy
combined-library manager
`chunker.grammar_manager.GrammarManager(..., trusted_artifacts=...)` reports
only pinned languages whose library bytes pass native admission, and none
without pins.

For this combined-library manager, `fetch_grammars` reuses an existing
`grammars/tree-sitter-<language>` directory when it has a `.git` directory
or file, a `grammar.js` file, or a generated `src/parser.c` file. These
markers identify a checkout or unpacked source tree. Compilation checks the
build inputs separately. A symlink at the destination or any other invalid
destination yields `False` for that language. Fetch preserves the path and
continues with the other languages.

#### Producing a pin for `GrammarInstaller`

`GrammarInstaller` builds a grammar to the same bytes wherever its source is
cloned and built (treesitter-chunker#621, treesitter-chunker#607), so a pin
can come from an independent build of the same source with the same recipe.

1. **The recipe.** From the grammar's source root (the directory that holds
   `src/`), with relative paths and forward slashes on every platform
   (`src/scanner.c` only when the grammar has one):

   ```text
   <gcc> -shared -fPIC -O2 -I src src/parser.c src/scanner.c -o <out>/lib<language>.so <platform flags>
   ```

   | Platform | Platform flags |
   |---|---|
   | Linux | `-Wl,-z,defs` |
   | macOS | `-Wl,-install_name,@rpath/lib<language>.so` |
   | Windows (MinGW-w64) | `-Wl,--no-insert-timestamp -Wl,--disable-auto-image-base` |
   | other platforms | none |

   There is no `-lm` and no `-ffile-prefix-map`.
2. **The compiler and directory.** Run it with cwd = the source root.
   `<gcc>` is the first `gcc` on `PATH`, or the first `cc` if gcc is missing.
   The installer resolves the selected compiler once to an absolute path in its
   own process. On macOS Xcode's `gcc` and `cc` are Apple clang. Both names use
   exactly the same recipe and platform flags; rejected flags fail this route,
   allowing `make` and then the CLI to run, without changing the recipe.
3. **The output.** The file must be named `lib<language>.so`, in any
   directory (Windows records the file name in the export directory).
4. **What must match** for the bytes to be the same:
   - the grammar commit and source bytes (use the same line-ending settings;
     `core.autocrlf=false` on Windows);
   - the compiler and linker version (the first line of the selected compiler's `--version`, also
     recorded in `metadata.build`);
   - the OS and architecture;
   - on macOS, the SDK version and deployment target
     (`MACOSX_DEPLOYMENT_TARGET`). Both are recorded in `LC_BUILD_VERSION`, so
     a different Xcode or Command Line Tools SDK, or a different target, gives
     different bytes;
   - no switch recording: a toolchain or specs file that enables
     `-frecord-gcc-switches` or the annobin plugin records the argv, including
     the absolute `-o` path, so its builds cannot be reproduced at another
     path;
   - no `__DATE__` or `__TIME__` in the grammar sources.

   Each of these differences fails closed with `integrity_mismatch`.
   `SOURCE_DATE_EPOCH` and `CPATH` were checked and do not affect this recipe.
5. **Grammars this recipe does not build.** The installer's `gcc` route
   declines, or fails, and the next method runs:
   - a symlinked source root, `src`, parser, scanner, header directory or any
     entry below `src`: checked with `lstat` before any process starts,
     including dangling links (treesitter-chunker#632);
   - grammars with a C++ scanner (`src/scanner.cc` or `src/scanner.cpp`): the
     route declines them before compiling anything;
   - on Linux, grammars that need a symbol the recipe does not link: for
     example `libm` functions such as `pow` need `-lm`, which the recipe
     deliberately leaves out, and `-z defs` refuses the link.

   These build only through `make` or the `tree-sitter` CLI, in that order.
   A symlink decline allows these fallbacks just like a C++ decline: it is
   defence in depth for the controlled recipe, not a source sandbox. It does
   not prevent concurrent replacement or arbitrary C preprocessor includes.
   The pin still binds the exact loaded bytes whichever route builds them.
   Those bytes are host-specific, and their pins must come from a review of
   that host's own build. `metadata.build.method` shows which route ran.
6. **`metadata.build`.** Each installation's metadata records
   `{"method": "gcc" | "make" | "tree-sitter-cli", "compiler": {"family", "version", "banner"} | null, "platform"}`.
   The method stays `gcc` even when `cc` was selected. The compiler family is
   `clang` when the banner contains "clang", otherwise `gcc` as the default
   label (so compilers such as tcc are labelled `gcc`). This field is
   informational and is not used for admission.
   `compiler` is parsed from the selected compiler's `--version` output (`null` for
   the other methods, or when that probe fails, which never fails the
   install); `platform` is `sys.platform` and the machine, such as
   `linux-x86_64`. The record is informational and not part of admission.
7. **Migration.** Pins computed from earlier installer builds stop matching
   and fail closed with `integrity_mismatch`: on macOS every grammar (the
   install name recorded the random staging path; the `assert` macro there
   records only the file name); on Windows every grammar (link timestamp and
   image base), including grammars whose C sources keep their source path
   through a reachable `assert` or a direct `__FILE__`; on Linux, grammars
   whose C sources keep their source path the same way (such as bash, cpp,
   c-sharp and ruby), and grammars the `tree-sitter` CLI built on a host that
   also has `gcc`. Reproduce such a pin with this recipe. Linux pins for other
   gcc-built grammars are unchanged.

#### Pins for the click group and embedding code

The click group `chunker.grammar_management.cli.grammar_cli` is a separate
command set: `build`, `cleanup`, `export`, `fetch`, `info`, `list`, `remove`,
`test`, `validate` and `versions`. Start it with
`python -m chunker.grammar_management.cli`. It takes the same option before the
subcommand (`python -m chunker.grammar_management.cli --trusted-artifacts
pins.json validate python`) and resolves the source before each subcommand
performs any work: a missing or defective file exits 2 before any subcommand
runs.

The installed `treesitter-chunker` program has no `grammar` command. Its `setup`
commands are described in the [CLI Reference](cli-reference.md#parser-setup).

`GrammarValidator`, `GrammarInstaller`, `GrammarRegistry`, `GrammarManager` and
`ComprehensiveGrammarCLI` accept keyword-only `trusted_artifacts=` and pass it
down (manager → registry/installer/validator). Constructors never read a pin
file. With a pin, a local grammar is admitted through `probe_native_grammar`:
`check_abi_compatibility` loads nothing in-process, and parse checks load only
an admitted private copy. `test_parse_samples(language, samples)` without a
grammar path resolves through the validator's own `LanguageRegistry` (the
parse path's default combined library and the validator's pins), never through
`chunker.parser`, so package-supplied grammars still resolve there.

`grammar build` without a pin does not load the new output: it exits 0 and
prints `built, not admitted: add a pin via --trusted-artifacts`. With a pin it
probes the output and exits 1 on any result other than `ok`. `grammar validate`
reports a library that fails admission as not loadable, with the admission
reason. `GrammarManager.get_admitted_health(language)` returns the admitted
health (`healthy`, `missing`, `corrupted` or `incompatible`, with
`validation_reason`) for status, validate and list consumers.

The validation cache is keyed by the grammar's content, pin, validation level
and runtime environment, never by path or file times. A cached result is
returned only after this process has admitted the same bytes; a new process
always probes again, and failed validations are never stored.

#### Pins on the parse path

Ordinary parsing (`get_parser`, `acquire_parser`, `list_languages`,
`chunk_file` and everything that resolves parsers through `chunker.parser`)
reads the user-config pin file once per process, when it builds its registry.
`--trusted-artifacts` applies only to the grammar commands. A local compiled
grammar (the combined library, the package or checkout build directory,
`~/.cache/treesitter-chunker/build`, `CHUNKER_GRAMMAR_BUILD_DIR`) is used only
when the pin file pins its language, or when it is a package-supplied file of
our own wheel (below). A pinned library is loaded from a verified, admitted
private copy named `chunker-admitted-*` in the temporary directory, never from
the candidate path; a package-supplied file is loaded in place. Other local libraries are ignored, and resolution continues to
the official `tree-sitter-python`/`tree-sitter-javascript` wheels,
`treesitter-chunker-typescript-grammar` (TypeScript and TSX), the
language-pack and the BAML companion. A combined library is admitted per
language: pinning one language in it admits no other.

On POSIX the process removes its admitted copies at exit. Windows cannot
delete a loaded library, so copies stay there after exit; they hold approved
bytes and can be removed once no chunker process is running.

A defective user-config pin file grants no local trust. Parsing continues:
package-supplied grammars keep working, one warning names the file and the
defect, and the `LanguageNotFoundError` for a language that would have needed
a pin repeats the defect and lists the local candidates that were not used.

**Package-supplied grammars of our own wheel.** A native file directly in the
installed package's `chunker/data/grammars/build/` is trusted without a pin
only when it is listed in the installed `treesitter-chunker` distribution's
`RECORD` with a `sha256` that matches its bytes. A file whose bytes differ
from `RECORD` is never loaded, and no pin can admit it. A file with no `RECORD`
entry (for example `grammar build` output, an editable install or a source
checkout) is an ordinary local candidate that needs a pin.

**On-demand fetch-and-build is retired.** A language that no source provides
raises `LanguageNotFoundError`. Earlier versions cloned and compiled a grammar
from `config/grammar_sources.json` in the background, into `grammars/` and
`build/` in the current directory. Build deliberately with the grammar
commands, review the result, and pin its digest.

Parsing finds only files named `<language>.so` (`.dylib` on macOS, `.dll` on
Windows) in the local directories above. It does not find the
`lib<language>.so` of `GrammarInstaller` or the `tree_sitter_<language>.so` of
the click group's `build`, nor, on macOS and Windows, the `<language>.so` that
`grammar install` publishes. Copy such a file to `CHUNKER_GRAMMAR_BUILD_DIR`
under the expected name; its pin stays the same.

**Every grammar subcommand is pin-dependent.** The group resolves the active
pin source before any subcommand runs. A missing or defective option file, or
a present but defective config file when the option is absent, is a usage
error: every subcommand (`list`, `info`, `install`, `update`, `remove`,
`diagnose`, `health`, `validate`) exits **2** with a message naming the file
and the defect, before discovery, any probe or any native load. No subcommand
only warns. `--help` is unaffected. Fix or remove the file, or name a valid
file with `--trusted-artifacts`. A missing config file is not an error; it
supplies no pins.

### `grammar list`
Lists all installed grammars with their health status.

**Output:**
```
📋 Grammar Status Summary:
   Total grammars: 2
   Healthy: 1
   Problematic: 1

🔍 Individual Grammar Status:
   ⚠️ java: incompatible
      - Native admission failed: untrusted
      💡 Supply an independently approved SHA-256 provenance pin
      💡 Grammar source repository is available

   ✅ kotlin: healthy
      💡 Grammar appears to be working correctly
      💡 Grammar source repository is available
```

The list contains only languages with a library file in the build directory.

### `grammar info <language>`
Provides detailed information about a specific grammar.

**Exit status:** 0 only when the printed status is `healthy`; 1 for any other
status or an error. The report is printed either way.

**Output:**
```
📊 Grammar Information: python
==================================================
Status: ✅ healthy

💡 Recommendations:
   - Grammar appears to be working correctly
   - Grammar source repository is available

🔧 Compatibility:
   Tree-sitter version: 0.26.1
   System architecture: x86_64
   OS platform: Linux
   Compilation date: unknown
   Compatibility score: 80.0%

📁 Source Repository:
   URL: https://github.com/tree-sitter/tree-sitter-python.git
   Latest commit: abc1234 Update Python 3.12 support
   Directory: /path/to/grammars/tree-sitter-python
   Has package.json: True
   Has grammar.js: True
```

### `grammar install <language> <repo_url> [--branch <branch>] [--allow-npm-scripts]`
Installs a grammar from a Git repository. When the repository contains
`package.json`, install and update run `npm install --ignore-scripts`. This
prevents npm lifecycle hooks such as `postinstall` from running code from the
grammar or its dependencies during dependency installation.

If a grammar requires those hooks, review the revision and its dependencies
before passing `--allow-npm-scripts`. The hooks run with your user permissions.
Each opt-in dependency install removes `node_modules` from the checkout root
and its declared npm workspaces. Workspace checkouts require npm with
`exec --workspaces` support. A symlink or Windows junction at a selected
`node_modules` is removed without following it. Discovery or cleanup errors
stop the build. After cleanup the command runs `npm install --ignore-scripts=false` once. This can download
dependencies again. npm runs the current revision's approved dependency hooks
before the grammar's install hooks, including on retry after a default install.
With npm 12, dependency hooks also need approval under npm's `allowScripts`
policy. The command reports npm's warnings, including which packages need review.
In the grammar checkout, run `npm install-scripts ls` to inspect pending hooks.
If you trust a specific dependency, run `npm install-scripts approve <package>`
there, then retry the incomplete grammar command with `--allow-npm-scripts`.

Python callers can pass `allow_npm_scripts=True` to
`UserGrammarTools.install_grammar` or `UserGrammarTools.update_grammar`.

After generation, install and update compile canonical C grammars with
`gcc` (or `cc` when gcc is unavailable). The checkout must have
`src/parser.c` and may have `src/scanner.c`. C++ scanners and additional
C sources require another build route. The compiler writes a fresh
`<language>.so` in a private directory on every platform. Publication checks
its bytes against the approved SHA-256 pin. A failed compile or admission
leaves any previously installed library in place.

To produce the pin independently, use the compiler, relative inputs and
platform flags in [the compiler recipe](#producing-a-pin-for-grammarinstaller).
For this command use `<language>.so` as the output basename and, on macOS,
`-Wl,-install_name,@rpath/<language>.so`. Review the resulting digest and
supply it in your trusted artifacts file.

```bash
python -m chunker.cli grammar --trusted-artifacts pins.json install json https://github.com/tree-sitter/tree-sitter-json.git --branch master
```

After a successful build the CLI reports `Compiled and published json.so`
and `Validated grammar installation`.

> **Empty submodule placeholders:** Delete an empty `grammars/tree-sitter-<language>`
> directory (e.g., from an uninitialized git submodule) before you run install or
> update. Otherwise git acts on the enclosing repository: install changes its
> `origin` URL, and both commands can check out another commit there. Only `TreeSitterGrammarManager.fetch_grammar()` (in
> `chunker.grammar.manager`) detects an empty directory and clones again.

### `grammar update <language> [--allow-npm-scripts]`
Updates an existing grammar to the latest commit of the repository's `main`
branch. There is no branch option: the update fails for a repository without
`main`, such as tree-sitter-json. For such a grammar run `grammar install` again
with the remote branch, for example `--branch origin/master`; plain
`--branch master` rebuilds the commit you already have. A changed library needs a
new approved pin.

To enable required hooks for a trusted new revision, pass the option on that
update, for example `python -m chunker.cli grammar update kotlin
--allow-npm-scripts`. If generation fails, you can retry the same revision with
the option. A completed update skips npm and generation
until a new revision is available. If another install or update is already using
the checkout, the command reports it as busy. Retry after that operation finishes.

**Example:**
```bash
python -m chunker.cli grammar --trusted-artifacts pins.json update kotlin
```

**Output:**
```
🔄 Updating grammar for kotlin...

📋 Update Result:
   Status: success

✅ Steps completed:
   - Fetched latest changes
   - Updated to latest version
   - Updated dependencies
   - Regenerated grammar
   - Updated compiled grammar library

🎉 Successfully updated kotlin grammar!
```

### `grammar remove <language>`
Removes a grammar and its source code.

**Example:**
```bash
python -m chunker.cli grammar remove kotlin
```

**Output:**
```
🗑️ Removing grammar for kotlin...
Are you sure you want to remove kotlin? (y/N): y

📋 Removal Result:
   Status: success

✅ Steps completed:
   - Removed compiled grammar library
   - Removed compiled grammar library: kotlin.so
   - Removed grammar source directory

🎉 Successfully removed kotlin grammar!
```

### `grammar diagnose <language>`
Diagnoses issues with a specific grammar.

**Exit status:** the same as `grammar info`: 0 only when the printed status is
`healthy`; 1 for any other status or an error.

**Example:**
```bash
python -m chunker.cli grammar diagnose java
```

**Output:**
```
🔍 Diagnosing grammar for java...

📊 Grammar Information: java
==================================================
Status: ⚠️ missing

❌ Issues:
   - Grammar library /path/to/java.so not found
   - Grammar source repository not found: /path/to/grammars/tree-sitter-java

💡 Recommendations:
   - Check if the grammar source exists in grammars/ directory
   - Compile the grammar using the appropriate build script
   - Verify the grammar repository was cloned correctly
   - Clone the grammar repository to grammars/ directory

🔧 Compatibility:
   Tree-sitter version: 0.26.1
   System architecture: x86_64
   OS platform: Linux
   Compilation date: unknown
   Compatibility score: 80.0%

🛠️ Recovery Plan:
   Difficulty: easy
   Estimated time: 5-15 minutes
   Steps:
      1. Clone grammar repository: git clone <repo_url> grammars/tree-sitter-java
      2. Navigate to grammar directory: cd grammars/tree-sitter-java
      3. Install dependencies: npm install --ignore-scripts (if package.json exists)
      4. Generate grammar: tree-sitter generate
      5. Copy the compiled java.so library to /path/to/java.so
      6. Supply an independently approved SHA-256 provenance pin for the final artifact
```

### `grammar health`
Checks overall system health for grammar management.

**Output:**
```
🏥 Checking system health for grammar management...

📋 System Health Report:
==================================================

🔧 System Requirements:
   ✅ Tree Sitter Cli: Available
   ✅ Node Npm: Available
   ✅ Git: Available
   ✅ Compiler: Available
   ✅ Python Deps: Available

📁 Directory Permissions:
   ✅ build directory: readable, writable, executable
   ✅ grammars directory: readable, writable, executable

📊 Overall Health Score: 100.0%
🎉 System is fully ready for grammar management!
```

### `grammar validate`
Validates all installed grammars.

**Output:**
```
🔍 Validating all installed grammars...

📋 Validation Results:
   Total grammars: 2
   Healthy: 1
   Problematic: 1

⚠️ Problematic Grammars:
   - java: incompatible
     Issue: Native admission failed: untrusted
     Recommendation: Supply an independently approved SHA-256 provenance pin
     Recommendation: Grammar source repository is available
```

## Error Handling

### Common Issues and Solutions

`missing`, `corrupted` and `incompatible` are statuses of the grammar commands.
Parsing falls back to a packaged grammar when a local library is not usable. If
there is none, it raises `LanguageNotFoundError`, which names any rejected local
files.

#### Missing Grammar Library
**Symptoms:** `grammar diagnose` reports `missing`

**Solutions:**
1. Check if grammar source exists in `grammars/` directory
2. Clone the grammar repository: `git clone <repo_url> grammars/tree-sitter-<language>`
3. Install dependencies: `npm install --ignore-scripts` (if package.json exists)
4. Generate grammar: `tree-sitter generate`
5. Compile it with [the compiler recipe](#producing-a-pin-for-grammarinstaller)
6. Copy the library to the build directory as `<language>.so` (`.dylib` on macOS, `.dll` on Windows)
7. Review the library and add its SHA-256 to your [approved pins](#approved-pins)

When the pin is already approved, `grammar install` does steps 2 to 6, but always
publishes `<language>.so`. For parsing on macOS and Windows, copy that file under
the native name as described in [Pins on the parse path](#pins-on-the-parse-path).

#### Corrupted Grammar Library
**Symptoms:** `grammar diagnose` reports `corrupted`

**Solutions:**
1. Remove the corrupted library file
2. Clean grammar source: `git clean -fd`
3. Pull latest changes: `git pull origin <branch>`
4. Regenerate, compile, copy and pin the grammar as in steps 4 to 7 above

#### Incompatible Grammar
**Symptoms:** `grammar diagnose` reports `incompatible`

**Solutions:**
1. For `untrusted`, supply the [approved pin](#approved-pins) of this library
2. For `integrity_mismatch`, the file differs from its pin: restore the approved file, or review the new build and then update the pin. If the file came with the installed `treesitter-chunker` package, reinstall the package; no pin can admit a changed package file
3. Check system compatibility requirements
4. Verify tree-sitter version compatibility
5. Recompile grammar on current system
6. Check for architecture-specific issues
7. Consider using a different grammar version

### Recovery Plans

The system automatically generates recovery plans for problematic grammars:

```
🛠️ Recovery Plan:
   Difficulty: easy
   Estimated time: 5-15 minutes
   Steps:
      1. Clone grammar repository: git clone <repo_url> grammars/tree-sitter-<language>
      2. Navigate to grammar directory: cd grammars/tree-sitter-<language>
      3. Install dependencies: npm install --ignore-scripts (if package.json exists)
      4. Generate grammar: tree-sitter generate
      5. Copy the compiled <language>.so library to /path/to/<language>.so
      6. Supply an independently approved SHA-256 provenance pin for the final artifact
```

`tree-sitter generate` writes C source only. Compile it before step 5, as
described under [Missing Grammar Library](#missing-grammar-library).

## System Requirements

### Required Tools
- **tree-sitter CLI**: `npm install -g tree-sitter-cli`
- **Node.js and npm**: For grammar compilation
- **Git**: For managing grammar repositories
- **C compiler**: the first `gcc` on `PATH`, or `cc` if gcc is missing (on
  macOS, Xcode's `gcc` is Apple clang; on Windows, MinGW-w64 gcc).
  `GrammarInstaller` falls back to `make` and the tree-sitter CLI for grammars
  the controlled route does not build; `grammar install` has no fallback.
- **Python tree-sitter**: `pip install tree-sitter`

### Directory Structure
```
project_root/
├── chunker/
│   └── data/
│       └── grammars/
│           └── build/          # Compiled grammar libraries
└── grammars/                   # Grammar source repositories
    ├── tree-sitter-python/
    ├── tree-sitter-rust/
    └── ...
```

`project_root` is the directory that contains the `chunker` package: your
checkout, or `site-packages` for an installed package. It is not the current
directory, and the command has no option to change it. Python callers choose both
directories with `UserGrammarTools(build_dir, grammars_dir)`. Install does not
create the build directory; `grammar health` shows whether it exists.

The exported `GrammarRegistry` and the Click grammar commands recognize
`lib<language>` and `tree_sitter_<language>` with a `.so` extension on every
platform. They also recognize `.dylib` on macOS and `.dll` on Windows.
Within each directory, existing `.so` names take precedence, and `lib` takes
precedence over `tree_sitter_` for the same extension. The separate legacy
grammar tools use the unprefixed native filename and fall back to `<language>.so`.

For compiled grammars, the Click `list` summary and each row report admission
for the displayed file under the command’s approved pins or verified package
record. With `--all`, each shadowed file has its own status. The structured
`ComprehensiveGrammarCLI.list_grammars` output includes `status` and
`validation_reason` for compiled entries. On a load failure, `validate`
identifies the requested symbol to check.

A fresh canonical compatibility check reports the STANDARD validator’s
missing-sample warning. A grammar without built-in or caller samples receives
an `unknown` assessment with score 0.3. Database-backed canonical checks can
reuse an existing version-matched assessment within its normal expiry period.

## Best Practices

### Grammar Installation
1. **Use official repositories** when possible
2. **Check compatibility** with your system
3. **Keep grammars updated** for latest language support
4. **Validate installations** after completion

### Troubleshooting
1. **Start with system health check**: `grammar health`
2. **Diagnose specific issues**: `grammar diagnose <language>`
3. **Follow recovery plans** step by step
4. **Check system requirements** if issues persist

### Maintenance
1. **Regular updates** of installed grammars
2. **Monitor grammar health** with `grammar list`
3. **Clean up unused grammars** to save space
4. **Backup important grammars** before major changes

## Advanced Usage

### Programmatic Access

`GrammarValidator.validate_grammar` reports missing files and directories with
the actionable `Grammar file does not exist` and `Grammar path is not a file`
messages at every validation level. Those invalid results retain the requested
level and are returned before cache lookup or storage. Regular-file validation
and its cache behavior remain unchanged; this is not native admission or race
protection.

Compatibility breaking-change reports calculate a percentage slowdown only
when the old average parse time is available and positive. A zero, missing or
nonpositive baseline does not establish a percentage regression; independently
detected incompatibility and parse-success regressions remain in the report.

Detailed compatibility checks classify supplied parse-time metadata above two
seconds as slow (score multiplier 0.8) and above five seconds as very slow
(multiplier 0.5 and degraded compatibility). Exactly two seconds receives no
penalty; exactly five stays in the slow category. The slow warning applies above
two through five seconds. The timing adjustment preserves incompatible validation
results. Sample checks retain independent validation incompatibility, even when
some samples parse successfully. Without validation errors, success below 0.5
is incompatible and success from 0.5 through below 0.8 is limited; sample counts,
parse errors and existing score multipliers remain available in the result.
These thresholds interpret metadata; they do not impose a wall-clock test gate.

For a local candidate (`check_compatibility(..., grammar_path=...)`, as
`SmartSelector` uses), the validator's `No test samples available for
<language>` warning is an evidence gap, not a quality finding. Caller
`code_samples` parsed with the candidate decide the level. With the gap and no
caller samples, nothing was parsed, so the result is `UNKNOWN` (score 0.3)
whatever other warnings are present; every warning stays in the result. Other
validation warnings give `DEGRADED` only when there is parse evidence.

An explicit `GrammarManager(cache_dir=...)` supplies the validation cache root for
its registry, installer and default `CompatibilityChecker`/`GrammarTester`
validators. Passing an actual `validator=` object to either helper preserves that
object and its chosen cache root. `user_dir=...` is the user-grammar discovery
directory; set it separately to isolate discovered user grammars as well.
Installation still writes to `<cache_dir>/grammars`.

Validators, installers and managers that share a cache root coordinate through
the lock file `<cache_dir>/.txn.lock` (treesitter-chunker#370). Each validation
record is merged into a fresh read of `validation_cache.json` and published by an
atomic replace, so concurrent validators keep each other's records, and
`cleanup_cache` prunes expired records the same way. A link or other non-regular
file at `validation_cache.json` is refused rather than followed: the validator
logs a warning and keeps working without persisted records, and `cleanup_cache`
reports it in `errors`. The `.txn/` directory beside the lock file holds the
transaction control area; leave both in place. Coordination covers one host and a
local filesystem only, and a cache root inside another root's `downloads/`,
`builds/` or `.txn/` is refused. The cache root must be writable, because every
reader takes the lock: on a read-only root (for example, a pre-populated image),
existing records are not loaded and new ones are kept in memory only.

Installers clone and build inside private staging directories,
`downloads/.txn-staging/<id>/` and `builds/.txn-staging/<id>/`, and run each `git`
and build command in its own process group (a job object on Windows), which is
killed and confirmed empty before anything is published, also when the install is
interrupted. The
`downloads/` and `builds/` cache entries are published only after the grammar is
installed. `cleanup_cache` re-checks every candidate entry under the lock, so it
never deletes an entry published after it started, and `bytes_freed` counts only
bytes it actually deleted. Links and junctions inside entries are removed without
touching their targets. A staging directory left by a crashed installer is never
deleted automatically; remove it once no install is running (see the cache
transaction contract for the full list of leftovers). Staging and retired items
stay inside the directory they belong to (hidden `.txn-staging/` and `.txn-retired/`
folders, which listings and cleanup ignore), so `downloads/`, `builds/` or
`grammars/` may each be a separate filesystem, such as a container volume.

`GrammarInstaller.install_grammar` installs only languages with an approved pin,
`GrammarInstaller(..., trusted_artifacts={"lang": {"sha256": "<64 hex>"}})`; an
unpinned language is refused before anything is cloned or built. It commits
under the lock: it captures copies of the current library and
`<lang>_install_info.json` in `.txn/rollback/<id>/`, writes the new metadata (now
including `artifact_sha256`), then replaces the library through the staged,
admitted publication used by the user-grammar tools. A failed update restores the
previous library and metadata together and reports whether the restore completed;
if it could not, the message names the retained rollback directory, whose
`rollback.json` describes how to finish by hand. If the library or metadata path
holds a link or other non-regular file, the restore refuses it without following
or replacing it, and the message names the path to delete, the `rollback.json` to
finish from, and the `install_grammar(...)` call to re-run. While only the new
revision is pinned, the restored previous library fails admission
(`integrity_mismatch`) and health reports it as `incompatible`; return the pin
to the previous revision, or retry the update, to use it again.

The separate Python `GrammarManager.remove_grammar(language, clean_cache=False)`
option retains that language's download and build cache while removing its
installed library and installation metadata. The default `True` cleans both
caches. `GrammarInstaller.remove_grammar` keeps its positional
`clean_dependencies` argument; cache control is a separate keyword-only
`clean_cache` argument. Dependency cleanup currently logs its intent. Both
methods take the cache lock to remove the installation and each cache entry. The
exported Click `grammar_cli remove` command uses default cleanup. The separate programmatic
`ComprehensiveGrammarCLI.remove_grammar(..., clean_cache=False)` retains its compiled
build copy while deleting installed user sources and libraries; `True` also removes
the build copy. Both values preserve packaged libraries. Its cache flag does not
add concurrent deletion coordination.

```python
from chunker._internal.user_grammar_tools import UserGrammarTools
from pathlib import Path

# Pins come from your own reviewed builds; without one, install returns an error
approved_pins = {
    "kotlin": {"sha256": "<64 hex digits>"},
    "custom-lang": {"sha256": "<64 hex digits>"},
}

# Initialize tools; the build directory must exist
build_dir = Path("chunker/data/grammars/build")
build_dir.mkdir(parents=True, exist_ok=True)
tools = UserGrammarTools(
    build_dir=build_dir,
    grammars_dir=Path("grammars"),
    trusted_artifacts=approved_pins,
)

# Install a grammar
result = tools.install_grammar(
    "kotlin",
    "https://github.com/fwcd/tree-sitter-kotlin.git"
)

# Check grammar health
health = tools.manager.diagnose_grammar_issues("kotlin")
print(f"Status: {health.status}")
```

### Custom Grammar Sources

```python
# Install from custom repository; its pin is in `trusted_artifacts` above
result = tools.install_grammar(
    "custom-lang",
    "https://github.com/username/tree-sitter-custom-lang.git",
    branch="develop"
)
```

### Batch Operations

```python
# Validate all grammars
all_health = tools.manager.validate_all_grammars()

# Check system health
system_health = tools.check_system_health()

# Generate recovery plans for all problematic grammars
for language, health in all_health.items():
    if health.status != "healthy":
        plan = tools.manager.generate_recovery_plan(language)
        print(f"Recovery plan for {language}: {plan['difficulty']}")
```

## Troubleshooting Guide

### Installation Failures

**Problem:** `npm install` fails
**Solution:** Check Node.js version and npm permissions

**Problem:** `tree-sitter generate` fails
**Solution:** Verify grammar.js file exists and syntax is correct

**Problem:** Permission denied errors
**Solution:** Check directory permissions and user access

### Runtime Issues

**Problem:** Grammar loads but parsing fails
**Solution:** Check grammar version compatibility with your code

**Problem:** Symbol not found errors
**Solution:** Recompile grammar on current system architecture

**Problem:** Memory errors during parsing
**Solution:** Check grammar complexity and system resources

### System Compatibility

**Problem:** Architecture mismatch
**Solution:** Recompile grammar on target architecture

**Problem:** OS compatibility issues
**Solution:** Use grammar versions compatible with your OS

**Problem:** Tree-sitter version mismatch
**Solution:** Update tree-sitter or use compatible grammar version

## Support and Resources

### Getting Help
1. **Check system health**: `grammar health`
2. **Review error messages** for specific guidance
3. **Follow recovery plans** provided by the system
4. **Check grammar repository** for known issues

### Useful Commands
- `grammar list` - Quick status overview
- `grammar health` - System requirements check
- `grammar diagnose <language>` - Detailed issue analysis
- `grammar validate` - Comprehensive validation

### Additional Resources
- [Tree-sitter Documentation](https://tree-sitter.github.io/tree-sitter/)
- [Grammar Development Guide](https://tree-sitter.github.io/tree-sitter/creating-parsers)
- [Community Grammars](https://github.com/topics/tree-sitter-grammar)

## Local grammar self-tests

The auxiliary helpers in `chunker.grammar_management.testing` use disposable
directories by default. `CLIValidator`, `SystemValidator` and
`PerformanceBenchmark` support context managers and a keyword-only `test_dir`.
They preserve caller files in a supplied root, keep helper-created configuration
in a private directory, and use supplied manager/configuration objects.
Cleanup errors are visible; use `cleanup()` when not using a context manager.
Default roots use a temporary parent outside operator home; if the normal
temporary directory is under home, the helper uses `/tmp` on POSIX or the Windows
system temporary directory. Failure to create that root is reported rather than
falling back to home. CLI negative checks use a private cache so colliding
caller-owned grammar names are not removed. Metadata timing reads the registry
without loading a grammar; native validation remains explicitly unsupported in
that benchmark. Cross-component observations cover configuration and cache
links; compatibility and selection simulations are explicitly unsupported.

`run_complete_test_suite()` returns observations without writing an operator-home
report. Supply `sample_path`, `language`, `grammar_path` and `trusted_artifacts`
(the approved pin for that grammar) for a real local workflow, and `report_path`
only when a UTF-8 JSON report is wanted. Without the pin the workflow fails with
`native admission untrusted`. The parent owns the temporary operation root and
reaps its bounded worker before cleanup. The worker admits the grammar and checks
parse errors. Process isolation is not a security sandbox for malicious code.

Missing/corrupt local artifacts, CLI missing-artifact exit codes, exported help,
configuration validation and bounded metadata operations are observed through
current APIs. Network/build/version lookup without offline fixtures, simulated
disk/permission recovery, invented usability scores, scalability and speculative
cache speedups are unsupported. Resource metrics are observations, and the suite
does not run a default minute-long stability loop. Summary counts distinguish
passes, failures and unsupported work; any observed failure prevents success.
Configuration observations omit directory paths that could refer to a cleaned
operation root; successful validation is recorded separately.
The compatibility-database capability check initializes a private SQLite file
in a bounded worker, reaped before cleanup. It does not inspect or modify a
caller's existing compatibility database.
Timeout cleanup also waits for the interpreter behind a Windows virtual-environment
launcher before deleting the worker's files.

The grammar-management `CompatibilityDatabase` closes its connection after each
operation, including failures. Cleanup commits both deletions before vacuuming,
then closes the connection; a failure in either deletion rolls back the transaction.

The separate language-compatibility database updates its live selection schema
after a successful language or grammar version upsert. Replacements use the
persisted metadata and record order immediately, matching a cold reopen.
Failed writes retain the previous live and persisted state. Direct schema-only
additions are not persisted database records and are discarded by the next
successful language or grammar version upsert.

Compatibility records have one canonical row per language, grammar version and
language version, including an unspecified (`None`) language version. Repeated
writes replace that key's row in write order. Reads prefer an exact concrete
version over a newer unspecified fallback; a fallback reports its stored `None`,
so it does not establish compatibility with the requested version. The checker
treats such a fallback as a cache miss for a concrete request and evaluates the
request before storing its concrete result. Unspecified checker requests still
reuse fresh unspecified records.

On the first open of a legacy database, duplicate unspecified records are
reconciled in one write transaction. The greatest timestamp wins, with the
greatest original ID breaking ties. Every displaced complete row is preserved
in `compatibility_results_null_archive` with its original ID. Any migration
failure rolls back the archive, reconciliation and unique index together.
That first open needs write access and waits for SQLite's normal write-lock
timeout; it raises if migration cannot complete. Subsequent migrated opens
do not acquire this migration write lock. Keep a backup when moving between
software versions. Partial indexes require SQLite 3.8 or newer.

Canonical history, record counts, date spans and retention exclude the archive;
the file-size statistic includes all SQLite storage. Cleanup retains the archive,
and normal replacements do not add migration-history rows. Archive export or
removal is a separate operator action outside these APIs.

## Conclusion

The smart grammar management system provides comprehensive tools for managing tree-sitter grammars with intelligent error handling and user guidance. By following the best practices and using the provided tools, you can maintain a healthy and up-to-date grammar ecosystem for optimal code parsing performance.

For additional support or feature requests, please refer to the project documentation or create an issue in the project repository.


## Controlled build routes (Consiliency/treesitter-chunker#630)

Reproducibility means equal raw SHA-256 bytes for identical generated sources,
compiler/linker, architecture, SDK, deployment target, flags and environment.
It does not promise equality across toolchains. Source includes and inputs use
relative POSIX paths; output basenames remain stable. Pins that no longer match
fail closed: review new artifacts and explicitly replace approved pins. No
normalization, automatic repinning or `native_probe.v1` change is performed.

| Route | Public basename | Controlled compiler / standard | Scope |
| --- | --- | --- | --- |
| Installer gcc/cc | `lib<language>.so` | gcc then cc / no added standard | Existing bytes unchanged |
| `grammar build` | `tree_sitter_<language>.so` | gcc then cc / C99 | Canonical C only; C++ scanners fail before compilation |
| Individual TreeSitterGrammarBuilder | `<language>.so`, `.dylib`, `.dll` | gcc then cc / C11 | Canonical parser plus optional C scanner |
| Downloader | `<grammar_path.name.split('-')[0]>.so` | explicit CC, otherwise cc then gcc / no added standard | Scanner priority is C, then cc, then cpp |
| GrammarManager | `my-languages.so` on every host | gcc then cc / no added standard | Sorted `src/*.c` members |
| Unix BuildSystem | `my-languages.so` or `.dylib` | gcc then cc / no added standard | Sorted root and src C inputs |
| Combined TreeSitterGrammarBuilder | `languages.so`, `.dylib`, `.dll` | gcc then cc / no added standard | Each member's parser plus optional C scanner |
| Manual wheel | embedded combined library | above Unix recipe | Embedded bytes only; whole archive excluded |
| Installer make, then tree-sitter build | `lib<language>.so` | uncontrolled | Compatibility fallbacks; tree-sitter is last |
| Windows BuildSystem | `my-languages.dll` | existing MSVC | Excluded from reproducibility guarantee |
| Individual C++/noncanonical compatibility | existing filenames | existing compiler and command | Uncontrolled; no retry after a controlled failure |
| UserGrammarTools install/update | `<language>.so` | gcc then cc / no added standard | Canonical C parser and optional C scanner; publication requires approved pin |

Every controlled route links undefined symbols strictly on Linux (`-Wl,-z,defs`),
without adding `-lm`. Combined macOS builds no longer use dynamic lookup.
The CLI no longer inherits distutils/sysconfig `-DNDEBUG`; assertions are active.
Pre-generated CLI parsers need neither Node nor a generator probe. Missing parsers
require a parent-resolved `tree-sitter generate`; no global npm install occurs.

Controlled combined members are preflighted before compiler probes or compilation.
Missing, C++-scanner and symlinked members are omitted and reported; accepted peers still
build. No accepted members means zero processes. A link failure fails every member.
GrammarManager keeps requested-but-never-fetched keys absent. BuildSystem reports
omissions in `errors`, even on success, and preserves requested `languages`.
The excluded Windows/MSVC route keeps its full requested list and does not use
controlled-member preflight.
Unknown or host-mismatched labels fail before processes. Labels select filenames;
link flags use host `sys.platform`. macOS install names are `@rpath/<actual basename>`;
MinGW links directly to the stable basename with timestamp and automatic image base disabled.

Single-invocation combined builds retain pre-existing cross-grammar header shadowing:
an angle-bracket include can select another member's header (the panel's `ab`
fixture demonstrates this). Sorted includes make selection deterministic, not
necessarily correct for each grammar's ABI. No duplicate-definition override is used.
Symlink preflight checks the inclusive clone-to-build span and src inputs;
directories above the clone root, and the shared grammars directory itself, are
not inspected. It is not a sandbox against concurrent replacements or includes
outside src, such as TypeScript `common/`. Installer declines can still reach its existing fallbacks.

Make can copy a pre-existing committed binary via its existing first-result selection.
Make and tree-sitter fallback bytes are not guaranteed reproducible even across
rebuilds on one host; a previously approved pin can fail on every rebuild.
SDK and `MACOSX_DEPLOYMENT_TARGET`, `__DATE__`/`__TIME__`, debug flags, annobin and
`-frecord-gcc-switches` remain reproducibility inputs or sources of path variance.

Tools are resolved once in the parent per operation, before child cwd dispatch.
Explicit downloader `CC` is one executable, never shell-split; missing explicit CC
fails without fallback. Legacy downloader C++ retains its existing command.
Grammar generation and native builds still require trusted sources. Disabling npm
lifecycle scripts covers only dependency installation. UserGrammarTools publishes
only the library it compiled, never one found in the checkout. CLI
parse/test/validation-only npx calls, no-cwd diagnostic version probes, `scripts/run_deadline_load_harness.py`, the BAML
companion, dependency-distributed wheels and historical archive scripts are excluded.
