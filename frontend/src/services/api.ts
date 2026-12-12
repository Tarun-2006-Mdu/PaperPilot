import type {
  ComparisonResponse,
  DashboardStats,
  Paper,
  PaperAnalysis,
  PaperDownloadOutcome,
  ProviderStatus,
  RagChatResponse,
  RecommendationItem,
  ReportItem,
  SearchResponse,
  UploadedDocument,
  User,
  WorkflowStatus,
} from "@/types";

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api/v1";

const TOKEN_STORAGE_KEY = "paperpilot_access_token";

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(init.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
  });

  if (!response.ok) {
    let message = `Request failed with status ${response.status}`;
    try {
      const errData = await response.json();
      if (errData?.detail) {
        message = typeof errData.detail === "string" ? errData.detail : JSON.stringify(errData.detail);
      }
    } catch {
      // ignore non-json errors
    }
    throw new Error(message);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return response.json() as Promise<T>;
}

export async function downloadProtectedFile(path: string, filename: string): Promise<void> {
  const token = getStoredToken();
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!response.ok) {
    throw new Error(`Failed to download file (${response.status})`);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export const api = {
  // Auth
  register: (payload: { email: string; full_name: string; password: string }) =>
    apiRequest<{ access_token: string; user: User }>("/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  login: (payload: { email: string; password: string }) =>
    apiRequest<{ access_token: string; user: User }>("/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  me: () => apiRequest<User>("/auth/me"),
  dashboard: () => apiRequest<DashboardStats>("/auth/dashboard"),

  // Research Discovery
  searchPapers: (payload: Record<string, unknown>) =>
    apiRequest<SearchResponse>("/research/search", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  searchHistory: () => apiRequest<Array<Record<string, unknown>>>("/research/history"),

  // Papers & Documents
  listPapers: (q?: string, page = 1, pageSize = 100) =>
    apiRequest<{ total: number; items: Paper[] }>(
      `/papers?page=${page}&page_size=${pageSize}${q ? `&q=${encodeURIComponent(q)}` : ""}`
    ),
  getPaper: (paperId: string) => apiRequest<Paper>(`/papers/${paperId}`),
  downloadPaperPdf: (paperId: string) =>
    apiRequest<PaperDownloadOutcome>(`/papers/${paperId}/download`),
  uploadPdf: (file: File, title?: string) => {
    const form = new FormData();
    form.append("file", file);
    if (title) form.append("title", title);
    return apiRequest<UploadedDocument>("/papers/upload", {
      method: "POST",
      body: form,
    });
  },
  listMyDocuments: (q?: string) =>
    apiRequest<UploadedDocument[]>(
      `/papers/documents/mine${q ? `?q=${encodeURIComponent(q)}` : ""}`
    ),
  deleteDocument: (docId: string) =>
    apiRequest<void>(`/papers/documents/${docId}`, { method: "DELETE" }),

  // Analysis
  analyzePaper: (
    paperId: string,
    payload: {
      summary_format: string;
      use_ocr_if_needed?: boolean;
      ingest_to_rag?: boolean;
      force_refresh?: boolean;
    }
  ) =>
    apiRequest<PaperAnalysis>(`/analysis/${paperId}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getAnalysis: (paperId: string) => apiRequest<PaperAnalysis>(`/analysis/${paperId}`),

  // RAG
  ingestRag: (payload: { document_ids?: string[]; paper_ids?: string[] }) =>
    apiRequest<{ ingested_documents: number; total_chunks: number }>("/rag/ingest", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  ragChat: (payload: {
    question: string;
    conversation_id?: string;
    paper_ids?: string[];
    document_ids?: string[];
    top_k?: number;
  }) =>
    apiRequest<RagChatResponse>("/rag/chat", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listConversations: () => apiRequest<Array<Record<string, unknown>>>("/rag/conversations"),

  // Comparison
  comparePapers: (payload: { paper_ids: string[]; title?: string }) =>
    apiRequest<ComparisonResponse>("/comparison", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  retryComparisonNarrative: (comparisonId: string) =>
    apiRequest<ComparisonResponse>(`/comparison/${comparisonId}/retry-narrative`, {
      method: "POST",
    }),
  listComparisons: () => apiRequest<ComparisonResponse[]>("/comparison"),

  // Recommendations
  recommendForPaper: (paperId: string, openAccessOnly = false) =>
    apiRequest<{ source_paper_id?: string; recommendations: RecommendationItem[] }>(
      `/recommendations/${paperId}?open_access_only=${openAccessOnly}`
    ),
  searchRecommendations: (payload: {
    query: string;
    paper_id?: string;
    open_access_only?: boolean;
  }) =>
    apiRequest<{ query?: string; recommendations: RecommendationItem[] }>(
      "/recommendations/search",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  // Reports
  generateReport: (payload: {
    title: string;
    report_type: "summary" | "comparison" | "review";
    research_topic?: string;
    paper_ids: string[];
    comparison_id?: string;
  }) =>
    apiRequest<ReportItem>("/reports/generate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listReports: () => apiRequest<ReportItem[]>("/reports"),

  // Workflows
  runWorkflow: (payload: { query: string; providers?: string[]; auto_approve_report?: boolean }) =>
    apiRequest<WorkflowStatus>("/workflows/run", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getWorkflowStatus: (workflowId: string) =>
    apiRequest<WorkflowStatus>(`/workflows/${workflowId}`),
  approveWorkflow: (workflowId: string, approved: boolean) =>
    apiRequest<WorkflowStatus>(`/workflows/${workflowId}/approve`, {
      method: "POST",
      body: JSON.stringify({ approved }),
    }),

  // Settings
  getProviders: () => apiRequest<ProviderStatus[]>("/settings/providers"),
  testProvider: (payload: { provider_name: string; toggle_enabled?: boolean }) =>
    apiRequest<{ provider: string; ok: boolean; message: string }>("/settings/providers/test", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
