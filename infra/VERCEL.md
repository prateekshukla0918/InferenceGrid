# InferenceGrid on Vercel Hobby

This is an invite-only, personal demonstration. It runs the existing Python DAG scheduler, agents, independent evidence verifier and SQLAlchemy transactions. A Vercel Function executes the graph while the browser watches. After deployment the Mac can be offline. No tunnel, Redis service, Azure subscription or purchased domain is needed.

## Execution differences

| | Local distributed | Hosted serverless |
|---|---|---|
| Scheduling | Redis Streams and independent workers with leases | One request awaits the scheduler. One active graph globally and one task at a time |
| AI | Pinned local Ollama or explicit test mode | Groq Free, `openai/gpt-oss-20b`, strict JSON, no fallback or cache |
| Persistence | Local PostgreSQL | Separate Neon Free PostgreSQL, same schema and task, message, event, evidence and token ledgers |
| Progress | WebSocket with replay | Authenticated event pages every two seconds for up to 80 seconds. Monitoring stops on terminal events or errors |
| Recovery | Worker reassignment, retries and reconciliation | One attempt. Committed results survive interruption. No automatic resumption of a running attempt |
| Scope | Full graph features and worker controls | Six fixed tasks maximum, three analyses, fail fast, 60 seconds from admission, 7,200 tokens |

The dashboard admits a run with `POST /api/v1/workflows/{id}/start`. On opening a queued run, the monitor sends an authenticated, CSRF-protected `POST /api/v1/workflows/{id}/execute`. Only the transaction that moves the run to RUNNING may execute it. The function awaits completion before replying. Read the workflow or results for the final outcome. A successful claim alone does not mean success.

Keep the tab open until the report appears. If disconnected, reopen the monitor. A queued run can still start before its deadline. A running invocation may be interrupted. A late execute request or the next successful admission closes expired work and charges outstanding reservations conservatively. A cancelled run rejects late results. There is no background timer while idle. A new run requires a fresh draft.

## Free-plan checklist

Use separate free-only accounts or projects with no paid billing, paid add-ons, automatic upgrades or shared inference traffic. Verify the dashboards first and stop if eligibility or hard exhaustion behavior is unclear. Never use a paid key. The confirmation flag below records operator verification. It cannot query subscription plans or protect against a later account upgrade.

- [Vercel Hobby](https://vercel.com/docs/plans/hobby) is for personal non-commercial use. Check remaining monthly allowances including 4 active CPU hours and 360 GB-hours of provisioned memory. Use Fluid compute and a 90-second [function limit](https://vercel.com/docs/functions/limitations). The FastAPI project serves the dashboard and API on the same origin. [Queues](https://vercel.com/docs/queues/pricing) include one million Hobby operations, with function compute counted separately. This deployment uses zero queue operations. A queue would add retries and require durable delivery handling.
- [Neon Free](https://neon.com/pricing) lists 100 CU-hours and 5 GB network transfer per project per month. Compute suspends at exhaustion. Storage exhaustion blocks growth. Check the actual storage allowance before creating the project. Keep scale-to-zero enabled and avoid uptime probes. Monitor database growth and export needed reports before reaching the limit.
- [Groq Free limits](https://console.groq.com/docs/rate-limits) list 10 requests/minute, 100/day, 8,000 tokens/minute and 200,000/day for this model. Check the organization's actual limits. [Structured output](https://console.groq.com/docs/structured-outputs) constrains syntax. The application independently validates values and verifies citations. Fixture lines and the performance hypothesis leave the database for Groq. Use public data only.

PostgreSQL serializes admission across all owners. Starts must be at least 120 seconds apart, with ten starts per rolling 24 hours. This permits at most 30 inference calls and 72,000 budgeted tokens per rolling day. Each call reserves 1,536 prompt tokens plus 768 completion tokens and rejects instructions over 1,024 bytes. The prompt allowance includes headroom for provider formatting. Reported overruns and HTTP 402/429 shut down further admissions for 24 hours from the call. The per-run deadline, conservative charging and single-attempt policy bound failures.

Vercel and Neon enforce their infrastructure quotas. The application cannot meter all provider-side usage in real time. Ordinary reads, failed logins, other projects and network traffic can exhaust allowances before the workflow cap. When PostgreSQL cannot commit a reservation, inference cannot start. Loss of service after sending a request can prevent its result from being saved. Wait for quota reset and reopen the monitor. Do not enable overages.

## Deployment

1. Select a dedicated Neon Free database near the function. Use a direct TLS connection for the small SQLAlchemy pool and migrations. Do not point local workers at this database. Use a dedicated Groq Free organization and server-only key.
2. In a private administrative environment set the following values, replacing placeholders. Generate an independent session secret with at least 32 random bytes. Use the final Vercel project hostname. Do not commit secrets, paste them into issues or expose them via Vite.

   ```dotenv
   IG_ENV=production
   IG_EXECUTION_BACKEND=serverless
   IG_DATABASE_URL=postgresql+psycopg://USER:PERCENT_ENCODED_PASSWORD@HOST.neon.tech/DB?sslmode=verify-full&sslrootcert=system
   IG_SESSION_SECRET=REPLACE_WITH_RANDOM_SECRET
   IG_GROQ_KEY=REPLACE_WITH_FREE_KEY
   IG_ALLOWED_ORIGINS=["https://YOUR-PROJECT.vercel.app"]
   IG_ALLOW_REGISTRATION=false
   IG_CONFIRM_FREE_ONLY=yes
   ```

3. From the repository root run `uv sync --locked`, `uv run --locked alembic upgrade head` and `uv run --locked alembic check`. Issue a private owner login with `uv run --locked python -m scripts.demo_access issue`. Run migrations once administratively, never on function startup. Revoke access with `uv run --locked python -m scripts.demo_access revoke EMAIL`.
4. Configure the same server variables for production only on a Hobby project. Use the repository root, [FastAPI preset](https://vercel.com/docs/frameworks/backend/fastapi), Node 24 for the web build and Python 3.12. Leave the output directory unset. The checked-in build command installs the locked frontend and builds the hosted dashboard into root `hosted_dist/`. The FastAPI entrypoint rejects local settings. Avoid previews with production secrets. Keep the default Vercel hostname and use an exact origin.
5. Verify the root page, `/api/v1/health/ready`, anonymous rejection on `/api/v1/auth/me`, closed registration and absent internal worker routes. Sign in, open Workflows → Repository template, and run it. Check three uncached Groq calls with reported usage, six task results, event replay, and independently verified evidence. Reload after signing in again to confirm persistence. Inspect all three usage dashboards before sharing access.

Local verification uses HTTP mocks for Groq and an isolated PostgreSQL test schema. Only a successful deployment and live provider call establish hosted operation.
