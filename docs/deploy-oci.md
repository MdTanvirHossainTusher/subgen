# Deploying SubGen on Oracle Cloud (OCI)

SubGen runs as one Docker Compose stack on a single VM: Caddy (HTTPS), PostgreSQL, the API, one
or more workers, and the web app. On OCI's **Always Free** Ampere A1 shape this costs nothing for
the infrastructure (see [Costs](#costs)).

```
browser ──HTTPS──► Caddy ──/api/*──► api (FastAPI) ──► PostgreSQL ◄── worker(s) ──► Gemini / OpenAI
                     └────── /* ───► web (Next.js)          (jobs table = queue,  ffmpeg + chunks
                                                              outbox = emails)     in parallel
```

## Production: getsubgen.com on the ERP's server

SubGen shares the Oracle server that runs the Tesseract ERP (tesseracterp.com). Always Free allows
2 OCPU / 12 GB of Ampere in total, so a second free server isn't possible; sharing costs nothing.
The ERP's Caddy (`erp-caddy`) owns ports 80/443 and also serves getsubgen.com: SubGen runs with
`PROXY=shared`, so its API and web app join the Docker network `edge` and `deploy.sh` writes the
site file `/opt/edge/sites/subgen.caddy`. SubGen's CPU and memory are capped (`compose.shared.yml`)
so long transcriptions don't slow the ERP down.

One-time setup (the ERP must already be deployed with its shared-proxy support):

1. **DNS** (Cloudflare → getsubgen.com → DNS → Records): `A getsubgen.com → <server IP>` and
   `A www → <server IP>`, both **DNS only (grey cloud)**: Cloudflare's proxy caps uploads at 100 MB.
2. **Install** (from your PC; `<key>` is `ssh-key-2026-11-24.key`):
   ```bash
   ssh -i <key> ubuntu@<server IP>
   sudo mkdir -p /opt/subgen && sudo chown ubuntu: /opt/subgen
   git clone https://github.com/MdTanvirHossainTusher/subgen.git /opt/subgen && cd /opt/subgen
   ./deploy/scripts/init-env.sh getsubgen.com
   nano deploy/.env    # PROXY=shared, ADMIN_EMAIL/ADMIN_PASSWORD, SMTP_USERNAME/SMTP_PASSWORD, keys, Stripe…
   ./deploy/scripts/deploy.sh
   ```
   Docker, the firewall and swap are already set up by the ERP's `server-setup.sh`.
3. **GitHub** (subgen repo → Settings → Secrets and variables → Actions): the same `DEPLOY_HOST`,
   `DEPLOY_SSH_KEY` and `DEPLOY_KNOWN_HOSTS` as the ERP repo, and the variable
   `DEPLOY_URL=https://getsubgen.com`. From then on, merging a release PR deploys automatically.

The sections below describe a standalone server of SubGen's own (`PROXY=own`, the default).

## 1. Create the server

1. Sign up at <https://www.oracle.com/cloud/free/> (a card is needed for identity checks; Always
   Free resources are not charged). Pick your **home region** carefully: Always Free compute and
   storage only exist there.
2. **Compute → Instances → Create instance**
   - Image: **Canonical Ubuntu 24.04** (aarch64).
   - Shape: **Ampere → VM.Standard.A1.Flex**, **2 OCPUs, 12 GB** (the current Always Free
     allowance; see [Costs](#costs)).
   - Boot volume: 100–150 GB (200 GB total block storage is free).
   - Add your SSH public key. Create.
   - "Out of host capacity"? A1 capacity is often short. Try another availability domain, try
     again later, or upgrade the account to Pay As You Go (Always Free resources stay free and
     capacity is much better).
3. **Networking → your VCN → Security list → Add ingress rules**: TCP 80, TCP 443 and UDP 443 from
   `0.0.0.0/0`.
4. Reserve the public IP so it never changes: Networking → IP management → Reserved public IPs,
   then attach it to the instance's VNIC.
5. **DNS at Cloudflare** (dash.cloudflare.com → getsubgen.com → DNS → Records): add
   `A  getsubgen.com → <server IP>` and `A  www → <server IP>`, both **DNS only (grey cloud)**.
   Cloudflare's proxy (orange cloud) caps uploads at 100 MB on the free plan, and SubGen takes
   multi-GB videos; Caddy provides HTTPS itself.

## 2. Install SubGen

```bash
ssh ubuntu@<server-ip>
sudo mkdir -p /opt/subgen && sudo chown ubuntu: /opt/subgen
git clone https://github.com/MdTanvirHossainTusher/subgen.git /opt/subgen
cd /opt/subgen
sudo ./deploy/scripts/server-setup.sh     # firewall, Docker, swap, security updates, daily backup
exit                                      # log in again so the docker group applies
ssh ubuntu@<server-ip> && cd /opt/subgen
./deploy/scripts/init-env.sh getsubgen.com
nano deploy/.env                          # add keys, Stripe, OAuth, SMTP (see below)
./deploy/scripts/deploy.sh                # builds here the first time; later releases pull images
```

Open `https://getsubgen.com`. Caddy fetches the certificate within a minute.

## 3. Configure `deploy/.env`

| Setting | What to put |
|---|---|
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | The admin account, created (or updated) on every deploy. Sign in with it and open **Admin** to set the Pro price label, Stripe Payment Link, Pro minutes and job limits; these override the matching settings below. Only admins can open it. |
| `GEMINI_API_KEY`, `OPENAI_API_KEY` | Keys used for **Pro** users' hosted models. Free users paste their own. |
| `STRIPE_PAYMENT_LINK` | Stripe Dashboard → Product catalog → add "SubGen Pro" with a recurring price → **Create payment link**. In the link's *After payment* settings, redirect to `https://getsubgen.com/account?checkout=success`. |
| `STRIPE_WEBHOOK_SECRET` | Stripe → Developers → Webhooks → endpoint `https://getsubgen.com/api/billing/webhook`, events `checkout.session.completed`, `customer.subscription.created`, `customer.subscription.updated`, `customer.subscription.deleted`. Copy the signing secret (`whsec_…`). |
| `STRIPE_SECRET_KEY` | A restricted key with *Customer portal: write* (lets users manage billing). Enable the customer portal in Stripe → Settings → Billing → Customer portal. |
| `GOOGLE_CLIENT_ID/SECRET` | Google Cloud Console → APIs & Services → Credentials → OAuth client (Web). Redirect URI `https://getsubgen.com/api/auth/oauth/google/callback`. |
| `GITHUB_CLIENT_ID/SECRET` | GitHub → Settings → Developer settings → OAuth Apps. Callback `https://getsubgen.com/api/auth/oauth/github/callback`. |
| `SMTP_PASSWORD` | Emails come from `noreply@getsubgen.com` through **Brevo** (`SMTP_USERNAME` = your Brevo SMTP login, `SMTP_PASSWORD` = an SMTP key). See [Email](#email). Without it, users can't confirm their email. |
| `DONATE_URL` | The Donate button in the top bar appears when set. |

After editing: `./deploy/scripts/deploy.sh`.

## Email

`noreply@getsubgen.com` is only a sender address: it needs no mailbox and no password of its own.
**Brevo** (the same account as the ERP; free tier 300 emails/day) sends on the domain's behalf once
DNS proves you own it:

1. Brevo → **Senders, Domains & Dedicated IPs → Domains → Add a domain** → `getsubgen.com`. Choose
   the automatic Cloudflare setup (or copy the brevo-code TXT, DKIM and DMARC records into Cloudflare
   DNS by hand, DNS only). Wait until it shows *Authenticated*.
2. Brevo → **SMTP & API → SMTP**: note the **Login** (`…@smtp-brevo.com`) and click
   **Generate a new SMTP key** (name it "SubGen").
3. In `deploy/.env`: `SMTP_USERNAME=<login>` and `SMTP_PASSWORD=<SMTP key>` (host
   `smtp-relay.brevo.com`, port 587 and `MAIL_FROM` are already set), then `./deploy/scripts/deploy.sh`.

The same values in the local `.env` (plus `SMTP_STARTTLS=true`) send real mail from
`docker compose up` too; without them local mail goes to Mailpit at http://localhost:8025.
To *receive* mail at the domain (e.g. support@getsubgen.com), use Cloudflare Email Routing.

## 4. Automatic releases and deploys

Merging to `main` makes **publish-please** open a release PR. Merging that PR tags `vX.Y.Z`, builds
`ghcr.io/<owner>/subgen-api` and `subgen-web` for amd64 + arm64, and deploys them to the server over
SSH (`deploy/scripts/release-deploy.sh`, which backs up first).

Set in GitHub → Settings → Secrets and variables → Actions:

| Name | Kind | Value |
|---|---|---|
| `DEPLOY_HOST` | secret | the server's IP (the deploy is skipped while this is empty) |
| `DEPLOY_SSH_KEY` | secret | the private key OCI gave you when creating the instance (`ssh-key-….key`) |
| `DEPLOY_KNOWN_HOSTS` | secret | output of `ssh-keyscan <host>` |
| `RELEASE_TOKEN` | secret | optional PAT, so release PRs also run CI |
| `DEPLOY_URL` | variable | `https://getsubgen.com` (checked after each deploy) |
| `DEPLOY_USER` / `DEPLOY_PATH` | variables | optional; default `ubuntu`, `/opt/subgen` |

Also enable *Settings → Actions → General → Allow GitHub Actions to create and approve pull requests*.

Roll back to any release: `./deploy/scripts/release-deploy.sh 1.1.0`.

## 5. Operating it

- Logs: `docker compose -f deploy/compose.prod.yml --env-file deploy/.env logs -f api worker`
- More throughput: raise `WORKER_CONCURRENCY` (jobs per worker) or `WORKER_REPLICAS`; each job
  also transcribes `CHUNK_CONCURRENCY` chunks at once. Provider rate limits are usually the cap.
- Backups: daily at 02:30 to `deploy/backups/` (database + all .srt files, last 14 kept). Copy
  them off the server, e.g. to OCI Object Storage. Restore with `deploy/scripts/restore.sh`.
- Storage: videos are deleted once their subtitles exist (failed jobs: after 24 h); subtitles are
  kept until users delete them. To keep files in OCI Object Storage instead of the VM disk, set
  `S3_BUCKET`, `S3_ENDPOINT_URL=https://<namespace>.compat.objectstorage.<region>.oraclecloud.com`,
  `S3_REGION` and a Customer Secret Key as `S3_ACCESS_KEY` / `S3_SECRET_KEY`.
- Scaling past one VM: run more worker VMs with the same `DATABASE_URL` and S3 storage; jobs are
  claimed with `SELECT … FOR UPDATE SKIP LOCKED`, so workers never collide.

## Costs

**OCI infrastructure: $0** if you stay inside Always Free (checked against Oracle's
[Always Free resources](https://docs.oracle.com/iaas/Content/FreeTier/resourceref.htm) page, December 2026):

| Resource | Always Free | SubGen uses |
|---|---|---|
| Ampere A1 compute | 1,500 OCPU-hours + 9,000 GB-hours / month = **2 OCPU, 12 GB** running all month | 1 VM, 2 OCPU / 12 GB |
| Block volume | 200 GB total (boot + block), home region | 100–150 GB boot volume |
| Object Storage | 20 GB, 50,000 requests / month | optional |
| Outbound data | 10 TB / month | uploads are inbound (free); .srt downloads are tiny |
| Load balancer | 1 flexible, 10 Mbps | not needed (Caddy) |

Note that in June 2026 Oracle halved the A1 allowance from 4 OCPU / 24 GB to 2 OCPU / 12 GB, so
older guides overstate it.

Things that can cost money or cause trouble:

- **Idle reclamation:** Oracle may reclaim an Always Free instance whose CPU, network and memory
  stay under 20% for 7 days. Upgrading the account to Pay As You Go avoids this (and improves A1
  capacity); you still pay nothing while you stay within the free limits.
- Anything beyond the free limits (a bigger shape, more than 200 GB of disk, resources outside your
  home region) is billed on a Pay As You Go account. Set a **budget alert** in Billing → Budgets.
- **Not OCI:** a domain name (~$10–15/year), Stripe fees (2.9% + 30¢ per card payment in the US),
  an SMTP provider beyond its free tier, and the **AI usage of Pro users** on your own Gemini /
  OpenAI keys (e.g. Gemini Transcribe 1 is about $0.19 per hour of audio on the paid tier). Price
  Pro above your expected model cost per user, and use `PRO_MONTHLY_MINUTES` to cap it.
