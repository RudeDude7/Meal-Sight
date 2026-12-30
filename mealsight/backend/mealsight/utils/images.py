"""Image normalization shared by every path that validates or sends a photo.

iPhones save HDR and some other photos as MPO (Multi-Picture Object): a JPEG container whose first frame is
the photo and whose later frames are extra renditions (a gain map, a depth map, a second exposure). The file
has a .jpg extension, starts with the ordinary JPEG signature and opens in every normal viewer, but Pillow
reports its format as "MPO". Passing the whole container on would send the provider bytes it never asked for
(the extra frames) and leave every format check to disagree about what the file is.

normalize_image extracts the primary frame, bakes in its EXIF orientation and returns plain single-frame JPEG
bytes. Every other input comes back as the same bytes object, untouched.
"""

from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageOps

JPEG_MAGIC = b"\xff\xd8\xff"
# The Multi-Picture Format marker (an APP2 segment) sits near the start of the file, so an ordinary JPEG is
# recognised as "not MPO" without decoding it.
_MPF_MARKER = b"MPF\x00"
_MPF_SEARCH_BYTES = 65536
# High enough that re-encoding the primary frame costs no visible detail for the vision model.
NORMALIZED_JPEG_QUALITY = 92


def is_mpo(image_bytes: bytes) -> bool:
    """True when the bytes are an MPO container (Pillow's own verdict, after a cheap pre-check)."""
    if image_bytes[:3] != JPEG_MAGIC or _MPF_MARKER not in image_bytes[:_MPF_SEARCH_BYTES]:
        return False
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            return img.format == "MPO"
    except (OSError, ValueError):
        return False


def normalize_image(image_bytes: bytes) -> bytes:
    """The photo as single-frame JPEG bytes if it was an MPO container, otherwise the input unchanged.

    The primary frame is the first image in the container. Its EXIF orientation is applied (so it stays
    upright once the metadata is gone), its ICC profile is kept (iPhone photos are Display P3), and the rest
    of the metadata, GPS included, is not carried over. A container that cannot be decoded is returned
    unchanged so the validator reports it, instead of this function guessing.
    """
    if not is_mpo(image_bytes):
        return image_bytes
    try:
        with Image.open(BytesIO(image_bytes)) as container:
            container.seek(0)
            frame = ImageOps.exif_transpose(container.copy()).convert("RGB")
            icc_profile = container.info.get("icc_profile")
        out = BytesIO()
        frame.save(
            out,
            format="JPEG",
            quality=NORMALIZED_JPEG_QUALITY,
            optimize=True,
            **({"icc_profile": icc_profile} if icc_profile else {}),
        )
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return image_bytes
    return out.getvalue()
