# Deploying the admin dashboard (API + web) on the voice-agent host

Both dashboard repos deploy to the same EC2 host as the voice agent, through their
own self-hosted GitHub runners. TLS and the public name come from the voice agent's
Caddy (`call-web`); the dashboard needs no ports of its own.

```
Browser -443-> Caddy (call-web, voice-agent repo)
                 |- templevoice.<domain>      voice agent (unchanged)
                 `- templedashboard.<domain>  -> dashboard-web (nginx, web repo)
                                                   |- /     built app
                                                   `- /api  -> dashboard-api (this repo)
                                                                  `- postgres, qdrant, api-gateway, agent
                                                                     (temple-voice-agent_temple-net)
```

| Piece | Repo | Container | Deployed by |
| --- | --- | --- | --- |
| Caddy front door, `sites.d` import | `ai-telugu-voice-agent` | `call-web` | its own deploy (unchanged) |
| API | `ai-telugu-voice-agent-admin-dashboard-api` | `dashboard-api` | `.github/workflows/deploy.yml` |
| Web + `/api` proxy + Caddy site | `ai-telugu-voice-agent-admin-dashboard` | `dashboard-web` | `.github/workflows/deploy.yml` |

## One-time go-live, in this order

Do this on the **persistent** instance (the original), not on an `aws-up.sh` image copy:
a copy ends in terminate, which deletes its disk (the dashboard's `auth.db` with it).

1. **DNS.** Route53 zone `synerostechnologies.com`: A record `templedashboard` to the
   host's Elastic IP. (Use another name by setting the repo variable `DASHBOARD_DOMAIN`
   on the web repo and passing the name to `host-setup.sh`.)
2. **Host setup** (creates the API env file and the Caddy sites folder):
   ```bash
   scp deploy/host-setup.sh <host>:/tmp/ && ssh -t <host> 'sudo bash /tmp/host-setup.sh templedashboard.synerostechnologies.com'
   ```
   If it says `POSTGRES_READONLY_PASSWORD` is empty, add one to
   `/home/deploy/secrets/.env.production` and run `scripts/ops.sh db-roles` from the
   voice-agent repo first.
3. **Voice-agent repo:** merge the change that mounts `DASHBOARD_SITES_DIR` into Caddy
   and imports `sites.d/*.caddy`, and let its deploy run (it recreates `call-web`,
   so the call page blinks for a few seconds: not during a live call).
4. **Runners**, one per dashboard repo (token: repo -> Settings -> Actions -> Runners ->
   New self-hosted runner):
   ```bash
   sudo bash deploy/install-runner.sh ai-telugu-voice-agent-admin-dashboard-api dash-api aws-gpu-host
   sudo bash deploy/install-runner.sh ai-telugu-voice-agent-admin-dashboard     dash-web aws-gpu-host
   ```
   The label is the repo variable `DEPLOY_HOST` (unset = `aws-gpu-host`).
5. **Push `main`** of the API repo, then of the web repo. Each runs tests, deploys,
   health-checks and rolls back on failure. The web deploy publishes the site through
   Caddy and checks `https://<domain>/`.
6. **First login.** User `superadmin`; read the password in your own terminal:
   `ssh <host> "sudo grep '^AUTH_BOOTSTRAP_SUPER_ADMIN_PASSWORD=' /home/deploy/secrets/dashboard-api.env | cut -d= -f2"`
   Then create real users in the dashboard and remove the bootstrap password from the file.

## Things to know

- **Availability follows the host.** The dashboard is up only while the instance is.
- **After an image copy.** A copy launched from an AMI taken before this setup has none
  of the above. Refresh the image (`scripts/aws-up.sh ami` in the voice-agent repo)
  after go-live.
- **Image pruning.** The voice agent's deploy runs `docker image prune -af --filter until=48h`,
  which also removes unused dashboard `:previous` images older than 48 hours.
  Rollback still works for the first 48 hours after a deploy.
- **Rollback by hand:** `docker tag temple-dashboard-api:previous temple-dashboard-api:latest && docker compose -f deploy/docker-compose.yml up -d --no-build --force-recreate`
- **Remove the dashboard:** delete `<sites.d>/dashboard.caddy`, reload Caddy
  (`docker exec <call-web> caddy reload --config /etc/caddy/Caddyfile`), then `docker compose down` in each repo.
