import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from delivery import Delivery
from video_tools import (
    read_json,
    run_command_with_progress,
    run_with_auto_encoder_fallback,
    write_csv,
    write_json,
)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.stage = Path(temp.name).resolve()
        self.root = self.stage / "output"
        self.args = SimpleNamespace(file_prefix="", developer_mode=False, group_shots="auto")
        self.delivery = Delivery(self.root, self.args)
        (self.stage / "shot_001.mp4").write_bytes(b"new")
        write_json(self.stage / "scenes.json", [{"index": 1}])

    @patch("delivery.os.link", side_effect=OSError)
    def test_copy_continues_numbering(self, _link):
        existing = self.root / "素材_003.mp4"
        existing.write_bytes(b"old")
        self.delivery.shots([Path("素材.mov")], [self.stage])
        self.assertEqual(existing.read_bytes(), b"old")
        self.assertEqual((self.root / "素材_004.mp4").read_bytes(), b"new")
        self.assertEqual(len(list(self.root.iterdir())), 2)

    def test_duplicate_stems(self):
        self.delivery.shots([Path("a/x.mov"), Path("b/x.mov")], [self.stage] * 2)
        for folder in ("x", "x_2"):
            self.assertTrue((self.root / folder / "x_001.mp4").exists())

    def test_reports_use_final_paths(self):
        self.args.developer_mode = True
        delivery = Delivery(self.root, self.args)
        rows = [{"file": str(self.stage / "shot_001.mp4"), "strategy": 1}]
        write_json(self.stage / "manifest.json", rows)
        write_csv(self.stage / "manifest.csv", ["file", "strategy"], rows)
        delivery.results(self.stage)
        final = self.root / "固定首尾_001.mp4"
        self.assertTrue(final.exists())
        self.assertEqual(read_json(delivery.reports() / "manifest.json")[0]["file"], str(final))
        self.assertIn(str(final), (delivery.reports() / "manifest.csv").read_text(encoding="utf8"))

    def test_invalid_prefix(self):
        self.args.file_prefix = "../x"
        with self.assertRaises(ValueError):
            Delivery(self.root, self.args)

    @patch("delivery.os.link", side_effect=OSError)
    def test_interrupted_copy_removes_partial_file(self, _link):
        previous = self.root / "素材_001.mp4"
        previous.write_bytes(b"old")
        with patch("delivery.shutil.copyfileobj", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                self.delivery.shots([Path("素材.mov")], [self.stage])
        self.assertEqual(list(self.root.iterdir()), [previous])
        self.assertEqual(previous.read_bytes(), b"old")
        self.delivery.shots([Path("素材.mov")], [self.stage])
        self.assertTrue((self.root / "素材_002.mp4").exists())

    @patch("video_tools.resolve_encoder", return_value="h264_nvenc")
    def test_only_retry_encoder_errors(self, _resolve):
        for error in ("No space left on device", "Permission denied", "Read-only file system"):
            runner = Mock(return_value=SimpleNamespace(returncode=1, stderr=error))
            with self.assertRaisesRegex(RuntimeError, error):
                run_with_auto_encoder_fallback(str, "test", "auto", runner)
            runner.assert_called_once_with("auto")
        runner = Mock(side_effect=[
            SimpleNamespace(returncode=1, stderr="No capable devices found"),
            SimpleNamespace(returncode=0),
        ])
        run_with_auto_encoder_fallback(str, "test", "auto", runner)
        runner.assert_called_with("libx264")

    @patch("video_tools.subprocess.Popen")
    def test_failed_render_never_reports_completion(self, popen):
        for code in (1, 0):
            process = popen.return_value
            process.stdout = io.BytesIO(b"out_time_us=1000000\nprogress=end\n")
            process.stderr = io.BytesIO(b"x" * 600000 + b"final error")
            process.wait.return_value = code
            progress = []
            result = run_command_with_progress(["ffmpeg", "out.mp4"], 1, progress.append)
            self.assertEqual(progress, [99] if code else [99, 100])
            self.assertLessEqual(len(result.stderr), 512 * 1024)
            self.assertTrue(result.stderr.endswith("final error"))
