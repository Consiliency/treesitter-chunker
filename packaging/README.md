# Native packaging — suspended

The owner approved PyPI-only v5 distribution on 2026-09-11, and it still applies to
10.0.0. The Debian and RPM recipes in this directory are the remaining repair
inputs; they are not supported installation methods. Version, dependency and
architecture repairs are still required. Do not use these recipes to publish
packages. The Homebrew and conda templates were retired (treesitter-chunker#679);
the main package is installed from PyPI.

The native workflow has no tag/build/upload path, and manual dispatch fails.
Re-enablement requires all [native rebuild gates](../docs/packaging.md#native-distribution-rebuild-backlog),
including clean platform installation evidence and gated artifact publication.
Local source builds and local grammar compilation remain available.
