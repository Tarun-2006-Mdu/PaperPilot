import React, { useState } from "react";
import { Link } from "react-router-dom";
import { ExternalLink, FileDown, Search, Sparkles } from "lucide-react";
import { api } from "@/services/api";
import { useToast } from "@/contexts/ToastContext";
import type { SearchResponse } from "@/types";
import { Badge, Button, Card, CardContent, CardHeader, Input, Skeleton } from "@/components/ui/Primitives";

const ALL_PROVIDERS = [
  { id: "openalex", label: "OpenAlex" },
  { id: "arxiv", label: "arXiv" },
  { id: "crossref", label: "Crossref" },
  { id: "semantic_scholar", label: "Semantic Scholar" },
];

export function DiscoveryPage() {
  const { toast } = useToast();
  const [query, setQuery] = useState("");
  const [author, setAuthor] = useState("");
  const [yearFrom, setYearFrom] = useState("");
  const [yearTo, setYearTo] = useState("");
  const [venue, setVenue] = useState("");
  const [domain, setDomain] = useState("");
  const [openAccessOnly, setOpenAccessOnly] = useState(false);
  const [sortBy, setSortBy] = useState<"relevance" | "publication_date" | "citation_count">("relevance");
  const [selectedProviders, setSelectedProviders] = useState<string[]>(["openalex", "arxiv", "crossref"]);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [response, setResponse] = useState<SearchResponse | null>(null);

  const toggleProvider = (id: string) => {
    setSelectedProviders((prev) =>
      prev.includes(id) ? prev.filter((p) => p !== id) : [...prev, id]
    );
  };

  const runSearch = async (targetPage = 1, overrideQuery?: string) => {
    const q = (overrideQuery ?? query).trim();
    if (q.length < 2) {
      toast({ title: "Enter at least 2 characters to search", variant: "error" });
      return;
    }
    setLoading(true);
    setPage(targetPage);
    try {
      const res = await api.searchPapers({
        query: q,
        author: author.trim() || null,
        year_from: yearFrom ? Number(yearFrom) : null,
        year_to: yearTo ? Number(yearTo) : null,
        venue: venue.trim() || null,
        research_domain: domain.trim() || null,
        open_access_only: openAccessOnly,
        providers: selectedProviders.length ? selectedProviders : undefined,
        sort_by: sortBy,
        page: targetPage,
        page_size: 12,
      });
      setResponse(res);
      if (Object.keys(res.provider_errors).length > 0) {
        toast({
          title: "Partial provider warnings",
          description: Object.entries(res.provider_errors)
            .map(([k, v]) => `${k}: ${v}`)
            .join(" | "),
          variant: "info",
        });
      }
    } catch (err) {
      toast({
        title: "Search failed",
        description: err instanceof Error ? err.message : "Academic search failed",
        variant: "error",
      });
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    runSearch(1);
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Academic Research Discovery</h1>
        <p className="text-sm text-muted-foreground">
          Multi-provider search across Semantic Scholar, OpenAlex, arXiv, and Crossref with DOI deduplication.
        </p>
      </div>

      <Card>
        <CardContent className="p-5">
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="flex flex-col sm:flex-row gap-3">
              <Input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search research topic, e.g., retrieval augmented generation hallucination mitigation"
                aria-label="Research topic query"
              />
              <Button type="submit" disabled={loading}>
                <Search className="h-4 w-4" />
                {loading ? "Searching..." : "Search"}
              </Button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
              <Input
                value={author}
                onChange={(e) => setAuthor(e.target.value)}
                placeholder="Author filter"
                aria-label="Author filter"
              />
              <Input
                type="number"
                value={yearFrom}
                onChange={(e) => setYearFrom(e.target.value)}
                placeholder="Year from (e.g. 2021)"
                aria-label="Year from"
              />
              <Input
                type="number"
                value={yearTo}
                onChange={(e) => setYearTo(e.target.value)}
                placeholder="Year to (e.g. 2026)"
                aria-label="Year to"
              />
              <Input
                value={venue}
                onChange={(e) => setVenue(e.target.value)}
                placeholder="Venue / Journal"
                aria-label="Venue filter"
              />
              <Input
                value={domain}
                onChange={(e) => setDomain(e.target.value)}
                placeholder="Domain (e.g. NLP)"
                aria-label="Domain filter"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-4 pt-1">
              <div className="flex flex-wrap items-center gap-3">
                <span className="text-xs font-medium text-muted-foreground">Providers:</span>
                {ALL_PROVIDERS.map((p) => (
                  <label key={p.id} className="inline-flex items-center gap-1.5 text-xs cursor-pointer">
                    <input
                      type="checkbox"
                      checked={selectedProviders.includes(p.id)}
                      onChange={() => toggleProvider(p.id)}
                      className="rounded border-border"
                    />
                    {p.label}
                  </label>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-4">
                <label className="inline-flex items-center gap-1.5 text-xs cursor-pointer">
                  <input
                    type="checkbox"
                    checked={openAccessOnly}
                    onChange={(e) => setOpenAccessOnly(e.target.checked)}
                  />
                  Open Access Only
                </label>

                <select
                  aria-label="Sort results by"
                  value={sortBy}
                  onChange={(e) => setSortBy(e.target.value as typeof sortBy)}
                  className="h-8 rounded-md border bg-background px-2 text-xs"
                >
                  <option value="relevance">Sort: Relevance</option>
                  <option value="publication_date">Sort: Publication Date</option>
                  <option value="citation_count">Sort: Citation Count</option>
                </select>
              </div>
            </div>
          </form>
        </CardContent>
      </Card>

      {loading && (
        <div className="space-y-4">
          {[1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-36 w-full" />
          ))}
        </div>
      )}

      {!loading && response && (
        <div className="space-y-4">
          <div className="flex items-center justify-between text-sm text-muted-foreground">
            <span>
              Showing {response.results.length} of {response.total_results} deduplicated papers
            </span>
            <span>Queried: {response.providers_queried.join(", ")}</span>
          </div>

          {response.results.length === 0 && (
            <Card>
              <CardContent className="p-6 space-y-3">
                <p className="font-medium">No papers matched your query.</p>
                {response.suggested_queries.length > 0 && (
                  <div className="flex flex-wrap gap-2 items-center">
                    <span className="text-xs text-muted-foreground">Try alternative terms:</span>
                    {response.suggested_queries.map((sq) => (
                      <Button
                        key={sq}
                        variant="outline"
                        size="sm"
                        onClick={() => {
                          setQuery(sq);
                          runSearch(1, sq);
                        }}
                      >
                        {sq}
                      </Button>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          )}

          {response.results.map((paper) => (
            <Card key={paper.id}>
              <CardHeader className="pb-2">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <Link to={`/papers/${paper.id}`} className="hover:underline flex-1 min-w-[240px]">
                    <h2 className="text-base font-semibold leading-snug">{paper.title}</h2>
                  </Link>
                  <div className="flex flex-wrap gap-1.5">
                    {paper.is_open_access ? (
                      <Badge variant="success">Open Access</Badge>
                    ) : (
                      <Badge variant="outline">Closed / Metadata Only</Badge>
                    )}
                    {paper.pdf_url && <Badge>PDF Available</Badge>}
                    {paper.relevance_score !== null && paper.relevance_score !== undefined && (
                      <Badge variant="outline">Score {paper.relevance_score.toFixed(2)}</Badge>
                    )}
                  </div>
                </div>
                <p className="text-xs text-muted-foreground mt-1">
                  {paper.authors.slice(0, 5).map((a) => a.name).join(", ") || "Authors not listed"}
                  {paper.publication_year ? ` • ${paper.publication_year}` : ""}
                  {paper.venue ? ` • ${paper.venue}` : ""}
                  {paper.citation_count !== null && paper.citation_count !== undefined
                    ? ` • ${paper.citation_count} citations`
                    : ""}
                </p>
              </CardHeader>
              <CardContent className="space-y-3">
                <p className="text-sm text-muted-foreground line-clamp-3">
                  {paper.abstract || "No abstract provided by source API."}
                </p>
                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                  <div className="flex flex-wrap gap-1.5">
                    {paper.source_providers.map((src) => (
                      <Badge key={src} variant="outline">{src}</Badge>
                    ))}
                    {paper.doi && <Badge variant="outline">DOI: {paper.doi}</Badge>}
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Link to={`/papers/${paper.id}`}>
                      <Button variant="outline" size="sm">
                        <FileDown className="h-3.5 w-3.5" />
                        Details &amp; PDF
                      </Button>
                    </Link>
                    <Link to={`/analysis/${paper.id}`}>
                      <Button size="sm">
                        <Sparkles className="h-3.5 w-3.5" />
                        Analyze
                      </Button>
                    </Link>
                    {paper.landing_url && (
                      <a href={paper.landing_url} target="_blank" rel="noreferrer">
                        <Button variant="ghost" size="sm">
                          <ExternalLink className="h-3.5 w-3.5" />
                        </Button>
                      </a>
                    )}
                  </div>
                </div>
              </CardContent>
            </Card>
          ))}

          {response.total_results > response.page_size && (
            <div className="flex items-center justify-center gap-3 pt-2">
              <Button
                variant="outline"
                size="sm"
                disabled={page <= 1}
                onClick={() => runSearch(page - 1)}
              >
                Previous
              </Button>
              <span className="text-xs text-muted-foreground">
                Page {page} of {Math.ceil(response.total_results / response.page_size)}
              </span>
              <Button
                variant="outline"
                size="sm"
                disabled={page * response.page_size >= response.total_results}
                onClick={() => runSearch(page + 1)}
              >
                Next
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
