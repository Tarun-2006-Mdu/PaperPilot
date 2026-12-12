import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { ToastProvider } from "@/contexts/ToastContext";
import { DiscoveryPage } from "@/pages/DiscoveryPage";

describe("DiscoveryPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("submits search query and renders returned paper results", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        research_id: "r1",
        query: "retrieval augmented generation",
        total_results: 1,
        page: 1,
        page_size: 12,
        providers_queried: ["openalex", "arxiv"],
        provider_errors: {},
        suggested_queries: [],
        results: [
          {
            id: "p1",
            title: "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks",
            abstract: "We explore RAG models combining parametric and non-parametric memory.",
            authors: [{ name: "Patrick Lewis" }],
            publication_year: 2020,
            venue: "NeurIPS",
            doi: "10.5555/rag2020",
            citation_count: 4200,
            is_open_access: true,
            pdf_url: "https://arxiv.org/pdf/2005.11401.pdf",
            source_providers: ["arxiv", "openalex"],
            relevance_score: 0.92,
          },
        ],
      }),
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <ToastProvider>
          <DiscoveryPage />
        </ToastProvider>
      </MemoryRouter>
    );

    fireEvent.change(screen.getByLabelText(/Research topic query/i), {
      target: { value: "retrieval augmented generation" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Search$/i }));

    await waitFor(() => {
      expect(
        screen.getByText("Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks")
      ).toBeInTheDocument();
    });
    expect(screen.getByText(/^Open Access$/i)).toBeInTheDocument();
    expect(screen.getByText(/DOI: 10.5555\/rag2020/i)).toBeInTheDocument();
  });

  it("shows error toast when search API fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 502,
        json: async () => ({ detail: "Upstream provider unavailable" }),
      })
    );

    render(
      <MemoryRouter>
        <ToastProvider>
          <DiscoveryPage />
        </ToastProvider>
      </MemoryRouter>
    );

    fireEvent.change(screen.getByLabelText(/Research topic query/i), {
      target: { value: "transformers" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Search$/i }));

    await waitFor(() => {
      expect(screen.getByText("Search failed")).toBeInTheDocument();
      expect(screen.getByText("Upstream provider unavailable")).toBeInTheDocument();
    });
  });
});
