import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { BrainCircuit, Download, ExternalLink, FileCheck2 } from "lucide-react";
import { api, downloadProtectedFile } from "@/services/api";
import { useToast } from "@/contexts/ToastContext";
import type { PaperDownloadOutcome } from "@/types";
import { Badge, Button, Card, CardContent, CardHeader, Skeleton } from "@/components/ui/Primitives";

export function PaperDetailsPage() {
  const { paperId = "" } = useParams();
  const { toast } = useToast();
  const [downloading, setDownloading] = useState(false);
  const [outcome, setOutcome] = useState<PaperDownloadOutcome | null>(null);

  const paperQuery = useQuery({
    queryKey: ["paper", paperId],
    queryFn: () => api.getPaper(paperId),
    enabled: Boolean(paperId),
  });

  const analysisQuery = useQuery({
    queryKey: ["analysis", paperId],
    queryFn: () => api.getAnalysis(paperId),
    enabled: Boolean(paperId),
    retry: false,
  });

  const handleDownloadPdf = async () => {
    setDownloading(true);
    try {
      const res = await api.downloadPaperPdf(paperId);
      setOutcome(res);
      toast({
        title: res.status === "unavailable" ? "Open-access PDF unavailable" : "PDF Ready",
        description: res.message,
        variant: res.status === "unavailable" ? "info" : "success",
      });
    } catch (err) {
      toast({
        title: "Download error",
        description: err instanceof Error ? err.message : "Failed to fetch PDF",
        variant: "error",
      });
    } finally {
      setDownloading(false);
    }
  };

  if (paperQuery.isLoading) {
    return <Skeleton className="h-72 w-full" />;
  }

  const paper = paperQuery.data;
  if (!paper) {
    return <Card className="p-6">Paper not found.</Card>;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-2 max-w-4xl">
          <div className="flex flex-wrap gap-2">
            {paper.is_open_access ? <Badge variant="success">Open Access</Badge> : <Badge variant="outline">Restricted / Metadata</Badge>}
            {paper.source_providers.map((p) => <Badge key={p} variant="outline">{p}</Badge>)}
          </div>
          <h1 className="text-2xl font-bold leading-tight">{paper.title}</h1>
          <p className="text-sm text-muted-foreground">
            {paper.authors.map((a) => a.name).join(", ") || "Authors not listed"}
          </p>
          <p className="text-xs text-muted-foreground">
            {paper.publication_year ?? "Year N/A"} &bull; {paper.venue ?? "Venue N/A"} &bull; DOI:{" "}
            {paper.doi ?? "N/A"} &bull; Citations: {paper.citation_count ?? "N/A"}
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <Button onClick={handleDownloadPdf} disabled={downloading}>
            <Download className="h-4 w-4" />
            {downloading ? "Checking OA Sources..." : "Fetch Authorized PDF"}
          </Button>
          <Link to={`/analysis/${paper.id}`}>
            <Button variant="secondary">
              <BrainCircuit className="h-4 w-4" />
              AI Research Analysis
            </Button>
          </Link>
        </div>
      </div>

      <Card>
        <CardHeader>
          <h2 className="text-base font-semibold">Abstract</h2>
        </CardHeader>
        <CardContent>
          <p className="text-sm leading-relaxed text-muted-foreground">
            {paper.abstract || "No abstract was provided by the upstream research provider."}
          </p>
        </CardContent>
      </Card>

      {outcome && (
        <Card>
          <CardHeader>
            <h2 className="text-base font-semibold">PDF Availability &amp; Provenance</h2>
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            <p>{outcome.message}</p>
            <div className="flex flex-wrap gap-2">
              {outcome.document && (
                <Button
                  size="sm"
                  onClick={() =>
                    downloadProtectedFile(
                      `/papers/documents/${outcome.document!.id}/file`,
                      outcome.document!.original_filename
                    )
                  }
                >
                  <FileCheck2 className="h-4 w-4" />
                  Save Verified PDF ({outcome.document.page_count} pages)
                </Button>
              )}
              {outcome.doi_url && (
                <a href={outcome.doi_url} target="_blank" rel="noreferrer">
                  <Button variant="outline" size="sm">
                    <ExternalLink className="h-4 w-4" />
                    DOI Link
                  </Button>
                </a>
              )}
              {outcome.publisher_url && (
                <a href={outcome.publisher_url} target="_blank" rel="noreferrer">
                  <Button variant="outline" size="sm">
                    <ExternalLink className="h-4 w-4" />
                    Publisher Page
                  </Button>
                </a>
              )}
            </div>

            {outcome.recommended_accessible_papers.length > 0 && (
              <div className="pt-3 border-t space-y-2">
                <p className="font-semibold text-xs uppercase text-muted-foreground">
                  Related Open-Access Papers With Accessible PDFs
                </p>
                {outcome.recommended_accessible_papers.map((rp, i) => (
                  <div key={i} className="flex items-center justify-between gap-2 rounded-lg border p-2.5">
                    <div className="min-w-0">
                      <p className="font-medium truncate">{rp.title}</p>
                      <p className="text-xs text-muted-foreground">
                        {rp.authors.join(", ")} {rp.publication_year ? `(${rp.publication_year})` : ""}
                      </p>
                    </div>
                    {rp.pdf_url && (
                      <a href={rp.pdf_url} target="_blank" rel="noreferrer">
                        <Button size="sm" variant="outline">Open PDF</Button>
                      </a>
                    )}
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {analysisQuery.data && (
        <Card>
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold">Latest Technical Summary</h2>
            {(analysisQuery.data.document_completeness?.label ||
              analysisQuery.data.structured_summary?.document_completeness?.label) && (
              <span className="text-xs px-2 py-0.5 rounded border text-muted-foreground">
                {analysisQuery.data.document_completeness?.label ||
                  analysisQuery.data.structured_summary?.document_completeness?.label}
              </span>
            )}
          </CardHeader>
          <CardContent className="space-y-3 text-sm">
            {(analysisQuery.data.structured_summary?.completeness_warning ||
              analysisQuery.data.document_completeness?.warning) && (
              <p className="rounded border border-amber-500/40 bg-amber-500/10 p-2.5 text-xs text-amber-900 dark:text-amber-200">
                {analysisQuery.data.structured_summary?.completeness_warning ||
                  analysisQuery.data.document_completeness?.warning}
              </p>
            )}
            <p>
              <strong>Objective:</strong>{" "}
              {analysisQuery.data.structured_summary.research_analysis?.research_objective}
            </p>
            <p>
              <strong>Methodology:</strong>{" "}
              {analysisQuery.data.structured_summary.technical_analysis?.proposed_methodology}
            </p>
            <p>
              <strong>Key Findings:</strong>{" "}
              {analysisQuery.data.structured_summary.results?.key_findings}
            </p>
            <p>
              <strong>Limitations:</strong>{" "}
              {analysisQuery.data.structured_summary.critical_analysis?.research_limitations}
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
