import React, { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BrainCircuit, Database, Download, Search, Trash2, Upload } from "lucide-react";
import { api, downloadProtectedFile } from "@/services/api";
import { useToast } from "@/contexts/ToastContext";
import { Badge, Button, Card, CardContent, CardHeader, Input, Skeleton } from "@/components/ui/Primitives";

export function LibraryPage() {
  const { toast } = useToast();
  const qc = useQueryClient();
  const [searchQ, setSearchQ] = useState("");
  const [customTitle, setCustomTitle] = useState("");
  const [uploading, setUploading] = useState(false);
  const [busyDocId, setBusyDocId] = useState<string | null>(null);

  const docsQuery = useQuery({
    queryKey: ["my-documents", searchQ],
    queryFn: () => api.listMyDocuments(searchQ || undefined),
  });

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      await api.uploadPdf(file, customTitle.trim() || undefined);
      setCustomTitle("");
      await qc.invalidateQueries({ queryKey: ["my-documents"] });
      toast({ title: "PDF uploaded and extracted", variant: "success" });
    } catch (err) {
      toast({
        title: "Upload failed",
        description: err instanceof Error ? err.message : "Invalid PDF",
        variant: "error",
      });
    } finally {
      setUploading(false);
      e.target.value = "";
    }
  };

  const handleIngest = async (docId: string) => {
    setBusyDocId(docId);
    try {
      const res = await api.ingestRag({ document_ids: [docId] });
      await qc.invalidateQueries({ queryKey: ["my-documents"] });
      toast({
        title: "Indexed in Qdrant",
        description: `${res.total_chunks} semantic chunks stored.`,
        variant: "success",
      });
    } catch (err) {
      toast({
        title: "RAG ingestion failed",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    } finally {
      setBusyDocId(null);
    }
  };

  const handleAnalyze = async (paperId: string, docId: string) => {
    setBusyDocId(docId);
    try {
      await api.analyzePaper(paperId, { summary_format: "research_analysis" });
      await qc.invalidateQueries({ queryKey: ["my-documents"] });
      toast({ title: "Document analyzed", variant: "success" });
    } catch (err) {
      toast({
        title: "Analysis failed",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    } finally {
      setBusyDocId(null);
    }
  };

  const handleDelete = async (docId: string) => {
    setBusyDocId(docId);
    try {
      await api.deleteDocument(docId);
      await qc.invalidateQueries({ queryKey: ["my-documents"] });
      toast({ title: "Document deleted", variant: "success" });
    } catch (err) {
      toast({
        title: "Delete failed",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    } finally {
      setBusyDocId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Document Library</h1>
        <p className="text-sm text-muted-foreground">
          Upload research PDFs, extract structured sections, index into Qdrant, and manage your repository.
        </p>
      </div>

      <Card>
        <CardHeader>
          <h2 className="text-base font-semibold">Upload Research PDF</h2>
        </CardHeader>
        <CardContent className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-center">
          <Input
            value={customTitle}
            onChange={(e) => setCustomTitle(e.target.value)}
            placeholder="Optional paper title override..."
          />
          <label className="inline-flex items-center justify-center gap-2 rounded-lg bg-primary text-primary-foreground px-4 h-9 text-sm font-medium cursor-pointer shrink-0 hover:opacity-90">
            <Upload className="h-4 w-4" />
            <span>{uploading ? "Uploading..." : "Select PDF File"}</span>
            <input
              type="file"
              accept="application/pdf,.pdf"
              onChange={handleUpload}
              disabled={uploading}
              className="hidden"
            />
          </label>
        </CardContent>
      </Card>

      <div className="flex items-center gap-3">
        <Search className="h-4 w-4 text-muted-foreground" />
        <Input
          value={searchQ}
          onChange={(e) => setSearchQ(e.target.value)}
          placeholder="Filter your documents by filename..."
          className="max-w-sm"
        />
      </div>

      {docsQuery.isLoading ? (
        <Skeleton className="h-48 w-full" />
      ) : (
        <div className="space-y-3">
          {(docsQuery.data || []).map((doc) => (
            <Card key={doc.id}>
              <CardContent className="p-4 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-1 min-w-0">
                  <p className="font-semibold text-sm truncate">{doc.original_filename}</p>
                  <div className="flex flex-wrap gap-1.5 text-xs">
                    <Badge variant="outline">{doc.page_count} pages</Badge>
                    <Badge variant="outline">{(doc.file_size_bytes / 1024).toFixed(1)} KB</Badge>
                    <Badge variant={doc.extraction_status === "completed" ? "success" : "warning"}>
                      Extraction: {doc.extraction_status}
                    </Badge>
                    <Badge variant={doc.is_indexed_in_qdrant ? "success" : "outline"}>
                      Qdrant: {doc.is_indexed_in_qdrant ? `${doc.chunk_count} chunks` : "Not indexed"}
                    </Badge>
                  </div>
                </div>

                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busyDocId === doc.id}
                    onClick={() => handleIngest(doc.id)}
                  >
                    <Database className="h-3.5 w-3.5" />
                    Ingest RAG
                  </Button>
                  {doc.paper_id && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busyDocId === doc.id}
                      onClick={() => handleAnalyze(doc.paper_id!, doc.id)}
                    >
                      <BrainCircuit className="h-3.5 w-3.5" />
                      Analyze
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() =>
                      downloadProtectedFile(
                        `/papers/documents/${doc.id}/file`,
                        doc.original_filename
                      )
                    }
                  >
                    <Download className="h-3.5 w-3.5" />
                    Download
                  </Button>
                  <Button
                    size="sm"
                    variant="destructive"
                    disabled={busyDocId === doc.id}
                    onClick={() => handleDelete(doc.id)}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </CardContent>
            </Card>
          ))}
          {(!docsQuery.data || docsQuery.data.length === 0) && (
            <Card className="p-6 text-sm text-muted-foreground">
              Your document library is empty. Upload a PDF above or download an open-access paper from Research Discovery.
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
