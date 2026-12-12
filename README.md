# PaperPilot AI

**An AI-Powered Research Paper Discovery, Analysis, RAG, and Recommendation Platform**

PaperPilot AI is an open-source research intelligence copilot built with **FastAPI**, **React + TypeScript**, **LangGraph**, **LangChain**, **Qdrant**, **PostgreSQL**, and **Redis**. It discovers real academic literature across multiple scholarly APIs, downloads legally available open-access PDFs, extracts structured sections and NLP signals, generates hierarchical grounded summaries, supports citation-validated RAG Q&A, compares papers, recommends related literature, and exports academic PDF reports.

---

## Problem Statement

Researchers spend excessive time jumping between disconnected scholarly search engines, paywall dead-ends, dense multi-page PDFs, and unverified LLM summaries that fabricate citations or numerical findings. PaperPilot AI unifies multi-provider academic discovery, authorized open-access retrieval, grounded NLP/LLM extraction, and verifiable page-level RAG citations in a single self-hostable Docker platform.

---

## Key Features

- **Multi-Provider Academic Discovery:** Parallel search across **Semantic Scholar**, **OpenAlex**, **arXiv**, and **Crossref** with strict deduplication (`DOI -> arXiv ID -> Semantic Scholar ID -> normalized title + publication year`) and transparent relevance scoring.
- **Global Semantic Scholar Rate Limiting:** Redis-backed atomic Lua rate limiter enforcing a minimum **1.25-second** interval across all endpoints and workers to respect the 1 req/s quota, with HTTP 429 `Retry-After` handling, exponential backoff with jitter, and Redis caching.
- **Authorized Open-Access PDF Management:** Safe PDF validation (`%PDF-` header, size bounds, PyMuPDF verification), SHA-256 duplicate detection, **Unpaywall v2** / **arXiv** / **OpenAlex** OA retrieval, and automatic related-paper suggestions when a paper is paywalled.
- **PyMuPDF Extraction & NLP:** Page-numbered section segmentation, whitespace/hyphenation cleanup preserving math symbols, optional Tesseract OCR fallback, and grounded entity extraction (objectives, algorithms, datasets, metrics, numerical findings, limitations, future work).
- **Hierarchical AI Summarization:** Quick, Technical, and Full Research Analysis formats via **Groq** or local **Ollama**, outputting `"Not explicitly reported in the research paper."` when evidence is absent.
- **Hybrid RAG & Citation Validation:** Local **Sentence Transformers** (`BAAI/bge-small-en-v1.5`) + **Qdrant** vector filtering + lexical reranking + **CitationValidator** verifying page numbers and source excerpts.
- **17-Node LangGraph Workflow & Bounded Agents:** Stateful, checkpointed research pipeline with conditional routing and human-in-the-loop approval before final report generation.
- **Multi-Paper Comparison & Recommendations:** Structured comparison matrices with dataset compatibility warnings, Recharts visualizations, and semantic/metadata recommendations.
- **ReportLab Academic PDF Reports:** Clean multi-page PDF exports with structured analyses, comparison tables, and DOI/source references.

---

## System Architecture

```mermaid
flowchart LR
    U[Researcher Browser] --> FE[React + TypeScript + Vite]
    FE -->|REST /api/v1| API[FastAPI Backend]
    API --> PG[(PostgreSQL + Alembic)]
    API --> RD[(Redis Cache & S2 Rate Limiter)]
    API --> QD[(Qdrant Vector DB)]
    API --> PROV[Academic Providers: S2, OpenAlex, arXiv, Crossref, Unpaywall]
    API --> LG[LangGraph 17-Node Workflow & Bounded Agents]
    LG --> NLP[PyMuPDF + spaCy/NLP + SentenceTransformers]
    LG --> LLM[Groq API or Local Ollama]
    API --> REP[ReportLab PDF Generator]
```

---

## Technology Stack

- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, Lucide React, React Router, TanStack Query, Recharts, Vitest, React Testing Library
- **Backend:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (Async), Alembic, Uvicorn, Argon2id (`argon2-cffi`), PyJWT
- **AI / NLP / RAG:** LangChain, LangGraph, Groq API, Ollama, Sentence Transformers, Hugging Face Transformers, PyMuPDF, spaCy, NLTK, ReportLab
- **Data & Infra:** PostgreSQL 16, Qdrant, Redis 7, Docker, Docker Compose, GitHub Actions, GHCR, Trivy, Gitleaks, CodeQL

---

## Prerequisites

- Docker & Docker Compose v2
- Optional API keys configured in `.env`:
  - `SEMANTIC_SCHOLAR_API_KEY` (rate-limited globally to >=1.25s/request)
  - `GROQ_API_KEY` (or use local Ollama with `--profile ollama`)
  - `UNPAYWALL_EMAIL`, `CROSSREF_MAILTO`, `OPENALEX_MAILTO`

---

## Quick Start with Docker

1. Clone the repository and enter the directory:
   ```bash
   cd research-intelligence-copilot
   cp .env.example .env
   ```
2. Edit `.env` with secure values for `SECRET_KEY`, `POSTGRES_PASSWORD`, and your optional API keys.
3. Start all core services (PostgreSQL, Qdrant, Redis, Backend, Frontend):
   ```bash
   docker compose up --build
   ```
4. To also launch a local Ollama container:
   ```bash
   docker compose --profile ollama up --build
   ```
5. Access the services:
   - **Frontend:** `http://localhost:5173`
   - **Backend OpenAPI Docs:** `http://localhost:8000/docs`
   - **Health / Readiness:** `http://localhost:8000/health` and `http://localhost:8000/ready`

---

## Running Locally Without Docker

See [docs/setup.md](docs/setup.md) for local Python + Node development setup.

---

## RAG & LangGraph Architecture

- **RAG Architecture:** Detailed in [docs/rag.md](docs/rag.md)
- **LangGraph 17-Node Workflow:** Detailed in [docs/langgraph.md](docs/langgraph.md)
- **API Reference:** Detailed in [docs/api.md](docs/api.md)
- **Production Deployment:** Detailed in [docs/deployment.md](docs/deployment.md)

---

## Testing

```bash
# Backend unit, provider, rate-limiter, RAG, LangGraph, and E2E tests
cd backend
pytest -m "not integration" --cov=app

# Optional live API integration tests (consumes external API quota)
pytest -m integration

# Frontend tests, typecheck, lint, and build
cd ../frontend
npm test
npm run typecheck
npm run lint
npm run build
```

---

## CI/CD Pipeline

- **CI (`ci.yml`):** Runs Ruff, mypy, Pytest with coverage, ESLint, TypeScript typecheck, Vitest, Vite build, Docker Compose validation, Hadolint, Docker builds, and Trivy scans.
- **Docker Publish (`docker-publish.yml`):** Publishes `research-intelligence-copilot-backend` and `research-intelligence-copilot-frontend` to GHCR after CI succeeds on `main`.
- **Security (`security.yml`):** Runs Gitleaks, CodeQL, and Trivy filesystem scans.
- **Release (`release.yml`):** On `v*.*.*` tags, runs tests, builds/scans/publishes tagged GHCR images, and creates a GitHub Release.

---

## Screenshots

_Add screenshots of Dashboard, Research Discovery, RAG Research Chat, Paper Comparison, and PDF Reports in `docs/images/` once deployed._

---

## Contributing & License

We welcome open-source contributions! Please read [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), and [SECURITY.md](SECURITY.md).

Licensed under the **Apache License 2.0** — see [LICENSE](LICENSE).
