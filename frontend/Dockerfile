# Dashboard build + nginx. Build from the project root:  docker build -f frontend/Dockerfile -t eko-recon-web .
FROM node:22-alpine AS build
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# same-origin = the dashboard calls the API on its own address (/api/...), so nginx can sit in front of both.
ENV VITE_API_BASE=same-origin
RUN npm run build

FROM nginx:1.27-alpine
COPY deploy/nginx/web/00-limits.conf /etc/nginx/conf.d/00-limits.conf
COPY deploy/nginx/web/default.conf /etc/nginx/conf.d/default.conf
COPY deploy/nginx/web/security-headers.inc /etc/nginx/conf.d/security-headers.inc
COPY deploy/nginx/web/proxy-headers.inc /etc/nginx/conf.d/proxy-headers.inc
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1/health || exit 1
