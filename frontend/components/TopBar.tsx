"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useSession } from "@/lib/session";

export default function TopBar() {
  const { user, config, logout, loading } = useSession();
  const router = useRouter();
  const donate = config?.donate_url;

  return (
    <header className="topbar">
      <div className="topbar-inner">
        <Link href="/" className="wordmark" aria-label="SubGen home">Sub<span>Gen</span></Link>
        <nav className="topnav" aria-label="Main">
          <Link href="/pricing">Pricing</Link>
          {!loading && user?.is_admin && <Link href="/admin">Admin</Link>}
          {!loading && user && <Link href="/account">Account</Link>}
          {!loading && !user && <Link href="/login">Sign in</Link>}
          {!loading && !user && <Link href="/signup" className="nav-cta">Sign up</Link>}
          {!loading && user && (
            <button type="button" className="linklike" onClick={async () => { await logout(); router.push("/"); }}>
              Sign out
            </button>
          )}
          {donate && (
            <a className="donate" href={donate} target="_blank" rel="noopener noreferrer">
              <span aria-hidden="true">♥</span> Donate
            </a>
          )}
        </nav>
      </div>
    </header>
  );
}
