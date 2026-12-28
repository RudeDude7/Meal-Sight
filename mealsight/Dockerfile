# MealSight backend image. Host-neutral: it runs on Render (see render.yaml and docs/DEPLOYMENT.md), and the same
# image has run unchanged with a different PORT locally. Build context is this folder (mealsight/).
#
#   docker build -t mealsight-api .
#   docker run --rm -p 7860:7860 -e MISTRAL_API_KEY=... -e GROQ_API_KEY=... -e OPENWEATHER_API_KEY=... \
#       -e CORS_ALLOWED_ORIGINS='["https://your-app.vercel.app"]' mealsight-api
#
# Secrets are supplied ONLY as environment variables (the host injects them at runtime). The image holds no
# .env file and no key. The databases are built at IMAGE BUILD time from committed fixtures, so a container
# starts with no pre-existing data and still has the same recipes and demo pantry every time.
#
# A free host's filesystem is ephemeral: anything the app writes while running (pantry edits, meal history,
# profile changes) is lost when the service restarts or spins down and wakes, because each start is a fresh
# copy of this image. That is the intended behaviour for a public demo: it resets to a known state.

FROM python:3.11-slim

# procps (pgrep) is used by the pantry reset guard. ffmpeg is deliberately NOT installed: no backend code calls
# it (voice memos are validated with mutagen and transcribed by Groq's API), and removing it saved ~420 MB.
RUN apt-get update \
    && apt-get install -y --no-install-recommends procps ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.11.16 /uv /usr/local/bin/uv

# Run as a non-root user (UID 1000, which is also what Hugging Face Spaces requires).
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

# Same layout as the repo: settings resolves data/ and .env relative to the folder above backend/.
WORKDIR /home/user/app
COPY --chown=user backend/pyproject.toml backend/uv.lock backend/
RUN cd backend && uv sync --frozen --no-dev --no-install-project

COPY --chown=user backend/ backend/
COPY --chown=user scripts/reset_demo_pantry.py scripts/
COPY --chown=user test_data/demo_pantry.json test_data/demo_pantry_amounts.json test_data/
RUN cd backend && uv sync --frozen --no-dev \
    # PYTHONDONTWRITEBYTECODE is set, so nothing is compiled at runtime: precompile everything now. Without this
    # every start recompiles every imported module in four processes (the API plus three MCP servers), which
    # measured about 12.8 CPU-seconds, far too slow for a host that gives a service a tenth of a CPU.
    && .venv/bin/python -m compileall -q mealsight

# Build the recipe database. Placeholder keys exist only for this RUN (Settings refuses to import without them);
# they are not ENV, so they are not in the running container. No network, no API call.
# The demo PANTRY is deliberately not loaded here: pantry expiry counts from each row's added_date, so a pantry
# loaded at build time would age from the deploy date. The API loads it from test_data/demo_pantry.json every time
# a container starts (mealsight.seed.demo_pantry), so a spin-up always begins with nothing expired.
RUN cd backend \
    && MISTRAL_API_KEY=build-placeholder GROQ_API_KEY=build-placeholder OPENWEATHER_API_KEY=build-placeholder \
       .venv/bin/python -m mealsight.seed.seed_all --from-snapshot
ENV DEMO_RESET_ON_STARTUP=1

WORKDIR /home/user/app/backend
# The entry point is mealsight.api.boot:app, a tiny front door that opens the port within seconds and imports the
# real application on a background thread. Importing the real app alone measured about a minute at 0.1 CPU, and a
# host that waits for an open port could time the deploy out in that gap.
# The listening port comes from $PORT (Render sets it, to 10000 by default) and falls back to 7860, so a plain
# `docker run -p 7860:7860` behaves exactly as before. `sh -c` is needed to expand the variable, and `exec` keeps
# uvicorn as the main process so it receives the host's stop signal.
EXPOSE 7860

# ONE worker on purpose: the provider rate limiter and the MCP client manager are per-process, so a
# second worker would double the request rate the provider allows and trip its 429s.
# --proxy-headers: the host sits behind a proxy; this makes the per-client submission limit see real IPs.
CMD ["sh", "-c", "exec .venv/bin/uvicorn mealsight.api.boot:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1 --proxy-headers --forwarded-allow-ips '*' --timeout-graceful-shutdown 15"]
