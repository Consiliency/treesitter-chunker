# Security Policy

## 🛡️ Supported Versions

Only the latest release on [PyPI](https://pypi.org/project/treesitter-chunker/) gets
security fixes. A fix comes in a new release, so update to the newest version.

## 🚨 Reporting a Vulnerability

We take security vulnerabilities seriously. If you discover a security issue, please follow these steps:

### **1. DO NOT Create a Public Issue**

**Never** report security vulnerabilities through public GitHub issues, pull requests, or other public channels.

### **2. Report Privately**

[Report the vulnerability privately on GitHub](https://github.com/Consiliency/treesitter-chunker/security/advisories/new). You
need a GitHub account. Until we publish it, only you, the people who manage this
repository's security reports and anyone they invite can read the report.

### **3. Include in Your Report**

- **Description**: Clear description of the vulnerability
- **Impact**: Potential impact on users and systems
- **Steps to Reproduce**: Detailed steps to reproduce the issue
- **Proof of Concept**: Code or examples if applicable
- **Affected Versions**: Which versions are affected
- **Suggested Fix**: If you have ideas for fixing the issue

### **4. What Happens Next**

We answer in the private report as soon as possible. There is no fixed response time.
Please keep the vulnerability private until a fix is available.

## 🔒 Security Features

### **Input Validation**

- **File Paths**: The REST API and `LocalFileSystem(root_path)` reject paths
  outside their root. The CLI and `chunk_file()` open any regular file that the
  process can read
- **API Filesystem Access**: `/chunk/file`, `/graph/xref`, `/export/postgres` and
  `/nearest-tests` require the Bearer token from `TREE_SITTER_CHUNKER_API_TOKEN`
  and refuse every request when it is not set. Paths must be relative and stay
  inside `TREE_SITTER_CHUNKER_API_ROOT` (default: the working directory); symlink
  escapes are rejected
- **API Exposure**: The directly-run server binds loopback by default, limits
  request bodies to 1 MiB, and does not allow credentialed wildcard CORS.
  `/chunk/text` and `/graph/cut` need no token, so do not expose the server to
  untrusted networks
- **PostgreSQL Exports**: For `/export/postgres`, direct connections require an
  exact host allowlist (`TREE_SITTER_CHUNKER_POSTGRES_HOSTS`), and the generated
  SQL file escapes every string literal
- **Language Detection**: Safe language detection without code execution
- **Configuration Files**: Secure parsing of configuration files
- **Grammar Sources**: Grammar repositories must be HTTPS URLs on exactly
  `github.com`. A local compiled grammar is loaded only when its SHA-256 matches an
  [approved pin](docs/grammar_management.md#approved-pins).
  `GrammarDownloadManager` checks a downloaded source archive only if you add its
  checksum to `ARTIFACT_MANIFEST`, which is empty by default. Pass it a full commit
  SHA instead of a branch or tag
- **Plugin Directories**: No custom plugin directory is loaded by default. Naming
  one in `plugin_dirs` or passing it to `load_plugins_from_directory()` can execute
  its Python files with your permissions

### **Sandboxing**

- **Parser Isolation**: Parsing runs inside your process, without a sandbox. Only
  the check of a pinned local grammar before its first use runs in a child process
- **Memory Limits**: Not built in. Limit memory with the operating system or a
  container
- **Code Execution**: Chunking parses source files and does not run them. Plugin
  directories, grammar builds, local compiled grammars and chunk caches
  (`ast_cache.db`, `.chunker_cache`, read with `pickle`) can run code, so use them
  only with content you trust

### **Data Protection**

- **No Data Collection**: We do not collect or transmit user data
- **Local Processing**: All processing happens locally on your machine
- **Caching**: Chunk caches contain source text and get the default permissions of
  your umask, so other local users may be able to read them. Put them in a
  directory that only you can access

## 🧪 Security Testing

### **Automated Security Checks**

- **Dependency Versions**: CI checks that the lock file keeps the fixed versions for
  a list of known advisories
- **Code Analysis**: CI runs Ruff with its security rules (`S`); `pyproject.toml`
  lists the exceptions
- **Security Tests**: CI tests cover API authentication, path confinement, grammar
  sources and PostgreSQL exports

## 🔄 Security Update Process

1. We check the report, its impact and the affected versions
2. We correct the problem and add tests
3. We publish the fix in a new release and name it under "Security" in the
   [changelog](CHANGELOG.md)

## 🚫 Known Security Limitations

### **Current Limitations**

- **File System Access**: Requires read access to source files
- **Network Access**: The first use of most languages downloads a parser library
  (native code) from GitHub. Python and JavaScript need no download; in versions
  after 8.0.0, TypeScript and TSX need none either.
  Grammar commands can contact `github.com`, `api.github.com` and the npm registry.
  Token counting downloads tiktoken encoding files from
  `openaipublic.blob.core.windows.net` when they are not cached
- **Memory Usage**: Large files may consume significant memory

### **Mitigation Strategies**

- **File Permissions**: Use appropriate file permissions
- **Network Security**: Configure firewall rules for these downloads, or
  [prewarm the parsers](docs/packaging.md#prewarm-a-slow-or-offline-installation)
  for offline use
- **Resource Limits**: Set appropriate memory and CPU limits

## 🔐 Best Practices for Users

### **Installation Security**

```bash
# Use official sources only. Needs Python 3.14 or newer; on older versions
# pip installs an older release
pip install treesitter-chunker

# Verify package integrity: requirements.txt must pin every package,
# also the dependencies, with == and --hash
pip install --require-hashes -r requirements.txt

# Use virtual environments
python -m venv venv
source venv/bin/activate
pip install treesitter-chunker
```

### **Runtime Security**

```python
# Limit file access to a trusted directory: chunk_file() does not do this
from pathlib import Path
from chunker import chunk_file

root = Path('/trusted/source/directory').resolve()
path = (root / 'example.py').resolve()  # the untrusted path
if not path.is_relative_to(root):
    raise ValueError('Path is outside the trusted directory')

# Limit memory to 1GB (Linux), keeping the hard limit
import resource
_, hard = resource.getrlimit(resource.RLIMIT_AS)
resource.setrlimit(resource.RLIMIT_AS, (1024*1024*1024, hard))

chunks = chunk_file(path, 'python')
```

### **Configuration Security**

`.chunkerrc` has no security settings: it cannot restrict grammar sources, file size
or memory. Unknown top-level keys are ignored without a warning. Unknown keys in
`[sql]` are an error when a `.sql` file without a named language is read. See the
[configuration reference](docs/configuration.md) for the supported keys.

## 🏆 Security Acknowledgments

We thank security researchers and users who responsibly report vulnerabilities:

- **Responsible Disclosure**: Following responsible disclosure practices
- **Security Research**: Supporting security research and testing
- **Community Collaboration**: Working with the security community

## 📞 Security Contact Information

Use [private vulnerability reporting on GitHub](https://github.com/Consiliency/treesitter-chunker/security/advisories/new), also for urgent issues.

## 📚 Security Resources

### **Additional Information**

- **REST API**: [Security settings](docs/environment_variables.md#rest-api-security)
- **Parser Downloads**: [Parser artifact integrity](docs/packaging.md#parser-artifact-integrity-and-offline-custody)
- **Vulnerability Database**: [CVE Database](https://www.cve.org/)

### **External Resources**

- [OWASP Security Guidelines](https://owasp.org/)
- [Python Security Best Practices](https://python-security.readthedocs.io/)

---

**Security is everyone's responsibility. Thank you for helping keep Tree-sitter Chunker secure!** 🛡️
