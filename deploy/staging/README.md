# Staging deployment (D-21)

Staging runs the **same images and base Compose file** as local development plus
`docker-compose.staging.yml`. It has its own project name, `.env.staging` and
named volumes, so staging data never mixes with a developer's local data.

Exact VPS provider, domain and TLS remain **OD-05**. Until they are decided,
staging serves plain HTTP behind the host firewall; do not expose it publicly.

## First start

```bash
git fetch --all && git checkout <tag-or-commit>   # deploy an approved commit
cp .env.staging.example .env.staging
chmod 600 .env.staging
# edit .env.staging: JWT_SECRET, POSTGRES_PASSWORD, APP_BASE_URL
# write users.local for staging: one admin row, unique password (D-106);
# the local users.local is never copied to the server.
COMPOSE_FILE=docker-compose.yml:docker-compose.staging.yml \
ENV_FILE=.env.staging ./app.sh start
```

`app.sh` exports `ENV_FILE`/`COMPOSE_FILE`, so `status`, `logs`, `restart` and
`stop` need the same two variables. Put them in the operator's shell profile or
a small wrapper on the VPS.

## Differences from local

| Setting | Local | Staging |
|---|---|---|
| Compose project | `timber-intelligence` | `timber-intelligence-staging` |
| Env file | `.env` | `.env.staging` |
| Database port | host `127.0.0.1:5433` for tests | not published |
| `APP_ENV` | `development` | `production` |
| Operator password | dev default | mandatory override |
| Entry point | `http://localhost:8080` | port 80 until OD-05 |

## Rules

- Never copy the local `.env` to staging; every secret is unique.
- Do not enable `AI_ENABLED` before G2, and never set
  `AI_ALLOW_PAID_FALLBACK=true` (C-03).
- Back up the `pgdata` and `storage` volumes before upgrading an image.
- Staging is for acceptance testing, not a public demo (D-21).
