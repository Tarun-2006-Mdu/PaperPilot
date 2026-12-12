export interface Author {
  name: string;
  affiliation?: string | null;
  semantic_scholar_id?: string | null;
  openalex_id?: string | null;
}

export interface Paper {
  id: string;
  title: string;
  abstract?: string | null;
  authors: Author[];
  publication_year?: number | null;
  publication_date?: string | null;
  venue?: string | null;
  publication_type?: string | null;
  research_domain?: string | null;
  doi?: string | null;
  arxiv_id?: string | null;
  semantic_scholar_id?: string | null;
  openalex_id?: string | null;
  citation_count?: number | null;
  reference_count?: number | null;
  is_open_access: boolean;
  pdf_url?: string | null;
  landing_url?: string | null;
  license_info?: string | null;
  source_providers: string[];
  relevance_score?: number | null;
  relevance_explanation?: string | null;
  created_at?: string | null;
}

export interface SearchResponse {
  research_id: string;
  query: string;
  total_results: number;
  page: number;
  page_size: number;
  providers_queried: string[];
  provider_errors: Record<string, string>;
  suggested_queries: string[];
  results: Paper[];
}

export interface UploadedDocument {
  id: string;
  paper_id?: string | null;
  original_filename: string;
  file_size_bytes: number;
  sha256_hash: string;
  source_type: string;
  source_url?: string | null;
  license_info?: string | null;
  page_count: number;
  extraction_status: string;
  extraction_error?: string | null;
  is_indexed_in_qdrant: boolean;
  chunk_count: number;
  sections: Array<{
    section_name: string;
    page_start: number;
    page_end: number;
    text: string;
    char_count: number;
  }>;
  nlp_metadata: Record<string, unknown>;
  created_at: string;
}

export interface PaperDownloadOutcome {
  paper_id: string;
  status: "downloaded" | "existing" | "unavailable";
  document?: UploadedDocument | null;
  message: string;
  doi_url?: string | null;
  publisher_url?: string | null;
  alternative_open_access_url?: string | null;
  recommended_accessible_papers: Array<{
    title: string;
    authors: string[];
    publication_year?: number | null;
    doi?: string | null;
    pdf_url?: string | null;
    landing_url?: string | null;
    source_providers: string[];
  }>;
}

export interface DocumentCompleteness {
  status: "complete_extraction" | "partial_extraction" | "ocr_required" | "extraction_failed" | string;
  label: string;
  total_pages?: number;
  extracted_pages?: number;
  ocr_required_pages?: number[];
  has_abstract?: boolean;
  has_conclusion?: boolean;
  has_references?: boolean;
  warning?: string | null;
  reasons?: string[];
}

export interface PaperAnalysis {
  summary_id: string;
  paper_id: string;
  summary_format: string;
  llm_provider: string;
  llm_model: string;
  structured_summary: {
    paper_type?: string;
    paper_overview: Record<string, string>;
    research_analysis: Record<string, string>;
    technical_analysis: Record<string, string>;
    results: Record<string, string>;
    critical_analysis: Record<string, string>;
    research_opportunities: Record<string, string>;
    final_conclusion: Record<string, string>;
    evidence_statuses?: Record<string, string>;
    document_completeness?: DocumentCompleteness;
    completeness_warning?: string | null;
  };
  nlp_extraction: Record<string, unknown>;
  citations_used: Array<Record<string, unknown>>;
  rendered_markdown: string;
  document_completeness?: DocumentCompleteness | null;
  created_at: string;
}

export interface Citation {
  paper_id: string;
  paper_title: string;
  authors: string;
  publication_year?: number | null;
  page_number: number;
  section_name: string;
  chunk_id: string;
  excerpt: string;
  score: number;
  validated: boolean;
}

export interface RagChatResponse {
  conversation_id: string;
  message_id: string;
  answer: string;
  is_grounded: boolean;
  insufficient_evidence: boolean;
  citations: Citation[];
  retrieved_chunks: number;
  llm_provider: string;
  llm_model: string;
}

export interface ComparisonResponse {
  id: string;
  title: string;
  paper_ids: string[];
  comparison_matrix: {
    papers: Array<{ paper_id: string; title: string; year?: number | null; doi?: string | null }>;
    rows: Array<{ dimension: string; values: Record<string, string> }>;
  };
  narrative_analysis: string;
  comparable_metrics: Array<Record<string, unknown>>;
  warnings: string[];
  citations: Array<Record<string, unknown>>;
  narrative_source?: string;
  llm_quota_exceeded?: boolean;
  retry_recommended?: boolean;
  fallback_notice?: string | null;
  created_at: string;
}

export interface RecommendationItem {
  paper: Record<string, unknown>;
  category: string;
  similarity_score: number;
  reason: string;
  score_note: string;
}

export interface ReportItem {
  id: string;
  title: string;
  report_type: string;
  research_topic?: string | null;
  paper_ids: string[];
  file_size_bytes: number;
  created_at: string;
}

export interface ProviderStatus {
  name: string;
  provider_type: string;
  configured: boolean;
  enabled: boolean;
  details: Record<string, unknown>;
}

export interface WorkflowStatus {
  id: string;
  workflow_name: string;
  status: string;
  current_node?: string | null;
  completed_nodes: string[];
  awaiting_approval: boolean;
  approved?: boolean | null;
  error_message?: string | null;
  state_snapshot: Record<string, unknown>;
  started_at: string;
  completed_at?: string | null;
}

export interface User {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  created_at: string;
}

export interface DashboardStats {
  total_papers_discovered: number;
  total_papers_analyzed: number;
  total_uploaded_documents: number;
  total_research_topics: number;
  recent_searches: Array<{
    id: string;
    query: string;
    total_results: number;
    providers_used: string[];
    created_at: string;
  }>;
  recent_analyzed_papers: Array<{
    summary_id: string;
    paper_id: string;
    title: string;
    publication_year?: number | null;
    summary_format: string;
    created_at: string;
  }>;
  activity_timeline: Array<{
    date: string;
    searches: number;
    analyses: number;
  }>;
}
