import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
from shot_split_pyscenedetect import (
    local_cuts,
    merge_short_scenes,
    same_take,
    smart_cuts,
)
from video_tools import ffmpeg_bin, ffprobe_bin, scene_record, split_clip


class CutBoundaryTests(unittest.TestCase):
    def test_continuous_presentation_and_scene_change(self):
        # A moving foreground object, a fixed background and one occluded frame.
        before = np.full((160, 100, 3), (40, 80, 110), dtype=np.uint8)
        after = before.copy()
        before[40:120, 22:65] = (160, 160, 160)
        after[40:120, 36:79] = (220, 190, 190)
        product = np.full_like(before, (200, 100, 20))
        detector = Mock()
        detector.empty.return_value = False
        detector.detectMultiScale.return_value = [(25, 25, 45, 45)]
        self.assertTrue(same_take([before] * 3, [product, after, after], detector))
        self.assertFalse(same_take([before] * 3, [product] * 3, detector))
        detector.detectMultiScale.return_value = []
        self.assertFalse(same_take([before] * 3, [after] * 3, detector))

    def test_smart_mode_adjusts_threshold_with_one_second_minimum(self):
        for step, threshold in [(30, 32), (90, 40), (180, 50)]:
            scores = [3.0] * 600
            peaks = list(range(step, 600, step))
            for frame in peaks:
                scores[frame] = 24
            cuts, spacing, selected = smart_cuts(scores, 30)
            self.assertEqual(spacing, 1.0)
            self.assertEqual(selected, threshold)
            self.assertEqual(cuts, peaks)
        scores = [2.0] * 180
        for frame in range(12, 180, 12):
            scores[frame] = 45
        cuts, _, _ = smart_cuts(scores, 29.97)
        self.assertTrue(cuts)
        bounds = [0, *cuts, len(scores)]
        self.assertTrue(all(b - a >= 30 for a, b in zip(bounds, bounds[1:], strict=False)))
        self.assertEqual(smart_cuts([0.0] * 300, 30)[0], [])

    def test_local_peaks_require_contrast_and_spacing(self):
        scores = [3.0] * 120
        scores[5] = 25
        scores[30] = 16
        scores[44] = 23
        scores[80:93] = [18] * 13
        self.assertEqual(local_cuts(scores, 20, 50, 6), [44])
        self.assertEqual(local_cuts([1] * 120, 20, 50, 6), [])

    def test_short_sequence_does_not_collapse_into_one_clip(self):
        scenes = [scene_record(i + 1, i, i + 1) for i in range(13)]
        merged, count = merge_short_scenes(scenes, 2, log_merges=False)
        self.assertEqual([s["duration"] for s in merged], [2, 2, 2, 2, 2, 3])
        self.assertEqual(count, 7)
        self.assertEqual(merge_short_scenes(scenes, 0), (scenes, 0))
        self.assertEqual([s["index"] for s in merged], list(range(1, 7)))

    def test_rounded_cut_does_not_include_next_shot(self):
        try:
            ffmpeg = ffmpeg_bin()
            ffprobe_bin()
        except FileNotFoundError:
            self.skipTest("FFmpeg unavailable")
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source.mp4"
            subprocess.run([
                ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=red:s=64x64:r=30:d=2",
                "-vf", "drawbox=color=blue:t=fill:enable='gte(n,50)'",
                "-c:v", "libx264", str(source),
            ], check=True)
            for start, end, expected, channel in [(0.9, 1.667, 23, 2), (1.667, 2, 10, 0)]:
                clip = Path(temp) / f"{start}.mp4"
                split_clip(source, clip, start, end, True, encoder="libx264",
                           target_width=64, target_height=64)
                capture = cv2.VideoCapture(str(clip))
                try:
                    frames = 0
                    while True:
                        ok, frame = capture.read()
                        if not ok:
                            break
                        self.assertGreater(frame[:, :, channel].mean(), 200)
                        frames += 1
                    self.assertEqual(frames, expected)
                finally:
                    capture.release()
