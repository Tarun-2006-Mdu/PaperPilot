import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, AlertTriangle, BrainCircuit, CheckCircle2, Download, Loader2, Play } from "lucide-react";
import { api, downloadProtectedFile } from "@/services/api";
import { useToast } from "@/contexts/ToastContext";
import type { PaperAnalysis, WorkflowStatus } from "@/types";
import { Badge, Button, Card, CardContent, CardHeader, Input, Skeleton } from "@/components/ui/Primitives";
import { MarkdownRenderer } from "@/components/ui/MarkdownRenderer";

export function AnalysisPage() {
  const { paperId: paramPaperId } = useParams();
  const { toast } = useToast();
  const qc = useQueryClient();

  const [selectedPaperId, setSelectedPaperId] = useState(paramPaperId || "");
  const [summaryFormat, setSummaryFormat] = useState<"quick" | "technical" | "research_analysis">(
    "research_analysis"
  );
  const [analysisError, setAnalysisError] = useState<string | null>(null);

  // LangGraph workflow runner state
  const [wfQuery, setWfQuery] = useState("");
  const [wfRunning, setWfRunning] = useState(false);
  const [wfApproving, setWfApproving] = useState(false);
  const [workflow, setWorkflow] = useState<WorkflowStatus | null>(null);

  useEffect(() => {
    if (paramPaperId) {
      setSelectedPaperId(paramPaperId);
    }
  }, [paramPaperId]);

  const papersQuery = useQuery({
    queryKey: ["papers-list"],
    queryFn: () => api.listPapers(undefined, 1, 200),
  });

  const docsQuery = useQuery({
    queryKey: ["my-documents-analysis"],
    queryFn: () => api.listMyDocuments(),
  });

  // Load persisted analysis for the currently selected paper
  const savedAnalysisQuery = useQuery({
    queryKey: ["analysis", selectedPaperId],
    queryFn: () => api.getAnalysis(selectedPaperId),
    enabled: Boolean(selectedPaperId),
    retry: false,
  });

  const analyzeMutation = useMutation({
    mutationFn: (vars: { paperId: string; format: string }) =>
      api.analyzePaper(vars.paperId, {
        summary_format: vars.format,
        use_ocr_if_needed: true,
        ingest_to_rag: true,
        force_refresh: true,
      }),
    onMutate: () => {
      setAnalysisError(null);
    },
    onSuccess: (data: PaperAnalysis, vars) => {
      qc.setQueryData(["analysis", vars.paperId], data);
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      toast({ title: "AI research analysis completed", variant: "success" });
    },
    onError: (err: unknown) => {
      const msg = err instanceof Error ? err.message : "Could not analyze paper";
      setAnalysisError(msg);
      toast({
        title: "Analysis failed",
        description: msg,
        variant: "error",
      });
    },
  });

  const handleSelectPaper = (newPaperId: string) => {
    setSelectedPaperId(newPaperId);
    setAnalysisError(null);
  };

  const handleAnalyze = () => {
    if (!selectedPaperId) {
      toast({ title: "Select a paper first", variant: "error" });
      return;
    }
    analyzeMutation.mutate({ paperId: selectedPaperId, format: summaryFormat });
  };

  const handleRunWorkflow = async () => {
    if (wfQuery.trim().length < 2) {
      toast({ title: "Enter a research topic for LangGraph workflow", variant: "error" });
      return;
    }
    setWfRunning(true);
    setWorkflow({
      id: "pending",
      workflow_name: "research_pipeline",
      status: "running",
      current_node: "query_validation",
      completed_nodes: [],
      awaiting_approval: false,
      state_snapshot: {},
      started_at: new Date().toISOString(),
    });
    try {
      const res = await api.runWorkflow({
        query: wfQuery.trim(),
        auto_approve_report: false,
      });
      setWorkflow(res);
      toast({ title: `Workflow status: ${res.status.replace(/_/g, " ")}`, variant: "success" });
    } catch (err) {
      setWorkflow(null);
      toast({
        title: "Workflow execution failed",
        description: err instanceof Error ? err.message : "Error running LangGraph",
        variant: "error",
      });
    } finally {
      setWfRunning(false);
    }
  };

  const handleApproveWorkflow = async (approved: boolean) => {
    if (!workflow || workflow.id === "pending") return;
    setWfApproving(true);
    if (approved) {
      setWorkflow((prev) => (prev ? { ...prev, status: "generating_report", awaiting_approval: false } : prev));
    }
    try {
      const res = await api.approveWorkflow(workflow.id, approved);
      setWorkflow(res);
      await qc.invalidateQueries({ queryKey: ["reports-list"] });
      toast({
        title: approved ? "Report generated & workflow completed" : "Report generation rejected",
        variant: approved ? "success" : "info",
      });
    } catch (err) {
      toast({
        title: "Approval update failed",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    } finally {
      setWfApproving(false);
    }
  };

  const analysis =
    analyzeMutation.data && analyzeMutation.data.paper_id === selectedPaperId
      ? analyzeMutation.data
      : savedAnalysisQuery.data && savedAnalysisQuery.data.paper_id === selectedPaperId
        ? savedAnalysisQuery.data
        : null;

  const ss = analysis?.structured_summary;
  const completeness = analysis?.document_completeness || ss?.document_completeness;
  const completenessWarning = ss?.completeness_warning || completeness?.warning;
  const evidenceStatuses = ss?.evidence_statuses || {};
  const snapshot = (workflow?.state_snapshot || {}) as Record<string, unknown>;
  const finalOut = (snapshot.final_output || {}) as Record<string, unknown>;
  const wfReportId = (snapshot.report_id || finalOut.report_id) as string | undefined;
  const wfReportTitle = (snapshot.report_title || finalOut.report_title) as string | undefined;
  const wfReportContent = (snapshot.report_content || finalOut.report_content) as string | undefined;
  const wfCitations = (snapshot.validated_citations || finalOut.validated_citations || []) as Array<
    Record<string, unknown>
  >;

  const uploadedPaperIds = new Set(
    (docsQuery.data || []).map((d) => d.paper_id).filter(Boolean) as string[]
  );

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">AI Research Analysis &amp; LangGraph Pipeline</h1>
        <p className="text-sm text-muted-foreground">
          Hierarchical structured summarization, NLP entity extraction, and stateful 17-node LangGraph execution.
        </p>
      </div>

      <Card>
        <CardHeader>
          <h2 className="text-base font-semibold">Single-Paper Deep Analysis</h2>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <select
              aria-label="Select paper to analyze"
              value={selectedPaperId}
              onChange={(e) => handleSelectPaper(e.target.value)}
              className="h-9 rounded-lg border bg-background px-3 text-sm md:col-span-2"
            >
              <option value="">-- Select a discovered or uploaded paper --</option>
              {(papersQuery.data?.items || []).map((p) => (
                <option key={p.id} value={p.id}>
                  {uploadedPaperIds.has(p.id) ? "[PDF Uploaded] " : ""}
                  {p.title} ({p.publication_year || "n.d."})
                </option>
              ))}
            </select>

            <select
              aria-label="Summary format"
              value={summaryFormat}
              onChange={(e) => setSummaryFormat(e.target.value as typeof summaryFormat)}
              className="h-9 rounded-lg border bg-background px-3 text-sm"
            >
              <option value="quick">Quick Summary</option>
              <option value="technical">Technical Summary</option>
              <option value="research_analysis">Full Research Analysis</option>
            </select>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button onClick={handleAnalyze} disabled={analyzeMutation.isPending || !selectedPaperId}>
              {analyzeMutation.isPending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <BrainCircuit className="h-4 w-4" />
              )}
              {analyzeMutation.isPending ? "Analyzing Paper..." : "Run NLP + AI Summarization"}
            </Button>
            {analysis && (
              <span className="text-xs text-muted-foreground">
                Showing {analysis.summary_format} analysis via {analysis.llm_provider} ({analysis.llm_model})
              </span>
            )}
          </div>

          {analysisError && (
            <div role="alert" className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive flex items-start gap-2">
              <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
              <span>{analysisError}</span>
            </div>
          )}
        </CardContent>
      </Card>

      {(analyzeMutation.isPending || (selectedPaperId && savedAnalysisQuery.isLoading)) && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <Skeleton key={i} className="h-40 w-full" />
          ))}
        </div>
      )}

      {!analyzeMutation.isPending && selectedPaperId && !ss && !savedAnalysisQuery.isLoading && !analysisError && (
        <Card>
          <CardContent className="p-5 text-sm text-muted-foreground">
            No saved analysis found for this paper yet. Click <strong>Run NLP + AI Summarization</strong> above to generate one.
          </CardContent>
        </Card>
      )}

      {!analyzeMutation.isPending && ss && (
        <div className="space-y-4">
          {completenessWarning && (
            <div
              role="status"
              className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm text-amber-900 dark:text-amber-200 flex items-start gap-2"
            >
              <AlertTriangle className="h-4 w-4 text-amber-500 mt-0.5 shrink-0" />
              <div>
                <p className="font-semibold">
                  {completeness?.label || "Partial extraction"}
                </p>
                <p>{completenessWarning}</p>
              </div>
            </div>
          )}

          <Card>
            <CardHeader className="pb-2 flex flex-row flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold">Paper Overview</h3>
              <div className="flex flex-wrap items-center gap-2">
                {ss.paper_type && (
                  <Badge variant="outline">{ss.paper_type.replace(/_/g, " ")}</Badge>
                )}
                {(completeness?.label || completeness?.status) && (
                  <Badge
                    variant={
                      completeness.status === "Complete extraction" ||
                      completeness.status === "complete_extraction"
                        ? "success"
                        : "warning"
                    }
                  >
                    {completeness.label || completeness.status}
                  </Badge>
                )}
                <Badge variant="outline">{analysis?.summary_format}</Badge>
              </div>
            </CardHeader>
            <CardContent className="grid grid-cols-1 md:grid-cols-2 gap-2 text-sm">
              {Object.entries(ss.paper_overview || {}).map(([k, v]) => (
                <div key={k}>
                  <span className="font-medium capitalize">{k.replace(/_/g, " ")}: </span>
                  <span className="text-muted-foreground">{v}</span>
                </div>
              ))}
            </CardContent>
          </Card>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {[
              { title: "Research Analysis", data: ss.research_analysis },
              { title: "Technical Analysis", data: ss.technical_analysis },
              { title: "Results & Observations", data: ss.results },
              { title: "Critical Analysis", data: ss.critical_analysis },
              { title: "Research Opportunities", data: ss.research_opportunities },
              { title: "Final Conclusion", data: ss.final_conclusion },
            ].map((sec) => (
              <Card key={sec.title}>
                <CardHeader>
                  <h3 className="text-sm font-semibold">{sec.title}</h3>
                </CardHeader>
                <CardContent className="space-y-2.5 text-sm">
                  {Object.entries(sec.data || {}).map(([k, v]) => {
                    const statusTag = evidenceStatuses[k];
                    return (
                      <div key={k} className="space-y-0.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium capitalize">{k.replace(/_/g, " ")}:</span>
                          {statusTag && <Badge variant="outline">{statusTag}</Badge>}
                        </div>
                        <p className="text-muted-foreground">{v}</p>
                      </div>
                    );
                  })}
                </CardContent>
              </Card>
            ))}
          </div>
        </div>
      )}

      <Card>
        <CardHeader>
          <h2 className="text-base font-semibold">LangGraph End-to-End Research Workflow (17 Nodes)</h2>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-col sm:flex-row gap-3">
            <Input
              value={wfQuery}
              onChange={(e) => setWfQuery(e.target.value)}
              placeholder="Enter research topic to execute full LangGraph pipeline..."
              aria-label="LangGraph topic query"
            />
            <Button onClick={handleRunWorkflow} disabled={wfRunning}>
              {wfRunning ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
              {wfRunning ? "Running Graph..." : "Execute LangGraph"}
            </Button>
          </div>

          {workflow && (
            <div className="space-y-4 rounded-lg border p-4 bg-muted/30">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm font-semibold">Execution ID: {workflow.id}</span>
                <Badge
                  variant={
                    workflow.status === "completed"
                      ? "success"
                      : workflow.status === "failed" || workflow.status === "rejected"
                        ? "warning"
                        : "default"
                  }
                >
                  {workflow.status.replace(/_/g, " ")}
                </Badge>
              </div>

              <div className="flex flex-wrap gap-1.5">
                {workflow.completed_nodes.map((node) => (
                  <Badge key={node} variant="outline">
                    <CheckCircle2 className="h-3 w-3 mr-1 text-emerald-500" />
                    {node}
                  </Badge>
                ))}
              </div>

              {workflow.error_message && (
                <p className="text-sm text-destructive">{workflow.error_message}</p>
              )}

              {workflow.awaiting_approval && (
                <div className="flex flex-wrap items-center gap-3 pt-2 border-t">
                  <span className="text-sm font-medium">
                    Human-in-the-loop gate: Approve final report generation?
                  </span>
                  <Button size="sm" disabled={wfApproving} onClick={() => handleApproveWorkflow(true)}>
                    {wfApproving ? "Generating Report..." : "Approve Report"}
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={wfApproving}
                    onClick={() => handleApproveWorkflow(false)}
                  >
                    Reject
                  </Button>
                </div>
              )}

              {workflow.status === "completed" && (wfReportContent || wfReportId) && (
                <div className="space-y-3 pt-3 border-t">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="text-sm font-semibold">{wfReportTitle || "Generated Research Report"}</p>
                      <p className="text-xs text-muted-foreground">
                        Topic: {String(snapshot.validated_query || snapshot.query || wfQuery)}
                      </p>
                    </div>
                    {wfReportId && (
                      <Button
                        size="sm"
                        onClick={() =>
                          downloadProtectedFile(
                            `/reports/${wfReportId}/download`,
                            `${(wfReportTitle || "workflow_report").slice(0, 40)}.pdf`
                          )
                        }
                      >
                        <Download className="h-4 w-4" />
                        Download PDF Report
                      </Button>
                    )}
                  </div>
                  {wfReportContent && (
                    <div className="rounded-lg border bg-card p-4">
                      <MarkdownRenderer content={wfReportContent} />
                    </div>
                  )}
                  {wfCitations.length > 0 && (
                    <div className="space-y-1 text-xs">
                      <p className="font-semibold">Validated Citations ({wfCitations.length})</p>
                      {wfCitations.slice(0, 5).map((c, idx) => (
                        <p key={idx} className="text-muted-foreground">
                          [{idx + 1}] {String(c.paper_title || "")} (Page {String(c.page_number || "?")})
                        </p>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
