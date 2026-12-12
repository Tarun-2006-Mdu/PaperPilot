import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertTriangle, GitCompareArrows, RefreshCw } from "lucide-react";
import { api } from "@/services/api";
import { useToast } from "@/contexts/ToastContext";
import type { ComparisonResponse } from "@/types";
import { Badge, Button, Card, CardContent, CardHeader, Input } from "@/components/ui/Primitives";
import { MarkdownRenderer } from "@/components/ui/MarkdownRenderer";

export function ComparisonPage() {
  const { toast } = useToast();
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [title, setTitle] = useState("");
  const [paperFilter, setPaperFilter] = useState("");
  const [comparing, setComparing] = useState(false);
  const [retryingNarrative, setRetryingNarrative] = useState(false);
  const [result, setResult] = useState<ComparisonResponse | null>(null);

  const papersQuery = useQuery({
    queryKey: ["papers-compare"],
    queryFn: () => api.listPapers(undefined, 1, 200),
  });

  const toggleId = (id: string) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id].slice(0, 6)
    );
  };

  const runComparison = async () => {
    if (selectedIds.length < 2) {
      toast({ title: "Select at least 2 papers to compare", variant: "error" });
      return;
    }
    setComparing(true);
    try {
      const res = await api.comparePapers({
        paper_ids: selectedIds,
        title: title.trim() || undefined,
      });
      setResult(res);
      toast({ title: "Comparison generated", variant: "success" });
    } catch (err) {
      toast({
        title: "Comparison failed",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    } finally {
      setComparing(false);
    }
  };

  const retryNarrative = async () => {
    if (!result) return;
    setRetryingNarrative(true);
    try {
      const updated = await api.retryComparisonNarrative(result.id);
      setResult(updated);
      toast({
        title:
          updated.narrative_source === "llm"
            ? "AI narrative regenerated"
            : "Evidence-based comparison retained",
        variant: updated.narrative_source === "llm" ? "success" : "info",
      });
    } catch {
      toast({
        title: "AI narrative retry unavailable",
        description: "The structured matrix and evidence-based comparison remain available.",
        variant: "error",
      });
    } finally {
      setRetryingNarrative(false);
    }
  };

  const filteredPapers = (papersQuery.data?.items || []).filter((p) =>
    !paperFilter.trim()
      ? true
      : p.title.toLowerCase().includes(paperFilter.trim().toLowerCase())
  );

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Research Paper Comparison</h1>
        <p className="text-sm text-muted-foreground">
          Compare 2 to 6 papers across objectives, methodologies, datasets, results, and limitations.
        </p>
      </div>

      <Card>
        <CardHeader>
          <h2 className="text-base font-semibold">Select Papers to Compare</h2>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <Input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Optional comparison title..."
            />
            <Input
              value={paperFilter}
              onChange={(e) => setPaperFilter(e.target.value)}
              placeholder="Filter papers by title..."
            />
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2 max-h-56 overflow-y-auto border rounded-lg p-3">
            {filteredPapers.map((p) => (
              <label key={p.id} className="flex items-start gap-2 text-xs cursor-pointer">
                <input
                  type="checkbox"
                  checked={selectedIds.includes(p.id)}
                  onChange={() => toggleId(p.id)}
                  className="mt-0.5"
                />
                <span>
                  {p.title} ({p.publication_year || "n.d."})
                </span>
              </label>
            ))}
          </div>
          <Button onClick={runComparison} disabled={comparing || selectedIds.length < 2}>
            <GitCompareArrows className="h-4 w-4" />
            {comparing ? "Comparing..." : `Compare ${selectedIds.length} Selected Papers`}
          </Button>
        </CardContent>
      </Card>

      {result && (
        <div className="space-y-6">
          {result.warnings.length > 0 && (
            <Card className="border-amber-500/40 bg-amber-500/5">
              <CardContent className="p-4 flex items-start gap-3 text-sm">
                <AlertTriangle className="h-5 w-5 text-amber-500 shrink-0 mt-0.5" />
                <div>
                  <p className="font-semibold">Evaluation Parity Notice</p>
                  {result.warnings.map((w, i) => (
                    <p key={i} className="text-muted-foreground">{w}</p>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeader>
              <h2 className="text-base font-semibold">Structured Comparison Matrix</h2>
            </CardHeader>
            <CardContent className="overflow-x-auto">
              <table className="w-full text-xs border-collapse">
                <thead>
                  <tr className="border-b bg-muted/50">
                    <th className="p-2.5 text-left font-semibold min-w-[140px]">Dimension</th>
                    {result.comparison_matrix.papers.map((cp) => (
                      <th key={cp.paper_id} className="p-2.5 text-left font-semibold min-w-[220px]">
                        {cp.title} ({cp.year || "n.d."})
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {result.comparison_matrix.rows.map((row) => (
                    <tr key={row.dimension} className="border-b align-top">
                      <td className="p-2.5 font-medium capitalize bg-muted/20">
                        {row.dimension.replace(/_/g, " ")}
                      </td>
                      {result.comparison_matrix.papers.map((cp) => (
                        <td key={cp.paper_id} className="p-2.5 text-muted-foreground">
                          {row.values[cp.paper_id]}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>

          {result.comparable_metrics.length > 0 && (
            <Card>
              <CardHeader>
                <h2 className="text-base font-semibold">Reported Numerical Metrics</h2>
              </CardHeader>
              <CardContent className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={result.comparable_metrics}>
                    <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                    <XAxis dataKey="paper_title" fontSize={11} />
                    <YAxis fontSize={12} />
                    <Tooltip />
                    <Legend />
                    <Bar dataKey="accuracy" fill="#3b82f6" />
                    <Bar dataKey="f1" fill="#10b981" />
                    <Bar dataKey="bleu" fill="#f59e0b" />
                  </BarChart>
                </ResponsiveContainer>
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <h2 className="text-base font-semibold">Comparative Narrative Synthesis</h2>
                <Badge variant={result.narrative_source === "evidence_fallback" ? "warning" : "outline"}>
                  {result.narrative_source === "evidence_fallback" ? "Evidence Fallback" : "AI Synthesis"}
                </Badge>
              </div>
              {result.narrative_source === "evidence_fallback" && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={retryNarrative}
                  disabled={retryingNarrative}
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${retryingNarrative ? "animate-spin" : ""}`} />
                  {retryingNarrative ? "Retrying..." : "Retry AI Narrative"}
                </Button>
              )}
            </CardHeader>
            <CardContent className="space-y-4">
              {result.fallback_notice && (
                <div
                  role="alert"
                  className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm text-amber-900 dark:text-amber-200 flex items-start gap-2.5"
                >
                  <AlertTriangle className="h-4 w-4 text-amber-500 shrink-0 mt-0.5" />
                  <span>{result.fallback_notice}</span>
                </div>
              )}
              <MarkdownRenderer content={result.narrative_analysis} />
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
