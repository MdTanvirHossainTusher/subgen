"use client";

import { useState } from "react";
import { PASSWORD_RULES } from "@/lib/password";
import { useSession } from "@/lib/session";

export function PasswordField({ id, label, value, onChange, showRules, autoComplete }: {
  id: string; label: string; value: string; onChange: (v: string) => void;
  showRules?: boolean; autoComplete: string;
}) {
  const [visible, setVisible] = useState(false);
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="password-wrap">
        <input id={id} type={visible ? "text" : "password"} value={value} autoComplete={autoComplete}
               onChange={(e) => onChange(e.target.value)} required maxLength={128}
               aria-describedby={showRules ? `${id}-rules` : undefined} />
        <button type="button" className="reveal" onClick={() => setVisible((v) => !v)}
                aria-label={visible ? "Hide password" : "Show password"}>
          {visible ? "Hide" : "Show"}
        </button>
      </div>
      {showRules && (
        <ul className="rules" id={`${id}-rules`} aria-live="polite">
          {PASSWORD_RULES.map((r) => {
            const ok = r.test(value);
            return <li key={r.label} className={ok ? "ok" : ""}><span aria-hidden="true">{ok ? "✓" : "○"}</span> {r.label}</li>;
          })}
        </ul>
      )}
    </div>
  );
}

const PROVIDER_LABEL: Record<string, string> = { google: "Google", github: "GitHub" };

function ProviderIcon({ name }: { name: string }) {
  if (name === "google") {
    return (
      <svg viewBox="0 0 48 48" width="18" height="18" aria-hidden="true">
        <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3 0 5.8 1.1 7.9 3l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z"/>
        <path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3 0 5.8 1.1 7.9 3l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z"/>
        <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2A11.9 11.9 0 0 1 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z"/>
        <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3a12 12 0 0 1-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z"/>
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="currentColor">
      <path d="M12 .5a11.5 11.5 0 0 0-3.6 22.4c.6.1.8-.2.8-.6v-2c-3.2.7-3.9-1.4-3.9-1.4-.5-1.3-1.3-1.7-1.3-1.7-1-.7.1-.7.1-.7 1.2.1 1.8 1.2 1.8 1.2 1 1.8 2.8 1.3 3.5 1 .1-.8.4-1.3.7-1.6-2.6-.3-5.3-1.3-5.3-5.7 0-1.3.5-2.3 1.2-3.1-.1-.3-.5-1.5.1-3.1 0 0 1-.3 3.2 1.2a11 11 0 0 1 5.8 0c2.2-1.5 3.2-1.2 3.2-1.2.6 1.6.2 2.8.1 3.1.8.8 1.2 1.8 1.2 3.1 0 4.4-2.7 5.4-5.3 5.7.4.4.8 1.1.8 2.2v3.2c0 .3.2.7.8.6A11.5 11.5 0 0 0 12 .5z"/>
    </svg>
  );
}

export function SocialButtons() {
  const { config } = useSession();
  const providers = config?.oauth_providers ?? [];
  if (!providers.length) return null;
  return (
    <>
      <div className="social">
        {providers.map((p) => (
          // A full page navigation: the server redirects to the provider and back.
          <a key={p} className="social-btn" href={`/api/auth/oauth/${p}/start`}>
            <ProviderIcon name={p} /> Continue with {PROVIDER_LABEL[p] ?? p}
          </a>
        ))}
      </div>
      <div className="or"><span>or with email</span></div>
    </>
  );
}

export function FormError({ message }: { message: string }) {
  if (!message) return null;
  return <div className="form-error" role="alert">{message}</div>;
}

export function FormOk({ message }: { message: string }) {
  if (!message) return null;
  return <div className="form-ok" role="status">{message}</div>;
}
