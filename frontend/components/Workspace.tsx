"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, type Job, type ModelInfo, uploadWithProgress } from "@/lib/api";
import { useSession } from "@/lib/session";

const STATUS_LABEL: Record<string, string> = {
  queued: "Queued",
  extracting_audio: "Extracting audio",
  transcribing: "Transcribing",
  done: "Done",
  failed: "Failed",
  canceled: "Canceled",
};
const ACTIVE = new Set(["queued", "extracting_audio", "transcribing"]);
const PARALLEL_UPLOADS = 3;
const KEY_STORE = "subgen_api_keys";

type Pending = { key: string; file: File; progress: number; error: string; done: boolean };

function timecode(seconds: number): string {
  if (!seconds || seconds < 0) return "00:00:00";
  const s = Math.floor(seconds);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(Math.floor(s / 3600))}:${pad(Math.floor((s % 3600) / 60))}:${pad(s % 60)}`;
}

function size(bytes: number): string {
  if (bytes >= 1 << 30) return `${(bytes / (1 << 30)).toFixed(1)} GB`;
  return `${Math.max(0.1, bytes / (1 << 20)).toFixed(1)} MB`;
}

function loadKeys(): Record<string, string> {
  try { return JSON.parse(sessionStorage.getItem(KEY_STORE) || "{}"); } catch { return {}; }
}

export default function Workspace() {
  const { user, config, refresh } = useSession();
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [canHosted, setCanHosted] = useState(false);
  const [mode, setMode] = useState<"own_key" | "hosted">("own_key");
  const [modelId, setModelId] = useState("");
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [chunkSeconds, setChunkSeconds] = useState(60);
  const [pending, setPending] = useState<Pending[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [uploading, setUploading] = useState(false);
  const [formError, setFormError] = useState("");
  const [notice, setNotice] = useState("");
  const [dragOver, setDragOver] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => { setKeys(loadKeys()); }, []);

  useEffect(() => {
    api<{ models: ModelInfo[]; can_use_hosted: boolean; default_hosted_model: string }>("/api/models")
      .then((data) => {
        setModels(data.models);
        setCanHosted(data.can_use_hosted);
        const anyHosted = data.models.some((m) => m.hosted && m.hosted_available);
        if (data.can_use_hosted && anyHosted) {
          setMode("hosted");
          const hosted = data.models.filter((m) => m.hosted && m.hosted_available);
          setModelId((hosted.find((m) => m.id === data.default_hosted_model) ?? hosted[0])?.id ?? "");
        } else {
          setModelId(data.models.find((m) => m.byok)?.id ?? "");
        }
      })
      .catch(() => setFormError("Could not load the model list. Refresh the page."));
  }, [user?.plan]);

  const choices = useMemo(
    () => models.filter((m) => (mode === "hosted" ? m.hosted && m.hosted_available : m.byok)),
    [models, mode],
  );
  const model = models.find((m) => m.id === modelId);
  const needsKey = mode === "own_key" && model && model.engine !== "mock";
  const apiKey = model ? keys[model.provider] ?? "" : "";

  useEffect(() => {
    if (choices.length && !choices.some((m) => m.id === modelId)) setModelId(choices[0].id);
  }, [choices, modelId]);

  const refreshJobs = useCallback(async () => {
    try { setJobs(await api<Job[]>("/api/jobs")); } catch { /* keep polling */ }
  }, []);

  const hasActive = jobs.some((j) => ACTIVE.has(j.status));
  useEffect(() => { refreshJobs(); }, [refreshJobs]);
  useEffect(() => {
    if (!hasActive) return;
    const t = setInterval(refreshJobs, 2000);
    return () => clearInterval(t);
  }, [hasActive, refreshJobs]);
  useEffect(() => { if (!hasActive) refresh(); }, [hasActive, refresh]); // minutes used

  function addFiles(list: FileList | File[]) {
    const max = (config?.max_upload_mb ?? 4096) * 1024 * 1024;
    const next: Pending[] = [];
    for (const file of Array.from(list)) {
      const tooBig = file.size > max;
      next.push({ key: `${file.name}-${file.size}-${file.lastModified}-${Math.random()}`, file, progress: 0,
                  error: tooBig ? `Larger than ${config?.max_upload_mb} MB` : "", done: false });
    }
    setPending((p) => [...p.filter((x) => !x.done), ...next]);
    setFormError("");
  }

  function setKey(value: string) {
    if (!model) return;
    const next = { ...keys, [model.provider]: value };
    setKeys(next);
    sessionStorage.setItem(KEY_STORE, JSON.stringify(next));
  }

  async function submit() {
    const queue = pending.filter((p) => !p.done && !p.error);
    if (!queue.length) { setFormError("Choose one or more videos first."); return; }
    if (!model) { setFormError("Choose a model."); return; }
    if (needsKey && !apiKey.trim()) { setFormError(`Paste your ${model.key_help || "API key"}.`); return; }
    const limit = user?.max_active_jobs ?? 3;
    const active = jobs.filter((j) => ACTIVE.has(j.status)).length;
    if (active + queue.length > limit) {
      setFormError(`You can have ${limit} videos in progress at a time (${active} running). Remove some files or wait.`);
      return;
    }
    setFormError("");
    setNotice("");
    setUploading(true);
    let next = 0;
    let failures = 0;
    const update = (key: string, patch: Partial<Pending>) =>
      setPending((list) => list.map((p) => (p.key === key ? { ...p, ...patch } : p)));

    async function lane() {
      while (next < queue.length) {
        const item = queue[next++];
        const form = new FormData();
        form.append("files", item.file);
        form.append("model", model!.id);
        form.append("mode", mode);
        form.append("chunk_seconds", String(chunkSeconds));
        if (needsKey) form.append("api_key", apiKey.trim());
        try {
          await uploadWithProgress<Job[]>("/api/jobs", form, (f) => update(item.key, { progress: f }));
          update(item.key, { progress: 1, done: true });
          refreshJobs();
        } catch (e) {
          failures++;
          update(item.key, { error: e instanceof Error ? e.message : "Upload failed" });
          if (e instanceof ApiError && (e.status === 401 || e.status === 403)) await refresh();
        }
      }
    }
    await Promise.all(Array.from({ length: Math.min(PARALLEL_UPLOADS, queue.length) }, lane));
    setUploading(false);
    setPending((list) => list.filter((p) => !p.done));
    if (fileInput.current) fileInput.current.value = "";
    if (!failures) setNotice(`${queue.length} video${queue.length > 1 ? "s" : ""} queued. Subtitles appear below as they're written.`);
  }

  async function act(path: string, init: RequestInit & { json?: unknown } = {}) {
    try { await api(path, init); } catch (e) { setFormError(e instanceof Error ? e.message : "Failed."); }
    refreshJobs();
  }

  function retry(job: Job) {
    const retryModel = models.find((m) => m.id === job.model);
    const body: Record<string, string> = {};
    if (!job.hosted && retryModel && retryModel.engine !== "mock") {
      const key = keys[retryModel.provider];
      if (!key) { setFormError(`To retry, paste your ${retryModel.key_help || "API key"} above first.`); return; }
      body.api_key = key;
    }
    act(`/api/jobs/${job.id}/retry`, { method: "POST", json: body });
  }

  const verified = user?.email_verified || !config?.require_email_verification;
  const minutesLeft = user ? Math.max(0, user.minutes_quota - user.minutes_used) : 0;

  return (
    <>
      <div className="eyebrow">01 — Transcribe videos</div>
      {!verified && <VerifyBanner />}
      <section className="card">
        <div
          className={`drop${dragOver ? " armed" : ""}`}
          role="button" tabIndex={0}
          aria-label="Choose videos to transcribe"
          onClick={() => fileInput.current?.click()}
          onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && fileInput.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => { e.preventDefault(); setDragOver(false); if (e.dataTransfer.files?.length) addFiles(e.dataTransfer.files); }}
        >
          <p><strong>Drop movies here</strong>, or click to browse. Add as many as you like — they run in parallel.</p>
          <p className="drop-sub">MP4, MKV, AVI, MOV, WebM, audio files too · up to {config?.max_upload_mb ?? 4096} MB each</p>
          <input ref={fileInput} type="file" hidden multiple accept="video/*,audio/*,.mkv,.ts,.mts,.m2ts"
                 onChange={(e) => e.target.files?.length && addFiles(e.target.files)} />
        </div>

        {pending.length > 0 && (
          <ul className="queue">
            {pending.map((p) => (
              <li key={p.key} className={p.error ? "bad" : ""}>
                <span className="qname">{p.file.name}</span>
                <span className="qsize">{size(p.file.size)}</span>
                {p.error ? <span className="qerr">{p.error}</span>
                  : uploading || p.progress > 0 ? <span className="qbar"><span style={{ width: `${Math.round(p.progress * 100)}%` }} /></span>
                  : <button type="button" className="linklike" onClick={() => setPending((l) => l.filter((x) => x.key !== p.key))} aria-label={`Remove ${p.file.name}`}>Remove</button>}
              </li>
            ))}
          </ul>
        )}

        <div className="mode-switch" role="radiogroup" aria-label="How to run the model">
          <button type="button" role="radio" aria-checked={mode === "own_key"} className={mode === "own_key" ? "on" : ""}
                  onClick={() => setMode("own_key")}>Use my own API key</button>
          <button type="button" role="radio" aria-checked={mode === "hosted"} className={mode === "hosted" ? "on" : ""}
                  onClick={() => setMode("hosted")} disabled={!canHosted}
                  title={canHosted ? "" : "Part of SubGen Pro"}>
            Use SubGen models {!canHosted && <span className="pro-badge">Pro</span>}
          </button>
        </div>
        {!canHosted && (
          <div className="hint">
            {config?.billing_enabled
              ? <>No API key? <Link href="/pricing">SubGen Pro</Link> runs our hosted models for you.</>
              : <>Paste a key from your own Gemini or OpenAI account. Google offers a free tier.</>}
          </div>
        )}
        {mode === "hosted" && user?.plan === "pro" && (choices.length
          ? <div className="hint">{minutesLeft.toFixed(0)} of {user.minutes_quota} Pro minutes left this month.</div>
          : <div className="banner">Hosted models are not available right now. Use your own API key meanwhile.</div>)}

        <div className="row2">
          <div className="field">
            <label htmlFor="model">Model</label>
            <select id="model" value={modelId} onChange={(e) => setModelId(e.target.value)} disabled={!choices.length}>
              {choices.map((m) => <option key={m.id} value={m.id}>{m.label}{m.deprecated ? " (retiring)" : ""}</option>)}
            </select>
            {model && <div className="hint">{model.description}</div>}
          </div>
          <div className="field">
            <label htmlFor="chunk">Chunk length (seconds)</label>
            <input id="chunk" type="number" min={10} max={300} step={10} value={chunkSeconds}
                   onChange={(e) => setChunkSeconds(Math.min(300, Math.max(10, Number(e.target.value) || 60)))} />
            <div className="hint">Audio is sent in pieces; 60 is a good default.</div>
          </div>
        </div>

        {needsKey && (
          <div className="field">
            <label htmlFor="key">{model?.key_help || "API key"}</label>
            <input id="key" type="password" autoComplete="off" spellCheck={false} placeholder="Paste your key…"
                   value={apiKey} onChange={(e) => setKey(e.target.value)} />
            <div className="hint">Kept in this browser tab only. Sent encrypted with your jobs and erased when they finish.</div>
          </div>
        )}

        <button className="primary" onClick={submit} disabled={uploading || !verified || !modelId || !choices.length || !pending.some((p) => !p.done && !p.error)}>
          {uploading ? "Uploading…" : `Generate subtitles${pending.length > 1 ? ` for ${pending.filter((p) => !p.error).length} videos` : ""}`}
        </button>
        {formError && <div className="form-error" role="alert">{formError}</div>}
        {notice && <div className="form-ok" role="status">{notice}</div>}
      </section>

      <div className="eyebrow">02 — Your subtitles</div>
      <section className="card jobs">
        {jobs.length === 0 && <div className="empty">No videos yet. Jobs appear here with live progress.</div>}
        {jobs.map((job) => (
          <div className="job" key={job.id}>
            <div className="head">
              <div className="name">{job.filename}</div>
              <div className={`status ${job.status === "done" ? "done" : job.status === "failed" ? "failed" : ""}`}>
                {STATUS_LABEL[job.status] ?? job.status}
                {job.status === "transcribing" && ` · ${Math.round(job.progress * job.chunks_total)}/${job.chunks_total}`}
              </div>
            </div>
            <div className="meta">{models.find((m) => m.id === job.model)?.label ?? job.model}{job.hosted ? " · SubGen Pro" : " · your key"}</div>
            <div className="seek">
              <div className="track" role="progressbar" aria-valuemin={0} aria-valuemax={100}
                   aria-valuenow={Math.round(job.progress * 100)} aria-label={`${job.filename} progress`}>
                <div className="fill" style={{ width: `${Math.round(job.progress * 100)}%` }} />
              </div>
              <div className="times">
                <span>{timecode(job.progress * job.duration)}</span>
                <span>{timecode(job.duration)}</span>
              </div>
            </div>
            {job.error && job.status !== "canceled" && <div className={job.status === "failed" ? "error" : "warn"}>{job.error}</div>}
            <div className="actions">
              {job.srt_ready && (
                <a className="btn-ghost" href={`/api/jobs/${job.id}/srt`} download>
                  {job.status === "done" ? "Download .srt" : "Download partial .srt"}
                </a>
              )}
              {ACTIVE.has(job.status) && <button className="ghost" onClick={() => act(`/api/jobs/${job.id}/cancel`, { method: "POST" })}>Cancel</button>}
              {job.can_retry && <button className="ghost" onClick={() => retry(job)}>Retry</button>}
              {!ACTIVE.has(job.status) && <button className="ghost" onClick={() => act(`/api/jobs/${job.id}`, { method: "DELETE" })}>Remove</button>}
            </div>
          </div>
        ))}
      </section>

      <div className="eyebrow">03 — Use it in VLC</div>
      <section className="card">
        <ol className="steps">
          <li>Download the <code>.srt</code> when the job finishes — or grab the partial file while it&apos;s still running.</li>
          <li>Save it next to the movie with the same name: <code>Movie.mp4</code> → <code>Movie.srt</code>. VLC loads it automatically.</li>
          <li>Already playing? Drag the <code>.srt</code> onto VLC, or use <code>Subtitle → Add Subtitle File</code>. Works in MPV, PotPlayer and most players.</li>
        </ol>
      </section>
    </>
  );
}

function VerifyBanner() {
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");
  return (
    <div className="banner" role="status">
      Confirm your email to start — we sent you a link.{" "}
      {sent ? <strong>New link sent.</strong> : (
        <button type="button" className="linklike" onClick={() =>
          api("/api/auth/resend-verification", { method: "POST" }).then(() => setSent(true))
            .catch((e) => setError(e instanceof Error ? e.message : "Failed"))}>
          Send it again
        </button>
      )}
      {error && <span className="qerr"> {error}</span>}
    </div>
  );
}
