# Security Policy

## Supported Versions

Only the latest minor release on `main` receives security updates.

## Security Design Notes

- `llmctl` has zero third-party runtime dependencies, reducing supply-chain exposure.
- `config.toml` is created and updated with `0600` permissions on POSIX systems because remote profiles may store Bearer API keys.
- `llmctl server install` downloads official release archives directly from `ggml-org/llama.cpp` over HTTPS and extracts safely against path traversal.
- `llmctl skill add` downloads GitHub tarballs over HTTPS and rejects unsafe archive paths (`..` or absolute paths).

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, use GitHub's **Private Vulnerability Reporting** feature under the repository's **Security -> Advisories -> Report a vulnerability** tab.

Please include:
- A clear description of the vulnerability and affected commands/modules.
- Steps to reproduce or a minimal proof of concept.
- Your OS, Python version, and `llmctl --version`.

You can expect an acknowledgment within 72 hours.
