"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { FormError, FormOk, PasswordField } from "@/components/AuthBits";
import { api, type User } from "@/lib/api";
import { passwordOk } from "@/lib/password";
import { useSession } from "@/lib/session";

function AccountInner() {
  const { user, loading, setUser, refresh, config } = useSession();
  const router = useRouter();
  const params = useSearchParams();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [pwMsg, setPwMsg] = useState("");
  const [pwErr, setPwErr] = useState("");
  const [billErr, setBillErr] = useState("");
  const [confirmEmail, setConfirmEmail] = useState("");
  const [delErr, setDelErr] = useState("");

  useEffect(() => { if (!loading && !user) router.replace("/login"); }, [loading, user, router]);
  useEffect(() => { if (params.get("checkout") === "success") refresh(); }, [params, refresh]);
  if (!user) return <main className="narrow"><div className="empty">Loading…</div></main>;

  async function changePassword(e: React.FormEvent) {
    e.preventDefault();
    setPwErr(""); setPwMsg("");
    try {
      setUser(await api<User>("/api/auth/change-password", { method: "POST", json: { current_password: current, new_password: next } }));
      setCurrent(""); setNext("");
      setPwMsg("Password saved. Other devices were signed out.");
    } catch (err) { setPwErr(err instanceof Error ? err.message : "Failed."); }
  }

  async function portal() {
    setBillErr("");
    try { window.location.href = (await api<{ url: string }>("/api/billing/portal", { method: "POST" })).url; }
    catch (err) { setBillErr(err instanceof Error ? err.message : "Failed."); }
  }

  async function deleteAccount(e: React.FormEvent) {
    e.preventDefault();
    setDelErr("");
    try {
      await api("/api/auth/delete-account", { method: "POST", json: { confirm_email: confirmEmail } });
      setUser(null);
      router.push("/");
    } catch (err) { setDelErr(err instanceof Error ? err.message : "Failed."); }
  }

  const periodEnd = user.current_period_end ? new Date(user.current_period_end).toLocaleDateString() : null;
  return (
    <main className="narrow">
      <h1 className="page-title">Account</h1>

      <div className="eyebrow">Profile</div>
      <section className="card">
        <div className="kv"><span>Email</span><span>{user.email} {user.email_verified ? <span className="ok-badge">confirmed</span> : <span className="warn-badge">not confirmed</span>}</span></div>
        {user.name && <div className="kv"><span>Name</span><span>{user.name}</span></div>}
      </section>

      <div className="eyebrow">Plan</div>
      <section className="card">
        <div className="kv"><span>Current plan</span><span><strong>{user.plan === "pro" ? "Pro" : "Free"}</strong>{user.subscription_status && user.plan === "pro" ? ` · ${user.subscription_status}` : ""}</span></div>
        {user.plan === "pro" && <div className="kv"><span>Hosted minutes this month</span><span>{user.minutes_used.toFixed(0)} / {user.minutes_quota}</span></div>}
        {periodEnd && <div className="kv"><span>{user.subscription_status === "canceled" ? "Ended" : "Renews"}</span><span>{periodEnd}</span></div>}
        <div className="actions-row">
          {user.plan !== "pro" && config?.billing_enabled && <Link className="btn-primary" href="/pricing">Upgrade to Pro</Link>}
          {user.subscription_status && <button className="ghost" onClick={portal}>Manage billing &amp; invoices</button>}
        </div>
        <FormError message={billErr} />
      </section>

      <div className="eyebrow">{user.has_password ? "Change password" : "Set a password"}</div>
      <section className="card">
        <form onSubmit={changePassword}>
          {user.has_password && <PasswordField id="current" label="Current password" value={current} onChange={setCurrent} autoComplete="current-password" />}
          <PasswordField id="new" label="New password" value={next} onChange={setNext} autoComplete="new-password" showRules />
          <FormError message={pwErr} />
          <FormOk message={pwMsg} />
          <button className="primary" disabled={!passwordOk(next) || (user.has_password && !current)}>Save password</button>
        </form>
      </section>

      <div className="eyebrow">Delete account</div>
      <section className="card danger">
        <form onSubmit={deleteAccount}>
          <p className="muted">This removes your account, jobs and subtitle files for good. Type <strong>{user.email}</strong> to confirm.</p>
          <div className="field"><input type="text" aria-label="Your email" value={confirmEmail} onChange={(e) => setConfirmEmail(e.target.value)} /></div>
          <FormError message={delErr} />
          <button className="danger-btn" disabled={confirmEmail.trim().toLowerCase() !== user.email}>Delete my account</button>
        </form>
      </section>
    </main>
  );
}

export default function AccountPage() {
  return <Suspense><AccountInner /></Suspense>;
}
