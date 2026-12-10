# SubGen — English subtitles for any video

Drop in movies that have no subtitles and SubGen writes a standard `.srt` for each one, for VLC,
MPV, PotPlayer or any other player. Many videos run at once, and the `.srt` grows while a long film is
still being transcribed, so a partial file can be downloaded at any time.

A product of [designfly24.com](https://designfly24.com), built by Snow.

## Features

- **Accounts:** email + strong password (10+ characters with lower, upper, digit and symbol; Argon2),
  email confirmation, password reset, and sign-in with **Google** or **GitHub**.
- **Free plan, your key:** paste your own Gemini or OpenAI key (encrypted at rest, erased when the job ends).
- **Pro plan, our models:** a Stripe Payment Link subscription unlocks the hosted models (latest
  Gemini models, Whisper) with a monthly minutes quota; users manage billing in the Stripe portal.
- **Many videos at once:** parallel uploads with progress, a PostgreSQL job queue
  (`FOR UPDATE SKIP LOCKED`), several jobs per worker, chunks of one job transcribed in parallel,
  crash recovery with leases and resume, retries with backoff, cancel and retry.
- **Admin page:** the account from `ADMIN_EMAIL` / `ADMIN_PASSWORD` (set in `.env`, never committed)
  changes the Pro price, payment link, minutes and job limits at run time; other users get 403.
- **Storage policy:** videos are deleted as soon as their subtitles exist; `.srt` files are kept until
  the user deletes them.
- **Reliable email:** a transactional outbox delivers verification, reset and billing emails.

## How it works

```
browser ──► Caddy ──/api/*──► api (FastAPI) ──► PostgreSQL ◄── worker(s)
                └── /* ────► web (Next.js)       jobs = queue      │
                                                 outbox = emails   ▼
                                       ffmpeg → 16 kHz audio → chunks → Gemini / OpenAI
                                       → timestamped segments → merged .srt (rewritten per chunk)
```

| Folder | What |
|---|---|
| `backend/` | FastAPI API, worker (`python -m app.worker`), Alembic migrations, tests |
| `frontend/` | Next.js app (standalone build; reads its settings at run time from `/api/config`) |
| `deploy/` | Production stack: `compose.prod.yml`, Caddy, server scripts |
| `docs/deploy-oci.md` | Deploying on Oracle Cloud (Always Free) and what it costs |

## Run it locally

Needs Docker.

```bash
cp .env.example .env        # optional: keys, Stripe, OAuth
docker compose up --build
```

- App: http://localhost:3000 (choose another port with `WEB_PORT=3100` in `.env`)
- Emails (verification, reset): Mailpit at http://localhost:8025
- The **Demo** model needs no key and writes placeholder lines, to try the whole flow.

Without Docker: run PostgreSQL, then in `backend/` `pip install -r requirements.txt`,
`alembic upgrade head`, `EMBEDDED_WORKER=1 uvicorn app.main:app --reload` (ffmpeg on PATH), and in
`frontend/` `npm install && npm run dev`.

## Tests

```bash
cd backend
pip install -r requirements.txt -r requirements-dev.txt
ruff check . && pytest                                    # SQLite
TEST_DATABASE_URL=postgresql+asyncpg://... pytest         # PostgreSQL, as CI does
```

The suite covers auth (password rules, lockout, verification, reset, OAuth with PKCE), billing
webhooks (signatures, idempotency, plan changes), the job API (limits, quotas, ownership, retry,
cancel, delete, storage policy), the parallel pipeline with resume, the outbox, and engine response
parsing. Tests that need ffmpeg are skipped when it is missing.

## Releases and deployment

Conventional commits on `main` make **publish-please** open a release PR. Merging it tags the version,
builds multi-arch images (`ghcr.io/<owner>/subgen-api`, `subgen-web`) and deploys them to the server.
See [docs/deploy-oci.md](docs/deploy-oci.md) for the server setup, secrets and costs.

## Free Gemini tier

The engines back off and retry on `429` rate limits, so long films finish — just slower. A 2-hour film
at 60-second chunks is about 120 requests; raise the chunk length (up to 300 s) for fewer, larger ones.
