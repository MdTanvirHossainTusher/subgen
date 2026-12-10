"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { FormError, FormOk } from "@/components/AuthBits";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";

function Verify() {
  const token = useSearchParams().get("token") ?? "";
  const { refresh } = useSession();
  const [state, setState] = useState<"working" | "ok" | "error">("working");
  const [error, setError] = useState("");
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return; // React dev mode runs effects twice; a token works once.
    started.current = true;
    if (!token) { setState("error"); setError("This confirmation link is incomplete."); return; }
    api("/api/auth/verify-email", { method: "POST", json: { token } })
      .then(async () => { setState("ok"); await refresh(); })
      .catch((e) => { setState("error"); setError(e instanceof Error ? e.message : "Confirmation failed."); });
  }, [token, refresh]);

  return (
    <main className="narrow">
      <h1 className="page-title">Confirm your email</h1>
      <section className="card">
        {state === "working" && <p className="muted">Confirming…</p>}
        {state === "ok" && <><FormOk message="Your email is confirmed. You're ready to generate subtitles." />
          <p><Link href="/">Go to SubGen →</Link></p></>}
        {state === "error" && <><FormError message={error} />
          <p className="muted">Signed in? You can send a new link from <Link href="/account">your account</Link>.</p></>}
      </section>
    </main>
  );
}

export default function VerifyEmailPage() {
  return <Suspense><Verify /></Suspense>;
}
