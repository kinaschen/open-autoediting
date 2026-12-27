import random
import subprocess
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

import mix_shots
import run_pipeline
import video_tools


def pipeline_args(**overrides):
    values = {
        "threshold": 50.0,
        "min_scene_len": 1.6,
        "merge_shorter_than": 2.0,
        "boundary_dedupe_frames": 5,
        "per_strategy": 1,
        "strategy1_enabled": True,
        "strategy2_enabled": True,
        "strategy1_count": None,
        "strategy2_count": None,
        "middle_count": 1,
        "body_count": 1,
        "min_duration": 1.0,
        "max_duration": 10.0,
        "min_clip_duration": 0.1,
        "min_sources": 2,
        "max_source_ratio": 0.75,
        "encoder": "libx264",
        "quality": "fast",
        "seed": 1,
        "split_only": False,
    }
    values.update(overrides)
    return Namespace(**values)


def mix_args(sources, output, **overrides):
    values = {
        "sources": sources,
        "output": output,
        "per_strategy": 1,
        "strategy1_enabled": True,
        "strategy2_enabled": True,
        "strategy1_count": None,
        "strategy2_count": None,
        "middle_count": 1,
        "body_count": 1,
        "min_duration": 1.0,
        "max_duration": 10.0,
        "min_clip_duration": 0.1,
        "drop_last_shorter_than": 0.1,
        "min_sources": 2,
        "max_source_ratio": 0.75,
        "max_attempts": 2,
        "encoder": "libx264",
        "quality": "fast",
        "seed": 1,
    }
    values.update(overrides)
    return Namespace(**values)


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="open-autoediting-tests-")
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def make_source(self, name, durations=(2.0, 2.0, 2.0), display_name=None):
        source = self.root / name
        source.mkdir(parents=True)
        scenes = []
        for index, duration in enumerate(durations, start=1):
            clip = source / f"shot_{index:03d}.mp4"
            clip.touch()
            scenes.append(
                {
                    "index": index,
                    "start": (index - 1) * duration,
                    "end": index * duration,
                    "duration": duration,
                    "start_timecode": "00:00:00.000",
                    "end_timecode": "00:00:02.000",
                    "video": str(clip),
                    "keyframe": "",
                }
            )
        video_tools.write_scene_reports(source, scenes)
        if display_name:
            video_tools.write_json(source / "source_meta.json", {"name": display_name})
        return source

    def test_scene_reports_include_json_and_csv(self):
        source = self.make_source("source")
        self.assertTrue((source / "scenes.json").is_file())
        self.assertTrue((source / "scenes.csv").is_file())

    def test_make_mixes_uses_only_explicit_sources(self):
        selected = [self.root / "selected-a", self.root / "selected-b"]
        args = pipeline_args()
        with mock.patch("mix_shots.mix_from_args") as mix:
            run_pipeline.make_mixes(selected, self.root / "mixes", args)
        self.assertEqual(mix.call_args.args[0].sources, selected)

    def test_source_metadata_preserves_readable_name(self):
        source = self.make_source("hashed_1234567890", display_name="原始素材")
        clips = mix_shots.load_source(source, 0.1, 0.1)
        self.assertEqual({clip["source"] for clip in clips}, {"原始素材"})

    def test_source_display_name_is_sanitized_only_for_output_file(self):
        self.assertEqual(video_tools.slugify('品牌: "A/B"'), "品牌_A_B")

    def test_same_display_name_still_counts_as_distinct_sources(self):
        first = self.make_source("first_1111111111", display_name="同名素材")
        second = self.make_source("second_2222222222", display_name="同名素材")
        first_clip = mix_shots.load_source(first, 0.1, 0.1)[0]
        second_clip = mix_shots.load_source(second, 0.1, 0.1)[0]
        sequence = [first_clip, second_clip]
        self.assertTrue(mix_shots.has_enough_sources(sequence, 2))
        self.assertTrue(mix_shots.source_ratio_ok(sequence, 0.5))

    def smart_plans(self, durations, **options):
        args = mix_args([], self.root / "mixes", max_attempts=20, **options)
        bases = [mix_shots.load_source(self.make_source(name, durations), 0.1, 0.1)
                 for name in ("first", "second")]
        middle = [c for base in bases for c in base if c["role"] == "middle"]
        after_open = [c for base in bases for c in base if c["role"] != "open"]
        return mix_shots.plan_smart(random.Random(args.seed), bases, middle, after_open, args)

    def test_smart_mix_varies_length_without_relaxing_constraints(self):
        plans = self.smart_plans((2.0,) * 10, auto_mix_count=16, min_duration=16,
                                 max_duration=32, max_source_ratio=0.5)
        sequences = plans[1] + plans[2]
        self.assertEqual(len(sequences), 16)
        self.assertGreater(len({len(seq) for seq in sequences}), 1)
        seen = set()
        for seq in sequences:
            self.assertEqual(mix_shots.sequence_rejection_reason(seq, seen, 16, 32, 2, 0.5), "")
            seen.add(mix_shots.sequence_key(seq))

    def test_smart_mix_uses_free_body_when_no_middle_and_stops_at_unique_limit(self):
        plans = self.smart_plans((2.0, 2.0), auto_mix_count=10, min_duration=4, max_duration=4)
        self.assertEqual(plans[1], [])
        self.assertEqual(len(plans[2]), 2)
        self.assertTrue(all(len(seq) == 2 for seq in plans[2]))

    def test_smart_mix_ignores_manual_switches_and_rejects_impossible_duration(self):
        sources = [self.make_source(name) for name in ("first", "second")]
        args = mix_args(sources, self.root / "mixes", strategy1_enabled=False,
                        strategy2_enabled=False, auto_mix_count=2, max_duration=1)
        with self.assertRaisesRegex(ValueError, "没有找到可用混剪方案"):
            mix_shots.mix_from_args(args)

    def test_no_valid_jobs_has_clear_error_and_preserves_previous_output(self):
        first = self.make_source("first")
        second = self.make_source("second")
        output = self.root / "mixes"
        output.mkdir()
        previous = output / "strategy1_fixed_open_close_01_previous.mp4"
        previous.touch()
        args = mix_args(
            [first, second],
            output,
            min_duration=100.0,
            max_duration=101.0,
            max_attempts=1,
        )
        with self.assertRaisesRegex(ValueError, "混剪参数与当前素材不匹配"):
            mix_shots.mix_from_args(args)
        self.assertTrue(previous.exists())

    def test_impossible_constraints_use_a_bounded_number_of_attempts(self):
        first = self.make_source("first")
        second = self.make_source("second")
        args = mix_args(
            [first, second],
            self.root / "mixes",
            min_duration=100.0,
            max_duration=101.0,
            max_attempts=3,
        )

        with (
            mock.patch("mix_shots.validate_generation_feasibility"),
            mock.patch("mix_shots.build_sequence", return_value=None) as build,
        ):
            with self.assertRaisesRegex(ValueError, "没有找到可用混剪方案"):
                mix_shots.mix_from_args(args)

        # 两种策略各最多尝试 per_strategy * max_attempts 次，不能再嵌套重试。
        self.assertEqual(build.call_count, 6)

    def test_valid_constraints_still_generate_the_requested_jobs(self):
        first = self.make_source("first", durations=(4.0, 4.0, 4.0, 4.0, 4.0))
        second = self.make_source("second", durations=(4.0, 4.0, 4.0, 4.0, 4.0))
        args = mix_args(
            [first, second],
            self.root / "mixes",
            per_strategy=2,
            middle_count=2,
            body_count=3,
            min_duration=12.0,
            max_duration=20.0,
            max_source_ratio=0.75,
            max_attempts=50,
        )

        def fake_render(_sequence, output_path, *_args):
            output_path.touch()

        with (
            mock.patch("mix_shots.render_mix", side_effect=fake_render) as render,
            mock.patch("mix_shots.manifest_row", return_value={}),
            mock.patch("mix_shots.write_json"),
            mock.patch("mix_shots.write_csv"),
            mock.patch("mix_shots.csv_row", return_value={}),
        ):
            mix_shots.mix_from_args(args)

        self.assertEqual(render.call_count, 4)

    def test_render_failure_preserves_previous_outputs(self):
        first = self.make_source("first", durations=(4.0, 4.0, 4.0))
        second = self.make_source("second", durations=(4.0, 4.0, 4.0))
        output = self.root / "mixes"
        output.mkdir()
        previous = output / "strategy1_fixed_open_close_01_previous.mp4"
        previous.write_bytes(b"previous")
        args = mix_args(
            [first, second],
            output,
            min_duration=4.0,
            max_duration=20.0,
            max_attempts=10,
        )

        with mock.patch("mix_shots.render_mix", side_effect=RuntimeError("render failed")):
            with self.assertRaisesRegex(RuntimeError, "render failed"):
                mix_shots.mix_from_args(args)

        self.assertEqual(previous.read_bytes(), b"previous")

    def test_feasibility_check_rejects_more_sources_than_sequence_slots(self):
        first = self.make_source("first")
        second = self.make_source("second")
        third = self.make_source("third")
        fourth = self.make_source("fourth")
        args = mix_args(
            [first, second, third, fourth],
            self.root / "mixes",
            min_sources=4,
            body_count=1,
        )

        with self.assertRaisesRegex(ValueError, "最多只能容纳"):
            mix_shots.mix_from_args(args)

    def test_one_infeasible_strategy_is_reported_as_partial_completion(self):
        first = self.make_source("first")
        second = self.make_source("second")
        args = mix_args(
            [first, second],
            self.root / "mixes",
            max_source_ratio=0.5,
            max_attempts=10,
        )
        messages = []

        def fake_render(_sequence, output_path, *_args):
            output_path.touch()

        with (
            mock.patch("mix_shots.log", side_effect=messages.append),
            mock.patch("mix_shots.render_mix", side_effect=fake_render),
            mock.patch("mix_shots.manifest_row", return_value={}),
            mock.patch("mix_shots.write_json"),
            mock.patch("mix_shots.write_csv"),
            mock.patch("mix_shots.csv_row", return_value={}),
        ):
            mix_shots.mix_from_args(args)

        self.assertIn("mix_requested: 2", messages)
        self.assertIn("mix_generated: 1", messages)
        self.assertTrue(any("跳过“固定首尾”策略" in message for message in messages))

    def test_cleanup_removes_only_generated_outputs(self):
        output = self.root / "mixes"
        output.mkdir()
        generated = [
            output / "strategy1_fixed_open_close_01_old.mp4",
            output / "strategy2_fixed_open_free_body_01_old.mp4",
            output / "manifest.json",
            output / "manifest.csv",
            output / "preview.html",
        ]
        for path in generated:
            path.touch()
        keep = output / "notes.txt"
        keep.touch()
        concat_lists = output / "_concat_lists"
        concat_lists.mkdir()
        (concat_lists / "old.txt").touch()

        mix_shots.clean_previous_outputs(output)

        self.assertTrue(keep.exists())
        self.assertFalse(concat_lists.exists())
        self.assertFalse(any(path.exists() for path in generated))

    def test_stale_mix_staging_directories_are_removed(self):
        output = self.root / "mixes"
        stale = output / ".mix-staging-old"
        stale.mkdir(parents=True)
        (stale / "partial.mp4").touch()

        mix_shots.clean_stale_staging_dirs(output)

        self.assertFalse(stale.exists())

    def test_worker_count_adapts_to_encoder_and_quality(self):
        with mock.patch("video_tools.os.cpu_count", return_value=12):
            self.assertEqual(video_tools.recommended_worker_count("libx264", "quality", 8), 2)
            self.assertEqual(video_tools.recommended_worker_count("libx264", "fast", 8), 4)
            self.assertEqual(video_tools.recommended_worker_count("h264_videotoolbox", "quality", 8), 2)

    def test_split_only_allows_one_video_with_default_min_sources(self):
        args = pipeline_args(split_only=True, min_sources=2)
        run_pipeline.validate_args(args, [self.root / "one.mp4"])

    def test_mix_validation_rejects_zero_generation_count(self):
        args = mix_args([], self.root / "mixes", per_strategy=0)
        with self.assertRaisesRegex(ValueError, "固定首尾策略的生成条数"):
            mix_shots.validate_mix_args(args)

    def test_only_selected_strategy_is_generated_with_its_own_count(self):
        first = self.make_source("first", durations=(4.0, 4.0, 4.0, 4.0))
        second = self.make_source("second", durations=(4.0, 4.0, 4.0, 4.0))
        args = mix_args(
            [first, second],
            self.root / "mixes",
            strategy1_enabled=False,
            strategy2_enabled=True,
            strategy1_count=9,
            strategy2_count=2,
            body_count=2,
            min_duration=8.0,
            max_duration=20.0,
            max_attempts=20,
        )
        messages = []

        def fake_render(_sequence, output_path, *_args):
            output_path.touch()

        with (
            mock.patch("mix_shots.log", side_effect=messages.append),
            mock.patch("mix_shots.render_mix", side_effect=fake_render),
            mock.patch("mix_shots.manifest_row", return_value={}),
            mock.patch("mix_shots.write_json"),
            mock.patch("mix_shots.write_csv"),
            mock.patch("mix_shots.csv_row", return_value={}),
        ):
            mix_shots.mix_from_args(args)

        self.assertIn("strategy1_requested: 0", messages)
        self.assertIn("strategy2_requested: 2", messages)
        self.assertIn("strategy1_generated: 0", messages)
        self.assertIn("strategy2_generated: 2", messages)


class SilentAudioIntegrationTests(unittest.TestCase):
    def test_normalized_split_adds_silence_to_video_only_input(self):
        try:
            ffmpeg = video_tools.ffmpeg_bin()
            video_tools.ffprobe_bin()
        except FileNotFoundError:
            self.skipTest("ffmpeg/ffprobe are not available")

        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "silent.mp4"
            clip = Path(temp) / "shot.mp4"
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i",
                            "color=s=64x64:d=1", "-an", "-c:v", "libx264", str(source)], check=True)
            video_tools.split_clip(source, clip, 0.1, 0.6, accurate=True, encoder="libx264",
                                   target_width=64, target_height=96)
            duration, has_audio = video_tools.probe_av_info(clip)
            self.assertTrue(has_audio)
            self.assertAlmostEqual(duration, 0.5, delta=0.15)

    def test_silent_clips_receive_an_audio_track(self):
        try:
            ffmpeg = video_tools.ffmpeg_bin()
            ffprobe = video_tools.ffprobe_bin()
        except FileNotFoundError:
            self.skipTest("ffmpeg/ffprobe are not available")

        with tempfile.TemporaryDirectory(prefix="open-autoediting-audio-") as temp:
            root = Path(temp)
            clips = []
            for index, color in enumerate(("black", "white"), start=1):
                clip = root / f"silent{index}.mp4"
                subprocess.run(
                    [
                        ffmpeg,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        f"color=c={color}:s=64x64:d=0.2",
                        "-an",
                        "-c:v",
                        "libx264",
                        "-pix_fmt",
                        "yuv420p",
                        str(clip),
                    ],
                    check=True,
                )
                clips.append(clip)

            output = root / "out.mp4"
            progress = []
            video_tools.concat_clips_normalized(
                clips,
                output,
                root / "list.txt",
                1080,
                1920,
                "libx264",
                "fast",
                progress.append,
            )
            self.assertIn(100, progress)
            result = subprocess.run(
                [
                    ffprobe,
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_type",
                    "-of",
                    "csv=p=0",
                    str(output),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(set(result.stdout.split()), {"video", "audio"})


if __name__ == "__main__":
    unittest.main()
