# TreeSitter Chunker for VS Code

Semantic code chunking extension for Visual Studio Code using Tree-sitter for intelligent code analysis.

> **Status: chunking and export do not work with current treesitter-chunker
> releases.** The extension calls `python -m chunker.cli chunk` and
> `python -m chunker.cli export`, and the package has neither command there.
> `Chunk Current File` fails with `invalid choice: 'chunk'`, `Chunk Workspace`
> reports 0 files, and there is nothing to show or export. Use the command line
> instead: `treesitter-chunker chunk FILE --json`. The rest of this page
> describes how the extension behaves when these calls succeed.

## Features

- **Chunk Current File**: Analyze the current file and extract semantic code chunks
- **Chunk Workspace**: Process the supported files in your workspace, except those in `node_modules`
- **Visual Chunk Boundaries**: See chunk boundaries highlighted in your editor after `Chunk Current File`
- **Export Chunks**: Export chunks to JSON, JSONL, or Parquet formats
- **Context Menu Integration**: Right-click in the editor to chunk the current file

## Supported Languages

- Python (.py)
- JavaScript (.js)
- TypeScript (.ts)  
- Rust (.rs)
- C (.c)
- C++ (.cpp; .cc and .cxx only with `Chunk Current File` from the Command Palette)

## Requirements

- VS Code 1.74 or higher
- Python 3.14 or higher
- treesitter-chunker package installed in the Python that `treesitter-chunker.pythonPath` names: `pip install treesitter-chunker`

## Extension Settings

This extension contributes the following settings:

* `treesitter-chunker.pythonPath`: Path to Python executable (default: "python")
* `treesitter-chunker.exportFormat`: Export format, json/jsonl/parquet (default: "json")
* `treesitter-chunker.showChunkBoundaries`: Show visual chunk boundaries in editor (default: true)
* `treesitter-chunker.chunkTypes`: Chunk types per language. The extension does not read this setting yet, so changing it has no effect

## Usage

1. **Chunk a Single File**:
   - Open a supported file
   - Use Command Palette: `TreeSitter Chunker: Chunk Current File`
   - Or right-click in the editor and select `TreeSitter Chunker: Chunk Current File`
   - The same item in the Explorer menu chunks the file in the active editor, not the file you clicked

2. **Chunk Entire Workspace**:
   - Use Command Palette: `TreeSitter Chunker: Chunk Workspace`
   - Progress will be shown in notifications

3. **View Chunks**:
   - After chunking, use: `TreeSitter Chunker: Show Chunks`
   - Opens a webview with the chunks of the file in the active editor

4. **Export Chunks**:
   - After chunking, use: `TreeSitter Chunker: Export Chunks`
   - Exports the file in the active editor
   - Choose the output location. The format comes from `treesitter-chunker.exportFormat`

## Configuration Example

```json
{
  "treesitter-chunker.pythonPath": "/usr/bin/python3",
  "treesitter-chunker.exportFormat": "jsonl",
  "treesitter-chunker.showChunkBoundaries": true
}
```

## Development

To build the extension:

```bash
npm install
npm run compile
```

To package, first add the `icon.png` that `package.json` names (it is not in the
repository), then run:

```bash
npx @vscode/vsce package
```

## License

MIT