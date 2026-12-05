#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# One-time preparation of the voice-agent host for the dashboard. Idempotent.
#
#   sudo bash deploy/host-setup.sh [public-domain]
#
# Creates:
#   /home/deploy/secrets/dashboard-api.env   the API's settings, mode 600, deploy-owned
#   /home/deploy/dashboard/sites.d           where the web repo drops its Caddy site
# and records DASHBOARD_SITES_DIR in /home/deploy/secrets/.env.production, which
# the voice agent's compose file mounts into Caddy.
#
# Secrets are generated here and stay here: nothing is printed. Read the first
# admin password in your own terminal:
#   sudo grep '^AUTH_BOOTSTRAP_SUPER_ADMIN_PASSWORD=' /home/deploy/secrets/dashboard-api.env | cut -d= -f2
# ---------------------------------------------------------------------------
set -euo pipefail

DOMAIN=${1:-templedashboard.synerostechnologies.com}
PROD_ENV=/home/deploy/secrets/.env.production
API_ENV=/home/deploy/secrets/dashboard-api.env
SITES_DIR=/home/deploy/dashboard/sites.d
ADMIN_USER=${DASHBOARD_ADMIN_USER:-superadmin}

[[ $EUID -eq 0 ]] || { echo "run with sudo" >&2; exit 1; }
[[ -f $PROD_ENV ]] || { echo "$PROD_ENV not found: is this the voice-agent host?" >&2; exit 1; }

val() {  # val NAME [default]: read a setting from the voice agent's env, quotes stripped
  local v
  v=$(grep -E "^$1=" "$PROD_ENV" | tail -1 | cut -d= -f2- || true)
  v=${v%\"}; v=${v#\"}; v=${v%\'}; v=${v#\'}
  printf '%s' "${v:-${2:-}}"
}

install -d -o deploy -g deploy -m 755 /home/deploy/dashboard "$SITES_DIR"

# --- tell the voice agent's Caddy where the site files live -------------------
if grep -qE '^DASHBOARD_SITES_DIR=' "$PROD_ENV"; then
  sed -i "s|^DASHBOARD_SITES_DIR=.*|DASHBOARD_SITES_DIR=$SITES_DIR|" "$PROD_ENV"
else
  printf 'DASHBOARD_SITES_DIR=%s\n' "$SITES_DIR" >> "$PROD_ENV"
fi
echo "DASHBOARD_SITES_DIR=$SITES_DIR set in $PROD_ENV"

# --- the API's own env file -----------------------------------------------------
if [[ -f $API_ENV ]]; then
  echo "$API_ENV already exists: left unchanged"
else
  ro_user=$(val POSTGRES_READONLY_USER temple_readonly)
  ro_pass=$(val POSTGRES_READONLY_PASSWORD)
  if [[ -z $ro_pass ]]; then
    cat >&2 <<EOF
POSTGRES_READONLY_PASSWORD is empty in $PROD_ENV, so the read-only database role
does not exist yet. Add a random password to that file, then create the role:
  OPS_HOST=<host> scripts/ops.sh db-roles        (from the voice-agent repo)
and run this script again.
EOF
    exit 1
  fi
  umask 077
  cat > "$API_ENV" <<EOF
ENVIRONMENT=production
BACKEND_HOST=0.0.0.0
BACKEND_PORT=8010
CORS_ORIGINS=https://$DOMAIN

PG_HOST=postgres
PG_PORT=$(val POSTGRES_PORT 5432)
PG_DB=$(val POSTGRES_DB temple_voice)
PG_USER=$ro_user
PG_PASSWORD=$ro_pass
PG_SCHEMA=temple

AUTH_SESSION_SECRET=$(openssl rand -hex 32)
AUTH_COOKIE_NAME=tva_session
AUTH_COOKIE_SECURE=true
AUTH_SESSION_TTL_MINUTES=480
AUTH_DB_PATH=/data/auth.db
AUTH_BOOTSTRAP_SUPER_ADMIN_USER=$ADMIN_USER
AUTH_BOOTSTRAP_SUPER_ADMIN_PASSWORD=$(openssl rand -base64 24 | tr -d '/+=' | cut -c1-20)

GATEWAY_URL=http://api-gateway:$(val GATEWAY_PORT 8000)
QDRANT_URL=http://qdrant:$(val QDRANT_PORT 6333)
QDRANT_API_KEY=$(val QDRANT_API_KEY)
AGENT_METRICS_URL=http://agent:$(val AGENT_METRICS_PORT 8090)

MASK_PII_DEFAULT=true
EOF
  chown deploy:deploy "$API_ENV"
  chmod 600 "$API_ENV"
  echo "wrote $API_ENV (mode 600). First admin login: user '$ADMIN_USER'; password is in that file."
fi
