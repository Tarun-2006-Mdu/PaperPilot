# Contributing to PaperPilot AI

Thank you for contributing to **PaperPilot AI**!

## Development Workflow

1. Fork the repository and create a topic branch from `development` or `main`.
2. Copy `.env.example` to `.env` — **never** commit `.env` or any API keys.
3. Follow code quality standards:
   - **Backend:** Python 3.12+, Ruff formatting/linting, mypy type checking, Pytest tests (`pytest -m "not integration"`).
   - **Frontend:** TypeScript strict mode, ESLint, Vitest + React Testing Library tests.
4. Ensure all mocked tests pass without consuming live Semantic Scholar quota during CI.
5. Submit a Pull Request using `.github/PULL_REQUEST_TEMPLATE.md`.

## Academic Ethics & Security Rules

- Never fabricate research metadata, authors, metrics, or citations.
- Never bypass publisher paywalls or distribute restricted PDFs.
- Always treat extracted PDF text as untrusted input in LLM prompts.
