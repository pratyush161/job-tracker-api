# syntax=docker/dockerfile:1
# ---- build: lint + unit tests + copy static files (Node only used here; nothing from npm is installed) ----
FROM node:22-alpine AS build
WORKDIR /src
COPY package.json ./
COPY js ./js
COPY css ./css
COPY index.html ./
COPY scripts ./scripts
COPY tests/*.test.mjs ./tests/
RUN node --test "tests/*.test.mjs" && node scripts/build.mjs

# ---- runtime: unprivileged nginx ------------------------------------------------------------------
FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime
COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --retries=3 CMD wget -qO- http://127.0.0.1:8080/healthz || exit 1
