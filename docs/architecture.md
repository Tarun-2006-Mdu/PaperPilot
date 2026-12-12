# PaperPilot AI Architecture

```mermaid
flowchart TB
    subgraph Client
        UI[React 18 + TypeScript + Tailwind + Recharts]
    end

    subgraph Backend [FastAPI /api/v1]
        Auth[Argon2id + JWT Auth]
        Providers[ProviderManager: Semantic Scholar, OpenAlex, arXiv, Crossref, Unpaywall]
        PDF[PdfService + PyMuPDF + OCR + NLP]
        RAG[Chunker + SentenceTransformers + HybridRetriever + CitationValidator]
        Graph[LangGraph 17-Node Pipeline & 6 Bounded Agents]
        Reports[ReportLab Academic PDF Generator]
    end

    subgraph Data
        PG[(PostgreSQL 16)]
        QD[(Qdrant Vector DB)]
        RD[(Redis 7: Cache & S2 Rate Limiter)]
    end

    UI --> Auth
    UI --> Providers
    UI --> PDF
    UI --> RAG
    UI --> Graph
    UI --> Reports
    Providers --> RD
    RAG --> QD
    Backend --> PG
```

## Key Architectural Guarantees

1. **Global Semantic Scholar Rate Limiting:** A single Redis Lua-backed `GlobalRateLimiter` (`>= 1.25s` interval) gates all Semantic Scholar endpoints across workers.
2. **Strict Provider Deduplication Priority:** `DOI -> arXiv ID -> Semantic Scholar ID -> (Normalized Title + Publication Year)`.
3. **Untrusted Text Isolation:** All PDF/API text passed to LLMs is wrapped in `<UNTRUSTED_DOCUMENT_EXCERPT>` delimiters.
4. **No Fabricated Data:** Missing metrics, summaries, or citations explicitly report `"Not explicitly reported in the research paper."` or insufficient-evidence warnings.
