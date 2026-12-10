# SubGen — English subtitles for any video

Drop in a movie that has no subtitles, and SubGen produces a standard `.srt`
subtitle file you can use in VLC, MPV, PotPlayer, or any other player.
Transcription is done with Google's **Gemini Flash** model (free API key),
and the `.srt` file is written **progressively** — you can grab a partial
subtitle file while a long movie is still being transcribed.

## How it works

```
video ──► ffmpeg: extract 16 kHz mono audio
      ──► split into 60-second chunks
      ──► each chunk → Gemini Flash → timestamped JSON segments
      ──► offset timestamps by chunk position, sanitize, merge
      ──► write movie.srt (rewritten after every chunk = live progress)
```

- **Backend:** Python + FastAPI (`backend/`)
- **Frontend:** Next.js (`frontend/`)
- **Engines:** `gemini` (real transcription) and `mock` (keyless demo/testing)

## Requirements

- Python 3.11+ and **ffmpeg** on your PATH (`ffmpeg -version` to check)
- Node.js 18+
- A free Gemini API key from https://aistudio.google.com → "Get API key"

## Run it

**1. Backend**

```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```

Optional environment variables:

| Variable          | Default            | Purpose                              |
|-------------------|--------------------|--------------------------------------|
| `GEMINI_API_KEY`  | —                  | Default key (can also be entered in the UI) |
| `GEMINI_MODEL`    | `gemini-2.5-flash` | Any Gemini model that accepts audio  |
| `SUBGEN_DATA_DIR` | `/tmp/subgen-data` | Where uploads and `.srt` files live  |

**2. Frontend**

```bash
cd frontend
npm install
npm run dev        # or: npm run build && npm run start
```

Open http://localhost:3000. The frontend proxies `/api/*` to the backend
(set `BACKEND_URL` if it isn't on `localhost:8000`).

**3. Generate subtitles**

1. Drop your movie file onto the page, pick **Gemini Flash**, paste your API key.
2. Watch the job's timeline fill as chunks are transcribed.
3. Download the `.srt` (or the partial one mid-job).

**4. Use it in VLC**

Save the `.srt` in the same folder as the movie with the same base name
(`Inception.mp4` → `Inception.srt`) and VLC loads it automatically. For a
video that's already playing, drag the `.srt` onto the VLC window or use
*Subtitle → Add Subtitle File*.

Tip for very long movies: start the job, download the partial `.srt` after a
few minutes, save it next to the movie, and start watching — re-add the file
later (or restart playback) to pick up the newly transcribed lines.

## API

| Method | Route                  | Description                                    |
|--------|------------------------|------------------------------------------------|
| GET    | `/api/health`          | Health + ffmpeg check + active backend         |
| POST   | `/api/jobs`            | Multipart: `file`, `engine`, `api_key?`, `chunk_seconds?` (create+upload+start) |
| POST   | `/api/uploads`         | JSON: `filename`, `engine`, `chunk_seconds?` → presigned upload URL (S3 direct) |
| PUT    | `/api/jobs/{id}/blob`  | Local-mode upload target for the presigned flow |
| POST   | `/api/jobs/{id}/start` | JSON: `api_key?` — enqueue an already-uploaded job |
| GET    | `/api/jobs`            | List jobs                                      |
| GET    | `/api/jobs/{id}`       | Status, progress, duration, chunk counts       |
| GET    | `/api/jobs/{id}/srt`   | Download the (possibly partial) `.srt` (302 to S3 in aws mode) |
| POST   | `/api/jobs/{id}/retry` | Retry a failed job (optional `engine`, `force_restart`) |
| DELETE | `/api/jobs/{id}`       | Remove a job and its files                     |

## Deployment modes

SubGen runs in one of two modes, chosen by the `SUBGEN_BACKEND` env var — the
application code is identical; only where state lives changes.

| Concern      | `local` (default)          | `aws` (scalable)                     |
|--------------|----------------------------|--------------------------------------|
| Video/SRT    | local disk (`SUBGEN_DATA_DIR`) | **S3** (`SUBGEN_S3_BUCKET`)      |
| Job state    | in-process memory          | **DynamoDB** (`SUBGEN_DDB_TABLE`)    |
| Work dispatch| inline asyncio             | **SQS** (`SUBGEN_SQS_QUEUE_URL`) → worker fleet |
| Scaling      | one box                    | stateless API + auto-scaling workers |

**Local mode** is what `docker compose up` and the tests use — nothing external.

**AWS mode** makes the API stateless (run many copies behind a load balancer)
and moves transcription onto a separate worker fleet that auto-scales on SQS
queue depth, so processing scales independently of the web tier. The browser
uploads videos **straight to S3** via a presigned URL (`POST /api/uploads` →
`PUT` to S3 → `POST /api/jobs/{id}/start`), so large uploads never flow through
the API server.

### Deploy to AWS

```bash
cd infra/terraform
terraform init
terraform apply                 # creates S3, DynamoDB, SQS+DLQ, ECR, ECS, ALB, autoscaling

# Build & push both images (API and worker share one image; command differs)
aws ecr get-login-password --region us-east-1 | docker login --username AWS \
  --password-stdin "$(terraform output -raw ecr_api_repo | cut -d/ -f1)"
docker build -t "$(terraform output -raw ecr_api_repo):latest" ../../backend
docker push "$(terraform output -raw ecr_api_repo):latest"
docker tag  "$(terraform output -raw ecr_api_repo):latest" "$(terraform output -raw ecr_worker_repo):latest"
docker push "$(terraform output -raw ecr_worker_repo):latest"

terraform output api_url         # point the frontend's BACKEND_URL here
```

The worker container runs `python -m app.worker`. Tune `worker_min`/`worker_max`
(default 0–100 tasks) and `video_retention_days` in `infra/terraform/variables.tf`.

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest tests -q
```

15 tests cover SRT formatting/sanitizing, chunk planning, Gemini response
parsing (including malformed output), and a full end-to-end run: a synthetic
video generated with ffmpeg is uploaded, processed through the real
audio-extraction/chunking pipeline with the mock engine, and the resulting
`.srt` is validated.

## Notes on the free Gemini tier

- The engine retries with exponential backoff on `429` rate limits, so long
  movies process reliably — just slower.
- A 2-hour film at 60-second chunks is ~120 requests. If you hit daily
  limits, raise `chunk_seconds` (up to 300) to use fewer, larger requests.
