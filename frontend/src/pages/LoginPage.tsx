import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { ApiError } from "../api/client";
import Button from "../components/ui/Button";
import { homePath, useAuth } from "../useAuth";

// Administrator sign-in (the .env admin). Reviewer sign-in arrives in Phase 6.
export default function LoginPage() {
  const { auth, loginAdmin } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (auth) return <Navigate to={homePath(auth)} replace />;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    loginAdmin(username, password)
      .catch((err) => setError(err instanceof ApiError ? err.message : String(err)))
      .finally(() => setBusy(false));
  };

  return (
    <section className="mt-6 max-w-sm">
      <h2 className="text-lg font-semibold">Administrator sign-in</h2>
      <form className="mt-3 grid gap-3" onSubmit={submit}>
        <label className="grid gap-1 text-sm">
          Username
          <input
            className="rounded-md border border-border bg-surface px-2 py-1.5"
            autoComplete="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            required
          />
        </label>
        <label className="grid gap-1 text-sm">
          Password
          <input
            type="password"
            className="rounded-md border border-border bg-surface px-2 py-1.5"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </label>
        {error && <p className="text-sm text-danger">{error}</p>}
        <Button type="submit" variant="primary" disabled={busy}>
          Sign in
        </Button>
      </form>
    </section>
  );
}
