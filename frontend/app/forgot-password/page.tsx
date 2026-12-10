"use client";

import Link from "next/link";
import { useState } from "react";
import { FormError, FormOk } from "@/components/AuthBits";
import { api } from "@/lib/api";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/api/auth/forgot-password", { method: "POST", json: { email } });
      setSent(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="narrow">
      <h1 className="page-title">Reset your password</h1>
      <section className="card">
        {sent ? (
          <FormOk message="If an account exists for that email, a reset link is on its way. It is valid for 1 hour." />
        ) : (
          <form onSubmit={submit}>
            <p className="muted">Enter your account email and we&apos;ll send you a link to choose a new password.</p>
            <div className="field">
              <label htmlFor="email">Email</label>
              <input id="email" type="email" autoComplete="email" value={email} required
                     onChange={(e) => setEmail(e.target.value)} />
            </div>
            <FormError message={error} />
            <button className="primary" disabled={busy || !email}>{busy ? "Sending…" : "Send reset link"}</button>
          </form>
        )}
      </section>
      <p className="below-card"><Link href="/login">Back to sign in</Link></p>
    </main>
  );
}
