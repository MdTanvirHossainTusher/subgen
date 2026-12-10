"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { FormError, FormOk } from "@/components/AuthBits";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";

type Pricing = {
  pro_price_label: string;
  stripe_payment_link: string;
  pro_monthly_minutes: number;
  free_max_active_jobs: number;
  pro_max_active_jobs: number;
};
type PricingView = { values: Pricing; defaults: Pricing; overridden: (keyof Pricing)[] };
type Stats = { users: number; pro_users: number; jobs_30d: number; hosted_minutes_30d: number };

const FIELDS: { key: keyof Pricing; label: string; hint: string; type: "text" | "number"; min?: number; max?: number }[] = [
  { key: "pro_price_label", label: "Pro price (shown on Pricing)", hint: "e.g. 9 USD / month. Change the real price in Stripe too.", type: "text" },
  { key: "stripe_payment_link", label: "Stripe Payment Link", hint: "https://buy.stripe.com/… — empty turns payments off.", type: "text" },
  { key: "pro_monthly_minutes", label: "Pro minutes per month", hint: "Hosted-model audio minutes each Pro user gets.", type: "number", min: 0, max: 100000 },
  { key: "free_max_active_jobs", label: "Free: videos in progress at once", hint: "1–100", type: "number", min: 1, max: 100 },
  { key: "pro_max_active_jobs", label: "Pro: videos in progress at once", hint: "1–100", type: "number", min: 1, max: 100 },
];

export default function AdminPage() {
  const { user, loading, refresh } = useSession();
  const router = useRouter();
  const [view, setView] = useState<PricingView | null>(null);
  const [form, setForm] = useState<Pricing | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState("");
  const [ok, setOk] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (loading) return;
    if (!user) router.replace("/login");
    else if (!user.is_admin) router.replace("/");
  }, [loading, user, router]);

  const load = useCallback(async () => {
    try {
      const [p, s] = await Promise.all([api<PricingView>("/api/admin/pricing"), api<Stats>("/api/admin/stats")]);
      setView(p); setForm(p.values); setStats(s);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load the settings."); }
  }, []);
  useEffect(() => { if (user?.is_admin) load(); }, [user?.is_admin, load]);

  if (!user?.is_admin || !form || !view) {
    return <main className="narrow"><FormError message={error} /><div className="empty">Loading…</div></main>;
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!form || !view) return;
    setError(""); setOk(""); setSaving(true);
    const changes: Partial<Pricing> = {};
    for (const f of FIELDS) if (form[f.key] !== view.values[f.key]) (changes as Record<string, unknown>)[f.key] = form[f.key];
    try {
      if (!Object.keys(changes).length) { setOk("Nothing changed."); return; }
      const next = await api<PricingView>("/api/admin/pricing", { method: "PUT", json: changes });
      setView(next); setForm(next.values); setOk("Saved. The new prices and limits apply right away.");
      await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not save."); }
    finally { setSaving(false); }
  }

  async function reset(key: keyof Pricing) {
    setError(""); setOk("");
    try {
      const next = await api<PricingView>("/api/admin/pricing", { method: "PUT", json: { [key]: null } });
      setView(next); setForm(next.values); setOk("Reset to the server default.");
      await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not reset."); }
  }

  return (
    <main className="narrow">
      <h1 className="page-title">Admin</h1>

      {stats && (
        <>
          <div className="eyebrow">Last 30 days</div>
          <section className="card">
            <div className="kv"><span>Users</span><span>{stats.users}</span></div>
            <div className="kv"><span>Pro subscribers</span><span>{stats.pro_users}</span></div>
            <div className="kv"><span>Videos submitted</span><span>{stats.jobs_30d}</span></div>
            <div className="kv"><span>Hosted-model minutes</span><span>{stats.hosted_minutes_30d}</span></div>
          </section>
        </>
      )}

      <div className="eyebrow">Plans and prices</div>
      <form className="card" onSubmit={save}>
        {FIELDS.map((f) => (
          <div className="field" key={f.key}>
            <label htmlFor={f.key}>
              {f.label}
              {view.overridden.includes(f.key) && (
                <> · <button type="button" className="linklike" onClick={() => reset(f.key)}>reset to default ({String(view.defaults[f.key]) || "empty"})</button></>
              )}
            </label>
            <input id={f.key} type={f.type} min={f.min} max={f.max} value={String(form[f.key])}
                   onChange={(e) => setForm({ ...form, [f.key]: f.type === "number" ? Number(e.target.value) : e.target.value })} />
            <div className="hint">{f.hint}</div>
          </div>
        ))}
        <FormError message={error} />
        <FormOk message={ok} />
        <button className="primary" type="submit" disabled={saving}>{saving ? "Saving…" : "Save"}</button>
      </form>
    </main>
  );
}
