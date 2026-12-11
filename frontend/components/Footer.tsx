"use client";

import Link from "next/link";
import { useSession } from "@/lib/session";

function GitHubIcon() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="currentColor">
      <path d="M12 .5a11.5 11.5 0 0 0-3.6 22.4c.6.1.8-.2.8-.6v-2c-3.2.7-3.9-1.4-3.9-1.4-.5-1.3-1.3-1.7-1.3-1.7-1-.7.1-.7.1-.7 1.2.1 1.8 1.2 1.8 1.2 1 1.8 2.8 1.3 3.5 1 .1-.8.4-1.3.7-1.6-2.6-.3-5.3-1.3-5.3-5.7 0-1.3.5-2.3 1.2-3.1-.1-.3-.5-1.5.1-3.1 0 0 1-.3 3.2 1.2a11 11 0 0 1 5.8 0c2.2-1.5 3.2-1.2 3.2-1.2.6 1.6.2 2.8.1 3.1.8.8 1.2 1.8 1.2 3.1 0 4.4-2.7 5.4-5.3 5.7.4.4.8 1.1.8 2.2v3.2c0 .3.2.7.8.6A11.5 11.5 0 0 0 12 .5z" />
    </svg>
  );
}

export default function Footer() {
  const { config } = useSession();
  const author = config?.author;
  const name = author?.name || "Snow";
  const company = config?.company ?? { name: "designfly24.com", url: "https://designfly24.com" };

  return (
    <footer className="footer">
      <div className="footer-inner">
        <div>
          <div className="footer-brand">
            SubGen is a product of{" "}
            <a href={company.url} target="_blank" rel="noopener noreferrer">{company.name}</a>
          </div>
          <div className="footer-built">
            Built by {name}
            {author?.github && (
              <a className="footer-social" href={author.github} target="_blank" rel="noopener noreferrer"
                 aria-label={`GitHub of ${name}`} title="GitHub">
                <GitHubIcon />
              </a>
            )}
          </div>
        </div>
        <nav className="footer-links" aria-label="Footer">
          <Link href="/pricing">Pricing</Link>
          <Link href="/privacy">Privacy</Link>
          <Link href="/terms">Terms</Link>
          <span className="footer-copy">© {new Date().getFullYear()} {company.name}{config?.version ? ` · v${config.version}` : ""}</span>
        </nav>
      </div>
    </footer>
  );
}
