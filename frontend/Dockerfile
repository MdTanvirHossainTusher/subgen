# syntax=docker/dockerfile:1
# The build stages run natively on the build machine ($BUILDPLATFORM): their output is plain
# JavaScript, and building Next.js under arm64 emulation crashes (SIGILL). Only the small run stage
# is per-architecture (amd64 / arm64 for Oracle's Ampere servers).
FROM --platform=$BUILDPLATFORM node:24-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM --platform=$BUILDPLATFORM node:24-alpine AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:24-alpine AS run
WORKDIR /app
ARG APP_VERSION=dev
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0 APP_VERSION=$APP_VERSION
RUN addgroup -S -g 10001 subgen && adduser -S -u 10001 -G subgen subgen
COPY --from=build --chown=subgen:subgen /app/.next/standalone ./
COPY --from=build --chown=subgen:subgen /app/.next/static ./.next/static
COPY --from=build --chown=subgen:subgen /app/public ./public
USER subgen
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=5 \
  CMD wget -qO- http://127.0.0.1:3000/ >/dev/null || exit 1
CMD ["node", "server.js"]
