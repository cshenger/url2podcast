import shutil
import subprocess
from pathlib import Path

import pytest

from utils.ffmpeg_utils import (
    concat_audio_segments,
    probe_audio_duration,
    probe_ffmpeg,
    resolve_ffmpeg,
)


@pytest.fixture
def ffmpeg_dir():
    candidates = [
        Path(r"D:\Program Files\ffmpeg-master-latest-win64-gpl-shared\bin"),
        Path(shutil.which("ffmpeg") or "").parent,
    ]
    for candidate in candidates:
        if candidate.is_dir() and (candidate / "ffmpeg.exe").exists():
            return candidate
        if candidate.is_dir() and (candidate / "ffmpeg").exists():
            return candidate
    pytest.skip("FFmpeg is not installed")


def make_tone(path: Path, frequency: int, ffmpeg: Path) -> None:
    subprocess.run(
        [
            str(ffmpeg),
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={frequency}:duration=0.4",
            "-ac",
            "1",
            "-ar",
            "24000",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def test_resolve_and_probe_accept_directory(ffmpeg_dir):
    executable = resolve_ffmpeg(ffmpeg_dir)
    assert Path(executable).is_file()
    assert "ffmpeg" in probe_ffmpeg(ffmpeg_dir).lower()


def test_concat_preserves_order_and_inserts_silence(tmp_path, ffmpeg_dir):
    first, second = tmp_path / "first.mp3", tmp_path / "second.mp3"
    make_tone(first, 440, resolve_ffmpeg(ffmpeg_dir))
    make_tone(second, 880, resolve_ffmpeg(ffmpeg_dir))
    result = concat_audio_segments(
        [first, second],
        "concat-test",
        tmp_path / "output",
        ffmpeg_dir,
        silence_seconds=0.3,
    )
    assert Path(result).is_file()
    assert Path(result).stat().st_size > 1000
    assert 1.0 <= probe_audio_duration(result, ffmpeg_dir) <= 1.3
    assert not list((tmp_path / "output").rglob("concat*.txt"))


def test_concat_keeps_every_segment_with_many_inputs(tmp_path, ffmpeg_dir):
    """三段不同时长的音频必须全部完整出现，防止滤镜输入索引错位。"""
    ffmpeg = resolve_ffmpeg(ffmpeg_dir)
    durations = [0.6, 1.0, 1.4]
    segments = []
    for index, duration in enumerate(durations):
        path = tmp_path / f"seg{index}.mp3"
        subprocess.run(
            [
                str(ffmpeg), "-y", "-f", "lavfi",
                "-i", f"sine=frequency={440 + index * 220}:duration={duration}",
                "-ac", "1", "-ar", "24000", str(path),
            ],
            check=True,
            capture_output=True,
        )
        segments.append(path)
    result = concat_audio_segments(
        segments, "concat-multi", tmp_path / "output", ffmpeg_dir, silence_seconds=0.3
    )
    expected = sum(durations) + 0.3 * (len(durations) - 1)
    assert probe_audio_duration(result, ffmpeg_dir) == pytest.approx(expected, abs=0.2)


def test_concat_rejects_missing_segment(tmp_path, ffmpeg_dir):
    with pytest.raises(Exception, match="不存在|empty|empty|segment|片段"):
        concat_audio_segments(
            [tmp_path / "missing.mp3"], "bad", tmp_path, ffmpeg_dir
        )
