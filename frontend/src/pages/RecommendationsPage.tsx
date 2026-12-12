import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Sparkles } from "lucide-react";
import { api } from "@/services/api";
import { useToast } from "@/contexts/ToastContext";
import type { RecommendationItem } from "@/types";
import { Badge, Button, Card, CardContent, CardHeader, Input } from "@/components/ui/Primitives";

export function RecommendationsPage() {
  const { toast } = useToast();
  const [paperId, setPaperId] = useState("");
  const [query, setQuery] = useState("");
  const [openAccessOnly, setOpenAccessOnly] = useState(false);
  const [loading, setLoading] = useState(false);
  const [items, setItems] = useState<RecommendationItem[]>([]);

  const papersQuery = useQuery({
    queryKey: ["papers-recs"],
    queryFn: () => api.listPapers(undefined, 1, 200),
  });

  const handleRecommend = async () => {
    if (!paperId && query.trim().length < 2) {
      toast({ title: "Select a seed paper or enter a research topic", variant: "error" });
      return;
    }
    setLoading(true);
    try {
      const res = paperId
        ? await api.recommendForPaper(paperId, openAccessOnly)
        : await api.searchRecommendations({ query: query.trim(), open_access_only: openAccessOnly });
      setItems(res.recommendations);
    } catch (err) {
      toast({
        title: "Recommendation failed",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Research Recommendation Engine</h1>
        <p className="text-sm text-muted-foreground">
          Semantic similarity, author/keyword overlap, and open-access PDF availability recommendations.
        </p>
      </div>

      <Card>
        <CardContent className="p-5 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <select
              aria-label="Seed paper"
              value={paperId}
              onChange={(e) => setPaperId(e.target.value)}
              className="h-9 rounded-lg border bg-background px-3 text-sm"
            >
              <option value="">-- Optional: Select a seed paper --</option>
              {(papersQuery.data?.items || []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
            </select>
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Or enter topic/methodology keywords..."
            />
          </div>
          <div className="flex items-center justify-between">
            <label className="inline-flex items-center gap-2 text-xs cursor-pointer">
              <input
                type="checkbox"
                checked={openAccessOnly}
                onChange={(e) => setOpenAccessOnly(e.target.checked)}
              />
              Prioritize papers with legally accessible open-access PDFs
            </label>
            <Button onClick={handleRecommend} disabled={loading}>
              <Sparkles className="h-4 w-4" />
              {loading ? "Computing Recommendations..." : "Find Related Research"}
            </Button>
          </div>
        </CardContent>
      </Card>

      <div className="space-y-3">
        {items.map((item, idx) => {
          const p = item.paper;
          const pdfUrl = p.pdf_url as string | undefined;
          const landing = p.landing_url as string | undefined;
          return (
            <Card key={idx}>
              <CardHeader className="pb-2">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <h2 className="text-base font-semibold">{String(p.title || "Untitled")}</h2>
                  <div className="flex gap-1.5">
                    <Badge>{item.category.replace(/_/g, " ")}</Badge>
                    <Badge variant="outline">
                      Relevance {item.similarity_score.toFixed(2)}
                    </Badge>
                    {Boolean(p.is_open_access) && <Badge variant="success">Open Access</Badge>}
                  </div>
                </div>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                <p className="text-muted-foreground line-clamp-2">
                  {String(p.abstract || "No abstract available.")}
                </p>
                <p className="text-xs font-medium text-primary">Why recommended: {item.reason}</p>
                <p className="text-[11px] text-muted-foreground">{item.score_note}</p>
                <div className="flex gap-2 pt-1">
                  {pdfUrl && (
                    <a href={pdfUrl} target="_blank" rel="noreferrer">
                      <Button size="sm" variant="outline">
                        <ExternalLink className="h-3.5 w-3.5" />
                        Open PDF
                      </Button>
                    </a>
                  )}
                  {landing && (
                    <a href={landing} target="_blank" rel="noreferrer">
                      <Button size="sm" variant="ghost">Source Link</Button>
                    </a>
                  )}
                </div>
              </CardContent>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
