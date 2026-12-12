# RAG Pipeline Architecture

1. **Ingestion (`rag/ingestion.py`):** PyMuPDF extracts page-numbered text and section headers (`abstract`, `introduction`, `methodology`, `results`, `limitations`, `conclusion`, etc.).
2. **Semantic Chunking (`rag/chunking.py`):** `SemanticChunker` splits each section with overlap while preserving `paper_id`, `paper_title`, `author`, `publication_year`, `document_id`, `section_name`, `page_number`, and `chunk_id`.
3. **Local Embeddings (`rag/embeddings.py`):** Sentence Transformers (`BAAI/bge-small-en-v1.5` by default) generate normalized vectors independently of the LLM provider.
4. **Qdrant Storage & Filtering (`rag/vector_store.py`):** Stores payloads with keyword indexes on `paper_id`, `document_id`, `user_id`, and `section_name` for single-paper and multi-paper scoping.
5. **Hybrid Retrieval (`rag/retrieval.py`):** Combines dense cosine similarity (`0.72` weight) with lexical query-term overlap (`0.28` weight).
6. **Citation Validation (`rag/citation_validator.py`):** Verifies that generated page citations match retrieved chunks and flags or rejects unsupported claims.
