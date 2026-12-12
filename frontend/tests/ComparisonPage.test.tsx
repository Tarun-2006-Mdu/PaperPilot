import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ToastProvider } from "@/contexts/ToastContext";
import { ComparisonPage } from "@/pages/ComparisonPage";

describe("ComparisonPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders comparison matrix and formats Markdown tables in narrative synthesis", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes("/papers?")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            total: 2,
            items: [
              { id: "p1", title: "Paper Alpha", publication_year: 2024 },
              { id: "p2", title: "Paper Beta", publication_year: 2025 },
            ],
          }),
        });
      }
      if (url.includes("/comparison") && init?.method === "POST") {
        return Promise.resolve({
          ok: true,
          status: 201,
          json: async () => ({
            id: "c1",
            title: "Alpha vs Beta",
            paper_ids: ["p1", "p2"],
            comparison_matrix: {
              papers: [
                { paper_id: "p1", title: "Paper Alpha", year: 2024 },
                { paper_id: "p2", title: "Paper Beta", year: 2025 },
              ],
              rows: [
                {
                  dimension: "datasets",
                  values: { p1: "HotpotQA", p2: "MS MARCO" },
                },
              ],
            },
            narrative_analysis:
              "## Synthesis\n\n| Aspect | Paper Alpha | Paper Beta |\n|---|---|---|\n| Focus | Multi-hop | Passage Ranking |",
            comparable_metrics: [],
            warnings: ["Datasets differ."],
            citations: [],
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
        <ToastProvider>
          <ComparisonPage />
        </ToastProvider>
      </QueryClientProvider>
    );

    const checkboxes = await screen.findAllByRole("checkbox");
    fireEvent.click(checkboxes[0]);
    fireEvent.click(checkboxes[1]);
    fireEvent.click(screen.getByRole("button", { name: /Compare 2 Selected Papers/i }));

    await waitFor(() => {
      expect(screen.getByText("HotpotQA")).toBeInTheDocument();
      expect(screen.getByText("Multi-hop")).toBeInTheDocument();
      expect(screen.getByText("Passage Ranking")).toBeInTheDocument();
    });
    // Ensure raw Markdown table separator is not shown
    expect(screen.queryByText(/\|---\|/)).not.toBeInTheDocument();
  });

  it("preserves comparison matrix on quota fallback, shows non-blocking notice, and supports retry", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes("/papers?")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            total: 2,
            items: [
              { id: "p1", title: "Paper Alpha", publication_year: 2024 },
              { id: "p2", title: "Paper Beta", publication_year: 2025 },
            ],
          }),
        });
      }
      if (url.includes("/comparison/c-quota/retry-narrative") && init?.method === "POST") {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            id: "c-quota",
            title: "Alpha vs Beta",
            paper_ids: ["p1", "p2"],
            comparison_matrix: {
              papers: [
                { paper_id: "p1", title: "Paper Alpha", year: 2024 },
                { paper_id: "p2", title: "Paper Beta", year: 2025 },
              ],
              rows: [
                {
                  dimension: "algorithms",
                  values: { p1: "BM25", p2: "AdamW" },
                },
              ],
            },
            narrative_analysis: "## Restored AI Synthesis\n\nBoth methods improve retrieval grounding.",
            comparable_metrics: [],
            warnings: [],
            citations: [],
            narrative_source: "llm",
            llm_quota_exceeded: false,
            retry_recommended: false,
            fallback_notice: null,
            created_at: "2026-12-11",
          }),
        });
      }
      if (url.includes("/comparison") && init?.method === "POST") {
        return Promise.resolve({
          ok: true,
          status: 201,
          json: async () => ({
            id: "c-quota",
            title: "Alpha vs Beta",
            paper_ids: ["p1", "p2"],
            comparison_matrix: {
              papers: [
                { paper_id: "p1", title: "Paper Alpha", year: 2024 },
                { paper_id: "p2", title: "Paper Beta", year: 2025 },
              ],
              rows: [
                {
                  dimension: "algorithms",
                  values: { p1: "BM25", p2: "AdamW" },
                },
              ],
            },
            narrative_analysis: "## Evidence-Based Comparative Synthesis\n\nBM25 vs AdamW compared from extracted data.",
            comparable_metrics: [],
            warnings: [],
            citations: [],
            narrative_source: "evidence_fallback",
            llm_quota_exceeded: true,
            retry_recommended: false,
            fallback_notice:
              "AI narrative generation is temporarily unavailable because the configured LLM provider has reached its usage limit. An evidence-based comparison has been generated from the extracted research data.",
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
        <ToastProvider>
          <ComparisonPage />
        </ToastProvider>
      </QueryClientProvider>
    );

    const checkboxes = await screen.findAllByRole("checkbox");
    fireEvent.click(checkboxes[0]);
    fireEvent.click(checkboxes[1]);
    fireEvent.click(screen.getByRole("button", { name: /Compare 2 Selected Papers/i }));

    await waitFor(() => {
      expect(screen.getByText("BM25")).toBeInTheDocument();
      expect(screen.getByText("AdamW")).toBeInTheDocument();
      expect(
        screen.getByText(/AI narrative generation is temporarily unavailable because the configured LLM provider has reached its usage limit/i)
      ).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Retry AI Narrative/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Retry AI Narrative/i }));
    await waitFor(() => {
      expect(screen.getByText(/Both methods improve retrieval grounding\./i)).toBeInTheDocument();
    });
  });
});
