#!/usr/bin/env bash
# Creates deploy/.env with fresh random secrets. Run once on the server:
#
#   ./deploy/scripts/init-env.sh getsubgen.com           # your domain (DNS A record → this server)
#   ./deploy/scripts/init-env.sh :80                     # first test on the bare IP, plain HTTP
#
# Then edit deploy/.env to add API keys, Stripe, OAuth and SMTP settings.
set -euo pipefail
cd "$(dirname "$0")/.."
domain="${1:?usage: init-env.sh <domain or :80>}"
[[ -f .env ]] && { echo "deploy/.env already exists; not overwriting" >&2; exit 1; }

rand() { openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c "$1"; }
if [[ "$domain" == ":80" ]]; then public_url="http://$(curl -fs -m 3 https://ifconfig.me || echo localhost)"; secure=false
else public_url="https://$domain"; secure=true; fi

umask 077
cat > .env <<ENV
# ---- Required ----
# PROXY=own: SubGen's own Caddy on ports 80/443. PROXY=shared: the server already runs another
# app's Caddy (e.g. the ERP's erp-caddy) and it serves SubGen too (see docs/deploy-oci.md).
PROXY=own
DOMAIN=$domain
PUBLIC_URL=$public_url
COOKIE_SECURE=$secure
SECRET_KEY=$(rand 64)
POSTGRES_PASSWORD=$(rand 32)

# ---- Admin account (Admin page: prices and limits). Created/updated on every deploy. ----
ADMIN_EMAIL=
ADMIN_PASSWORD=

# ---- Images (set by release-deploy.sh; empty = build on this server) ----
SUBGEN_API_IMAGE=
SUBGEN_WEB_IMAGE=

# ---- Hosted models for Pro users (free users paste their own key) ----
GEMINI_API_KEY=
OPENAI_API_KEY=
DEFAULT_HOSTED_MODEL=gemini-4-hydrogen
PRO_MONTHLY_MINUTES=1200
PRO_PRICE_LABEL=9 USD / month

# ---- Stripe (Payment Link + webhook <PUBLIC_URL>/api/billing/webhook) ----
STRIPE_PAYMENT_LINK=
STRIPE_WEBHOOK_SECRET=
STRIPE_SECRET_KEY=

# ---- Social sign-in (callbacks: <PUBLIC_URL>/api/auth/oauth/google|github/callback) ----
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GITHUB_CLIENT_ID=
GITHUB_CLIENT_SECRET=

# ---- Email (verification and password reset need it) ----
# Resend (resend.com, free tier): verify the domain there, then paste an API key as SMTP_PASSWORD.
# noreply@ needs no mailbox and no password of its own: the provider's key authorises sending.
SMTP_HOST=smtp.resend.com
SMTP_PORT=587
SMTP_USERNAME=resend
SMTP_PASSWORD=
SMTP_STARTTLS=true
MAIL_FROM=SubGen <noreply@${domain#:}>

# ---- Links ----
DONATE_URL=
AUTHOR_LINKEDIN_URL=
AUTHOR_GITHUB_URL=https://github.com/MdTanvirHossainTusher
AUTHOR_WEBSITE_URL=https://designfly24.com

# ---- Capacity (2 OCPU / 12 GB Always Free shape) ----
WORKER_REPLICAS=1
WORKER_CONCURRENCY=4
CHUNK_CONCURRENCY=3
MAX_UPLOAD_MB=4096
ENV
echo "✓ deploy/.env created. Add your keys to it, then run ./deploy/scripts/deploy.sh"
