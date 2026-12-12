# Changelog

All notable changes to **PaperPilot AI** are documented in this file.

## [0.1.0] - 2026-12-09

### Added
- Multi-provider academic discovery (Semantic Scholar, OpenAlex, arXiv, Crossref, Unpaywall v2) with Redis-backed 1.25s global Semantic Scholar rate limiter.
- FastAPI v1 REST API with Argon2id + JWT authentication, PostgreSQL + Alembic migrations, and Redis caching.
- Authorized open-access PDF download, safe upload validation, PyMuPDF section extraction, optional OCR, and NLP entity extraction.
- Hierarchical summarization (`quick`, `technical`, `research_analysis`) via Groq or Ollama.
- Local SentenceTransformer embeddings, Qdrant hybrid retrieval, and CitationValidator grounding.
- 17-node LangGraph workflow with conditional routing, checkpointing, human approval gate, and 6 bounded AI agents.
- Multi-paper comparison matrix, semantic recommendations, and ReportLab academic PDF reports.
- React + TypeScript + Tailwind SaaS frontend across all 10 application pages.
- Docker Compose (dev + prod), GitHub Actions CI/CD, GHCR publishing, Gitleaks/Trivy/CodeQL security scanning, and full test suites.
