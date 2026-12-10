import Link from "next/link";

export default function NotFound() {
  return (
    <main className="narrow center">
      <h1 className="page-title">Page not found</h1>
      <p className="muted">That page doesn&apos;t exist. <Link href="/">Back to SubGen</Link></p>
    </main>
  );
}
