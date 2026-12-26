# Deployment

TwoAnswers is live at **<https://two-answers.vercel.app>**. It is a public demonstration on Vercel's free
Hobby plan, not a production service. This page describes how that deployment works, how to run your own,
and what is not implemented.

## The live deployment

One repository is deployed as two services, defined in [`vercel.json`](../vercel.json):

| Service | Source | Serves |
|---|---|---|
| `web` | `apps/web` (Next.js) | Every page |
| `api` | `apps/api` (FastAPI, entrypoint `app.main:app`) | `/api/*` |

The API runs as a Python 3.13 function ([`apps/api/.python-version`](../apps/api/.python-version)) with a
maximum duration of 60 seconds. There is no database, queue or file storage.

**Checked on the live site on 2026-12-26:**

- The demo verifies correctly: PASS, then FAIL with "Try a common mistake". Each run uses its own isolated
  worker process.
- Uploaded CSV files are profiled, and their relationships are checked against the data.
- AI planning is switched on, using Groq with `qwen/qwen3.8-27b`. When the provider's quota runs out,
  planning pauses; the demo, profiling and manual rules do not depend on it.
- Uploads are limited to 4 MB in total, because Vercel rejects requests over 4.5 MB.
- API responses carry security headers and are not cached.
- `/docs`, `/openapi.json`, `/health` and `/examples/*` are not reachable, because only `/api/*` is
  routed to the API.

**Know before using it:**

- There are no user accounts. Anyone can use it, so do not upload sensitive or confidential data.
- The app's rate limits and daily AI budget are held in memory by each server instance. They reset on
  restart and are only approximate when several instances run. The AI provider's own quota is the hard cap.
- Vercel Hobby is for non-commercial use.

Environment variables and firewall rules are managed in the Vercel dashboard, not in this repository.

## Run it locally

Follow the [README](../README.md#run-it-locally): the API on port 8000 and the web app on port 3000, with
AI settings (if any) in `apps/api/.env`. Local uploads allow 5 MB per table and 20 MB in total.

## Deploy your own copy on Vercel

1. Fork the repository, import it in Vercel through Git, and keep the Root Directory at the repository
   root. Deploying through Git leaves any local `apps/api/.env` behind.
2. Deploy a preview without AI settings. Open the demo and check that it gives PASS, then FAIL with "Try a
   common mistake". If it does not, read the function logs before going further.
3. Check that My data says "Up to 4 MB in total". If it does not, set `UPLOAD_LIMIT_BYTES=4000000` and
   redeploy.
4. For AI planning, add your own key as a secret, with conservative limits:

   ```
   LLM_PROVIDER=groq
   LLM_MODEL=qwen/qwen3.8-27b
   LLM_API_KEY=<secret>
   TWOANSWERS_AI_DAILY_CALLS=40
   TWOANSWERS_AI_RATE_LIMIT_REQUESTS=3
   ```

5. Before sharing the address, add a firewall rate-limit rule for paths starting `/api/`, counted by IP (for
   example 60 requests per 10 minutes). The app's own limits are only approximate on this platform.

Leave these unset on Vercel:

- `API_URL`: `vercel.json` already routes `/api/*` to the API service.
- `TWOANSWERS_MAX_BODY_BYTES`: the platform's limit already applies, and a lower one would reject uploads
  the web app accepts.

## Run it on your own server

This setup has not been deployed or tested as a public service. The backend needs:

- Python 3.13 or later, and permission to start child processes.
- A writable temporary directory, up to a few hundred MB while a job runs.
- Roughly 400 MB of memory for each verification running at the same time.
- Outbound HTTPS to the AI provider, only if AI planning is used.

```bash
# API (apps/api)
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=<proxy address>

# Web (apps/web); API_URL is read when the app is built
API_URL=https://your-api.example npm run build && npm start
```

- Set `TWOANSWERS_DISABLE_API_DOCS=true` on a public server.
- The web server forwards `/api/*`, so the API sees the web server's address unless your proxy chain passes
  client addresses through. Until it does, all visitors share one rate limit.
- Run the test suite on the target platform first. Two isolation tests only run on Linux.

Every setting is listed in [`.env.example`](../.env.example).

## Not implemented

A production service would need these, and none of them exist today:

- [ ] User accounts and access control.
- [ ] Rate limits and an AI budget shared across server instances.
- [ ] Stored results, scheduling and alerts.
- [ ] Connections to databases or warehouses; data arrives as CSV.
- [ ] A Content-Security-Policy that restricts scripts. Only framing, plugins and form targets are set.
- [ ] Automated tests and dependency audits in CI.
- [ ] Monitoring and request logging.

If the API is exposed directly, without `/api/*` routing, also restrict `GET /examples/join-fanout/run`. It is
an early demonstration route without a rate limit.

## Known issue

A production web build has occasionally logged React error #418 (a hydration mismatch) on first load, a few
times in several hundred loads. React recovers by re-rendering. The cause is unknown.
