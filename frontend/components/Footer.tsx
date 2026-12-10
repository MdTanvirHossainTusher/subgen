"use client";

import Link from "next/link";
import { useSession } from "@/lib/session";

function Icon({ name }: { name: "linkedin" | "github" | "website" }) {
  const paths = {
    linkedin: "M4.98 3.5a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5zM3 9h4v12H3zM9 9h3.8v1.7h.1c.5-1 1.8-2 3.8-2 4 0 4.8 2.6 4.8 6V21h-4v-5.6c0-1.3 0-3-1.9-3s-2.1 1.4-2.1 2.9V21H9z",
    github: "M12 .5a11.5 11.5 0 0 0-3.6 22.4c.6.1.8-.2.8-.6v-2c-3.2.7-3.9-1.4-3.9-1.4-.5-1.3-1.3-1.7-1.3-1.7-1-.7.1-.7.1-.7 1.2.1 1.8 1.2 1.8 1.2 1 1.8 2.8 1.3 3.5 1 .1-.8.4-1.3.7-1.6-2.6-.3-5.3-1.3-5.3-5.7 0-1.3.5-2.3 1.2-3.1-.1-.3-.5-1.5.1-3.1 0 0 1-.3 3.2 1.2a11 11 0 0 1 5.8 0c2.2-1.5 3.2-1.2 3.2-1.2.6 1.6.2 2.8.1 3.1.8.8 1.2 1.8 1.2 3.1 0 4.4-2.7 5.4-5.3 5.7.4.4.8 1.1.8 2.2v3.2c0 .3.2.7.8.6A11.5 11.5 0 0 0 12 .5z",
    website: "M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm6.9 6h-3a15.7 15.7 0 0 0-1.4-3.6A8 8 0 0 1 18.9 8zM12 4a13.6 13.6 0 0 1 1.9 4h-3.8A13.6 13.6 0 0 1 12 4zM4.3 14a8.2 8.2 0 0 1 0-4h3.4a16.5 16.5 0 0 0 0 4zm.8 2h3a15.7 15.7 0 0 0 1.4 3.6A8 8 0 0 1 5.1 16zm3-8h-3a8 8 0 0 1 4.4-3.6A15.7 15.7 0 0 0 8.1 8zM12 20a13.6 13.6 0 0 1-1.9-4h3.8A13.6 13.6 0 0 1 12 20zm2.3-6H9.7a14.7 14.7 0 0 1 0-4h4.6a14.7 14.7 0 0 1 0 4zm.2 5.6a15.7 15.7 0 0 0 1.4-3.6h3a8 8 0 0 1-4.4 3.6zm1.8-5.6a16.5 16.5 0 0 0 0-4h3.4a8.2 8.2 0 0 1 0 4z",
  };
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="currentColor">
      <path d={paths[name]} />
    </svg>
  );
}

export default function Footer() {
  const { config } = useSession();
  const author = config?.author;
  const company = config?.company ?? { name: "designfly24.com", url: "https://designfly24.com" };
  const links = [
    { name: "linkedin" as const, label: "LinkedIn", url: author?.linkedin },
    { name: "github" as const, label: "GitHub", url: author?.github },
    { name: "website" as const, label: "Website", url: author?.website },
  ].filter((l) => l.url);

  return (
    <footer className="footer">
      <div className="footer-inner">
        <div>
          <div className="footer-brand">
            SubGen is a product of{" "}
            <a href={company.url} target="_blank" rel="noopener noreferrer">{company.name}</a>
          </div>
          <div className="footer-built">
            Built by {author?.name || "Snow"}
            {links.length > 0 && (
              <span className="footer-social">
                {links.map((l) => (
                  <a key={l.name} href={l.url} target="_blank" rel="noopener noreferrer" aria-label={`${l.label} of ${author?.name || "Snow"}`} title={l.label}>
                    <Icon name={l.name} />
                  </a>
                ))}
              </span>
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
