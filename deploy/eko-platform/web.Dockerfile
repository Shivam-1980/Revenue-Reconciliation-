# Dashboard + nginx for the eko-deploy platform (https://indev.eko.in/revenue-recon/). Built by eko-deploy from the project root.
# Same site configuration as frontend/Dockerfile (deploy/nginx/web/*), adapted to the platform: non-root user 10001, port 8080,
# read-only file system (writable /tmp only) and the platform's project network as the trusted proxy.
FROM node:22-alpine AS build
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# The platform strips /revenue-recon before a request reaches this container, but the browser still needs the prefix.
ARG BASE_PATH=/revenue-recon
ENV VITE_API_BASE=${BASE_PATH}
RUN npx vite build --base "${BASE_PATH}/"

FROM nginx:1.27-alpine
RUN rm -f /etc/nginx/conf.d/default.conf
COPY deploy/eko-platform/nginx.conf /etc/nginx/nginx.conf
COPY deploy/nginx/web/00-limits.conf deploy/nginx/web/security-headers.inc deploy/nginx/web/proxy-headers.inc /etc/nginx/conf.d/
COPY deploy/nginx/web/default.conf /etc/nginx/site.conf
# Port 8080 (no root needed) and the platform's per-project networks (10.219.0.0/16) as the trusted proxy for X-Real-IP.
RUN sed -i -e 's/listen 80;/listen 8080;/' \
           -e 's#set_real_ip_from 172.31.250.0/24;#set_real_ip_from 10.219.0.0/16;#' /etc/nginx/site.conf \
 && grep -q 'listen 8080;' /etc/nginx/site.conf && grep -q 'set_real_ip_from 10.219.0.0/16;' /etc/nginx/site.conf
COPY --from=build /src/dist /usr/share/nginx/html
USER 10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1:8080/health || exit 1
