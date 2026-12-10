"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { FormError, PasswordField } from "@/components/AuthBits";
import { api, type User } from "@/lib/api";
import { passwordOk } from "@/lib/password";
import { useSession } from "@/lib/session";

function ResetForm() {
  const token = useSearchParams().get("token") ?? "";
  const { setUser } = useSession();
  const router = useRouter();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      setUser(await api<User>("/api/auth/reset-password", { method: "POST", json: { token, password } }));
      router.push("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not reset the password.");
    } finally {
      setBusy(false);
    }
  }

  if (!token) {
    return <main className="narrow"><section className="card"><FormError message="This reset link is incomplete." />
      <p><Link href="/forgot-password">Request a new link</Link></p></section></main>;
  }
  return (
    <main className="narrow">
      <h1 className="page-title">Choose a new password</h1>
      <section className="card">
        <form onSubmit={submit}>
          <PasswordField id="password" label="New password" value={password} onChange={setPassword}
                         autoComplete="new-password" showRules />
          <PasswordField id="confirm" label="Confirm new password" value={confirm} onChange={setConfirm}
                         autoComplete="new-password" />
          {confirm && confirm !== password && <div className="field-error">The passwords don&apos;t match.</div>}
          <FormError message={error} />
          <button className="primary" disabled={busy || !passwordOk(password) || password !== confirm}>
            {busy ? "Saving…" : "Save password and sign in"}
          </button>
        </form>
      </section>
    </main>
  );
}

export default function ResetPasswordPage() {
  return <Suspense><ResetForm /></Suspense>;
}
