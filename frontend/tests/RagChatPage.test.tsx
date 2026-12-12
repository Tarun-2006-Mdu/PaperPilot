import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ToastProvider } from "@/contexts/ToastContext";
import { RagChatPage } from "@/pages/RagChatPage";

describe("RagChatPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders chat interface, indexed PDFs, and displays validated citations", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/papers/documents/mine")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => [
            {
              id: "doc-1",
              paper_id: "p1",
              original_filename: "rag_paper.pdf",
              file_size_bytes: 12000,
              sha256_hash: "abc",
              source_type: "upload",
              page_count: 10,
              extraction_status: "completed",
              is_indexed_in_qdrant: true,
              chunk_count: 42,
              sections: [],
              nlp_metadata: {},
              created_at: "2026-12-11",
            },
          ],
        });
      }
      if (url.includes("/papers")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({ total: 0, items: [] }),
        });
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({
          conversation_id: "conv1",
          message_id: "m1",
          answer: "The method uses hybrid dense and sparse retrieval [RAG Paper, Page 4].",
          is_grounded: true,
          insufficient_evidence: false,
          citations: [
            {
              paper_id: "p1",
              paper_title: "RAG Paper",
              authors: "Lewis et al.",
              publication_year: 2020,
              page_number: 4,
              section_name: "methodology",
              chunk_id: "c1",
              excerpt: "We combine dense DPR embeddings with lexical matching.",
              score: 0.89,
              validated: true,
            },
          ],
          retrieved_chunks: 1,
          llm_provider: "groq",
          llm_model: "llama-3.3-70b-versatile",
        }),
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <ToastProvider>
          <RagChatPage />
        </ToastProvider>
      </QueryClientProvider>
    );

    await waitFor(() => {
      expect(screen.getByText("rag_paper.pdf")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/RAG question/i), {
      target: { value: "Explain the proposed methodology." },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Ask$/i }));

    await waitFor(() => {
      expect(screen.getByText(/Citations Validated/i)).toBeInTheDocument();
    });
    expect(screen.getAllByText(/Page 4/i).length).toBeGreaterThanOrEqual(1);
  });
});
