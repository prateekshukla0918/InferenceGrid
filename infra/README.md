# Restricted single-host release

**Status** — The production build ran behind a loopback TLS proxy on macOS using isolated test services. No public URL exists. Linux service supervision, public certificates, firewall rules and on-host resource usage require verification on the target. Review the [security gates](../docs/SECURITY.md) before admitting visitors.

## Candidate host and boundaries

A dedicated Ubuntu ARM64 VM with two CPU cores, 12 GB RAM and 50 GB of persistent disk is a starting estimate for a small, invitation-only demo. An [Oracle Always Free A1](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) may fit if the home region has capacity and the account has unused quota. Check the cost estimate for compute, storage, public networking and traffic before creation. Avoid trial-only resources. [Account verification](https://www.oracle.com/cloud/free/faq/) may require a payment card. Idle instances can be reclaimed. Keep an encrypted backup off-host and a local demo available. CPU latency on A1 is unknown.

Use a hostname you control, such as a [DuckDNS](https://www.duckdns.org/) subdomain. Point it at the host, restrict SSH to the administrator and allow public HTTPS only. Open port 80 solely for a configured certificate challenge if needed. Apply both provider and host firewall rules for IPv4 and IPv6. No public access to PostgreSQL, Redis, Ollama, API port 8000 or worker operations. No domain, VM, DNS record or paid service is created by this repository.

## Install on a clean host

1. Use a clean checkout at `/opt/inferencegrid` of the reviewed commit with no developer env files. Install a system-accessible Python 3.12, uv 0.13.13, Node 26.14.0, pnpm 12.26.0, nginx with TLS, curl, OpenSSL, PostgreSQL 17 client and server, Redis 7+ binaries and [Ollama for Linux](https://docs.ollama.com/linux) with its systemd unit. Use supported security patches. The profiles assume Debian-style paths. Disable any unused default Redis service on this dedicated machine. Use one API process and two workers. Run the locked builds as a trusted build user. Keep runtime accounts read-only on the checkout.

```sh
cd /opt/inferencegrid
uv sync --locked --no-dev --python /usr/bin/python3.12
(cd apps/web && pnpm install --frozen-lockfile && pnpm build)
sudo install -d -m 755 /srv/inferencegrid /etc/inferencegrid /etc/systemd/system/ollama.service.d
sudo cp -R apps/web/dist/. /srv/inferencegrid/
sudo groupadd --system igqueue
for name in igapi igworker igredis; do
  sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin "$name"
done
sudo install -d -o igapi -g igapi -m 700 /var/backups/inferencegrid
sudo install -m 644 infra/systemd/* /etc/systemd/system/
sudo install -m 644 infra/redis.conf /etc/inferencegrid/
sudo install -m 644 infra/ollama.conf /etc/systemd/system/ollama.service.d/inferencegrid.conf
sudo systemctl daemon-reload
```

2. Configure PostgreSQL to use its local Unix socket with peer authentication, no TCP listener and no public grants on the dedicated database. The API and backup run as `igapi`. Workers have no database login. Create the database once.

```sh
sudo -u postgres createuser --no-superuser --no-createdb --no-createrole igapi
sudo -u postgres createdb -O igapi inferencegrid
sudo -u postgres psql -X -d postgres -c 'REVOKE CONNECT ON DATABASE inferencegrid FROM PUBLIC'
```

3. Install the two environment files **only on first provisioning**. Never overwrite keys on restart. Set the exact HTTPS origin in `api.env`, without a trailing slash. The following generates separate keys without printing them. Only systemd reads the root-owned files. Keep PostgreSQL credentials and session secrets out of the worker environment.

```sh
sudo install -m 600 infra/cluster.env.example /etc/inferencegrid/cluster.env
sudo install -m 600 infra/api.env.example /etc/inferencegrid/api.env
sudo sh -ec '
for pair in api:IG_SESSION_SECRET cluster:IG_WORKER_SECRET; do
  file=/etc/inferencegrid/${pair%:*}.env
  key=${pair#*:}
  grep -qx "$key=" "$file"
  secret=$(openssl rand -hex 48)
  sed -i "/^$key=$/d" "$file"
  printf "%s=%s\\n" "$key" "$secret" >> "$file"
done'
sudoedit /etc/inferencegrid/api.env
```

4. Start private services, check the exact [model digest](../docs/INFERENCE.md), then apply migrations before admitting traffic. Serve the pinned local model only. Stop if its digest differs. Redis runs with port zero, append-only persistence and a socket restricted to the queue group. Create no separate publicly accessible Redis or model endpoint.

```sh
sudo systemctl enable --now postgresql ig-redis ollama
sudo systemctl restart ollama
sudo redis-cli -s /run/ig-redis/redis.sock ping
ollama pull qwen2.5:0.5b
curl -fsS http://127.0.0.1:11434/api/tags
```

Use this shell function from the host to run one-off commands with the API's credentials. Keep the terminal private.

```sh
ig_admin_command() {
  sudo systemd-run --quiet --wait --collect --pty --uid=igapi \\
    --working-directory=/opt/inferencegrid \\
    -p EnvironmentFile=/etc/inferencegrid/cluster.env \\
    -p EnvironmentFile=/etc/inferencegrid/api.env \\
    /opt/inferencegrid/.venv/bin/python -m "$@"
}
ig_admin_command alembic upgrade head
ig_admin_command alembic check
sudo systemctl enable --now ig-api ig-worker@north ig-worker@south ig-backup.timer
curl -fsS http://127.0.0.1:8000/api/v1/health/ready
```

5. Obtain a trusted certificate with automated renewal and an nginx reload hook. Replace all occurrences of `demo.example.org` in a copy of `infra/nginx.conf` with the actual DNS name, match the certificate paths and install it in the nginx HTTP context, usually `/etc/nginx/conf.d/inferencegrid.conf`. Remove conflicting default sites. Check `sudo nginx -t` before `sudo systemctl reload nginx`. The proxy serves only the built assets and the API prefix, strips bearer and worker identity headers, and rejects registration and internal routes. Keep the ordinary browser Origin, cookie path and WebSocket upgrade intact.

## Acceptance and recruiter sessions

Check public TLS and certificate renewal, a 200 for the root and readiness, a 401 from anonymous session reads and rejection of internal and registration routes. Confirm from outside the host that private ports are unreachable. Review `systemctl status` for each service. Readiness covers the database revision and Redis ping. Verify worker heartbeats and model health separately. Test a real run before inviting anyone.

Run `ig_admin_command scripts.demo_access issue` in a private terminal. Send the generated owner login privately to one reviewer for a scheduled walkthrough. Never publish it or grant operator access. Use the [interview sequence](../docs/INTERVIEW_GUIDE.md). Confirm three uncached model calls, live events, worker attempts, correct citations and unresolved claims. Record CPU, memory and disk usage with `systemd-cgtop`, `ollama ps` and `df -h`. Restart `ig-api` in a maintenance window and reopen the same completed workflow. Recheck both workers and run another small review. Compare with local results only under comparable conditions.

End access with `ig_admin_command scripts.demo_access revoke ADDRESS`. Revocation disables login and invalidates sessions. It leaves stored data and accepted work intact. Revoke promptly, monitor storage and close the proxy between sessions. An owner can also author bounded graphs. Access is neither template-only nor automatically time-limited by the command. Rate limits are per process and the proxy shares a login source. Avoid unattended public signups.

## Backup, restoration and rollback

The daily timer creates a private PostgreSQL custom dump. Run `sudo systemctl start ig-backup` before updates. Check the journal, copy completed dumps to encrypted independent storage, manage retention and test restores. Preserve configuration and signing keys in a separate secret store. Redis delivery entries are derived from PostgreSQL. Never replay an unrelated Redis snapshot into a restored database.

Drain new starts and stop workers and API before recovery. Restore a trusted dump into a **new** database. Substitute the completed dump path and an unused name.

```sh
sudo -u postgres createdb -O igapi ig_restore
sudo -u igapi pg_restore --single-transaction --exit-on-error --no-owner --no-acl \\
  -d ig_restore /var/backups/inferencegrid/ARCHIVE.dump
sudo -u igapi psql -X -d ig_restore -c 'SELECT version_num FROM alembic_version'
```

Verify workflow counts, results and owner boundaries. Revoke stale demo sessions and review in-flight work before reopening. Retain the old database for rollback. Point the API at the verified database, keep pool identity consistent and use a fresh private Redis data directory if recovering after data loss. Update the backup job's PGDATABASE too if the new name differs. Roll back code and static assets together with a compatible database. Never downgrade populated data to base. Confirm readiness, a completed report and worker registration before restoring ingress.
