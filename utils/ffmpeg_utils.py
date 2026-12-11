"""基于显式路径的 FFmpeg 探测、校验与有序音频拼接。"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path


_EXECUTABLE_SUFFIX = ".exe" if os.name == "nt" else ""


def _binary(directory: Path, name: str) -> Path:
    windows_name = name if _EXECUTABLE_SUFFIX else name
    # 在 POSIX 上调用方提供基础名称（ffmpeg/ffprobe）；在 Windows 上
    # 只追加一次 .exe，同时兼容配置中不带扩展名的路径。
    candidate = directory / windows_name
    if _EXECUTABLE_SUFFIX and not candidate.suffix:
        candidate = candidate.with_suffix(_EXECUTABLE_SUFFIX)
    return candidate


def resolve_ffmpeg(bin_path: str | Path) -> Path:
    """将 FFmpeg 目录或可执行文件路径解析为绝对可执行文件路径。

    配置的文件不存在时抛出 ``FileNotFoundError``；本函数不会回退到在 ``PATH`` 中搜索。
    """
    path = Path(bin_path).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    candidate = _binary(path, "ffmpeg") if path.is_dir() else path
    candidate = candidate.resolve()
    if not candidate.is_file():
        raise FileNotFoundError(f"FFmpeg executable not found: {candidate}")
    return candidate


def resolve_ffprobe(bin_path: str | Path) -> Path:
    """解析与所配置 FFmpeg 可执行文件同目录下的 ffprobe 可执行文件。"""
    ffmpeg = Path(resolve_ffmpeg(bin_path))
    candidate = _binary(ffmpeg.parent, "ffprobe")
    if not candidate.is_file():
        raise FileNotFoundError(f"ffprobe executable not found: {candidate}")
    return candidate.resolve()


def _run(command: list[str], *, timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=timeout,
    )


def _failure(stage: str, result: subprocess.CompletedProcess[str]) -> RuntimeError:
    detail = (result.stderr or result.stdout or "unknown error").strip()[-1500:]
    return RuntimeError(f"{stage} failed (exit {result.returncode}): {detail}")


def probe_ffmpeg(bin_path: str | Path) -> str:
    """使用所配置的可执行文件运行 ``ffmpeg -version`` 并返回其版本。"""
    executable = str(resolve_ffmpeg(bin_path))
    try:
        result = _run([executable, "-version"], timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Unable to run FFmpeg at {executable}") from exc
    if result.returncode != 0:
        raise _failure("FFmpeg version probe", result)
    first_line = (result.stdout.splitlines() or [""])[0].strip()
    if not first_line:
        raise RuntimeError("FFmpeg version probe returned no version information")
    return first_line


def _validate_audio(path: Path, ffmpeg: str) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Audio segment not found: {path}")
    if path.stat().st_size == 0:
        raise ValueError(f"Audio segment is empty: {path}")
    try:
        result = _run([
            ffmpeg, "-nostdin", "-v", "error", "-xerror", "-i", str(path),
            "-map", "0:a:0", "-f", "null", "-",
        ])
    except OSError as exc:
        raise RuntimeError(f"Unable to decode audio segment: {path}") from exc
    if result.returncode != 0:
        raise _failure(f"Audio segment validation ({path.name})", result)


def _audio_format(path: Path, ffprobe: Path) -> tuple[int, str]:
    try:
        result = _run([
            str(ffprobe), "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=sample_rate,channels", "-of", "json", str(path),
        ], timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Unable to probe audio segment: {path}") from exc
    if result.returncode != 0:
        raise _failure(f"Audio segment probe ({path.name})", result)
    try:
        stream = json.loads(result.stdout)["streams"][0]
        sample_rate = int(stream["sample_rate"])
        channels = int(stream["channels"])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"Invalid ffprobe response for: {path}") from exc
    if sample_rate <= 0 or channels <= 0:
        raise RuntimeError(f"Invalid audio format for: {path}")
    return sample_rate, "mono" if channels == 1 else "stereo"


def probe_audio_duration(path: str | Path, bin_path: str | Path) -> float:
    """校验音频文件并通过 ffprobe 返回其时长（秒）。"""
    audio_path = Path(path).resolve()
    ffmpeg = str(resolve_ffmpeg(bin_path))
    ffprobe = resolve_ffprobe(bin_path)
    _validate_audio(audio_path, ffmpeg)
    try:
        result = _run([
            str(ffprobe), "-v", "error", "-select_streams", "a:0",
            "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ], timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Unable to probe audio duration: {audio_path}") from exc
    if result.returncode != 0:
        raise _failure(f"Audio duration probe ({audio_path.name})", result)
    try:
        duration = float(result.stdout.strip())
    except ValueError as exc:
        raise RuntimeError(f"Invalid audio duration for: {audio_path}") from exc
    if duration <= 0:
        raise RuntimeError(f"Audio duration must be positive: {audio_path}")
    return duration


def concat_audio_segments(
    segments: list[str],
    task_id: str,
    output_dir: str | Path,
    ffmpeg_bin_path: str | Path,
    silence_seconds: float = 0.3,
) -> str:
    """校验并拼接多个音频片段，在片段之间插入静音。

    临时拼接列表记录精确的输入顺序；FFmpeg 滤镜图使用 ``anullsrc`` 生成静音，
    并将所有音频统一为首个片段的采样率与声道布局。临时文件总会被清理，
    最终 MP3 仅在校验通过后以原子方式替换。
    """
    if not segments:
        raise ValueError("At least one audio segment is required")
    if silence_seconds < 0:
        raise ValueError("silence_seconds must be non-negative")
    safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", task_id).strip(".")
    if not safe_id:
        raise ValueError("task_id must contain filename-safe characters")
    ffmpeg = str(resolve_ffmpeg(ffmpeg_bin_path))
    ffprobe = resolve_ffprobe(ffmpeg_bin_path)
    paths = [Path(segment).resolve() for segment in segments]
    for path in paths:
        _validate_audio(path, ffmpeg)
    sample_rate, layout = _audio_format(paths[0], ffprobe)

    directory = Path(output_dir) / "audio"
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{safe_id}.mp3"
    temporary_path: Path | None = None
    with tempfile.TemporaryDirectory(prefix=f".{safe_id}_", dir=directory) as temporary_dir:
        work = Path(temporary_dir)
        temporary_path = work / "merged.mp3"
        command = [ffmpeg, "-nostdin", "-y", "-v", "error"]
        filter_parts: list[str] = []
        # 先加入全部音频输入，再追加静音输入；滤镜中的 [i:a] 索引
        # 依赖“音频在前、静音在后”的输入顺序，两者必须保持一致。
        for index, path in enumerate(paths):
            command.extend(["-i", str(path)])
            filter_parts.append(
                f"[{index}:a]aresample={sample_rate},"
                f"aformat=sample_fmts=fltp:sample_rates={sample_rate}:channel_layouts={layout},"
                f"asetpts=N/SR/TB[a{index}]"
            )
        if silence_seconds > 0:
            for index in range(len(paths) - 1):
                silence_index = len(paths) + index
                command.extend([
                    "-f", "lavfi", "-i",
                    f"anullsrc=r={sample_rate}:cl={layout}:d={silence_seconds}",
                ])
                filter_parts.append(
                    f"[{silence_index}:a]atrim=duration={silence_seconds},"
                    f"asetpts=N/SR/TB[s{index}]"
                )
        stream_labels: list[str] = []
        for index in range(len(paths)):
            stream_labels.append(f"a{index}")
            if index < len(paths) - 1 and silence_seconds > 0:
                stream_labels.append(f"s{index}")
        filter_parts.append(
            "".join(f"[{label}]" for label in stream_labels)
            + f"concat=n={len(stream_labels)}:v=0:a=1[out]"
        )
        command.extend([
            "-filter_complex", ";".join(filter_parts), "-map", "[out]",
            "-vn", "-c:a", "libmp3lame", "-q:a", "2", "-movflags", "+faststart",
            str(temporary_path),
        ])
        try:
            result = _run(command)
        except OSError as exc:
            raise RuntimeError("Unable to run FFmpeg audio concatenation") from exc
        if result.returncode != 0:
            raise _failure("FFmpeg audio concatenation", result)
        _validate_audio(temporary_path, ffmpeg)
        os.replace(temporary_path, target)
    return str(target.resolve())
