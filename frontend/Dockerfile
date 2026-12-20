# syntax=docker/dockerfile:1
# Production-like image of the web app (Next.js standalone output).

FROM node:24.23.0-slim AS builder
ENV NEXT_TELEMETRY_DISABLED=1
RUN corepack enable
WORKDIR /app
# Dependencies first: this layer is rebuilt only when the lock file changes.
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
# The methodology page is rendered from the public document when the site is built
# (src/lib/methodology.ts reads ../docs/methodology.md). The document lives outside this
# build context: it comes from the named context `docs`, which docker compose sets; by hand:
#   docker build --build-context docs=docs frontend
COPY --from=docs methodology.md /docs/methodology.md
# The legal pages are rendered the same way (src/lib/legal.ts reads ../docs/legal/pages), and
# the rules of the contributions (src/lib/contribution-rules.ts reads ../docs/contribuer.md).
COPY --from=docs legal/pages /docs/legal/pages
COPY --from=docs contribuer.md /docs/contribuer.md
# Who publishes and hosts the site, written into the legal pages when they are rendered. Never
# committed: given when the image is built. Unset: the pages read "[à compléter]".
ARG SITE_PUBLISHER=
ARG SITE_PUBLICATION_DIRECTOR=
ARG SITE_HOST=
ARG SITE_CONTACT_EMAIL=
ENV SITE_PUBLISHER=$SITE_PUBLISHER \
    SITE_PUBLICATION_DIRECTOR=$SITE_PUBLICATION_DIRECTOR \
    SITE_HOST=$SITE_HOST \
    SITE_CONTACT_EMAIL=$SITE_CONTACT_EMAIL
# Where the browser reaches the API. Fixed at build time: Next.js inlines NEXT_PUBLIC_ variables
# into the pages. Empty: the same origin as the pages (production, behind the reverse proxy).
ARG NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL
RUN pnpm build

FROM node:24.23.0-slim
ENV NODE_ENV=production     NEXT_TELEMETRY_DISABLED=1     PORT=3000     HOSTNAME=0.0.0.0
WORKDIR /app
COPY --from=builder --chown=node:node /app/.next/standalone ./
COPY --from=builder --chown=node:node /app/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node", "server.js"]
