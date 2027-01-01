# syntax=docker/dockerfile:1.7
# Gateway image: builds the SPA and bakes it, with the Caddyfile, into Caddy.
# Build from the repository root. As with the API image, a TLS-intercepting network can
# supply its CA as the BuildKit secret "extra_ca"; it is not kept in the image.

FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/extra_ca; fi; \
    npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM caddy:2.11
COPY infra/compose/gateway/Caddyfile /etc/caddy/Caddyfile
COPY --from=web /web/dist /srv/web
