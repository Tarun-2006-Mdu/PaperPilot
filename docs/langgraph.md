# LangGraph 17-Node Research Workflow

```mermaid
flowchart TD
    START([START]) --> QV[1. Query Validation]
    QV -->|valid| RS[2. Research Search]
    QV -->|invalid| FR[17. Final Response]
    RS --> RA[3. Result Aggregation]
    RA -->|results found| DD[4. Deduplication]
    RA -->|empty| FR
    DD --> PR[5. Paper Ranking]
    PR --> OA[6. Open-Access Validation]
    OA -->|PDF available| PDFR[7. PDF Retrieval]
    OA -->|unavailable| REC[14. Recommendation]
    PDFR -->|success| PDFE[8. PDF Extraction]
    PDFR -->|failed| REC
    PDFE -->|success| NLP[9. NLP Processing]
    PDFE -->|failed| REC
    NLP --> DC[10. Document Chunking]
    DC --> EMB[11. Embedding]
    EMB --> VS[12. Vector Storage]
    VS --> SUM[13. Research Summarization]
    SUM --> REC
    REC --> CV[15. Citation Validation]
    CV -->|"Approval Gate"| RG[16. Report Generation]
    RG --> FR
    FR --> END([END])
```

Compiled with `MemorySaver` checkpointing and optional `interrupt_before=["report_generation"]` for human approval before report generation.
