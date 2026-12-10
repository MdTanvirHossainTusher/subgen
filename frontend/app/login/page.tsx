"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { FormError, PasswordField, SocialButtons } from "@/components/AuthBits";
import { api, type User } from "@/lib/api";
import { useSession } from "@/lib/session";

const OAUTH_ERRORS: Record<string, string> = {
  cancelled: "Sign-in was cancelled.",
  state: "That sign-in link expired. Please try again.",
  provider: "We couldn't get a verified email from that provider.",
  account: "We couldn't sign you in with that account.",
};

function LoginForm() {
  const { setUser } = useSession();
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(OAUTH_ERRORS[params.get("error") ?? ""] ?? "");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      setUser(await api<User>("/api/auth/login", { method: "POST", json: { email, password } }));
      router.push("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="narrow">
      <h1 className="page-title">Sign in</h1>
      <section className="card">
        <SocialButtons />
        <form onSubmit={submit} noValidate>
          <div className="field">
            <label htmlFor="email">Email</label>
            <input id="email" type="email" autoComplete="email" value={email} required
                   onChange={(e) => setEmail(e.target.value)} />
          </div>
          <PasswordField id="password" label="Password" value={password} onChange={setPassword}
                         autoComplete="current-password" />
          <div className="form-aside"><Link href="/forgot-password">Forgot your password?</Link></div>
          <FormError message={error} />
          <button className="primary" disabled={busy || !email || !password}>{busy ? "Signing in…" : "Sign in"}</button>
        </form>
      </section>
      <p className="below-card">New to SubGen? <Link href="/signup">Create an account</Link></p>
    </main>
  );
}

export default function LoginPage() {
  return <Suspense><LoginForm /></Suspense>;
}
