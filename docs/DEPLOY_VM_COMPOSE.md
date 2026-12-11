# Deploy to 1 VM with Docker Compose + Caddy

This guide is for production-style deploy on a single Linux VM (AWS EC2, GCP VM, Azure VM, etc.).
It uses:
- `infra/docker-compose.prod.yml` for app stack
- `infra/.env.prod` for secrets/env
- `infra/caddy-compose.yml` for HTTPS reverse proxy

## 1) VM prerequisites
- Docker Engine + Docker Compose plugin installed
- Inbound ports open: `22`, `80`, `443`
- Domain DNS A record points to VM public IP (example: `api.yourdomain.com`)

Important:
- Use `docker compose` (Compose plugin v2).
- Do not use old `docker-compose` v1.29.x. On newer Docker Engine it may crash with:
  `KeyError: 'ContainerConfig'`.

Do not open database port `5432/5433` to public internet.

## 2) Prepare production env file
From repository root:

```bash
cd infra
cp env.prod.example .env.prod
```

Edit `infra/.env.prod` and set real values:
- `POSTGRES_PASSWORD` (strong password)
- `SECRET_KEY` (random 32+ chars)
- `GEMINI_API_KEY` (if used)
- `CORS_ORIGINS` (must include Vercel frontend origin)
- `SUPABASE_S3_*` if you want object storage for uploaded videos/documents

Example:

```env
POSTGRES_PASSWORD=your-strong-password
SECRET_KEY=your-random-secret-key
GEMINI_API_KEY=...
ASR_LANGUAGE=vi
LLM_OUTPUT_LANGUAGE=vi
CORS_ORIGINS=https://your-project.vercel.app,https://your-frontend-domain.com

# S3-compatible object storage (SmartCloud/Supabase/MinIO...)
SUPABASE_S3_ENDPOINT=https://s3hn.smartcloud.vn
SUPABASE_S3_REGION=hn
SUPABASE_S3_BUCKET=minute-object-storage
SUPABASE_S3_ACCESS_KEY=...
SUPABASE_S3_SECRET_KEY=...
```

## 3) Start app stack (postgres + asr + backend)

For an existing Minute database, apply the additive YouTube lesson migration once before starting the new backend. Fresh databases run the migrations through `infra/postgres/bootstrap.sql`. Local Compose also loads the demo workspace after the schema is ready.

```bash
cd /opt/minute/minute/infra
docker exec -i minute_db psql -v ON_ERROR_STOP=1 -U minute -d minute < postgres/init/14_youtube_lessons.sql
```

The production backend now stores local uploads in the `uploads` volume. On a first upgrade from a container with local uploads, copy `/app/uploaded_files` out of the old container before recreation and copy its contents into the new container afterward. On the VNPT VM, set `MINUTE_BUILD_NETWORK=host` in the Compose environment so image builds can reach the Debian mirrors.

On the deployed VNPT VM, Compose uses Buildx Bake. Build from the repository root to include the backend context, then roll out the selected service. The active environment file on this VM is `infra/.env`.

```bash
cd /opt/minute/minute
docker compose --env-file infra/.env -f infra/docker-compose.prod.yml build --print backend | docker buildx bake --allow=network.host --load -f - backend
docker compose --env-file infra/.env -f infra/docker-compose.prod.yml up -d --no-build --no-deps backend
```

For a standard VM with working Docker bridge DNS, the complete stack starts with the following commands.

```bash
cd infra
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
docker compose -f docker-compose.prod.yml --env-file .env.prod ps
docker compose -f docker-compose.prod.yml --env-file .env.prod logs -f --tail=200 backend
```

Quick check on VM:

```bash
curl -I http://localhost:8000/docs
```

Expected: `200`, `301`, or `302`.

## 4) Enable HTTPS with Caddy
Create runtime Caddyfile from template:

```bash
cd infra
cp Caddyfile.example Caddyfile
```

Edit `infra/Caddyfile` and set your API domain:

```caddy
api.yourdomain.com {
  encode zstd gzip
  reverse_proxy minute_backend:8000
}
```

Start Caddy:

```bash
cd infra
docker compose -f caddy-compose.yml up -d
docker compose -f caddy-compose.yml logs -f --tail=200
```

`caddy-compose.yml` joins Docker external network `minute_internal` created by `docker-compose.prod.yml`.
So start app stack (step 3) before starting Caddy.

After cert is issued, API should be reachable via:
- `https://api.yourdomain.com/docs`
- `https://api.yourdomain.com/api/v1/health`

## 5) Daily operations

Status:

```bash
cd /opt/minute/minute-lpbank-vnpt/infra
docker compose -f docker-compose.prod.yml --env-file .env.prod ps
```

Deploy latest code:

```bash
cd /opt/minute/minute-lpbank-vnpt
git pull
cd infra
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
```

Backend logs:

```bash
cd /opt/minute/minute-lpbank-vnpt/infra
docker compose -f docker-compose.prod.yml --env-file .env.prod logs -f --tail=200 backend
```

## 6) Production defaults in this repo
- Postgres port is not published to host
- Backend has no bind mount and no `--reload`
- ASR uses internal `expose` only
- Caddy reverse proxy reaches backend via Docker network (`minute_backend:8000`)
- Backend is still bound to `127.0.0.1:8000` on host for local debug and health checks

If you need direct external API on port 8000 (not recommended), change:
- `backend.ports` in `infra/docker-compose.prod.yml` from `127.0.0.1:8000:8000` to `8000:8000`.
