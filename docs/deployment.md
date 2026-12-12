# Self-Hosted Production Deployment Guide

1. Provision a Linux host with Docker Engine and Docker Compose v2.
2. Pull the released compose and environment template, or clone the repository on a tagged release:
   ```bash
   cp .env.example .env
   ```
3. Set strong production secrets in `.env`:
   - `APP_ENV=production`
   - `SECRET_KEY` (64+ random characters)
   - `POSTGRES_PASSWORD`
   - `CORS_ORIGINS=https://your-domain.example`
   - `LLM_PROVIDER=groq` + `GROQ_API_KEY` (or `ollama`)
   - `SEMANTIC_SCHOLAR_API_KEY`, `UNPAYWALL_EMAIL`, `CROSSREF_MAILTO`
4. Set `BACKEND_IMAGE` and `FRONTEND_IMAGE` to the published GHCR tags and start:
   ```bash
   docker compose -f docker-compose.prod.yml pull
   docker compose -f docker-compose.prod.yml up -d
   ```
5. Place a TLS reverse proxy (Caddy, Traefik, or Nginx + Certbot) in front of port `80` / `8080`.
6. Verify health endpoints (`/health` and `/ready`).
