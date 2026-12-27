import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import video_tools as video
from delivery import check_space


class TaskTests(unittest.TestCase):
    def test_available_encoders_follow_platform_and_probe_results(self):
        with patch("video_tools.platform.system", return_value="Windows"), patch(
            "video_tools.encoder_works", side_effect=lambda name: name != "h264_amf"
        ):
            self.assertEqual(video.available_encoders(), ["h264_nvenc", "h264_qsv", "libx264"])
        with patch("video_tools.platform.system", return_value="Darwin"), patch(
            "video_tools.encoder_works", return_value=True
        ) as works:
            self.assertEqual(video.available_encoders(), ["h264_videotoolbox", "libx264"])
            works.return_value = False
            self.assertEqual(video.available_encoders(), [])

    def test_stalled_process_stops(self):
        with self.assertRaisesRegex(RuntimeError, "无渲染进度"):
            video.run_command_with_progress(
                [sys.executable, "-c", "import time; time.sleep(10)", "out.mp4"],
                1, lambda _: None, stall_seconds=0.2,
            )

    def test_skip_corrupt_without_hiding_missing_tool(self):
        with patch("video_tools.probe_video_info", side_effect=[video.InvalidVideo(), (1, 25)]):
            self.assertEqual(video.inspect_inputs([Path("bad"), Path("ok")]), {Path("ok"): (1, 25)})
        with patch("video_tools.probe_video_info", side_effect=FileNotFoundError()):
            with self.assertRaises(FileNotFoundError):
                video.inspect_inputs([Path("bad")])
        with patch("video_tools.probe_video_info", side_effect=TimeoutError()):
            with self.assertRaisesRegex(ValueError, "没有可读取"):
                video.inspect_inputs([Path("bad")])

    def test_disk_warning_does_not_block(self):
        output = io.StringIO()
        with patch("delivery.shutil.disk_usage", return_value=SimpleNamespace(free=100)):
            with redirect_stdout(output):
                check_space(Path("."), 0, 60, "balanced")
        self.assertIn("空间可能不足", output.getvalue())

    @patch("video_tools.platform.system", return_value="Windows")
    def test_amd_requires_successful_probe(self, _system):
        with patch("video_tools.encoder_works", side_effect=lambda name: name == "h264_amf"):
            self.assertEqual(video.resolve_encoder("auto"), "h264_amf")
            self.assertIn("h264_amf", video.encoder_probe_args("h264_amf"))
        with patch("video_tools.encoder_works", return_value=False):
            self.assertEqual(video.resolve_encoder("auto"), "libx264")
