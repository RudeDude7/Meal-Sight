# Deployment: Render (backend) + Vercel (frontend)

What exists in the repo for this: `render.yaml` (repo root, a Render Blueprint), `mealsight/Dockerfile`,
`mealsight/.dockerignore`, `mealsight/frontend/vercel.json` and `mealsight/frontend/.env.example`.

## What is deployed (observed 2027-01-02)

Earlier versions of this file said no real deploy had happened. That is no longer true.

- **Frontend: Vercel, `https://meal-sight.vercel.app/`.** The live bundle is the build of commit **`c35b48d`** ("Rebuild the corpus
  with the new modifier rules", the current `origin/main`): building that commit with `VITE_API_BASE_URL` set to the Render URL
  produces the same asset names the site serves (`index-BNuaURJr.js`, `index-Dpi0GGtc.css`), and the live bundle has none of the
  later work (no upload privacy note, no `cookable` mode). Vercel serves the page with `Last-Modified: 2027-01-02 02:12:41 GMT`
  (2027-01-01 21:12 US Eastern), which is when this deployment was built.
- **Backend: Render (free Docker web service), `https://mealsight-api-5xs0.onrender.com`.** Asleep when first asked, it answered
  `/livez` after a 17 s cold start and `/health` reported `healthy`: the three MCP servers up (7, 28 and 11 tools), 250 recipes,
  Mistral and Groq up, start-up ready in 45 s. Its API has the same 52 operations as the current code, but
  `/api/recipes/by-ingredients` has no `mode` parameter, so it predates the work committed after `c35b48d`. The service does not
  report which commit it runs, and Render's deploy time and commit are in Render's dashboard, so the backend's exact commit is
  **not established from the outside**: the evidence is "no later than `c35b48d`, and not older than the corpus rebuild it
  reports (250 recipes)". Adding a commit id to `/health` would settle this next time.
- **Not checked from the repository:** the Render and Vercel dashboard settings (whether auto-deploy is on, the values of the
  environment variables). What the files say they should be is in `render.yaml` and below.

## Why Render, and the second provider change

The first target was Hugging Face Docker Spaces. Docker Spaces now require a paid plan, so the target moved to Render's
free tier. That is the second provider change this project has absorbed (the first was Mistral cutting its free API
tier mid-project, see the README). Moving cost little because the image is host-portable: the same `Dockerfile` runs on
any container host and only needed to honour `$PORT` (below). The Hugging Face config (a Space README with frontmatter
and a bundle script) was deleted rather than kept as dead files; it is in git history, and the only things a Space
needs beyond this image are that frontmatter (`sdk: docker`, `app_port: 7860`) and a paid plan.

## Verification status

Everything below that is marked verified was run with Docker Desktop (arm64) on the machine this was prepared on.
**Not verified: an actual deploy on Render.** Render's docs confirm the free instance is 0.1 CPU / 512 MB, 750 free
hours per workspace per month, and spin-down after 15 minutes without traffic; what was not exercised is the real wake
time, its port-detection timeout and a real build there. See "Cold start" for what was emulated and what that
suggests.

- Image: 691 MB. Build 7 to 24 s cached, 66 s cold (measured on the earlier, smaller image; the bytecode precompile below
  added about 75 MB).
- With `PORT=10000` (what Render sets), on the final image: uvicorn logs `Running on http://0.0.0.0:10000` and nothing
  listens on 7860; first `/livez` at 6.7 s, `/health` healthy with 7, 28 and 11 MCP tools and 250 recipes; a full
  photo-plus-text recommendation completed in 61.8 s over a WebSocket (63 messages, longest gap 2.53 s). With `PORT`
  unset it behaves as before (port 7860, first `/health` at 7.0 s).
- Keys are passed only as environment variables; the image has no `.env` and no key. The recipe database is built at
  image build time. The pantry is loaded from the fixture when the container starts (88 rows; content hash
  `943fc298df17`, see docs/CI.md for the equivalence with the baseline's recorded hash), not at build time, so it is never older than the container.

## How it is put together

- **Backend** (Render web service, Docker runtime, free plan): FastAPI + WebSocket, three MCP servers as stdio
  subprocesses, one uvicorn worker, listening on `$PORT` (default 7860 when unset).
- **Frontend** (Vercel): static Vite build, `VITE_API_BASE_URL` pointing at the Render service, SPA rewrite so deep
  links work.
- **Secrets** exist only as environment variables set in the Render dashboard (`sync: false` in `render.yaml` means
  Render asks for them and they never enter git). Placeholder keys exist for the seeding `RUN` step only and are not
  `ENV`.

## What changed for Render

- **`$PORT`.** Render sets `PORT` (10000 by default). The Dockerfile's `CMD` is now
  `sh -c "exec .venv/bin/uvicorn ... --port ${PORT:-7860} ..."`: the shell expands the variable (an exec-form `CMD` cannot),
  `exec` keeps uvicorn as the main process so it receives the stop signal, and the 7860 fallback keeps a plain
  `docker run -p 7860:7860` unchanged. The app itself has no port setting.
- **`GET /livez`.** A liveness-only endpoint, and Render's `healthCheckPath`. `/health` also probes the model providers
  and returns 503 when one is down, which is right for a visitor-facing status but would make the host restart a healthy
  service during a provider blip.
- **Bytecode precompiled at build.** `PYTHONDONTWRITEBYTECODE` is set, so nothing was ever cached: every start recompiled
  every imported module in four processes. Compiling at build halved startup CPU (12.8 to 6.3 CPU-seconds measured with
  the container's own cgroup counter) and cut startup from about 7 s to about 4.2 s on a normal machine.
- **Configurable MCP timeouts.** The API waited a fixed 15 s for each MCP server to start and exited at boot if one was
  late. They are now settings (`MCP_STARTUP_TIMEOUT_SECONDS`, `MCP_CALL_TIMEOUT_SECONDS`, defaults unchanged), and
  `render.yaml` sets 600 and 300.
- ffmpeg is not installed: no backend code calls it.

## Decisions

- **Ephemeral storage: the demo resets.** Free instances lose runtime writes on restart or spin-down. Every start is
  the same fresh copy of the image: pantry edits, meal history and profile changes are temporary, and the frontend's
  demo notice says so. No persistent disk.
- **The pantry is loaded at startup, not build.** Pantry expiry counts from each row's `added_date`; loading it at build
  stamped every row with the deploy date, so a demo aged from its last deploy (chicken, a 2-day item, was waste two
  days after a deploy). `DEMO_RESET_ON_STARTUP=1` (set in the Dockerfile) makes the API load
  `test_data/demo_pantry.json` as it starts, before the MCP servers, so every spin-up begins with nothing expired. A
  restart of the same container within `DEMO_RESET_KEEP_HOURS` (12) keeps what visitors added, found by a marker file
  written next to the databases; a new container has no marker, so it always resets. On Render a spin-down discards
  the container, so every wake-up is a cold start and the marker never matters. Unset locally: a developer's own
  pantry is never replaced by starting the API.
- **One worker.** The provider rate limiter and the MCP client manager are per process; a second worker would double the
  request rate the provider allows and cause 429s.
- **`--proxy-headers`.** Render sits behind a proxy; without it every visitor shares one client IP and the per-client
  submission limit (10/minute) would be global.

## The rate limit is a deployment constraint

At 2 provider requests a minute (measured, see the README), the whole deployment shares one limiter. A text-only
recommendation makes 2 requests and a photo one makes 3; the first two start at once (the provider accepts a burst of two) and
each further request waits until the oldest of the last two is a minute old. (The timings in this paragraph were
measured before 2026-12-30, when requests were spaced 30 s apart; a lone request is now about 3 s.) Two simultaneous text-only visitors against the container: A finished at 61.6 s and B at 91.8 s, and
`/health` reported `active_runs: 2` then `1` then `0`. Concurrent runs queue; they do not fail.

Disclosed before the visitor waits: the Home page shows a "Free demo, so it is slow" notice built from `GET /health`
(`demo.seconds_between_requests`, `demo.active_runs`), derived from the live limiter and the running sessions.

## Cold start (spin-down and wake)

Render's free tier spins a service down after 15 minutes without traffic and starts it again on the next request. The
figure given for that wake was about 50 seconds. **That figure was not measured here, and an emulation suggests it may be
optimistic for this app.**

Emulation: `docker run --cpus=0.1 --memory=512m` (assuming a free instance is about a tenth of a CPU and 512 MB, which
should be confirmed in the Render dashboard):

| CPU share | Importing one MCP server | Importing the API |
|---|---|---|
| 1.0 | 1.6 s | 0.7 s |
| 0.25 | 10.3 s | 5.4 s |
| 0.1 | 58.3 s | 27.3 s |

- With the old 15 s and then a 180 s startup timeout the container exited at boot (`Timed out while waiting for
  response`), which is why the timeouts are now configurable.
- With 600 s: **first `/livez` after 279 s, first healthy `/health` after 284 s, about 4.7 minutes**, memory about 290 to
  300 MB of 512 MB (no OOM). Once up, a full photo recommendation completed in 75 s (longest gap between messages 10 s:
  CPU starvation delays the first message and the heartbeat).
- On a normal machine the same image starts in about 4 to 7 s.

So on a free instance with roughly a tenth of a CPU, expect minutes to become fully healthy, not 50 seconds. That would
have broken the deploy, because uvicorn used to open its port only after the application was imported and the MCP servers
were up. So the port now opens first:

- **Stopping.** Render sends SIGTERM on every deploy and kills what has not exited. uvicorn answers by closing its
  connections and waiting for every running request task before it runs the app's shutdown (the MCP servers, the
  databases). A WebSocket handler that waits only for the next message of a silent run used to keep that wait going
  forever (reproduced: tests/test_api/test_shutdown.py), so the process was killed mid-way. The handler now also
  watches for the client going, the lifespan bounds the MCP shutdown (15 s), and the CMD passes
  `--timeout-graceful-shutdown 15`, so a stop signal ends the process in bounded time whatever is connected.
- `mealsight.api.boot:app` (the Dockerfile's entry point) is a standard-library-only ASGI front door. uvicorn binds within
  seconds; the real application is imported on a background thread and takes over when ready.
- The real application's lifespan now starts the MCP servers in the background (`mealsight/api/startup.py`), retrying a
  failed attempt (3 attempts, 20 s apart) and logging each failure.
- `/livez` answers as soon as the process is up. `/health` has three distinct answers: `starting` (HTTP 200 on purpose, so
  a health check does not restart a container that is only warming up), `healthy`, and `failed` (HTTP 503, with the last
  error and the attempt count, so a server that never comes up is visible, not silent). An import failure (for example a
  missing key) is also reported as `failed` instead of crashing the process.
- A request that needs the servers before they are up gets `503` with `Retry-After: 10` and the normal error body
  `{"code": "service_starting", "message": "MealSight is still starting its components ... Nothing is wrong; try again
  shortly."}`; WebSocket connections during loading are closed with 1013 (try again later).

Re-measured on the emulated 0.1 CPU / 512 MB instance, from `docker run`:

| Event | Before (app awaited the servers) | After (port first) |
|---|---|---|
| First `/livez` 200 | 59.6 s (import) to about 280 s | **15.8 s** |
| `/health` reports `starting` | not reachable | 19.2 s |
| `/health` fully healthy (7, 28, 11 tools) | about 284 s | 309.1 s |
| Peak memory during startup | about 300 MB | **289 MiB of 512** (sampled every 1.5 s) |

A recommendation submitted during initialization got `HTTP 503` in 0.11 s while the application was still loading and in
2.3 s once it was loaded but its servers were still starting (the 2.3 s is CPU starvation), both with `Retry-After: 10`
and the body above. Total time to healthy did not improve (it is CPU-bound either way); what changed is that the process
answers from the start, so a port-detecting host sees an open port and a visitor sees an explanation. On a normal
machine: first `/livez` 2.8 s, healthy 5.8 s.

**What the frontend does while waiting.** Verified in a real browser against the 0.1 CPU container: the generic waking
notice first, then "The server is up and still starting its components ... this can take several minutes" as soon as
`/health` reports `starting`, no error text at any point, and the notice cleared by itself when the servers came up. It
needed one change: before, any answer containing a health report counted as ready; `starting` and `failed` are now their
own states (`failed` shows a distinct notice and keeps submit disabled). Verified separately in a real browser with a proxy
simulating a 50 s wake, three ways:
the host holding the first request, the host answering 503 with an HTML wake page, and nothing listening at all. In all
three: a "waking up" notice appears within about 4 s (immediately for a 503 or refused connection), with a ticking
counter and a plain explanation ("the free host stops this demo when nobody has used it for a while, and it is
starting it again. That takes about a minute"); no error text ever appeared; the submit button stays disabled with a
reason; and the page unlocked by itself 0.4 s (held), 4.4 s (503) and 4.4 s (refused) after the backend became
available. Past 90 seconds the message changes to "Still starting. The free host gives this demo very little CPU, so a
cold start can take several minutes", checked with a 110 s wake. It never gives up and never needs a reload.

## CORS and the WebSocket

`CORS_ALLOWED_ORIGINS` (a JSON array) controls REST; set it to the Vercel origin. Verified: a preflight from an allowed
origin gets `access-control-allow-origin`, another origin gets `400 Disallowed CORS origin`, and a full recommendation
ran from a browser on a different origin including the cross-origin WebSocket upgrade. CORS does not cover WebSocket
upgrades and the backend does not check `Origin`: see `docs/KNOWN_ISSUES.md` item 3. Vercel preview deployments have
different origins and are blocked unless added to the list.

## Instance-hour budget and keep-alive

Render's free tier gives each **workspace** 750 free instance hours per calendar month (shared by every free service in
it), and a free web service that gets no inbound traffic for 15 minutes spins down; a spun-down service does not use
instance hours. Render's docs say a spin-up takes about a minute; for this app on 0.1 CPU the emulation above suggests
longer.

**Keeping it awake all day does not fit with margin:**

- 24 h x 31 days = **744 hours** of the 750, leaving 6. A second free service in the workspace, or a few redeploys
  and restarts, would use them up.
- If the allowance is exceeded, Render **suspends all free web services in the workspace until the start of the next
  month**; the hours reset to 750 and unused hours do not roll over. A suspended demo is down for everyone, however many
  visitors arrive.

**Plan: ping 8am to 8pm US Eastern only.**

| Quantity | Hours |
|---|---|
| Pinged window: 12 h/day x 31 days | 372 |
| Idle tail before spin-down: 0.25 h (15 min) x 31 days | 7.75 |
| **Scheduled total** | **about 380** |
| Left of 750 | about 370 (49%) |

Visitors outside the window also wake it and keep it up for at least 15 minutes plus the start-up time, so they cost
roughly 0.3 to 0.5 hour each: even 100 such visits in a month is 30 to 50 hours. A 30-day month is about 367 hours
scheduled. Outside 8am to 8pm the service sleeps, so **a visitor at 2am waits for a cold start**; the frontend's waking
notice covers that (see "Cold start"). The first ping at 8:00 itself wakes the service, so it is not warm until a few
minutes after 8:00; starting the window at 7:50 would cost about 5 more hours a month.

**Setup, using the workflow in this repo** (`.github/workflows/keepalive.yml`, a request to `/livez` every 5 minutes
inside the window, nothing outside it):

1. GitHub repository, Settings, Secrets and variables, Actions, **Variables**, New repository variable:
   `RENDER_URL` = your Render service URL (https, no trailing slash).
2. Actions tab, "Keep-alive (8am to 8pm Eastern)", **Run workflow** once. Success: the log shows
   `GET /livez -> HTTP 200` (or "No answer within 60 s" if the service was asleep, which is the wake request doing its
   job; run it again in a few minutes).
3. Leave it. Without `RENDER_URL` it does nothing.

Why `/livez`, not `/health`: `/livez` touches nothing (no providers, no database); `/health` probes both model
providers and calls an MCP server, which is wasted work on a 0.1 CPU instance. The workflow's cron covers the UTC hours
that can fall inside 8am to 8pm Eastern in either daylight-saving state and the step checks the real Eastern hour, so the
window is exact all year. Limits of this approach: GitHub's schedule can be delayed by minutes (hence every 5 minutes
against a 15-minute spin-down), and GitHub disables scheduled workflows after 60 days without repository activity (re-enable
in the Actions tab). The cron fires 156 times a day (every 5 minutes across 13 UTC hours); runs outside the window exit in seconds, but each
billed run rounds up to a minute, so in a private repository this can exceed the free Actions minutes (about 4,800 a
month against 2,000). A public repository is not charged.

**Alternatives (not verified).** A free external monitor can hit `/livez` instead: UptimeRobot's free plan checks every 5
minutes, and cron-job.org runs jobs as often as every minute for free. I could not confirm from their public pages that
either supports restricting requests to certain hours of the day in a time zone, so check that before relying on one;
without a time window a monitor keeps the service up 24/7, which is the 744-hour case above.

**Other Render behaviours to expect, whatever the pinger does:**

- Render "might restart a Free web service at any time", so a short outage (up to the roughly five-minute start measured
  in emulation) can happen even while it is being pinged. Everything a visitor saved is lost at each restart, as at each
  spin-down. The frontend shows the waking notice for these too.
- Render's docs say it may suspend a free web service that initiates "an uncommonly high volume of traffic over the public
  internet", and list invoking external APIs as an example (no numeric threshold is given; the fix they offer is a paid
  plan). This demo calls model APIs, but at the provider's 2 requests a minute limit its outbound volume is tiny; it is
  noted here because the keep-alive and the demo notice both exist to keep that volume low.

## Final deployment checklist

Follow in order. Each step says what success looks like and the most likely failure. The repo is
`RudeDude7/Meal-Sight`. It was written BEFORE the first deploy, from local and emulated runs, so "success" describes what
those predicted; the deployment it describes now exists (see "What is deployed" above), and that section is what was
observed on the live services.

**0. Before you start.** Push the branch to GitHub; have your Render and Vercel accounts and the three API keys ready.
Success: `render.yaml` is visible at the **root** of the repository on that branch on github.com. Likely failure:
`render.yaml` missing from the pushed branch, so Render finds no Blueprint.

**1. Render: New, then Blueprint.** render.com, connect GitHub, choose the `Meal-Sight` repository and branch. Success:
Render lists one service, `mealsight-api`, runtime Docker, plan Free, and asks for environment values. Likely failure:
"no render.yaml found" (step 0) or the Render GitHub app has no access to this repository (grant it under GitHub
settings).

**2. Enter the secrets.** Paste `MISTRAL_API_KEY`, `GROQ_API_KEY`, `OPENWEATHER_API_KEY`. For `CORS_ALLOWED_ORIGINS` enter
`[]` for now (it is set properly in step 7). Success: all four accepted; `MCP_STARTUP_TIMEOUT_SECONDS` (600) and
`MCP_CALL_TIMEOUT_SECONDS` (300) are pre-filled from the file. Likely failure: a mistyped key. A trailing space or
newline is stripped by the app, but a wrong key is **not** shown by `/health` (it only checks that the providers answer,
and a 401 counts as answering); it shows up later as a failed recommendation. Check a key with
`cd mealsight/backend && PYTHONPATH=. uv run python -m eval.preflight` before pasting it.

**3. Apply and wait for the build.** Success: the build log ends with the image pushed and the deploy log shows
`Uvicorn running on http://0.0.0.0:10000`; the service page says Live. The port opens within seconds of the container
starting (15.8 s emulated at 0.1 CPU). The first build time on Render was not measured. Likely failure: a build error
(read the log; the build runs the same steps verified locally with Docker), or the deploy marked failed for not opening a
port. The latter should not happen with the current entry point, which binds first and loads behind it; if it does,
confirm the instance type is the Free one and read the log.

**4. Check `/livez`, then `/health`.** Open `<service-url>/livez`: success is `{"status":"alive"}`. Then
`<service-url>/health`: success is eventually `"status": "healthy"`, three MCP servers `up` with 7, 28 and 11 tools (recipe_engine, pantry_manager, user_intelligence),
`recipe_count` 250. Before that it reads `"status": "starting"` (HTTP 200, and normal for minutes on 0.1 CPU; emulated
time to healthy was about 5 minutes). Likely failure: `"status": "failed"` with `startup.last_error` naming what broke
(for example a missing key: "Missing required environment variable(s)"), or Render's own "service waking up" page if it
spun down in the meantime. Copy the service URL now (it can carry a suffix if the name was taken).

**5. Vercel: import the project.** vercel.com, Add New, Project, import `Meal-Sight`. Set **Root Directory** to
`mealsight/frontend`. Framework should show Vite; the build command and the single-page-app rewrite come from
`frontend/vercel.json`. Do not deploy yet if you can set the variable first (step 6). Success: the settings page shows
Root Directory `mealsight/frontend`. Likely failure: Root Directory left at the repository root, so Vercel finds no
`package.json` or builds the wrong thing.

**6. Set `VITE_API_BASE_URL`.** Environment variables: `VITE_API_BASE_URL` = the Render URL from step 4, **https, no
trailing slash**, for Production and Preview. Deploy. Success: the build passes and the site loads. Likely failure: the
variable set after the build ran without a redeploy (it is baked in at build time), a trailing slash, or `http://`. The
symptom of a missing value is that the page asks its own domain for `/health`, gets Vercel's page instead of a health
report, and shows the waking notice forever.

**7. Set `CORS_ALLOWED_ORIGINS` on Render.** Copy the production domain Vercel assigned. In Render: the service,
Environment, set `CORS_ALLOWED_ORIGINS` = `["https://<your-project>.vercel.app"]` (JSON, exact origin, no trailing
slash), save; Render restarts the service. Success: after the restart and warm-up, the browser console shows no CORS
errors. Likely failure: a trailing slash or `http://` in the value (the match is exact), or testing from a Vercel preview
URL, whose origin is different and not in the list.

**8. End-to-end check.** Open the Vercel URL. Success, in order: the page loads (if the service was asleep, the "waking
up" notice appears with a counter and clears by itself); the Home page shows the "This is a free demo:" notice (with the
provider's requests-a-minute figure once `/health` has reported it, and a "Why the wait?" disclosure); a deep link such as `/pantry` loads directly; a text-only request ("What can I cook for dinner tonight?
Something light.") runs through the pipeline in about 30 seconds and ends with a recommendation; the browser's network tab
shows the WebSocket on `wss://<service>.onrender.com/ws/...`. Likely failures: a deep link returning 404 (the Root
Directory in step 5, so `vercel.json` was not used); the WebSocket failing with a mixed-content or connection error (an
`http://` base URL, step 6); a 503 `service_starting` message (the servers are still warming up; wait and retry).

**9. Optional: the keep-alive.** Set the `RENDER_URL` repository variable and run the workflow once (see "Instance-hour
budget"). Success: `GET /livez -> HTTP 200` in the log. Likely failure: the variable has a trailing slash or a typo.

**10. Record the result.** Put the live URL near the top of the README and note the date it was last checked; a cold link
takes minutes, so keep the demo GIFs in the README as the reliable view.

## Other hosts

The same `Dockerfile` should run anywhere that runs a container and injects `PORT` and the environment variables. For
Hugging Face Docker Spaces specifically (paid plan required now), add a README with the frontmatter `sdk: docker` and
`app_port: 7860` at the root of the Space repo; the default 7860 fallback already matches it. That path was prepared and
never deployed.

## Known limits of this deployment

- No Render deploy has been run (see the top of this file).
- Becoming fully healthy on a free instance can still take about five minutes if its CPU share is as small as assumed.
- `/health` answers `starting` with HTTP 200 on purpose; a monitor that treats any 200 as healthy will not notice a slow
  start (read the `status` field).
- Everyone shares one pantry, one profile and one rate limit; there is no authentication.
- Because storage is ephemeral, nothing a visitor saves survives a restart or spin-down.
- On a very small CPU share the first start after a spin-down can take minutes.
- Outside 8am to 8pm Eastern the service sleeps (see the instance-hour budget), so a visitor then waits for a cold start.

## A first start on an empty data directory

The app creates its three databases itself, one after the other, before anything else touches them, so a deployment with no `data/` starts (it used to fail with "no such table" and then "database is locked"). The recipe database is still empty until `seed_all --from-snapshot` has run, which `/health` reports as `recipe_database.status: "down"`; placeholder keys make `/health` read "degraded" (the providers are "down") but let the app start, seed and be browsed. See KNOWN_ISSUES #33.
