import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, RefreshCw, ShieldCheck, XCircle } from "lucide-react";
import { api } from "@/services/api";
import { useToast } from "@/contexts/ToastContext";
import { Badge, Button, Card, CardContent, CardHeader, Skeleton } from "@/components/ui/Primitives";

export function SettingsPage() {
  const { toast } = useToast();
  const qc = useQueryClient();
  const [testing, setTesting] = useState<string | null>(null);

  const providersQuery = useQuery({
    queryKey: ["settings-providers"],
    queryFn: api.getProviders,
  });

  const handleTest = async (name: string) => {
    setTesting(name);
    try {
      const res = await api.testProvider({ provider_name: name });
      toast({
        title: `${name}: ${res.ok ? "Healthy" : "Check Failed"}`,
        description: res.message,
        variant: res.ok ? "success" : "error",
      });
    } catch (err) {
      toast({
        title: "Connection test failed",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    } finally {
      setTesting(null);
    }
  };

  const handleToggle = async (name: string, enabled: boolean) => {
    try {
      await api.testProvider({ provider_name: name, toggle_enabled: !enabled });
      await qc.invalidateQueries({ queryKey: ["settings-providers"] });
      toast({ title: `${name} ${!enabled ? "enabled" : "disabled"}`, variant: "success" });
    } catch (err) {
      toast({
        title: "Failed to update provider",
        description: err instanceof Error ? err.message : "Error",
        variant: "error",
      });
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">System Settings &amp; Provider Status</h1>
        <p className="text-sm text-muted-foreground">
          Server-side configuration status for academic APIs, LLM providers, Qdrant, PostgreSQL, and Redis.
        </p>
      </div>

      <Card className="border-primary/20 bg-primary/5">
        <CardContent className="p-4 flex items-center gap-3 text-sm">
          <ShieldCheck className="h-5 w-5 text-primary shrink-0" />
          <span>
            API credentials are managed exclusively via server-side environment variables and are never exposed to the browser.
          </span>
        </CardContent>
      </Card>

      {providersQuery.isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {(providersQuery.data || []).map((item) => (
            <Card key={item.name}>
              <CardHeader className="pb-2 flex flex-row items-center justify-between">
                <div>
                  <h2 className="text-sm font-semibold capitalize">{item.name.replace(/_/g, " ")}</h2>
                  <p className="text-xs text-muted-foreground">Type: {item.provider_type}</p>
                </div>
                <Badge variant={item.configured ? "success" : "warning"}>
                  {item.configured ? (
                    <span className="inline-flex items-center gap-1">
                      <CheckCircle2 className="h-3 w-3" /> Configured
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1">
                      <XCircle className="h-3 w-3" /> Not Configured
                    </span>
                  )}
                </Badge>
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                <div className="text-muted-foreground space-y-1">
                  {Object.entries(item.details || {}).map(([k, v]) => (
                    <div key={k}>
                      <span className="font-medium">{k}:</span> {String(v)}
                    </div>
                  ))}
                </div>
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={testing === item.name}
                    onClick={() => handleTest(item.name)}
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    {testing === item.name ? "Testing..." : "Test Connection"}
                  </Button>
                  {item.provider_type === "academic" && (
                    <Button
                      size="sm"
                      variant={item.enabled ? "secondary" : "primary"}
                      onClick={() => handleToggle(item.name, item.enabled)}
                    >
                      {item.enabled ? "Disable" : "Enable"}
                    </Button>
                  )}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
