"use client";

import { useCallback, useEffect, useRef, useState } from "react";

type Job = {
  id: string;
  filename: string;
  engine: string;
  status: string;
  progress: number;
  duration: number;
  chunks_total: number;
  chunks_done: number;
  error: string | null;
  srt_ready: boolean;
};

const CUE_LINES = [
  "Drop in a movie. Get English subtitles back.",
  "Audio is transcribed minute by minute…",
  "…so the .srt grows while the film still plays.",
  "Save it next to the movie. VLC does the rest.",
];

function timecode(seconds: number): string {
  if (!seconds || seconds < 0) return "00:00:00";
  const s = Math.floor(seconds);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(Math.floor(s / 3600))}:${pad(Math.floor((s % 3600) / 60))}:${pad(s % 60)}`;
}

const STATUS_LABEL: Record<string, string> = {
  queued: "Queued",
  extracting_audio: "Extracting audio",
  transcribing: "Transcribing",
  done: "Done",
  failed: "Failed",
};

export default function Home() {
  const [files, setFiles] = useState<File[]>([]);
  const [srts, setSrts] = useState<{ key: string, size: number, modified_at: number }[]>([]);
  const [engine, setEngine] = useState("gemini");

  const ENGINE_KEY_LABEL: Record<string, string> = {
    gemini: "Gemini API key (free at aistudio.google.com)",
    whisper: "OpenAI API key (platform.openai.com)",
    claude: "Anthropic API key (console.anthropic.com — separate from Claude Pro)",
  };
  const [apiKey, setApiKey] = useState(() => {
    if (typeof window === "undefined") return "";
    return (
      process.env.NEXT_PUBLIC_GEMINI_API_KEY ||
      localStorage.getItem("subgen_api_key") ||
      ""
    );
  });
  const [chunkSeconds, setChunkSeconds] = useState(60);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [uploading, setUploading] = useState(false);
  const [formError, setFormError] = useState("");
  const [cueIndex, setCueIndex] = useState(0);
  const [dragOver, setDragOver] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const t = setInterval(() => setCueIndex((i) => (i + 1) % CUE_LINES.length), 3600);
    return () => clearInterval(t);
  }, []);

  const hasActiveJobs = jobs.some(
    (j) => j.status !== "done" && j.status !== "failed"
  );

  const refresh = useCallback(async () => {
    try {
      const res = await fetch("/api/jobs");
      if (res.ok) setJobs(await res.json());
      const srtRes = await fetch("/api/srts");
      if (srtRes.ok) setSrts(await srtRes.json());
    } catch {
      /* backend not up yet — keep polling */
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  useEffect(() => {
    if (!hasActiveJobs) return;
    const t = setInterval(refresh, 1500);
    return () => clearInterval(t);
  }, [hasActiveJobs, refresh]);

  async function submit() {
    if (files.length === 0) {
      setFormError("Choose a video file first.");
      return;
    }
    if (engine !== "mock" && !apiKey.trim()) {
      setFormError("Enter your API key for this engine, or switch to the demo engine.");
      return;
    }
    setFormError("");
    setUploading(true);
    const backendUrl = process.env.NEXT_PUBLIC_BACKEND_URL || "http://localhost:8000";
    try {
      const payloads = files.map(file => ({
        filename: file.name,
        engine,
        chunk_seconds: chunkSeconds,
        content_type: file.type || "application/octet-stream",
      }));
      
      const createRes = await fetch(`${backendUrl}/api/uploads`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payloads),
      });
      if (!createRes.ok) {
        const detail = (await createRes.json().catch(() => null))?.detail;
        throw new Error(detail || `Could not start upload (${createRes.status})`);
      }
      const results = await createRes.json();

      for (let i = 0; i < files.length; i++) {
        const file = files[i];
        const { id, upload_url, direct } = results[i];
        const target = direct ? upload_url : `${backendUrl}${upload_url}`;
        const contentType = file.type || "application/octet-stream";
        
        const putRes = await fetch(target, {
          method: "PUT",
          headers: direct ? { "Content-Type": contentType } : undefined,
          body: file,
        });
        if (!putRes.ok) throw new Error(`Upload failed for ${file.name} (${putRes.status})`);

        const startRes = await fetch(`${backendUrl}/api/jobs/${id}/start`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ api_key: apiKey.trim() || null }),
        });
        if (!startRes.ok) {
          const detail = (await startRes.json().catch(() => null))?.detail;
          throw new Error(detail || `Could not start job for ${file.name} (${startRes.status})`);
        }
      }

      setFiles([]);
      if (fileInput.current) fileInput.current.value = "";
      refresh();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setUploading(false);
    }
  }

  async function remove(id: string) {
    await fetch(`/api/jobs/${id}`, { method: "DELETE" });
    refresh();
  }

  async function retry(id: string, jobEngine: string) {
    const backendUrl = process.env.NEXT_PUBLIC_BACKEND_URL || "http://localhost:8000";
    const form = new FormData();
    form.append("engine", engine);
    if (apiKey.trim()) form.append("api_key", apiKey.trim());
    // Only resume from partial progress if the engine hasn't changed.
    if (engine !== jobEngine) form.append("force_restart", "1");
    await fetch(`${backendUrl}/api/jobs/${id}/retry`, { method: "POST", body: form });
    refresh();
  }

  return (
    <main>
      <header style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <div>
          <div className="wordmark">Sub<span>Gen</span></div>
          <div className="tag">English subtitles for any video, written as a standard .srt file.</div>
        </div>
        <a href={process.env.NEXT_PUBLIC_DONATE_URL || "https://ko-fi.com/"} target="_blank" rel="noopener noreferrer">
          <button className="primary" type="button" style={{ marginTop: '4px' }}>♥ Donate</button>
        </a>
      </header>

      <div className="screen" aria-hidden="true">
        <div className="picture">
          <div className="subtitle-line" key={cueIndex}>{CUE_LINES[cueIndex]}</div>
        </div>
        <div className="bar">
          <span>NO SUBTITLES FOUND</span>
          <span>SUBGEN.SRT ▸ LOADED</span>
        </div>
      </div>

      <div className="eyebrow">01 — Transcribe a video</div>
      <section className="card">
        <div
          className={`drop${dragOver ? " armed" : ""}`}
          role="button"
          tabIndex={0}
          onClick={() => fileInput.current?.click()}
          onKeyDown={(e) => e.key === "Enter" && fileInput.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(false);
            if (e.dataTransfer.files?.length) {
              setFiles(Array.from(e.dataTransfer.files));
            }
          }}
        >
          {files.length > 0 ? (
            <>
              <p>Ready to transcribe {files.length} file{files.length > 1 ? 's' : ''}</p>
              <div className="filename">
                {files.map(f => f.name).join(', ')}
              </div>
            </>
          ) : (
            <p>Drop movies here, or click to browse. MP4, MKV, AVI, MOV, audio files too.</p>
          )}
          <input
            ref={fileInput}
            type="file"
            hidden
            multiple
            accept="video/*,audio/*,.mkv,.ts"
            onChange={(e) => {
              if (e.target.files?.length) {
                setFiles(Array.from(e.target.files));
              }
            }}
          />
        </div>

        <div className="row2">
          <div className="field">
            <label htmlFor="engine">Engine</label>
            <select id="engine" value={engine} onChange={(e) => setEngine(e.target.value)}>
              <option value="gemini">Gemini Flash 2.5 (free API key)</option>
              <option value="whisper">OpenAI Whisper (OpenAI API key)</option>
              <option value="claude">Claude Sonnet (Anthropic API key)</option>
              <option value="mock">Demo engine (no key, placeholder text)</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="chunk">Chunk length (seconds)</label>
            <input
              id="chunk"
              type="number"
              min={10}
              max={300}
              value={chunkSeconds}
              onChange={(e) => setChunkSeconds(Number(e.target.value))}
            />
            <div className="hint">Audio is transcribed in chunks. 60 is a good default.</div>
          </div>
        </div>

        {engine !== "mock" && (
          <div className="field">
            <label htmlFor="key">{ENGINE_KEY_LABEL[engine]}</label>
            <input
              id="key"
              type="password"
              placeholder="API key…"
              value={apiKey}
              onChange={(e) => {
                setApiKey(e.target.value);
                localStorage.setItem("subgen_api_key", e.target.value);
              }}
            />
            <div className="hint">Sent only to your own backend, never stored on disk.</div>
          </div>
        )}

        <button className="primary" onClick={submit} disabled={uploading}>
          {uploading ? "Uploading…" : "Generate subtitles"}
        </button>
        {formError && <div className="notice" style={{ color: "var(--err)" }}>{formError}</div>}
      </section>

      <div className="eyebrow">02 — Jobs</div>
      <section className="card">
        {jobs.length === 0 && <div className="empty">No jobs yet. Transcriptions appear here with live progress.</div>}
        {jobs.map((job) => (
          <div className="job" key={job.id}>
            <div className="head">
              <div className="name">{job.filename}</div>
              <div className={`status ${job.status === "done" ? "done" : job.status === "failed" ? "failed" : ""}`}>
                {STATUS_LABEL[job.status] ?? job.status}
                {job.status === "transcribing" && ` · ${job.chunks_done}/${job.chunks_total}`}
              </div>
            </div>
            <div className="seek">
              <div className="track">
                <div className="fill" style={{ width: `${Math.round(job.progress * 100)}%` }} />
              </div>
              <div className="times">
                <span>{timecode(job.progress * job.duration)}</span>
                <span>{timecode(job.duration)}</span>
              </div>
            </div>
            {job.error && <div className="error">{job.error}</div>}
            <div className="actions">
              {job.srt_ready && (
                <a href={`/api/jobs/${job.id}/srt`} download>
                  <button className="ghost">
                    {job.status === "done" ? "Download .srt" : "Download partial .srt"}
                  </button>
                </a>
              )}
              {job.status === "failed" && (
                <button className="ghost" onClick={() => retry(job.id, job.engine)}>Retry</button>
              )}
              <button className="ghost" onClick={() => remove(job.id)}>Remove</button>
            </div>
          </div>
        ))}
      </section>

      <div className="eyebrow">03 — Available Subtitles</div>
      <section className="card">
        {srts.length === 0 && <div className="empty">No .srt files available in storage.</div>}
        {srts.map((srt) => (
          <div className="job" key={srt.key}>
            <div className="head">
              <div className="name">{srt.key.split('/').pop()}</div>
              <div className="status done">{(srt.size / 1024).toFixed(1)} KB</div>
            </div>
            <div className="actions">
              <a href={`/api/srts/download?key=${encodeURIComponent(srt.key)}`} download>
                <button className="ghost">Download .srt</button>
              </a>
            </div>
          </div>
        ))}
      </section>

      <div className="eyebrow">04 — Use it in VLC</div>
      <section className="card">
        <ol className="steps">
          <li>Download the <code>.srt</code> file when the job finishes — or grab the partial file while it&apos;s still transcribing.</li>
          <li>Save it in the same folder as the movie, with the same name: <code>Movie.mp4</code> → <code>Movie.srt</code>. VLC loads it automatically when you open the video.</li>
          <li>Already playing? Drag the <code>.srt</code> onto the VLC window, or use <code>Subtitle → Add Subtitle File</code>. Works in MPV, PotPlayer, and most players too.</li>
        </ol>
      </section>
    </main>
  );
}
