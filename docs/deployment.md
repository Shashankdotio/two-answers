# Deployment status and options

**Status: no public deployment yet.** Nothing is deployed, and no paid or card-backed service is used.
The supported way to run TwoAnswers today is on your own machine (see the README). This page records
what was checked so that a deployment can be decided honestly later.

## Running locally

This is for development on your own machine, not for Vercel. Follow the quick start in the
[README](../README.md): the API on port 8000 and the web app on port 3000, with AI settings (if any)
in `apps/api/.env`. Local uploads allow 5 MB per table and 20 MB in total.

## What the backend needs

- Python 3.13+ (tested on 3.13 and 3.15) with FastAPI/uvicorn, DuckDB (about 40 MB wheel) and multiprocessing **spawn** (each
  evaluation runs in a short-lived worker process that lowers its own `RLIMIT_CPU`, `RLIMIT_FSIZE`,
  `RLIMIT_NOFILE`).
- A writable `/tmp` (job directories, up to a few hundred MB while a job runs).
- About 400 MB RAM per concurrent evaluation (1 GB is comfortable for 2-3), and enough CPU to finish a
  typical job inside the 10 s deadline.
- Request bodies up to `TWOANSWERS_MAX_BODY_BYTES` (default 32 MiB) and requests of up to about 30 s.
- Outbound HTTPS to the LLM provider (only needed for AI planning).
- Locally and on self-managed hosts, the web server forwards `/api/*` to the backend via `API_URL`
  (`apps/web/next.config.mjs`), read when the web app is **built**; it accepts 32 MB bodies, matching the
  API. Vercel routes `/api/*` through `vercel.json` instead.

## Findings (docs read on 2026-12-25, no payment method allowed)

| Option | Result |
|---|---|
| Hugging Face Spaces (Docker) | Docker Spaces require a paid plan (PRO) to create. **Not free.** |
| Render free web service | 0.1 CPU / 512 MB, sleeps after 15 min. **Too small**: the 10 s deadline and the RAM needs are not met. |
| Railway | Free plan 0.5 GB RAM; the 1 GB trial lasts 30 days. **Too small / temporary.** |
| PythonAnywhere free | 512 MiB disk, outbound whitelist unverified. **Does not fit.** |
| Google Cloud Run, Fly.io, Koyeb | Need a payment method. **Excluded by decision.** |
| Vercel Hobby (Python function) | Free; a card is not stated as required (inferred, not confirmed). 2 GB / 1 vCPU, 300 s. **Plausible but unverified**, see below. |

### The one plausible candidate: Vercel Hobby

Gaps that cannot be settled from documentation alone and need a trial deploy (free, no card, but it
needs the owner's explicit go-ahead because it creates an account resource):

1. Request bodies are limited to **4.5 MB**. The web app now limits tables to 4 MB on Vercel builds.
   Leave `TWOANSWERS_MAX_BODY_BYTES` unset there (see below).
2. Whether spawning worker processes with `multiprocessing` works in that runtime, and whether `setrlimit`
   is permitted there.
3. `/tmp` size and cold-start time.
4. Rate limits and the daily AI budget are in memory per instance; with several instances they are only
   approximate. The provider's own quota is the hard cap.

If (2) fails, the architecture would not be changed to fit the host; deployment would stay deferred.

## Practical alternatives until then

- **Run locally / bring your own key** (supported): README quick start.
- **Demo mode**: the demo workspace needs no AI call and exercises plan review, approval and
  deterministic verification, including the join fan-out failure.
- **Screen recording or screenshots** of the local app for a portfolio page.
- A later paid-free-tier-with-card host (Cloud Run etc.) remains possible if that decision changes; the
  self-managed settings below would apply.

## Vercel Hobby preview deployment (prepared, not yet tried)

These steps are for Vercel only. None of the local or self-managed commands apply.

`vercel.json` defines two services from this one repository: `apps/web`, and `apps/api` for `/api/*`.
`apps/api/.python-version` selects Python 3.13.

**Leave these unset on Vercel Hobby:**

- `TWOANSWERS_MAX_BODY_BYTES`. The platform's 4.5 MB request limit already applies. Lowering the API's
  limit to 4,000,000 would reject uploads the web app accepts, because each request also carries the SQL
  and rules.
- `API_URL`. `vercel.json` routes `/api/*` to the API service.

### 1. First preview, with no AI settings

Import the repository through Git, keep the dashboard Root Directory at the repository root, and deploy
the branch as a preview. Deploying through Git leaves `apps/api/.env` behind.

**Do not add Groq or any other AI environment variable yet** (`LLM_*`, `GROQ_API_KEY`,
`TWOANSWERS_AI_*`).

### 2. Worker test (go / no-go)

- [ ] Both services built, and the Python entrypoint `app.main:app` was found.
- [ ] The demo verifies: PASS, then FAIL with "Try a common mistake". This proves worker processes
      start. **If it does not, stop** and read the function logs; add nothing else.
- [ ] My data says "Up to 4 MB in total". If not, system environment variables are not exposed at
      build time: set `UPLOAD_LIMIT_BYTES=4000000` and redeploy.

### 3. AI settings, only after the worker test passes

Add these, with the key stored as a Secret, then redeploy and try one real question:

```
LLM_PROVIDER=groq
LLM_MODEL=qwen/qwen3.8-27b
LLM_API_KEY=<secret>
TWOANSWERS_AI_DAILY_CALLS=40
TWOANSWERS_AI_RATE_LIMIT_REQUESTS=3
TWOANSWERS_MAX_CONCURRENT_EVALUATIONS=2
TWOANSWERS_DISABLE_API_DOCS=true
```

### 4. Before it is publicly accessible

- [ ] **Add the Vercel firewall rate-limit rule** for paths starting `/api/`, counted by IP (for example
      60 requests per 10 minutes). Hobby includes one such rule.
- [ ] Only then merge to `main` or otherwise make a deployment public. The production address is public
      and the app has no login.

The app's own rate limits and AI budget are counted per instance and reset on restart, so the firewall
rule and the provider's quota are the real limits. Vercel Hobby is for non-commercial use only.

## Self-managed hosts (not Vercel)

The settings and commands in this section are for a server you run yourself. Do not use them on Vercel.

```
LLM_PROVIDER=groq
LLM_MODEL=qwen/qwen3.8-27b
LLM_API_KEY=<server-side secret, never in the frontend or the repo>
TWOANSWERS_AI_DAILY_CALLS=40
TWOANSWERS_AI_RATE_LIMIT_REQUESTS=3        # per IP ...
TWOANSWERS_AI_RATE_LIMIT_WINDOW_SECONDS=3600
TWOANSWERS_AI_MAX_CONCURRENT=1
# Leave TWOANSWERS_MAX_BODY_BYTES at its default unless your own proxy accepts less.
TWOANSWERS_MAX_CONCURRENT_EVALUATIONS=2
```

Run uvicorn with `--proxy-headers --forwarded-allow-ips=<proxy address>` so per-IP limits see client
addresses. Check the Linux-only isolation tests (`tests/test_isolation.py`, skipped on macOS) on the target
platform before relying on it. Free-tier model quotas can run out; the UI then shows a friendly
"temporarily unavailable" message and points to the manual rule; the demo keeps working.

Also set `TWOANSWERS_DISABLE_API_DOCS=true`. Start commands:

```bash
# API (apps/api)
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=<proxy address>
# Web (apps/web)
API_URL=https://your-api.example npm run build && npm start
```

The web server forwards `/api/*`, so the API sees the web server's address unless the proxy chain
passes client addresses through. Until it does, all visitors share one rate-limit bucket.

## Checklist before any public instance

- [ ] Authentication, or an accepted decision to run open with tight limits.
- [ ] Rate limits and the AI budget shared across processes, or a single API process.
- [ ] Client addresses verified end to end (see above).
- [ ] A script-restricting Content-Security-Policy (only framing, plugins and form targets are set today).
- [ ] `GET /examples/join-fanout/run` reviewed or removed: it is a legacy demo route with no rate limit.
- [ ] Linux run of the two skipped isolation tests; container memory and disk limits.
- [ ] CI for tests and dependency audits; request logging without request bodies.
- [ ] A live provider check (`python3 -m app.llm_check --full`) with the deployment's key.

## Known issue

A production web build has occasionally logged React error #418 (a hydration mismatch) on first load,
a few times in several hundred loads. React recovers by re-rendering. It has not been reproduced on
demand or on the development server, and the cause is unknown.
