import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ToastProvider } from "@/contexts/ToastContext";
import { AnalysisPage } from "@/pages/AnalysisPage";

describe("AnalysisPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("loads papers, runs analysis, displays structured results, and handles workflow approval", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes("/papers/documents/mine")) {
        return Promise.resolve({ ok: true, status: 200, json: async () => [] });
      }
      if (url.includes("/papers?")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            total: 1,
            items: [{ id: "p1", title: "Quantum RAG", publication_year: 2025 }],
          }),
        });
      }
      if (url.includes("/analysis/p1") && init?.method === "POST") {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            summary_id: "s1",
            paper_id: "p1",
            summary_format: "research_analysis",
            llm_provider: "groq",
            llm_model: "openai/gpt-oss-120b",
            structured_summary: {
              paper_overview: { title: "Quantum RAG", authors: "Ada Lovelace", publication_year: "2025", research_domain: "NLP", doi: "10.1000/qrag" },
              research_analysis: { research_problem: "Hallucination", research_objective: "Grounded QA", existing_limitations: "None", proposed_solution: "Hybrid RAG" },
              technical_analysis: { proposed_methodology: "Qdrant + BM25", algorithms: "Transformer", model_architecture: "Encoder", dataset: "HotpotQA", experimental_setup: "A100", evaluation_metrics: "F1" },
              results: { key_findings: "91% F1", performance_results: "91%", comparison_with_previous_research: "SOTA", important_numerical_observations: "91%" },
              critical_analysis: { research_strengths: "Verified citations", research_limitations: "Latency", potential_biases: "English", missing_experimental_evidence: "None" },
              research_opportunities: { identified_research_gaps: "Multilingual", future_research_directions: "Cross-lingual", possible_improvements: "Caching" },
              final_conclusion: { overall_contribution: "Grounded RAG", practical_applications: "Science QA", important_takeaways: "High accuracy" },
              evidence_statuses: { dataset: "Explicitly stated" },
            },
            nlp_extraction: {},
            citations_used: [],
            rendered_markdown: "# Summary",
            created_at: "2026-12-11",
          }),
        });
      }
      if (url.includes("/analysis/p1")) {
        return Promise.resolve({ ok: false, status: 404, json: async () => ({ detail: "Not analyzed yet" }) });
      }
      if (url.includes("/workflows/run")) {
        return Promise.resolve({
          ok: true,
          status: 201,
          json: async () => ({
            id: "wf-1",
            workflow_name: "research_pipeline",
            status: "awaiting_approval",
            current_node: "citation_validation",
            completed_nodes: ["query_validation", "citation_validation"],
            awaiting_approval: true,
            state_snapshot: { query: "quantum rag" },
            started_at: "2026-12-11",
          }),
        });
      }
      if (url.includes("/workflows/wf-1/approve")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            id: "wf-1",
            workflow_name: "research_pipeline",
            status: "completed",
            current_node: "final_response",
            completed_nodes: ["query_validation", "citation_validation", "report_generation", "final_response"],
            awaiting_approval: false,
            approved: true,
            state_snapshot: {
              query: "quantum rag",
              report_id: "rep-1",
              report_title: "Research Report: Quantum RAG",
              report_content: "## Executive Summary\nGrounded analysis complete.",
            },
            started_at: "2026-12-11",
          }),
        });
      }
      return Promise.resolve({ ok: true, status: 200, json: async () => ({}) });
    });
    vi.stubGlobal("fetch", fetchMock);

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <ToastProvider>
            <AnalysisPage />
          </ToastProvider>
        </MemoryRouter>
      </QueryClientProvider>
    );

    const select = await screen.findByLabelText(/Select paper to analyze/i);
    await waitFor(() => expect(screen.getByText(/Quantum RAG/i)).toBeInTheDocument());
    fireEvent.change(select, { target: { value: "p1" } });
    fireEvent.click(screen.getByRole("button", { name: /Run NLP \+ AI Summarization/i }));

    await waitFor(() => {
      expect(screen.getByText(/Qdrant \+ BM25/i)).toBeInTheDocument();
      expect(screen.getByText(/HotpotQA/i)).toBeInTheDocument();
    });

    // Execute LangGraph and Approve
    fireEvent.change(screen.getByLabelText(/LangGraph topic query/i), { target: { value: "quantum rag" } });
    fireEvent.click(screen.getByRole("button", { name: /Execute LangGraph/i }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Approve Report/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Approve Report/i }));

    await waitFor(() => {
      expect(screen.getByText(/Research Report: Quantum RAG/i)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Download PDF Report/i })).toBeInTheDocument();
    });
  });

  it("displays document completeness warning, paper type badge, and author-stated vs inferred limitations", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/papers/documents/mine")) {
        return Promise.resolve({ ok: true, status: 200, json: async () => [] });
      }
      if (url.includes("/papers?")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            total: 1,
            items: [{ id: "p-part", title: "Conceptual Deep Learning Guide", publication_year: 2024 }],
          }),
        });
      }
      if (url.includes("/analysis/p-part")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            summary_id: "s-part",
            paper_id: "p-part",
            summary_format: "research_analysis",
            llm_provider: "groq",
            llm_model: "openai/gpt-oss-120b",
            document_completeness: {
              status: "partial_extraction",
              label: "Partial extraction",
              warning:
                "Only partial research paper content is available. The generated analysis may not represent the complete original publication.",
            },
            structured_summary: {
              paper_type: "conceptual_paper",
              paper_overview: { title: "Conceptual Deep Learning Guide", authors: "Jane Doe, John Smith" },
              research_analysis: { research_objective: "Explain fundamental ML and DL concepts cleanly." },
              technical_analysis: { dataset: "Not explicitly reported in the available research paper text." },
              results: { key_findings: "Compares supervised and deep representation paradigms." },
              critical_analysis: {
                author_stated_limitations: "Authors note hardware constraints on large models.",
                inferred_limitations: "No benchmark experiments are conducted in this tutorial.",
              },
              research_opportunities: { future_research_directions: "Explore standardized educational datasets." },
              final_conclusion: { overall_contribution: "Clarifies core conceptual differences." },
              completeness_warning:
                "Only partial research paper content is available. The generated analysis may not represent the complete original publication.",
            },
            nlp_extraction: {},
            citations_used: [],
            rendered_markdown: "# Summary",
            created_at: "2026-12-11",
          }),
        });
      }
      return Promise.resolve({ ok: true, status: 200, json: async () => ({}) });
    });
    vi.stubGlobal("fetch", fetchMock);

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <ToastProvider>
            <AnalysisPage />
          </ToastProvider>
        </MemoryRouter>
      </QueryClientProvider>
    );

    const select = await screen.findByLabelText(/Select paper to analyze/i);
    await waitFor(() => expect(screen.getByText(/Conceptual Deep Learning Guide/i)).toBeInTheDocument());
    fireEvent.change(select, { target: { value: "p-part" } });

    await waitFor(() => {
      expect(
        screen.getByText(
          /Only partial research paper content is available\. The generated analysis may not represent the complete original publication\./i
        )
      ).toBeInTheDocument();
      expect(screen.getByText(/conceptual paper/i)).toBeInTheDocument();
      expect(screen.getByText(/Authors note hardware constraints on large models\./i)).toBeInTheDocument();
    });
  });
});
