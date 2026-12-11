from pathlib import Path

import pytest

from utils import tts_utils


@pytest.mark.asyncio
async def test_synthesize_segments_returns_partial_success_in_order(monkeypatch, tmp_path):
    def fake_communicate(text, voice):
        class Communicate:
            async def save(self, path):
                if "失败" in text:
                    Path(path).write_bytes(b"")
                    raise RuntimeError("segment failed")
                Path(path).write_bytes(b"audio")
        return Communicate()

    monkeypatch.setattr(tts_utils.edge_tts, "Communicate", fake_communicate)
    paths, warnings = await tts_utils.synthesize_segments(
        [
            {"role": "host", "content": "第一段"},
            {"role": "guest", "content": "失败"},
            {"role": "host", "content": "第三段"},
        ],
        "tts-test",
        tmp_path,
        "host-voice",
        "guest-voice",
    )
    assert [Path(path).name for path in paths] == ["tts-test_0000.mp3", "tts-test_0002.mp3"]
    assert len(warnings) == 1
    assert not (tmp_path / "segments" / "tts-test_0001.mp3").exists()


@pytest.mark.asyncio
async def test_synthesize_rejects_identical_voices(tmp_path):
    with pytest.raises(ValueError, match="different"):
        await tts_utils.synthesize_segments(
            [{"role": "host", "content": "文本"}], "test", tmp_path, "same", "same"
        )
