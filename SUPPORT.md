# Support & Community

Welcome to the Tree-sitter Chunker community! This document provides information on how to get help, connect with other users, and contribute to the project.

## 🆘 Getting Help

### **Quick Help Options**

1. **📚 Documentation**: Start with our [documentation](https://consiliency.github.io/treesitter-chunker/)
2. **🔧 Troubleshooting**: Look at the [common issues](#-common-issues--solutions) below and the [troubleshooting guide](docs/troubleshooting.md)
3. **🔍 Search**: Search existing [issues](https://github.com/Consiliency/treesitter-chunker/issues)
4. **🐛 Issues**: Report bugs and ask questions in [GitHub Issues](https://github.com/Consiliency/treesitter-chunker/issues)

### **Before Asking for Help**

To get the best help quickly, please:

- ✅ **Check the documentation** first
- ✅ **Search existing issues** for similar problems
- ✅ **Provide a minimal example** that reproduces the issue
- ✅ **Include your environment** (OS, Python version, package version)
- ✅ **Show error messages** and stack traces

## 🐛 Reporting Issues

Don't report security vulnerabilities in public issues. Follow [SECURITY.md](SECURITY.md) instead.

### **Bug Report Template**

```markdown
**Bug Description**
Clear description of what's not working

**Steps to Reproduce**
1. Step 1
2. Step 2
3. Step 3

**Expected Behavior**
What you expected to happen

**Actual Behavior**
What actually happened

**Environment**
- OS: [e.g., Ubuntu 22.04, macOS 14.0, Windows 11]
- Python Version: [e.g., 3.14.10]
- Tree-sitter Chunker Version: [e.g., 11.0.1]
- Installation Method: [e.g., pip, uv, development]

**Additional Information**
Any other relevant details
```

To print the installed version:

```bash
python -c "from importlib.metadata import version; print(version('treesitter-chunker'))"
```

### **Feature Request Template**

```markdown
**Feature Description**
Clear description of what you want

**Use Case**
Why this feature would be useful

**Proposed Solution**
How you think it could be implemented

**Alternatives Considered**
Other approaches you've considered

**Additional Context**
Any other relevant information
```

## 💬 Community Channels

### **GitHub Issues**

- **Bug Reports**: [Bug Reports](https://github.com/Consiliency/treesitter-chunker/issues?q=is%3Aissue+is%3Aopen+label%3Abug)
- **Feature Requests**: [Feature Requests](https://github.com/Consiliency/treesitter-chunker/issues?q=is%3Aissue+is%3Aopen+label%3Aenhancement)
- **Documentation**: [Documentation Issues](https://github.com/Consiliency/treesitter-chunker/issues?q=is%3Aissue+is%3Aopen+label%3Adocumentation)
- **Questions**: [Questions](https://github.com/Consiliency/treesitter-chunker/issues?q=is%3Aissue+label%3Aquestion)

## 🔧 Common Issues & Solutions

### **Installation Issues**

#### **Installation Fails**
```bash
# Python 3.14 or newer is required
python --version
pip install treesitter-chunker
```

On Linux, the parser wheels need glibc 2.34 or newer. 8.0.0 compiles no grammars at
installation. Later versions need a C compiler on platforms without a wheel for the TypeScript
grammar, such as musl Linux and Windows arm64.

#### **Missing Dependencies**
```bash
# Install all extras except baml (includes the development tools)
pip install "treesitter-chunker[all]"

# Install specific extras
pip install "treesitter-chunker[baml]"  # BAML grammar
pip install "treesitter-chunker[viz]"  # Visualization tools; also needs the system "dot" program
pip install "treesitter-chunker[api]"  # REST API dependencies; the server runs from a source checkout
```

### **Runtime Issues**

#### **Memory Issues with Large Files**
```python
# Get chunks one at a time instead of as a list
from chunker import chunk_file_streaming
for chunk in chunk_file_streaming("large_file.py", "python"):
    print(chunk.node_type, chunk.start_line, chunk.end_line)
```

The whole syntax tree still has to fit in memory. Chunks can differ from those of `chunk_file()`; see
[streaming large files](docs/performance-guide.md#streaming-large-files).

#### **Language Detection Problems**
```python
# chunk_file() always uses the language you pass
from chunker import chunk_file
chunks = chunk_file("file.xyz", language="python")
```

The CLI detects the language from the file extension. Use `--lang` to set it:

```bash
treesitter-chunker chunk file.xyz --lang python
```

#### **Performance Issues**
```python
# Cache the chunks of unchanged files; chunk_file() does not do this by itself
from pathlib import Path
from chunker import ASTCache, chunk_file

path = Path("large_file.py")
cache = ASTCache()
chunks = cache.get_cached_chunks(path, "python")
if chunks is None:
    chunks = chunk_file(path, "python")
    cache.cache_chunks(path, "python", chunks)
```

This works for Python and JavaScript, and in versions after 8.0.0 also for TypeScript and TSX.
Chunks from language-pack parsers are not cached. See
[AST caching](docs/performance-guide.md#ast-caching).

### **Configuration Issues**

#### **Configuration File Not Found**
```bash
# The CLI reads the nearest .chunkerrc (TOML) from the input file's folder upwards,
# then ~/.chunkerrc
touch ~/.chunkerrc

# Or name the file
treesitter-chunker chunk example.py --config path/to/config.toml
```

The Python class `ChunkerConfig` uses other files. See [configuration](docs/configuration.md).

#### **Grammar Download Issues**
```bash
# Optional: use another private cache folder, also for later runs
export TREE_SITTER_LANGUAGE_PACK_CACHE_DIR="$HOME/.cache/my-parsers"

# Download and verify all parsers once, for slow networks or offline use
treesitter-chunker setup prewarm --deadline 600
```

Python and JavaScript parsers are installed with the package; in versions after 8.0.0, TypeScript
and TSX parsers are too. Others download on first use, with a limit of 60 seconds. See
[packaging](docs/packaging.md#prewarm-a-slow-or-offline-installation) for mirrors and proxies.

## 📚 Learning Resources

### **Documentation**

- **[Getting Started](docs/getting-started.md)**: Quick start guide
- **[Troubleshooting](docs/troubleshooting.md)**: Installation, parser and CLI problems
- **[User Guide](docs/user-guide.md)**: Comprehensive usage guide
- **[CLI Reference](docs/cli-reference.md)**: Commands and options
- **[API Reference](docs/api-reference.md)**: Complete API documentation
- **[Cookbook](docs/cookbook.md)**: Practical examples and recipes
- **[Performance Guide](docs/performance-guide.md)**: Optimization strategies

### **Examples**

- **[Examples](examples/)**: Example scripts
- **[REST Client Examples](api/examples/)**: Clients for the REST API

### **Tutorials**

- **[Language Plugin Development](docs/plugin-development.md)**: Create custom language support
- **[Performance Optimization](docs/performance-guide.md)**: Speed up your chunking
- **[Export Formats](docs/export-formats.md)**: Output data in various formats

## 🤝 Contributing

### **Ways to Contribute**

- **Code**: Submit pull requests with improvements
- **Documentation**: Improve or expand documentation
- **Examples**: Add examples to the cookbook
- **Testing**: Help test on different platforms
- **Bug Reports**: Report issues you encounter
- **Feature Ideas**: Suggest new features

### **Getting Started with Contributions**

1. **Fork the repository**
2. **Create a feature branch**
3. **Make your changes**
4. **Add tests**
5. **Submit a pull request**

See [CONTRIBUTING.md](CONTRIBUTING.md) for detailed guidelines.

## 🏆 Community Guidelines

### **Code of Conduct**

- **Be Respectful**: Treat everyone with respect
- **Be Helpful**: Help others learn and grow
- **Be Constructive**: Provide constructive feedback
- **Be Inclusive**: Welcome people from all backgrounds

### **Communication Guidelines**

- **Use Clear Language**: Write clearly and concisely
- **Be Patient**: Remember that everyone is learning
- **Ask Questions**: Don't hesitate to ask for clarification
- **Share Knowledge**: Help others by sharing what you know

## 📊 Project Status

### **Current Status**

- **Version**: Only the latest release on [PyPI](https://pypi.org/project/treesitter-chunker/) is supported. See the [changelog](CHANGELOG.md) for changes
- **Python**: 3.14 or newer
- **Status**: Active Development
- **Languages Supported**: 370 parsers load; chunk extraction is verified for 30 languages, 28 in 8.0.0 ([coverage report](docs/language-coverage.md))
- **Test Coverage**: Measured in CI, without a percentage target (treesitter-chunker#69)
- **Documentation**: Comprehensive

### **Roadmap**

Current and planned work is tracked in the [issues](https://github.com/Consiliency/treesitter-chunker/issues).

## 📞 Contact Information

### **Maintainers**

- **Primary Contact**: [GitHub Issues](https://github.com/Consiliency/treesitter-chunker/issues)
- **Security Issues**: Report them privately, see [SECURITY.md](SECURITY.md)

### **Response Times**

We answer as soon as possible. There are no fixed response times.

## 🌟 Recognition

### **Contributors**

See the [contributors page](https://github.com/Consiliency/treesitter-chunker/graphs/contributors).

---

**Thank you for being part of the Tree-sitter Chunker community!** 🚀

Together, we're building the best semantic code chunking library for developers worldwide.
