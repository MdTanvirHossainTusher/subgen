"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { FormError, PasswordField, SocialButtons } from "@/components/AuthBits";
import { api, type User } from "@/lib/api";
import { passwordOk } from "@/lib/password";
import { useSession } from "@/lib/session";

export default function SignupPage() {
  const { setUser } = useSession();
  const router = useRouter();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [agree, setAgree] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const mismatch = confirm.length > 0 && confirm !== password;
  const ready = email && passwordOk(password) && confirm === password && agree;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!ready) return;
    setBusy(true);
    setError("");
    try {
      setUser(await api<User>("/api/auth/signup", { method: "POST", json: { email, password, name } }));
      router.push("/?welcome=1");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-up failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="narrow">
      <h1 className="page-title">Create your account</h1>
      <section className="card">
        <SocialButtons />
        <form onSubmit={submit} noValidate>
          <div className="field">
            <label htmlFor="name">Name <span className="optional">(optional)</span></label>
            <input id="name" type="text" autoComplete="name" value={name} maxLength={120}
                   onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="email">Email</label>
            <input id="email" type="email" autoComplete="email" value={email} required
                   onChange={(e) => setEmail(e.target.value)} />
          </div>
          <PasswordField id="password" label="Password" value={password} onChange={setPassword}
                         autoComplete="new-password" showRules />
          <PasswordField id="confirm" label="Confirm password" value={confirm} onChange={setConfirm}
                         autoComplete="new-password" />
          {mismatch && <div className="field-error">The passwords don&apos;t match.</div>}
          <label className="check">
            <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
            I agree to the <Link href="/terms" target="_blank">Terms</Link> and <Link href="/privacy" target="_blank">Privacy Policy</Link>.
          </label>
          <FormError message={error} />
          <button className="primary" disabled={busy || !ready}>{busy ? "Creating account…" : "Create account"}</button>
        </form>
      </section>
      <p className="below-card">Already have an account? <Link href="/login">Sign in</Link></p>
    </main>
  );
}
