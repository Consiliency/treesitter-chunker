# GraphML Export Documentation

## Overview

The GraphML exporter converts code chunks and their relationships into GraphML format, a standard XML-based format for representing graphs. This enables visualization and analysis in tools like yEd, Gephi, Cytoscape, and other graph visualization software.

## Features

### Core Features
- **GraphML XML output** - Generates XML documents with GraphML elements; schema validation is separate
- **Metadata export** - Exports file path, line span, chunk type, node type, language and every metadata entry as node attributes, and relationship properties as edge attributes; `content` is not exported, but with `include_retrieval_metadata=True` the `semantic_text` metadata contains the source code
- **Relationship export** - Writes the relationships that you add or that `extract_relationships` finds
- **XML safety** - Properly escapes special characters in exported values
- **UTF-8 support** - Handles international characters correctly

### Visualization Features
- **Customizable node colors** - Map chunk types to specific colors
- **Customizable node shapes** - Map chunk types to shapes (rectangle, ellipse, etc.)
- **Edge styling** - Color relationships by type
- **Automatic attribute discovery** - Dynamically creates GraphML keys for all properties

### Extended Features (yEd Support)
- **yEd-specific extensions** - Enhanced visualization in yEd graph editor
- **Node styling** - Fill color, border, shape and label text per chunk type
- **Edge styling** - Line color, style and width per relationship type, with a target arrow
- **No layout** - All nodes are written at the same position; run a layout in yEd after opening the file

## Usage

### Basic Usage

```python
from pathlib import Path

from chunker import chunk_file
from chunker.export.graphml_exporter import GraphMLExporter

# Create exporter
exporter = GraphMLExporter()

# Add chunks
chunks = chunk_file("example.py", "python")
exporter.add_chunks(chunks)

# Add relationships
exporter.add_relationship(chunks[0], chunks[1], "CALLS", {"line": 42})

# Export to file
exporter.export(Path("output.graphml"))
```

### With Visualization Hints

```python
# Add visualization hints for better rendering
exporter.add_visualization_hints(
    node_colors={
        "function_definition": "#4287f5",
        "class_definition": "#42f554"
    },
    edge_colors={
        "CALLS": "#ff0000",
        "DEFINES": "#0000ff",
        "HAS_METHOD": "#00ff00"
    },
    node_shapes={
        "function_definition": "ellipse",
        "class_definition": "rectangle"
    }
)

# Export with pretty printing
graphml_str = exporter.export_string(pretty_print=True)
```

Node hints match the chunk type: `metadata["chunk_type"]` if you set it,
otherwise the chunk's `node_type`, which differs between languages. Hints apply
only to nodes and edges already in the exporter, so add those first.

### Automatic Relationship Extraction

```python
# Automatically extract relationships from the chunk hierarchy and metadata
exporter.extract_relationships(chunks)
# This creates:
# - DEFINES edges from the chunk that parent_chunk_id names
# - HAS_METHOD edges as well, when that parent is a class and the child a method
# - CONTAINS edges from the chunk that metadata["parent_id"] names
# - CALLS and IMPORTS edges where an entry of metadata["calls"] or
#   metadata["imports"] equals the metadata["name"] of a chunk
```

`chunk_file` sets neither `metadata["parent_id"]` nor `metadata["name"]`, so its
chunks get only `DEFINES` and `HAS_METHOD` edges. To add inferred calls, see the
[GraphML walkthrough](export-formats.md#graphml-walkthrough).

### yEd Output

```python
from pathlib import Path

from chunker.export.graphml_yed_exporter import GraphMLyEdExporter

yed_exporter = GraphMLyEdExporter()
yed_exporter.default_node_styles["class_definition"] = {
    "shape": "rectangle",
    "fill": "#42f554",
    "border": "#2eb83a",
    "text": "#000000",
}
yed_exporter.add_chunks(chunks)
yed_exporter.extract_relationships(chunks)
yed_exporter.export(Path("yed.graphml"))
yed_exporter.export(Path("plain.graphml"), use_yed=False)  # Without yEd graphics
```

The yEd graphics come from `default_node_styles` (by chunk type) and
`default_edge_styles` (by relationship type). A chunk type without an entry gets
the `function` style, and a relationship type without an entry gets the `CALLS`
style. `add_visualization_hints` adds `color` and `shape` data but does not
change the yEd graphics.

## GraphML Structure

### Generated Keys

The exporter automatically generates GraphML key definitions for all unique attributes found in nodes and edges:

```xml
<key id="node_label" for="node" attr.name="label" attr.type="string"/>
<key id="edge_label" for="edge" attr.name="label" attr.type="string"/>
<key id="n_label" for="node" attr.name="caller_label" attr.type="string"/>  <!-- caller metadata named "label" -->
<key id="n_file_path" for="node" attr.name="file_path" attr.type="string"/>
<key id="n_start_line" for="node" attr.name="start_line" attr.type="int"/>
<key id="n_chunk_type" for="node" attr.name="chunk_type" attr.type="string"/>
<!-- Additional keys for all metadata properties -->
```

### Node Structure

Each code chunk becomes a node with:

- Occurrence ID from `node_id`, then `chunk_id`, then the existing `generate_id()` fallback
- Label showing the chunk type
- All properties from the chunk metadata; lists and dictionaries are written as their Python text

```xml
<node id="11ab83ccfc590ede648273b0f793478287d72165">
  <data key="node_label">function_definition</data>
  <data key="n_file_path">src/main.py</data>
  <data key="n_start_line">1</data>
  <data key="n_end_line">10</data>
  <data key="n_chunk_type">function_definition</data>
  <data key="n_node_type">function_definition</data>
  <data key="n_language">python</data>
  <!-- Additional metadata -->
</node>
```

### Edge Structure

Relationships become directed edges with:
- Source and target node IDs
- Relationship type as label
- Additional properties from relationship metadata

```xml
<edge id="e0" source="11ab83ccfc590ede648273b0f793478287d72165" target="de01d945ef49728dd8a6e30c7455dc5cc246c22f">
  <data key="edge_label">CALLS</data>
  <data key="e_line">3</data>
</edge>
```

### Structural label key migration for 6.0.0

The two direct GraphML modules use `node_label` for a chunk's structural type
and `edge_label` for a relationship type. Caller metadata keeps `n_<name>` and
`e_<name>` keys. In particular, caller metadata named `label` uses `n_label` or
`e_label`; its key ID, type and value remain separate from the structural
label. Its declared `attr.name` is `caller_label`; see
[caller label names](#caller-label-names-for-name-keyed-readers). Names such as `node_label`, `edge_label` and `metadata_label` are ordinary
metadata and receive the same prefixes regardless of property insertion order.

This was a BREAKING key-ID change in 6.0.0. Regenerate graph output and
update consumers that selected the old structural `n_label`/`e_label` keys to
read `node_label`/`edge_label`. Plain, yEd, compact, pretty and delegated output
share this ID rule. The package-level structured exporter is a separate API;
XSD validation is outside this repair (treesitter-chunker#169).

### Caller label names for name-keyed readers

Readers such as NetworkX map GraphML data by `attr.name`, not by key ID. The
attribute name `label` is reserved for the structural label (`node_label`,
`edge_label`). Caller metadata named `label` keeps its `n_label`/`e_label` key
ID and value, but is declared with `attr.name="caller_label"`
(treesitter-chunker#453). To keep every declared name distinct, a caller name
of the form `caller_label`, `caller_caller_label` and so on gains one more
`caller_` prefix (`caller_label` is declared as `caller_caller_label`). All
other caller names, including `node_label` and `metadata_label`, are declared
unchanged.

With NetworkX 3.6.1, plain and delegated (`use_yed=False`) imports expose the
structural label as `label` and the caller label as `caller_label`. A yEd import
also exposes `caller_label`, but NetworkX replaces `label` with the yEd
`NodeLabel`/`EdgeLabel` graphics text, which is the reader's own yEd handling.
The yEd node label shows the structural type on the first line. A nonempty
`name` property follows on the next line, separated by a real line break.
With an empty or missing name, the label contains just the structural type
(treesitter-chunker#603).

This is a BREAKING change for name-keyed consumers in 7.0.0: read the caller `label` metadata as `caller_label` (and `caller_label` as
`caller_caller_label`) and regenerate GraphML output. Consumers that select by
key ID are unaffected.

### Graph ID migration for 6.0.0

Release 6.0.0 changed the legacy graph IDs from line spans to existing chunk
occurrence IDs. Distinct chunks sharing a line span now remain distinct.
This applies to the direct exporter modules `chunker.export.graphml_exporter`,
`graphml_yed_exporter`, `dot_exporter` and `neo4j_exporter`. The package-level
`chunker.export` structured exporters and the database helper are separate APIs.

Regenerate graph outputs and rebuild indexes/joins from emitted IDs. Do not parse
IDs as file/line strings. File paths, byte positions, routes and content changes
can rekey an occurrence. The retained `file_path`, `start_line` and `end_line`
properties can reconstruct a legacy span alias.

Automatic parent resolution uses only the chunks supplied to that extraction
call. `parent_chunk_id` looks up `chunk_id`; `metadata["parent_id"]` first looks
up exact `node_id`/`chunk_id` aliases, then a unique legacy span alias. An exact
unique match wins over span ambiguity. A referenced alias identifying different
canonical nodes raises an actionable `ValueError` naming the field and alias
before any edge is appended; prior edges stay unchanged. Repeated copies of one
occurrence do not make an alias ambiguous, but each copy of a child adds its
edges again, so pass each chunk once. Unknown aliases are ignored, and
unreferenced alias collisions do not reject extraction. Different unambiguous
parents may produce independent CONTAINS and DEFINES relationships.

Ordinary populated IDs agree with Unified conversion. If callers clear both
fields, the graph fallback can generate an ID, but that generated value is not
an exact parent alias and UnifiedGraphNode.from_chunk retains its empty fallback.
The direct DOT exporter preserves nonempty ASCII hexadecimal IDs exactly,
including case and leading zeroes. Other valid UTF-8 caller IDs serialize as
`tc_` followed by their UTF-8 bytes in lowercase hexadecimal, preserving distinct
IDs and directed endpoints (treesitter-chunker#444). For example, `a-b` becomes
`tc_612d62`, while `a_b` becomes `tc_615f62`. Prefix-looking caller strings are
encoded too: a caller ID `tc_612d62` becomes `tc_74635f363132643632`.
This was a BREAKING serialized-ID change in 6.0.0. Regenerate DOT output
and update joins that use nonhex serialized IDs; retain the graph model's raw
ID when matching back to chunks. Source labels, raw chunk/graph IDs, file
clusters and occurrence identity algorithms are unchanged. Empty preferred IDs
still use the graph model's existing fallback. Lone surrogate strings are not
valid UTF-8 caller IDs and raise `UnicodeEncodeError` during string export as
well as file export. This node-ID contract does not certify arbitrary DOT
attribute values.

Direct DOT relationship labels preserve caller text containing quotes,
backslashes, Unicode, tabs and carriage returns in string and file output
(treesitter-chunker#473). Literal backslash sequences such as `\N` and `\n`
remain visible text; they do not substitute graph identities or create lines.
Physical LF creates a centered line break. Physical CR remains in the compiled
label value; renderer typography and control-character display are separate.
HTML-looking tags remain plain text. Literal entity-looking caller text is
preserved as described below (treesitter-chunker#478).
This contract covers the listed valid UTF-8 text cases
without NUL, not arbitrary control bytes, invalid surrogates
or arbitrary attribute values. The compiler checks for these DOT contracts used
Graphviz 14.1.2 on Linux and 14.1.1 on Windows; other versions are not certified
here.
Direct DOT node and cluster labels retain physical tabs, and relationship
tooltips retain them in compiled Graphviz JSON (treesitter-chunker#476).
Parsed SVG tooltips normalize physical tabs to spaces under XML attribute
rules; they do not turn into literal `t` characters. Literal backslash-t remains
text. This covers the listed valid UTF-8 text cases without NUL,
using the same tested compiler versions above.
Generated direct DOT node-label fields now render on separate centered lines
(treesitter-chunker#479): name/type, file/span, complexity and token count when
present. Their serialized label bytes change. Caller physical LF also produces
line breaks; caller literal backslash-n remains visible text. Actual JSON/SVG
checks cover string and file output with flat and clustered graphs, including
quotes, backslashes and Unicode, on the compiler versions above. This does not
certify empty-line typography, arbitrary controls or other renderer versions.

Direct DOT labels and tooltips preserve literal entity-looking caller text
(treesitter-chunker#478), including named, decimal, hexadecimal, nested and
adjacent sequences. For example, caller `R&amp;D`, `A&#10;B` and `A&#92;nB`
remain visible as those literal strings rather than decoded characters or
line breaks. Actual SVG checks cover caller node name/type/path, cluster label,
relationship label and tooltip key/value in flat/clustered string/file output
where applicable, on the two compiler versions above. Serialized ampersands
in these labels/tooltips now become protective `&amp;`; compiled JSON retains
that protective encoding, so it differs from the visible SVG text. Consumers
reading DOT text directly must account for these changed serialized bytes.
Callers that relied on entity decoding must supply the actual desired
characters, including physical LF for line breaks. Caller literal backslash-n
remains text, and XML attribute rules still normalize tooltip tabs to spaces.
This does not certify arbitrary complexity/token values, custom attributes,
HTML-label APIs, arbitrary controls, invalid surrogates or other compiler versions.

The direct Neo4j CSV exporter preserves leading spaces, tabs and Unicode
whitespace in caller IDs and trailing property whitespace, including boundary
rows (treesitter-chunker#448). Preserve these values when joining endpoints.
Its CSV files preserve embedded LF, CR and CRLF in caller IDs and string
properties, matching generated CSV strings on Linux and Windows
(treesitter-chunker#454). Read files with `newline=""` to retain these line
breaks. This does not establish live Neo4j database import compatibility.
The generated Neo4j `.sh` helper preserves LF syntax on Windows and Linux for
Bash (treesitter-chunker#457). Node and relationship filename options remain
single literal Bash arguments for basenames containing spaces, apostrophes,
semicolons, dollar expansion syntax, backticks and Unicode
(treesitter-chunker#460). POSIX shell quoting is not CMD or PowerShell syntax.
Direct Cypher files retain generated UTF-8 bytes on Windows and Linux, including
embedded LF, CR and CRLF in caller IDs and string properties
(treesitter-chunker#458). Read with `newline=""` to retain line breaks. File
transport and argument fidelity do not certify Cypher syntax, a live database
import or server version. Each node statement in Cypher output currently ends in
`}});`, with one closing brace too many: change it to `});` before importing, or
use the CSV files.
XML character rejection is described below (treesitter-chunker#168 and
treesitter-chunker#451). Structural label-key separation is described above
(treesitter-chunker#169).
This migration establishes node/endpoint identity; XML schema completeness is
separate.

## Type Inference

The exporter infers the GraphML data type of each attribute from the first Python
value it finds for that name:
- `bool` → `boolean`
- `int` → `int`
- `float` → `double`
- Everything else → `string`

Use one type per metadata name. A later value of another type is still written
under the first type, and readers such as NetworkX can then reject the file.

## Special Character Handling

All XML special characters in exported values are properly escaped:
- `&` → `&amp;`
- `<` → `&lt;`
- `>` → `&gt;`
- `"` → `&quot;` (in attributes)

The direct `chunker.export.graphml_exporter` and `graphml_yed_exporter` modules,
including compact, pretty and `use_yed=False` output, reject XML 1.0-forbidden
characters in element text, tail and attribute values with `ValueError` before
serialization. Metadata property names are checked because they become key
attribute values. Graph attribute names have the separate validation contract
below (treesitter-chunker#452). The package-level
`chunker.export.GraphMLExporter` is a separate structured exporter.
The error identifies the Unicode code point and XML location without echoing
the full caller value. This includes NUL, other forbidden C0 controls, unpaired
surrogates, U+FFFE and U+FFFF. No caller characters are silently deleted.

The two direct modules preserve legal Unicode, XML metacharacters and physical
tab, newline and carriage return in attribute values through pretty and compact
output (treesitter-chunker#450). This is a decoded attribute-value contract with
non-validating XML readers; whitespace-containing IDs do not establish GraphML
XSD conformance. Pretty output retains its XML declaration without an encoding
label and its trailing newline. Indentation and empty-element layout may differ
from earlier output.

Pretty text leaves retain XML newline normalization: CRLF and lone CR become LF;
space-TAB-space leaves stay intact. Caller inputs are unchanged.

File output parses to the same XML text values as `export_string()` with the
same options, on every platform and for the plain, yEd and `use_yed=False` delegated routes
(treesitter-chunker#488). Compact files contain exactly the UTF-8 bytes of the
compact string, with no newline translation, so a caller CR, LF or CRLF text
leaf parses to the same value from the file as from the string: an XML reader
reports LF for each of them. Earlier releases translated LF to CRLF in compact
Windows files, which turned a CRLF leaf into two decoded LF characters.
Pretty files keep native newline translation; their text leaves are already
LF-normalized, so their decoded text and bytes are unchanged. Compact Windows
files whose caller text contains LF now hold LF where they held CRLF; no
decoded value other than the former doubled break changes, and caller values
are not normalized. The separate
package-level `chunker.export.GraphMLExporter` has its own contract, described
under [Package-level structured exporter](#package-level-structured-exporter).

File export rejected by this character check leaves an existing file unchanged
and creates no new file.
Remove the invalid metadata value or name and retry on the same exporter;
invalid new names are rejected before they enter its cached key registry.
Existing valid custom key declarations remain intact. Character validation
does not validate GraphML schema. Structural/caller label-key separation is
described above (treesitter-chunker#169).

### Graph attribute names

The two direct modules deliberately reject malformed graph attribute names and
namespace bindings with `ValueError` before producing output, across pretty,
compact, yEd and delegated modes (treesitter-chunker#452). Rejected file export
leaves existing bytes intact and creates no absent file. Correct or remove the
offending `graph_attrs` entry and retry on the same exporter; caller attributes
and graph data are unchanged.

Names must be strings. Supported forms are unqualified Unicode names, bound
`prefix:local` names, namespace declarations (`xmlns` and `xmlns:prefix`), and
ElementTree expanded `{URI}local` strings. Components must match XML NCName
syntax and be accepted by the installed Python ElementTree parser. Some names
allowed by [XML 1.0 Fifth Edition](https://www.w3.org/TR/xml/#NT-Name) remain
unsupported by older Expat name tables. Empty names, leading digits, whitespace,
markup delimiters, malformed qualified names and unbound prefixes are rejected.
Expanded URIs must be nonempty, brace-free and contain only XML 1.0 characters.
Non-string keys, including `ElementTree.QName` objects, now raise deliberate
`ValueError`; pass `str(qname)` to use its expanded string form.

The `xml` prefix is implicitly bound. `xsi` is bound on all routes; `y` is bound
on the yEd route, and requires a caller declaration on plain/delegated routes.
Custom declarations work in either insertion order. Illegal reserved bindings,
duplicate expanded attributes and expanded names silently rebound by conflicting
declarations are rejected. Generated prefix collisions cannot swap or mask the
identity of an expanded caller attribute, even when caller values are equal.
Expanded names in the `xsi` namespace can generate a duplicate root declaration
and are rejected in that configuration; use `xsi:local` instead.

Namespace declaration overrides retain their existing effect on descendants,
including default-namespace overrides and `xmlns:y` changes to yEd graphics.
Literal names using generated `ns<digits>` prefixes depend on the generated
bindings; use your own declared prefixes for explicit namespace selection.
These caller-controlled effects do not establish GraphML schema conformance.
Validation uses a discarded attribute probe; the original output tree and its
attribute values, including physical TAB/LF/CR, are preserved. Name diagnostics
identify the name or namespace failure without printing caller attribute values
or presenting probe positions as output locations.

## Package-level structured exporter

`chunker.export.GraphMLExporter` (also `chunker.export.formats.GraphMLExporter`)
is a different API from the direct `chunker.export.graphml_exporter` and
`graphml_yed_exporter` modules described above. The package exporter takes chunk
and `ChunkRelationship` lists in a single
`export(chunks, relationships, output, metadata=None)` call, writes to a path or
a text stream, uses each chunk's `chunk_id` as its node ID, and declares `d<n>`
keys for the attributes chosen with `set_node_attributes` and
`set_edge_attributes`. Keep `relationship_type` as the first edge attribute: the
relationship type is always written under the first edge key. `add_layout_hints`
writes a `layout` value without a key declaration, which NetworkX rejects. The
direct modules build a graph model with `add_chunks`/`add_relationship`, write
with `export_string()` or `export(path)`, and own the key-ID, XML-character,
graph-name and newline contracts above. A contract stated for one API does not
apply to the other.

The package exporter preserves physical TAB, LF and CR in caller chunk IDs and
relationship endpoints (treesitter-chunker#489). Distinct IDs stay distinct and
each edge keeps its direction when text-stream or UTF-8 file output is read back
with ElementTree, and when the file is imported with NetworkX 3.6.1. Earlier
releases reparsed the output with `xml.dom.minidom`, which on Python 3.11/3.12
wrote these characters back literally, so XML attribute normalization turned
them into spaces and could merge distinct IDs. Regenerate GraphML written by
those releases if your chunk IDs contain TAB, LF or CR.

The output keeps its `<?xml version="1.0" ?>` declaration without an encoding
label, the metadata comment when `metadata` is given, its key declarations and
data values, and a trailing newline. Indentation is unchanged, but empty-element
layout (` />`) and text escaping (a `"` in text is no longer written as
`&quot;`) may differ from earlier output. Text leaves and the metadata comment
keep XML newline normalization: CRLF and lone CR become LF, and other whitespace
is unchanged. Caller chunks are not modified. Path output is UTF-8 with native
newline translation, and a text stream receives the same text. Output that would
not be well-formed XML, such as a NUL, U+FFFE or a lone surrogate in a caller
value, still raises `xml.parsers.expat.ExpatError` or `UnicodeEncodeError`
before anything is written; no file is created. This exporter does not validate
GraphML schema.

## Compatibility

GraphML can be opened by the following tools; attribute mapping depends on the
reader. In particular, see the caller label names above
(treesitter-chunker#453):
- yEd Graph Editor
- Gephi
- Cytoscape
- NetworkX
- igraph
- Most other graph analysis tools

## Advanced Usage

### Custom Graph Attributes

```python
# Customize graph-level attributes
exporter.graph_attrs["id"] = "MyCodeGraph"
exporter.graph_attrs["description"] = "Code analysis results"
```

### Filtering Nodes

```python
# Add only specific chunk types
filtered_chunks = [c for c in chunks if c.node_type == "function_definition"]
exporter.add_chunks(filtered_chunks)
```

### Post-Processing

The generated GraphML is standard XML and can be further processed:

```python
import xml.etree.ElementTree as ET

# Keep GraphML as the default namespace when writing the XML again
ET.register_namespace("", "http://graphml.graphdrawing.org/xmlns")

# Export and parse
graphml_str = exporter.export_string()
root = ET.fromstring(graphml_str)

# Add custom elements
comment = ET.Comment("Generated by TreeSitter Chunker")
root.insert(0, comment)

# Re-serialize
modified_xml = ET.tostring(root, encoding='unicode')
```
