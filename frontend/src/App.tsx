import type { ReactNode } from "react";
import { Link, Navigate, Route, Routes } from "react-router-dom";
import CorpusReviewPage from "./pages/CorpusReviewPage";
import LoginPage from "./pages/LoginPage";
import Button from "./components/ui/Button";
import { AuthProvider } from "./AuthContext";
import { homePath, useAuth } from "./useAuth";
import { hasRole } from "./auth";

function RequireRole({ children, role }: { children: ReactNode; role: string }) {
  const { auth } = useAuth();
  if (!auth) return <Navigate to="/login" replace />;
  if (!hasRole(auth, role)) return <Navigate to={homePath(auth)} replace />;
  return <>{children}</>;
}

function Shell() {
  const { auth, logout } = useAuth();
  const isAdmin = hasRole(auth, "admin");

  return (
    <div className="mx-auto max-w-[960px] p-4 font-sans text-ink">
      <header className="flex items-baseline gap-4">
        <h1 className="text-xl font-semibold">pSBI RAG study</h1>
        {isAdmin && (
          <nav className="flex gap-3">
            <Link
              className="text-accent-strong underline-offset-2 hover:underline"
              to="/corpus-review"
            >
              Corpus review
            </Link>
          </nav>
        )}
        <span className="ml-auto text-[13px] text-ink-muted">
          {auth ? (
            <>
              {auth.roles.join(", ")}{" "}
              <Button type="button" onClick={logout} className="ml-2">
                Sign out
              </Button>
            </>
          ) : (
            <Link className="text-accent-strong underline-offset-2 hover:underline" to="/login">
              Sign in
            </Link>
          )}
        </span>
      </header>

      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route
          path="/corpus-review"
          element={
            <RequireRole role="admin">
              <CorpusReviewPage />
            </RequireRole>
          }
        />
        <Route path="*" element={<Navigate to={auth ? homePath(auth) : "/login"} replace />} />
      </Routes>

      <footer className="mt-8 text-xs text-ink-muted">
        Research platform. It reports and cites guideline content and does not give clinical
        advice.
      </footer>
    </div>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <Shell />
    </AuthProvider>
  );
}
