.. TreeSitter Chunker documentation master file

TreeSitter Chunker Documentation
================================

.. image:: https://img.shields.io/pypi/v/treesitter-chunker.svg
   :target: https://pypi.python.org/pypi/treesitter-chunker
   :alt: PyPI Version

.. image:: https://img.shields.io/pypi/l/treesitter-chunker.svg
   :target: https://github.com/Consiliency/treesitter-chunker/blob/main/LICENSE
   :alt: License

.. image:: https://img.shields.io/pypi/pyversions/treesitter-chunker.svg
   :target: https://pypi.python.org/pypi/treesitter-chunker
   :alt: Python Versions

TreeSitter Chunker is a powerful Python library for semantically chunking source code using Tree-sitter parsers. It intelligently splits code into meaningful units like functions, classes, and methods, making it perfect for code analysis, embeddings, and documentation generation.

.. toctree::
   :maxdepth: 2
   :caption: API Reference

   api/chunker

The user guides, the CLI reference and the full API reference are in the
`docs folder on GitHub <https://github.com/Consiliency/treesitter-chunker/blob/main/docs/index.md>`_.

Key Features
------------

* **Semantic Understanding**: Extracts functions, classes, methods based on AST
* **High Performance**: Efficient parser caching and pooling
* **Language Support**: Extraction verified for 30 languages (28 in 8.0.0), including Python, JavaScript, TypeScript, Go, Java, Rust, C and C++
* **Multiple Export Formats**: JSON, JSONL, Parquet, GraphML, Neo4j, SQLite
* **Thread Safe**: Designed for concurrent processing
* **Zero Config**: Works out of the box with sensible defaults
* **Broad Grammar Coverage**: 370 languages load through the pinned grammar pack; the `coverage report <https://github.com/Consiliency/treesitter-chunker/blob/main/docs/language-coverage.md>`_ gives the extraction results

Quick Example
-------------

.. code-block:: python

   from chunker import chunk_file

   # Chunk a Python file
   chunks = chunk_file("example.py", language="python")

   # Process results
   for chunk in chunks:
       print(f"{chunk.node_type} at lines {chunk.start_line}-{chunk.end_line}")
       print(f"  {chunk.content.split(chr(10))[0]}...")

Installation
------------

Requires Python 3.14 or newer.

.. code-block:: bash

   # Using pip
   pip install treesitter-chunker

   # Using uv
   uv pip install treesitter-chunker

   # Development setup from source
   git clone https://github.com/Consiliency/treesitter-chunker.git
   cd treesitter-chunker
   uv sync --locked --all-extras

Indices and tables
==================

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`
