import React, { useState } from "react";
import { BookOpen } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { useToast } from "@/contexts/ToastContext";
import { Button, Card, CardContent, CardHeader, Input } from "@/components/ui/Primitives";

export function AuthPage() {
  const { login, register } = useAuth();
  const { toast } = useToast();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      if (mode === "login") {
        await login(email, password);
        toast({ title: "Welcome back", variant: "success" });
      } else {
        await register(email, fullName, password);
        toast({ title: "Account created", variant: "success" });
      }
    } catch (err) {
      toast({
        title: mode === "login" ? "Sign in failed" : "Registration failed",
        description: err instanceof Error ? err.message : "Authentication error",
        variant: "error",
      });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-background p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="text-center space-y-2">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow">
            <BookOpen className="h-6 w-6" />
          </div>
          <h1 className="text-xl font-bold">PaperPilot AI</h1>
          <p className="text-sm text-muted-foreground">
            Research Discovery, Analysis &amp; Grounded RAG Copilot
          </p>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-2 gap-2 rounded-lg bg-muted p-1 mb-5">
            <button
              type="button"
              onClick={() => setMode("login")}
              className={`rounded-md py-1.5 text-sm font-medium ${
                mode === "login" ? "bg-card shadow-sm" : "text-muted-foreground"
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() => setMode("register")}
              className={`rounded-md py-1.5 text-sm font-medium ${
                mode === "register" ? "bg-card shadow-sm" : "text-muted-foreground"
              }`}
            >
              Register
            </button>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            {mode === "register" && (
              <div>
                <label className="text-xs font-medium mb-1 block" htmlFor="full-name">
                  Full Name
                </label>
                <Input
                  id="full-name"
                  required
                  minLength={2}
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Dr. Ada Lovelace"
                />
              </div>
            )}
            <div>
              <label className="text-xs font-medium mb-1 block" htmlFor="email">
                Email Address
              </label>
              <Input
                id="email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="researcher@university.edu"
              />
            </div>
            <div>
              <label className="text-xs font-medium mb-1 block" htmlFor="password">
                Password
              </label>
              <Input
                id="password"
                type="password"
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Minimum 8 characters"
              />
            </div>
            <Button type="submit" className="w-full" disabled={submitting}>
              {submitting ? "Authenticating..." : mode === "login" ? "Sign In" : "Create Account"}
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
