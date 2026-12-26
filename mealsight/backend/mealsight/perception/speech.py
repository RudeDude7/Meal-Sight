"""Did this audio contain speech? Answered from the audio itself, never from the transcript.

WHY. A speech-to-text model asked to transcribe silence does not return nothing: Whisper returns a stock
phrase ("Thank you.") and reports it with ordinary confidence. Measured against Groq's
whisper-large-v3-turbo on 2026-12-26: digital silence, room noise and a real spoken "Thank you" all came
back with no_speech_prob 0.000, average log-probability within 0.02 of each other, and the same
compression ratio. Nothing the API returns separates a hallucination from a short true answer, and
matching on the phrase itself does not generalise (the next hallucination is a different phrase). The
audio is the only evidence, so it is measured here.

WHAT CAN BE MEASURED WITHOUT A DECODER. ffmpeg is deliberately not in the deployed image, and no audio
library is a dependency, so this is limited to what the standard library can read:
  - WAV (PCM): real energy. The loudest stretches of 20 ms windows are counted against a level below which a
    microphone hears nothing but its own noise.
  - WebM/Opus (what the browser's recorder produces): the size of each Opus packet. An Opus encoder
  spends bits on   content; a quiet room costs a few bytes per 20 ms and speech costs many times that.
  This is a proxy,   read from the container, with no codec.
  - MP3 and M4A: unmeasured. There is no honest signal without decoding, and the result says so (None)
  instead of   guessing. The transcript is then trusted exactly as before.

Pure: no network, no model, standard library only.
"""

from __future__ import annotations

import array
import math
import wave
from collections.abc import Sequence
from dataclasses import dataclass
from io import BytesIO
from typing import Literal

# PCM: a 20 ms window louder than this (dBFS RMS) is treated as carrying sound above the microphone's own
# floor.
ACTIVE_WINDOW_DBFS = -45.0
WINDOW_SECONDS = 0.02
# Opus: a packet of at least this many bytes per 20 ms (about 8 kbps) is carrying more than a quiet room.
ACTIVE_OPUS_BYTES_PER_20MS = 20
# Less than this much sound in total is not speech (a click, a cough, a chair).
MIN_SPEECH_SECONDS = 0.3

_EBML_MAGIC = b"\x1a\x45\xdf\xa3"
# Elements to descend into; everything else is skipped by its size.
_SEGMENT, _CLUSTER, _BLOCK_GROUP = 0x18538067, 0x1F43B675, 0xA0
_SIMPLE_BLOCK, _BLOCK = 0xA3, 0xA1
_DESCEND = frozenset({_SEGMENT, _CLUSTER, _BLOCK_GROUP})


@dataclass(frozen=True)
class SpeechEvidence:
    """kind says what could be measured; speech_seconds is None when nothing could be."""

    kind: Literal["pcm", "opus", "unmeasured"]
    speech_seconds: float | None = None
    total_seconds: float | None = None

    @property
    def measured(self) -> bool:
        return self.speech_seconds is not None

    @property
    def has_speech(self) -> bool | None:
        """True or False when measured, None when this format cannot be measured without a decoder."""
        if self.speech_seconds is None:
            return None
        return self.speech_seconds >= MIN_SPEECH_SECONDS


def _wav_evidence(audio_bytes: bytes) -> SpeechEvidence:
    with wave.open(BytesIO(audio_bytes)) as wav:
        channels, width, rate, frames = (
            wav.getnchannels(),
            wav.getsampwidth(),
            wav.getframerate(),
            wav.getnframes(),
        )
        raw = wav.readframes(frames)
    if width not in (1, 2, 3, 4) or channels < 1 or rate <= 0 or frames == 0:
        return SpeechEvidence("unmeasured")
    full_scale = float(1 << (8 * width - 1))
    samples: Sequence[int]
    if width in (2, 4):
        typed = array.array("h" if width == 2 else "i")
        typed.frombytes(raw)
        samples = typed
    elif width == 1:
        samples = [b - 128 for b in raw]
    else:
        samples = [int.from_bytes(raw[i : i + 3], "little", signed=True) for i in range(0, len(raw) - 2, 3)]
    # First channel only: speech is on every channel of a microphone recording.
    mono = samples[::channels]
    window = max(1, int(rate * WINDOW_SECONDS))
    # Long recordings are sampled sparsely inside each window; a 20 ms window needs no more than ~200 samples.
    stride = max(1, window // 200)
    active = 0
    for start in range(0, len(mono) - window + 1, window):
        chunk = mono[start : start + window : stride]
        mean_square = sum(s * s for s in chunk) / len(chunk)
        if mean_square > 0 and 10 * math.log10(mean_square / (full_scale * full_scale)) > ACTIVE_WINDOW_DBFS:
            active += 1
    return SpeechEvidence("pcm", active * WINDOW_SECONDS, len(mono) / rate)


def _read_vint(data: bytes, pos: int, *, keep_marker: bool) -> tuple[int, int] | None:
    """An EBML variable-length integer at pos: (value, next position), or None when it runs off the end."""
    if pos >= len(data):
        return None
    first = data[pos]
    length = 1
    mask = 0x80
    while length <= 8 and not first & mask:
        length += 1
        mask >>= 1
    if length > 8 or pos + length > len(data):
        return None
    value = first if keep_marker else first & (mask - 1)
    for i in range(1, length):
        value = (value << 8) | data[pos + i]
    return value, pos + length


def _opus_packet_sizes(webm: bytes) -> list[int]:
    """The payload size of every Opus packet in a WebM file, in order. Needs no codec: it reads the container.

    A live MediaRecorder file has Segment and Cluster elements of UNKNOWN size, which is why this
    descends into
    them instead of trusting their declared length."""
    sizes: list[int] = []
    pos = 0
    end = len(webm)
    while pos < end:
        ident = _read_vint(webm, pos, keep_marker=True)
        if ident is None:
            break
        element_id, pos = ident
        size_field = _read_vint(webm, pos, keep_marker=False)
        if size_field is None:
            break
        size, after = size_field
        unknown = size == (1 << (7 * (after - pos))) - 1
        if element_id in _DESCEND:
            pos = after  # step inside: its children follow immediately
            continue
        if unknown:
            break
        if element_id in (_SIMPLE_BLOCK, _BLOCK) and size > 4:
            # track number (vint) + 2-byte timecode + 1 flag byte, then the frame itself
            track = _read_vint(webm, after, keep_marker=False)
            if track is not None:
                payload = size - (track[1] - after) - 3
                if payload > 0:
                    sizes.append(payload)
        pos = after + size
    return sizes


def _opus_evidence(webm: bytes) -> SpeechEvidence:
    sizes = _opus_packet_sizes(webm)
    if not sizes:
        return SpeechEvidence("unmeasured")
    active = sum(1 for s in sizes if s >= ACTIVE_OPUS_BYTES_PER_20MS)
    # MediaRecorder's Opus packets are 20 ms each.
    return SpeechEvidence("opus", active * 0.02, len(sizes) * 0.02)


def measure_speech(audio_bytes: bytes) -> SpeechEvidence:
    """What can be said, from the audio alone, about whether anyone spoke. Never raises."""
    try:
        if audio_bytes[:4] == b"RIFF":
            return _wav_evidence(audio_bytes)
        if audio_bytes[:4] == _EBML_MAGIC:
            return _opus_evidence(audio_bytes)
    except Exception:  # noqa: BLE001 - a measurement that cannot be made is "unmeasured", never an error
        return SpeechEvidence("unmeasured")
    return SpeechEvidence("unmeasured")
