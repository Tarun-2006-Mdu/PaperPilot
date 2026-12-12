# API Reference

All versioned endpoints live under `/api/v1`. Interactive OpenAPI docs are served at `/docs` and `/redoc`.

- **Health:** `GET /health`, `GET /ready`
- **Authentication:** `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`, `GET /api/v1/auth/dashboard`
- **Research Discovery:** `POST /api/v1/research/search`, `GET /api/v1/research/history`, `GET /api/v1/research/{research_id}`
- **Papers & Documents:** `GET /api/v1/papers`, `GET /api/v1/papers/{paper_id}`, `POST /api/v1/papers/upload`, `GET /api/v1/papers/{paper_id}/download`, `GET /api/v1/papers/documents/mine`, `GET /api/v1/papers/documents/{document_id}/file`, `DELETE /api/v1/papers/documents/{document_id}`
- **Analysis:** `POST /api/v1/analysis/{paper_id}`, `GET /api/v1/analysis/{paper_id}`, `GET /api/v1/analysis/{paper_id}/summary`
- **RAG:** `POST /api/v1/rag/ingest`, `POST /api/v1/rag/chat`, `GET /api/v1/rag/conversations`
- **Comparison:** `POST /api/v1/comparison`, `GET /api/v1/comparison`, `GET /api/v1/comparison/{comparison_id}`
- **Recommendations:** `GET /api/v1/recommendations/{paper_id}`, `POST /api/v1/recommendations/search`
- **Reports:** `POST /api/v1/reports/generate`, `GET /api/v1/reports`, `GET /api/v1/reports/{report_id}/download`
- **Settings:** `GET /api/v1/settings/providers`, `POST /api/v1/settings/providers/test`
- **Workflows:** `POST /api/v1/workflows/run`, `GET /api/v1/workflows/{workflow_id}`, `GET /api/v1/workflows/{workflow_id}/status`, `POST /api/v1/workflows/{workflow_id}/approve`
