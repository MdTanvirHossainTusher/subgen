"use client";

import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";

export default function PricingPage() {
  const { user, config } = useSession();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function upgrade() {
    setBusy(true);
    setError("");
    try {
      const { url } = await api<{ url: string }>("/api/billing/checkout", { method: "POST" });
      window.location.href = url;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not open checkout.");
      setBusy(false);
    }
  }

  const isPro = user?.plan === "pro";
  return (
    <main>
      <h1 className="page-title">Pricing</h1>
      <p className="muted center">Free forever with your own API key. Pro when you&apos;d rather not deal with keys.</p>
      <div className="plans">
        <section className="card plan">
          <h2>Free</h2>
          <div className="price">$0</div>
          <ul>
            <li>Use your own Gemini or OpenAI API key</li>
            <li>Every model in the list, including the newest</li>
            <li>{config?.free_max_active_jobs ?? 3} videos in progress at a time</li>
            <li>Partial .srt downloads while long films run</li>
          </ul>
          {!user ? <Link className="btn-ghost block" href="/signup">Create free account</Link>
            : !isPro ? <div className="current">Your current plan</div> : null}
        </section>
        <section className="card plan featured">
          <h2>Pro</h2>
          <div className="price">{config?.pro_price_label ?? "—"}</div>
          <ul>
            <li>No API key needed: pick from our hosted models</li>
            <li>{config?.pro_monthly_minutes ?? 1200} minutes of audio per month</li>
            <li>{config?.pro_max_active_jobs ?? 10} videos in progress at a time</li>
            <li>Your own key still works for anything beyond that</li>
            <li>Cancel any time from your account</li>
          </ul>
          {isPro ? <div className="current">You&apos;re on Pro — thank you!</div>
            : !config?.billing_enabled ? <div className="current">Coming soon</div>
            : !user ? <Link className="btn-primary block" href="/signup">Sign up to subscribe</Link>
            : <button className="primary" onClick={upgrade} disabled={busy}>{busy ? "Opening checkout…" : "Upgrade to Pro"}</button>}
          {error && <div className="form-error" role="alert">{error}</div>}
          <p className="fine">Secure payment by Stripe. Prices include no hidden fees; taxes may apply.</p>
        </section>
      </div>
    </main>
  );
}
