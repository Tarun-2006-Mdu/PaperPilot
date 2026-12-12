import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  BarChart,
  Bar,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { BookMarked, BrainCircuit, Compass, FileText, Search } from "lucide-react";
import { api } from "@/services/api";
import { Badge, Button, Card, CardContent, CardHeader, Skeleton } from "@/components/ui/Primitives";

export function DashboardPage() {
  const { data, isLoading, error } = useQuery({
    queryKey: ["dashboard"],
    queryFn: api.dashboard,
  });

  if (isLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-9 w-64" />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <Skeleton key={i} className="h-28" />
          ))}
        </div>
        <Skeleton className="h-72" />
      </div>
    );
  }

  if (error) {
    return (
      <Card className="p-6">
        <p className="text-destructive font-medium">
          Failed to load dashboard metrics: {error instanceof Error ? error.message : "Unknown error"}
        </p>
      </Card>
    );
  }

  const stats = [
    { label: "Papers Discovered", value: data?.total_papers_discovered ?? 0, icon: Compass },
    { label: "Papers Analyzed", value: data?.total_papers_analyzed ?? 0, icon: BrainCircuit },
    { label: "Uploaded Documents", value: data?.total_uploaded_documents ?? 0, icon: FileText },
    { label: "Research Topics", value: data?.total_research_topics ?? 0, icon: BookMarked },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Research Intelligence Dashboard</h1>
          <p className="text-sm text-muted-foreground">
            Overview of discovered literature, NLP/LLM analyses, and repository activity.
          </p>
        </div>
        <Link to="/discovery">
          <Button>
            <Search className="h-4 w-4" />
            Discover Papers
          </Button>
        </Link>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {stats.map((s) => {
          const Icon = s.icon;
          return (
            <Card key={s.label}>
              <CardContent className="p-5 flex items-center justify-between">
                <div>
                  <p className="text-xs font-medium text-muted-foreground">{s.label}</p>
                  <p className="text-2xl font-bold mt-1">{s.value}</p>
                </div>
                <div className="h-10 w-10 rounded-lg bg-primary/10 text-primary flex items-center justify-center">
                  <Icon className="h-5 w-5" />
                </div>
              </CardContent>
            </Card>
          );
        })}
      </div>

      <Card>
        <CardHeader>
          <h2 className="text-base font-semibold">Research Activity Timeline</h2>
        </CardHeader>
        <CardContent className="h-64">
          {data?.activity_timeline && data.activity_timeline.length > 0 ? (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.activity_timeline}>
                <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                <XAxis dataKey="date" fontSize={12} />
                <YAxis allowDecimals={false} fontSize={12} />
                <Tooltip />
                <Bar dataKey="searches" name="Searches" fill="#3b82f6" radius={[4, 4, 0, 0]} />
                <Bar dataKey="analyses" name="Analyses" fill="#10b981" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="h-full flex items-center justify-center text-sm text-muted-foreground">
              Run your first research search or paper analysis to populate activity charts.
            </div>
          )}
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader>
            <h2 className="text-base font-semibold">Recent Research Searches</h2>
          </CardHeader>
          <CardContent className="space-y-3">
            {data?.recent_searches.length ? (
              data.recent_searches.map((item) => (
                <div key={item.id} className="flex items-center justify-between border-b pb-2.5 last:border-0">
                  <div className="min-w-0">
                    <p className="text-sm font-medium truncate">{item.query}</p>
                    <p className="text-xs text-muted-foreground">
                      Providers: {item.providers_used.join(", ")}
                    </p>
                  </div>
                  <Badge>{item.total_results} results</Badge>
                </div>
              ))
            ) : (
              <p className="text-sm text-muted-foreground">No searches recorded yet.</p>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <h2 className="text-base font-semibold">Recently Analyzed Papers</h2>
          </CardHeader>
          <CardContent className="space-y-3">
            {data?.recent_analyzed_papers.length ? (
              data.recent_analyzed_papers.map((item) => (
                <div key={item.summary_id} className="flex items-center justify-between border-b pb-2.5 last:border-0">
                  <Link to={`/papers/${item.paper_id}`} className="min-w-0 hover:underline">
                    <p className="text-sm font-medium truncate">{item.title}</p>
                    <p className="text-xs text-muted-foreground">
                      {item.publication_year || "Year N/A"} &bull; Format: {item.summary_format}
                    </p>
                  </Link>
                  <Link to={`/analysis/${item.paper_id}`}>
                    <Button variant="outline" size="sm">View</Button>
                  </Link>
                </div>
              ))
            ) : (
              <p className="text-sm text-muted-foreground">No analyzed papers yet.</p>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
