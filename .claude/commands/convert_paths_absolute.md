---
allowed-tools: Read,Bash,Edit,Write
description: Converts relative paths in .claude/settings.json command scripts to absolute paths
---

# convert_paths_absolute

This command converts all relative paths in .claude/settings.json command scripts to absolute paths. The tracked settings do not need it: each hook command first changes to the repository root, so it works from any directory of any checkout. Do not commit the result or the backup, because absolute paths are valid for one checkout only.

## Instructions
- Get the repository root using git rev-parse --show-toplevel
- Read the .claude/settings.json file
- Parse the JSON content to find all hook commands (`hooks.<event>[].hooks[].command`)
- Identify relative paths in the command scripts (paths that don't start with / or ~)
- Convert each relative path to an absolute path by prepending the repository root
- Update the settings.json file with the converted absolute paths
- Show the user what changes were made
- Handle cases where paths might be arguments to commands (e.g., python relative/path/script.py)
- Preserve the existing JSON formatting and structure
- Create a backup of the original settings.json before making changes