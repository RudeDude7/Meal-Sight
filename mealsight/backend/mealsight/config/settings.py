"""MealSight application settings, loaded from the environment (and `.env`).

Import-time behavior: instantiating the module-level `settings` singleton
fails fast with a `RuntimeError` naming the missing variable(s) if a
required secret isn't set, instead of letting a half-configured app start
and fail confusingly later on the first API call.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/mealsight/config/settings.py -> backend/mealsight -> backend -> repo root
REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = REPO_ROOT / ".env"
DEFAULT_DATA_DIR = REPO_ROOT / "data"


class RateLimitSpec(BaseModel):
    """A per-model rate limit, as reported by the provider's console for
    this account. Consumed directly by the rate limiter."""

    model_config = ConfigDict(frozen=True)

    rps: float
    tpm: int
    # How many requests the provider accepts in any one minute, when that is a measured burst allowance rather
    # than an even spacing: the limiter then allows that many at once and makes the next wait until the
    # oldest leaves the minute (a sliding window), which is what the provider enforces. None: the requests
    # are spaced 1 / rps apart (a token bucket of one), the safe reading when a burst has not been measured.
    window_requests: int | None = None


# MEASURED 2026-11-07 from live x-ratelimit response headers (python -m eval.preflight prints them), NOT
# copied from a console reading.
#
# RE-VERIFY THESE; DO NOT TRUST THEM. Mistral restructured its free tier mid-project. The original Phase 1
# console reading for ministral-8b-2512 was 3.13 RPS / 625,000 TPM. The live headers now say
# x-ratelimit-limit-req-minute: 2 and x-ratelimit-limit-tokens-minute: 40000, i.e. 2/60 = 0.0333 RPS and
# 40,000 TPM: about 94x fewer requests and 15.6x fewer tokens. Between those two readings the limiter here
# was pacing far too fast, which caused 429 retry storms, stalls and single-call hangs.
#
# whisper-large-v3-turbo (Groq): the 20-requests-a-minute figure is from the Groq console and is NOT
# exposed in response headers, so it is unverified. What the headers do show is x-ratelimit-limit-requests:
# 2000 (per day, one request refilling every 43.2 s), a ceiling this limiter does not model.
#
# MEASURED 2026-12-30: two tiny requests a second apart, then the x-ratelimit-remaining-req-minute header.
# The 2 a minute is a WINDOW, not a spacing: both were accepted at once and the header counted 2 -> 1 -> 0.
# The counter is per MODEL (ministral-3b-2512 and ministral-8b-2512 count separately). Hence window_requests.
#
# ministral-14b-2512 (added 2027-01-02, the vision model): live headers x-ratelimit-limit-req-minute: 2 and
# x-ratelimit-limit-tokens-minute: 40000, the same numbers as the 8b but a SEPARATE counter, so a photo call
# on the 14b does not spend one of the 8b's two slots. That separation is the reason it is the vision model
# (docs/SCOPE_AND_TRADEOFFS.md, "Which vision model"); the measurement is in docs/VISION_FINDINGS.md.
MODEL_RATE_LIMITS: dict[str, RateLimitSpec] = {
    "ministral-8b-2512": RateLimitSpec(rps=2 / 60, tpm=40_000, window_requests=2),
    "ministral-14b-2512": RateLimitSpec(rps=2 / 60, tpm=40_000, window_requests=2),
    "whisper-large-v3-turbo": RateLimitSpec(rps=20 / 60, tpm=0),
}


class Settings(BaseSettings):
    """Central configuration for the MealSight backend.

    Every field here is either a secret loaded from the environment, a
    benchmark-derived constant, or a tunable threshold — never business
    logic. See the class docstring on each section below for provenance.
    """

    model_config = SettingsConfigDict(
        env_file=str(DEFAULT_ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    environment: Literal["development", "production"] = "development"

    # --- Required secrets -------------------------------------------------
    mistral_api_key: SecretStr
    groq_api_key: SecretStr

    # --- Optional / deferred secrets ---------------------------------------
    openweather_api_key: SecretStr | None = None

    @field_validator("mistral_api_key", "groq_api_key", "openweather_api_key", mode="before")
    @classmethod
    def _strip_secret_whitespace(cls, value: object) -> object:
        """A key pasted into a CI secret or a .env file often carries a trailing newline or space. It is
        invisible, and it makes every authenticated call fail, so secrets are stripped at load time. A key
        that is only whitespace becomes empty, which the blank-secret check in load_settings rejects (or,
        for the optional weather key, which is treated as unset)."""
        raw = value.get_secret_value() if isinstance(value, SecretStr) else value
        if isinstance(raw, str):
            stripped = raw.strip()
            return stripped
        return value

    # --- Model configuration (benchmark-derived, see docs/VISION_FINDINGS.md) ---
    # Field names are ALL_CAPS by design, matching the Phase 1.1 spec exactly
    # (VISION_MODEL / EXTRACTION_MODEL / REASONING_MODEL / AUDIO_MODEL) — later
    # phases reference these names directly, so they need to be stable.
    # VISION_MODEL / REASONING_MODEL migrated 2026-10-16: mistral-medium-2505
    # (the original pick, F1 0.64) was retired by Mistral and the medium tier
    # is unavailable on this account's free plan (0 req/min on every medium,
    # small and magistral model). ministral-8b-2512 is the best reachable
    # replacement: B-conservative prompt, photo_01-05, 3 reps, temperature 0,
    # corrected scorer: mean F1 0.545 (stddev 0.075) under the benchmark
    # script's methodology, 0.529 (stddev 0.103) through the production
    # analyze_fridge_photo path. ministral-14b-2512 ties it (0.551 / 0.535).
    # (Rate limits: see MODEL_RATE_LIMITS; the 625,000 TPM / 3.13 RPS read here in Phase 1 is out of date.)
    # The model returns a stray trailing ``` fence
    # after its JSON; providers.mistral.strip_code_fences handles it (it did
    # not before 2026-10-16, which silently emptied every vision result).
    # Full history in docs/VISION_FINDINGS.md.
    # CHANGED 2027-01-02 to ministral-14b-2512, for availability and latency, NOT for recognition: on the 30
    # test photos the 14b scores F1 0.540 against the 8b's 0.551 (inside run-to-run noise), so it ties. Its
    # value is that it has its own 2-a-minute rate-limit bucket, so the photo call stops competing with
    # extraction and reasoning for the 8b's two slots. Qwen on Groq scored 0.094 higher but has a hard daily
    # cap of about 63 photos and was not chosen. Full comparison: docs/VISION_FINDINGS.md and
    # docs/SCOPE_AND_TRADEOFFS.md.
    VISION_MODEL: str = "ministral-14b-2512"
    EXTRACTION_MODEL: str = "ministral-8b-2512"  # limits: see MODEL_RATE_LIMITS
    # Same model as EXTRACTION_MODEL, so those two roles share one rate-limit bucket (vision has its own)
    # (see MODEL_RATE_LIMITS). 2026-10-16: end-to-end runs validated
    # against RecipeDecision with no repair retry or fallback; the reasoning
    # text was separately checked for faithfulness (docs/VISION_FINDINGS.md).
    REASONING_MODEL: str = "ministral-8b-2512"
    AUDIO_MODEL: str = "whisper-large-v3-turbo"

    # Images are sent at native resolution. A single-sample check on photo_01
    # showed F1 dropping from 0.58 (native) to 0.41 (50%) and 0.43 (25%) under
    # the benchmark matcher (0.67 -> 0.52 -> 0.43 under the diagnostic script's
    # laxer scorer): the direction holds, the exact figures are n=1 and
    # non-monotonic. Do not "optimize" this to save bandwidth/tokens without
    # re-running a multi-sample benchmark.
    downscale_images: bool = False

    # --- Matching thresholds ------------------------------------------------
    min_ingredient_match: float = 0.5
    substitution_match_weight: float = 0.7
    critical_missing_penalty: float = 0.3
    # WHEN A RECIPE COUNTS AS COOKABLE (mealsight.matching.matcher.match_recipe). All of:
    #   1. match score >= min_ingredient_match (0.5);
    #   2. nothing critical is missing;
    #   3. the number of missing critical-or-important lines is at most this share of the recipe's
    #      critical-and-important lines, rounded down, with a minimum allowance of 1. Optional lines count
    #      toward neither side (a missing pinch of salt is not a gap, and a matched garnish is not coverage).
    # WHY (3) EXISTS. The score alone let a recipe missing onion, garlic and tomato (all "important") read as
    # cookable at 0.52, because optional lines and the 0.7 partial-match credit pad the average, and 34 of 250
    # recipes have no critical line at all, so rule 2 can never block them. Measured on the demo pantry, a
    # recipe missing half its lines (Chicken Handi, French Onion Soup) sat exactly on the 0.5 bar.
    # WHY A SHARE AND NOT A FLAT CAP. A cap of "at most 2 missing" treats a 5-line dish (two missing is 40% of
    # it) and a 16-line stew (two missing is 12%) identically. A share scales the allowance with the recipe:
    # a third of 5 lines rounds down to 1, a third of 16 to 5. Why a third: a quarter or 30% left only 4 to 6
    # recipes cookable on the demo pantry; a third (9) still blocks every recipe missing half its lines and
    # the tortilla case (3 of 8 required lines missing) while keeping dishes missing one or two staples.
    max_missing_required_share: float = 1 / 3

    # --- Freshness ------------------------------------------------------------
    expiring_soon_days: int = 3
    # How far past its estimated shelf life an item can be and still count as
    # a "use it up" opportunity. Shelf lives here are integer-day category
    # estimates, so a day or two of slack is inside their own error (and
    # mirrors the look-ahead above); beyond it the item is waste, surfaced
    # via the waste-tracking feature instead of earning a freshness bonus.
    expired_grace_days: int = 2
    stale_pantry_item_days: int = 14

    # --- Waste --------------------------------------------------------------
    # How many times an item has to be logged as wasted (all-time, not
    # scoped to any one get_waste_stats time_range) before mealsight.
    # pantry.waste generates an insight about it.
    waste_insight_threshold: int = 3

    # --- Nutrition --------------------------------------------------------------
    high_protein_threshold_g: float = 25
    low_carb_threshold_g: float = 30
    low_calorie_threshold: float = 400

    # --- Repetition ---------------------------------------------------------------
    repetition_window_days: int = 7
    max_same_protein_per_week: int = 3

    # --- Taste insights -------------------------------------------------------
    # Below this many cooked meals in the requested window,
    # get_taste_insights reports that there isn't enough history rather
    # than computing statistics over a handful of data points — the
    # same "a handful" framing waste_insight_threshold-adjacent trend
    # logic (mealsight.pantry.waste.MIN_ENTRIES_FOR_TREND) already
    # established at this exact value.
    min_meals_for_insights: int = 5

    # --- Interaction history --------------------------------------------------
    # Every completed recommendation run gets a text-only row (no image/
    # audio bytes — see mealsight.user_intelligence.interaction_history's
    # own module docstring) so an ephemeral demo instance's own SQLite
    # file can't grow unbounded: record_interaction prunes back down to
    # this many rows, oldest first, after every insert.
    max_interaction_history_rows: int = 200

    # --- Input limits -------------------------------------------------------------
    max_image_size_mb: float = 10
    max_audio_duration_seconds: int = 300
    max_text_length: int = 2000

    # --- API (mealsight.api) -----------------------------------------------------
    # A per-IP submission budget for POST /api/recommend specifically — a
    # "submission" starts a real agent run (several LLM calls plus a
    # cascade of MCP tool calls), not a cheap read, so this is
    # deliberately much tighter than a general request-rate limit.
    max_submissions_per_minute: int = 10
    # Refused submissions (too large, wrong type, empty) are free for the person who mistyped, but not
    # unlimited: this much looser cap stops a stream of garbage uploads from making the server read and
    # decode files forever.
    max_rejected_submissions_per_minute: int = 60
    # Local dev origins plus a placeholder Vercel domain — override via
    # the CORS_ALLOWED_ORIGINS env var (a JSON array string, e.g.
    # '["https://real-app.vercel.app"]' — pydantic-settings' own default
    # parsing for a list field) once the real deployed frontend origin
    # is known.
    cors_allowed_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://localhost:5173",
            "https://mealsight.vercel.app",
        ]
    )

    # How long the API waits for each MCP server subprocess to start, and for each tool call. The defaults
    # suit a normal machine (servers are up in about 6 s). A host with a tiny CPU share (Render's free
    # instances) runs the same startup far slower and would otherwise fail with "Timed out while waiting", so
    # these are settable (MCP_STARTUP_TIMEOUT_SECONDS / MCP_CALL_TIMEOUT_SECONDS) instead of fixed.
    mcp_startup_timeout_seconds: float = 15.0
    mcp_call_timeout_seconds: float = 30.0
    # A dead MCP server is restarted on demand, at most this many times per window; after that it is reported
    # as failing and left alone (0 turns respawn off). No supervisor loop: see MCPClientManager._respawn.
    mcp_max_respawns: int = 3
    mcp_respawn_window_seconds: float = 300.0

    # --- Demo pantry ---------------------------------------------------------------
    # A deployed demo reloads its pantry from the committed fixture every time the container starts, so the
    # pantry is always fresh (see mealsight.seed.demo_pantry). Off by default: a developer's own pantry is
    # never replaced just because the API started. The Docker image turns it on.
    demo_reset_on_startup: bool = False
    # Break loudly instead of repairing: a grocery plan that breaks its own rules (pantry.plan_coherence) is
    # refused on write. The tests turn it on; the app leaves it off so a bad plan is repaired and logged
    # rather than leaving the page unable to save.
    strict_invariants: bool = False
    # A restart of the SAME container (a crash-restart policy keeps the filesystem) within this many hours of
    # the last reset keeps whatever visitors added. A new container has no marker and always resets.
    demo_reset_keep_hours: float = 12.0
    demo_pantry_fixture_path: Path = REPO_ROOT / "test_data" / "demo_pantry.json"

    # --- Retry policy -----------------------------------------------------------
    llm_max_retries: int = 3
    llm_retry_backoff: list[int] = Field(default_factory=lambda: [2, 5, 10])
    api_max_retries: int = 2
    api_retry_backoff: list[int] = Field(default_factory=lambda: [1, 3])

    # --- Database paths --------------------------------------------------------
    pantry_db_path: Path = DEFAULT_DATA_DIR / "pantry.db"
    recipes_db_path: Path = DEFAULT_DATA_DIR / "recipes.db"
    user_intelligence_db_path: Path = DEFAULT_DATA_DIR / "user_intelligence.db"

    # --- External APIs --------------------------------------------------------
    themealdb_base_url: str = "https://www.themealdb.com/api/json/v1/1"

    # --- Weather (OpenWeatherMap) -----------------------------------------------
    # openweather_api_key is OPTIONAL — see mealsight.utils.weather's own
    # module docstring for the full degrade-silently contract when it's
    # absent or the API fails.
    openweather_base_url: str = "https://api.openweathermap.org/data/2.5"
    # There is no login and no stored user location anywhere in this system
    # (no request path anywhere in mealsight.api ever collects one) — a
    # fixed configured default is the honest, simplest answer, not a stand-
    # in for geolocation the frontend was never asked to provide. Latitude/
    # longitude, not a city name string: OpenWeatherMap's own docs prefer
    # coordinate lookup over city-name matching, which is ambiguous (many
    # cities share a name) and increasingly deprecated in their API.
    # Defaults to Raleigh, NC; override via env (DEFAULT_WEATHER_LAT/
    # DEFAULT_WEATHER_LON) for a real single-tenant deployment elsewhere.
    default_weather_lat: float = 35.7796
    default_weather_lon: float = -78.6382

    def get_rate_limit(self, model_id: str) -> RateLimitSpec:
        """Looks up the rate limit for a model by id.

        Raises KeyError (naming the model) rather than returning a default,
        since silently rate-limiting an unknown model at some made-up
        default is worse than failing loudly during development.
        """
        try:
            return MODEL_RATE_LIMITS[model_id]
        except KeyError as exc:
            raise KeyError(f"No rate limit configured for model {model_id!r}") from exc

    def __repr__(self) -> str:
        parts: list[str] = []
        for name in type(self).model_fields:
            value = getattr(self, name)
            if isinstance(value, SecretStr) or "api_key" in name or "secret" in name:
                parts.append(f"{name}=<redacted>")
            else:
                parts.append(f"{name}={value!r}")
        return f"{type(self).__name__}({', '.join(parts)})"

    __str__ = __repr__


# Required SecretStr fields with no default — computed once from the
# model itself (rather than hand-maintained as a literal list) so a new
# required secret field automatically gets the same blank-value check
# below without anyone needing to remember to add it here.
_REQUIRED_SECRET_FIELDS = tuple(
    name
    for name, field in Settings.model_fields.items()
    if field.is_required() and field.annotation is SecretStr
)


def load_settings(env_file: str | Path | None = DEFAULT_ENV_FILE) -> Settings:
    """Builds a `Settings` instance, translating a missing-or-blank-secret
    problem into a `RuntimeError` that names the exact environment
    variable(s) that need to be set and which `.env` file (if any) was
    searched for them.

    `env_file` is exposed as a parameter (rather than always reading the
    module-level default) so tests can point it at `None` to isolate
    environment-variable behavior from whatever `.env` happens to be on
    disk.

    Real environment variables always take precedence over the `.env`
    file — pydantic-settings' own default source order (init args > env
    vars > dotenv file > defaults) — so Docker/CI can inject secrets
    without a `.env` file present at all.
    """
    try:
        instance = Settings(_env_file=env_file)  # type: ignore[call-arg]
    except ValidationError as exc:
        missing = sorted(
            {str(error["loc"][0]).upper() for error in exc.errors() if error["type"] == "missing"}
        )
        if missing:
            raise RuntimeError(
                f"Missing required environment variable(s): {', '.join(missing)}. "
                f"Searched .env file: {env_file}. Set them in your shell or in .env."
            ) from exc
        raise

    # A required secret PRESENT but blank (e.g. "MISTRAL_API_KEY=" in
    # .env) satisfies pydantic's own "field is set" check and so never
    # raises as "missing" above — checked separately here so a blank key
    # is caught at import time instead of silently reaching a real
    # provider call as an empty string.
    blank = sorted(
        name.upper() for name in _REQUIRED_SECRET_FIELDS if not getattr(instance, name).get_secret_value()
    )
    if blank:
        raise RuntimeError(
            f"Required environment variable(s) resolved empty: {', '.join(blank)}. "
            f"Searched .env file: {env_file}. Set them in your shell or in .env."
        )

    return instance


settings = load_settings()
