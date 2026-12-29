# syntax=swr.cn-north-4.myhuaweicloud.com/ddn-k8s/docker.io/docker/dockerfile:1.7

# UI container — Next.js static export served by nginx.

ARG UI_BUILD_IMAGE=swr.cn-north-4.myhuaweicloud.com/ddn-k8s/docker.io/library/node:24.19-alpine3.24@sha256:1212840ccacbdc4a57d4d6d178b928ec2d5dfd29775bf710d4f4cf77a6d217bc
ARG NGINX_IMAGE=swr.cn-north-4.myhuaweicloud.com/ddn-k8s/docker.io/nginx:1.31.8-alpine3.24@sha256:19e8fada6f44836887d5d75cdf20ca56b5a7de3fc4e0bd1e511819445e745416

# ---------- builder ----------
FROM ${UI_BUILD_IMAGE} AS builder

ENV NEXT_TELEMETRY_DISABLED=1 \
    npm_config_fund=false \
    npm_config_audit=false

WORKDIR /app

# Layer the lockfile-only install above the source copy so source-only
# edits don't bust the install cache.
COPY ui/litellm-dashboard/package.json ui/litellm-dashboard/package-lock.json ./
COPY ui/litellm-dashboard/vendor/ ./vendor/
RUN --mount=type=cache,target=/root/.npm \
    npm ci --prefer-offline

COPY ui/litellm-dashboard/ ./
RUN npm run build

# ---------- runtime ----------
FROM ${NGINX_IMAGE} AS runtime

RUN apk upgrade --no-cache brotli-libs

# Drop the upstream default :80 server; we own the config.
RUN rm -f /etc/nginx/conf.d/default.conf

# Static export → web root.
COPY --from=builder /app/out /usr/share/nginx/html

# Runtime backend discovery config.
COPY ui/docker-entrypoint.d/40-litellm-runtime-config.sh /docker-entrypoint.d/

# Routing rules — see ui/nginx.conf for the full description.
COPY ui/nginx.conf /etc/nginx/nginx.conf

RUN sed -i 's/\r$//' /docker-entrypoint.d/40-litellm-runtime-config.sh /etc/nginx/nginx.conf && \
    chmod 0755 /docker-entrypoint.d/40-litellm-runtime-config.sh

EXPOSE 3000/tcp

# nginx as PID 1 in foreground; respects SIGTERM out of the box, so
# no tini/dumb-init wrapper needed.
CMD ["nginx", "-g", "daemon off;"]
