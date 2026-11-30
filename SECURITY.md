# Security Policy

## Supported Versions

| Version | Supported |
| :--- | :--- |
| `1.0.x` (`main`) | Yes |

## Reporting a Vulnerability

Because hook scripts inspect workspace files and execute repo-local verification scripts (`scripts/verify_guardrails.py`), please treat unexpected command execution, path-traversal issues, or hook bypasses as security-sensitive.

1. **Do not** disclose security vulnerabilities in public GitHub issues.
2. Open a private GitHub Security Advisory on `swapnilwaramwar/anti-slop-architect` with reproduction steps and impact details.
3. We will acknowledge reports promptly and release a fix once verified.
