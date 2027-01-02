# Security and privacy

What this project does with keys, data and strangers, stated from the code as it is. It is a demo built by one person,
not a hardened service. Nothing here has been audited by anyone else.

## If you use a deployed demo, you are agreeing to this

- **Your photos go to Mistral.** A fridge photo you upload is sent, as is, to Mistral's API (`api.mistral.ai`) so a vision
  model can name what is in it. The backend does not store the image (no code writes image bytes anywhere), but Mistral
  receives it, and what Mistral keeps or uses is governed by Mistral's terms, not by this project. This project cannot
  see or control that.
- **Your voice memos go to Groq.** Audio you record or upload is sent to Groq's transcription API (`api.groq.com`). The
  backend keeps only the transcribed text, not the audio.
- **Your typed request, and the transcript, go to Mistral** to be turned into constraints ("vegetarian, under 30
  minutes") and to write the recommendation's reasoning. Pantry contents and profile preferences can be part of what the
  model sees when it writes the reasoning.
- **Photo metadata is not removed.** The backend re-encodes only one odd camera format (MPO). Any other JPEG, with
  whatever EXIF it carries (which can include the location it was taken at), is sent unchanged. I found no code that strips
  location metadata. If that matters to you, strip it before uploading, or photograph something that is not your home.
- **Weather** is a request to OpenWeatherMap for one fixed configured location, not yours. No visitor data goes with it.
- **Recipes** come from a snapshot that is bundled; no visitor data goes to TheMealDB at run time.
- **Everyone shares one pantry, one profile, one history and one rate limit.** There are no accounts. Anything you add
  or change is visible to, and can be changed by, every other visitor. Do not put anything personal in the pantry
  or the profile.
- **Text you type is stored** in the app's database as interaction history (your request, the transcript, a short
  description of what the photo yielded, and the outcome), capped at 200 rows, oldest dropped first. On the
  free host that storage is **ephemeral**: it is wiped at every restart and spin-down, which is often.
- **The host sees traffic.** Render (backend) and Vercel (frontend) can see requests and keep their own logs.

If you are not comfortable with any of that, use the demo with typed text only, or run it yourself (README, "Run it"),
where your data goes only to the model providers you configure with your own keys.

## Keys and secrets

- The three keys (`MISTRAL_API_KEY`, `GROQ_API_KEY`, `OPENWEATHER_API_KEY`) live only in environment variables. `.env` is
  gitignored and is not in the image; the Blueprint declares them `sync: false`, so Render asks for them and they never
  enter git. The Docker build uses placeholder values for the seeding step only.
- The app refuses to start without them and trims stray whitespace. `/health` never prints a key; it only reports
  whether each provider answered. A wrong key is not detected by `/health` (a 401 counts as answering).
- The frontend bundle contains no key. The only deploy-time value in it is `VITE_API_BASE_URL`, which is a public URL.
- **Anyone who can reach the backend can spend your model quota.** There is no authentication, so the protections are
  limits, not identity: a per-client-address submission limit (10 a minute; behind Render's proxy, whether that address is the visitor's or the proxy's was not checked; a separate, higher cap on rejected uploads, 60), a
  size limit on uploads (10 MB image; the whole request is capped), and the provider's own rate limit (2 requests a
  minute on the current free tier), which is also what makes the demo slow. These limit damage; they do not prevent it.
  If a key leaks or is abused, rotate it at the provider and update the environment variable.

## No authentication, and what follows from it

- There are no users, sessions that mean anything, or permissions. The REST API will read and change the pantry, grocery
  list, profile and history for whoever calls it. This is a deliberate scope decision for a single-user demo
  (`docs/SCOPE_AND_TRADEOFFS.md`), not an oversight, and it is why the demo must not hold anything real.
- **CORS** (`CORS_ALLOWED_ORIGINS`) restricts which web pages' scripts may read REST responses in a browser. It is not
  access control: `curl` ignores it.
- **The WebSocket does not check `Origin`** (`docs/KNOWN_ISSUES.md`, item 3). CORS does not apply to WebSocket upgrades
  and the handler does not look at the header, so a page on any origin could connect. What it could get is limited: a
  socket carries one run's progress and result, and is addressed by a random version-4 UUID returned only to the client that
  started the run, so it cannot be guessed. The check is a small change (read the header before `accept()`); it is
  deferred because an exact allow-list would also reject non-browser clients and Vercel preview URLs.
- The early-boot responses (`/livez`, `/health` while starting) send `access-control-allow-origin: *`; they hold only
  public status text.

## Data at rest

- Three SQLite files (pantry, recipes, user intelligence) on the server's disk. Locally they are in `data/` (gitignored).
  No encryption. On the free host the disk is ephemeral.
- No image or audio bytes are stored. Logs (structured, to the console) record events, timings and counts, not request
  contents; I have not audited every log line for this, so treat "no content in logs" as the intent rather than a proof.

## The short version is on the page

A stranger about to upload a photo of their kitchen is told, before they choose anything, where it goes. Home shows
"Before you upload: photos go to Mistral and voice to Groq for analysis. This demo is shared and not private, ..." above
the photo and voice inputs, and the grocery photo capture shows the photo-only form of the same sentence before its
photo chooser. Both link to this document on GitHub (the link works once the document is pushed to `main`).

## Reporting a problem

Open an issue on the repository, or contact the author through the GitHub profile. Please do not post a live key in an
issue.
