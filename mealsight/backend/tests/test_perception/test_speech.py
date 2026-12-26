"""Did anyone speak? Measured from the audio, never from the transcript (mealsight.perception.speech).

Groq's whisper-large-v3-turbo returned the same stock phrase, with the same confidence figures, for digital
silence and for a real spoken "Thank you", so the transcript cannot be the evidence. The Opus fixtures are in
tests/fixtures/audio: chrome_silence.webm is a REAL MediaRecorder recording from headless Chrome (a silent
fake microphone); speech_opus_synthetic.webm is a synthetic voice encoded with libopus (a stand-in).
"""

from __future__ import annotations

import math
import random
import struct
import wave
from io import BytesIO
from pathlib import Path

from mealsight.perception.speech import MIN_SPEECH_SECONDS, measure_speech

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "audio"


def _wav(samples: list[int], rate: int = 16000, width: int = 2) -> bytes:
    buffer = BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buffer.getvalue()


def _tone(seconds: float, amplitude: float, rate: int = 16000) -> list[int]:
    return [int(amplitude * math.sin(2 * math.pi * 220 * i / rate)) for i in range(int(seconds * rate))]


def test_digital_silence_has_no_speech() -> None:
    evidence = measure_speech(_wav([0] * 16000 * 6))
    assert evidence.kind == "pcm" and evidence.speech_seconds == 0 and evidence.has_speech is False


def test_room_noise_below_the_microphone_floor_has_no_speech() -> None:
    random.seed(1)
    noise = [int(random.gauss(0, 30)) for _ in range(16000 * 6)]  # about -60 dBFS
    assert measure_speech(_wav(noise)).has_speech is False


def test_a_spoken_level_has_speech() -> None:
    evidence = measure_speech(_wav(_tone(3, 6000)))
    assert evidence.has_speech is True
    assert evidence.speech_seconds is not None and evidence.speech_seconds > 2.5


def test_a_click_is_not_speech() -> None:
    samples = [0] * 16000 * 4
    for i in range(160):  # 10 ms of a loud click
        samples[8000 + i] = 20000
    evidence = measure_speech(_wav(samples))
    assert evidence.speech_seconds is not None and evidence.speech_seconds < MIN_SPEECH_SECONDS
    assert evidence.has_speech is False


def test_speech_after_a_long_silence_is_still_speech() -> None:
    samples = [0] * 16000 * 5 + _tone(1.0, 6000)
    assert measure_speech(_wav(samples)).has_speech is True


def test_other_sample_widths_and_stereo_are_measured() -> None:
    eight_bit = BytesIO()
    with wave.open(eight_bit, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(1)
        w.setframerate(8000)
        w.writeframes(bytes(128 for _ in range(8000 * 2 * 2)))  # 8-bit silence is 128
    assert measure_speech(eight_bit.getvalue()).has_speech is False


def test_a_real_browser_recording_of_silence_has_no_speech() -> None:
    evidence = measure_speech((FIXTURES / "chrome_silence.webm").read_bytes())
    assert evidence.kind == "opus"
    assert evidence.has_speech is False


def test_an_opus_recording_of_speech_has_speech() -> None:
    evidence = measure_speech((FIXTURES / "speech_opus_synthetic.webm").read_bytes())
    assert evidence.kind == "opus" and evidence.has_speech is True


def test_formats_that_cannot_be_measured_without_a_decoder_say_so() -> None:
    # MP3 and M4A: no honest signal in the standard library. None means "not judged", never "no speech".
    for blob in (
        b"ID3\x04\x00\x00" + b"\x00" * 200,
        b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 200,
        b"",
        b"garbage",
    ):
        evidence = measure_speech(blob)
        assert evidence.kind == "unmeasured" and evidence.has_speech is None


def test_a_truncated_or_corrupt_file_is_unmeasured_not_an_error() -> None:
    good = (FIXTURES / "speech_opus_synthetic.webm").read_bytes()
    assert measure_speech(good[:40]).has_speech is None
    assert measure_speech(b"RIFF" + b"\x00" * 10).has_speech is None
