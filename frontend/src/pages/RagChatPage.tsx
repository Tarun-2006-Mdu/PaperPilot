import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { BookCheck, FileCheck2, Send } from "lucide-react";
import { api } from "@/services/api";
import { useToast } from "@/contexts/ToastContext";
import type { Citation } from "@/types";
import { Badge, Button, Card, CardContent, CardHeader, Input } from "@/components/ui/Primitives";
import { MarkdownRenderer } from "@/components/ui/MarkdownRenderer";

interface ChatTurn {
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  isGrounded?: boolean;
}

const SUGGESTED_QUESTIONS = [
  "What is the abstract of this research paper?",
  "What is the research objective?",
  "Explain the proposed methodology.",
  "Which algorithms and datasets are used?",
  "What are the main results and limitations?",
  "What are the future research directions?",
];

export function RagChatPage() {
  const { toast } = useToast();
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const [selectedPaperIds, setSelectedPaperIds] = useState<string[]>([]);
  const [question, setQuestion] = useState("");
  const [conversationId, setConversationId] = useState<string | undefined>(undefined);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [sending, setSending] = useState(false);

  const docsQuery = useQuery({
    queryKey: ["rag-my-documents"],
    queryFn: () => api.listMyDocuments(),
  });

  const papersQuery = useQuery({
    queryKey: ["papers-rag-select"],
    queryFn: () => api.listPapers(undefined, 1, 200),
  });

  const indexedDocs = (docsQuery.data || []).filter((d) => d.is_indexed_in_qdrant);

  const toggleDoc = (docId: string, paperId?: string | null) => {
    setSelectedDocIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId]
    );
    if (paperId) {
      setSelectedPaperIds((prev) =>
        prev.includes(paperId) ? prev.filter((id) => id !== paperId) : [...prev, paperId]
      );
    }
  };

  const togglePaper = (paperId: string) => {
    setSelectedPaperIds((prev) =>
      prev.includes(paperId) ? prev.filter((p) => p !== paperId) : [...prev, paperId]
    );
  };

  const clearSelection = () => {
    setSelectedDocIds([]);
    setSelectedPaperIds([]);
  };

  const askQuestion = async (qText?: string) => {
    const q = (qText ?? question).trim();
    if (q.length < 2) return;
    setTurns((prev) => [...prev, { role: "user", content: q }]);
    if (!qText) setQuestion("");
    setSending(true);
    try {
      const res = await api.ragChat({
        question: q,
        conversation_id: conversationId,
        paper_ids: selectedPaperIds.length ? selectedPaperIds : undefined,
        document_ids: selectedDocIds.length ? selectedDocIds : undefined,
        top_k: 6,
      });
      setConversationId(res.conversation_id);
      setTurns((prev) => [
        ...prev,
        {
          role: "assistant",
          content: res.answer,
          citations: res.citations,
          isGrounded: res.is_grounded,
        },
      ]);
    } catch (err) {
      toast({
        title: "RAG query failed",
        description: err instanceof Error ? err.message : "Could not generate answer",
        variant: "error",
      });
    } finally {
      setSending(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    askQuestion();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">RAG Research Chat</h1>
        <p className="text-sm text-muted-foreground">
          Ask grounded questions over single or multiple ingested papers with validated page-level citations.
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
        <Card className="lg:col-span-1 h-fit">
          <CardHeader className="pb-2">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold">Knowledge Base Scope</h2>
              {(selectedDocIds.length > 0 || selectedPaperIds.length > 0) && (
                <button
                  type="button"
                  onClick={clearSelection}
                  className="text-[11px] text-primary hover:underline"
                >
                  Clear
                </button>
              )}
            </div>
            <p className="text-xs text-muted-foreground">
              Select indexed PDFs below, or leave empty to query all your indexed documents.
            </p>
          </CardHeader>
          <CardContent className="space-y-3 max-h-[460px] overflow-y-auto">
            {indexedDocs.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-[11px] font-semibold uppercase text-muted-foreground">
                  Indexed PDFs ({indexedDocs.length})
                </p>
                {indexedDocs.map((doc) => (
                  <label
                    key={doc.id}
                    className="flex items-start gap-2 text-xs cursor-pointer p-1.5 rounded border bg-muted/30 hover:bg-muted"
                  >
                    <input
                      type="checkbox"
                      checked={selectedDocIds.includes(doc.id)}
                      onChange={() => toggleDoc(doc.id, doc.paper_id)}
                      className="mt-0.5"
                    />
                    <div className="min-w-0">
                      <p className="font-medium truncate">{doc.original_filename}</p>
                      <p className="text-[11px] text-emerald-600 dark:text-emerald-400 flex items-center gap-1">
                        <FileCheck2 className="h-3 w-3" />
                        {doc.chunk_count} chunks &bull; {doc.page_count}p
                      </p>
                    </div>
                  </label>
                ))}
              </div>
            )}

            <div className="space-y-1.5">
              <p className="text-[11px] font-semibold uppercase text-muted-foreground">
                Papers Library
              </p>
              {(papersQuery.data?.items || []).map((p) => (
                <label key={p.id} className="flex items-start gap-2 text-xs cursor-pointer p-1.5 rounded hover:bg-muted">
                  <input
                    type="checkbox"
                    checked={selectedPaperIds.includes(p.id)}
                    onChange={() => togglePaper(p.id)}
                    className="mt-0.5"
                  />
                  <span className="line-clamp-2">{p.title}</span>
                </label>
              ))}
              {(!papersQuery.data?.items || papersQuery.data.items.length === 0) &&
                indexedDocs.length === 0 && (
                  <p className="text-xs text-muted-foreground">
                    Upload &amp; ingest a PDF in Document Library first.
                  </p>
                )}
            </div>
          </CardContent>
        </Card>

        <Card className="lg:col-span-3 flex flex-col min-h-[540px]">
          <CardHeader className="border-b pb-3">
            <div className="flex flex-wrap gap-2">
              {SUGGESTED_QUESTIONS.map((sq) => (
                <Button key={sq} variant="outline" size="sm" onClick={() => askQuestion(sq)}>
                  {sq}
                </Button>
              ))}
            </div>
          </CardHeader>

          <CardContent className="flex-1 p-5 space-y-4 overflow-y-auto max-h-[460px]">
            {turns.length === 0 && (
              <div className="text-center text-sm text-muted-foreground py-16">
                Ask a research question below. Answers are strictly grounded in Qdrant-retrieved excerpts.
              </div>
            )}
            {turns.map((turn, idx) => (
              <div
                key={idx}
                className={`rounded-xl p-4 text-sm ${
                  turn.role === "user"
                    ? "bg-primary text-primary-foreground ml-auto max-w-xl"
                    : "bg-muted/60 border max-w-3xl"
                }`}
              >
                {turn.role === "user" ? (
                  <div className="whitespace-pre-wrap leading-relaxed">{turn.content}</div>
                ) : (
                  <MarkdownRenderer content={turn.content} />
                )}
                {turn.role === "assistant" && (
                  <div className="mt-3 pt-2 border-t space-y-2">
                    <div className="flex items-center gap-2">
                      <Badge variant={turn.isGrounded ? "success" : "warning"}>
                        <BookCheck className="h-3 w-3 mr-1" />
                        {turn.isGrounded ? "Citations Validated" : "Insufficient / Unverified Evidence"}
                      </Badge>
                    </div>
                    {turn.citations && turn.citations.length > 0 && (
                      <div className="space-y-1.5">
                        {turn.citations.map((cit) => (
                          <div key={cit.chunk_id} className="rounded bg-card p-2 border text-xs">
                            <p className="font-semibold">
                              {cit.paper_title} ({cit.publication_year || "n.d."}) &bull; Page{" "}
                              {cit.page_number} &bull; {cit.section_name}
                            </p>
                            <p className="text-muted-foreground mt-0.5 italic">"{cit.excerpt}"</p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
          </CardContent>

          <form onSubmit={handleSubmit} className="border-t p-4 flex gap-3">
            <Input
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask a question grounded in your research papers..."
              aria-label="RAG question"
            />
            <Button type="submit" disabled={sending}>
              <Send className="h-4 w-4" />
              {sending ? "Retrieving..." : "Ask"}
            </Button>
          </form>
        </Card>
      </div>
    </div>
  );
}
