"""A small file that declares a canvas of billions of pixels is refused in a sentence and costs nothing.

It used to reach the image library's decompression-bomb error, which nothing caught: a generic 500 that also
kept the rate-limit charge."""

from __future__ import annotations

import struct
import zlib

import pytest

from mealsight.api import routers
from mealsight.perception.validation import IMAGE_TOO_LARGE_MESSAGE, ImageValidationError, validate_image
from tests.test_api.test_app import running_client


def _png_claiming(width: int, height: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 1, 0, 0, 0, 0)
    compressor = zlib.compressobj(9)
    body = compressor.compress((b"\x00" + b"\x00" * ((width + 7) // 8)) * 50) + compressor.flush()
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", body) + chunk(b"IEND", b"")


@pytest.mark.parametrize("size", [(40_000, 40_000), (200_000, 200_000)])
def test_a_bomb_is_a_validation_error_with_a_sentence(size: tuple[int, int]) -> None:
    with pytest.raises(ImageValidationError) as caught:
        validate_image(_png_claiming(*size))

    assert str(caught.value) == IMAGE_TOO_LARGE_MESSAGE
    assert "decompression" not in IMAGE_TOO_LARGE_MESSAGE.lower() and "pixels" not in IMAGE_TOO_LARGE_MESSAGE


@pytest.mark.parametrize("path", ["/api/pantry/scan", "/api/recommend"])
async def test_a_bomb_over_http_is_a_400_with_the_sentence_and_costs_no_slot(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_run(**_kwargs: object) -> dict[str, object]:
        return {"final_response": "ok", "stream_messages": []}

    monkeypatch.setattr(routers.recommend, "run_recommendation", fake_run)
    bomb = _png_claiming(40_000, 40_000)
    async with running_client(rate_limit=1) as (client, _m):
        for _ in range(5):
            reply = await client.post(path, files={"image": ("a.png", bomb, "image/png")})
            assert reply.status_code == 400
            assert (
                reply.json()["code"] == "invalid_image" and reply.json()["message"] == IMAGE_TOO_LARGE_MESSAGE
            )
        ok = await client.post("/api/recommend", data={"text": "a valid one"})

    assert ok.status_code == 202, ok.text
