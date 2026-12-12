# Security Policy

## Reporting a Vulnerability

Please **do not** open public GitHub issues for security vulnerabilities. Report suspected vulnerabilities privately through GitHub Security Advisories.

## Security Architecture Highlights

- Passwords are hashed using **Argon2id**.
- API credentials (`SEMANTIC_SCHOLAR_API_KEY`, `GROQ_API_KEY`, database secrets) live exclusively on the server and are redacted from structured logs.
- Uploaded and downloaded PDFs are validated for `%PDF-` headers, size bounds, and PyMuPDF structural integrity, and scoped strictly to authenticated owners.
- Retrieved PDF text is isolated inside `<UNTRUSTED_DOCUMENT_EXCERPT>` delimiters to mitigate prompt injection.
