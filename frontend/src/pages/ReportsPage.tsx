import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileBarChart2 } from "lucide-react";
import { api, downloadProtectedFile } from "@/services/api";
import { useToast } from "@/contexts/ToastContext";
import { Badge, Button, Card, CardContent, CardHeader, Input } from "@/components/ui/Primitives";

export function ReportsPage() {
  const { toast } = useToast();
  const qc = useQueryClient();
  const [title, setTitle] = useState("");
  const [topic, setTopic] = useState("");
  const [reportType, setReportType] = useState<"summary" | "comparison" | "review">("review");
  const [selectedPaperIds, setSelectedPaperIds] = useState<string[]>([]);
  const [generating, setGenerating] = useState(false);

  const papersQuery = useQuery({ queryKey: ["papers-reports"], queryFn: () => api.listPapers(undefined, 1, 200) });
  const reportsQuery = useQuery({ queryKey: ["reports-list"], queryFn: api.listReports });

  const togglePaper = (id: string) => {
    setSelectedPaperIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const handleGenerate = async () => {
    if (title.trim().length < 3 || selectedPaperIds.length === 0) {
      toast({ title: "Provide a report title and select at least one paper", variant: "error" });
      return;
    }
    setGenerating(true);
    try {
      await api.generateReport({
        title: title.trim(),
        report_type: reportType,
        research_topic: topic.trim() || undefined,
        paper_ids: selectedPaperIds,
      });
      setTitle("");
      await qc.invalidateQueries({ queryKey: ["reports-list"] });
      toast({ title: "Academic PDF report generated", variant: "success" });
    } catch (err) {
      toast({
        title: "Report generation failed",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    } finally {
      setGenerating(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Research Reports</h1>
        <p className="text-sm text-muted-foreground">
          Export clean, publication-formatted ReportLab PDFs with citations, DOI links, and comparative tables.
        </p>
      </div>

      <Card>
        <CardHeader>
          <h2 className="text-base font-semibold">Generate PDF Report</h2>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <Input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Report title..."
            />
            <Input
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              placeholder="Research topic (optional)"
            />
            <select
              aria-label="Report type"
              value={reportType}
              onChange={(e) => setReportType(e.target.value as typeof reportType)}
              className="h-9 rounded-lg border bg-background px-3 text-sm"
            >
              <option value="summary">Individual Summary Report</option>
              <option value="comparison">Comparison Report</option>
              <option value="review">Consolidated Research Review</option>
            </select>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-2 max-h-48 overflow-y-auto border rounded-lg p-3">
            {(papersQuery.data?.items || []).map((p) => (
              <label key={p.id} className="flex items-start gap-2 text-xs cursor-pointer">
                <input
                  type="checkbox"
                  checked={selectedPaperIds.includes(p.id)}
                  onChange={() => togglePaper(p.id)}
                  className="mt-0.5"
                />
                <span>{p.title}</span>
              </label>
            ))}
          </div>

          <Button onClick={handleGenerate} disabled={generating}>
            <FileBarChart2 className="h-4 w-4" />
            {generating ? "Generating PDF..." : "Generate PDF Report"}
          </Button>
        </CardContent>
      </Card>

      <div className="space-y-3">
        <h2 className="text-base font-semibold">Generated Reports</h2>
        {(reportsQuery.data || []).map((rep) => (
          <Card key={rep.id}>
            <CardContent className="p-4 flex items-center justify-between gap-4">
              <div>
                <p className="font-semibold text-sm">{rep.title}</p>
                <div className="flex gap-2 mt-1">
                  <Badge>{rep.report_type}</Badge>
                  <Badge variant="outline">{rep.paper_ids.length} papers</Badge>
                  <Badge variant="outline">{(rep.file_size_bytes / 1024).toFixed(1)} KB</Badge>
                </div>
              </div>
              <Button
                size="sm"
                variant="outline"
                onClick={() =>
                  downloadProtectedFile(`/reports/${rep.id}/download`, `${rep.title}.pdf`)
                }
              >
                <Download className="h-3.5 w-3.5" />
                Download PDF
              </Button>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
