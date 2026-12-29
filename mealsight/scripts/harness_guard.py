"""A guard for standalone harnesses, probes and one-off scripts that open MealSight's databases.

WHY. The test suite is kept away from the real databases by a fixture (tests/conftest.py), but a script run
by hand is not a test: one that calls mealsight code without naming a database uses the default, which is
data/pantry.db, data/recipes.db and data/user_intelligence.db, the user's real data. That happened once (a
probe read through to the real pantry), and it is the kind of mistake that repeats.

USE. Make the first lines of any such script:

    import sys; sys.path.insert(0, "<repo>/scripts")
    import harness_guard
    harness_guard.scratch_copies("<a scratch directory>")   # copies, sets the three environment variables
    # ... only now import mealsight ...

or, when the variables are already set to scratch files, `harness_guard.require_scratch()`.

WHAT IT REFUSES (exit status 3, with the reason on stderr):
  * PANTRY_DB_PATH, RECIPES_DB_PATH or USER_INTELLIGENCE_DB_PATH unset (unset means the real file),
  * any of them resolving, symlinks followed, to a file under data/,
  * the settings MealSight would actually use (a .env file can set them too) pointing under data/,
  * and, once installed, any attempt to open a file under data/ through sqlite3 or aiosqlite at all, so a
    path that gets past the checks above (a hard-coded one, say) is stopped where it is opened.

`scratch_copies` copies the live databases with SQLite's backup API (they run in WAL mode, so a plain file
copy would silently leave out what is still in the -wal file). The live files are opened read-only.
`python scripts/harness_guard.py` prints the verdict for the current environment.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import unquote, urlparse

LIVE_DIR = (Path(__file__).resolve().parent.parent / "data").resolve()
VARIABLES = {
    "PANTRY_DB_PATH": "pantry.db",
    "RECIPES_DB_PATH": "recipes.db",
    "USER_INTELLIGENCE_DB_PATH": "user_intelligence.db",
}
REFUSED = 3


class LiveDatabaseRefused(SystemExit):
    """Raised (as an exit) when a harness is pointed at the real databases."""

    def __init__(self, reason: str) -> None:
        super().__init__(REFUSED)
        self.reason = reason
        print(f"harness_guard: refusing to run: {reason}", file=sys.stderr)


def under_live_data(path: str | os.PathLike[str]) -> bool:
    resolved = Path(path).expanduser().resolve()
    return resolved == LIVE_DIR or LIVE_DIR in resolved.parents


def check_environment(env: Mapping[str, str] | None = None) -> None:
    """Refuses unless all three variables are set and none of them leads into data/."""
    env = os.environ if env is None else env
    for name, default in VARIABLES.items():
        value = env.get(name)
        if not value:
            raise LiveDatabaseRefused(f"{name} is not set, so MealSight would use the real data/{default}")
        if under_live_data(value):
            raise LiveDatabaseRefused(f"{name}={value} is inside the real data/ directory")


def _check_settings() -> None:
    """What MealSight will really open (a .env file can set these as well as the environment)."""
    try:
        from mealsight.config.settings import settings
    except Exception:  # noqa: BLE001 - nothing to check if the app's settings cannot even load here
        return
    for field in ("pantry_db_path", "recipes_db_path", "user_intelligence_db_path"):
        if under_live_data(Path(getattr(settings, field))):
            raise LiveDatabaseRefused(f"settings.{field} resolves into the real data/ directory")


def _database_path(target: object) -> str | None:
    text = os.fspath(target) if isinstance(target, (str, os.PathLike)) else None
    if text is None:
        return None
    if text.startswith("file:"):
        text = unquote(urlparse(text).path)
    return text


_installed = False


def install_open_guard() -> None:
    """Makes opening a file under data/ through sqlite3 or aiosqlite an error for the rest of the process."""
    global _installed
    if _installed:
        return
    original_sqlite = sqlite3.connect

    def guarded_sqlite(database: object, *args: object, **kwargs: object) -> sqlite3.Connection:
        path = _database_path(database)
        if path and under_live_data(path):
            raise LiveDatabaseRefused(f"something tried to open {path}")
        return original_sqlite(database, *args, **kwargs)  # type: ignore[call-overload, no-any-return]

    sqlite3.connect = guarded_sqlite  # type: ignore[assignment]
    try:
        import aiosqlite
    except ImportError:
        aiosqlite = None  # type: ignore[assignment]
    if aiosqlite is not None:
        original_aio = aiosqlite.connect

        def guarded_aio(database: object, *args: object, **kwargs: object) -> object:
            path = _database_path(database)
            if path and under_live_data(path):
                raise LiveDatabaseRefused(f"something tried to open {path}")
            return original_aio(database, *args, **kwargs)  # type: ignore[arg-type]

        aiosqlite.connect = guarded_aio  # type: ignore[assignment]
    _installed = True


def require_scratch() -> None:
    """The one call: refuses unless every database is a scratch one, then stops anything opening data/."""
    check_environment()
    _check_settings()
    install_open_guard()


def scratch_copies(directory: str | os.PathLike[str]) -> dict[str, Path]:
    """Copies the three live databases into `directory`, points the environment at the copies, and guards.

    Refuses a `directory` inside data/. Call it before importing anything from mealsight (the settings are
    read once, at import)."""
    target = Path(directory).expanduser().resolve()
    if under_live_data(target):
        raise LiveDatabaseRefused(f"the scratch directory {target} is inside the real data/ directory")
    target.mkdir(parents=True, exist_ok=True)
    made: dict[str, Path] = {}
    for name, filename in VARIABLES.items():
        source = LIVE_DIR / filename
        copy = target / filename
        if source.exists():
            for suffix in ("", "-wal", "-shm"):
                Path(str(copy) + suffix).unlink(missing_ok=True)
            reader = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
            writer = sqlite3.connect(copy)
            try:
                reader.backup(writer)
            finally:
                writer.close()
                reader.close()
        os.environ[name] = str(copy)
        made[name] = copy
    require_scratch()
    return made


if __name__ == "__main__":
    require_scratch()
    print("harness_guard: every database this environment points at is a scratch one")
