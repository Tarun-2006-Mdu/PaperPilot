import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { AuthProvider } from "@/contexts/AuthContext";
import { ToastProvider } from "@/contexts/ToastContext";
import { AuthPage } from "@/pages/AuthPage";

describe("AuthPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("renders sign in and registration toggle and submits login", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        access_token: "test-jwt",
        user: { id: "u1", email: "ada@example.com", full_name: "Ada Lovelace", is_active: true, created_at: "2026-01-01" },
      }),
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <ToastProvider>
        <AuthProvider>
          <AuthPage />
        </AuthProvider>
      </ToastProvider>
    );

    expect(screen.getByText("PaperPilot AI")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Email Address/i), {
      target: { value: "ada@example.com" },
    });
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: "StrongPassword123!" },
    });
    const signInButtons = screen.getAllByRole("button", { name: /^Sign In$/i });
    fireEvent.click(signInButtons[signInButtons.length - 1]);

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });
  });

  it("displays registration full name field when Register tab is clicked", () => {
    render(
      <ToastProvider>
        <AuthProvider>
          <AuthPage />
        </AuthProvider>
      </ToastProvider>
    );

    fireEvent.click(screen.getByRole("button", { name: /^Register$/i }));
    expect(screen.getByLabelText(/Full Name/i)).toBeInTheDocument();
  });
});
