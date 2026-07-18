import json
import shutil
import subprocess
import wave
from pathlib import Path

import pytest

from services.audio.preprocessing import AudioPreprocessor

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
pytestmark = pytest.mark.skipif(
    not FFMPEG or not FFPROBE,
    reason="FFmpeg and ffprobe are required for real preprocessing integration tests",
)


def write_stereo_wav(path: Path) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(2)
        audio.setsampwidth(2)
        audio.setframerate(44_100)
        audio.writeframes(bytes(44_100 * 2 * 2 // 10))


def convert_fixture(source: Path, destination: Path, codec: str) -> None:
    result = subprocess.run(
        [FFMPEG, "-nostdin", "-v", "error", "-i", str(source), "-c:a", codec, str(destination)],
        capture_output=True,
        check=False,
        shell=False,
    )
    if result.returncode != 0:
        pytest.skip(f"Local FFmpeg does not support the {codec} fixture encoder")


def assert_canonical(source: Path, destination: Path) -> None:
    processor = AudioPreprocessor(FFMPEG or "ffmpeg", FFPROBE or "ffprobe", 30, 10.0)
    result = processor.preprocess(source, destination)

    assert result.metadata.sample_rate == 16_000
    assert result.metadata.channels == 1
    assert result.metadata.codec_name.startswith("pcm_s16le")
    assert result.metadata.duration_seconds > 0
    probe = subprocess.run(
        [FFPROBE, "-v", "error", "-show_entries", "format_tags", "-of", "json", str(destination)],
        capture_output=True,
        check=True,
        shell=False,
    )
    tags = json.loads(probe.stdout).get("format", {}).get("tags", {})
    assert "title" not in {name.lower() for name in tags}


def test_stereo_44100_wav_converts_to_canonical_wav(tmp_path: Path) -> None:
    source = tmp_path / "stereo.wav"
    write_stereo_wav(source)
    assert_canonical(source, tmp_path / "processed.wav")


@pytest.mark.parametrize(
    ("suffix", "codec"),
    [(".mp3", "libmp3lame"), (".m4a", "aac")],
)
def test_encoded_audio_converts_to_canonical_wav(
    tmp_path: Path,
    suffix: str,
    codec: str,
) -> None:
    wav = tmp_path / "source.wav"
    source = tmp_path / f"source{suffix}"
    write_stereo_wav(wav)
    convert_fixture(wav, source, codec)
    assert_canonical(source, tmp_path / "processed.wav")
