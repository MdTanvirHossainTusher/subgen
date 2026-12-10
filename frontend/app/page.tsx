"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import Workspace from "@/components/Workspace";
import { useSession } from "@/lib/session";

const CUE_LINES = [
  "Drop in a movie. Get English subtitles back.",
  "Ten films at once? Queue them all.",
  "Audio is transcribed minute by minute…",
  "…so the .srt grows while the film still plays.",
  "Save it next to the movie. VLC does the rest.",
];

function Screen() {
  const [cue, setCue] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setCue((i) => (i + 1) % CUE_LINES.length), 3600);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="screen" aria-hidden="true">
      <div className="picture"><div className="subtitle-line" key={cue}>{CUE_LINES[cue]}</div></div>
      <div className="bar"><span>NO SUBTITLES FOUND</span><span>SUBGEN.SRT ▸ LOADED</span></div>
    </div>
  );
}

function Landing() {
  const { config } = useSession();
  return (
    <>
      <section className="hero">
        <h1>English subtitles for any video.</h1>
        <p className="lead">Upload movies, lectures or interviews and get a standard <code>.srt</code> file for VLC,
          MPV or any player. Run many videos at once, download partial subtitles while long films are still processing.</p>
        <div className="hero-cta">
          <Link className="btn-primary" href="/signup">Start free</Link>
          <Link className="btn-ghost" href="/pricing">See pricing</Link>
        </div>
      </section>
      <Screen />
      <div className="features">
        <div className="feature"><h3>Bring your own key — free</h3>
          <p>Paste a Gemini or OpenAI key and pay the provider directly. Google&apos;s free tier covers most films.</p></div>
        <div className="feature"><h3>Or let us run it</h3>
          <p>SubGen Pro{config?.billing_enabled ? ` (${config.pro_price_label})` : ""} gives you the latest hosted models — no key, no setup.</p></div>
        <div className="feature"><h3>Many videos at once</h3>
          <p>Drop a whole season. Uploads run in parallel and every job shows its own live progress.</p></div>
        <div className="feature"><h3>Private by design</h3>
          <p>Your videos are deleted as soon as the subtitles exist. Your API key is encrypted and erased after use.</p></div>
      </div>
    </>
  );
}

export default function Home() {
  const { user, loading } = useSession();
  return (
    <main>
      {loading ? <div className="empty">Loading…</div> : user ? <><Screen /><Workspace /></> : <Landing />}
    </main>
  );
}
