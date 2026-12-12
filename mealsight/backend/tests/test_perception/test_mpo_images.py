"""iPhone MPO (Multi-Picture Object) photos: accepted, reduced to their primary frame, and sent as JPEG.

The fixture tests/fixtures/iphone_hdr_fridge.jpg is a real MPO container written by Pillow's own MPO encoder
(a .jpg whose first frame is the photo and whose second is a smaller extra frame, the way an iPhone stores an
HDR or gain-map photo), not a mock of the format string. The first test pins that it really is one.
"""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from mealsight.db.connection import Database
from mealsight.perception.processor import analyze_fridge_photo
from mealsight.perception.validation import (
    UNDECODABLE_IMAGE_MESSAGE,
    ImageValidationError,
    validate_image,
)
from mealsight.utils.images import is_mpo, normalize_image
from tests.test_perception.conftest import FakeVisionProvider, make_jpeg_bytes

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "iphone_hdr_fridge.jpg"

_EMPTY_RESPONSE = json.dumps(
    {"identified_items": [], "total_items_found": 0, "photo_quality": "clear", "notes": None}
)


def _mpo_bytes() -> bytes:
    return FIXTURE.read_bytes()


def _decode(data: bytes) -> tuple[str | None, int, tuple[int, int]]:
    with Image.open(BytesIO(data)) as img:
        return img.format, getattr(img, "n_frames", 1), img.size


def test_the_fixture_is_a_real_multi_frame_mpo_with_a_jpg_extension() -> None:
    fmt, frames, _size = _decode(_mpo_bytes())
    assert FIXTURE.suffix == ".jpg"
    assert (fmt, frames) == ("MPO", 2)
    assert _mpo_bytes()[:3] == b"\xff\xd8\xff", "it starts with the ordinary JPEG signature"
    assert is_mpo(_mpo_bytes())


def test_the_validator_accepts_an_mpo_instead_of_rejecting_its_format() -> None:
    validate_image(_mpo_bytes())  # used to raise: Unsupported image format 'MPO'


def test_normalizing_keeps_only_the_primary_frame_as_plain_single_frame_jpeg() -> None:
    original = _mpo_bytes()
    primary_size = _decode(original)[2]
    out = normalize_image(original)
    fmt, frames, size = _decode(out)
    assert (fmt, frames) == ("JPEG", 1)
    assert size == primary_size
    assert out[:3] == b"\xff\xd8\xff"
    assert b"MPF\x00" not in out[:65536], "the multi-picture marker is gone"
    assert not is_mpo(out)
    # Normalizing is stable: a second pass changes nothing.
    assert normalize_image(out) is out


def test_the_extracted_frame_is_the_first_frame_not_a_later_one() -> None:
    with Image.open(BytesIO(_mpo_bytes())) as container:
        container.seek(0)
        first = container.convert("RGB")
        container.seek(1)
        second_size = container.size
    out = Image.open(BytesIO(normalize_image(_mpo_bytes())))
    assert out.size == first.size and out.size != second_size


def test_an_ordinary_jpeg_png_and_webp_come_back_as_the_same_bytes() -> None:
    jpeg = make_jpeg_bytes()
    assert normalize_image(jpeg) is jpeg
    png = BytesIO()
    Image.new("RGB", (300, 300)).save(png, format="PNG")
    png_bytes = png.getvalue()
    assert normalize_image(png_bytes) is png_bytes
    webp = BytesIO()
    Image.new("RGB", (300, 300)).save(webp, format="WEBP")
    webp_bytes = webp.getvalue()
    assert normalize_image(webp_bytes) is webp_bytes


def test_exif_orientation_is_baked_in_so_the_photo_stays_upright() -> None:
    base = Image.new("RGB", (400, 300), (10, 120, 200))
    exif = Image.Exif()
    exif[0x0112] = 6  # "rotate 90 degrees clockwise to display"
    buf = BytesIO()
    base.save(buf, format="MPO", save_all=True, append_images=[base.resize((100, 75))], exif=exif)
    assert is_mpo(buf.getvalue())
    assert _decode(normalize_image(buf.getvalue()))[2] == (300, 400)


def test_a_truncated_mpo_is_left_for_the_validator_to_report() -> None:
    cut = _mpo_bytes()[:200]
    assert normalize_image(cut) == cut


def test_a_format_that_is_still_unsupported_gets_actionable_wording() -> None:
    buf = BytesIO()
    Image.new("RGB", (400, 400), (200, 200, 200)).save(buf, format="GIF")
    with pytest.raises(ImageValidationError) as caught:
        validate_image(buf.getvalue())
    message = str(caught.value)
    assert "GIF" in message and "JPEG, PNG or WEBP" in message
    assert "export or share it as JPEG" in message
    assert "expected one of" not in message


def test_a_heic_file_is_not_decodable_here_and_the_message_says_what_to_do() -> None:
    # A HEIF-brand ISO base media header: what an iPhone .heic starts with. No HEIF decoder is installed.
    heic = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + bytes(64)
    with pytest.raises(ImageValidationError) as caught:
        validate_image(heic)
    assert str(caught.value) == UNDECODABLE_IMAGE_MESSAGE
    assert "JPEG, PNG or WEBP" in UNDECODABLE_IMAGE_MESSAGE


async def test_the_provider_receives_the_extracted_frame_as_valid_jpeg_bytes(
    monkeypatch: pytest.MonkeyPatch, pantry_db: Database
) -> None:
    provider = FakeVisionProvider(text=_EMPTY_RESPONSE)
    monkeypatch.setattr("mealsight.perception.processor.get_vision_provider", lambda: provider)
    original = _mpo_bytes()

    await analyze_fridge_photo(original, pantry_db=pantry_db, synonym_map={})

    assert len(provider.calls) == 1
    sent = provider.calls[0][0]
    assert sent != original and len(sent) < len(original) * 2
    assert _decode(sent) == ("JPEG", 1, _decode(original)[2])
    with Image.open(BytesIO(sent)) as img:
        img.load()  # decodes fully: valid JPEG data, not just a valid header
