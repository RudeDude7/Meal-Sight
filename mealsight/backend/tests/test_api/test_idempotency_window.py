"""A repeat of the same cooking event replays; a genuine cook after the window runs again.

The server answers a repeat of the same key with the first answer and records nothing (so nothing
double-logs or double-deducts). Entries are kept for IDEMPOTENCY_TTL_SECONDS and swept after that, so a
real second cook, an hour or more later, computes for itself. The page tells the two apart by
`idempotent_replay`."""

from __future__ import annotations

from typing import Any

import pytest

from mealsight.api import idempotency
from mealsight.api.idempotency import IDEMPOTENCY_TTL_SECONDS, IdempotencyStore


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(idempotency.time, "monotonic", fake)
    return fake


async def _cook(store: IdempotencyStore, key: str, calls: list[str]) -> tuple[dict[str, Any], bool]:
    async def compute() -> dict[str, Any]:
        calls.append(key)
        return {"meal": len(calls)}

    return await store.run_once(key, compute)


async def test_a_repeat_of_the_same_cook_replays_the_first_answer_computing_nothing(clock: Clock) -> None:
    store, calls = IdempotencyStore(), []

    first, first_replay = await _cook(store, "plan:d:1:r1", calls)
    again, again_replay = await _cook(store, "plan:d:1:r1", calls)

    assert (first_replay, again_replay) == (False, True)
    assert again == first and calls == ["plan:d:1:r1"]


async def test_a_genuine_second_cook_after_the_window_runs_again_and_is_not_a_replay(clock: Clock) -> None:
    store, calls = IdempotencyStore(), []
    await _cook(store, "plan:d:1:r1", calls)

    clock.now += IDEMPOTENCY_TTL_SECONDS + 1
    assert store.sweep_expired() == 1
    second, replayed = await _cook(store, "plan:d:1:r1", calls)

    assert replayed is False and second == {"meal": 2} and len(calls) == 2


async def test_inside_the_window_the_sweep_leaves_it_alone_and_it_still_replays(clock: Clock) -> None:
    store, calls = IdempotencyStore(), []
    await _cook(store, "k", calls)

    clock.now += IDEMPOTENCY_TTL_SECONDS - 60
    assert store.sweep_expired() == 0
    _, replayed = await _cook(store, "k", calls)

    assert replayed is True and len(calls) == 1
