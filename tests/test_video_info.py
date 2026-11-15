"""阶段 2 测试：FFprobe 视频信息解析 + 缩略图抽取。

样例视频由 FFmpeg lavfi 现场生成（不依赖网络/外部素材）；
FFmpeg 环境缺失时整组跳过（如实跳过，不伪造通过）。
"""
from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.ffmpeg_utils import check_environment, extract_frame

_ENV = check_environment()
_FFMPEG = _ENV.get("ffmpeg")
_FFPROBE = _ENV.get("ffprobe")
_SKIP_REASON = "FFmpeg/FFprobe 未就绪（bin/ffmpeg 或 PATH）"

from core.exceptions import DecodeError, VideoFormatNotSupportedError  # noqa: E402
from core.video_info import probe_video  # noqa: E402


def _generate_sample(directory: Path, name: str = "sample.mp4") -> Path:
    """生成 2 秒 320x240@30 带正弦音轨的测试视频（x264 ultrafast）。"""
    import subprocess
    import sys

    target = directory / name
    cmd = [
        _FFMPEG, "-y", "-nostdin", "-v", "error",
        "-f", "lavfi", "-i", "testsrc2=duration=2:size=320x240:rate=30",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(target),
    ]
    subprocess.run(
        cmd, check=True, capture_output=True,
        creationflags=0x08000000 if sys.platform == "win32" else 0,
    )
    return target


@unittest.skipUnless(_FFMPEG and _FFPROBE, _SKIP_REASON)
class VideoInfoTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.sample = _generate_sample(Path(self._tmp.name))

    def test_probe_fields(self) -> None:
        info = probe_video(self.sample, _FFPROBE)
        self.assertEqual((info.width, info.height), (320, 240))
        self.assertAlmostEqual(info.fps, 30.0, delta=0.1)
        self.assertAlmostEqual(info.duration_s, 2.0, delta=0.2)
        self.assertEqual(info.video_codec, "h264")
        self.assertTrue(info.has_audio)
        self.assertGreater(info.estimated_frames, 0)
        self.assertIn(info.size_text.split()[-1], {"B", "KB", "MB", "GB"})  # human_size 可用

    def test_thumbnail_extraction(self) -> None:
        thumb = Path(self._tmp.name) / "thumb.jpg"
        ok = extract_frame(_FFMPEG, self.sample, thumb, position_seconds=0.5)
        self.assertTrue(ok)
        self.assertGreater(thumb.stat().st_size, 0)

    def test_unsupported_extension(self) -> None:
        bogus = Path(self._tmp.name) / "video.xyz"
        bogus.write_bytes(b"not a video")
        with self.assertRaises(VideoFormatNotSupportedError):
            probe_video(bogus, _FFPROBE)

    def test_missing_file(self) -> None:
        with self.assertRaises(DecodeError):
            probe_video(Path(self._tmp.name) / "nope.mp4", _FFPROBE)


if __name__ == "__main__":
    unittest.main()
